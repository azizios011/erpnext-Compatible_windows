# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Axeane Kompta -> ERPNext Bridge (server-side idempotent importer).

Consumes normalized JSON bundles extracted from Axeane Kompta (via the live
JWT token bridge + kompta_sdk in read-only mode) and materializes them using
our exact ERPNext custom_modules logic:

1. Entreprise (+ missing Activite / Forme Juridique / Convention Collective)
2. Exercice records (kept Ouvert during ledger materialization, then Cloture if closed)
3. Chart of Account (Tunisian nestedset tree via plan_comptable helpers)
4. Client (411*) & Fournisseur (401*) bound to custom auxiliary accounts
5. Journal & Operation Tresorerie
6. Famille Declaration & Rubrique Declaration (DM configuration)
7. Facturation documents (Facture Achat/Vente, RS, Releves) + optional PDF File
8. Ecriture Comptable (Grand Livre) + materialize_imported_entries() into
   Payable / Receivable / Treasury Transactions

Entry points:
- sync_axeane_bundle(bundle, replace_ledger=1, materialize=1, dry_run=0)  [whitelisted]
- import_bundle_file(json_path, replace_ledger=1, materialize=1, dry_run=0)  [bench execute]
- import_bundle_dir(dir_path, replace_ledger=1, materialize=1, dry_run=0)    [bench execute]
"""

from __future__ import annotations

import base64
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, now_datetime
from frappe.utils.file_manager import save_file
from frappe.utils.nestedset import rebuild_tree

from erpnext.custom_modules.entries.ledger_lock import any_row_locked_by_filter
from erpnext.custom_modules.organization.context import (
	ENTREPRISE_DEFAULT,
	EXERCICE_DEFAULT,
)
from erpnext.custom_modules.organization.plan_comptable import (
	classify_standard,
	resolve_parent,
)
from erpnext.custom_modules.reports.imported_entries import (
	_run_materialization,
	delete_imported_entries,
	flagged_linked_rows,
)
from erpnext.custom_modules.reports.imported_entries_logic import (
	PAYABLE_DOCTYPE,
	RECEIVABLE_DOCTYPE,
	TREASURY_DOCTYPE,
	classify_group,
	group_imported_rows,
)

LEDGER_DOCTYPE = "Ecriture Comptable"
ALLOWED_ROLES = ("Accounts Manager", "System Manager")

# Axeane sends datePiece/dateDebut/dateFin as epoch milliseconds at 00:00
# Africa/Tunis. ZoneInfo resolves the historical DST rules (e.g. summer 2008).
AXEANE_TZ = ZoneInfo("Africa/Tunis")
MATRICULE_FISCAL_PATTERN = re.compile(r"^\d{7}[A-Z]{3}\d{3}$")

JOURNAL_TYPE_BY_FAMILLE = {
	"AC": "Achat",
	"ACHAT": "Achat",
	"VT": "Vente",
	"VENTE": "Vente",
	"BQ": "Banque",
	"BANQUE": "Banque",
	"CA": "Banque",
	"CAISSE": "Banque",
	"RS": "Retenue",
	"RETENUE": "Retenue",
	"DC": "Declaration",
	"DECLARATION": "Declaration",
	"OD": "Operations Diverses",
	"AN": "Operations Diverses",
}

FACTURATION_DOCTYPE_BY_TYPE_PIECE = {
	"FACTURE_ACHAT": "Facture Achat",
	"AVOIR_ACHAT": "Facture Achat",
	"FACTURE_VENTE": "Facture Vente",
	"AVOIR_VENTE": "Facture Vente",
	"RS_ACHAT": "RS Achat",
	"RS_VENTE": "RS Vente",
	"RELEVE_ACHAT": "Releve Achat",
	"RELEVE_VENTE": "Releve Vente",
	"RELEVE_BQ": "Releve Bancaire",
	"RELEVE_BANCAIRE": "Releve Bancaire",
	"REMISE_CHEQUE": "Remise de Cheque",
	"REMISE_DE_CHEQUE": "Remise de Cheque",
	"VERSEMENT_ESPECE": "Versement Espece",
	"VERSEMENT_ESPECES": "Versement Espece",
	"LETTRE_CHANGE": "Lettre de Change",
	"LETTRE_DE_CHANGE": "Lettre de Change",
}


def _check_permissions() -> None:
	if frappe.session.user == "Administrator":
		return
	roles = set(frappe.get_roles(frappe.session.user))
	if not (roles & set(ALLOWED_ROLES)):
		frappe.throw(
			_("Import Axeane reservé aux roles Accounts Manager / System Manager."),
			frappe.PermissionError,
		)


def _to_iso_date(value: Any, fallback: str = "") -> str:
	if value is None or value == "":
		return fallback
	if isinstance(value, date) and not isinstance(value, datetime):
		return value.isoformat()
	if isinstance(value, datetime):
		return value.date().isoformat()
	if isinstance(value, (int, float)):
		ts = float(value)
		if abs(ts) > 1e11:
			ts /= 1000.0
		return datetime.fromtimestamp(ts, tz=AXEANE_TZ).date().isoformat()
	s = str(value).strip()
	if not s:
		return fallback
	if s.isdigit():
		ts = float(s)
		if abs(ts) > 1e11:
			ts /= 1000.0
		return datetime.fromtimestamp(ts, tz=AXEANE_TZ).date().isoformat()
	# Handle DD/MM/YYYY or DD.MM.YYYY
	m = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$", s)
	if m:
		d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
		return date(y, mo, d).isoformat()
	try:
		return getdate(s).isoformat()
	except Exception:
		return fallback


def _safe_code(raw: Any, fallback: str, max_len: int = 140) -> str:
	txt = re.sub(r"\s+", " ", cstr(raw or "")).strip()
	return (txt or fallback)[:max_len]


def _ensure_country(name: str) -> str:
	if name and frappe.db.exists("Country", name):
		return name
	if frappe.db.exists("Country", "Tunisia"):
		return "Tunisia"
	any_country = frappe.db.get_value("Country", {}, "name")
	return any_country or "Tunisia"


def _ensure_activite(raw_val: Any) -> str:
	code = _safe_code(raw_val, "AUTRE", 140)
	if frappe.db.exists("Activite", code):
		return code
	existing = frappe.db.get_value("Activite", {"libelle": code}, "name")
	if existing:
		return existing
	doc = frappe.get_doc(
		{
			"doctype": "Activite",
			"code": code,
			"libelle": code,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _ensure_forme_juridique(raw_val: Any) -> str:
	fj_name = _safe_code(raw_val, "SARL", 140)
	if frappe.db.exists("Forme Juridique", fj_name):
		return fj_name
	existing = frappe.db.get_value("Forme Juridique", {"code": fj_name}, "name")
	if existing:
		return existing
	doc = frappe.get_doc(
		{
			"doctype": "Forme Juridique",
			"forme_juridique_name": fj_name,
			"code": fj_name[:40],
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _ensure_convention(raw_val: Any) -> str:
	code = _safe_code(raw_val, "STANDARD", 140)
	if frappe.db.exists("Convention Collective", code):
		return code
	existing = frappe.db.get_value("Convention Collective", {"libelle": code}, "name")
	if existing:
		return existing
	doc = frappe.get_doc(
		{
			"doctype": "Convention Collective",
			"code": code,
			"libelle": code,
			"nombre_jours": 26.0,
			"nombre_heures": 208.0,
			"droit_conge": 1.0,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _sync_entreprise(
	company_payload: dict[str, Any],
	warnings: list[str],
	dry_run: bool,
	sync_master: bool = True,
) -> tuple[str, str]:
	raw_code = cstr(company_payload.get("code") or "").strip().upper()
	if not raw_code:
		frappe.throw(_("Le bundle Axeane ne contient pas de code Entreprise."))

	exists = bool(frappe.db.exists("Entreprise", raw_code))
	if exists and not sync_master:
		return raw_code, "kept"
	mf_raw = re.sub(r"[\s/-]+", "", cstr(company_payload.get("matricule_fiscal") or "")).upper()
	if not MATRICULE_FISCAL_PATTERN.match(mf_raw):
		warnings.append(
			f"Entreprise {raw_code}: matricule fiscal '{mf_raw or '(vide)'}' invalide/incomplet; valeur temporaire 0000000AAA000 utilisée."
		)
		mf_raw = "0000000AAA000"

	pays = _ensure_country(cstr(company_payload.get("pays") or "Tunisia"))
	pays_adr = _ensure_country(cstr(company_payload.get("pays_adresse") or pays))

	if dry_run:
		return raw_code, ("update" if exists else "insert")

	activite = _ensure_activite(company_payload.get("activite"))
	forme_juridique = _ensure_forme_juridique(company_payload.get("forme_juridique"))
	convention = _ensure_convention(company_payload.get("convention"))

	devise = cstr(company_payload.get("devise") or "TND").strip() or "TND"
	if not frappe.db.exists("Currency", devise):
		devise = "TND"

	jour_arr = cint(company_payload.get("jour_arrete") or 31)
	if not (1 <= jour_arr <= 31):
		jour_arr = 31
	mois_arr = str(cint(company_payload.get("mois_arrete") or 12))
	if mois_arr not in {str(i) for i in range(1, 13)}:
		mois_arr = "12"

	values = {
		"code": raw_code,
		"raison_sociale": cstr(company_payload.get("raison_sociale") or raw_code).strip(),
		"matricule_fiscal": mf_raw,
		"pays": pays,
		"pays_adresse": pays_adr,
		"activite": activite,
		"forme_juridique": forme_juridique,
		"convention": convention,
		"date_creation": _to_iso_date(company_payload.get("date_creation"), date.today().isoformat()),
		"code_exploitation": cstr(company_payload.get("code_exploitation") or "0").strip() or "0",
		"code_exploitation_karama": cstr(company_payload.get("code_exploitation_karama") or ""),
		"numero_rne": cstr(company_payload.get("numero_rne") or "-").strip() or "-",
		"numero_dossier": cstr(company_payload.get("numero_dossier") or ""),
		"numero_cnss": cstr(company_payload.get("numero_cnss") or "-").strip() or "-",
		"numero": cstr(company_payload.get("numero") or "-").strip() or "-",
		"rue": cstr(company_payload.get("rue") or "-").strip() or "-",
		"code_postal": cstr(company_payload.get("code_postal") or "0000").strip() or "0000",
		"ville": cstr(company_payload.get("ville") or "Tunis").strip() or "Tunis",
		"devise": devise,
		"taux_imposition": flt(company_payload.get("taux_imposition") if company_payload.get("taux_imposition") is not None else 15.0),
		"duree_exercice": cint(company_payload.get("duree_exercice") or 12) or 12,
		"jour_arrete": jour_arr,
		"mois_arrete": mois_arr,
		"capital_social": flt(company_payload.get("capital_social") or 0),
		"nombre_actions_parts_sociales": cint(company_payload.get("nombre_actions_parts_sociales") or 0),
		"valeur_nominale_action": flt(company_payload.get("valeur_nominale_action") or 0),
		"code_douane": cstr(company_payload.get("code_douane") or ""),
		"personne_physique": cint(company_payload.get("personne_physique") or 0),
		"affectation_compte_tiers": cint(company_payload.get("affectation_compte_tiers") or 0),
		"modele_flux_tresorerie_autorise": cint(company_payload.get("modele_flux_tresorerie_autorise") or 0),
		"type_plan_comptable": company_payload.get("type_plan_comptable") or (
			"Personne Physique" if cint(company_payload.get("personne_physique")) else "Societe"
		),
		"longueur_compte_comptable": cstr(company_payload.get("longueur_compte_comptable") or "") or None,
		"modele_bilan": "Rapport Standard",
		"modele_etat_resultat": "Rapport Standard",
	}

	if exists:
		doc = frappe.get_doc("Entreprise", raw_code)
		for k, v in values.items():
			if k == "code":
				continue
			if v is not None and v != "":
				doc.set(k, v)
		doc.save(ignore_permissions=True)
		return doc.name, "updated"

	values["doctype"] = "Entreprise"
	values["status"] = "En creation"
	doc = frappe.get_doc(values)
	doc.insert(ignore_permissions=True)
	return doc.name, "inserted"


def _sync_exercices(
	entreprise: str,
	exercices_raw: list[dict[str, Any]],
	dry_run: bool,
) -> tuple[dict[str, dict[str, Any]], list[tuple[str, bool]], list[dict[str, Any]]]:
	"""Upsert Exercices, keeping them Ouvert during import and returning
	(by_axeane_id_and_year, [(exercice_name, was_closed_in_axeane)], date_report).

	Existing Exercice dates are aligned with Axeane through the document
	controller (validate_overlap kept). Records are processed in descending
	date order so adjacent years update safely (e.g. 2025 before 2024).
	dry_run reports old/new dates without writing anything.
	"""
	ex_map: dict[str, dict[str, Any]] = {}
	to_close: list[tuple[str, bool]] = []
	date_report: list[dict[str, Any]] = []

	def _sort_key(ex: dict[str, Any]) -> tuple[int, str]:
		annee = cint(ex.get("annee") or 0)
		d_deb = _to_iso_date(ex.get("dateDebut") or ex.get("date_debut"))
		if not annee and d_deb:
			annee = getdate(d_deb).year
		return (annee, d_deb)

	for ex in sorted(exercices_raw or [], key=_sort_key, reverse=True):
		ex_id = cstr(ex.get("exerciceId") or ex.get("id") or "")
		annee = cint(ex.get("annee") or 0)
		d_deb = _to_iso_date(ex.get("dateDebut") or ex.get("date_debut"))
		d_fin = _to_iso_date(ex.get("dateFin") or ex.get("date_fin"))
		if not annee and d_deb:
			annee = getdate(d_deb).year
		if not annee:
			continue
		if not d_deb:
			d_deb = f"{annee}-01-01"
		if not d_fin:
			d_fin = f"{annee}-12-31"
		is_closed = bool(ex.get("closed") or ex.get("cloture"))

		existing_name = frappe.db.get_value(
			"Exercice",
			{"entreprise": entreprise, "annee": annee},
			"name",
		)
		old_deb = old_fin = None
		if dry_run:
			name = existing_name or f"EX-{entreprise}-{annee}"
			if existing_name:
				old_deb = _to_iso_date(frappe.db.get_value("Exercice", existing_name, "date_debut")) or None
				old_fin = _to_iso_date(frappe.db.get_value("Exercice", existing_name, "date_fin")) or None
				action = "update" if (old_deb != d_deb or old_fin != d_fin) else "unchanged"
			else:
				action = "create"
		elif existing_name:
			doc = frappe.get_doc("Exercice", existing_name)
			old_deb = _to_iso_date(doc.date_debut) or None
			old_fin = _to_iso_date(doc.date_fin) or None
			if doc.status == "Cloture":
				# Temporarily open for idempotent historical ledger sync
				frappe.db.set_value("Exercice", existing_name, "status", "Ouvert", update_modified=False)
				doc.status = "Ouvert"
			if old_deb != d_deb or old_fin != d_fin:
				doc.date_debut = d_deb
				doc.date_fin = d_fin
				# Keep validate_overlap() / validate_dates() enforcement
				doc.save(ignore_permissions=True)
				action = "update"
			else:
				action = "unchanged"
			name = existing_name
		else:
			doc = frappe.get_doc(
				{
					"doctype": "Exercice",
					"entreprise": entreprise,
					"annee": annee,
					"date_debut": d_deb,
					"date_fin": d_fin,
					"status": "Ouvert",
				}
			)
			doc.insert(ignore_permissions=True)
			name = doc.name
			action = "create"

		date_report.append(
			{
				"name": name,
				"annee": annee,
				"action": action,
				"old_date_debut": old_deb,
				"old_date_fin": old_fin,
				"new_date_debut": d_deb,
				"new_date_fin": d_fin,
			}
		)

		info = {
			"name": name,
			"annee": annee,
			"date_debut": d_deb,
			"date_fin": d_fin,
			"closed": is_closed,
			"axeane_id": ex_id,
		}
		if ex_id:
			ex_map[f"id:{ex_id}"] = info
		ex_map[f"year:{annee}"] = info
		to_close.append((name, is_closed))

	return ex_map, to_close, date_report


def _infer_sens(code: str, raw_sens: Any = None) -> str:
	s = cstr(raw_sens or "").strip().upper()
	if s in ("C", "D", "DC"):
		return s
	if not code:
		return "DC"
	if code.startswith(("401", "419", "432", "44", "1", "7")):
		return "C"
	if code.startswith(("411", "409", "436", "2", "3", "5", "6")):
		return "D"
	return "DC"


def _sync_accounts(
	entreprise: str,
	accounts_raw: list[dict[str, Any]],
	extra_codes: dict[str, str],
	dry_run: bool,
) -> tuple[dict[str, str], int]:
	"""Sync Axeane accounts into Chart of Account NestedSet for `entreprise`."""
	db_rows = frappe.get_all(
		"Chart of Account",
		filters={"entreprise": entreprise},
		fields=["name", "account_number", "is_group"],
	)
	existing = {r.account_number: r.name for r in db_rows if r.account_number}

	parsed: dict[str, dict[str, Any]] = {}
	for acc in accounts_raw or []:
		code = re.sub(r"\s+", "", cstr(acc.get("dernierCompte") or acc.get("account_number") or ""))
		if not code or not code.isdigit():
			continue
		label = cstr(acc.get("libelle") or acc.get("dernierCompteLibelle") or code).strip()[:255] or code
		type_compte = cstr(acc.get("typeCompte") or "").upper()
		parsed[code] = {
			"code": code,
			"libelle": label,
			"type_compte": type_compte,
			"sens": _infer_sens(code, acc.get("sens")),
			"explicit_group": 1 if ("REGROUP" in type_compte or "GROUP" in type_compte or acc.get("is_group")) else 0,
		}

	for code, label in (extra_codes or {}).items():
		clean = re.sub(r"\s+", "", cstr(code or ""))
		if clean and clean.isdigit() and clean not in parsed:
			parsed[clean] = {
				"code": clean,
				"libelle": cstr(label or clean).strip()[:255] or clean,
				"type_compte": "GENERALE",
				"sens": _infer_sens(clean),
				"explicit_group": 0,
			}

	all_codes = sorted(parsed.keys())
	# Determine group nodes: explicit group, 1-digit class roots, or any code that is a strict prefix of another
	prefix_groups: set[str] = set()
	for i, c in enumerate(all_codes):
		if len(c) == 1:
			prefix_groups.add(c)
		# Check next sorted code (lexicographic sort places prefix right before descendants)
		if i + 1 < len(all_codes) and all_codes[i + 1].startswith(c) and len(all_codes[i + 1]) > len(c):
			prefix_groups.add(c)

	# Ensure every multi-digit account has at least its 1-digit class root (and prefix groups)
	for c in list(all_codes):
		root = c[0]
		if root not in parsed and root not in existing:
			parsed[root] = {
				"code": root,
				"libelle": f"Classe {root}",
				"type_compte": "REGROUPEMENT",
				"sens": _infer_sens(root),
				"explicit_group": 1,
			}
			prefix_groups.add(root)

	codes_is_group: dict[str, int] = {}
	for code, info in parsed.items():
		is_grp = 1 if (info["explicit_group"] or code in prefix_groups) else 0
		info["is_group"] = is_grp
		codes_is_group[code] = is_grp
	for code, name in existing.items():
		codes_is_group[code] = cint(next((r.is_group for r in db_rows if r.account_number == code), 0))

	# If Entreprise has longueur_compte_comptable, clear/adjust only if imported leaves have mixed lengths
	leaf_lengths = {len(code) for code, info in parsed.items() if not info["is_group"]}
	if not dry_run and len(leaf_lengths) == 1:
		target_len = str(next(iter(leaf_lengths)))
		frappe.db.set_value("Entreprise", entreprise, "longueur_compte_comptable", target_len, update_modified=False)
	elif not dry_run and len(leaf_lengths) > 1:
		frappe.db.set_value("Entreprise", entreprise, "longueur_compte_comptable", "", update_modified=False)

	insertable = [info for code, info in parsed.items() if code not in existing]
	if dry_run:
		preview_map = dict(existing)
		for info in insertable:
			preview_map[info["code"]] = f"{info['code']} - {entreprise}"
		return preview_map, len(insertable)

	inserted = 0
	for info in sorted(insertable, key=lambda r: (len(r["code"]), r["code"])):
		code = info["code"]
		parent_code = resolve_parent(code, codes_is_group)
		is_grp = info["is_group"]
		# Custom auxiliary / bank accounts must remain unlocked (is_standard=0) so Client/Fournisseur/Banque can bind
		is_aux = (
			info["type_compte"] == "AUXILIAIRE"
			or (not is_grp and len(code) > 3 and code.startswith(("401", "411", "532")))
		)
		is_std = 0 if is_aux else classify_standard(is_grp, info["sens"])

		doc = frappe.new_doc("Chart of Account")
		doc.name = f"{code} - {entreprise}"
		doc.update(
			{
				"account_number": code,
				"account_name": info["libelle"],
				"is_group": is_grp,
				"sens": info["sens"],
				"classe": code[:1],
				"entreprise": entreprise,
				"parent_chart_of_account": (
					existing.get(parent_code)
					or (f"{parent_code} - {entreprise}" if parent_code else None)
				),
				"is_standard": is_std,
			}
		)
		doc.flags.is_standard_import = True
		doc.set_user_and_timestamp()
		doc.db_insert()
		existing[code] = doc.name
		inserted += 1

	if inserted:
		rebuild_tree("Chart of Account")
		frappe.db.set_value("Entreprise", entreprise, "status", "Creee", update_modified=False)

	return existing, inserted


def _sync_tiers(
	entreprise: str,
	accounts_raw: list[dict[str, Any]],
	account_by_number: dict[str, str],
	dry_run: bool,
	sync_tiers: bool = True,
) -> dict[str, int]:
	counts = {"clients": 0, "fournisseurs": 0}
	if not sync_tiers:
		return counts

	meta_by_code: dict[str, dict[str, str]] = {}
	for acc in accounts_raw or []:
		code = re.sub(r"\s+", "", cstr(acc.get("dernierCompte") or acc.get("account_number") or ""))
		if code:
			meta_by_code[code] = {
				"label": cstr(acc.get("libelle") or acc.get("dernierCompteLibelle") or code).strip()[:140],
				"tax_id": cstr(acc.get("matriculeFiscale") or "").strip()[:140],
			}

	all_codes = sorted(account_by_number.keys())
	for code in all_codes:
		if len(code) <= 3 or not code.startswith(("411", "401")):
			continue
		if any(other != code and other.startswith(code) for other in all_codes):
			continue

		coa_name = account_by_number[code]
		if not dry_run:
			coa_meta = frappe.db.get_value(
				"Chart of Account", coa_name, ["account_name", "is_group", "is_standard"], as_dict=True
			)
			if not coa_meta or cint(coa_meta.is_group) or cint(coa_meta.is_standard):
				continue
			default_label = coa_meta.account_name or code
		else:
			default_label = code

		info = meta_by_code.get(code) or {}
		label = (info.get("label") or default_label).strip()[:140] or code
		tax_id = info.get("tax_id") or ""

		if code.startswith("411"):
			if not frappe.db.exists("Client", {"account": coa_name}):
				if not dry_run:
					cname = label
					if frappe.db.exists("Client", {"client_name": cname}):
						cname = f"{label[:120]} ({code})"
					frappe.get_doc(
						{
							"doctype": "Client",
							"account": coa_name,
							"client_name": cname,
							"tax_id": tax_id,
						}
					).insert(ignore_permissions=True)
				counts["clients"] += 1
		elif code.startswith("401"):
			if not frappe.db.exists("Fournisseur", {"account": coa_name}):
				if not dry_run:
					fname = label
					if frappe.db.exists("Fournisseur", {"fournisseur_name": fname}):
						fname = f"{label[:120]} ({code})"
					frappe.get_doc(
						{
							"doctype": "Fournisseur",
							"account": coa_name,
							"fournisseur_name": fname,
							"tax_id": tax_id,
						}
					).insert(ignore_permissions=True)
				counts["fournisseurs"] += 1

	return counts


def _sync_journals(
	journals_raw: list[dict[str, Any]],
	extra_journal_codes: set[str],
	dry_run: bool,
) -> int:
	created = 0
	seen: dict[str, dict[str, str]] = {}

	for j in journals_raw or []:
		code = cstr(j.get("code") or "").strip()
		if not code:
			continue
		fam = cstr(j.get("famille") or (j.get("familleJournal") or {}).get("code") or "").strip().upper()
		jtype = JOURNAL_TYPE_BY_FAMILLE.get(fam) or JOURNAL_TYPE_BY_FAMILLE.get(code.upper(), "Operations Diverses")
		seen[code] = {
			"journal_code": code,
			"journal_name": cstr(j.get("libelle") or code).strip()[:140] or code,
			"journal_type": jtype,
		}

	for code in extra_journal_codes:
		clean = cstr(code or "").strip()
		if clean and clean not in seen:
			seen[clean] = {
				"journal_code": clean,
				"journal_name": clean,
				"journal_type": JOURNAL_TYPE_BY_FAMILLE.get(clean.upper(), "Operations Diverses"),
			}

	for code, payload in seen.items():
		if frappe.db.exists("Journal", code):
			continue
		if not dry_run:
			frappe.get_doc({"doctype": "Journal", **payload}).insert(ignore_permissions=True)
		created += 1

	return created


def _sync_treasury_ops(
	entreprise: str,
	treso_raw: list[dict[str, Any]],
	dry_run: bool,
) -> tuple[dict[str, str], int]:
	type_plan = frappe.db.get_value("Entreprise", entreprise, "type_plan_comptable") or "Societe"
	lookup: dict[str, str] = {}
	for row in frappe.get_all(
		"Operation Tresorerie",
		filters={"type_plan": type_plan},
		fields=["name", "libelle"],
	):
		if row.libelle:
			lookup[row.libelle.strip().lower()] = row.name

	created = 0
	for idx, op in enumerate(treso_raw or [], start=1):
		libelle = cstr(op.get("operationLibelle") or op.get("libelle") or "").strip()
		code = cstr(op.get("operationCode") or "").strip()
		if not libelle:
			continue
		cat_raw = cstr(op.get("categorie") or op.get("typeFlux") or "Exploitation").strip().lower()
		if "invest" in cat_raw:
			categorie = "Investissement"
		elif "financ" in cat_raw:
			categorie = "Financement"
		else:
			categorie = "Exploitation"

		name = lookup.get(libelle.lower())
		if not name:
			if dry_run:
				name = f"OPT-PREVIEW-{idx}"
			else:
				doc = frappe.get_doc(
					{
						"doctype": "Operation Tresorerie",
						"libelle": libelle[:140],
						"categorie": categorie,
						"type_plan": type_plan,
						"visible": 0 if op.get("locked") else 1,
						"ordre": cint(op.get("ordre") or idx),
					}
				)
				doc.insert(ignore_permissions=True)
				name = doc.name
			lookup[libelle.lower()] = name
			created += 1
		if code:
			lookup[f"code:{code.upper()}"] = name

	return lookup, created


def _sync_dm_config(
	entreprise: str,
	dm_familles: list[dict[str, Any]],
	dm_rubriques: list[dict[str, Any]],
	account_by_number: dict[str, str],
	dry_run: bool,
) -> dict[str, int]:
	stats = {"familles": 0, "rubriques": 0}
	if not dm_familles and not dm_rubriques:
		return stats

	fam_by_code: dict[str, str] = {}
	for f in dm_familles or []:
		code_num = cint(f.get("code") or 0)
		fam_code = cstr(f.get("familleCode") or f.get("code") or "").strip()
		if not code_num:
			# Try extracting numeric part from e.g. F1
			digits = re.sub(r"\D", "", fam_code)
			code_num = cint(digits)
		if not code_num:
			continue
		name = f"{entreprise}-F{code_num}"
		fam_by_code[str(code_num)] = name
		fam_by_code[f"F{code_num}"] = name
		if fam_code:
			fam_by_code[fam_code] = name
		if not frappe.db.exists("Famille Declaration", name):
			if not dry_run:
				frappe.get_doc(
					{
						"doctype": "Famille Declaration",
						"entreprise": entreprise,
						"code": code_num,
						"famille_code": fam_code or f"F{code_num}",
						"libelle": cstr(f.get("libelle") or fam_code)[:140],
						"inclus": 1 if f.get("inclus", True) else 0,
						"exclusion_reason": "" if f.get("inclus", True) else "Exclue dans Axeane",
					}
				).insert(ignore_permissions=True)
			stats["familles"] += 1

	for r in dm_rubriques or []:
		code = cstr(r.get("code") or "").strip()
		if not code:
			continue
		name = f"{entreprise}-{code}"
		if frappe.db.exists("Rubrique Declaration", name):
			continue
		fam_key = code.split("_")[0] if "_" in code else ""
		fam_name = fam_by_code.get(fam_key) or fam_by_code.get(re.sub(r"\D", "", fam_key))
		if not fam_name:
			continue

		if dry_run:
			stats["rubriques"] += 1
			continue

		raw = r.get("raw") or r
		tc_brut = cstr(raw.get("typeCalculMontantBrut") or "COMPTE").upper()
		if tc_brut not in ("COMPTE", "RETENU_TAUX", "FIXE"):
			tc_brut = "COMPTE"
		tc_ret = cstr(raw.get("typeCalculRetenu") or "COMPTE").upper()
		if tc_ret not in ("COMPTE", "BRUT_TAUX", "FIXE"):
			tc_ret = "COMPTE"

		comptes_brut = [
			{"compte_de": account_by_number[c]}
			for c in (r.get("comptes_brut") or [])
			if c in account_by_number
		]
		comptes_retenu = [
			{"compte_de": account_by_number[c]}
			for c in (r.get("comptes_retenu") or [])
			if c in account_by_number
		]

		frappe.get_doc(
			{
				"doctype": "Rubrique Declaration",
				"entreprise": entreprise,
				"famille": fam_name,
				"code": code,
				"libelle": cstr(r.get("libelle") or code)[:140],
				"taux": flt(r.get("taux") or 0),
				"actif": 1,
				"type_calcul_brut": tc_brut,
				"sens_brut": "CREDIT" if tc_brut == "COMPTE" else "",
				"comptes_brut": comptes_brut,
				"type_calcul_retenu": tc_ret,
				"sens_retenu": "CREDIT" if tc_ret == "COMPTE" else "",
				"comptes_retenu": comptes_retenu,
			}
		).insert(ignore_permissions=True)
		stats["rubriques"] += 1

	return stats


def _sync_pieces(
	entreprise: str,
	exercice: str,
	pieces_raw: list[dict[str, Any]],
	dry_run: bool,
	warnings: list[str],
) -> tuple[dict[str, tuple[str, str]], int]:
	"""Create Facturation documents from Axeane PieceComptable objects."""
	piece_by_id: dict[str, tuple[str, str]] = {}
	created = 0

	for p in pieces_raw or []:
		raw = p.get("raw") or p
		type_piece = cstr(p.get("type_piece") or raw.get("typePiece") or "").upper()
		dt = FACTURATION_DOCTYPE_BY_TYPE_PIECE.get(type_piece)
		if not dt:
			continue

		ref_num = cstr(p.get("identifiant") or raw.get("identifiant") or "").strip()[:140]
		posting_date = _to_iso_date(p.get("date_piece") or raw.get("datePiece"))
		axeane_pid = cstr(p.get("piece_comptable_id") or raw.get("pieceComptableId") or "")
		file_name = cstr(p.get("original_file_name") or raw.get("originalFileName") or "").strip()

		filters: dict[str, Any] = {"entreprise": entreprise, "exercice": exercice}
		if ref_num:
			filters["reference_number"] = ref_num
		if posting_date:
			filters["posting_date"] = posting_date
		existing_name = frappe.db.get_value(dt, filters, "name") if ref_num else None

		if existing_name:
			if axeane_pid:
				piece_by_id[axeane_pid] = (dt, existing_name)
			continue

		if dry_run:
			created += 1
			continue

		statut_raw = cstr(p.get("statut") or raw.get("statut") or "").upper()
		status_val = "Processed" if statut_raw == "COMPTABILISE" else ("Rejected" if statut_raw == "REJETE" else "Pending")
		ocr_raw = cstr(p.get("status_ocr") or raw.get("statusOcr") or "").upper()
		ocr_val = "Termine" if "TERMIN" in ocr_raw else ("En cours" if "COURS" in ocr_raw or "ATTENTE" in ocr_raw else "Non traite")

		doc = frappe.get_doc(
			{
				"doctype": dt,
				"entreprise": entreprise,
				"exercice": exercice,
				"posting_date": posting_date or getdate(),
				"reference_number": ref_num,
				"status": status_val,
				"ocr_status": ocr_val,
				"description": cstr(raw.get("description") or "")[:500],
				"file_name": file_name,
			}
		)
		doc.insert(ignore_permissions=True)

		pdf_b64 = p.get("pdf_base64")
		if pdf_b64:
			try:
				pdf_bytes = base64.b64decode(pdf_b64)
				fname = file_name or f"{doc.name}.pdf"
				if not fname.lower().endswith(".pdf"):
					fname += ".pdf"
				file_doc = save_file(fname, pdf_bytes, dt, doc.name, is_private=1)
				frappe.db.set_value(dt, doc.name, "attachment", file_doc.file_url, update_modified=False)
			except Exception as exc:
				warnings.append(f"PDF attach failed for {dt} {doc.name}: {exc}")

		if axeane_pid:
			piece_by_id[axeane_pid] = (dt, doc.name)
		created += 1

	return piece_by_id, created


def _sync_exercice_ledger(
	entreprise: str,
	exercice: str,
	annee: int,
	gl_rows: list[dict[str, Any]],
	account_by_number: dict[str, str],
	treso_lookup: dict[str, str],
	replace_ledger: bool,
	materialize: bool,
	dry_run: bool,
	warnings: list[str],
) -> dict[str, Any]:
	if not gl_rows:
		return {"rows_inserted": 0, "materialized": None}

	context = {"entreprise": entreprise, "exercice": exercice}
	batch = f"AXEANE-{entreprise}-{annee}"

	if replace_ledger and not dry_run:
		if any_row_locked_by_filter({"entreprise": entreprise, "exercice": exercice, "import_batch": ("is", "set")}):
			frappe.throw(_("Des ecritures importees sont verrouillees par une declaration cloturee pour {0}.").format(exercice))
		flagged = flagged_linked_rows(context)
		if flagged:
			frappe.throw(
				_("Impossible de remplacer l'import {0}: {1} ligne(s) deja lettree(s) ou pointee(s).").format(
					exercice, len(flagged)
				)
			)
		existing_rows = frappe.get_all(
			LEDGER_DOCTYPE,
			filters={"entreprise": entreprise, "exercice": exercice, "import_batch": ("like", "AXEANE-%")},
			pluck="name",
		)
		if existing_rows:
			frappe.db.delete(LEDGER_DOCTYPE, {"name": ("in", existing_rows)})
		delete_imported_entries(context)

	now = now_datetime()
	user = frappe.session.user
	fields = [
		"name",
		"creation",
		"modified",
		"modified_by",
		"owner",
		"docstatus",
		"idx",
		"posting_date",
		"mois",
		"annee",
		"journal",
		"mvt",
		"account",
		"libelle",
		"debit",
		"credit",
		"ref_doc",
		"entreprise",
		"exercice",
		"devise",
		"tresorerie",
		"lettrage",
		"lettrage_status",
		"pointe",
		"source_entry_doctype",
		"source_entry",
		"source_doctype",
		"source_name",
		"import_batch",
	]

	values = []
	skipped = 0
	for index, row in enumerate(gl_rows, start=1):
		acc_code = re.sub(r"\s+", "", cstr(row.get("dernierCompte") or row.get("compte") or ""))
		acc_name = account_by_number.get(acc_code)
		if not acc_name:
			skipped += 1
			continue

		p_date_str = _to_iso_date(row.get("datePiece") or row.get("dateOperation") or row.get("date"))
		if not p_date_str:
			skipped += 1
			continue
		p_date = getdate(p_date_str)

		journal = cstr(row.get("journalCode") or row.get("journal") or "OD").strip()
		mvt_raw = cstr(row.get("numMvt") or row.get("mvt") or "").strip()
		if not mvt_raw:
			mvt_raw = f"{journal}-{p_date.year}-{index:05d}"

		treso_name = ""
		t_lib = cstr(row.get("tresorerieLibelle") or "").strip().lower()
		t_code = cstr(row.get("tresorerieCode") or "").strip().upper()
		if t_lib and t_lib in treso_lookup:
			treso_name = treso_lookup[t_lib]
		elif t_code and f"code:{t_code}" in treso_lookup:
			treso_name = treso_lookup[f"code:{t_code}"]

		lettrage = cstr(row.get("lettrage") or "").strip()
		lettrage_status = "Lettre" if lettrage else "Non lettre"

		values.append(
			(
				frappe.generate_hash(length=10),
				now,
				now,
				user,
				user,
				0,
				index,
				p_date,
				p_date.month,
				p_date.year,
				journal,
				mvt_raw,
				acc_name,
				cstr(row.get("extraLibelle") or row.get("libelle") or "")[:255],
				flt(row.get("debit"), 3),
				flt(row.get("credit"), 3),
				cstr(row.get("piece") or row.get("ref_doc") or "")[:140],
				entreprise,
				exercice,
				cstr(row.get("devise") or "TND")[:10] or "TND",
				treso_name,
				lettrage,
				lettrage_status,
				0,
				"",
				"",
				"",
				"",
				batch,
			)
		)

	if skipped:
		warnings.append(f"Exercice {annee}: {skipped} ligne(s) GL ignorée(s) (compte ou date manquant).")

	if dry_run:
		preview_rows = []
		for index, row in enumerate(gl_rows, start=1):
			acc_code = re.sub(r"\s+", "", cstr(row.get("dernierCompte") or row.get("compte") or ""))
			if acc_code not in account_by_number:
				continue
			p_date_str = _to_iso_date(row.get("datePiece") or row.get("dateOperation") or row.get("date"))
			if not p_date_str:
				continue
			j = cstr(row.get("journalCode") or row.get("journal") or "OD").strip()
			m = cstr(row.get("numMvt") or row.get("mvt") or f"{j}-{p_date_str[:4]}-{index:05d}").strip()
			preview_rows.append({"journal": j, "mvt": m, "account_number": acc_code})
		j_types = {j.journal_code: j.journal_type for j in frappe.get_all("Journal", fields=["journal_code", "journal_type"])}
		created_preview = {PAYABLE_DOCTYPE: 0, RECEIVABLE_DOCTYPE: 0, TREASURY_DOCTYPE: 0}
		for (j, _m), grp in group_imported_rows(preview_rows).items():
			dt = classify_group(j_types.get(j, ""), grp)
			created_preview[dt] = created_preview.get(dt, 0) + 1
		return {"rows_inserted": len(values), "materialized": {"dry_run": 1, "rows_total": len(values), "created": created_preview}}

	if values:
		frappe.db.bulk_insert(LEDGER_DOCTYPE, fields=fields, values=values, chunk_size=1000)

	mat_result = None
	if materialize and values:
		prev_ent = frappe.defaults.get_user_default(ENTREPRISE_DEFAULT)
		prev_ex = frappe.defaults.get_user_default(EXERCICE_DEFAULT)
		try:
			frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, entreprise)
			frappe.defaults.set_user_default(EXERCICE_DEFAULT, exercice)
			mat_result = _run_materialization(context, dry_run=0, split_multiref=False)
		finally:
			frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, prev_ent or "")
			frappe.defaults.set_user_default(EXERCICE_DEFAULT, prev_ex or "")

	return {"rows_inserted": len(values), "materialized": mat_result, "batch": batch}


@frappe.whitelist()
def sync_axeane_bundle(
	bundle: dict | str,
	replace_ledger: int = 1,
	materialize: int = 1,
	dry_run: int = 0,
	sync_master: int = 1,
	sync_tiers: int = 1,
) -> dict[str, Any]:
	"""Idempotently import a complete Axeane company bundle into ERPNext."""
	_check_permissions()
	data = json.loads(bundle) if isinstance(bundle, str) else (bundle or {})
	if not isinstance(data, dict):
		frappe.throw(_("Le bundle Axeane doit être un objet JSON."))

	dry = bool(cint(dry_run))
	replace = bool(cint(replace_ledger))
	do_mat = bool(cint(materialize))
	warnings: list[str] = []

	company_payload = data.get("company") or {}
	entreprise, ent_action = _sync_entreprise(company_payload, warnings, dry, sync_master=bool(cint(sync_master)))

	exercices_raw = data.get("exercices") or []
	ex_map, to_close, exercice_dates = _sync_exercices(entreprise, exercices_raw, dry)

	# Collect any accounts referenced in GL rows even if missing from accounts list
	extra_accounts: dict[str, str] = {}
	extra_journals: set[str] = set()
	for ex_bundle in data.get("exercice_data") or []:
		for row in ex_bundle.get("grand_livre") or []:
			c = cstr(row.get("dernierCompte") or row.get("compte") or "").strip()
			if c:
				extra_accounts[c] = cstr(row.get("dernierCompteLibelle") or row.get("libelleCompte") or c)
			j = cstr(row.get("journalCode") or row.get("journal") or "").strip()
			if j:
				extra_journals.add(j)

	accounts_raw = data.get("accounts") or []
	account_by_number, acc_inserted = _sync_accounts(entreprise, accounts_raw, extra_accounts, dry)

	prev_ent = frappe.defaults.get_user_default(ENTREPRISE_DEFAULT)
	prev_ex = frappe.defaults.get_user_default(EXERCICE_DEFAULT)
	tiers_counts = {"clients": 0, "fournisseurs": 0}
	treso_created = 0
	dm_stats = {"familles": 0, "rubriques": 0}
	pieces_created = 0
	ledger_results: list[dict[str, Any]] = []

	try:
		if not dry:
			frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, entreprise)
			if to_close:
				frappe.defaults.set_user_default(EXERCICE_DEFAULT, to_close[0][0])

		tiers_counts = _sync_tiers(entreprise, accounts_raw, account_by_number, dry, sync_tiers=bool(cint(sync_tiers)))
		journals_created = _sync_journals(data.get("journals") or [], extra_journals, dry)
		treso_lookup, treso_created = _sync_treasury_ops(entreprise, data.get("treasury_ops") or [], dry)
		dm_stats = _sync_dm_config(
			entreprise,
			data.get("dm_familles") or [],
			data.get("dm_rubriques") or [],
			account_by_number,
			dry,
		)

		for ex_bundle in data.get("exercice_data") or []:
			ex_id = cstr(ex_bundle.get("exercice_id") or "")
			annee = cint(ex_bundle.get("annee") or 0)
			ex_info = ex_map.get(f"id:{ex_id}") or ex_map.get(f"year:{annee}")
			if not ex_info:
				warnings.append(f"Exercice introuvable pour id={ex_id}, annee={annee}; ignoré.")
				continue

			ex_name = ex_info["name"]
			if not dry:
				frappe.defaults.set_user_default(EXERCICE_DEFAULT, ex_name)

			_, p_count = _sync_pieces(
				entreprise,
				ex_name,
				ex_bundle.get("pieces") or [],
				dry,
				warnings,
			)
			pieces_created += p_count

			gl_res = _sync_exercice_ledger(
				entreprise=entreprise,
				exercice=ex_name,
				annee=ex_info["annee"],
				gl_rows=ex_bundle.get("grand_livre") or [],
				account_by_number=account_by_number,
				treso_lookup=treso_lookup,
				replace_ledger=replace,
				materialize=do_mat,
				dry_run=dry,
				warnings=warnings,
			)
			ledger_results.append({"exercice": ex_name, "annee": ex_info["annee"], **gl_res})

		if not dry:
			for ex_name, is_closed in to_close:
				if is_closed:
					frappe.db.set_value("Exercice", ex_name, "status", "Cloture", update_modified=False)
			frappe.db.commit()
	finally:
		frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, prev_ent or "")
		frappe.defaults.set_user_default(EXERCICE_DEFAULT, prev_ex or "")

	return {
		"ok": True,
		"dry_run": cint(dry),
		"entreprise": entreprise,
		"entreprise_action": ent_action,
		"exercices": len(to_close),
		"exercice_dates": exercice_dates,
		"accounts_inserted": acc_inserted,
		"clients_created": tiers_counts["clients"],
		"fournisseurs_created": tiers_counts["fournisseurs"],
		"journals_created": journals_created,
		"treasury_ops_created": treso_created,
		"dm_familles_created": dm_stats["familles"],
		"dm_rubriques_created": dm_stats["rubriques"],
		"pieces_created": pieces_created,
		"ledger": ledger_results,
		"warnings": warnings,
	}


def import_bundle_file(
	json_path: str,
	replace_ledger: int = 1,
	materialize: int = 1,
	dry_run: int = 0,
) -> dict[str, Any]:
	"""Bench-execute friendly wrapper: import one JSON bundle file from disk."""
	path = Path(json_path).expanduser().resolve()
	if not path.is_file():
		frappe.throw(_("Fichier introuvable: {0}").format(str(path)))
	data = json.loads(path.read_text(encoding="utf-8"))
	return sync_axeane_bundle(
		data,
		replace_ledger=replace_ledger,
		materialize=materialize,
		dry_run=dry_run,
	)


def import_bundle_dir(
	dir_path: str,
	replace_ledger: int = 1,
	materialize: int = 1,
	dry_run: int = 0,
) -> list[dict[str, Any]]:
	"""Bench-execute friendly wrapper: import all *.json bridge bundles in a directory."""
	folder = Path(dir_path).expanduser().resolve()
	if not folder.is_dir():
		frappe.throw(_("Repertoire introuvable: {0}").format(str(folder)))
	results = []
	for file_path in sorted(folder.glob("axeane_bridge_*.json")):
		results.append(
			import_bundle_file(
				str(file_path),
				replace_ledger=replace_ledger,
				materialize=materialize,
				dry_run=dry_run,
			)
		)
	return results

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

TAX_PERCENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
# Balance/settlement/carryover tax accounts that represent a payable balance,
# carryover credit, or liquidation rather than a reusable tax rate model.
NON_MODEL_TAX_CODES = {
	"434200",  # Acomptes provisionnels
	"434210",  # Trop percu
	"434300",  # Impot a liquider
	"436510",  # TVA a payer
	"436520",  # TCL a payer
	"436670",  # Credit de TVA a reporter
	"436671",  # TVA a regulariser
	"437000",  # Autres impots, taxes et versements assimiles
	"437500",  # REG DMI
}
GENERIC_RS_KEYWORDS = (
	"SALAIRE",
	"HONORAIRE",
	"LOYER",
	"CSS",
	"DIVIDENDE",
	"PENSION",
	"MARCHE",
	"TVA",
	"CLT",
	"CLIENT",
	"BENEF",
	"INTERET",
	"COMMISSION",
	"REDEVANCE",
	"GERANT",
)


def parse_tax_account(code: str, label: str) -> dict[str, Any] | None:
	"""Classify an Axeane named tax account into Modele Taxe fields.

	Axeane does not use a structured tax-template system on ledger entries and
	instead encodes tax types and rates directly in account names (e.g.
	"436600 TVA DECTUBLE 19%", "436719 TVA COLLECTE 19%", "432110 RS/CSS 1%").

	Returns None for non-tax accounts, settlement/carryover balance accounts, or
	individual supplier RS sub-accounts (432xxx) without a rate/generic keyword.
	"""
	clean_code = re.sub(r"\s+", "", cstr(code or ""))
	clean_label = re.sub(r"\s+", " ", cstr(label or "")).strip()
	if not clean_code or not clean_code.isdigit() or len(clean_code) <= 3:
		return None
	if clean_code in NON_MODEL_TAX_CODES:
		return None

	up = clean_label.upper()
	# Normalize common Axeane spelling variants (e.g. "DECTUBLE", "COLLECTEE")
	up_norm = up.replace("É", "E").replace("È", "E").replace("Ê", "E").replace("À", "A")

	m_rate = TAX_PERCENT_RE.search(up_norm)
	taux = float(m_rate.group(1).replace(",", ".")) if m_rate else 0.0

	# Skip non-tax accounts unless code/label is explicitly a tax account
	is_tva = clean_code.startswith(("4366", "4367")) or "TVA" in up_norm
	is_timbre = clean_code.startswith("6654") or "TIMBRE" in up_norm
	is_fodec = "FODEC" in up_norm
	is_rs = (
		clean_code.startswith(("432", "4341", "434204"))
		or "RETENUE" in up_norm
		or re.search(r"\bRS\b|RS/", up_norm) is not None
		or "CSS" in up_norm
	)
	is_other_tax = (
		clean_code in ("436000", "437502", "661100", "661200", "665210")
		or "TCL" in up_norm
		or "FOPROLOS" in up_norm
		or re.search(r"\bTFP\b", up_norm) is not None
		or (clean_code.startswith(("436", "437")) and taux > 0)
	)

	if not (is_tva or is_timbre or is_fodec or is_rs or is_other_tax):
		return None

	if is_tva and ("RS" in up_norm or "RETENUE" in up_norm):
		sens = "Vente" if any(k in up_norm for k in ("VTE", "VENT", "CLT", "CLIENT")) else "Achat"
		return {
			"type_taxe": "Retenue a la source",
			"charge_type": "On Net Total",
			"taux": taux,
			"montant": 0.0,
			"deductible": 0,
			"sens": sens,
			"label": clean_label or clean_code,
		}

	if is_tva:
		if any(k in up_norm for k in ("DEDU", "DECTU", "ACHAT")) or clean_code.startswith("4366"):
			sens, ded = "Achat", 1
		elif any(k in up_norm for k in ("COLLEC", "VENT", "VTE")) or clean_code.startswith("4367"):
			sens, ded = "Vente", 0
		else:
			sens, ded = "Achat et Vente", 0
		return {
			"type_taxe": "TVA",
			"charge_type": "On Net Total",
			"taux": taux,
			"montant": 0.0,
			"deductible": ded,
			"sens": sens,
			"label": clean_label or clean_code,
		}

	if is_timbre:
		return {
			"type_taxe": "Timbre fiscal",
			"charge_type": "Actual",
			"taux": 0.0,
			"montant": 1.0 if "TIMBRE" in up_norm else 0.0,
			"deductible": 0,
			"sens": "Vente",
			"label": clean_label or clean_code,
		}

	if is_fodec:
		return {
			"type_taxe": "FODEC",
			"charge_type": "On Net Total",
			"taux": taux or 1.0,
			"montant": 0.0,
			"deductible": 0,
			"sens": "Achat et Vente",
			"label": clean_label or clean_code,
		}

	if is_rs:
		# Skip individual supplier RS sub-accounts (e.g. 432001 RS/ARTES GROS)
		# that carry neither a % rate nor a generic RS category keyword.
		if (
			clean_code.startswith("432")
			and clean_code != "432000"
			and taux == 0.0
			and not any(k in up_norm for k in GENERIC_RS_KEYWORDS)
		):
			return None
		sens = "Vente" if (clean_code == "434204" or any(k in up_norm for k in ("CLT", "CLIENT", "VTE", "VENT"))) else "Achat"
		return {
			"type_taxe": "Retenue a la source",
			"charge_type": "On Net Total",
			"taux": taux,
			"montant": 0.0,
			"deductible": 0,
			"sens": sens,
			"label": clean_label or clean_code,
		}

	# Other tax (TCL, TFP, FOPROLOS, REGL FRS 1%, etc.)
	return {
		"type_taxe": "Autre",
		"charge_type": "On Net Total",
		"taux": taux,
		"montant": 0.0,
		"deductible": 0,
		"sens": "Achat",
		"label": clean_label or clean_code,
	}


def _extract_account_code(raw: dict[str, Any]) -> str:
	for key in ("dernierCompte", "account_number", "numeroCompte", "compte", "compteCode"):
		val = raw.get(key)
		if isinstance(val, dict):
			val = val.get("dernierCompte") or val.get("code") or val.get("numeroCompte")
		clean = re.sub(r"\s+", "", cstr(val or ""))
		if clean and clean.isdigit():
			return clean
	cc = raw.get("compteComptable") or raw.get("compte")
	if isinstance(cc, dict):
		clean = re.sub(r"\s+", "", cstr(cc.get("dernierCompte") or cc.get("code") or ""))
		if clean and clean.isdigit():
			return clean
	return ""


def _unlock_account_if_standard(coa_name: str, dry_run: bool) -> None:
	"""Unlock a Chart of Account leaf so validate_tiers_account permits binding."""
	if not coa_name or dry_run:
		return
	meta = frappe.db.get_value("Chart of Account", coa_name, ["is_group", "is_standard"], as_dict=True)
	if meta and not cint(meta.is_group) and cint(meta.is_standard):
		frappe.db.set_value("Chart of Account", coa_name, "is_standard", 0, update_modified=False)


def _upsert_entity_via_api(
	entity_type: str,
	payload: dict[str, Any],
	coa_name: str = "",
	existing_name: str = "",
) -> dict[str, Any]:
	"""Create or update Client/Fournisseur/Banque/Modele Taxe via our comptes_api."""
	from erpnext.custom_modules.organization.comptes_api import save_entity_record

	data = dict(payload)
	if coa_name:
		data["link_existing_account"] = 1
		data["account"] = coa_name
		if existing_name:
			# comptes_api._apply_account_fields overwrites these on non-standard accounts
			acc = frappe.db.get_value(
				"Chart of Account",
				coa_name,
				["account_number", "account_name", "classe", "parent_chart_of_account", "sens", "disabled"],
				as_dict=True,
			)
			if acc:
				data.setdefault("account_number", acc.account_number)
				data.setdefault("account_name", acc.account_name)
				data.setdefault("classe", acc.classe)
				data.setdefault("parent_chart_of_account", acc.parent_chart_of_account or "")
				data.setdefault("sens", acc.sens)
				data.setdefault("disabled", cint(acc.disabled))
		else:
			data.setdefault("create_account", 0)
	else:
		data["link_existing_account"] = 0
		data["create_account"] = 0

	return save_entity_record(entity_type, data, record_name=existing_name or None)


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
		# Custom auxiliary / bank / tax accounts must remain unlocked (is_standard=0)
		# so Client/Fournisseur/Banque/Modele Taxe can bind via validate_tiers_account.
		is_aux = (
			info["type_compte"] == "AUXILIAIRE"
			or (not is_grp and len(code) > 3 and code.startswith(("401", "411", "532")))
			or (not is_grp and parse_tax_account(code, info["libelle"]) is not None)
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
	tiers_novia: list[dict[str, Any]] | None = None,
	tiers_comptable: list[dict[str, Any]] | None = None,
	warnings: list[str] | None = None,
) -> dict[str, int]:
	counts = {"clients": 0, "fournisseurs": 0, "updated": 0}
	if not sync_tiers:
		return counts

	meta_by_code: dict[str, dict[str, str]] = {}
	for src_list in (accounts_raw or [], tiers_comptable or [], tiers_novia or []):
		for item in src_list:
			if not isinstance(item, dict):
				continue
			code = _extract_account_code(item)
			if not code:
				continue
			entry = meta_by_code.setdefault(code, {"label": "", "tax_id": ""})
			lbl = cstr(
				item.get("raisonSociale")
				or item.get("libelle")
				or item.get("nom")
				or item.get("dernierCompteLibelle")
				or ""
			).strip()[:140]
			if lbl and (not entry["label"] or src_list is not accounts_raw):
				entry["label"] = lbl
			tax = cstr(
				item.get("matriculeFiscale")
				or item.get("matriculeFiscal")
				or item.get("matFiscal")
				or item.get("taxId")
				or item.get("numeroIf")
				or ""
			).strip()[:140]
			if tax:
				entry["tax_id"] = tax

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
			if not coa_meta or cint(coa_meta.is_group):
				continue
			if cint(coa_meta.is_standard):
				_unlock_account_if_standard(coa_name, dry_run=False)
			default_label = coa_meta.account_name or code
		else:
			default_label = code

		info = meta_by_code.get(code) or {}
		label = (info.get("label") or default_label).strip()[:140] or code
		tax_id = info.get("tax_id") or ""

		dt = "Client" if code.startswith("411") else "Fournisseur"
		name_field = "client_name" if dt == "Client" else "fournisseur_name"
		counter_key = "clients" if dt == "Client" else "fournisseurs"
		existing = frappe.db.get_value(dt, {"account": coa_name}, ["name", "tax_id"], as_dict=True)

		if existing:
			if tax_id and not cstr(existing.tax_id or "").strip():
				if not dry_run:
					try:
						_upsert_entity_via_api(
							dt,
							{"entity_name": existing.name, "tax_id": tax_id},
							coa_name=coa_name,
							existing_name=existing.name,
						)
					except Exception as exc:
						if warnings is not None:
							warnings.append(f"{dt} {existing.name} ({code}): mise à jour tax_id ignorée ({exc})")
				counts["updated"] += 1
			continue

		if not dry_run:
			entity_name = label
			if frappe.db.exists(dt, {name_field: entity_name}):
				entity_name = f"{label[:120]} ({code})"
			try:
				_upsert_entity_via_api(
					dt,
					{"entity_name": entity_name, "tax_id": tax_id},
					coa_name=coa_name,
				)
				counts[counter_key] += 1
			except Exception as exc:
				if warnings is not None:
					warnings.append(f"{dt} {entity_name} ({code}): création ignorée ({exc})")
		else:
			counts[counter_key] += 1

	return counts


def _sync_tax_models(
	entreprise: str,
	tax_rates_raw: list[dict[str, Any]],
	accounts_raw: list[dict[str, Any]],
	account_by_number: dict[str, str],
	dry_run: bool,
	warnings: list[str],
) -> dict[str, int]:
	"""Create/update Modele Taxe records via comptes_api from both Axeane
	/taux_taxe and named tax accounts (4366*, 4367*, 432*, 434*, 6654*, etc.)."""
	stats = {"created": 0, "updated": 0, "skipped_rs_tiers": 0}
	acc_labels: dict[str, str] = {}
	for acc in accounts_raw or []:
		if not isinstance(acc, dict):
			continue
		code = _extract_account_code(acc)
		if code:
			acc_labels[code] = cstr(acc.get("libelle") or acc.get("dernierCompteLibelle") or code).strip()

	handled_accounts: set[str] = set()

	def _apply_tax(
		title_base: str,
		coa_name: str,
		code: str,
		type_taxe: str,
		charge_type: str,
		taux: float,
		montant: float,
		deductible: int,
		tax_sens: str,
	) -> None:
		if coa_name and coa_name in handled_accounts:
			return
		if coa_name:
			handled_accounts.add(coa_name)
			_unlock_account_if_standard(coa_name, dry_run)

		existing_name = (
			frappe.db.get_value("Modele Taxe", {"account": coa_name}, "name")
			if coa_name
			else frappe.db.get_value("Modele Taxe", {"titre": title_base}, "name")
		)
		# Scope new titles per entreprise so multiple companies & seeded models never collide
		if existing_name:
			titre = existing_name
		else:
			titre = (
				f"{title_base[:95]} [{code}] - {entreprise}"[:140]
				if code
				else f"{title_base[:110]} - {entreprise}"[:140]
			)
			if frappe.db.exists("Modele Taxe", titre) and not coa_name:
				existing_name = titre

		payload = {
			"entity_name": titre,
			"type_taxe": type_taxe,
			"charge_type": charge_type,
			"taux": flt(taux),
			"montant": flt(montant),
			"deductible": cint(deductible),
			"tax_sens": tax_sens,
			"par_defaut": 0,
			"entity_disabled": 0,
		}
		if dry_run:
			stats["updated" if existing_name else "created"] += 1
			return
		try:
			_upsert_entity_via_api("Modele Taxe", payload, coa_name=coa_name, existing_name=existing_name or "")
			stats["updated" if existing_name else "created"] += 1
		except Exception as exc:
			warnings.append(f"Modele Taxe '{titre}': {exc}")

	# 1) Explicit rates from Axeane /taux_taxe/getAllByEntrepriseNative/{eid}
	for tr in tax_rates_raw or []:
		if not isinstance(tr, dict):
			continue
		raw_rate = tr.get("taux")
		if raw_rate is None:
			raw_rate = tr.get("rate")
		if raw_rate is None:
			raw_rate = tr.get("valeur")
		if raw_rate is None:
			raw_rate = tr.get("pourcentage")
		rate = flt(raw_rate or 0)
		label = cstr(
			tr.get("libelle") or tr.get("designation") or tr.get("nom") or tr.get("code") or ""
		).strip()
		if not label:
			label = f"Taxe {rate:g}%"
		code = _extract_account_code(tr)
		coa_name = account_by_number.get(code, "") if code else ""
		parsed = parse_tax_account(code or "436999", label)
		if parsed:
			type_taxe = parsed["type_taxe"]
			charge_type = parsed["charge_type"]
			deductible = parsed["deductible"]
			tax_sens = parsed["sens"]
			montant = parsed["montant"]
			if not rate and parsed["taux"]:
				rate = parsed["taux"]
		else:
			up = label.upper()
			type_taxe = "FODEC" if "FODEC" in up else ("Timbre fiscal" if "TIMBRE" in up else ("Retenue a la source" if "RS" in up or "RETENUE" in up else "TVA"))
			charge_type = "Actual" if type_taxe == "Timbre fiscal" else "On Net Total"
			deductible = 1 if ("DEDU" in up or "DECTU" in up or "ACHAT" in up) else 0
			tax_sens = "Achat" if deductible else ("Vente" if ("COLLEC" in up or "VTE" in up or "VENT" in up) else "Achat et Vente")
			montant = 1.0 if type_taxe == "Timbre fiscal" and not rate else 0.0
		_apply_tax(label, coa_name, code, type_taxe, charge_type, rate, montant, deductible, tax_sens)

	# 2) Inferred tax models from Axeane named accounts (primary source in Kompta)
	all_codes = sorted(account_by_number.keys())
	for code in all_codes:
		if len(code) <= 3:
			continue
		if any(other != code and other.startswith(code) for other in all_codes):
			continue
		coa_name = account_by_number[code]
		if coa_name in handled_accounts:
			continue
		label = acc_labels.get(code) or ""
		if not label and not dry_run:
			label = cstr(frappe.db.get_value("Chart of Account", coa_name, "account_name") or code)
		parsed = parse_tax_account(code, label)
		if not parsed:
			if code.startswith("432") and code != "432000":
				stats["skipped_rs_tiers"] += 1
			continue
		_apply_tax(
			parsed["label"],
			coa_name,
			code,
			parsed["type_taxe"],
			parsed["charge_type"],
			parsed["taux"],
			parsed["montant"],
			parsed["deductible"],
			parsed["sens"],
		)

	if stats["skipped_rs_tiers"]:
		warnings.append(
			f"Entreprise {entreprise}: {stats['skipped_rs_tiers']} sous-compte(s) RS fournisseur (432xxx sans taux) ignoré(s) pour Modèle Taxe."
		)
	return stats


def _sync_banques(
	entreprise: str,
	accounts_raw: list[dict[str, Any]],
	account_by_number: dict[str, str],
	dry_run: bool,
	warnings: list[str],
) -> int:
	"""Create Banque records via comptes_api for 532* bank accounts, matching
	each to an unused Banque-type Journal."""
	acc_labels: dict[str, str] = {}
	for acc in accounts_raw or []:
		if isinstance(acc, dict):
			code = _extract_account_code(acc)
			if code:
				acc_labels[code] = cstr(acc.get("libelle") or acc.get("dernierCompteLibelle") or code).strip()

	devise = frappe.db.get_value("Entreprise", entreprise, "devise") or "TND"
	if not dry_run:
		used_journals = set(frappe.get_all("Banque", pluck="journal"))
		free_journals = [
			j
			for j in frappe.get_all(
				"Journal",
				filters={"journal_type": "Banque", "disabled": 0},
				fields=["name", "journal_code", "journal_name"],
				order_by="journal_code asc",
			)
			if j.name not in used_journals
		]
	else:
		free_journals = []

	created = 0
	all_codes = sorted(account_by_number.keys())
	for code in all_codes:
		if len(code) <= 3 or not code.startswith("532"):
			continue
		if any(other != code and other.startswith(code) for other in all_codes):
			continue
		coa_name = account_by_number[code]
		if frappe.db.exists("Banque", {"account": coa_name}):
			continue

		label = (acc_labels.get(code) or "").strip()
		if not label and not dry_run:
			label = cstr(frappe.db.get_value("Chart of Account", coa_name, "account_name") or code).strip()
		label = (label or code)[:140]

		if dry_run:
			created += 1
			continue

		# Pick best matching free Banque journal by token overlap (e.g. ATB -> ATB BANK)
		words = {w for w in re.split(r"[^A-Z0-9]+", label.upper()) if len(w) >= 2 and w not in ("BQ", "BANQUE", "BANK")}
		chosen = None
		for j in free_journals:
			j_tokens = {w for w in re.split(r"[^A-Z0-9]+", f"{j.journal_code} {j.journal_name}".upper()) if len(w) >= 2}
			if words & j_tokens:
				chosen = j
				break
		if not chosen and free_journals:
			chosen = free_journals[0]
		if not chosen:
			warnings.append(f"Banque {label} ({code}): aucun journal de type Banque libre disponible.")
			continue

		free_journals.remove(chosen)
		_unlock_account_if_standard(coa_name, dry_run=False)
		bank_name = label
		if frappe.db.exists("Banque", {"bank_name": bank_name}):
			bank_name = f"{label[:120]} ({code})"
		try:
			_upsert_entity_via_api(
				"Banque",
				{
					"entity_name": bank_name,
					"currency": devise,
					"journal": chosen.name,
					"entity_disabled": 0,
				},
				coa_name=coa_name,
			)
			created += 1
		except Exception as exc:
			warnings.append(f"Banque {bank_name} ({code}): {exc}")

	return created


def _sync_journal_models(
	entreprise: str,
	modeles_raw: list[dict[str, Any]],
	account_by_number: dict[str, str],
	dry_run: bool,
	warnings: list[str],
) -> int:
	"""Import Axeane Modèles d'écriture into Journal Model / Journal Model Line."""
	if not modeles_raw:
		return 0
	created = 0
	for m in modeles_raw:
		if not isinstance(m, dict):
			continue
		j_obj = m.get("journal") or {}
		j_code = cstr(
			j_obj.get("code") if isinstance(j_obj, dict) else (m.get("journalCode") or j_obj or "")
		).strip()
		model_name = cstr(m.get("libelle") or m.get("nom") or m.get("code") or "").strip()[:100]
		if not j_code or not model_name:
			continue
		if not dry_run and not frappe.db.exists("Journal", j_code):
			warnings.append(f"Journal Model '{model_name}': journal '{j_code}' introuvable.")
			continue
		if frappe.db.exists("Journal Model", {"journal": j_code, "model_name": model_name}):
			continue

		raw_lines = m.get("lignes") or m.get("modeleEcritureLignes") or m.get("ecritures") or []
		lines = []
		for ln in raw_lines if isinstance(raw_lines, list) else []:
			if not isinstance(ln, dict):
				continue
			code = _extract_account_code(ln)
			coa = account_by_number.get(code)
			if not coa:
				continue
			sens_raw = cstr(ln.get("sens") or ln.get("type") or "").upper()
			side = "Credit" if ("C" in sens_raw and "D" not in sens_raw) or flt(ln.get("credit")) > 0 else "Debit"
			lines.append(
				{
					"account": coa,
					"side": side,
					"libelle": cstr(ln.get("libelle") or "")[:140],
					"amount_source": "Manual",
				}
			)

		if dry_run:
			created += 1
			continue
		try:
			frappe.get_doc(
				{
					"doctype": "Journal Model",
					"journal": j_code,
					"model_name": model_name,
					"is_default": 0,
					"match_keyword": cstr(m.get("motCle") or "")[:100],
					"lines": lines,
				}
			).insert(ignore_permissions=True)
			created += 1
		except Exception as exc:
			warnings.append(f"Journal Model '{j_code}-{model_name}': {exc}")
	return created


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


FR_MONTHS_TO_NUM = {
	"JANVIER": "01",
	"FEVRIER": "02",
	"MARS": "03",
	"AVRIL": "04",
	"MAI": "05",
	"JUIN": "06",
	"JUILLET": "07",
	"AOUT": "08",
	"SEPTEMBRE": "09",
	"OCTOBRE": "10",
	"NOVEMBRE": "11",
	"DECEMBRE": "12",
}


def normalize_dm_month(raw: Any) -> str:
	"""Normalize Axeane DM month name or number to ERPNext '01'..'12'."""
	if raw is None:
		return ""
	if isinstance(raw, dict):
		raw = raw.get("value") or raw.get("code") or raw.get("libelle") or raw.get("mois")
	txt = cstr(raw or "").strip()
	if not txt:
		return ""
	if txt.isdigit():
		num = int(txt)
		# Axeane sometimes sends 0-indexed months inside JSON dicts; only 1..12 is unambiguous here
		if 1 <= num <= 12:
			return f"{num:02d}"
		return ""
	up = (
		txt.upper()
		.replace("É", "E")
		.replace("È", "E")
		.replace("Ê", "E")
		.replace("Û", "U")
		.replace("Ô", "O")
		.replace("À", "A")
	)
	if up in FR_MONTHS_TO_NUM:
		return FR_MONTHS_TO_NUM[up]
	for name, num in FR_MONTHS_TO_NUM.items():
		if up.startswith(name[:3]):
			return num
	return ""


def map_axeane_dm_calcul(raw_calc: dict[str, Any], status_map: dict[str, Any] | None = None) -> dict[str, Any] | None:
	"""Map an Axeane calculated DM record (plus optional detail payload) into
	ERPNext Declaration Transaction structure (ready for declaration_engine)."""
	if not isinstance(raw_calc, dict):
		return None
	detail = raw_calc.get("detail") if isinstance(raw_calc.get("detail"), dict) else raw_calc
	mois = normalize_dm_month(
		raw_calc.get("mois")
		or detail.get("mois")
		or raw_calc.get("month")
		or raw_calc.get("libelleMois")
	)
	if not mois:
		return None

	raw_type = cstr(raw_calc.get("typeDeclaration") or detail.get("typeDeclaration") or "").upper()
	type_decl = "Complementaire" if "COMPL" in raw_type else "Principale"

	status_hint = ""
	if isinstance(status_map, dict):
		for k, v in status_map.items():
			if normalize_dm_month(k) == mois:
				status_hint = cstr(v or "").upper()
				break

	depose_flag = bool(raw_calc.get("depose") or detail.get("depose"))
	statut_raw = cstr(
		raw_calc.get("statusDeclaration")
		or raw_calc.get("statut")
		or detail.get("statusDeclaration")
		or detail.get("statut")
		or status_hint
	).upper()
	if depose_flag or "DEPOS" in statut_raw:
		status = "Depose"
	elif "CLOTUR" in statut_raw:
		status = "Cloture"
	else:
		status = "Brouillon"

	raw_lines = None
	for key in (
		"calculDeclarationRubriques",
		"rubriquesCalcul",
		"listRubriqueCalcul",
		"rubriques",
		"lignes",
		"detailRubriques",
	):
		cand = detail.get(key)
		if isinstance(cand, list) and cand:
			raw_lines = cand
			break

	lines: list[dict[str, Any]] = []
	for ln in raw_lines or []:
		if not isinstance(ln, dict):
			continue
		rub_obj = ln.get("rubrique") or ln.get("rubriqueDeclarationMensuelle") or {}
		if not isinstance(rub_obj, dict):
			rub_obj = {}
		code = cstr(ln.get("code") or ln.get("rubriqueCode") or rub_obj.get("code") or "").strip()
		if not code:
			continue
		famille = cstr(ln.get("famille") or ln.get("familleCode") or (code.split("_")[0] if "_" in code else "")).strip()
		libelle = cstr(ln.get("libelle") or rub_obj.get("libelle") or code).strip()[:140]
		taux = flt(ln.get("taux") if ln.get("taux") is not None else (rub_obj.get("taux") or 0))
		montant_brut = flt(ln.get("montantBrut") if ln.get("montantBrut") is not None else (ln.get("base") or 0), 3)
		retenu = flt(ln.get("retenu") if ln.get("retenu") is not None else (ln.get("montantRetenu") or ln.get("montant") or 0), 3)
		retenu_th = flt(ln.get("retenuTheorique") or 0, 3)
		lines.append(
			{
				"code": code,
				"famille": famille,
				"libelle": libelle,
				"taux": taux,
				"montant_brut": montant_brut,
				"retenu": retenu,
				"retenu_theorique": retenu_th,
				"ecart_theorique": flt(retenu - retenu_th, 3) if retenu_th else 0.0,
				"nb_ecritures": cint(ln.get("nbEcritures") or len(ln.get("ecritures") or [])),
				"ecritures": "",
			}
		)

	raw_carry = detail.get("reportCreditAnterieur")
	if raw_carry is None:
		raw_carry = raw_calc.get("reportCreditAnterieur")
	if raw_carry is None:
		raw_carry = detail.get("creditAnterieur") or raw_calc.get("creditAnterieur") or 0.0
	carry_val = flt(raw_carry, 3)
	# ERPNext convention: negative report_credit_anterieur means credit carried forward
	if carry_val > 0 and "REPORT" in cstr(detail.get("sensReport") or "").upper():
		carry_val = -carry_val

	return {
		"mois": mois,
		"type_declaration": type_decl,
		"status": status,
		"report_credit_anterieur": carry_val,
		"lines": lines,
	}


def _sync_taux_tfp(entreprise: str, taux_tfp: Any, dry_run: bool) -> float | None:
	if taux_tfp is None:
		return None
	raw_val = taux_tfp.get("taux") if isinstance(taux_tfp, dict) else taux_tfp
	try:
		rate = float(raw_val)
	except (TypeError, ValueError):
		return None
	if rate <= 0:
		return None
	rub_name = f"{entreprise}-F2_1"
	if not dry_run and frappe.db.exists("Rubrique Declaration", rub_name):
		frappe.db.set_value("Rubrique Declaration", rub_name, "taux", rate, update_modified=False)
	return rate


def _sync_dm_declarations(
	entreprise: str,
	exercice: str,
	annee: int,
	dm_calculs: list[dict[str, Any]],
	status_map: dict[str, Any] | None,
	dry_run: bool,
	warnings: list[str],
) -> int:
	"""Adapt Axeane calculated DM declarations to ERPNext Declaration Transaction
	using declaration_engine.compute_totals() and honoring Brouillon -> Cloture -> Depose."""
	if not dm_calculs:
		return 0

	from erpnext.custom_modules.entries.declaration_engine import (
		STATUS_BROUILLON,
		compute_totals,
		render_rubriques_html,
		render_totaux_html,
	)

	mapped = []
	for raw in dm_calculs:
		item = map_axeane_dm_calcul(raw, status_map=status_map)
		if not item:
			continue
		if not item["lines"]:
			warnings.append(
				f"DM {annee}-{item['mois']}: aucune ligne de rubrique détaillée reçue d'Axeane; ignorée."
			)
			continue
		mapped.append(item)

	mapped.sort(key=lambda x: (x["mois"], 0 if x["type_declaration"] == "Principale" else 1))
	created = 0
	prev_credit_suivant: float | None = None

	for item in mapped:
		mois = item["mois"]
		type_decl = item["type_declaration"]
		name = f"DM-{exercice}-{mois}-{type_decl}"
		existing_status = frappe.db.get_value("Declaration Transaction", name, "status") if frappe.db.exists("Declaration Transaction", name) else None
		if existing_status in ("Cloture", "Depose"):
			if type_decl == "Principale":
				prev_credit_suivant = flt(frappe.db.get_value("Declaration Transaction", name, "credit_suivant") or 0, 3)
			continue

		credit_ant = -prev_credit_suivant if prev_credit_suivant is not None else item["report_credit_anterieur"]
		totals = compute_totals(item["lines"], credit_ant)
		if type_decl == "Principale":
			prev_credit_suivant = flt(totals["credit_suivant"], 3)

		if dry_run:
			created += 1
			continue

		try:
			values = {
				"entreprise": entreprise,
				"exercice": exercice,
				"mois": mois,
				"annee": annee,
				"type_declaration": type_decl,
				"status": STATUS_BROUILLON,
				"report_credit_anterieur": flt(credit_ant, 3),
				"avertissements": "Importée depuis Axeane Kompta (calculs adaptés à declaration_engine).",
				"rubriques_html": render_rubriques_html(item["lines"], []),
				"totaux_html": render_totaux_html(totals),
				**totals,
			}
			if existing_status:
				doc = frappe.get_doc("Declaration Transaction", name)
				doc.set("rubriques", [])
				for k, v in values.items():
					doc.set(k, v)
				for ln in item["lines"]:
					doc.append("rubriques", ln)
				doc.save(ignore_permissions=True)
			else:
				doc = frappe.get_doc({"doctype": "Declaration Transaction", **values, "rubriques": item["lines"]})
				doc.insert(ignore_permissions=True)

			if item["status"] in ("Cloture", "Depose"):
				frappe.db.set_value("Declaration Transaction", doc.name, "status", item["status"], update_modified=False)
			created += 1
		except Exception as exc:
			warnings.append(f"DM {name}: {exc}")

	return created


def _sync_dm_config(
	entreprise: str,
	dm_familles: list[dict[str, Any]],
	dm_rubriques: list[dict[str, Any]],
	account_by_number: dict[str, str],
	dry_run: bool,
	warnings: list[str] | None = None,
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
		if tc_brut == "COMPTE" and not comptes_brut:
			tc_brut = "FIXE"
			if warnings is not None:
				warnings.append(f"Rubrique {code}: aucun compte brut mappé -> basculée en FIXE.")
		if tc_ret == "COMPTE" and not comptes_retenu:
			tc_ret = "FIXE"
			if warnings is not None:
				warnings.append(f"Rubrique {code}: aucun compte retenu mappé -> basculée en FIXE.")

		sp = f"ab_rub_{re.sub(r'[^a-zA-Z0-9_]', '_', code)}"
		try:
			frappe.db.savepoint(sp)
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
		except Exception as exc:
			frappe.db.rollback(save_point=sp)
			if warnings is not None:
				warnings.append(f"Rubrique {code} ignorée: {exc}")

	return stats


FACTURATION_FILE_FOLDER = "Home/Facturation"


def _ensure_facturation_folder() -> str:
	"""Ensure Home/Facturation exists in Frappe File manager and return its path."""
	if frappe.db.exists("File", {"name": FACTURATION_FILE_FOLDER, "is_folder": 1}):
		return FACTURATION_FILE_FOLDER
	if frappe.db.exists("File", {"file_name": "Facturation", "folder": "Home", "is_folder": 1}):
		return FACTURATION_FILE_FOLDER
	try:
		folder_doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "Facturation",
				"folder": "Home",
				"is_folder": 1,
				"is_private": 1,
			}
		)
		folder_doc.insert(ignore_permissions=True)
		return FACTURATION_FILE_FOLDER
	except Exception:
		return "Home/Attachments"


def _find_existing_piece(
	dt: str,
	entreprise: str,
	exercice: str,
	ref_num: str,
	posting_date: str,
	file_name: str = "",
) -> tuple[str | None, str]:
	"""Return (existing_docname, existing_attachment_url) for a Facturation piece."""
	filters: dict[str, Any] = {"entreprise": entreprise, "exercice": exercice}
	if ref_num:
		filters["reference_number"] = ref_num
		if posting_date:
			filters["posting_date"] = posting_date
		row = frappe.db.get_value(dt, filters, ["name", "attachment"], as_dict=True)
		if row:
			return row.get("name"), cstr(row.get("attachment") or "")
	if file_name:
		filters2: dict[str, Any] = {"entreprise": entreprise, "exercice": exercice, "file_name": file_name}
		if posting_date:
			filters2["posting_date"] = posting_date
		row2 = frappe.db.get_value(dt, filters2, ["name", "attachment"], as_dict=True)
		if row2:
			return row2.get("name"), cstr(row2.get("attachment") or "")
	return None, ""


def piece_has_attachment(
	entreprise: str,
	exercice: str,
	piece_raw: dict[str, Any],
) -> tuple[bool, str | None, str | None]:
	"""Fast check used before downloading PDFs from Axeane to skip already-attached docs."""
	raw = piece_raw.get("raw") or piece_raw
	type_piece = cstr(piece_raw.get("type_piece") or raw.get("typePiece") or "").upper()
	dt = FACTURATION_DOCTYPE_BY_TYPE_PIECE.get(type_piece)
	if not dt:
		return False, None, None
	ref_num = cstr(piece_raw.get("identifiant") or raw.get("identifiant") or "").strip()[:140]
	posting_date = _to_iso_date(piece_raw.get("date_piece") or raw.get("datePiece"))
	file_name = cstr(piece_raw.get("original_file_name") or raw.get("originalFileName") or "").strip()
	existing_name, existing_att = _find_existing_piece(dt, entreprise, exercice, ref_num, posting_date, file_name)
	return bool(existing_name and existing_att), dt, existing_name


def _attach_pdf_to_facturation_doc(
	dt: str,
	docname: str,
	fname: str,
	pdf_bytes: bytes,
	warnings: list[str],
) -> bool:
	"""Save PDF bytes in Home/Facturation and attach to the Facturation doc's attachment field."""
	if not pdf_bytes:
		return False
	clean_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", cstr(fname or "").strip()).strip(" .")
	if not clean_name:
		clean_name = f"{docname}.pdf"
	if not clean_name.lower().endswith(".pdf"):
		clean_name += ".pdf"
	clean_name = clean_name[:140]
	try:
		folder = _ensure_facturation_folder()
		file_doc = save_file(clean_name, pdf_bytes, dt, docname, folder=folder, is_private=1)
		frappe.db.set_value(
			"File",
			file_doc.name,
			{
				"attached_to_doctype": dt,
				"attached_to_name": docname,
				"attached_to_field": "attachment",
			},
			update_modified=False,
		)
		update_vals: dict[str, Any] = {"attachment": file_doc.file_url}
		meta = frappe.get_meta(dt)
		if meta.has_field("file_name"):
			try:
				from erpnext.custom_modules.facturation.facturation_base import attachment_file_name
				update_vals["file_name"] = attachment_file_name(file_doc.file_url) or clean_name
			except Exception:
				update_vals["file_name"] = cstr(file_doc.file_url).split("?")[0].rsplit("/", 1)[-1] or clean_name
		frappe.db.set_value(dt, docname, update_vals, update_modified=False)
		return True
	except Exception as exc:
		warnings.append(f"PDF attach failed for {dt} {docname}: {exc}")
		return False


def _sync_pieces(
	entreprise: str,
	exercice: str,
	pieces_raw: list[dict[str, Any]],
	dry_run: bool,
	warnings: list[str],
	piece_stats: dict[str, int] | None = None,
) -> tuple[dict[str, tuple[str, str]], int]:
	"""Create Facturation documents from Axeane PieceComptable objects and store
	PDF attachments in Home/Facturation (matching facturation/api.py conventions).

	Supports both raw `pdf_bytes` (streaming mode) and legacy `pdf_base64`.
	Uses ignore_mandatory=True so documents & PDFs are saved in the Facturation
	workspace even when optional/unresolved Link fields (supplier/customer/bank_account)
	need to be reviewed later.
	"""
	piece_by_id: dict[str, tuple[str, str]] = {}
	created = 0
	pdfs_saved = 0
	pdfs_attached_existing = 0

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

		pdf_bytes: bytes | None = p.get("pdf_bytes")
		if not pdf_bytes and p.get("pdf_base64"):
			try:
				pdf_bytes = base64.b64decode(p["pdf_base64"])
			except Exception:
				pdf_bytes = None

		existing_name, existing_att = _find_existing_piece(dt, entreprise, exercice, ref_num, posting_date, file_name)
		if existing_name:
			if pdf_bytes and not existing_att and not dry_run:
				if _attach_pdf_to_facturation_doc(dt, existing_name, file_name or f"{existing_name}.pdf", pdf_bytes, warnings):
					pdfs_saved += 1
					pdfs_attached_existing += 1
			if axeane_pid:
				piece_by_id[axeane_pid] = (dt, existing_name)
			continue

		if dry_run:
			created += 1
			if pdf_bytes:
				pdfs_saved += 1
			continue

		statut_raw = cstr(p.get("statut") or raw.get("statut") or "").upper()
		status_val = "Processed" if statut_raw == "COMPTABILISE" else ("Rejected" if statut_raw == "REJETE" else "Pending")
		ocr_raw = cstr(p.get("status_ocr") or raw.get("statusOcr") or "").upper()
		ocr_val = "Termine" if "TERMIN" in ocr_raw else ("En cours" if "COURS" in ocr_raw or "ATTENTE" in ocr_raw else "Non traite")

		payload: dict[str, Any] = {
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
		meta = frappe.get_meta(dt)
		for df in meta.fields:
			if df.fieldtype != "Link" or payload.get(df.fieldname):
				continue
			resolved = None
			if df.fieldname == "bank_account" and df.options == "Banque":
				for cand in (raw.get("banque"), raw.get("bankName"), raw.get("compteBancaire"), raw.get("bankAccount")):
					c_str = cstr(cand.get("libelle") or cand.get("nom") or cand.get("name") if isinstance(cand, dict) else cand).strip()
					if c_str and frappe.db.exists("Banque", c_str):
						resolved = c_str
						break
					if c_str:
						resolved = frappe.db.get_value("Banque", {"entreprise": entreprise, "bank_name": c_str}, "name")
						if resolved:
							break
			elif df.fieldname in ("supplier", "customer"):
				for cand in (raw.get("tier"), raw.get("tiers"), raw.get("fournisseur"), raw.get("client"), raw.get("nomTier"), raw.get("raisonSociale")):
					c_str = cstr(cand.get("raisonSociale") or cand.get("libelle") or cand.get("nom") or cand.get("name") if isinstance(cand, dict) else cand).strip()
					if c_str and frappe.db.exists(df.options, c_str):
						resolved = c_str
						break
			if resolved:
				payload[df.fieldname] = resolved

		sp = f"ab_piece_{re.sub(r'[^a-zA-Z0-9_]', '_', axeane_pid or str(created))}"
		try:
			frappe.db.savepoint(sp)
			doc = frappe.get_doc(payload)
			doc.insert(ignore_permissions=True, ignore_mandatory=True)
		except Exception as exc:
			frappe.db.rollback(save_point=sp)
			warnings.append(f"Pièce ignorée ({dt} {ref_num or axeane_pid}) : {exc}")
			continue

		if pdf_bytes:
			if _attach_pdf_to_facturation_doc(dt, doc.name, file_name or f"{doc.name}.pdf", pdf_bytes, warnings):
				pdfs_saved += 1

		if axeane_pid:
			piece_by_id[axeane_pid] = (dt, doc.name)
		created += 1

	if piece_stats is not None:
		piece_stats["pdfs_saved"] = piece_stats.get("pdfs_saved", 0) + pdfs_saved
		piece_stats["pdfs_attached_existing"] = piece_stats.get("pdfs_attached_existing", 0) + pdfs_attached_existing

	return piece_by_id, created


def format_imported_mvt(journal: str, year: int | str, raw_mvt: Any, fallback_index: int = 0) -> str:
	"""Format an Axeane MVT into ERPNext's {JOURNAL}-{YEAR}-{AXEANE_MVT} shape
	without double-prefixing if it already starts with {JOURNAL}-{YEAR}-."""
	j = (cstr(journal or "OD").strip() or "OD").upper()
	y = cstr(year or "").strip()
	raw = cstr(raw_mvt or "").strip()
	if not raw:
		return f"{j}-{y}-{fallback_index:05d}"[:140]
	prefix = f"{j}-{y}-" if y else f"{j}-"
	if raw.upper().startswith(prefix.upper()):
		return raw[:140]
	return f"{prefix}{raw}"[:140]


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
		mvt_raw = format_imported_mvt(journal, annee or p_date.year, row.get("numMvt") or row.get("mvt"), index)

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
				cstr(row.get("extraLibelle") or row.get("libelle") or row.get("libelleCompte") or "")[:255],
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
			m = format_imported_mvt(j, annee or p_date_str[:4], row.get("numMvt") or row.get("mvt"), index)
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
	sync_taxes: int = 1,
	sync_banques: int = 1,
	sync_journal_models: int = 1,
	sync_dm_declarations: int = 1,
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
	tiers_counts = {"clients": 0, "fournisseurs": 0, "updated": 0}
	tax_stats = {"created": 0, "updated": 0, "skipped_rs_tiers": 0}
	banques_created = 0
	journal_models_created = 0
	treso_created = 0
	dm_stats = {"familles": 0, "rubriques": 0}
	pieces_created = 0
	piece_stats: dict[str, int] = {"pdfs_saved": 0, "pdfs_attached_existing": 0}
	dm_declarations_created = 0
	tfp_applied = None
	ledger_results: list[dict[str, Any]] = []
	tiers_novia = data.get("tiers_novia") or []
	tiers_comptable = data.get("tiers_comptable") or []
	tax_rates_raw = data.get("tax_rates") or []
	modeles_ecriture = data.get("modeles_ecriture") or []

	try:
		if not dry:
			frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, entreprise)
			if to_close:
				frappe.defaults.set_user_default(EXERCICE_DEFAULT, to_close[0][0])

		tiers_counts = _sync_tiers(
			entreprise,
			accounts_raw,
			account_by_number,
			dry,
			sync_tiers=bool(cint(sync_tiers)),
			tiers_novia=tiers_novia,
			tiers_comptable=tiers_comptable,
			warnings=warnings,
		)
		if bool(cint(sync_taxes)):
			tax_stats = _sync_tax_models(
				entreprise,
				tax_rates_raw,
				accounts_raw,
				account_by_number,
				dry,
				warnings,
			)
		journals_created = _sync_journals(data.get("journals") or [], extra_journals, dry)
		if bool(cint(sync_banques)):
			banques_created = _sync_banques(entreprise, accounts_raw, account_by_number, dry, warnings)
		if bool(cint(sync_journal_models)):
			journal_models_created = _sync_journal_models(entreprise, modeles_ecriture, account_by_number, dry, warnings)
		treso_lookup, treso_created = _sync_treasury_ops(entreprise, data.get("treasury_ops") or [], dry)
		dm_stats = _sync_dm_config(
			entreprise,
			data.get("dm_familles") or [],
			data.get("dm_rubriques") or [],
			account_by_number,
			dry,
			warnings=warnings,
		)
		tfp_applied = _sync_taux_tfp(entreprise, data.get("taux_tfp"), dry)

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
				piece_stats=piece_stats,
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

			if bool(cint(sync_dm_declarations)):
				dm_declarations_created += _sync_dm_declarations(
					entreprise=entreprise,
					exercice=ex_name,
					annee=ex_info["annee"],
					dm_calculs=ex_bundle.get("dm_calculs") or [],
					status_map=ex_bundle.get("dm_status_by_month") or {},
					dry_run=dry,
					warnings=warnings,
				)
			drafts_for_ex = ex_bundle.get("drafts") or []
			if drafts_for_ex:
				warnings.append(
					f"Exercice {ex_info['annee']}: {len(drafts_for_ex)} écriture(s) en brouillon dans Axeane (non intégrées au Grand Livre validé)."
				)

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
		"tiers_updated": tiers_counts.get("updated", 0),
		"tax_models_created": tax_stats["created"],
		"tax_models_updated": tax_stats["updated"],
		"tax_accounts_skipped_rs": tax_stats["skipped_rs_tiers"],
		"banques_created": banques_created,
		"journal_models_created": journal_models_created,
		"tiers_novia_count": len(tiers_novia),
		"tiers_comptable_count": len(tiers_comptable),
		"tax_rates_api_count": len(tax_rates_raw),
		"currencies_count": len(data.get("currencies") or []),
		"taux_tfp": data.get("taux_tfp"),
		"dm_calculs_count": sum(len(ex_b.get("dm_calculs") or []) for ex_b in (data.get("exercice_data") or [])),
		"dm_declarations_created": dm_declarations_created,
		"taux_tfp_applied": tfp_applied,
		"drafts_count": sum(len(ex_b.get("drafts") or []) for ex_b in (data.get("exercice_data") or [])),
		"journals_created": journals_created,
		"treasury_ops_created": treso_created,
		"dm_familles_created": dm_stats["familles"],
		"dm_rubriques_created": dm_stats["rubriques"],
		"pieces_created": pieces_created,
		"pdfs_saved": piece_stats.get("pdfs_saved", 0),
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

# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Axeane Bridge DocType Controller: UI inspection of Axeane JWT tokens and
targeted import of Master Data, Chart of Accounts, Clients (411), Suppliers (401),
Journals, Exercices, and Transactions into ERPNext."""

from __future__ import annotations

import base64
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr

from erpnext.custom_modules.organization.axeane_bridge import (
	_check_permissions,
	_to_iso_date,
	sync_axeane_bundle,
)

DEFAULT_AXEANE_URL = "https://axeaneapi.ch/service"
TOKEN_CANDIDATE_PATHS = [
	Path("/mnt/c/Repositories/Custom_Agent_SDK_Google_ADK/secrets/session_token_axeane.json"),
	Path("/mnt/c/Repositories/Custom_Agent_SDK_Google_ADK/secrets/session_token.json"),
	Path("/mnt/c/Repositories/Custom_Agent_SDK_Google_ADK/secrets/session_token_info.json"),
]


class AxeaneBridge(Document):
	pass


def _parse_date_arrete(date_str: str | None) -> tuple[int | None, int | None]:
	if not date_str:
		return None, None
	parts = re.split(r"[/ -]", str(date_str).strip())
	if len(parts) == 2:
		try:
			p1, p2 = int(parts[0]), int(parts[1])
			if p1 > 12:
				return p1, p2
			if p2 > 12:
				return p2, p1
			return p1, p2
		except ValueError:
			pass
	return None, None


def _map_axeane_company(raw: dict[str, Any]) -> dict[str, Any]:
	mat_fiscal = raw.get("matFiscal")
	if mat_fiscal:
		mat_fiscal = re.sub(r"[\s\-_]", "", str(mat_fiscal)).upper()

	act_obj = raw.get("activity") or {}
	fj_obj = raw.get("entrepriseFormeJuridique") or {}
	conv_obj = raw.get("convention") or {}
	adr_obj = raw.get("adresseObj") or {}
	devise_obj = raw.get("deviseNew") or raw.get("currency") or {}
	pays_raw = adr_obj.get("pays") or raw.get("pays") or "TUNISIE"
	pays_norm = "Tunisia" if "TUNIS" in str(pays_raw).upper() else pays_raw
	jour_arr, mois_arr = _parse_date_arrete(raw.get("dateArrete"))
	type_plan = raw.get("typePlanComptable")
	type_plan_norm = (
		("Societe" if "SOC" in str(type_plan).upper() else "Personne Physique")
		if type_plan
		else None
	)

	mapped = {
		"code": raw.get("code"),
		"raison_sociale": raw.get("raisonSociale"),
		"matricule_fiscal": mat_fiscal,
		"activite": act_obj.get("libelle") or act_obj.get("code"),
		"forme_juridique": fj_obj.get("code") or fj_obj.get("libelle"),
		"date_creation": _to_iso_date(raw.get("dateCreation")),
		"code_exploitation": raw.get("codeExploitation"),
		"code_exploitation_karama": raw.get("codeExploitationKarama"),
		"convention": conv_obj.get("libelle") or conv_obj.get("code"),
		"numero_rne": raw.get("numeroRegistreCommerciale"),
		"numero_dossier": raw.get("numeroDossier"),
		"numero_cnss": raw.get("numCNSS"),
		"numero": adr_obj.get("numero"),
		"rue": adr_obj.get("street") or raw.get("adresse"),
		"code_postal": str(adr_obj.get("codePostal") or ""),
		"ville": adr_obj.get("ville"),
		"pays_adresse": pays_norm,
		"pays": pays_norm,
		"devise": devise_obj.get("code") or devise_obj.get("libelle") or "TND",
		"taux_imposition": float(raw["tauxImposition"]) if raw.get("tauxImposition") is not None else None,
		"duree_exercice": int(raw["dureeExercice"]) if raw.get("dureeExercice") is not None else 12,
		"jour_arrete": jour_arr,
		"mois_arrete": mois_arr,
		"capital_social": raw.get("capitaleSociale"),
		"nombre_actions_parts_sociales": raw.get("nombreActionPartSociale"),
		"valeur_nominale_action": raw.get("valeurNominale"),
		"code_douane": raw.get("codeDouane"),
		"personne_physique": 1 if raw.get("personnePhysique") else 0,
		"affectation_compte_tiers": 1 if raw.get("ccContrePartieEnabled") else 0,
		"modele_flux_tresorerie_autorise": 1 if raw.get("modelTreoAutorise") else 0,
		"type_plan_comptable": type_plan_norm,
		"longueur_compte_comptable": str(raw["longeurCompteComptable"]) if raw.get("longeurCompteComptable") else None,
	}
	return {k: v for k, v in mapped.items() if v is not None and v != ""}


def _decode_jwt(token: str) -> dict[str, Any]:
	if not token or token.count(".") < 2:
		return {}
	try:
		parts = token.split(".")
		padded = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
		return json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
	except Exception:
		return {}


def _format_time_left(exp: int | float | None) -> tuple[bool, str]:
	if not exp:
		return False, "Expiration inconnue"
	now_ts = datetime.now(timezone.utc).timestamp()
	rem = int(exp - now_ts)
	if rem <= 0:
		return False, f"Expiré depuis {-rem}s"
	hrs, rem_s = divmod(rem, 3600)
	mins = rem_s // 60
	return True, f"Valide ({hrs}h {mins:02d}m restantes)"


def _read_local_cached_token() -> tuple[str, dict[str, Any]]:
	token = ""
	info: dict[str, Any] = {}
	for p in TOKEN_CANDIDATE_PATHS:
		if not p.is_file():
			continue
		try:
			raw = json.loads(p.read_text(encoding="utf-8"))
			if "token" in raw and isinstance(raw["token"], str) and raw["token"].count(".") >= 2:
				token = raw["token"].strip()
			if "companies" in raw:
				info = raw
		except Exception:
			continue
	return token, info


def _make_axeane_session(token: str) -> requests.Session:
	sess = requests.Session()
	sess.headers.update(
		{
			"Authorization": f"Bearer {token}",
			"Accept": "application/json, text/plain, */*",
			"Content-Type": "application/json;charset=UTF-8",
			"Origin": "https://kompta.axeane.com",
			"Referer": "https://kompta.axeane.com/",
			"X-DOMAIN-NAME": "https://kompta.axeane.com/",
			"X-CLIENT-HOST": "kompta.axeane.com",
			"X-Timezone": "Africa/Tunis",
			"User-Agent": "axeane-erpnext-bridge/1.0",
		}
	)
	return sess


def _fetch_axeane_json(
	url: str,
	token: str,
	method: str = "GET",
	payload: Any = None,
	timeout: float = 45.0,
	session: requests.Session | None = None,
	max_retries: int = 4,
) -> Any:
	sess = session or _make_axeane_session(token)
	backoffs = (6, 12, 22, 35)
	last_resp = None
	for attempt in range(max_retries + 1):
		if method.upper() == "POST":
			resp = sess.post(url, json=payload, timeout=timeout)
		else:
			resp = sess.get(url, timeout=timeout)
		last_resp = resp
		if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
			retry_after = resp.headers.get("Retry-After")
			wait_s = backoffs[min(attempt, len(backoffs) - 1)]
			if retry_after and retry_after.strip().isdigit():
				wait_s = max(wait_s, min(60, int(retry_after.strip())))
			time.sleep(wait_s)
			continue
		break

	assert last_resp is not None
	if last_resp.status_code >= 400:
		frappe.throw(
			_("Erreur API Axeane ({0}) sur {1}: {2}").format(
				last_resp.status_code, url, (last_resp.text or "")[:300]
			)
		)
	if last_resp.text:
		return last_resp.json()
	return None


@frappe.whitelist()
def get_cached_or_inspect_token(jwt_token: str = "", base_url: str = "") -> dict[str, Any]:
	"""Inspect a given or locally cached Axeane JWT token and return discovered metadata."""
	_check_permissions()
	base_url = (base_url or DEFAULT_AXEANE_URL).rstrip("/")
	clean_token = cstr(jwt_token or "").strip()

	cached_token, cached_info = _read_local_cached_token()
	if not clean_token and cached_token:
		clean_token = cached_token

	if not clean_token:
		return {
			"has_token": False,
			"valid": False,
			"message": _("Aucun jeton fourni et aucun jeton local en cache."),
		}

	claims = _decode_jwt(clean_token)
	if not claims:
		return {
			"has_token": True,
			"valid": False,
			"token": clean_token,
			"message": _("Format de jeton JWT invalide."),
		}

	exp = claims.get("exp")
	is_valid, exp_str = _format_time_left(exp)
	email = cstr(claims.get("sub") or "")
	acteur_id = claims.get("acteurId") or claims.get("acteurID") or claims.get("userId")
	roles = [r.strip() for r in cstr(claims.get("auth") or "").split(",") if r.strip()]

	companies: list[dict[str, Any]] = []

	# 1. Try online discovery via Axeane API
	if is_valid and email:
		try:
			ctx_url = f"{base_url}/main/getusercontext/{quote(email, safe='')}"
			raw_ctx = _fetch_axeane_json(ctx_url, clean_token, method="GET", timeout=12.0)
			raw_companies = (raw_ctx.get("entreprises") or raw_ctx.get("listEntreprise")) if isinstance(raw_ctx, dict) else []
			for c in raw_companies:
				cid = c.get("entrepriseId") or c.get("id")
				if cid is None:
					continue
				exs = []
				for ex in c.get("exercices") or []:
					ex_id = ex.get("exerciceId") or ex.get("id")
					if ex_id is not None:
						exs.append(
							{
								"exercice_id": int(ex_id),
								"annee": ex.get("annee"),
								"libelle": cstr(ex.get("libelle") or ex.get("code") or ""),
								"date_debut": ex.get("dateDebut"),
								"date_fin": ex.get("dateFin"),
								"closed": bool(ex.get("closed") or ex.get("cloture")),
							}
						)
				companies.append(
					{
						"entreprise_id": int(cid),
						"code": cstr(c.get("code") or c.get("codeEntreprise") or cid),
						"raison_sociale": cstr(c.get("raisonSociale") or ""),
						"mat_fiscal": cstr(c.get("matFiscal") or ""),
						"exercices": sorted(exs, key=lambda x: cint(x.get("annee") or 0), reverse=True),
					}
				)
		except Exception:
			companies = []

	# 2. Fallback to cached companies from session_token_info.json if online call failed
	if not companies and cached_info.get("companies"):
		for c in cached_info["companies"]:
			if isinstance(c, dict) and c.get("entrepriseId"):
				exs = [
					{
						"exercice_id": ex.get("exerciceId") or ex.get("id"),
						"annee": ex.get("annee"),
						"libelle": cstr(ex.get("libelle") or ex.get("code") or ""),
						"date_debut": ex.get("dateDebut"),
						"date_fin": ex.get("dateFin"),
						"closed": bool(ex.get("closed") or ex.get("cloture")),
					}
					for ex in (c.get("exercices") or [])
					if isinstance(ex, dict)
				]
				companies.append(
					{
						"entreprise_id": int(c["entrepriseId"]),
						"code": cstr(c.get("code") or c["entrepriseId"]),
						"raison_sociale": cstr(c.get("raisonSociale") or ""),
						"mat_fiscal": cstr(c.get("matFiscal") or ""),
						"exercices": sorted(exs, key=lambda x: cint(x.get("annee") or 0), reverse=True),
					}
				)

	companies.sort(key=lambda x: x["code"])

	return {
		"has_token": True,
		"valid": is_valid,
		"token": clean_token,
		"user": email,
		"acteur_id": acteur_id,
		"exp_iso": datetime.fromtimestamp(exp, tz=timezone.utc).isoformat() if exp else None,
		"expires_in": exp_str,
		"roles": roles,
		"companies": companies,
	}


@frappe.whitelist()
def run_bridge_import(
	jwt_token: str,
	base_url: str,
	entreprise_id: int | str,
	exercice_ids: str | list,
	options: dict | str = None,
) -> dict[str, Any]:
	"""Import targeted Axeane data strictly according to selected options and filters."""
	_check_permissions()
	token = cstr(jwt_token or "").strip()
	if not token:
		cached_token, _ = _read_local_cached_token()
		token = cached_token
	if not token:
		frappe.throw(_("Veuillez fournir un jeton JWT Axeane valide."))

	base_url = (base_url or DEFAULT_AXEANE_URL).rstrip("/")
	eid = cint(entreprise_id)
	if not eid:
		frappe.throw(_("Veuillez sélectionner une Entreprise Axeane."))

	opts = json.loads(options) if isinstance(options, str) else (options or {})
	do_master = bool(cint(opts.get("import_master_data", 1)))
	do_exercices = bool(cint(opts.get("import_exercices", 1)))
	do_coa = bool(cint(opts.get("import_chart_of_accounts", 1)))
	do_tiers = bool(cint(opts.get("create_clients_suppliers", 1)))
	do_journals = bool(cint(opts.get("import_journals", 1)))
	do_transactions = bool(cint(opts.get("import_transactions", 1)))
	replace_ledger = bool(cint(opts.get("replace_existing_ledger", 1)))
	dry_run = bool(cint(opts.get("dry_run", 0)))

	selected_ex_ids: list[int] = []
	if isinstance(exercice_ids, str):
		try:
			parsed_ex = json.loads(exercice_ids)
			selected_ex_ids = [cint(x) for x in parsed_ex if cint(x)]
		except Exception:
			selected_ex_ids = [cint(x.strip()) for x in exercice_ids.split(",") if x.strip().isdigit()]
	elif isinstance(exercice_ids, list):
		selected_ex_ids = [cint(x) for x in exercice_ids if cint(x)]

	axeane_sess = _make_axeane_session(token)

	# ── Fetch raw Axeane records via read-only queries ────────────────────────
	# 1. Company details
	raw_company = _fetch_axeane_json(f"{base_url}/entreprise/getById/{eid}", token, method="GET", session=axeane_sess) or {}

	# 2. Exercices
	raw_exercices = _fetch_axeane_json(f"{base_url}/exercice/navigation/{eid}", token, method="GET", session=axeane_sess) or []

	# 3. Journals
	raw_journals = []
	if do_journals or do_transactions:
		raw_journals = _fetch_axeane_json(f"{base_url}/configJournaux/list/entrepriseJournaux/{eid}", token, method="GET", session=axeane_sess) or []

	# 4. Chart of accounts
	raw_accounts = []
	if do_coa or do_tiers or do_transactions:
		raw_accounts = _fetch_axeane_json(f"{base_url}/configComptesComptable/list/comptesWithAllInfo/{eid}", token, method="GET", session=axeane_sess) or []

	# 5. Treasury Operations
	raw_treso = _fetch_axeane_json(f"{base_url}/configFluxTresorerie/tresorerieOperationsByEntreprise/{eid}", token, method="GET", session=axeane_sess) or []

	# 6. Grand Livre for selected exercices
	filtered_exercices = []
	for ex in raw_exercices:
		ex_id = cint(ex.get("exerciceId") or ex.get("id"))
		if not selected_ex_ids or ex_id in selected_ex_ids:
			filtered_exercices.append(ex)

	exercice_data: list[dict[str, Any]] = []
	if do_transactions:
		for ex in filtered_exercices:
			ex_id = cint(ex.get("exerciceId") or ex.get("id"))
			annee = cint(ex.get("annee"))
			gl_rows: list[dict[str, Any]] = []

			tunis_tz = timezone(timedelta(hours=1))
			yr = annee or datetime.now(tunis_tz).year
			start_ms = ex.get("dateDebut")
			end_ms = ex.get("dateFin")
			if start_ms is None:
				start_ms = int(datetime(yr, 1, 1, 0, 0, 0, tzinfo=tunis_tz).timestamp() * 1000)
			if end_ms is None:
				end_ms = int(datetime(yr, 12, 31, 23, 59, 59, 999000, tzinfo=tunis_tz).timestamp() * 1000)

			# Paginated GL fetch (read query, exact Axeane Grand Livre filter contract)
			page = 0
			page_size = 500
			max_pages = 250
			while page < max_pages:
				if page > 0:
					time.sleep(0.35)
				url = f"{base_url}/grandLivre/getGrandLivreWithPagination?page={page}&size={page_size}&sort=datePiece,asc"
				payload = {
					"dateDebut": str(start_ms),
					"dateFin": str(end_ms),
					"comptes": ["0"],
					"startDernierCompte": None,
					"endDernierCompte": None,
					"deviseObj": ["TND"],
					"typeExtractGrandLivre": "GRAND_LIVRE",
					"mois": {"libelle": "Janvier", "code": "JANVIER", "value": 0},
					"typePeriode": {"type": "Exercice", "value": "E"},
					"typeGL": {"code": "GENERALE", "libelle": "Général"},
					"typeRapportGl": "SIMPLE",
					"typeGrandLivre": "GENERALE",
					"typeTier": "TOUT",
					"journaux": [],
					"extraitComptes": [],
					"exerciceId": int(ex_id),
					"conversion": {
						"code": "SANS_CONVERSION",
						"value": "Sans conversion",
						"isWithConversion": "false",
					},
					"searchBarCriteria": {},
					"conversionDevise": "false",
				}
				data = _fetch_axeane_json(url, token, method="POST", payload=payload, session=axeane_sess)
				rows = data if isinstance(data, list) else (data.get("content") or []) if isinstance(data, dict) else []
				for r in rows:
					if isinstance(r, dict):
						gl_rows.append(r)
				if not rows:
					break
				if isinstance(data, dict):
					total_pages = data.get("totalPages")
					if data.get("last") is True or (total_pages is not None and page + 1 >= cint(total_pages)):
						break
				elif len(rows) < page_size:
					break
				page += 1

			exercice_data.append(
				{
					"exercice_id": ex_id,
					"annee": annee,
					"grand_livre": gl_rows,
					"pieces": [],
				}
			)

	mapped_company = _map_axeane_company(raw_company)

	# Assemble bundle respecting user-selected filters strictly
	bundle: dict[str, Any] = {
		"company": mapped_company if do_master else {"code": mapped_company.get("code")},
		"exercices": filtered_exercices if (do_exercices or do_transactions) else [],
		"journals": raw_journals if do_journals else [],
		"accounts": raw_accounts if (do_coa or do_tiers or do_transactions) else [],
		"treasury_ops": raw_treso,
		"dm_familles": [],
		"dm_rubriques": [],
		"exercice_data": exercice_data,
	}

	# Reconnect MariaDB if long Axeane HTTP fetches exceeded wait_timeout
	try:
		frappe.db.sql("SELECT 1")
	except Exception:
		frappe.db.connect()

	# Run the server-side sync & materialization engine
	result = sync_axeane_bundle(
		bundle,
		replace_ledger=1 if replace_ledger else 0,
		materialize=1 if do_transactions else 0,
		dry_run=1 if dry_run else 0,
		sync_master=1 if do_master else 0,
		sync_tiers=1 if do_tiers else 0,
	)

	return result

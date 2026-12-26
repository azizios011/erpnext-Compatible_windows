# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Axeane Bridge DocType Controller: UI inspection of Axeane JWT tokens and
background-queued import of Master Data, Chart of Accounts, Clients (411),
Suppliers (401), Journals, Exercices, and Transactions into ERPNext."""

from __future__ import annotations

import base64
import json
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import frappe
import requests
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr
from zoneinfo import ZoneInfo

from erpnext.custom_modules.organization.axeane_bridge import (
	FACTURATION_DOCTYPE_BY_TYPE_PIECE,
	_check_permissions,
	_to_iso_date,
	sync_axeane_bundle,
)

DEFAULT_AXEANE_URL = "https://axeaneapi.ch/service"
AXEANE_TZ = ZoneInfo("Africa/Tunis")
JOB_CACHE_PREFIX = "axeane_bridge_job:"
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
	progress_cb: Callable[[str], None] | None = None,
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
			if progress_cb:
				progress_cb(f"Limite API Axeane ({resp.status_code}), pause {wait_s}s avant nouvelle tentative...")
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


def _fetch_axeane_bytes(
	url: str,
	token: str,
	method: str = "GET",
	data: bytes | None = None,
	session: requests.Session | None = None,
	timeout: float = 20.0,
) -> bytes | None:
	sess = session or _make_axeane_session(token)
	headers = {"Accept": "*/*", "Content-Type": "application/json"}
	try:
		if method.upper() == "POST":
			resp = sess.post(url, data=data, headers=headers, timeout=timeout)
		else:
			resp = sess.get(url, headers=headers, timeout=timeout)
	except requests.RequestException:
		return None
	if resp.status_code == 200 and resp.content.startswith(b"%PDF"):
		return resp.content
	return None


def _fetch_axeane_pdf(
	base_url: str,
	piece_comptable_id: int,
	file_path: str | None,
	token: str,
	session: requests.Session | None = None,
) -> bytes | None:
	pdf = _fetch_axeane_bytes(
		f"{base_url}/ecritureComptable/getPdfOfPiceComptableV2/{int(piece_comptable_id)}",
		token,
		session=session,
	)
	if pdf:
		return pdf
	if file_path:
		return _fetch_axeane_bytes(
			f"{base_url}/fileuploader/getFileWithPath",
			token,
			method="POST",
			data=str(file_path).encode("utf-8"),
			session=session,
		)
	return None


def _iso_to_ddmmyyyy(iso_date: str, fallback: str) -> str:
	value = cstr(iso_date or "").strip()
	if re.match(r"^\d{4}-\d{2}-\d{2}$", value):
		y, m, d = value.split("-")
		return f"{d}.{m}.{y}"
	return fallback


def _discover_all_companies(token: str, base_url: str, session: requests.Session | None = None) -> list[dict[str, Any]]:
	"""Return every company reachable by the JWT (with all its exercices)."""
	claims = _decode_jwt(token)
	email = cstr(claims.get("sub") or "")
	acteur_id = claims.get("acteurId") or claims.get("acteurID") or claims.get("userId")
	sess = session or _make_axeane_session(token)
	raw_list: list[dict[str, Any]] = []

	if email:
		try:
			raw_ctx = _fetch_axeane_json(
				f"{base_url}/main/getusercontext/{quote(email, safe='')}",
				token,
				method="GET",
				session=sess,
				max_retries=2,
			)
			if isinstance(raw_ctx, dict):
				raw_list = raw_ctx.get("entreprises") or raw_ctx.get("listEntreprise") or []
		except Exception:
			raw_list = []

	if not raw_list and acteur_id is not None:
		try:
			raw_by_user = _fetch_axeane_json(
				f"{base_url}/entreprise/listEntreprises/byUser/{int(acteur_id)}",
				token,
				method="GET",
				session=sess,
				max_retries=2,
			)
			if isinstance(raw_by_user, list):
				raw_list = raw_by_user
		except Exception:
			raw_list = []

	companies: list[dict[str, Any]] = []
	seen: set[int] = set()
	for c in raw_list or []:
		if not isinstance(c, dict):
			continue
		cid = c.get("entrepriseId") or c.get("id")
		if cid is None:
			continue
		cid_int = cint(cid)
		if cid_int in seen:
			continue
		seen.add(cid_int)
		companies.append(
			{
				"entreprise_id": cid_int,
				"code": cstr(c.get("code") or c.get("codeEntreprise") or cid_int),
				"raison_sociale": cstr(c.get("raisonSociale") or ""),
				"mat_fiscal": cstr(c.get("matFiscal") or ""),
			}
		)
	companies.sort(key=lambda x: x["code"])
	return companies


def _map_dm_familles(raw_rows: Any) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = []
	for f in raw_rows if isinstance(raw_rows, list) else []:
		if not isinstance(f, dict) or f.get("id") is None:
			continue
		out.append(
			{
				"id": f.get("id"),
				"code": f.get("code"),
				"familleCode": f.get("familleCode") or f.get("code"),
				"libelle": cstr(f.get("libelle") or ""),
				"inclus": bool(f.get("inclus")),
				"entreprise_id": f.get("entrepriseId"),
				"raw": f,
			}
		)
	return out


def _map_dm_rubriques(raw_rows: Any) -> list[dict[str, Any]]:
	out: list[dict[str, Any]] = []
	for r in raw_rows if isinstance(raw_rows, list) else []:
		if not isinstance(r, dict) or r.get("id") is None:
			continue
		comptes_brut = [
			str(a.get("dernierCompte"))
			for a in (r.get("comptesComptablesBrut") or [])
			if isinstance(a, dict) and a.get("dernierCompte")
		]
		comptes_retenu = [
			str(a.get("dernierCompte"))
			for a in (r.get("comptesComptablesRetenu") or [])
			if isinstance(a, dict) and a.get("dernierCompte")
		]
		out.append(
			{
				"id": r.get("id"),
				"code": cstr(r.get("code") or ""),
				"libelle": cstr(r.get("libelle") or ""),
				"taux": r.get("taux"),
				"type_calcul_brut": r.get("typeCalculMontantBrut") or r.get("type_calcul_brut"),
				"type_calcul_retenu": r.get("typeCalculRetenu") or r.get("type_calcul_retenu"),
				"comptes_brut": comptes_brut,
				"comptes_retenu": comptes_retenu,
				"raw": r,
			}
		)
	return out


def _fetch_dm_config(
	base_url: str,
	token: str,
	entreprise_id: int,
	session: requests.Session,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
	familles: list[dict[str, Any]] = []
	rubriques: list[dict[str, Any]] = []
	try:
		raw_f = _fetch_axeane_json(
			f"{base_url}/familleDeclarationMensuelle/findAllByEntreprise/{int(entreprise_id)}",
			token,
			method="GET",
			session=session,
			max_retries=2,
		)
		familles = _map_dm_familles(raw_f)
	except Exception:
		familles = []
	try:
		raw_r = _fetch_axeane_json(
			f"{base_url}/rubriqueDeclarationMensuelle/findAllConfiguredByEntrepriseId/{int(entreprise_id)}",
			token,
			method="GET",
			session=session,
			max_retries=2,
		)
		rubriques = _map_dm_rubriques(raw_r)
	except Exception:
		rubriques = []
	return familles, rubriques


def _fetch_pieces_for_exercice(
	base_url: str,
	token: str,
	entreprise_id: int,
	exercice_id: int,
	d_deb_fr: str,
	d_fin_fr: str,
	session: requests.Session,
	*,
	include_pdfs: bool = True,
	progress_cb: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
	"""Fetch every piece (all queues, deduplicated) and optionally its PDF."""
	endpoints = [
		(
			"rejected_sent",
			f"{base_url}/pieceComptableController/getRejectedSentPiecesComptableByExerciceForComptable/{int(exercice_id)}/{d_deb_fr}/{d_fin_fr}",
			{"contenu": "", "selectedFamilleArray": []},
		),
		(
			"non_comptabilised",
			f"{base_url}/pieceComptableController/getNonComptabilisedPiecesComptableByExerciceForComptable/{int(exercice_id)}/{d_deb_fr}/{d_fin_fr}",
			{"contenu": "", "selectedFamilleArray": []},
		),
		(
			"rejected_sent_all",
			f"{base_url}/pieceComptableController/getRejectedSentPiecesComptableByExercice/{int(exercice_id)}/{d_deb_fr}/{d_fin_fr}",
			None,
		),
	]
	seen: set[int] = set()
	out: list[dict[str, Any]] = []
	for queue_name, url, payload in endpoints:
		try:
			raw_rows = _fetch_axeane_json(
				url,
				token,
				method="POST",
				payload=payload,
				session=session,
				max_retries=2,
			)
		except Exception:
			continue
		q_rows = [r for r in raw_rows if isinstance(r, dict)] if isinstance(raw_rows, list) else []
		total_q = len(q_rows)
		pdfs_ok = 0
		last_prog_ts = 0.0
		for q_idx, r in enumerate(q_rows, start=1):
			pid = r.get("pieceComptableId")
			if pid is None:
				continue
			pid_int = cint(pid)
			if pid_int in seen:
				continue
			seen.add(pid_int)
			type_piece_key = cstr(r.get("typePiece") or "").upper()
			item = {
				"piece_comptable_id": pid_int,
				"identifiant": r.get("identifiant"),
				"date_piece": r.get("datePiece"),
				"type_piece": r.get("typePiece"),
				"statut": r.get("statut"),
				"status_ocr": r.get("statusOcr"),
				"status_ecriture": r.get("statusEcriture"),
				"original_file_name": r.get("originalFileName"),
				"path": r.get("path"),
				"ecriture_grouping_id": r.get("ecritureGroupingId"),
				"raw": r,
			}
			if include_pdfs and type_piece_key in FACTURATION_DOCTYPE_BY_TYPE_PIECE:
				pdf = _fetch_axeane_pdf(base_url, pid_int, r.get("path"), token, session=session)
				if pdf:
					item["pdf_base64"] = base64.b64encode(pdf).decode("ascii")
					pdfs_ok += 1
			out.append(item)
			if progress_cb:
				now_ts = time.monotonic()
				if q_idx == total_q or (now_ts - last_prog_ts) >= 1.0:
					progress_cb(f"Pièces {queue_name} : {q_idx}/{total_q} ({len(out)} pièces, {pdfs_ok} PDF)...")
					last_prog_ts = now_ts
		if progress_cb and total_q == 0:
			progress_cb(f"Pièces {queue_name} : 0 trouvée.")
	return out


@frappe.whitelist()
def get_bridge_onboarding() -> dict[str, Any]:
	"""Return extension installation paths and instructions for the UI."""
	_check_permissions()
	ext_dir = None
	for p in TOKEN_CANDIDATE_PATHS:
		cand = p.parent.parent / "extension"
		if cand.is_dir():
			ext_dir = cand
			break
	wsl_path = str(ext_dir) if ext_dir else "/mnt/c/Repositories/Custom_Agent_SDK_Google_ADK/extension"
	win_path = wsl_path
	m = re.match(r"^/mnt/([a-zA-Z])/(.*)$", wsl_path)
	if m:
		win_path = f"{m.group(1).upper()}:\\" + m.group(2).replace("/", "\\")
	return {
		"extension_dir_wsl": wsl_path,
		"extension_dir_windows": win_path,
		"bridge_url": "http://127.0.0.1:8787",
		"read_only_axeane": True,
		"full_import": True,
		"chrome_extensions_url": "chrome://extensions",
		"edge_extensions_url": "edge://extensions",
		"steps": [
			"Lancer run_token_bridge.bat sur Windows (http://127.0.0.1:8787).",
			"Chrome: ouvrir chrome://extensions, activer Mode développeur, Charger l'extension non empaquetée -> dossier extension/.",
			"Edge: ouvrir edge://extensions, activer Mode développeur, Charger l'extension non empaquetée -> dossier extension/.",
			"Se connecter sur https://kompta.axeane.com puis cliquer l'icône Kompta -> Sync Bridge.",
			"Revenir ici, cliquer Analyser le JWT puis Importer TOUT (toutes entreprises du JWT).",
		],
	}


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


def _set_job_state(
	bridge_job_id: str,
	status: str,
	message: str,
	pct: int = 0,
	result: dict[str, Any] | None = None,
	error: str = "",
) -> None:
	if not bridge_job_id:
		return
	payload = {
		"job_id": bridge_job_id,
		"status": status,
		"message": message,
		"pct": max(0, min(100, cint(pct))),
		"result": result,
		"error": error,
		"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
	}
	frappe.cache.set_value(f"{JOB_CACHE_PREFIX}{bridge_job_id}", payload, expires_in_sec=14400)


def _extract_company_bundle(
	token: str,
	base_url: str,
	eid: int,
	selected_ex_ids: list[int],
	opts: dict[str, Any],
	axeane_sess: requests.Session,
	progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
	do_master = bool(cint(opts.get("import_master_data", 1)))
	do_exercices = bool(cint(opts.get("import_exercices", 1)))
	do_coa = bool(cint(opts.get("import_chart_of_accounts", 1)))
	do_tiers = bool(cint(opts.get("create_clients_suppliers", 1)))
	do_taxes = bool(cint(opts.get("import_tax_models", 1)))
	do_banques = bool(cint(opts.get("import_banques", 1)))
	do_journal_models = bool(cint(opts.get("import_journal_models", 1)))
	do_dm_declarations = bool(cint(opts.get("import_dm_declarations", 1)))
	do_journals = bool(cint(opts.get("import_journals", 1)))
	do_transactions = bool(cint(opts.get("import_transactions", 1)))
	do_pieces = bool(cint(opts.get("import_pieces", 1)))
	include_pdfs = bool(cint(opts.get("include_pdfs", 1)))

	def _prog(frac: float, msg: str) -> None:
		if progress_cb:
			progress_cb(max(0.0, min(1.0, frac)), msg)

	_prog(0.02, _("Récupération des informations Entreprise & Exercices..."))
	raw_company = _fetch_axeane_json(
		f"{base_url}/entreprise/getById/{int(eid)}", token, method="GET", session=axeane_sess
	) or {}
	raw_exercices = _fetch_axeane_json(
		f"{base_url}/exercice/navigation/{int(eid)}", token, method="GET", session=axeane_sess
	) or []
	if not isinstance(raw_exercices, list):
		raw_exercices = []

	raw_journals = []
	if do_journals or do_transactions:
		_prog(0.06, _("Récupération des Journaux comptables..."))
		try:
			raw_journals = _fetch_axeane_json(
				f"{base_url}/configJournaux/list/entrepriseJournaux/{int(eid)}",
				token,
				method="GET",
				session=axeane_sess,
			) or []
		except Exception:
			raw_journals = []

	raw_accounts = []
	if do_coa or do_tiers or do_transactions:
		_prog(0.10, _("Récupération du Plan Comptable (Comptes & Tiers)..."))
		try:
			raw_accounts = _fetch_axeane_json(
				f"{base_url}/configComptesComptable/list/comptesWithAllInfo/{int(eid)}",
				token,
				method="GET",
				session=axeane_sess,
			) or []
		except Exception:
			raw_accounts = []

	raw_treso = []
	try:
		raw_treso = _fetch_axeane_json(
			f"{base_url}/configFluxTresorerie/tresorerieOperationsByEntreprise/{int(eid)}",
			token,
			method="GET",
			session=axeane_sess,
		) or []
	except Exception:
		raw_treso = []

	tax_rates: list[dict[str, Any]] = []
	if do_taxes:
		_prog(0.11, _("Récupération des taux de taxe Axeane..."))
		try:
			raw_tr = _fetch_axeane_json(
				f"{base_url}/taux_taxe/getAllByEntrepriseNative/{int(eid)}",
				token,
				method="GET",
				session=axeane_sess,
				max_retries=2,
			)
			if isinstance(raw_tr, list):
				tax_rates = raw_tr
		except Exception:
			tax_rates = []

	tiers_novia: list[dict[str, Any]] = []
	tiers_comptable: list[dict[str, Any]] = []
	if do_tiers:
		_prog(0.12, _("Récupération des Tiers (Novia & Comptables)..."))
		try:
			raw_tn = _fetch_axeane_json(
				f"{base_url}/tier_novia/getAllByEntreprise/{int(eid)}",
				token,
				method="GET",
				session=axeane_sess,
				max_retries=2,
			)
			if isinstance(raw_tn, list):
				tiers_novia = raw_tn
		except Exception:
			tiers_novia = []
		try:
			raw_tc = _fetch_axeane_json(
				f"{base_url}/configComptesComptable/listTierComptable/{int(eid)}",
				token,
				method="GET",
				session=axeane_sess,
				max_retries=2,
			)
			if isinstance(raw_tc, list):
				tiers_comptable = raw_tc
		except Exception:
			tiers_comptable = []

	modeles_ecriture: list[dict[str, Any]] = []
	if do_journal_models:
		_prog(0.13, _("Récupération des Modèles d'écriture..."))
		try:
			raw_me = _fetch_axeane_json(
				f"{base_url}/modeleEcriture/getModeleEcritureByEntreprise/{int(eid)}",
				token,
				method="GET",
				session=axeane_sess,
				max_retries=2,
			)
			if isinstance(raw_me, list):
				modeles_ecriture = raw_me
		except Exception:
			modeles_ecriture = []

	currencies: list[dict[str, Any]] = []
	try:
		raw_cur = _fetch_axeane_json(
			f"{base_url}/devises/list/assignedDevises",
			token,
			method="GET",
			session=axeane_sess,
			max_retries=2,
		)
		if isinstance(raw_cur, list):
			currencies = raw_cur
	except Exception:
		currencies = []

	taux_tfp: Any = None
	try:
		taux_tfp = _fetch_axeane_json(
			f"{base_url}/entreprise/tauxTfp/{int(eid)}",
			token,
			method="GET",
			session=axeane_sess,
			max_retries=2,
		)
	except Exception:
		taux_tfp = None

	_prog(0.14, _("Récupération de la configuration DM..."))
	dm_familles, dm_rubriques = _fetch_dm_config(base_url, token, int(eid), axeane_sess)

	filtered_exercices = []
	for ex in raw_exercices:
		if not isinstance(ex, dict):
			continue
		ex_id = cint(ex.get("exerciceId") or ex.get("id"))
		if not selected_ex_ids or ex_id in selected_ex_ids:
			filtered_exercices.append(ex)

	exercice_data: list[dict[str, Any]] = []
	total_ex = max(1, len(filtered_exercices))
	for ex_idx, ex in enumerate(filtered_exercices):
		ex_id = cint(ex.get("exerciceId") or ex.get("id"))
		annee = cint(ex.get("annee"))
		gl_rows: list[dict[str, Any]] = []

		yr = annee or datetime.now(AXEANE_TZ).year
		start_ms = ex.get("dateDebut")
		end_ms = ex.get("dateFin")
		if start_ms is None:
			start_ms = int(datetime(yr, 1, 1, 0, 0, 0, tzinfo=AXEANE_TZ).timestamp() * 1000)
		if end_ms is None:
			end_ms = int(datetime(yr, 12, 31, 23, 59, 59, 999000, tzinfo=AXEANE_TZ).timestamp() * 1000)

		ex_frac_start = 0.16 + (ex_idx / total_ex) * 0.64
		ex_frac_span = 0.64 / total_ex

		if do_transactions:
			page = 0
			page_size = 500
			max_pages = 1000
			while page < max_pages:
				if page > 0:
					time.sleep(0.25)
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
				data = _fetch_axeane_json(
					url,
					token,
					method="POST",
					payload=payload,
					session=axeane_sess,
					max_retries=3,
				)
				rows = data if isinstance(data, list) else (data.get("content") or []) if isinstance(data, dict) else []
				for r in rows:
					if isinstance(r, dict):
						gl_rows.append(r)
				total_pages = data.get("totalPages") if isinstance(data, dict) else None
				page_ratio = ((page + 1) / cint(total_pages)) if total_pages and cint(total_pages) > 0 else min(0.95, (page + 1) / 20.0)
				_prog(
					ex_frac_start + ex_frac_span * (0.10 + 0.65 * page_ratio),
					f"Grand Livre {annee} : page {page + 1}{f'/{total_pages}' if total_pages else ''} ({len(gl_rows)} lignes)...",
				)
				if not rows:
					break
				if isinstance(data, dict):
					if data.get("last") is True or (total_pages is not None and page + 1 >= cint(total_pages)):
						break
				elif len(rows) < page_size:
					break
				page += 1

		pieces_payload: list[dict[str, Any]] = []
		if do_pieces:
			iso_deb = _to_iso_date(start_ms, f"{yr}-01-01")
			iso_fin = _to_iso_date(end_ms, f"{yr}-12-31")
			d_deb_fr = _iso_to_ddmmyyyy(iso_deb, f"01.01.{yr}")
			d_fin_fr = _iso_to_ddmmyyyy(iso_fin, f"31.12.{yr}")
			pieces_payload = _fetch_pieces_for_exercice(
				base_url,
				token,
				int(eid),
				ex_id,
				d_deb_fr,
				d_fin_fr,
				axeane_sess,
				include_pdfs=include_pdfs,
				progress_cb=lambda msg: _prog(ex_frac_start + ex_frac_span * 0.9, msg),
			)

		dm_calculs: list[dict[str, Any]] = []
		dm_status_by_month: dict[str, Any] = {}
		if do_dm_declarations:
			try:
				raw_stat = _fetch_axeane_json(
					f"{base_url}/declarationMensuelle/statutParMois/{int(ex_id)}",
					token,
					method="GET",
					session=axeane_sess,
					max_retries=2,
				)
				if isinstance(raw_stat, dict):
					dm_status_by_month = raw_stat
			except Exception:
				dm_status_by_month = {}
			try:
				raw_dmc = _fetch_axeane_json(
					f"{base_url}/declarationMensuelle/getAllCalculatedDeclarationsMensuelles/{int(ex_id)}",
					token,
					method="GET",
					session=axeane_sess,
					max_retries=2,
				)
				if isinstance(raw_dmc, list):
					for calc in raw_dmc:
						if not isinstance(calc, dict):
							continue
						entry = dict(calc)
						cid = calc.get("id")
						if cid is not None:
							try:
								time.sleep(0.15)
								det = _fetch_axeane_json(
									f"{base_url}/declarationMensuelle/getCalculDeclaration/{int(cid)}",
									token,
									method="GET",
									session=axeane_sess,
									max_retries=2,
								)
								if isinstance(det, dict):
									entry["detail"] = det
							except Exception:
								pass
						dm_calculs.append(entry)
			except Exception:
				dm_calculs = []

		drafts: list[dict[str, Any]] = []
		try:
			raw_dr = _fetch_axeane_json(
				f"{base_url}/ecritureComptable/getListBrouillonEcritures/{int(ex_id)}",
				token,
				method="GET",
				session=axeane_sess,
				max_retries=2,
			)
			if isinstance(raw_dr, list):
				drafts = raw_dr
		except Exception:
			drafts = []

		exercice_data.append(
			{
				"exercice_id": ex_id,
				"annee": annee,
				"grand_livre": gl_rows,
				"pieces": pieces_payload,
				"dm_calculs": dm_calculs,
				"dm_status_by_month": dm_status_by_month,
				"drafts": drafts,
			}
		)
		_prog(
			ex_frac_start + ex_frac_span,
			f"Exercice {annee} terminé ({len(gl_rows)} lignes GL, {len(pieces_payload)} pièces).",
		)

	mapped_company = _map_axeane_company(raw_company)
	bundle: dict[str, Any] = {
		"company": mapped_company if do_master else {"code": mapped_company.get("code")},
		"exercices": filtered_exercices if (do_exercices or do_transactions or do_pieces) else [],
		"journals": raw_journals if do_journals else [],
		"accounts": raw_accounts if (do_coa or do_tiers or do_taxes or do_banques or do_transactions) else [],
		"tax_rates": tax_rates,
		"tiers_novia": tiers_novia,
		"tiers_comptable": tiers_comptable,
		"modeles_ecriture": modeles_ecriture,
		"currencies": currencies,
		"taux_tfp": taux_tfp,
		"treasury_ops": raw_treso,
		"dm_familles": dm_familles,
		"dm_rubriques": dm_rubriques,
		"exercice_data": exercice_data,
	}
	return bundle


def _aggregate_import_results(results: list[dict[str, Any]], dry_run: bool) -> dict[str, Any]:
	totals = {
		"accounts_inserted": 0,
		"clients_created": 0,
		"fournisseurs_created": 0,
		"tiers_updated": 0,
		"tax_models_created": 0,
		"tax_models_updated": 0,
		"tax_accounts_skipped_rs": 0,
		"banques_created": 0,
		"journal_models_created": 0,
		"tiers_novia_count": 0,
		"tiers_comptable_count": 0,
		"tax_rates_api_count": 0,
		"dm_calculs_count": 0,
		"dm_declarations_created": 0,
		"drafts_count": 0,
		"journals_created": 0,
		"treasury_ops_created": 0,
		"dm_familles_created": 0,
		"dm_rubriques_created": 0,
		"pieces_created": 0,
		"gl_rows_inserted": 0,
		"exercices": 0,
	}
	companies_ok = 0
	companies_failed = 0
	warnings: list[str] = []
	for r in results:
		if not r.get("ok"):
			companies_failed += 1
			warnings.append(f"Entreprise {r.get('entreprise_id')}: {cstr(r.get('error') or 'échec')}")
			continue
		companies_ok += 1
		for key in (
			"accounts_inserted",
			"clients_created",
			"fournisseurs_created",
			"tiers_updated",
			"tax_models_created",
			"tax_models_updated",
			"tax_accounts_skipped_rs",
			"banques_created",
			"journal_models_created",
			"tiers_novia_count",
			"tiers_comptable_count",
			"tax_rates_api_count",
			"dm_calculs_count",
			"dm_declarations_created",
			"drafts_count",
			"journals_created",
			"treasury_ops_created",
			"dm_familles_created",
			"dm_rubriques_created",
			"pieces_created",
			"exercices",
		):
			totals[key] += cint(r.get(key) or 0)
		for item in r.get("ledger") or []:
			totals["gl_rows_inserted"] += cint(item.get("rows_inserted") or 0)
		warnings.extend(cstr(w) for w in (r.get("warnings") or []))
	return {
		"ok": companies_ok > 0 and companies_failed == 0,
		"dry_run": cint(dry_run),
		"all_companies": 1,
		"companies_count": len(results),
		"companies_ok": companies_ok,
		"companies_failed": companies_failed,
		"companies": results,
		"totals": totals,
		"warnings": warnings,
	}


def _execute_bridge_import(
	token: str,
	base_url: str,
	eid: int,
	selected_ex_ids: list[int],
	opts: dict[str, Any],
	bridge_job_id: str = "",
	all_companies: bool = False,
) -> dict[str, Any]:
	full_import = bool(cint(all_companies)) or not cint(eid)
	opts = dict(opts or {})
	if full_import:
		# Full bridge import: every enterprise under the JWT and all of its data.
		for flag in (
			"import_master_data",
			"import_exercices",
			"import_chart_of_accounts",
			"create_clients_suppliers",
			"import_tax_models",
			"import_banques",
			"import_journal_models",
			"import_dm_declarations",
			"import_journals",
			"import_transactions",
			"import_pieces",
		):
			opts[flag] = 1
		opts.setdefault("include_pdfs", 1)

	do_master = bool(cint(opts.get("import_master_data", 1)))
	do_tiers = bool(cint(opts.get("create_clients_suppliers", 1)))
	do_taxes = bool(cint(opts.get("import_tax_models", 1)))
	do_banques = bool(cint(opts.get("import_banques", 1)))
	do_journal_models = bool(cint(opts.get("import_journal_models", 1)))
	do_dm_declarations = bool(cint(opts.get("import_dm_declarations", 1)))
	do_transactions = bool(cint(opts.get("import_transactions", 1)))
	replace_ledger = bool(cint(opts.get("replace_existing_ledger", 1)))
	dry_run = bool(cint(opts.get("dry_run", 0)))

	axeane_sess = _make_axeane_session(token)

	if full_import:
		_set_job_state(bridge_job_id, "running", _("Découverte de toutes les entreprises du JWT..."), 2)
		companies = _discover_all_companies(token, base_url, session=axeane_sess)
		if not companies:
			frappe.throw(_("Aucune entreprise trouvée pour ce jeton Axeane."))
		target_ids = [int(c["entreprise_id"]) for c in companies]
		selected_ex_ids = []
	else:
		target_ids = [int(eid)]

	total = max(1, len(target_ids))
	share = 94.0 / total
	results: list[dict[str, Any]] = []

	for idx, target_id in enumerate(target_ids):
		base_pct = 4.0 + idx * share

		prefix = f"[{idx + 1}/{total}] " if total > 1 else ""

		def _progress(frac: float, msg: str, _base: float = base_pct, _prefix: str = prefix) -> None:
			_set_job_state(bridge_job_id, "running", f"{_prefix}{msg}", int(_base + frac * share))

		try:
			bundle = _extract_company_bundle(
				token,
				base_url,
				target_id,
				selected_ex_ids,
				dict(opts),
				axeane_sess,
				progress_cb=_progress,
			)
			_progress(0.92, _("Intégration ERPNext (entreprise {0})...").format(target_id))
			try:
				frappe.db.sql("SELECT 1")
			except Exception:
				frappe.db.connect()
			result = sync_axeane_bundle(
				bundle,
				replace_ledger=1 if replace_ledger else 0,
				materialize=1 if do_transactions else 0,
				dry_run=1 if dry_run else 0,
				sync_master=1 if do_master else 0,
				sync_tiers=1 if do_tiers else 0,
				sync_taxes=1 if do_taxes else 0,
				sync_banques=1 if do_banques else 0,
				sync_journal_models=1 if do_journal_models else 0,
				sync_dm_declarations=1 if do_dm_declarations else 0,
			)
			result["entreprise_id"] = target_id
			results.append(result)
		except Exception as exc:
			try:
				frappe.db.rollback()
			except Exception:
				pass
			results.append({"ok": False, "entreprise_id": target_id, "error": cstr(exc), "warnings": []})

	if full_import:
		agg = _aggregate_import_results(results, dry_run)
		msg = _("Importation complète terminée : {0} entreprise(s), {1} échec(s).").format(
			len(results), agg["companies_failed"]
		)
		_set_job_state(bridge_job_id, "done", msg, 100, result=agg)
		return agg

	res = results[0]
	if not res.get("ok"):
		raise RuntimeError(res.get("error") or _("Échec de l'importation."))
	_set_job_state(bridge_job_id, "done", _("Importation terminée avec succès."), 100, result=res)
	return res


def run_bridge_import_job(
	bridge_job_id: str,
	token: str,
	base_url: str,
	eid: int,
	selected_ex_ids: list[int],
	opts: dict[str, Any],
	all_companies: bool = False,
) -> None:
	try:
		_execute_bridge_import(
			token,
			base_url,
			eid,
			selected_ex_ids,
			opts,
			bridge_job_id=bridge_job_id,
			all_companies=all_companies,
		)
	except Exception as exc:
		frappe.db.rollback()
		err_text = cstr(exc) or frappe.get_traceback()
		frappe.log_error("Axeane Bridge background import failed", frappe.get_traceback())
		_set_job_state(bridge_job_id, "error", _("Échec de l'importation."), 100, error=err_text)


@frappe.whitelist()
def run_bridge_import(
	jwt_token: str,
	base_url: str,
	entreprise_id: int | str = 0,
	exercice_ids: str | list | None = None,
	options: dict | str | None = None,
	all_companies: int | str | bool = 1,
) -> dict[str, Any]:
	"""Enqueue the Axeane import on the long worker queue so large imports never
	hit Gunicorn's 120s HTTP timeout, and return a job_id for live polling.

	Defaults to importing EVERY enterprise under the JWT and ALL of its data
	(all exercices, accounts, tiers, journals, treasury ops, DM config, pieces,
	and Grand Livre). Pass `all_companies=0` plus an `entreprise_id` to restrict
	to a single company.
	"""
	_check_permissions()
	token = cstr(jwt_token or "").strip()
	if not token:
		cached_token, _cached_info = _read_local_cached_token()
		token = cached_token
	if not token:
		frappe.throw(_("Veuillez fournir un jeton JWT Axeane valide."))

	base_url = (base_url or DEFAULT_AXEANE_URL).rstrip("/")
	eid = cint(entreprise_id)
	full_import = bool(cint(all_companies)) or not eid
	if not full_import and not eid:
		frappe.throw(_("Veuillez sélectionner une Entreprise Axeane ou activer l'import de toutes les entreprises du JWT."))

	opts = json.loads(options) if isinstance(options, str) else (options or {})

	selected_ex_ids: list[int] = []
	if isinstance(exercice_ids, str):
		try:
			parsed_ex = json.loads(exercice_ids)
			selected_ex_ids = [cint(x) for x in parsed_ex if cint(x)]
		except Exception:
			selected_ex_ids = [cint(x.strip()) for x in exercice_ids.split(",") if x.strip().isdigit()]
	elif isinstance(exercice_ids, list):
		selected_ex_ids = [cint(x) for x in exercice_ids if cint(x)]

	bridge_job_id = uuid.uuid4().hex[:16]
	rq_job_id = f"axeane_bridge_{eid or 'ALL'}_{bridge_job_id}"
	_set_job_state(bridge_job_id, "queued", _("Tâche mise en file d'attente (worker long)..."), 2)
	frappe.cache.set_value(f"{JOB_CACHE_PREFIX}{bridge_job_id}:rq", rq_job_id, expires_in_sec=14400)

	frappe.enqueue(
		"erpnext.custom_modules.organization.doctype.axeane_bridge.axeane_bridge.run_bridge_import_job",
		queue="long",
		timeout=14400,
		job_id=rq_job_id,
		bridge_job_id=bridge_job_id,
		token=token,
		base_url=base_url,
		eid=eid,
		selected_ex_ids=selected_ex_ids,
		opts=opts,
		all_companies=full_import,
	)
	return {"queued": True, "job_id": bridge_job_id, "all_companies": full_import}


@frappe.whitelist()
def get_import_job_status(job_id: str) -> dict[str, Any]:
	"""Poll live progress / result of an enqueued Axeane Bridge import."""
	_check_permissions()
	clean_job_id = cstr(job_id).strip()
	state = frappe.cache.get_value(f"{JOB_CACHE_PREFIX}{clean_job_id}")
	if not state:
		return {"status": "unknown", "message": _("Tâche introuvable ou expirée."), "pct": 0}
	if state.get("status") in ("queued", "running"):
		rq_job_id = frappe.cache.get_value(f"{JOB_CACHE_PREFIX}{clean_job_id}:rq")
		if rq_job_id:
			try:
				from rq.exceptions import NoSuchJobError
				from rq.job import Job
				from frappe.utils.background_jobs import get_redis_conn

				full_rq_id = f"{frappe.local.site}||{rq_job_id}"
				try:
					job = Job.fetch(full_rq_id, connection=get_redis_conn())
					rq_status = job.get_status(refresh=True)
					if rq_status in ("failed", "stopped", "canceled"):
						exc_tail = cstr(getattr(job, "exc_info", "") or "")[-800:].strip()
						err_msg = exc_tail or _("Tâche interrompue par le worker (timeout ou redémarrage).")
						_set_job_state(clean_job_id, "error", _("Échec de l'importation."), state.get("pct", 0), error=err_msg)
						return frappe.cache.get_value(f"{JOB_CACHE_PREFIX}{clean_job_id}")
				except NoSuchJobError:
					updated_at = cstr(state.get("updated_at") or "")
					if updated_at:
						try:
							age_s = (datetime.now(timezone.utc) - datetime.fromisoformat(updated_at)).total_seconds()
						except Exception:
							age_s = 0
						if age_s > 120:
							err_msg = _("Tâche RQ introuvable ou arrêtée brutalement par le worker.")
							_set_job_state(clean_job_id, "error", _("Échec de l'importation."), state.get("pct", 0), error=err_msg)
							return frappe.cache.get_value(f"{JOB_CACHE_PREFIX}{clean_job_id}")
			except Exception:
				pass
	return state

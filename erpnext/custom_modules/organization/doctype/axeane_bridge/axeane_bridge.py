# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Axeane Bridge DocType Controller: UI inspection of Axeane JWT tokens and
background-queued import of Master Data, Chart of Accounts, Clients (411),
Suppliers (401), Journals, Exercices, and Transactions into ERPNext."""

from __future__ import annotations

import base64
import json
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlsplit

import frappe
import requests
from requests.adapters import HTTPAdapter
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, cstr
from zoneinfo import ZoneInfo

from erpnext.custom_modules.organization.context import (
	ENTREPRISE_DEFAULT,
	EXERCICE_DEFAULT,
)
from erpnext.custom_modules.organization.axeane_bridge import (
	FACTURATION_DOCTYPE_BY_TYPE_PIECE,
	_check_permissions,
	_sync_accounts,
	_sync_banques,
	_sync_dm_config,
	_sync_dm_declarations,
	_sync_entreprise,
	_sync_exercice_ledger,
	_sync_exercices,
	_sync_journal_models,
	_sync_journals,
	_sync_pieces,
	_sync_tax_models,
	_sync_taux_tfp,
	_sync_tiers,
	_sync_treasury_ops,
	_to_iso_date,
	piece_has_attachment,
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


# Strictly enforced Read-Only allowlist mirrored from kompta_sdk.client.
# The bridge can ONLY read from Axeane; every non-allowlisted or mutating
# request is rejected BEFORE touching the network.
AXEANE_READ_ONLY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
	("GET", re.compile(r"^/main/getusercontext/[^/]+$")),
	("GET", re.compile(r"^/main/server/ping$")),
	("GET", re.compile(r"^/entreprise/.+$")),
	("GET", re.compile(r"^/exercice/.+$")),
	("GET", re.compile(r"^/configJournaux/.+$")),
	("GET", re.compile(r"^/configComptesComptable/.+$")),
	("GET", re.compile(r"^/configFluxTresorerie/.+$")),
	("GET", re.compile(r"^/taux_taxe/.+$")),
	("GET", re.compile(r"^/devises/.+$")),
	("GET", re.compile(r"^/typeDocument/entreprise/.+$")),
	("GET", re.compile(r"^/familleDocumentController$")),
	("GET", re.compile(r"^/modeleEcriture/.+$")),
	("GET", re.compile(r"^/tier_novia/.+$")),
	("GET", re.compile(r"^/familleDeclarationMensuelle/findAllByEntreprise/\d+$")),
	("GET", re.compile(r"^/rubriqueDeclarationMensuelle/(findAllConfiguredByEntrepriseId|findAllByFamille|getRubriqueById)/\d+$")),
	("GET", re.compile(r"^/rubriqueDeclarationMensuelle/\d+$")),
	("GET", re.compile(r"^/declarationMensuelle/(getAllCalculatedDeclarationsMensuelles|getCalculDeclaration|getCalculDeclarationByExerciceId|findCalculDeclarationByExerciceByMois|statutParMois|getLastMonthOpenOrClosedByExerciseId|recapCalculeDecMens)/.+$")),
	("GET", re.compile(r"^/ecritureComptable/(getListBrouillonEcritures|getNumMvtJournal|getNumMvt|getIdMvt|getLastEcritureInfo|getNumberPages|getPdfOfPiceComptableV2|extractionDonneesOcr|foundEcritureByPieceByExercice)(?:/.*)?$")),
	("POST", re.compile(r"^/grandLivre/(getGrandLivreWithPagination|getTotauxParDevise|getGrandLivreAsPdf|getGrandLivreAsExcel/.+|getGrandLivreBrouillon/.+)$")),
	("POST", re.compile(r"^/pieceComptableController/(getNonComptabilisedPiecesComptableByExerciceForComptable|getRejectedSentPiecesComptableByExerciceForComptable|getRejectedSentPiecesComptableByExercice|getOcrData)/.+$")),
	("POST", re.compile(r"^/pieceComptableController/(getDocument|getDocumentPosition|searchDocumentByIdentifiantAndExercice)$")),
	("POST", re.compile(r"^/fileuploader/getFileWithPath$")),
)

AXEANE_MUTATING_TERMS = (
	"save", "modify", "correct", "validate", "reject", "delete", "supprimer",
	"clotur", "declotur", "inclurefamille", "updaterubrique", "copyall",
	"computedec", "analyseocr", "analyserenmasse", "genererenmasse", "generateecriture",
	"delettrage", "lettrer", "rapprocher", "derapprocher", "changestatus",
	"attachdoc", "taches/activite/heartbeat",
)


def _extract_axeane_service_path(url: str) -> str:
	parsed = urlsplit(cstr(url))
	path = parsed.path or ""
	if path.startswith("/service/"):
		return path[len("/service"):]
	idx = path.find("/service/")
	if idx >= 0:
		return path[idx + len("/service"):]
	return path


def _assert_axeane_read_only(method: str, url: str) -> None:
	"""Hard security gate: block any non-read-only request to Axeane.

	Checks the explicit read-only allowlist first (so read endpoints like
	getRejectedSentPiecesComptable... are allowed), then rejects any
	mutating term or non-allowlisted endpoint."""
	m = cstr(method or "GET").upper().strip()
	if m not in ("GET", "POST"):
		raise PermissionError(f"Axeane Bridge est strictement en lecture seule (méthode bloquée: {m}).")
	rel_path = _extract_axeane_service_path(url)
	if any(allowed_m == m and pat.match(rel_path) for allowed_m, pat in AXEANE_READ_ONLY_PATTERNS):
		return
	lower_path = rel_path.lower()
	for term in AXEANE_MUTATING_TERMS:
		if term in lower_path:
			raise PermissionError(f"Axeane Bridge est en lecture seule (terme interdit '{term}' sur {rel_path}).")
	raise PermissionError(f"Axeane Bridge est en lecture seule (endpoint non autorisé: {m} {rel_path}).")


class _AxeaneRateLimiter:
	"""Thread-safe adaptive pacing to keep Axeane fast AND healthy."""

	def __init__(self, min_interval: float = 0.06, max_interval: float = 1.5) -> None:
		self._lock = threading.Lock()
		self._base_interval = min_interval
		self._interval = min_interval
		self._max_interval = max_interval
		self._next_ts = 0.0
		self._ok_streak = 0

	def wait(self) -> None:
		with self._lock:
			now = time.monotonic()
			sleep_s = self._next_ts - now
			if sleep_s > 0:
				target = self._next_ts
			else:
				sleep_s = 0.0
				target = now
			self._next_ts = target + self._interval
		if sleep_s > 0:
			time.sleep(sleep_s)

	def on_success(self) -> None:
		with self._lock:
			self._ok_streak += 1
			if self._ok_streak >= 8 and self._interval > self._base_interval:
				self._interval = max(self._base_interval, self._interval * 0.8)
				self._ok_streak = 0

	def on_throttle(self) -> None:
		with self._lock:
			self._ok_streak = 0
			self._interval = min(self._max_interval, max(0.25, self._interval * 1.8))


def _ensure_db_conn() -> None:
	try:
		frappe.db.sql("SELECT 1")
	except Exception:
		frappe.db.connect()


def _make_axeane_session(token: str) -> requests.Session:
	sess = requests.Session()
	adapter = HTTPAdapter(pool_connections=6, pool_maxsize=6, max_retries=0)
	sess.mount("https://", adapter)
	sess.mount("http://", adapter)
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
			"User-Agent": "axeane-erpnext-bridge/2.0-readonly",
		}
	)
	return sess


_ACTIVE_TRACKER_LOCK = threading.Lock()
_ACTIVE_TRACKER: Any = None


def _set_active_tracker(tracker: Any) -> None:
	global _ACTIVE_TRACKER
	with _ACTIVE_TRACKER_LOCK:
		_ACTIVE_TRACKER = tracker


def _get_active_tracker() -> Any:
	with _ACTIVE_TRACKER_LOCK:
		return _ACTIVE_TRACKER


def _emit_term(msg: str, level: str = "INFO", tag: str = "") -> None:
	tr = _get_active_tracker()
	if tr is not None:
		tr.term(msg, level=level, tag=tag)


def _fetch_axeane_json(
	url: str,
	token: str,
	method: str = "GET",
	payload: Any = None,
	timeout: float = 45.0,
	session: requests.Session | None = None,
	max_retries: int = 4,
	progress_cb: Callable[[str], None] | None = None,
	rate_limiter: _AxeaneRateLimiter | None = None,
) -> Any:
	_assert_axeane_read_only(method, url)
	rel = _extract_axeane_service_path(url)
	m = method.upper()
	sess = session or _make_axeane_session(token)
	backoffs = (4, 10, 20, 35)
	last_resp = None
	for attempt in range(max_retries + 1):
		if rate_limiter:
			rate_limiter.wait()
		t0 = time.monotonic()
		if m == "POST":
			resp = sess.post(url, json=payload, timeout=timeout)
		else:
			resp = sess.get(url, timeout=timeout)
		dt_ms = int((time.monotonic() - t0) * 1000)
		last_resp = resp
		if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
			if rate_limiter:
				rate_limiter.on_throttle()
			retry_after = resp.headers.get("Retry-After")
			wait_s = backoffs[min(attempt, len(backoffs) - 1)]
			if retry_after and retry_after.strip().isdigit():
				wait_s = max(wait_s, min(60, int(retry_after.strip())))
			_emit_term(f"{m} {rel} -> HTTP {resp.status_code} ({dt_ms}ms) · retry {attempt + 1}/{max_retries} in {wait_s}s", level="WARN", tag="HTTP")
			if progress_cb:
				progress_cb(f"Limite API Axeane ({resp.status_code}), pause {wait_s}s avant nouvelle tentative...")
			time.sleep(wait_s)
			continue
		if resp.status_code < 400 and rate_limiter:
			rate_limiter.on_success()
		sz_kb = len(resp.content or b"") / 1024.0
		lvl = "HTTP" if resp.status_code < 400 else "ERR"
		_emit_term(f"{m} {rel} -> HTTP {resp.status_code} ({dt_ms}ms, {sz_kb:.1f} KB)", level=lvl, tag="HTTP")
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
	timeout: float = 25.0,
	rate_limiter: _AxeaneRateLimiter | None = None,
) -> bytes | None:
	_assert_axeane_read_only(method, url)
	sess = session or _make_axeane_session(token)
	headers = {"Accept": "*/*", "Content-Type": "application/json"}
	rel = _extract_axeane_service_path(url)
	m = method.upper()
	if rate_limiter:
		rate_limiter.wait()
	t0 = time.monotonic()
	try:
		if m == "POST":
			resp = sess.post(url, data=data, headers=headers, timeout=timeout)
		else:
			resp = sess.get(url, headers=headers, timeout=timeout)
	except requests.RequestException as exc:
		_emit_term(f"PDF {m} {rel} -> network error: {exc}", level="WARN", tag="PDF")
		return None
	dt_ms = int((time.monotonic() - t0) * 1000)
	if resp.status_code in (429, 502, 503, 504):
		if rate_limiter:
			rate_limiter.on_throttle()
		_emit_term(f"PDF {m} {rel} -> HTTP {resp.status_code} ({dt_ms}ms) throttled", level="WARN", tag="PDF")
		return None
	if resp.status_code == 200 and resp.content.startswith(b"%PDF"):
		if rate_limiter:
			rate_limiter.on_success()
		_emit_term(f"PDF {m} {rel} -> 200 OK ({dt_ms}ms, {len(resp.content) / 1024.0:.1f} KB)", level="OK", tag="PDF")
		return resp.content
	_emit_term(f"PDF {m} {rel} -> HTTP {resp.status_code} ({dt_ms}ms) no PDF", level="INFO", tag="PDF")
	return None


def _fetch_axeane_pdf(
	base_url: str,
	piece_comptable_id: int,
	file_path: str | None,
	token: str,
	session: requests.Session | None = None,
	rate_limiter: _AxeaneRateLimiter | None = None,
) -> bytes | None:
	pdf = _fetch_axeane_bytes(
		f"{base_url}/ecritureComptable/getPdfOfPiceComptableV2/{int(piece_comptable_id)}",
		token,
		session=session,
		rate_limiter=rate_limiter,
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
			rate_limiter=rate_limiter,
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
	extra: dict[str, Any] | None = None,
) -> None:
	if not bridge_job_id:
		return
	payload: dict[str, Any] = {
		"job_id": bridge_job_id,
		"status": status,
		"message": message,
		"pct": max(0, min(100, cint(pct))),
		"result": result,
		"error": error,
		"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
	}
	if extra:
		payload.update(extra)
	frappe.cache.set_value(f"{JOB_CACHE_PREFIX}{bridge_job_id}", payload, expires_in_sec=14400)


class _LiveJobTracker:
	"""Thread-safe tracker streaming phase, counters, feed, and detailed
	console terminal lines into Redis with throttling."""

	_LEVEL_MAP = {
		"info": "INFO",
		"success": "OK",
		"warning": "WARN",
		"error": "ERR",
	}

	def __init__(self, bridge_job_id: str) -> None:
		self._lock = threading.Lock()
		self.job_id = bridge_job_id
		self.phase = "auth"
		self.current_company = ""
		self.current_exercice = ""
		self.pct = 2
		self.message = ""
		self.feed: list[dict[str, str]] = []
		self.terminal: list[dict[str, str]] = []
		self.stats: dict[str, int] = {
			"companies_total": 0,
			"companies_done": 0,
			"exercices_done": 0,
			"accounts_inserted": 0,
			"clients_created": 0,
			"fournisseurs_created": 0,
			"tax_models_created": 0,
			"banques_created": 0,
			"journal_models_created": 0,
			"journals_created": 0,
			"treasury_ops_created": 0,
			"gl_rows_inserted": 0,
			"pieces_created": 0,
			"pdfs_saved": 0,
			"pdfs_skipped": 0,
			"dm_declarations_created": 0,
		}
		self._last_flush = 0.0

	def term(self, msg: str, *, level: str = "INFO", tag: str = "") -> None:
		should_flush = False
		with self._lock:
			ts = datetime.now(AXEANE_TZ).strftime("%H:%M:%S.%f")[:-3]
			self.terminal.append(
				{
					"ts": ts,
					"level": (level or "INFO").upper(),
					"tag": (tag or self.phase or "SYS").upper()[:8],
					"msg": cstr(msg),
				}
			)
			if len(self.terminal) > 250:
				self.terminal = self.terminal[-250:]
			if (time.monotonic() - self._last_flush) >= 0.45:
				should_flush = True
		if should_flush:
			try:
				self.flush()
			except Exception:
				pass

	def log(
		self,
		msg: str,
		*,
		phase: str | None = None,
		pct: int | None = None,
		level: str = "info",
		force: bool = False,
		record_feed: bool = True,
	) -> None:
		should_flush = force
		with self._lock:
			if phase:
				self.phase = phase
			if pct is not None:
				self.pct = max(0, min(100, cint(pct)))
			self.message = msg
			ts_short = datetime.now(AXEANE_TZ).strftime("%H:%M:%S")
			ts_ms = datetime.now(AXEANE_TZ).strftime("%H:%M:%S.%f")[:-3]
			if record_feed:
				self.feed.append({"ts": ts_short, "level": level, "phase": self.phase, "msg": msg})
				if len(self.feed) > 50:
					self.feed = self.feed[-50:]
			t_lvl = self._LEVEL_MAP.get(level, level.upper())
			self.terminal.append(
				{
					"ts": ts_ms,
					"level": t_lvl,
					"tag": (self.phase or "SYS").upper()[:8],
					"msg": cstr(msg),
				}
			)
			if len(self.terminal) > 250:
				self.terminal = self.terminal[-250:]
			if (time.monotonic() - self._last_flush) >= 0.35:
				should_flush = True
		if should_flush:
			self.flush()

	def inc(self, key: str, delta: int = 1) -> None:
		with self._lock:
			self.stats[key] = self.stats.get(key, 0) + cint(delta)

	def flush(self, status: str = "running", result: dict[str, Any] | None = None, error: str = "") -> None:
		with self._lock:
			self._last_flush = time.monotonic()
			extra = {
				"phase": self.phase,
				"current_company": self.current_company,
				"current_exercice": self.current_exercice,
				"live_stats": dict(self.stats),
				"feed": list(self.feed[-40:]),
				"terminal": list(self.terminal[-200:]),
				"read_only_axeane": True,
				"pdf_folder": "Home/Facturation",
			}
			msg = self.message
			pct = self.pct
		_set_job_state(self.job_id, status, msg, pct, result=result, error=error, extra=extra)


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
			"pdfs_saved",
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


def _stream_pieces_for_exercice(
	base_url: str,
	token: str,
	entreprise: str,
	exercice_name: str,
	exercice_id: int,
	d_deb_fr: str,
	d_fin_fr: str,
	axeane_sess: requests.Session,
	rate_limiter: _AxeaneRateLimiter,
	*,
	include_pdfs: bool,
	dry_run: bool,
	warnings: list[str],
	piece_stats: dict[str, int],
	tracker: _LiveJobTracker,
	progress_cb: Callable[[str], None] | None = None,
) -> tuple[int, int, int]:
	"""Stream pieces from Axeane queues, downloading PDFs concurrently in small
	batches (raw bytes, skipping already-attached docs), and saving immediately
	into the Facturation workspace (Home/Facturation)."""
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
	total_created = 0
	pdfs_before = piece_stats.get("pdfs_saved", 0)
	pdfs_skipped = 0
	BATCH_SIZE = 10

	for queue_name, url, payload in endpoints:
		try:
			raw_rows = _fetch_axeane_json(
				url,
				token,
				method="POST",
				payload=payload,
				session=axeane_sess,
				max_retries=2,
				rate_limiter=rate_limiter,
			)
		except PermissionError:
			raise
		except Exception:
			continue

		q_items: list[dict[str, Any]] = []
		for r in (raw_rows if isinstance(raw_rows, list) else []):
			if not isinstance(r, dict):
				continue
			pid = r.get("pieceComptableId")
			if pid is None:
				continue
			pid_int = cint(pid)
			if pid_int in seen:
				continue
			seen.add(pid_int)
			q_items.append(
				{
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
			)

		if not q_items:
			continue

		for start in range(0, len(q_items), BATCH_SIZE):
			batch = q_items[start : start + BATCH_SIZE]

			if include_pdfs:
				to_download: list[dict[str, Any]] = []
				for item in batch:
					tp_key = cstr(item.get("type_piece") or "").upper()
					if tp_key not in FACTURATION_DOCTYPE_BY_TYPE_PIECE:
						continue
					has_att, _dt, _name = piece_has_attachment(entreprise, exercice_name, item)
					if has_att:
						pdfs_skipped += 1
						tracker.inc("pdfs_skipped", 1)
						continue
					to_download.append(item)

				if to_download:
					def _dl_one(it: dict[str, Any]) -> tuple[dict[str, Any], bytes | None]:
						pdf = _fetch_axeane_pdf(
							base_url,
							it["piece_comptable_id"],
							it.get("path"),
							token,
							session=axeane_sess,
							rate_limiter=rate_limiter,
						)
						return it, pdf

					with ThreadPoolExecutor(max_workers=2) as pool:
						futures = [pool.submit(_dl_one, it) for it in to_download]
						for fut in as_completed(futures):
							it, pdf = fut.result()
							if pdf:
								it["pdf_bytes"] = pdf

			_ensure_db_conn()
			prev_saved = piece_stats.get("pdfs_saved", 0)
			_, created_now = _sync_pieces(
				entreprise,
				exercice_name,
				batch,
				dry_run,
				warnings,
				piece_stats=piece_stats,
			)
			new_pdfs = piece_stats.get("pdfs_saved", 0) - prev_saved
			for item in batch:
				item.pop("pdf_bytes", None)
			if not dry_run:
				frappe.db.commit()
				tracker.term(f"COMMIT batch {queue_name} [{start + 1}-{min(start + BATCH_SIZE, len(q_items))}/{len(q_items)}] created={created_now} pdfs={new_pdfs}", level="SAVE", tag="FACT")
			total_created += created_now
			tracker.inc("pieces_created", created_now)
			tracker.inc("pdfs_saved", new_pdfs)
			if progress_cb:
				done_q = min(start + BATCH_SIZE, len(q_items))
				progress_cb(
					f"Pièces {queue_name} : {done_q}/{len(q_items)} sauvegardées ({piece_stats.get('pdfs_saved', 0) - pdfs_before} PDF dans Facturation)"
				)

	return total_created, piece_stats.get("pdfs_saved", 0) - pdfs_before, pdfs_skipped


def _stream_company_import(
	token: str,
	base_url: str,
	eid: int,
	selected_ex_ids: list[int],
	opts: dict[str, Any],
	axeane_sess: requests.Session,
	rate_limiter: _AxeaneRateLimiter,
	tracker: _LiveJobTracker,
	base_pct: float,
	share: float,
	prefix: str = "",
) -> dict[str, Any]:
	"""Read & persist a single Axeane company incrementally stage by stage."""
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
	replace_ledger = bool(cint(opts.get("replace_existing_ledger", 1)))
	dry_run = bool(cint(opts.get("dry_run", 0)))

	warnings: list[str] = []

	def _pct(frac: float) -> int:
		return int(base_pct + max(0.0, min(1.0, frac)) * share)

	# ── Stage 1: Company & Exercices -> save immediately ─────────────────────
	tracker.current_company = f"ID {eid}"
	tracker.current_exercice = ""
	tracker.log(f"{prefix}Lecture Entreprise & Exercices (ID {eid})...", phase="companies", pct=_pct(0.02), force=True)

	raw_company = _fetch_axeane_json(
		f"{base_url}/entreprise/getById/{int(eid)}",
		token,
		method="GET",
		session=axeane_sess,
		rate_limiter=rate_limiter,
	) or {}
	raw_exercices = _fetch_axeane_json(
		f"{base_url}/exercice/navigation/{int(eid)}",
		token,
		method="GET",
		session=axeane_sess,
		rate_limiter=rate_limiter,
	) or []
	if not isinstance(raw_exercices, list):
		raw_exercices = []

	mapped_company = _map_axeane_company(raw_company)
	company_label = cstr(mapped_company.get("raison_sociale") or mapped_company.get("code") or eid)
	tracker.current_company = company_label

	_ensure_db_conn()
	entreprise, ent_action = _sync_entreprise(
		mapped_company if do_master else {"code": mapped_company.get("code")},
		warnings,
		dry_run,
		sync_master=do_master,
	)
	ex_map, to_close, exercice_dates = _sync_exercices(
		entreprise,
		raw_exercices if (do_exercices or do_transactions or do_pieces) else [],
		dry_run,
	)
	if not dry_run:
		frappe.db.commit()
		tracker.term(f"COMMIT entreprise={entreprise} ({ent_action}), exercices={len(to_close)}", level="SAVE", tag="DB")
	tracker.log(f"{prefix}{company_label} : entreprise ({ent_action}) & {len(to_close)} exercice(s) enregistrés.", phase="companies", pct=_pct(0.06), force=True)

	# ── Stage 2: Parallel read-only referential fetch -> save immediately ────
	tracker.log(f"{prefix}{company_label} : lecture parallèle du référentiel...", phase="referential", pct=_pct(0.08), force=True)

	def _safe_get(path_url: str, default: Any = None) -> Any:
		try:
			return _fetch_axeane_json(
				path_url,
				token,
				method="GET",
				session=axeane_sess,
				max_retries=2,
				rate_limiter=rate_limiter,
			)
		except PermissionError:
			raise
		except Exception:
			return default

	tasks: dict[str, Callable[[], Any]] = {
		"treso": lambda: _safe_get(f"{base_url}/configFluxTresorerie/tresorerieOperationsByEntreprise/{int(eid)}", []),
		"currencies": lambda: _safe_get(f"{base_url}/devises/list/assignedDevises", []),
		"taux_tfp": lambda: _safe_get(f"{base_url}/entreprise/tauxTfp/{int(eid)}", None),
		"dm_familles": lambda: _map_dm_familles(_safe_get(f"{base_url}/familleDeclarationMensuelle/findAllByEntreprise/{int(eid)}", [])),
		"dm_rubriques": lambda: _map_dm_rubriques(_safe_get(f"{base_url}/rubriqueDeclarationMensuelle/findAllConfiguredByEntrepriseId/{int(eid)}", [])),
	}
	if do_journals or do_transactions:
		tasks["journals"] = lambda: _safe_get(f"{base_url}/configJournaux/list/entrepriseJournaux/{int(eid)}", [])
	if do_coa or do_tiers or do_taxes or do_banques or do_transactions:
		tasks["accounts"] = lambda: _safe_get(f"{base_url}/configComptesComptable/list/comptesWithAllInfo/{int(eid)}", [])
	if do_taxes:
		tasks["tax_rates"] = lambda: _safe_get(f"{base_url}/taux_taxe/getAllByEntrepriseNative/{int(eid)}", [])
	if do_tiers:
		tasks["tiers_novia"] = lambda: _safe_get(f"{base_url}/tier_novia/getAllByEntreprise/{int(eid)}", [])
		tasks["tiers_comptable"] = lambda: _safe_get(f"{base_url}/configComptesComptable/listTierComptable/{int(eid)}", [])
	if do_journal_models:
		tasks["modeles_ecriture"] = lambda: _safe_get(f"{base_url}/modeleEcriture/getModeleEcritureByEntreprise/{int(eid)}", [])

	ref_data: dict[str, Any] = {}
	with ThreadPoolExecutor(max_workers=3) as pool:
		fut_map = {pool.submit(fn): key for key, fn in tasks.items()}
		for fut in as_completed(fut_map):
			key = fut_map[fut]
			ref_data[key] = fut.result()

	raw_journals = ref_data.get("journals") if isinstance(ref_data.get("journals"), list) else []
	raw_accounts = ref_data.get("accounts") if isinstance(ref_data.get("accounts"), list) else []
	raw_treso = ref_data.get("treso") if isinstance(ref_data.get("treso"), list) else []
	tax_rates = ref_data.get("tax_rates") if isinstance(ref_data.get("tax_rates"), list) else []
	tiers_novia = ref_data.get("tiers_novia") if isinstance(ref_data.get("tiers_novia"), list) else []
	tiers_comptable = ref_data.get("tiers_comptable") if isinstance(ref_data.get("tiers_comptable"), list) else []
	modeles_ecriture = ref_data.get("modeles_ecriture") if isinstance(ref_data.get("modeles_ecriture"), list) else []
	currencies = ref_data.get("currencies") if isinstance(ref_data.get("currencies"), list) else []
	taux_tfp = ref_data.get("taux_tfp")
	dm_familles = ref_data.get("dm_familles") or []
	dm_rubriques = ref_data.get("dm_rubriques") or []

	_ensure_db_conn()
	account_by_number, acc_inserted = _sync_accounts(entreprise, raw_accounts, {}, dry_run)
	tracker.inc("accounts_inserted", acc_inserted)

	prev_ent = frappe.defaults.get_user_default(ENTREPRISE_DEFAULT)
	prev_ex = frappe.defaults.get_user_default(EXERCICE_DEFAULT)

	piece_stats: dict[str, int] = {"pdfs_saved": 0, "pdfs_attached_existing": 0}
	pieces_created = 0
	dm_declarations_created = 0
	dm_calculs_count = 0
	drafts_count = 0
	ledger_results: list[dict[str, Any]] = []
	tiers_counts = {"clients": 0, "fournisseurs": 0, "updated": 0}
	tax_stats = {"created": 0, "updated": 0, "skipped_rs_tiers": 0}
	banques_created = 0
	journal_models_created = 0
	journals_created = 0
	treso_created = 0
	dm_stats = {"familles": 0, "rubriques": 0}
	tfp_applied = None

	try:
		if not dry_run:
			frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, entreprise)
			if to_close:
				frappe.defaults.set_user_default(EXERCICE_DEFAULT, to_close[0][0])

		tiers_counts = _sync_tiers(
			entreprise,
			raw_accounts,
			account_by_number,
			dry_run,
			sync_tiers=do_tiers,
			tiers_novia=tiers_novia,
			tiers_comptable=tiers_comptable,
			warnings=warnings,
		)
		tracker.inc("clients_created", tiers_counts["clients"])
		tracker.inc("fournisseurs_created", tiers_counts["fournisseurs"])

		if do_taxes:
			tax_stats = _sync_tax_models(entreprise, tax_rates, raw_accounts, account_by_number, dry_run, warnings)
			tracker.inc("tax_models_created", tax_stats["created"])

		journals_created = _sync_journals(raw_journals if do_journals else [], set(), dry_run)
		tracker.inc("journals_created", journals_created)

		if do_banques:
			banques_created = _sync_banques(entreprise, raw_accounts, account_by_number, dry_run, warnings)
			tracker.inc("banques_created", banques_created)

		if do_journal_models:
			journal_models_created = _sync_journal_models(entreprise, modeles_ecriture, account_by_number, dry_run, warnings)
			tracker.inc("journal_models_created", journal_models_created)

		treso_lookup, treso_created = _sync_treasury_ops(entreprise, raw_treso, dry_run)
		tracker.inc("treasury_ops_created", treso_created)

		dm_stats = _sync_dm_config(entreprise, dm_familles, dm_rubriques, account_by_number, dry_run, warnings=warnings)
		tfp_applied = _sync_taux_tfp(entreprise, taux_tfp, dry_run)

		if not dry_run:
			frappe.db.commit()

		tracker.log(
			f"{prefix}{company_label} : référentiel sauvegardé ({acc_inserted} comptes, {tiers_counts['clients']} clt, {tiers_counts['fournisseurs']} frs, {tax_stats['created']} taxes).",
			phase="referential",
			pct=_pct(0.18),
			force=True,
		)

		# ── Stage 3: Stream each exercice -> save GL, Pieces/PDFs, DM as we go ──
		filtered_exercices = [
			ex
			for ex in raw_exercices
			if isinstance(ex, dict) and (not selected_ex_ids or cint(ex.get("exerciceId") or ex.get("id")) in selected_ex_ids)
		]
		total_ex = max(1, len(filtered_exercices))

		for ex_idx, ex in enumerate(filtered_exercices):
			ex_id = cint(ex.get("exerciceId") or ex.get("id"))
			annee = cint(ex.get("annee"))
			ex_info = ex_map.get(f"id:{ex_id}") or ex_map.get(f"year:{annee}")
			if not ex_info:
				warnings.append(f"Exercice introuvable pour id={ex_id}, annee={annee}; ignoré.")
				continue

			ex_name = ex_info["name"]
			tracker.current_exercice = str(annee or ex_name)
			if not dry_run:
				frappe.defaults.set_user_default(EXERCICE_DEFAULT, ex_name)

			yr = annee or datetime.now(AXEANE_TZ).year
			start_ms = ex.get("dateDebut")
			end_ms = ex.get("dateFin")
			if start_ms is None:
				start_ms = int(datetime(yr, 1, 1, 0, 0, 0, tzinfo=AXEANE_TZ).timestamp() * 1000)
			if end_ms is None:
				end_ms = int(datetime(yr, 12, 31, 23, 59, 59, 999000, tzinfo=AXEANE_TZ).timestamp() * 1000)

			ex_frac_start = 0.20 + (ex_idx / total_ex) * 0.78
			ex_frac_span = 0.78 / total_ex

			# 3a. Grand Livre -> fetch & save immediately
			if do_transactions:
				tracker.log(
					f"{prefix}{company_label} · {yr} : lecture Grand Livre...",
					phase="ledger",
					pct=_pct(ex_frac_start + ex_frac_span * 0.05),
					force=True,
				)
				gl_rows: list[dict[str, Any]] = []
				extra_accounts: dict[str, str] = {}
				extra_journals: set[str] = set()
				page = 0
				page_size = 500
				while page < 1000:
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
						rate_limiter=rate_limiter,
					)
					rows = data if isinstance(data, list) else (data.get("content") or []) if isinstance(data, dict) else []
					for r in rows:
						if isinstance(r, dict):
							gl_rows.append(r)
							c = cstr(r.get("dernierCompte") or r.get("compte") or "").strip()
							if c and c not in account_by_number:
								extra_accounts[c] = cstr(r.get("dernierCompteLibelle") or r.get("libelleCompte") or c)
							j = cstr(r.get("journalCode") or r.get("journal") or "").strip()
							if j:
								extra_journals.add(j)
					total_pages = data.get("totalPages") if isinstance(data, dict) else None
					page_ratio = ((page + 1) / cint(total_pages)) if total_pages and cint(total_pages) > 0 else min(0.95, (page + 1) / 20.0)
					tracker.log(
						f"{prefix}{company_label} · {yr} : GL page {page + 1}{f'/{total_pages}' if total_pages else ''} ({len(gl_rows)} lignes)",
						phase="ledger",
						pct=_pct(ex_frac_start + ex_frac_span * (0.05 + 0.45 * page_ratio)),
						record_feed=False,
					)
					if not rows:
						break
					if isinstance(data, dict):
						if data.get("last") is True or (total_pages is not None and page + 1 >= cint(total_pages)):
							break
					elif len(rows) < page_size:
						break
					page += 1

				_ensure_db_conn()
				if extra_accounts:
					new_acc_map, extra_ins = _sync_accounts(entreprise, [], extra_accounts, dry_run)
					account_by_number.update(new_acc_map)
					tracker.inc("accounts_inserted", extra_ins)
				if extra_journals:
					extra_j = _sync_journals([], extra_journals, dry_run)
					tracker.inc("journals_created", extra_j)

				gl_res = _sync_exercice_ledger(
					entreprise=entreprise,
					exercice=ex_name,
					annee=ex_info["annee"],
					gl_rows=gl_rows,
					account_by_number=account_by_number,
					treso_lookup=treso_lookup,
					replace_ledger=replace_ledger,
					materialize=do_transactions,
					dry_run=dry_run,
					warnings=warnings,
				)
				if not dry_run:
					frappe.db.commit()
					tracker.term(f"COMMIT GL exercice={ex_name} rows={cint(gl_res.get('rows_inserted') or 0)}", level="SAVE", tag="DB")
				ledger_results.append({"exercice": ex_name, "annee": ex_info["annee"], **gl_res})
				rows_ins = cint(gl_res.get("rows_inserted") or 0)
				tracker.inc("gl_rows_inserted", rows_ins)
				tracker.log(
					f"{prefix}{company_label} · {yr} : {rows_ins} lignes GL enregistrées & matérialisées.",
					phase="ledger",
					pct=_pct(ex_frac_start + ex_frac_span * 0.55),
					level="success",
					force=True,
				)

			# 3b. Pieces & PDFs -> stream directly into Facturation workspace
			if do_pieces:
				iso_deb = _to_iso_date(start_ms, f"{yr}-01-01")
				iso_fin = _to_iso_date(end_ms, f"{yr}-12-31")
				d_deb_fr = _iso_to_ddmmyyyy(iso_deb, f"01.01.{yr}")
				d_fin_fr = _iso_to_ddmmyyyy(iso_fin, f"31.12.{yr}")
				tracker.log(
					f"{prefix}{company_label} · {yr} : synchronisation pièces & PDF Facturation...",
					phase="pieces",
					pct=_pct(ex_frac_start + ex_frac_span * 0.60),
					force=True,
				)
				p_created, p_pdfs, p_skipped = _stream_pieces_for_exercice(
					base_url,
					token,
					entreprise,
					ex_name,
					ex_id,
					d_deb_fr,
					d_fin_fr,
					axeane_sess,
					rate_limiter,
					include_pdfs=include_pdfs,
					dry_run=dry_run,
					warnings=warnings,
					piece_stats=piece_stats,
					tracker=tracker,
					progress_cb=lambda msg, _f=ex_frac_start + ex_frac_span * 0.78: tracker.log(
						f"{prefix}{company_label} · {yr} : {msg}",
						phase="pieces",
						pct=_pct(_f),
						record_feed=False,
					),
				)
				pieces_created += p_created
				tracker.log(
					f"{prefix}{company_label} · {yr} : {p_created} pièce(s), {p_pdfs} PDF sauvés dans Facturation ({p_skipped} déjà présents).",
					phase="pieces",
					pct=_pct(ex_frac_start + ex_frac_span * 0.85),
					level="success",
					force=True,
				)

			# 3c. DM Declarations -> fetch & save immediately
			if do_dm_declarations:
				dm_status_by_month = _safe_get(f"{base_url}/declarationMensuelle/statutParMois/{int(ex_id)}", {})
				if not isinstance(dm_status_by_month, dict):
					dm_status_by_month = {}
				raw_dmc = _safe_get(f"{base_url}/declarationMensuelle/getAllCalculatedDeclarationsMensuelles/{int(ex_id)}", [])
				dm_calculs: list[dict[str, Any]] = []
				if isinstance(raw_dmc, list):
					for calc in raw_dmc:
						if not isinstance(calc, dict):
							continue
						entry = dict(calc)
						cid = calc.get("id")
						if cid is not None:
							det = _safe_get(f"{base_url}/declarationMensuelle/getCalculDeclaration/{int(cid)}", None)
							if isinstance(det, dict):
								entry["detail"] = det
						dm_calculs.append(entry)
				dm_calculs_count += len(dm_calculs)
				if dm_calculs:
					_ensure_db_conn()
					dm_c = _sync_dm_declarations(
						entreprise=entreprise,
						exercice=ex_name,
						annee=ex_info["annee"],
						dm_calculs=dm_calculs,
						status_map=dm_status_by_month,
						dry_run=dry_run,
						warnings=warnings,
					)
					if not dry_run:
						frappe.db.commit()
					dm_declarations_created += dm_c
					tracker.inc("dm_declarations_created", dm_c)
					tracker.log(
						f"{prefix}{company_label} · {yr} : {dm_c} déclaration(s) DM enregistrées.",
						phase="dm",
						pct=_pct(ex_frac_start + ex_frac_span * 0.96),
						force=True,
					)

			raw_dr = _safe_get(f"{base_url}/ecritureComptable/getListBrouillonEcritures/{int(ex_id)}", [])
			if isinstance(raw_dr, list) and raw_dr:
				drafts_count += len(raw_dr)
				warnings.append(
					f"Exercice {ex_info['annee']}: {len(raw_dr)} écriture(s) en brouillon dans Axeane (non intégrées au Grand Livre validé)."
				)

			tracker.inc("exercices_done", 1)

		if not dry_run:
			for ex_name, is_closed in to_close:
				if is_closed:
					frappe.db.set_value("Exercice", ex_name, "status", "Cloture", update_modified=False)
			frappe.db.commit()
	finally:
		frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, prev_ent or "")
		frappe.defaults.set_user_default(EXERCICE_DEFAULT, prev_ex or "")

	return {
		"ok": True,
		"dry_run": cint(dry_run),
		"entreprise_id": eid,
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
		"tax_rates_api_count": len(tax_rates),
		"currencies_count": len(currencies),
		"taux_tfp": taux_tfp,
		"dm_calculs_count": dm_calculs_count,
		"dm_declarations_created": dm_declarations_created,
		"taux_tfp_applied": tfp_applied,
		"drafts_count": drafts_count,
		"journals_created": journals_created,
		"treasury_ops_created": treso_created,
		"dm_familles_created": dm_stats["familles"],
		"dm_rubriques_created": dm_stats["rubriques"],
		"pieces_created": pieces_created,
		"pdfs_saved": piece_stats.get("pdfs_saved", 0),
		"ledger": ledger_results,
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

	dry_run = bool(cint(opts.get("dry_run", 0)))
	axeane_sess = _make_axeane_session(token)
	rate_limiter = _AxeaneRateLimiter(min_interval=0.06, max_interval=1.5)
	tracker = _LiveJobTracker(bridge_job_id)
	_set_active_tracker(tracker)
	tracker.term("Axeane Bridge v2 started · READ-ONLY allowlist ACTIVE · PDF target: Home/Facturation", level="INFO", tag="BOOT")

	try:
		return _run_execute_bridge_import_inner(
			token, base_url, eid, selected_ex_ids, opts, full_import, dry_run, axeane_sess, rate_limiter, tracker
		)
	finally:
		_set_active_tracker(None)


def _run_execute_bridge_import_inner(
	token: str,
	base_url: str,
	eid: int,
	selected_ex_ids: list[int],
	opts: dict[str, Any],
	full_import: bool,
	dry_run: bool,
	axeane_sess: requests.Session,
	rate_limiter: _AxeaneRateLimiter,
	tracker: _LiveJobTracker,
) -> dict[str, Any]:
	if full_import:
		tracker.log(_("Découverte de toutes les entreprises du JWT (lecture seule Axeane)..."), phase="auth", pct=2, force=True)
		companies = _discover_all_companies(token, base_url, session=axeane_sess)
		if not companies:
			frappe.throw(_("Aucune entreprise trouvée pour ce jeton Axeane."))
		target_ids = [int(c["entreprise_id"]) for c in companies]
		selected_ex_ids = []
	else:
		target_ids = [int(eid)]

	total = max(1, len(target_ids))
	tracker.stats["companies_total"] = total
	share = 94.0 / total
	results: list[dict[str, Any]] = []

	for idx, target_id in enumerate(target_ids):
		base_pct = 4.0 + idx * share
		prefix = f"[{idx + 1}/{total}] " if total > 1 else ""
		try:
			result = _stream_company_import(
				token,
				base_url,
				target_id,
				selected_ex_ids,
				dict(opts),
				axeane_sess,
				rate_limiter,
				tracker,
				base_pct,
				share,
				prefix=prefix,
			)
			results.append(result)
			tracker.inc("companies_done", 1)
		except Exception as exc:
			try:
				frappe.db.rollback()
			except Exception:
				pass
			tracker.log(f"{prefix}Erreur entreprise {target_id}: {cstr(exc)}", level="error", force=True)
			results.append({"ok": False, "entreprise_id": target_id, "error": cstr(exc), "warnings": []})

	if full_import:
		agg = _aggregate_import_results(results, dry_run)
		msg = _("Importation complète terminée : {0} entreprise(s), {1} échec(s), {2} PDF Facturation.").format(
			len(results), agg["companies_failed"], agg["totals"].get("pdfs_saved", 0)
		)
		tracker.log(msg, phase="done", pct=100, level="success" if agg["ok"] else "warning", force=True)
		tracker.flush(status="done", result=agg)
		return agg

	res = results[0]
	if not res.get("ok"):
		raise RuntimeError(res.get("error") or _("Échec de l'importation."))
	msg = _("Importation terminée : {0} lignes GL, {1} pièce(s), {2} PDF dans Facturation.").format(
		sum(cint(x.get("rows_inserted") or 0) for x in (res.get("ledger") or [])),
		cint(res.get("pieces_created") or 0),
		cint(res.get("pdfs_saved") or 0),
	)
	tracker.log(msg, phase="done", pct=100, level="success", force=True)
	tracker.flush(status="done", result=res)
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

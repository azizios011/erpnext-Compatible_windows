# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

"""API for the Journal and Journal Model Frappe UI islands under Entries."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr

from erpnext.custom_modules.organization.context import require_entreprise

JOURNAL_TYPES = (
	"Achat",
	"Vente",
	"Banque",
	"Retenue",
	"Declaration",
	"Operations Diverses",
)

AMOUNT_SOURCES = (
	"Manual",
	"Total TTC",
	"Total HT",
	"Remise",
	"Net HT",
	"Montant TVA",
)

ALLOWED_ROLES = ("Accounts User", "Accounts Manager", "System Manager")
MANAGER_ROLES = ("Accounts Manager", "System Manager")


def _parse_payload(payload) -> frappe._dict:
	if isinstance(payload, str):
		payload = json.loads(payload)
	if not isinstance(payload, dict):
		frappe.throw(_("Payload invalide."))
	return frappe._dict(payload)


def _is_manager() -> bool:
	if frappe.session.user == "Administrator":
		return True
	return bool(set(frappe.get_roles(frappe.session.user)) & set(MANAGER_ROLES))


def _require_entreprise_safe() -> str:
	try:
		return require_entreprise()
	except Exception:
		return ""


@frappe.whitelist()
def get_journal_context() -> dict:
	entreprise = _require_entreprise_safe()
	return {
		"entreprise": entreprise,
		"is_manager": _is_manager(),
		"journal_types": list(JOURNAL_TYPES),
		"amount_sources": list(AMOUNT_SOURCES),
	}


@frappe.whitelist()
def get_journal_options() -> list[dict]:
	return frappe.get_all(
		"Journal",
		fields=["name", "journal_code", "journal_name", "journal_type", "disabled"],
		order_by="journal_code asc",
	)


@frappe.whitelist()
def list_journals(
	search: str = "",
	journal_type: str = "all",
	status: str = "all",
) -> dict:
	conditions = ["1=1"]
	params: dict = {}

	if search and search.strip():
		conditions.append("(j.journal_code like %(txt)s or j.journal_name like %(txt)s)")
		params["txt"] = f"%{search.strip()}%"
	if journal_type in JOURNAL_TYPES:
		conditions.append("j.journal_type = %(jtype)s")
		params["jtype"] = journal_type
	if status == "active":
		conditions.append("ifnull(j.disabled, 0) = 0")
	elif status == "disabled":
		conditions.append("ifnull(j.disabled, 0) = 1")

	where_sql = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""
		select
			j.name,
			j.journal_code,
			j.journal_name,
			j.journal_type,
			ifnull(j.disabled, 0) as disabled,
			(select count(*) from `tabJournal Model` jm where jm.journal = j.name) as model_count,
			(select count(*) from `tabBanque` b where b.journal = j.name) as bank_count
		from `tabJournal` j
		where {where_sql}
		order by j.journal_code asc
		""",
		params,
		as_dict=True,
	)

	stats = frappe.db.sql(
		"""
		select
			count(*) as total,
			sum(case when ifnull(disabled, 0) = 0 then 1 else 0 end) as active,
			sum(case when ifnull(disabled, 0) = 1 then 1 else 0 end) as disabled
		from `tabJournal`
		""",
		as_dict=True,
	)[0]
	models_total = frappe.db.count("Journal Model")

	return {
		"rows": rows,
		"stats": {
			"total": cint(stats.total),
			"active": cint(stats.active),
			"disabled": cint(stats.disabled),
			"models_total": cint(models_total),
		},
	}


@frappe.whitelist()
def get_journal(name: str) -> dict:
	doc = frappe.get_doc("Journal", name)
	models = frappe.get_all(
		"Journal Model",
		filters={"journal": doc.name},
		fields=["name", "model_name", "is_default", "match_keyword"],
		order_by="is_default desc, model_name asc",
	)
	for m in models:
		m["line_count"] = frappe.db.count("Journal Model Line", {"parent": m["name"]})
	banques = frappe.get_all(
		"Banque",
		filters={"journal": doc.name},
		fields=["name", "bank_name", "account"],
	)
	return {
		"doc": {
			"name": doc.name,
			"journal_code": doc.journal_code,
			"journal_name": doc.journal_name,
			"journal_type": doc.journal_type or "Operations Diverses",
			"disabled": cint(doc.disabled),
		},
		"models": models,
		"banques": banques,
	}


@frappe.whitelist(methods=["POST"])
def save_journal(payload: str | dict, record_name: str | None = None) -> dict:
	data = _parse_payload(payload)
	code = cstr(data.get("journal_code")).strip().upper()
	jname = cstr(data.get("journal_name")).strip()
	jtype = cstr(data.get("journal_type") or "Operations Diverses").strip()
	disabled = cint(data.get("disabled", 0))

	if not code:
		frappe.throw(_("Le code journal est obligatoire."))
	if not jname:
		frappe.throw(_("Le nom du journal est obligatoire."))
	if jtype not in JOURNAL_TYPES:
		frappe.throw(_("Type de journal invalide: {0}").format(jtype))

	if not record_name:
		if frappe.db.exists("Journal", code):
			frappe.throw(_("Un journal avec le code {0} existe déjà.").format(frappe.bold(code)))
		doc = frappe.get_doc(
			{
				"doctype": "Journal",
				"journal_code": code,
				"journal_name": jname,
				"journal_type": jtype,
				"disabled": disabled,
			}
		)
		doc.insert()
		return {"status": "ok", "name": doc.name}

	doc = frappe.get_doc("Journal", record_name)
	if code != doc.name:
		if frappe.db.exists("Journal", code):
			frappe.throw(_("Un journal avec le code {0} existe déjà.").format(frappe.bold(code)))
		frappe.rename_doc("Journal", doc.name, code, merge=False)
		doc = frappe.get_doc("Journal", code)

	doc.journal_code = code
	doc.journal_name = jname
	doc.journal_type = jtype
	doc.disabled = disabled
	doc.save()
	return {"status": "ok", "name": doc.name}


@frappe.whitelist(methods=["POST"])
def delete_journal(name: str) -> dict:
	if frappe.db.exists("Banque", {"journal": name}):
		frappe.throw(_("Impossible de supprimer: ce journal est lié à une fiche Banque."))
	model_count = frappe.db.count("Journal Model", {"journal": name})
	if model_count:
		frappe.throw(
			_("Impossible de supprimer: ce journal possède {0} modèle(s) d'écriture.").format(model_count)
		)
	if frappe.db.exists("Ecriture Comptable", {"journal": name}):
		frappe.throw(_("Impossible de supprimer: ce journal contient des écritures comptables."))
	frappe.delete_doc("Journal", name)
	return {"status": "ok"}


@frappe.whitelist()
def list_journal_models(
	search: str = "",
	journal: str = "all",
	default_only: int = 0,
) -> dict:
	conditions = ["1=1"]
	params: dict = {}

	if search and search.strip():
		conditions.append(
			"(jm.name like %(txt)s or jm.model_name like %(txt)s or ifnull(jm.match_keyword, '') like %(txt)s or jm.journal like %(txt)s)"
		)
		params["txt"] = f"%{search.strip()}%"
	if journal and journal != "all":
		conditions.append("jm.journal = %(journal)s")
		params["journal"] = journal
	if cint(default_only):
		conditions.append("ifnull(jm.is_default, 0) = 1")

	where_sql = " and ".join(conditions)
	rows = frappe.db.sql(
		f"""
		select
			jm.name,
			jm.journal,
			j.journal_name,
			j.journal_type,
			jm.model_name,
			ifnull(jm.is_default, 0) as is_default,
			ifnull(jm.match_keyword, '') as match_keyword,
			(select count(*) from `tabJournal Model Line` l where l.parent = jm.name) as line_count
		from `tabJournal Model` jm
		left join `tabJournal` j on j.name = jm.journal
		where {where_sql}
		order by jm.journal asc, ifnull(jm.is_default, 0) desc, jm.model_name asc
		""",
		params,
		as_dict=True,
	)

	stats = frappe.db.sql(
		"""
		select
			count(*) as total,
			sum(case when ifnull(is_default, 0) = 1 then 1 else 0 end) as defaults,
			count(distinct journal) as journals_covered
		from `tabJournal Model`
		""",
		as_dict=True,
	)[0]
	total_lines = frappe.db.count("Journal Model Line")

	return {
		"rows": rows,
		"stats": {
			"total": cint(stats.total),
			"defaults": cint(stats.defaults),
			"journals_covered": cint(stats.journals_covered),
			"total_lines": cint(total_lines),
		},
	}


@frappe.whitelist()
def get_journal_model(name: str) -> dict:
	doc = frappe.get_doc("Journal Model", name)
	acc_names = [l.account for l in doc.lines if l.account]
	acc_meta = {}
	if acc_names:
		for r in frappe.get_all(
			"Chart of Account",
			filters={"name": ("in", acc_names)},
			fields=["name", "account_number", "account_name"],
		):
			acc_meta[r.name] = r

	lines = []
	for l in doc.lines:
		meta = acc_meta.get(l.account) or {}
		lines.append(
			{
				"account": l.account or "",
				"account_number": meta.get("account_number") or "",
				"account_name": meta.get("account_name") or "",
				"side": l.side or "Debit",
				"libelle": l.libelle or "",
				"amount_source": l.amount_source or "Manual",
			}
		)

	return {
		"doc": {
			"name": doc.name,
			"journal": doc.journal,
			"model_name": doc.model_name,
			"is_default": cint(doc.is_default),
			"match_keyword": doc.match_keyword or "",
			"lines": lines,
		}
	}


@frappe.whitelist(methods=["POST"])
def save_journal_model_record(payload: str | dict, record_name: str | None = None) -> dict:
	data = _parse_payload(payload)
	journal = cstr(data.get("journal")).strip()
	model_name = cstr(data.get("model_name")).strip()
	is_default = cint(data.get("is_default", 0))
	match_keyword = cstr(data.get("match_keyword")).strip()
	raw_lines = data.get("lines") or []

	if not journal:
		frappe.throw(_("Le journal est obligatoire."))
	if not model_name:
		frappe.throw(_("Le nom du modèle est obligatoire."))
	if not isinstance(raw_lines, list):
		frappe.throw(_("Les lignes du modèle sont invalides."))

	clean_lines = []
	for ln in raw_lines:
		acc = cstr(ln.get("account")).strip()
		if not acc:
			continue
		side = cstr(ln.get("side") or "Debit").strip()
		if side not in ("Debit", "Credit"):
			side = "Debit"
		src = cstr(ln.get("amount_source") or "Manual").strip()
		if src not in AMOUNT_SOURCES:
			src = "Manual"
		clean_lines.append(
			{
				"account": acc,
				"side": side,
				"libelle": cstr(ln.get("libelle")).strip(),
				"amount_source": src,
			}
		)

	if not clean_lines:
		frappe.throw(_("Ajoutez au moins une ligne de compte au modèle."))

	if not record_name:
		doc = frappe.get_doc(
			{
				"doctype": "Journal Model",
				"journal": journal,
				"model_name": model_name,
				"is_default": is_default,
				"match_keyword": match_keyword,
				"lines": clean_lines,
			}
		)
		doc.insert()
		return {"status": "ok", "name": doc.name}

	doc = frappe.get_doc("Journal Model", record_name)
	doc.journal = journal
	doc.model_name = model_name
	doc.is_default = is_default
	doc.match_keyword = match_keyword
	doc.set("lines", [])
	for ln in clean_lines:
		doc.append("lines", ln)
	doc.save()
	return {"status": "ok", "name": doc.name}


@frappe.whitelist(methods=["POST"])
def delete_journal_model(name: str) -> dict:
	frappe.delete_doc("Journal Model", name)
	return {"status": "ok"}


@frappe.whitelist()
def search_coa_accounts(txt: str = "", limit: int = 25) -> list[dict]:
	entreprise = _require_entreprise_safe()
	filters = {"is_group": 0, "disabled": 0}
	if entreprise:
		filters["entreprise"] = entreprise
	or_filters = None
	if txt and txt.strip():
		like = f"%{txt.strip()}%"
		or_filters = [["account_number", "like", like], ["account_name", "like", like]]
	return frappe.get_all(
		"Chart of Account",
		filters=filters,
		or_filters=or_filters,
		fields=["name", "account_number", "account_name", "sens", "entreprise"],
		order_by="account_number asc",
		limit_page_length=max(1, min(100, cint(limit or 25))),
	)

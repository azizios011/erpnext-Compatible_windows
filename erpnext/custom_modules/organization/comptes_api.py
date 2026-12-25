# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

"""Unified API for the Organization island pages:
  - Client       (tabClient joined with tabChart of Account, prefix 411)
  - Fournisseur  (tabFournisseur joined with tabChart of Account, prefix 401)
  - Banque       (tabBanque joined with tabChart of Account, prefix 5)
  - Classe 1..7  (tabChart of Account directly, filtered by classe '1'..'7')

Design goal:
  - Preserve Client / Fournisseur / Banque DocTypes and all downstream Links
    in facturation / entries / bank_reconciliation / reports / axeane_bridge.
  - Eliminate the old 2-step workflow by atomically creating/updating the
    Chart of Account row and its linked entity record in one call.
  - Keep existing `tiers_accounts.py` functions and signatures intact.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, cstr

from erpnext.custom_modules.organization.context import require_entreprise
from erpnext.custom_modules.organization.doctype.banque.banque import compute_iban

ENTITY_CONFIG = {
	"Client": {
		"kind": "tiers",
		"doctype": "Client",
		"name_field": "client_name",
		"prefix": "411",
		"classe": "4",
		"default_sens": "D",
		"title": "Clients",
		"singular": "Client",
		"route": "client-view",
	},
	"Fournisseur": {
		"kind": "tiers",
		"doctype": "Fournisseur",
		"name_field": "fournisseur_name",
		"prefix": "401",
		"classe": "4",
		"default_sens": "C",
		"title": "Fournisseurs",
		"singular": "Fournisseur",
		"route": "fournisseur-view",
	},
	"Banque": {
		"kind": "tiers",
		"doctype": "Banque",
		"name_field": "bank_name",
		"prefix": "5",
		"classe": "5",
		"default_sens": "D",
		"title": "Banques",
		"singular": "Banque",
		"route": "banque-view",
	},
	"Classe 1": {
		"kind": "class",
		"doctype": "Chart of Account",
		"prefix": "1",
		"classe": "1",
		"default_sens": "C",
		"title": "Classe 1 — Capitaux",
		"singular": "Compte Classe 1",
		"route": "classe-1-capitaux",
	},
	"Classe 2": {
		"kind": "class",
		"doctype": "Chart of Account",
		"prefix": "2",
		"classe": "2",
		"default_sens": "D",
		"title": "Classe 2 — Immobilisations",
		"singular": "Compte Classe 2",
		"route": "classe-2-immobilisations",
	},
	"Classe 3": {
		"kind": "class",
		"doctype": "Chart of Account",
		"prefix": "3",
		"classe": "3",
		"default_sens": "D",
		"title": "Classe 3 — Stock et Encours",
		"singular": "Compte Classe 3",
		"route": "classe-3-stocks",
	},
	"Classe 4": {
		"kind": "class",
		"doctype": "Chart of Account",
		"prefix": "4",
		"classe": "4",
		"default_sens": "DC",
		"title": "Classe 4 — Tiers",
		"singular": "Compte Classe 4",
		"route": "classe-4-tiers",
	},
	"Classe 5": {
		"kind": "class",
		"doctype": "Chart of Account",
		"prefix": "5",
		"classe": "5",
		"default_sens": "D",
		"title": "Classe 5 — Financiers",
		"singular": "Compte Classe 5",
		"route": "classe-5-financiers",
	},
	"Classe 6": {
		"kind": "class",
		"doctype": "Chart of Account",
		"prefix": "6",
		"classe": "6",
		"default_sens": "D",
		"title": "Classe 6 — Charges",
		"singular": "Compte Classe 6",
		"route": "classe-6-charges",
	},
	"Classe 7": {
		"kind": "class",
		"doctype": "Chart of Account",
		"prefix": "7",
		"classe": "7",
		"default_sens": "C",
		"title": "Classe 7 — Produits",
		"singular": "Compte Classe 7",
		"route": "classe-7-produits",
	},
}


def _get_cfg(entity_type: str) -> dict:
	cfg = ENTITY_CONFIG.get(entity_type)
	if not cfg:
		frappe.throw(_("Type d'entité inconnu: {0}").format(entity_type))
	return cfg


def _parse_payload(payload) -> frappe._dict:
	if isinstance(payload, str):
		payload = json.loads(payload)
	if not isinstance(payload, dict):
		frappe.throw(_("Payload invalide."))
	return frappe._dict(payload)


def _get_entreprise_info(entreprise: str) -> dict:
	row = frappe.db.get_value(
		"Entreprise",
		entreprise,
		["name", "raison_sociale", "longueur_compte_comptable", "devise"],
		as_dict=True,
	)
	return row or {
		"name": entreprise,
		"raison_sociale": "",
		"longueur_compte_comptable": 0,
		"devise": "TND",
	}


def _find_default_parent(entreprise: str, prefix: str) -> str:
	"""Pick the most specific existing group account matching `prefix`."""
	exact = frappe.db.get_value(
		"Chart of Account",
		{"entreprise": entreprise, "account_number": prefix, "is_group": 1, "disabled": 0},
		"name",
	)
	if exact:
		return exact

	parents = frappe.get_all(
		"Chart of Account",
		filters={
			"entreprise": entreprise,
			"is_group": 1,
			"disabled": 0,
			"account_number": ("like", f"{prefix}%"),
		},
		fields=["name", "account_number"],
		order_by="account_number asc",
		limit_page_length=1,
	)
	if parents:
		return parents[0].name

	root_parent = frappe.db.get_value(
		"Chart of Account",
		{"entreprise": entreprise, "account_number": prefix[0], "is_group": 1, "disabled": 0},
		"name",
	)
	return root_parent or ""


@frappe.whitelist()
def get_entity_context(entity_type: str) -> dict:
	"""Context metadata for initializing any Organization island page."""
	cfg = _get_cfg(entity_type)
	entreprise = require_entreprise()
	ent_info = _get_entreprise_info(entreprise)
	return {
		"entity_type": entity_type,
		"config": cfg,
		"entreprise": entreprise,
		"entreprise_info": ent_info,
		"default_parent": _find_default_parent(entreprise, cfg["prefix"]),
		"is_manager": "Accounts Manager" in frappe.get_roles(),
	}


@frappe.whitelist()
def list_entity_records(
	entity_type: str,
	search: str = "",
	status: str = "all",
	nature: str = "all",
	sens: str = "all",
	page: int = 1,
	page_size: int = 50,
) -> dict:
	"""Server-filtered, paginated list combining entity fields and Chart of Account info."""
	cfg = _get_cfg(entity_type)
	entreprise = require_entreprise()
	page = max(int(page or 1), 1)
	page_size = min(max(int(page_size or 50), 1), 200)
	offset = (page - 1) * page_size
	search = (search or "").strip()

	params = {"entreprise": entreprise, "offset": offset, "page_size": page_size}

	if cfg["kind"] == "class":
		conditions = ["ca.entreprise = %(entreprise)s", "ca.classe = %(classe)s"]
		params["classe"] = cfg["classe"]

		if search:
			conditions.append("(ca.account_number like %(txt)s or ca.account_name like %(txt)s)")
			params["txt"] = f"%{search}%"
		if status == "active":
			conditions.append("ca.disabled = 0")
		elif status == "disabled":
			conditions.append("ca.disabled = 1")
		if nature == "regroupement":
			conditions.append("ca.is_group = 1")
		elif nature == "comptable":
			conditions.append("ca.is_group = 0")
		if sens in ("C", "D", "DC"):
			conditions.append("ca.sens = %(sens)s")
			params["sens"] = sens

		where_sql = " and ".join(conditions)

		total = frappe.db.sql(
			f"select count(*) from `tabChart of Account` ca where {where_sql}",
			params,
		)[0][0]

		stats_row = frappe.db.sql(
			"""
			select
				count(*) as total,
				sum(case when ca.is_group = 1 then 1 else 0 end) as groups,
				sum(case when ca.is_group = 0 then 1 else 0 end) as comptables,
				sum(case when ca.is_standard = 1 then 1 else 0 end) as standards,
				sum(case when ca.disabled = 1 then 1 else 0 end) as disabled
			from `tabChart of Account` ca
			where ca.entreprise = %(entreprise)s and ca.classe = %(classe)s
			""",
			{"entreprise": entreprise, "classe": cfg["classe"]},
			as_dict=True,
		)[0]

		rows = frappe.db.sql(
			f"""
			select
				ca.name,
				ca.name as account,
				ca.account_number,
				ca.account_name,
				ca.parent_chart_of_account,
				p.account_number as parent_number,
				p.account_name as parent_name,
				ca.is_group,
				ca.sens,
				ca.classe,
				ca.is_standard,
				ca.disabled
			from `tabChart of Account` ca
			left join `tabChart of Account` p on p.name = ca.parent_chart_of_account
			where {where_sql}
			order by ca.account_number asc
			limit %(offset)s, %(page_size)s
			""",
			params,
			as_dict=True,
		)

		return {
			"rows": rows,
			"total": int(total or 0),
			"stats": {k: int(v or 0) for k, v in stats_row.items()},
			"page": page,
			"page_size": page_size,
		}

	# Tiers / Banque joined with Chart of Account
	dt = cfg["doctype"]
	name_field = cfg["name_field"]

	extra_select = ""
	extra_join = ""
	search_clauses = [
		"ca.account_number like %(txt)s",
		"ca.account_name like %(txt)s",
		f"t.`{name_field}` like %(txt)s",
	]

	if dt in ("Client", "Fournisseur"):
		extra_select = ", t.tax_id, 0 as entity_disabled"
		search_clauses.append("ifnull(t.tax_id, '') like %(txt)s")
	else:
		extra_select = (
			", t.currency, t.agency, t.rib, t.iban, t.swift_bic, t.journal"
			", j.journal_name, t.disabled as entity_disabled"
		)
		extra_join = "left join `tabJournal` j on j.name = t.journal"
		search_clauses.extend(
			[
				"ifnull(t.rib, '') like %(txt)s",
				"ifnull(t.agency, '') like %(txt)s",
				"ifnull(t.journal, '') like %(txt)s",
			]
		)

	conditions = ["ca.entreprise = %(entreprise)s"]
	if search:
		conditions.append(f"({' or '.join(search_clauses)})")
		params["txt"] = f"%{search}%"
	if status == "active":
		conditions.append("ca.disabled = 0" + (" and t.disabled = 0" if dt == "Banque" else ""))
	elif status == "disabled":
		conditions.append("(ca.disabled = 1 or t.disabled = 1)" if dt == "Banque" else "ca.disabled = 1")
	if sens in ("C", "D", "DC"):
		conditions.append("ca.sens = %(sens)s")
		params["sens"] = sens

	where_sql = " and ".join(conditions)

	total = frappe.db.sql(
		f"""
		select count(*)
		from `tab{dt}` t
		inner join `tabChart of Account` ca on ca.name = t.account
		where {where_sql}
		""",
		params,
	)[0][0]

	disabled_expr = (
		"sum(case when ca.disabled = 1 or t.disabled = 1 then 1 else 0 end)"
		if dt == "Banque"
		else "sum(case when ca.disabled = 1 then 1 else 0 end)"
	)
	active_expr = (
		"sum(case when ca.disabled = 0 and t.disabled = 0 then 1 else 0 end)"
		if dt == "Banque"
		else "sum(case when ca.disabled = 0 then 1 else 0 end)"
	)
	stats_row = frappe.db.sql(
		f"""
		select
			count(*) as total,
			{active_expr} as active,
			{disabled_expr} as disabled,
			sum(case when ca.is_standard = 1 then 1 else 0 end) as standards
		from `tab{dt}` t
		inner join `tabChart of Account` ca on ca.name = t.account
		where ca.entreprise = %(entreprise)s
		""",
		{"entreprise": entreprise},
		as_dict=True,
	)[0]

	rows = frappe.db.sql(
		f"""
		select
			t.name,
			t.`{name_field}` as entity_name,
			t.account,
			ca.account_number,
			ca.account_name,
			ca.parent_chart_of_account,
			p.account_number as parent_number,
			p.account_name as parent_name,
			ca.is_group,
			ca.sens,
			ca.classe,
			ca.is_standard,
			ca.disabled
			{extra_select}
		from `tab{dt}` t
		inner join `tabChart of Account` ca on ca.name = t.account
		left join `tabChart of Account` p on p.name = ca.parent_chart_of_account
		{extra_join}
		where {where_sql}
		order by ca.account_number asc, t.name asc
		limit %(offset)s, %(page_size)s
		""",
		params,
		as_dict=True,
	)

	return {
		"rows": rows,
		"total": int(total or 0),
		"stats": {k: int(v or 0) for k, v in stats_row.items()},
		"page": page,
		"page_size": page_size,
	}


@frappe.whitelist()
def get_entity_record(entity_type: str, name: str) -> dict:
	"""Fetch full combined entity + Chart of Account details for edit mode."""
	cfg = _get_cfg(entity_type)
	entreprise = require_entreprise()
	ent_info = _get_entreprise_info(entreprise)

	if cfg["kind"] == "class":
		if not frappe.db.exists("Chart of Account", name):
			frappe.throw(_("Compte introuvable: {0}").format(name), frappe.DoesNotExistError)
		acc = frappe.get_doc("Chart of Account", name)
		if acc.entreprise != entreprise:
			return {"wrong_entreprise": True, "entreprise": acc.entreprise}
		sub_count = frappe.db.count("Chart of Account", {"parent_chart_of_account": acc.name})
		return {
			"wrong_entreprise": False,
			"name": acc.name,
			"account": acc.name,
			"account_number": acc.account_number,
			"account_name": acc.account_name,
			"parent_chart_of_account": acc.parent_chart_of_account or "",
			"is_group": cint(acc.is_group),
			"sens": acc.sens or cfg["default_sens"],
			"classe": acc.classe,
			"is_standard": cint(acc.is_standard),
			"disabled": cint(acc.disabled),
			"sub_count": sub_count,
			"entreprise_info": ent_info,
		}

	dt = cfg["doctype"]
	if not frappe.db.exists(dt, name):
		frappe.throw(_("{0} introuvable: {1}").format(dt, name), frappe.DoesNotExistError)
	doc = frappe.get_doc(dt, name)
	acc = frappe.get_doc("Chart of Account", doc.account) if doc.account else None
	if acc and acc.entreprise != entreprise:
		return {"wrong_entreprise": True, "entreprise": acc.entreprise}

	result = {
		"wrong_entreprise": False,
		"name": doc.name,
		"account": doc.account or "",
		"account_number": acc.account_number if acc else "",
		"account_name": acc.account_name if acc else "",
		"parent_chart_of_account": (acc.parent_chart_of_account or "") if acc else "",
		"is_group": cint(acc.is_group) if acc else 0,
		"sens": (acc.sens or cfg["default_sens"]) if acc else cfg["default_sens"],
		"classe": acc.classe if acc else cfg["classe"],
		"is_standard": cint(acc.is_standard) if acc else 0,
		"disabled": cint(acc.disabled) if acc else 0,
		"entity_name": doc.get(cfg["name_field"]) or "",
		"entreprise_info": ent_info,
	}

	if dt in ("Client", "Fournisseur"):
		result["tax_id"] = doc.tax_id or ""
	else:
		result.update(
			{
				"currency": doc.currency or ent_info.get("devise") or "TND",
				"agency": doc.agency or "",
				"rib": doc.rib or "",
				"iban": doc.iban or "",
				"swift_bic": doc.swift_bic or "",
				"journal": doc.journal or "",
				"entity_disabled": cint(doc.disabled),
			}
		)

	return result


def _validate_prefix(number: str, prefix: str, label: str) -> None:
	clean = re.sub(r"\s+", "", cstr(number))
	if not clean.isdigit():
		frappe.throw(_("Le code du compte doit contenir uniquement des chiffres."), title=_("Code invalide"))
	if not clean.startswith(prefix):
		frappe.throw(
			_("Pour {0}, le code du compte doit commencer par {1}.").format(label, frappe.bold(prefix)),
			title=_("Code invalide"),
		)


def _apply_account_fields(acc, data: frappe._dict, is_class: bool, cfg: dict) -> None:
	"""Apply Plan Comptable form fields onto a Chart of Account doc."""
	# If existing standard row, do not modify locked fields (server controller enforces too).
	if not acc.is_new() and cint(acc.is_standard):
		acc.disabled = cint(data.get("disabled", acc.disabled))
		return

	if acc.is_new():
		acc.account_number = re.sub(r"\s+", "", cstr(data.get("account_number")))
	acc.account_name = cstr(data.get("account_name")).strip()
	acc.parent_chart_of_account = cstr(data.get("parent_chart_of_account")).strip() or None
	acc.is_group = cint(data.get("is_group", 0)) if is_class else 0
	acc.sens = cstr(data.get("sens") or cfg["default_sens"]).strip().upper()
	acc.disabled = cint(data.get("disabled", 0))


@frappe.whitelist(methods=["POST"])
def save_entity_record(entity_type: str, payload, record_name: str | None = None) -> dict:
	"""Atomically create or update a Client/Fournisseur/Banque + Chart of Account, or a Class 1-7 account."""
	cfg = _get_cfg(entity_type)
	data = _parse_payload(payload)
	entreprise = require_entreprise()
	is_new = not bool(record_name)

	if cfg["kind"] == "class":
		prefix = cfg["prefix"]
		if is_new:
			_validate_prefix(data.get("account_number"), prefix, cfg["title"])
			acc = frappe.new_doc("Chart of Account")
			acc.entreprise = entreprise
			_apply_account_fields(acc, data, is_class=True, cfg=cfg)
			acc.insert()
		else:
			acc = frappe.get_doc("Chart of Account", record_name)
			if acc.entreprise != entreprise:
				frappe.throw(_("Ce compte n'appartient pas à l'entreprise du contexte comptable."))
			_apply_account_fields(acc, data, is_class=True, cfg=cfg)
			acc.save()
		return {
			"status": "ok",
			"name": acc.name,
			"account": acc.name,
			"account_number": acc.account_number,
			"classe": acc.classe,
		}

	# Tiers / Banque (atomic Chart of Account + entity save)
	dt = cfg["doctype"]
	name_field = cfg["name_field"]
	prefix = cfg["prefix"]
	link_existing = bool(cint(data.get("link_existing_account", 0)))

	# Determine entity display name (defaults to account_name / Libellé if omitted)
	entity_name = cstr(data.get("entity_name") or data.get("account_name")).strip()
	if not entity_name:
		frappe.throw(_("Le nom / libellé est obligatoire."), title=_("Champ obligatoire"))

	if is_new:
		if link_existing:
			account_name_ref = cstr(data.get("account")).strip()
			if not account_name_ref:
				frappe.throw(_("Sélectionnez un compte existant à lier."))
			acc = frappe.get_doc("Chart of Account", account_name_ref)
		else:
			_validate_prefix(data.get("account_number"), prefix, cfg["title"])
			acc_number = re.sub(r"\s+", "", cstr(data.get("account_number")))
			if len(acc_number) <= len(prefix):
				frappe.throw(
					_("Pour {0}, le code doit être un sous-compte plus long que {1}.").format(
						cfg["singular"], frappe.bold(prefix)
					),
					title=_("Code invalide"),
				)
			acc = frappe.new_doc("Chart of Account")
			acc.entreprise = entreprise
			if not cstr(data.get("account_name")).strip():
				data.account_name = entity_name
			_apply_account_fields(acc, data, is_class=False, cfg=cfg)
			acc.insert()
			account_name_ref = acc.name

		doc = frappe.new_doc(dt)
		doc.account = account_name_ref
		doc.set(name_field, entity_name)
		if dt in ("Client", "Fournisseur"):
			doc.tax_id = cstr(data.get("tax_id")).strip()
		else:
			doc.currency = cstr(data.get("currency")).strip() or _get_entreprise_info(entreprise).get("devise") or "TND"
			doc.agency = cstr(data.get("agency")).strip()
			doc.rib = cstr(data.get("rib")).strip()
			doc.swift_bic = cstr(data.get("swift_bic")).strip()
			doc.journal = cstr(data.get("journal")).strip()
			doc.disabled = cint(data.get("entity_disabled", 0))
		doc.insert()

		return {
			"status": "ok",
			"name": doc.name,
			"account": doc.account,
			"account_number": acc.account_number,
		}

	# Edit existing Tiers / Banque
	doc = frappe.get_doc(dt, record_name)
	acc = frappe.get_doc("Chart of Account", doc.account)
	if acc.entreprise != entreprise:
		frappe.throw(_("Ce compte n'appartient pas à l'entreprise du contexte comptable."))

	# Update linked Chart of Account fields (respecting standard lock)
	if not cint(acc.is_standard):
		_apply_account_fields(acc, data, is_class=False, cfg=cfg)
		acc.save()
	elif "disabled" in data and cint(data.get("disabled")) != cint(acc.disabled):
		acc.disabled = cint(data.get("disabled"))
		acc.save()

	# Rename entity if display name changed
	current_name = doc.name
	if entity_name and entity_name != current_name:
		if frappe.db.exists(dt, entity_name):
			frappe.throw(_("Un enregistrement nommé {0} existe déjà.").format(frappe.bold(entity_name)))
		frappe.rename_doc(dt, current_name, entity_name, merge=False)
		doc = frappe.get_doc(dt, entity_name)

	if dt in ("Client", "Fournisseur"):
		doc.tax_id = cstr(data.get("tax_id")).strip()
	else:
		doc.currency = cstr(data.get("currency")).strip() or _get_entreprise_info(entreprise).get("devise") or "TND"
		doc.agency = cstr(data.get("agency")).strip()
		doc.rib = cstr(data.get("rib")).strip()
		doc.swift_bic = cstr(data.get("swift_bic")).strip()
		doc.journal = cstr(data.get("journal")).strip()
		doc.disabled = cint(data.get("entity_disabled", 0))
	doc.save()

	return {
		"status": "ok",
		"name": doc.name,
		"account": doc.account,
		"account_number": acc.account_number,
	}


@frappe.whitelist(methods=["POST"])
def preview_iban(rib: str = "") -> dict:
	"""Live ISO 13616 IBAN preview for the Banque island form."""
	clean = (rib or "").strip()
	if not clean or not clean.isdigit() or len(clean) != 20:
		return {"iban": "", "valid_format": False}
	return {"iban": compute_iban(clean), "valid_format": True}


@frappe.whitelist(methods=["POST"])
def delete_entity_record(entity_type: str, name: str, delete_account: int = 0) -> dict:
	"""Delete a Client/Fournisseur/Banque (and optionally its custom account) or a Class 1-7 account."""
	cfg = _get_cfg(entity_type)
	entreprise = require_entreprise()

	if cfg["kind"] == "class":
		acc = frappe.get_doc("Chart of Account", name)
		if acc.entreprise != entreprise:
			frappe.throw(_("Ce compte n'appartient pas à l'entreprise du contexte comptable."))
		frappe.delete_doc("Chart of Account", name)
		return {"status": "ok", "deleted": name}

	dt = cfg["doctype"]
	doc = frappe.get_doc(dt, name)
	acc_name = doc.account
	acc = frappe.get_doc("Chart of Account", acc_name) if acc_name else None
	if acc and acc.entreprise != entreprise:
		frappe.throw(_("Ce compte n'appartient pas à l'entreprise du contexte comptable."))

	frappe.delete_doc(dt, name)

	account_deleted = False
	if cint(delete_account) and acc and not cint(acc.is_standard):
		try:
			frappe.delete_doc("Chart of Account", acc.name)
			account_deleted = True
		except Exception:
			# Account may still be referenced elsewhere; keep it intact and report cleanly.
			frappe.db.rollback()
			# Re-delete only the entity if rollback reverted it
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name)

	return {"status": "ok", "deleted": name, "account_deleted": account_deleted}

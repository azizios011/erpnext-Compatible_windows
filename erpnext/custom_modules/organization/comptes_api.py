# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

"""Unified API for the Organization island pages:
  - Client       (tabClient + tabChart of Account, selectable class 1..7, default 4 / 411)
  - Fournisseur  (tabFournisseur + tabChart of Account, selectable class 1..7, default 4 / 401)
  - Banque       (tabBanque + tabChart of Account, selectable class 1..7, default 5)
  - Modele Taxe  (tabModele Taxe + optional tabChart of Account, selectable class 1..7, default 4,
                  plus ERPNext-compatible charge_type tax rate calculation)

Mental model:
  When creating a Client, Fournisseur, Banque, or Modele Taxe, the user picks
  which Plan Comptable class (1..7) the linked account belongs to, so ledger
  entries and exports stay tied to the right entity record.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

from erpnext.custom_modules.organization.context import require_entreprise
from erpnext.custom_modules.organization.doctype.banque.banque import compute_iban

CLASS_OPTIONS = [
	{"value": "1", "label": "Classe 1 — Capitaux", "default_sens": "C"},
	{"value": "2", "label": "Classe 2 — Immobilisations", "default_sens": "D"},
	{"value": "3", "label": "Classe 3 — Stock et Encours", "default_sens": "D"},
	{"value": "4", "label": "Classe 4 — Tiers", "default_sens": "DC"},
	{"value": "5", "label": "Classe 5 — Financiers", "default_sens": "D"},
	{"value": "6", "label": "Classe 6 — Charges", "default_sens": "D"},
	{"value": "7", "label": "Classe 7 — Produits", "default_sens": "C"},
]

VALID_CLASSES = tuple(c["value"] for c in CLASS_OPTIONS)

CHARGE_TYPES = (
	"On Net Total",
	"Actual",
	"On Previous Row Amount",
	"On Previous Row Total",
	"On Item Quantity",
)

ENTITY_CONFIG = {
	"Client": {
		"doctype": "Client",
		"name_field": "client_name",
		"default_classe": "4",
		"default_prefix": "411",
		"default_sens": "D",
		"title": "Clients",
		"singular": "Client",
		"route": "client-view",
	},
	"Fournisseur": {
		"doctype": "Fournisseur",
		"name_field": "fournisseur_name",
		"default_classe": "4",
		"default_prefix": "401",
		"default_sens": "C",
		"title": "Fournisseurs",
		"singular": "Fournisseur",
		"route": "fournisseur-view",
	},
	"Banque": {
		"doctype": "Banque",
		"name_field": "bank_name",
		"default_classe": "5",
		"default_prefix": "5",
		"default_sens": "D",
		"title": "Banques",
		"singular": "Banque",
		"route": "banque-view",
	},
	"Modele Taxe": {
		"doctype": "Modele Taxe",
		"name_field": "titre",
		"default_classe": "4",
		"default_prefix": "436",
		"default_sens": "C",
		"title": "Modèles de Taxe",
		"singular": "Modèle de Taxe",
		"route": "modele-taxe-view",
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


def calculate_erpnext_tax_line(
	charge_type: str,
	net_total: float,
	rate: float = 0.0,
	fixed_amount: float = 0.0,
	qty: float = 1.0,
	prev_tax_amount: float = 0.0,
	prev_running_total: float | None = None,
) -> dict:
	"""ERPNext-compatible tax calculation matching `Sales/Purchase Taxes and Charges` rules."""
	net_total = flt(net_total)
	rate = flt(rate)
	fixed_amount = flt(fixed_amount)
	qty = flt(qty or 1)
	prev_tax_amount = flt(prev_tax_amount)
	base_running = net_total if prev_running_total is None else flt(prev_running_total)

	ct = charge_type if charge_type in CHARGE_TYPES else "On Net Total"

	if ct == "Actual":
		tax_amount = fixed_amount
		base_amount = net_total
	elif ct == "On Item Quantity":
		tax_amount = qty * fixed_amount
		base_amount = qty
	elif ct == "On Previous Row Amount":
		base_amount = prev_tax_amount
		tax_amount = base_amount * (rate / 100.0)
	elif ct == "On Previous Row Total":
		base_amount = base_running
		tax_amount = base_amount * (rate / 100.0)
	else:  # On Net Total
		base_amount = net_total
		tax_amount = base_amount * (rate / 100.0)

	tax_amount = flt(tax_amount, 3)  # TND uses 3 decimals (millimes)
	running_total = flt(base_running + tax_amount, 3)
	return {
		"charge_type": ct,
		"base_amount": flt(base_amount, 3),
		"tax_amount": tax_amount,
		"total": running_total,
	}


@frappe.whitelist()
def calculate_tax_preview(
	charge_type: str = "On Net Total",
	net_total: float = 1000,
	taux: float = 0,
	montant: float = 0,
	qty: float = 1,
	lignes: str | list | None = None,
) -> dict:
	"""Live ERPNext-style tax preview for Modele Taxe (single rule or multi-line stack)."""
	base_net = flt(net_total)
	prev_tax = 0.0
	running = base_net
	breakdown = []

	parsed_lines = None
	if lignes:
		parsed_lines = json.loads(lignes) if isinstance(lignes, str) else list(lignes)

	if parsed_lines:
		for line in parsed_lines:
			res = calculate_erpnext_tax_line(
				charge_type=line.get("charge_type") or ("Actual" if flt(line.get("montant")) and not flt(line.get("taux")) else "On Net Total"),
				net_total=base_net,
				rate=flt(line.get("taux")),
				fixed_amount=flt(line.get("montant")),
				qty=flt(qty or 1),
				prev_tax_amount=prev_tax,
				prev_running_total=running,
			)
			res["libelle"] = line.get("libelle") or line.get("type_taxe") or _("Taxe")
			res["type_taxe"] = line.get("type_taxe") or "TVA"
			breakdown.append(res)
			prev_tax = res["tax_amount"]
			running = res["total"]
		primary = breakdown[-1] if breakdown else calculate_erpnext_tax_line(charge_type, base_net, taux, montant, qty)
	else:
		primary = calculate_erpnext_tax_line(charge_type, base_net, taux, montant, qty)
		breakdown.append(primary)

	return {
		"net_total": flt(base_net, 3),
		"tax_total": flt(sum(b["tax_amount"] for b in breakdown), 3),
		"grand_total": flt(base_net + sum(b["tax_amount"] for b in breakdown), 3),
		"breakdown": breakdown,
		"primary": primary,
	}


@frappe.whitelist()
def get_entity_context(entity_type: str) -> dict:
	"""Context metadata for initializing any Organization island page."""
	cfg = _get_cfg(entity_type)
	entreprise = require_entreprise()
	ent_info = _get_entreprise_info(entreprise)
	return {
		"entity_type": entity_type,
		"config": cfg,
		"classes": CLASS_OPTIONS,
		"charge_types": list(CHARGE_TYPES),
		"entreprise": entreprise,
		"entreprise_info": ent_info,
		"default_parent": _find_default_parent(entreprise, cfg["default_prefix"]),
		"is_manager": "Accounts Manager" in frappe.get_roles(),
	}


@frappe.whitelist()
def list_entity_records(
	entity_type: str,
	search: str = "",
	status: str = "all",
	classe: str = "all",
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

	dt = cfg["doctype"]
	name_field = cfg["name_field"]
	params = {"entreprise": entreprise, "offset": offset, "page_size": page_size}

	extra_select = ""
	extra_join = ""
	search_clauses = [
		"ifnull(ca.account_number, '') like %(txt)s",
		"ifnull(ca.account_name, '') like %(txt)s",
		f"t.`{name_field}` like %(txt)s",
	]

	if dt in ("Client", "Fournisseur"):
		join_sql = "inner join `tabChart of Account` ca on ca.name = t.account"
		base_cond = "ca.entreprise = %(entreprise)s"
		extra_select = ", t.tax_id, 0 as entity_disabled"
		search_clauses.append("ifnull(t.tax_id, '') like %(txt)s")
		disabled_expr = "sum(case when ca.disabled = 1 then 1 else 0 end)"
		active_expr = "sum(case when ca.disabled = 0 then 1 else 0 end)"
	elif dt == "Banque":
		join_sql = "inner join `tabChart of Account` ca on ca.name = t.account"
		base_cond = "ca.entreprise = %(entreprise)s"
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
		disabled_expr = "sum(case when ca.disabled = 1 or t.disabled = 1 then 1 else 0 end)"
		active_expr = "sum(case when ca.disabled = 0 and t.disabled = 0 then 1 else 0 end)"
	else:  # Modele Taxe (LEFT JOIN so seeded models without an account still display!)
		join_sql = "left join `tabChart of Account` ca on ca.name = t.account"
		base_cond = "(t.account is null or t.account = '' or ca.entreprise = %(entreprise)s)"
		extra_select = (
			", t.sens as tax_sens, t.par_defaut, t.type_taxe, t.charge_type"
			", t.taux, t.montant, t.deductible, t.disabled as entity_disabled"
		)
		search_clauses.append("ifnull(t.type_taxe, '') like %(txt)s")
		disabled_expr = "sum(case when ifnull(t.disabled, 0) = 1 or ifnull(ca.disabled, 0) = 1 then 1 else 0 end)"
		active_expr = "sum(case when ifnull(t.disabled, 0) = 0 and ifnull(ca.disabled, 0) = 0 then 1 else 0 end)"

	conditions = [base_cond]
	if search:
		conditions.append(f"({' or '.join(search_clauses)})")
		params["txt"] = f"%{search}%"
	if status == "active":
		if dt == "Banque":
			conditions.append("ca.disabled = 0 and t.disabled = 0")
		elif dt == "Modele Taxe":
			conditions.append("ifnull(t.disabled, 0) = 0 and ifnull(ca.disabled, 0) = 0")
		else:
			conditions.append("ca.disabled = 0")
	elif status == "disabled":
		if dt == "Banque":
			conditions.append("(ca.disabled = 1 or t.disabled = 1)")
		elif dt == "Modele Taxe":
			conditions.append("(ifnull(t.disabled, 0) = 1 or ifnull(ca.disabled, 0) = 1)")
		else:
			conditions.append("ca.disabled = 1")
	if classe in VALID_CLASSES:
		conditions.append("ca.classe = %(classe)s")
		params["classe"] = classe
	if sens in ("C", "D", "DC"):
		conditions.append("ca.sens = %(sens)s")
		params["sens"] = sens

	where_sql = " and ".join(conditions)

	total = frappe.db.sql(
		f"""
		select count(*)
		from `tab{dt}` t
		{join_sql}
		where {where_sql}
		""",
		params,
	)[0][0]

	stats_row = frappe.db.sql(
		f"""
		select
			count(*) as total,
			{active_expr} as active,
			{disabled_expr} as disabled,
			sum(case when ifnull(ca.is_standard, 0) = 1 then 1 else 0 end) as standards
		from `tab{dt}` t
		{join_sql}
		where {base_cond}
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
			ifnull(ca.is_standard, 0) as is_standard,
			ifnull(ca.disabled, 0) as disabled
			{extra_select}
		from `tab{dt}` t
		{join_sql}
		left join `tabChart of Account` p on p.name = ca.parent_chart_of_account
		{extra_join}
		where {where_sql}
		order by ifnull(ca.account_number, 'zzzz') asc, t.name asc
		limit %(offset)s, %(page_size)s
		""",
		params,
		as_dict=True,
	)

	# For seeded Modele Taxe records that only have rate/amount on `lignes`, surface line 1 in list view.
	if dt == "Modele Taxe" and rows:
		for row in rows:
			if not row.get("taux") and not row.get("montant"):
				first = frappe.db.get_value(
					"Modele Taxe Ligne",
					{"parent": row["name"]},
					["type_taxe", "taux", "montant", "deductible", "compte"],
					order_by="idx asc",
					as_dict=True,
				)
				if first:
					row["type_taxe"] = row.get("type_taxe") or first.type_taxe
					row["taux"] = first.taux or 0
					row["montant"] = first.montant or 0
					row["deductible"] = row.get("deductible") or first.deductible
					if not row.get("charge_type"):
						row["charge_type"] = "Actual" if (first.montant and not first.taux) else "On Net Total"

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
	dt = cfg["doctype"]

	if not frappe.db.exists(dt, name):
		frappe.throw(_("{0} introuvable: {1}").format(dt, name), frappe.DoesNotExistError)
	doc = frappe.get_doc(dt, name)
	acc = frappe.get_doc("Chart of Account", doc.account) if doc.get("account") else None
	if acc and acc.entreprise != entreprise:
		return {"wrong_entreprise": True, "entreprise": acc.entreprise}

	result = {
		"wrong_entreprise": False,
		"name": doc.name,
		"account": doc.get("account") or "",
		"account_number": acc.account_number if acc else "",
		"account_name": acc.account_name if acc else "",
		"parent_chart_of_account": (acc.parent_chart_of_account or "") if acc else "",
		"is_group": cint(acc.is_group) if acc else 0,
		"sens": (acc.sens or cfg["default_sens"]) if acc else cfg["default_sens"],
		"classe": (acc.classe or cfg["default_classe"]) if acc else cfg["default_classe"],
		"is_standard": cint(acc.is_standard) if acc else 0,
		"disabled": cint(acc.disabled) if acc else 0,
		"entity_name": doc.get(cfg["name_field"]) or "",
		"entreprise_info": ent_info,
	}

	if dt in ("Client", "Fournisseur"):
		result["tax_id"] = doc.tax_id or ""
	elif dt == "Banque":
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
	else:  # Modele Taxe
		first = doc.lignes[0] if doc.lignes else None
		result.update(
			{
				"tax_sens": doc.sens or "Achat et Vente",
				"par_defaut": cint(doc.par_defaut),
				"type_taxe": doc.type_taxe or (first.type_taxe if first else "TVA"),
				"charge_type": doc.charge_type
				or ("Actual" if (first and first.montant and not first.taux) else "On Net Total"),
				"taux": flt(doc.taux or (first.taux if first else 0)),
				"montant": flt(doc.montant or (first.montant if first else 0)),
				"deductible": cint(doc.deductible or (first.deductible if first else 0)),
				"entity_disabled": cint(doc.disabled),
				"lignes": [
					{
						"libelle": l.libelle,
						"type_taxe": l.type_taxe,
						"compte": l.compte or "",
						"taux": flt(l.taux),
						"montant": flt(l.montant),
						"deductible": cint(l.deductible),
					}
					for l in (doc.lignes or [])
				],
			}
		)

	return result


def _validate_account_number(number: str, classe: str) -> str:
	clean = re.sub(r"\s+", "", cstr(number))
	if not clean.isdigit():
		frappe.throw(_("Le code du compte doit contenir uniquement des chiffres."), title=_("Code invalide"))
	if classe not in VALID_CLASSES:
		frappe.throw(_("Choisissez une classe comptable valide (1 à 7)."), title=_("Classe invalide"))
	if not clean.startswith(classe):
		frappe.throw(
			_("Le code du compte doit commencer par {0} (Classe {0}).").format(frappe.bold(classe)),
			title=_("Code invalide"),
		)
	if len(clean) < 2:
		frappe.throw(
			_("Saisissez un compte détaillé sous la classe {0} (plus d'un chiffre).").format(frappe.bold(classe)),
			title=_("Code invalide"),
		)
	return clean


def _apply_account_fields(acc, data: frappe._dict, cfg: dict) -> None:
	if not acc.is_new() and cint(acc.is_standard):
		acc.disabled = cint(data.get("disabled", acc.disabled))
		return

	if acc.is_new():
		acc.account_number = re.sub(r"\s+", "", cstr(data.get("account_number")))
	acc.account_name = cstr(data.get("account_name")).strip()
	acc.parent_chart_of_account = cstr(data.get("parent_chart_of_account")).strip() or None
	acc.is_group = 0
	acc.sens = cstr(data.get("sens") or cfg["default_sens"]).strip().upper()
	acc.disabled = cint(data.get("disabled", 0))


@frappe.whitelist(methods=["POST"])
def save_entity_record(entity_type: str, payload, record_name: str | None = None) -> dict:
	"""Atomically create or update Client/Fournisseur/Banque/Modele Taxe and its Chart of Account."""
	cfg = _get_cfg(entity_type)
	data = _parse_payload(payload)
	entreprise = require_entreprise()
	is_new = not bool(record_name)

	dt = cfg["doctype"]
	name_field = cfg["name_field"]
	chosen_classe = cstr(data.get("classe") or cfg["default_classe"]).strip()
	link_existing = bool(cint(data.get("link_existing_account", 0)))
	create_account = bool(cint(data.get("create_account", 1))) if dt == "Modele Taxe" else True

	entity_name = cstr(data.get("entity_name") or data.get("account_name")).strip()
	if not entity_name:
		frappe.throw(_("Le nom / libellé est obligatoire."), title=_("Champ obligatoire"))

	if is_new:
		account_name_ref = ""
		acc = None
		if link_existing:
			account_name_ref = cstr(data.get("account")).strip()
			if not account_name_ref:
				frappe.throw(_("Sélectionnez un compte existant à lier."))
			acc = frappe.get_doc("Chart of Account", account_name_ref)
		elif create_account and (dt != "Modele Taxe" or cstr(data.get("account_number")).strip()):
			_validate_account_number(data.get("account_number"), chosen_classe)
			acc = frappe.new_doc("Chart of Account")
			acc.entreprise = entreprise
			if not cstr(data.get("account_name")).strip():
				data.account_name = entity_name
			_apply_account_fields(acc, data, cfg)
			acc.insert()
			account_name_ref = acc.name

		doc = frappe.new_doc(dt)
		doc.account = account_name_ref or None
		doc.set(name_field, entity_name)
		_apply_entity_fields(doc, dt, data, entreprise, account_name_ref)
		doc.insert()

		return {
			"status": "ok",
			"name": doc.name,
			"account": doc.get("account") or "",
			"account_number": acc.account_number if acc else "",
		}

	# Edit existing record
	doc = frappe.get_doc(dt, record_name)
	acc = frappe.get_doc("Chart of Account", doc.account) if doc.get("account") else None
	if acc and acc.entreprise != entreprise:
		frappe.throw(_("Ce compte n'appartient pas à l'entreprise du contexte comptable."))

	# Allow attaching/creating an account on a previously unlinked Modele Taxe
	if not acc and dt == "Modele Taxe":
		if link_existing and cstr(data.get("account")).strip():
			acc = frappe.get_doc("Chart of Account", cstr(data.get("account")).strip())
			doc.account = acc.name
		elif cstr(data.get("account_number")).strip():
			_validate_account_number(data.get("account_number"), chosen_classe)
			acc = frappe.new_doc("Chart of Account")
			acc.entreprise = entreprise
			if not cstr(data.get("account_name")).strip():
				data.account_name = entity_name
			_apply_account_fields(acc, data, cfg)
			acc.insert()
			doc.account = acc.name
	elif acc:
		if not cint(acc.is_standard):
			_apply_account_fields(acc, data, cfg)
			acc.save()
		elif "disabled" in data and cint(data.get("disabled")) != cint(acc.disabled):
			acc.disabled = cint(data.get("disabled"))
			acc.save()

	# Rename entity if display name changed
	if entity_name and entity_name != doc.name:
		if frappe.db.exists(dt, entity_name):
			frappe.throw(_("Un enregistrement nommé {0} existe déjà.").format(frappe.bold(entity_name)))
		frappe.rename_doc(dt, doc.name, entity_name, merge=False)
		doc = frappe.get_doc(dt, entity_name)

	_apply_entity_fields(doc, dt, data, entreprise, doc.get("account") or "")
	doc.save()

	return {
		"status": "ok",
		"name": doc.name,
		"account": doc.get("account") or "",
		"account_number": acc.account_number if acc else "",
	}


def _apply_entity_fields(doc, dt: str, data: frappe._dict, entreprise: str, account_name_ref: str) -> None:
	if dt in ("Client", "Fournisseur"):
		doc.tax_id = cstr(data.get("tax_id")).strip()
	elif dt == "Banque":
		doc.currency = cstr(data.get("currency")).strip() or _get_entreprise_info(entreprise).get("devise") or "TND"
		doc.agency = cstr(data.get("agency")).strip()
		doc.rib = cstr(data.get("rib")).strip()
		doc.swift_bic = cstr(data.get("swift_bic")).strip()
		doc.journal = cstr(data.get("journal")).strip()
		doc.disabled = cint(data.get("entity_disabled", 0))
	else:  # Modele Taxe
		doc.sens = cstr(data.get("tax_sens") or "Achat et Vente").strip()
		doc.par_defaut = cint(data.get("par_defaut", 0))
		doc.type_taxe = cstr(data.get("type_taxe") or "TVA").strip()
		doc.charge_type = cstr(data.get("charge_type") or "On Net Total").strip()
		doc.taux = flt(data.get("taux", 0))
		doc.montant = flt(data.get("montant", 0))
		doc.deductible = cint(data.get("deductible", 0))
		doc.disabled = cint(data.get("entity_disabled", 0))
		# Keep first line in sync for backward compatibility with existing `lignes` consumers
		line_payload = {
			"libelle": cstr(data.get("entity_name") or data.get("account_name") or doc.titre).strip(),
			"type_taxe": doc.type_taxe,
			"compte": account_name_ref or None,
			"taux": doc.taux,
			"montant": doc.montant,
			"deductible": doc.deductible,
		}
		if not doc.lignes:
			doc.append("lignes", line_payload)
		else:
			doc.lignes[0].update(line_payload)


@frappe.whitelist(methods=["POST"])
def preview_iban(rib: str = "") -> dict:
	clean = (rib or "").strip()
	if not clean or not clean.isdigit() or len(clean) != 20:
		return {"iban": "", "valid_format": False}
	return {"iban": compute_iban(clean), "valid_format": True}


@frappe.whitelist(methods=["POST"])
def delete_entity_record(entity_type: str, name: str, delete_account: int = 0) -> dict:
	cfg = _get_cfg(entity_type)
	entreprise = require_entreprise()
	dt = cfg["doctype"]

	doc = frappe.get_doc(dt, name)
	acc_name = doc.get("account")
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
			frappe.db.rollback()
			if frappe.db.exists(dt, name):
				frappe.delete_doc(dt, name)

	return {"status": "ok", "deleted": name, "account_deleted": account_deleted}

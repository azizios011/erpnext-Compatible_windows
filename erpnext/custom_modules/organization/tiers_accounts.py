# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Shared account binding for the tiers & tax doctypes (Client / Fournisseur /
Banque / Modele Taxe).

Each doctype has a default preferred prefix (411 Client, 401 Fournisseur,
5 Banque, 436 Modele Taxe), while allowing the user to pick a custom account
from any Plan Comptable class (1..7) so ledger exports tie each transaction
to the right party/bank/tax record. Accounts must still belong to the context
Entreprise and may not be locked (standard), group, or disabled."""

import json

import frappe
from frappe import _

from erpnext.custom_modules.organization.context import require_entreprise

TIERS_PREFIX = {"Client": "411", "Fournisseur": "401", "Banque": "5", "Modele Taxe": "4"}
VALID_CLASSES = ("1", "2", "3", "4", "5", "6", "7")


@frappe.whitelist()
def tiers_account_search(
	doctype: str = "Chart of Account",
	txt: str = "",
	searchfield: str = "name",
	start: int = 0,
	page_len: int = 20,
	filters: dict | None = None,
	as_dict: bool = True,
	**kwargs,
) -> list:
	"""Link search for the `account` field of Client / Fournisseur / Banque /
	Modele Taxe: custom accounts of the context Entreprise, optionally filtered
	by class/prefix, not already used by another record of the same doctype."""
	if doctype not in TIERS_PREFIX:
		frappe.throw(
			_("Ce doctype n'accepte pas de compte tiers: {0}.").format(doctype),
			frappe.PermissionError,
		)
	if isinstance(filters, str):
		filters = json.loads(filters)
	filters = filters or {}
	current = filters.get("current_name") or ""
	classe = str(filters.get("classe") or "").strip()
	prefix = str(filters.get("prefix") or "").strip()

	extra_sql = ""
	params = {
		"entreprise": require_entreprise(),
		"txt": f"%{txt or ''}%",
		"current": current,
		"start": int(start or 0),
		"page_len": int(page_len or 20),
	}

	if prefix:
		extra_sql += " and ca.account_number like %(prefix)s and char_length(ca.account_number) > %(plen)s"
		params["prefix"] = prefix + "%"
		params["plen"] = len(prefix)
	elif classe in VALID_CLASSES:
		extra_sql += " and ca.classe = %(classe)s"
		params["classe"] = classe

	return frappe.db.sql(
		f"""
		select ca.name, ca.account_number, ca.account_name
		from `tabChart of Account` ca
		where ca.is_group = 0
		  and ca.is_standard = 0
		  and ca.disabled = 0
		  and ca.entreprise = %(entreprise)s
		  and (ca.account_number like %(txt)s or ca.account_name like %(txt)s)
		  {extra_sql}
		  and not exists (
			select 1
			from `tab{doctype}` t
			where t.account = ca.name and t.name != %(current)s
		  )
		order by ca.account_number asc
		limit %(start)s, %(page_len)s
		""",
		params,
		as_dict=as_dict,
	)


@frappe.whitelist()
def compte_search(
	doctype: str = "Chart of Account",
	txt: str = "",
	searchfield: str = "name",
	start: int = 0,
	page_len: int = 20,
	filters: dict | None = None,
	as_dict: bool = True,
	reference_doctype: str | None = None,
	**kwargs,
) -> list:
	"""Generic Chart of Account link search: non-group, non-disabled accounts
	of the context Entreprise (no prefix rule) — used by the Modele Taxe
	lines and classic entry forms."""
	if isinstance(filters, str):
		filters = json.loads(filters)
	entreprise = require_entreprise()
	return frappe.db.sql(
		"""
		select ca.name, ca.account_number, ca.account_name
		from `tabChart of Account` ca
		where ca.is_group = 0
		  and ca.disabled = 0
		  and ca.entreprise = %(entreprise)s
		  and (ca.account_number like %(txt)s or ca.account_name like %(txt)s)
		order by ca.account_number asc
		limit %(start)s, %(page_len)s
		""",
		{
			"entreprise": entreprise,
			"txt": f"%{txt or ''}%",
			"start": int(start or 0),
			"page_len": int(page_len or 20),
		},
		as_dict=as_dict,
	)


def validate_tiers_account(doc) -> None:
	"""Server-side rules for the `account` binding of Client / Fournisseur /
	Banque / Modele Taxe: custom (not standard, not disabled), non-group,
	belongs to a Plan Comptable class (1..7), in the context Entreprise."""
	account = doc.get("account")
	if not account:
		return
	acc = frappe.db.get_value(
		"Chart of Account",
		account,
		["account_number", "classe", "is_group", "is_standard", "disabled", "entreprise"],
		as_dict=True,
	)
	if not acc:
		frappe.throw(
			_("Le compte {0} n'existe pas.").format(frappe.bold(account)),
			title=_("Compte invalide"),
		)

	number = acc.account_number or ""
	if not number or number[0] not in VALID_CLASSES:
		frappe.throw(
			_("Le compte {0} doit appartenir à une classe du Plan Comptable (1 à 7).").format(
				frappe.bold(account)
			),
			title=_("Compte invalide"),
		)
	if acc.is_group:
		frappe.throw(
			_("Le compte {0} est un regroupement: choisissez un compte comptable.").format(
				frappe.bold(account)
			),
			title=_("Compte invalide"),
		)
	if acc.is_standard:
		frappe.throw(
			_("Le compte {0} est un compte standard (verrouillé): seuls les comptes personnalisés sont autorisés.").format(
				frappe.bold(account)
			),
			title=_("Compte invalide"),
		)
	if acc.disabled:
		frappe.throw(
			_("Le compte {0} est désactivé.").format(frappe.bold(account)),
			title=_("Compte invalide"),
		)
	if acc.entreprise != require_entreprise():
		frappe.throw(
			_("Le compte {0} n'appartient pas à l'entreprise du contexte comptable.").format(
				frappe.bold(account)
			),
			title=_("Compte invalide"),
		)

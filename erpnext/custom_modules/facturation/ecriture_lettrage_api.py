# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Shared API backing the 'Écriture & Lettrage' tab across all Facturation
islands (Facture Achat, RS Achat, Releve Achat, Facture Vente, RS Vente,
Releve Vente) plus real CRUD helpers for Releve Vente Detail rows."""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.custom_modules.organization.context import require_context

ALLOWED_FACTURATION_DOCTYPES = {
	"Facture Achat",
	"RS Achat",
	"Releve Achat",
	"Facture Vente",
	"RS Vente",
	"Releve Vente",
	"Releve Bancaire",
	"Remise de Cheque",
	"Versement Espece",
	"Lettre de Change",
}


def _r3(val) -> float:
	return round(flt(val), 3)


def _check_access(doctype: str) -> None:
	if doctype not in ALLOWED_FACTURATION_DOCTYPES:
		frappe.throw(_("Type de document non autorisé: {0}").format(doctype), frappe.PermissionError)
	if not frappe.has_permission(doctype, "read"):
		frappe.throw(_("Permission refusée pour {0}.").format(doctype), frappe.PermissionError)


@frappe.whitelist()
def get_doc_ecriture_lettrage(doctype: str, name: str) -> dict[str, Any]:
	"""Return real Ecriture Comptable rows and lettrage status linked to a Facturation document."""
	_check_access(doctype)
	name = (name or "").strip()
	if not name or not frappe.db.exists(doctype, name):
		return {
			"linked": False,
			"lines": [],
			"totals": {"total_debit": 0.0, "total_credit": 0.0, "diff": 0.0, "balanced": True},
			"lettrage": {"total": 0, "lettre": 0, "partiel": 0, "non_lettre": 0, "tiers_accounts": []},
		}

	doc = frappe.db.get_value(
		doctype,
		name,
		["name", "entreprise", "exercice", "mvt", "journal", "entry_doctype", "entry", "entry_status", "status"],
		as_dict=True,
	)
	filters: list = []
	if doc.entreprise:
		filters.append(["entreprise", "=", doc.entreprise])
	if doc.exercice:
		filters.append(["exercice", "=", doc.exercice])

	lines = []
	if doc.entry_doctype and doc.entry:
		lines = frappe.get_all(
			"Ecriture Comptable",
			filters=[*filters, ["source_entry_doctype", "=", doc.entry_doctype], ["source_entry", "=", doc.entry]],
			fields=[
				"name",
				"posting_date",
				"journal",
				"mvt",
				"account",
				"libelle",
				"debit",
				"credit",
				"lettrage",
				"lettrage_status",
				"lettrage_date",
				"pointe",
			],
			order_by="creation asc",
		)
	elif doc.mvt:
		lines = frappe.get_all(
			"Ecriture Comptable",
			filters=[*filters, ["mvt", "=", doc.mvt]],
			fields=[
				"name",
				"posting_date",
				"journal",
				"mvt",
				"account",
				"libelle",
				"debit",
				"credit",
				"lettrage",
				"lettrage_status",
				"lettrage_date",
				"pointe",
			],
			order_by="creation asc",
		)

	account_names = {}
	acc_ids = list({r.account for r in lines if r.account})
	if acc_ids:
		for a in frappe.get_all(
			"Chart of Account",
			filters={"name": ("in", acc_ids)},
			fields=["name", "account_number", "account_name", "account_type"],
		):
			account_names[a.name] = a

	tot_debit = 0.0
	tot_credit = 0.0
	tiers_accounts = []
	seen_tiers = set()
	cnt_lettre = 0
	cnt_partiel = 0
	cnt_non_lettre = 0

	for row in lines:
		meta = account_names.get(row.account) or {}
		row["account_label"] = " · ".join(x for x in (meta.get("account_number"), meta.get("account_name")) if x) or row.account
		row["account_type"] = meta.get("account_type") or ""
		row["posting_date"] = str(row.posting_date) if row.posting_date else ""
		row["lettrage_date"] = str(row.lettrage_date) if row.lettrage_date else ""
		row["debit"] = _r3(row.debit)
		row["credit"] = _r3(row.credit)
		tot_debit += row["debit"]
		tot_credit += row["credit"]

		is_tiers = row["account_type"] in ("Payable", "Receivable") or str(meta.get("account_number") or "").startswith(("401", "411", "40", "41"))
		if is_tiers:
			st = row.get("lettrage_status") or ("Lettre" if row.get("lettrage") else "Non lettre")
			if st == "Lettre":
				cnt_lettre += 1
			elif st == "Partiel":
				cnt_partiel += 1
			else:
				cnt_non_lettre += 1
			if row.account not in seen_tiers:
				seen_tiers.add(row.account)
				tiers_accounts.append({"value": row.account, "label": row["account_label"], "status": st})

	tot_debit = _r3(tot_debit)
	tot_credit = _r3(tot_credit)
	diff = _r3(tot_debit - tot_credit)

	return {
		"linked": bool(doc.entry or lines),
		"entry_doctype": doc.entry_doctype or "",
		"entry": doc.entry or "",
		"entry_status": doc.entry_status or "Non saisie",
		"mvt": doc.mvt or "",
		"journal": doc.journal or "",
		"lines": lines,
		"totals": {
			"total_debit": tot_debit,
			"total_credit": tot_credit,
			"diff": diff,
			"balanced": abs(diff) < 0.001,
		},
		"lettrage": {
			"total": cnt_lettre + cnt_partiel + cnt_non_lettre,
			"lettre": cnt_lettre,
			"partiel": cnt_partiel,
			"non_lettre": cnt_non_lettre,
			"tiers_accounts": tiers_accounts,
		},
	}


@frappe.whitelist()
def get_releve_vente_details(name: str) -> dict[str, Any]:
	"""Return Releve Vente Detail rows for a Releve Vente document."""
	_check_access("Releve Vente")
	name = (name or "").strip()
	if not name:
		return {"rows": []}
	rows = frappe.get_all(
		"Releve Vente Detail",
		filters={"releve_vente": name},
		fields=[
			"name",
			"client_code",
			"client_name",
			"operation",
			"reference",
			"date",
			"ttc",
			"ht",
			"remise",
			"tot_net_ht",
			"tva_percent",
			"montant_tva",
		],
		order_by="date asc, creation asc",
		limit_page_length=0,
	)
	for r in rows:
		if r.get("date"):
			r["date"] = str(r["date"])
	return {"rows": rows}


@frappe.whitelist(methods=["POST"])
def save_releve_vente_details(name: str, rows: str | list) -> dict[str, Any]:
	"""Replace Releve Vente Detail rows for one Releve Vente (preserving permissions)."""
	if not frappe.has_permission("Releve Vente", "write"):
		frappe.throw(_("Permission refusée."), frappe.PermissionError)
	require_context()
	name = (name or "").strip()
	if not name or not frappe.db.exists("Releve Vente", name):
		frappe.throw(_("Releve Vente introuvable: {0}").format(name))
	parsed = json.loads(rows) if isinstance(rows, str) else list(rows or [])
	existing = frappe.get_all("Releve Vente Detail", filters={"releve_vente": name}, pluck="name")
	for old in existing:
		frappe.delete_doc("Releve Vente Detail", old, ignore_permissions=False)
	created = 0
	sum_net = 0.0
	sum_tva = 0.0
	sum_ttc = 0.0
	for item in parsed:
		if not (item.get("client_code") or item.get("reference") or "").strip():
			continue
		op = (item.get("operation") or "Facture").strip()
		net_ht = _r3(item.get("tot_net_ht"))
		mt_tva = _r3(item.get("montant_tva"))
		ttc = _r3(item.get("ttc"))
		doc = frappe.get_doc(
			{
				"doctype": "Releve Vente Detail",
				"releve_vente": name,
				"client_code": (item.get("client_code") or "").strip(),
				"client_name": (item.get("client_name") or "").strip(),
				"operation": op,
				"reference": (item.get("reference") or "").strip(),
				"date": item.get("date") or None,
				"ttc": ttc,
				"ht": _r3(item.get("ht")),
				"remise": _r3(item.get("remise")),
				"tot_net_ht": net_ht,
				"tva_percent": flt(item.get("tva_percent")),
				"montant_tva": mt_tva,
			}
		)
		doc.insert()
		created += 1
		sum_net += net_ht
		sum_tva += mt_tva
		sum_ttc += (-abs(ttc) if op == "Avoir" else abs(ttc))
	frappe.db.set_value(
		"Releve Vente",
		name,
		{
			"row_count": created,
			"total_ht": _r3(sum_net),
			"total_tva": _r3(sum_tva),
			"total_ttc": _r3(sum_ttc),
		},
		update_modified=False,
	)
	return {
		"saved": created,
		"total_ht": _r3(sum_net),
		"total_tva": _r3(sum_tva),
		"total_ttc": _r3(sum_ttc),
	}

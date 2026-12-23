# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted JSON API backing the Journaux Frappe UI Vue 3 island page.

Reuses resolve_period, check_ledger_read_permission, and exercice_year from
erpnext.custom_modules.reports.report_common. Supports four modes:
- Detaille: individual ledger lines (paginated for large months, full KPI totals)
- Centralise_compte: grouped by (journal, account) — matches the studio HTML design
- Centralise: grouped by (journal, month) — classic backend mode
- General: grouped by month across all journals — classic backend mode
"""

from __future__ import annotations

import time
from typing import Any

import frappe
from frappe.utils import cint, flt, getdate

from erpnext.custom_modules.organization.context import require_context
from erpnext.custom_modules.reports.report_common import (
	BALANCE_TOLERANCE,
	LEDGER_DOCTYPE,
	MONTHS_FR,
	REPORT_CURRENCY,
	check_ledger_read_permission,
	exercice_year,
	resolve_period,
)

MONTH_NAMES = list(MONTHS_FR.keys())
QUARTERS = ["T1", "T2", "T3", "T4"]


def _account_display_map(accounts: set[str]) -> dict[str, str]:
	if not accounts:
		return {}
	rows = frappe.get_all(
		"Chart of Account",
		filters={"name": ("in", list(accounts))},
		fields=["name", "account_number", "account_name"],
	)
	return {
		r.name: " ".join(x for x in (r.account_number, r.account_name) if x) or r.name
		for r in rows
	}


@frappe.whitelist()
def get_journaux_options() -> dict[str, Any]:
	"""Return active Journal records and Currency codes for the island filters."""
	check_ledger_read_permission()
	journals = frappe.get_all(
		"Journal",
		filters={"disabled": 0},
		fields=["name", "journal_name", "journal_type"],
		order_by="journal_code asc",
		limit_page_length=0,
	)
	currencies = frappe.get_all("Currency", fields=["name"], order_by="name asc", limit_page_length=0)
	return {
		"journals": journals,
		"currencies": [c.name for c in currencies],
		"months": MONTH_NAMES,
		"quarters": QUARTERS,
	}


@frappe.whitelist()
def get_journaux(
	type_journal: str = "Detaille",
	journal: str = "",
	period_type: str = "Mensuelle",
	month: str = "Janvier",
	quarter: str = "T1",
	from_date: str | None = None,
	to_date: str | None = None,
	ref_doc: str = "",
	devise: str = "",
	search: str = "",
	page: int = 1,
	page_size: int = 200,
) -> dict[str, Any]:
	"""Return structured Journaux rows and exact global totals for the Vue 3 island."""
	started = time.perf_counter()
	context = require_context()
	check_ledger_read_permission()

	filters = {
		"period_type": period_type or "Mensuelle",
		"month": month or "Janvier",
		"quarter": quarter or "T1",
		"from_date": from_date or None,
		"to_date": to_date or None,
	}
	resolved_from, resolved_to = resolve_period(filters, context)
	annee = exercice_year(context)

	ledger_filters: list[list[Any]] = [
		["entreprise", "=", context["entreprise"]],
		["exercice", "=", context["exercice"]],
		["posting_date", ">=", resolved_from],
		["posting_date", "<=", resolved_to],
	]
	journal_clean = (journal or "").strip()
	if journal_clean and journal_clean != "Tous":
		ledger_filters.append(["journal", "=", journal_clean])
	ref_clean = (ref_doc or "").strip()
	if ref_clean:
		ledger_filters.append(["ref_doc", "like", f"%{ref_clean}%"])
	devise_clean = (devise or "").strip()
	if devise_clean and devise_clean != "Toutes":
		ledger_filters.append(["devise", "=", devise_clean])

	raw_rows = frappe.get_all(
		LEDGER_DOCTYPE,
		filters=ledger_filters,
		fields=[
			"name",
			"posting_date",
			"mois",
			"journal",
			"mvt",
			"account",
			"libelle",
			"tresorerie",
			"debit",
			"credit",
			"lettrage",
			"ref_doc",
			"source_entry_doctype",
			"source_entry",
		],
		order_by="posting_date asc, journal asc, mvt asc, name asc",
		limit_page_length=0,
	)

	total_debit = round(sum(flt(r.debit) for r in raw_rows), 3)
	total_credit = round(sum(flt(r.credit) for r in raw_rows), 3)
	solde = round(total_debit - total_credit, 3)
	equilibre = abs(solde) <= BALANCE_TOLERANCE

	display = _account_display_map({r.account for r in raw_rows if r.account})

	# Optional live text search over mvt, compte, libelle, ref_doc
	q = (search or "").strip().lower()
	if q:
		filtered_raw = [
			r
			for r in raw_rows
			if q in str(r.mvt or "").lower()
			or q in str(display.get(r.account, r.account) or "").lower()
			or q in str(r.libelle or "").lower()
			or q in str(r.ref_doc or "").lower()
			or q in str(r.journal or "").lower()
		]
	else:
		filtered_raw = raw_rows

	mode = (type_journal or "Detaille").strip()
	page_num = max(1, cint(page) or 1)
	psize = max(25, min(cint(page_size) or 200, 2000))

	if mode == "Detaille":
		all_rows = [
			{
				"name": r.name,
				"mvt": r.mvt or "",
				"journal": r.journal or "",
				"compte": display.get(r.account, r.account) or "",
				"posting_date": str(r.posting_date) if r.posting_date else "",
				"libelle": r.libelle or "",
				"tresorerie": r.tresorerie or "",
				"debit": flt(r.debit, 3),
				"credit": flt(r.credit, 3),
				"lettrage": r.lettrage or "",
				"ref_doc": r.ref_doc or "",
				"source_entry_doctype": r.source_entry_doctype or "",
				"source_entry": r.source_entry or "",
			}
			for r in filtered_raw
		]
		all_rows.sort(key=lambda r: (getdate(r["posting_date"]) if r["posting_date"] else getdate("1900-01-01"), r["journal"], r["mvt"], r["compte"]))
		total_rows = len(all_rows)
		start = (page_num - 1) * psize
		paged_rows = all_rows[start : start + psize]
		subtotal_debit = round(sum(r["debit"] for r in all_rows), 3)
		subtotal_credit = round(sum(r["credit"] for r in all_rows), 3)
	elif mode == "Centralise_compte":
		grouped: dict[tuple[str, str], dict[str, Any]] = {}
		for r in filtered_raw:
			compte = display.get(r.account, r.account) or ""
			key = (r.journal or "", compte)
			bucket = grouped.setdefault(
				key,
				{"journal": r.journal or "", "compte": compte, "count": 0, "debit": 0.0, "credit": 0.0},
			)
			bucket["count"] += 1
			bucket["debit"] = flt(bucket["debit"] + flt(r.debit), 3)
			bucket["credit"] = flt(bucket["credit"] + flt(r.credit), 3)
		all_rows = [
			{**v, "solde": flt(v["debit"] - v["credit"], 3)}
			for v in sorted(grouped.values(), key=lambda x: (x["journal"], x["compte"]))
		]
		total_rows = len(all_rows)
		paged_rows = all_rows
		subtotal_debit = round(sum(r["debit"] for r in all_rows), 3)
		subtotal_credit = round(sum(r["credit"] for r in all_rows), 3)
	elif mode == "Centralise":
		grouped_jm: dict[tuple[str, str], dict[str, Any]] = {}
		for r in filtered_raw:
			mois_str = str(cint(r.mois) or 0).zfill(2)
			key = (r.journal or "", mois_str)
			bucket = grouped_jm.setdefault(
				key,
				{"journal": r.journal or "", "mois": mois_str, "count": 0, "debit": 0.0, "credit": 0.0},
			)
			bucket["count"] += 1
			bucket["debit"] = flt(bucket["debit"] + flt(r.debit), 3)
			bucket["credit"] = flt(bucket["credit"] + flt(r.credit), 3)
		all_rows = [
			{**v, "solde": flt(v["debit"] - v["credit"], 3)}
			for v in sorted(grouped_jm.values(), key=lambda x: (x["journal"], x["mois"]))
		]
		total_rows = len(all_rows)
		paged_rows = all_rows
		subtotal_debit = round(sum(r["debit"] for r in all_rows), 3)
		subtotal_credit = round(sum(r["credit"] for r in all_rows), 3)
	else:
		# General: grouped by month across all journals
		grouped_g: dict[str, dict[str, Any]] = {}
		for r in filtered_raw:
			mois_str = str(cint(r.mois) or 0).zfill(2)
			bucket = grouped_g.setdefault(
				mois_str,
				{"mois": mois_str, "count": 0, "debit": 0.0, "credit": 0.0},
			)
			bucket["count"] += 1
			bucket["debit"] = flt(bucket["debit"] + flt(r.debit), 3)
			bucket["credit"] = flt(bucket["credit"] + flt(r.credit), 3)
		all_rows = [
			{**v, "solde": flt(v["debit"] - v["credit"], 3)}
			for v in sorted(grouped_g.values(), key=lambda x: x["mois"])
		]
		total_rows = len(all_rows)
		paged_rows = all_rows
		subtotal_debit = round(sum(r["debit"] for r in all_rows), 3)
		subtotal_credit = round(sum(r["credit"] for r in all_rows), 3)

	elapsed = round(time.perf_counter() - started, 4)

	return {
		"mode": mode,
		"currency": devise_clean if devise_clean and devise_clean != "Toutes" else REPORT_CURRENCY,
		"execution_seconds": elapsed,
		"rows": paged_rows,
		"total_rows": total_rows,
		"page": page_num,
		"page_size": psize,
		"totals": {
			"debit": total_debit,
			"credit": total_credit,
			"solde": solde,
			"equilibre": equilibre,
			"subtotal_debit": subtotal_debit,
			"subtotal_credit": subtotal_credit,
			"subtotal_solde": round(subtotal_debit - subtotal_credit, 3),
			"raw_count": len(raw_rows),
			"filtered_count": len(filtered_raw),
		},
		"period": {
			"period_type": filters["period_type"],
			"month": filters["month"],
			"quarter": filters["quarter"],
			"from_date": str(resolved_from),
			"to_date": str(resolved_to),
			"annee": annee,
		},
		"context": {
			"entreprise": context.get("entreprise"),
			"entreprise_label": context.get("entreprise_label") or context.get("entreprise"),
			"exercice": context.get("exercice"),
			"exercice_label": context.get("exercice_label") or context.get("exercice"),
		},
	}

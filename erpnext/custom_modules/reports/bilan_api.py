# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted JSON API backing the Bilan Frappe UI Vue 3 island page.

Reuses the exact core balance sheet computation from:
- erpnext.custom_modules.reports.report.bilan.bilan._balances
- erpnext.custom_modules.reports.sce_mapping.build_bilan
- erpnext.custom_modules.reports.report_common (resolve_period, exercice_year, ...)

Adds structured Actif/Passif side layouts, Chart of Account labels for unmapped
accounts, and exact reconciliation diagnostics (without altering any core rule).
"""

from __future__ import annotations

import time
from typing import Any

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.custom_modules.organization.context import require_context
from erpnext.custom_modules.reports.report.bilan.bilan import _balances
from erpnext.custom_modules.reports.report_common import (
	BALANCE_TOLERANCE,
	LEDGER_DOCTYPE,
	MONTHS_FR,
	REPORT_CURRENCY,
	check_ledger_read_permission,
	exercice_year,
	resolve_period,
)
from erpnext.custom_modules.reports.sce_mapping import (
	ACTIF_SECTIONS,
	BILAN_RUBRIQUES,
	ETAT_RUBRIQUES,
	PASSIF_SECTIONS,
	build_bilan,
	classify_balances,
)

MONTH_NAMES = list(MONTHS_FR.keys())
QUARTERS = ["T1", "T2", "T3", "T4"]


def _format_prefix_label(rubrique: dict) -> str:
	"""Short display string for the SCE prefixes/nets column."""
	parts = [f"{p}*" for p in (rubrique.get("prefixes") or [])]
	nets = [f"-{p}*" for p in (rubrique.get("nets") or [])]
	combined = parts + nets
	if not combined:
		return "7* − 6*" if rubrique.get("key") == "resultat_exercice" else "—"
	if len(combined) <= 3:
		return " ".join(combined)
	return f"{' '.join(combined[:2])} +{len(combined) - 2}"


def _build_side_sections(
	section_names: tuple[str, ...],
	bilan: dict,
	rubrique_by_key: dict[str, dict],
) -> list[dict]:
	"""Group build_bilan rows into nested sections for the side-by-side view."""
	grouped: dict[str, dict] = {
		name: {
			"section": name,
			"rows": [],
			"total": bilan["section_totals"].get(name) or {},
		}
		for name in section_names
	}

	for row in bilan["rows"]:
		if row.get("row_type") != "rubrique":
			continue
		section = row.get("section")
		if section not in grouped:
			continue
		meta = rubrique_by_key.get(row["key"]) or {}
		prefixes = list(meta.get("prefixes") or [])
		nets = list(meta.get("nets") or [])
		tokens = prefixes + nets
		grouped[section]["rows"].append(
			{
				"key": row["key"],
				"label": row["rubrique"],
				"section": section,
				"prefixes": prefixes,
				"nets": nets,
				"prefix_label": _format_prefix_label(meta),
				"prefix_title": ", ".join(tokens) if tokens else _("Résultat net (Classes 7 − 6)"),
				"saisie_libre": ", ".join(tokens),
				"is_computed": not tokens,
				"exercice_n": row.get("exercice_n"),
				"exercice_n1": row.get("exercice_n1"),
				"variation": row.get("variation"),
				"variation_pct": row.get("variation_pct"),
			}
		)

	return [grouped[name] for name in section_names]


def _account_labels_by_number(entreprise: str, numbers: list[str]) -> dict[str, str]:
	"""Resolve human-readable labels from Chart of Account without assuming field names."""
	if not numbers:
		return {}
	meta = frappe.get_meta("Chart of Account")
	candidate_fields = [meta.title_field, "account_name", "label", "nom", "description"]
	label_field = next(
		(f for f in candidate_fields if f and f != "account_number" and meta.has_field(f)),
		None,
	)
	fields = ["name", "account_number"]
	if label_field:
		fields.append(label_field)

	rows = frappe.get_all(
		"Chart of Account",
		filters={"entreprise": entreprise, "account_number": ("in", list(set(numbers)))},
		fields=fields,
	)
	labels: dict[str, str] = {}
	for r in rows:
		num = (r.get("account_number") or "").strip()
		if not num:
			continue
		labels[num] = (r.get(label_field) or r.get("name") or "") if label_field else (r.get("name") or "")
	return labels


def _enrich_unmapped(entreprise: str, unmapped_rows: list[dict]) -> list[dict]:
	if not unmapped_rows:
		return []
	labels = _account_labels_by_number(entreprise, [r["number"] for r in unmapped_rows])
	out = []
	for r in unmapped_rows:
		num = r["number"]
		prefix = num[:2] if len(num) >= 2 else num
		out.append(
			{
				"number": num,
				"label": labels.get(num, ""),
				"prefix": f"{prefix}*",
				"debit": round(flt(r.get("debit")), 3),
				"credit": round(flt(r.get("credit")), 3),
				"net": round(flt(r.get("net")), 3),
			}
		)
	return out


def _compute_diagnostics(
	entreprise: str,
	exercice: str,
	to_date,
	balances_n: dict[str, dict] | None,
	bilan: dict,
	unmapped_n: list[dict],
) -> dict[str, Any]:
	"""Exact accounting identity breakdown explaining any Bilan imbalance:
	(actif - passif) + unmapped_bs_net + unmapped_etat_net + class89_net + no_number_net
	== raw_ledger_imbalance.
	"""
	ledger_filters = [
		["entreprise", "=", entreprise],
		["exercice", "=", exercice],
		["posting_date", "<=", to_date],
	]
	raw_rows = frappe.get_all(
		LEDGER_DOCTYPE,
		filters=ledger_filters,
		fields=["account", "debit", "credit"],
	)
	acct_names = {r.account for r in raw_rows if r.account}
	coa_rows = (
		frappe.get_all(
			"Chart of Account",
			filters={"entreprise": entreprise, "name": ("in", acct_names)},
			fields=["name", "account_number"],
		)
		if acct_names
		else []
	)
	number_of = {r.name: (r.account_number or "").strip() for r in coa_rows}

	raw_debit = 0.0
	raw_credit = 0.0
	no_number_debit = 0.0
	no_number_credit = 0.0
	no_number_accounts: dict[str, dict] = {}
	for row in raw_rows:
		d = flt(row.debit)
		c = flt(row.credit)
		raw_debit += d
		raw_credit += c
		if not number_of.get(row.account, ""):
			no_number_debit += d
			no_number_credit += c
			key = row.account or _("(sans compte)")
			bucket = no_number_accounts.setdefault(key, {"account": key, "debit": 0.0, "credit": 0.0})
			bucket["debit"] = round(bucket["debit"] + d, 3)
			bucket["credit"] = round(bucket["credit"] + c, 3)

	raw_imbalance = round(raw_debit - raw_credit, 3)
	no_number_net = round(no_number_debit - no_number_credit, 3)
	no_number_list = [
		{**v, "net": round(v["debit"] - v["credit"], 3)}
		for v in no_number_accounts.values()
		if abs(v["debit"] - v["credit"]) > BALANCE_TOLERANCE
	]

	# Check class 6/7 accounts dropped by build_bilan's etat classification
	b_n = balances_n or {}
	produits, unmapped_prod = classify_balances(
		b_n,
		[r for r in ETAT_RUBRIQUES if r["side"] == "credit" and r["prefixes"]],
		ignore_classes=("1", "2", "3", "4", "5", "8", "9"),
	)
	charges, unmapped_chg = classify_balances(
		b_n,
		[r for r in ETAT_RUBRIQUES if r["side"] == "debit" and r["prefixes"]],
		ignore_classes=("1", "2", "3", "4", "5", "8", "9"),
	)
	produits_total = round(sum(produits.values()), 3)
	charges_total = round(sum(charges.values()), 3)
	resultat_net = round(produits_total - charges_total, 3)

	# An account in class 6 or 7 is only truly unmapped if it matched NEITHER list
	prod_nums = {r["number"]: r for r in unmapped_prod}
	chg_nums = {r["number"]: r for r in unmapped_chg}
	common_etat_nums = sorted(set(prod_nums) & set(chg_nums))
	unmapped_etat = _enrich_unmapped(entreprise, [prod_nums[n] for n in common_etat_nums])
	unmapped_etat_net = round(sum(r["net"] for r in unmapped_etat), 3)

	# Classes 8, 9 (or any non 1-7 leading digit)
	other_class_rows = []
	for number, mv in sorted(b_n.items()):
		if number[:1] not in ("1", "2", "3", "4", "5", "6", "7"):
			net = round(flt(mv.get("debit")) - flt(mv.get("credit")), 3)
			if abs(net) > BALANCE_TOLERANCE:
				other_class_rows.append(
					{
						"number": number,
						"debit": round(flt(mv.get("debit")), 3),
						"credit": round(flt(mv.get("credit")), 3),
						"net": net,
					}
				)
	other_class_enriched = _enrich_unmapped(entreprise, other_class_rows)
	other_class_net = round(sum(r["net"] for r in other_class_enriched), 3)

	unmapped_bs_net = round(sum(flt(r["net"]) for r in unmapped_n), 3)
	difference = round(flt(bilan["difference"]), 3)
	residual_after_unmapped = round(difference + unmapped_bs_net, 3)

	return {
		"raw_debit": round(raw_debit, 3),
		"raw_credit": round(raw_credit, 3),
		"raw_imbalance": raw_imbalance,
		"entry_count": len(raw_rows),
		"unmapped_bs_net": unmapped_bs_net,
		"unmapped_bs_count": len(unmapped_n),
		"residual_after_unmapped": residual_after_unmapped,
		"unmapped_etat": unmapped_etat,
		"unmapped_etat_net": unmapped_etat_net,
		"other_classes": other_class_enriched,
		"other_classes_net": other_class_net,
		"no_number_accounts": no_number_list,
		"no_number_net": no_number_net,
		"produits_total": produits_total,
		"charges_total": charges_total,
		"resultat_net": resultat_net,
	}


@frappe.whitelist()
def get_bilan(
	period_type: str = "Annuelle",
	month: str = "Janvier",
	quarter: str = "T1",
	from_date: str | None = None,
	to_date: str | None = None,
) -> dict[str, Any]:
	"""Return structured Tunisian SCE Bilan payload for the Vue 3 island."""
	started = time.perf_counter()
	context = require_context()
	check_ledger_read_permission()

	filters = {
		"period_type": period_type or "Annuelle",
		"month": month or "Janvier",
		"quarter": quarter or "T1",
		"from_date": from_date or None,
		"to_date": to_date or None,
	}
	resolved_from, resolved_to = resolve_period(filters, context)
	annee = exercice_year(context)

	balances_n = _balances(context["entreprise"], context["exercice"], up_to=resolved_to)
	previous = frappe.db.get_value(
		"Exercice",
		{"entreprise": context["entreprise"], "annee": annee - 1},
		["name", "date_debut", "date_fin"],
		as_dict=True,
	)
	balances_n1 = _balances(context["entreprise"], previous.name) if previous else None

	bilan = build_bilan(balances_n, balances_n1, tolerance=BALANCE_TOLERANCE)
	rubrique_by_key = {r["key"]: r for r in BILAN_RUBRIQUES}

	actif_sections = _build_side_sections(ACTIF_SECTIONS, bilan, rubrique_by_key)
	passif_sections = _build_side_sections(PASSIF_SECTIONS, bilan, rubrique_by_key)

	unmapped_n = _enrich_unmapped(context["entreprise"], (bilan.get("unmapped") or {}).get("n") or [])
	unmapped_n1 = _enrich_unmapped(context["entreprise"], (bilan.get("unmapped") or {}).get("n1") or [])

	diagnostics = _compute_diagnostics(
		context["entreprise"],
		context["exercice"],
		resolved_to,
		balances_n,
		bilan,
		unmapped_n,
	)

	totals_n = bilan["totals"]["exercice_n"]
	totals_n1 = bilan["totals"]["exercice_n1"]
	totals_var = bilan["totals"]["variation"]
	elapsed = round(time.perf_counter() - started, 4)

	return {
		"currency": REPORT_CURRENCY,
		"execution_seconds": elapsed,
		"equilibre": bool(bilan["equilibre"]),
		"difference": round(flt(bilan["difference"]), 3),
		"totals": {
			"actif_n": round(flt(totals_n["actif"]), 3),
			"passif_n": round(flt(totals_n["passif"]), 3),
			"actif_n1": round(flt(totals_n1["actif"]), 3) if previous else None,
			"passif_n1": round(flt(totals_n1["passif"]), 3) if previous else None,
			"actif_var": round(flt(totals_var["actif"]), 3) if previous else None,
			"passif_var": round(flt(totals_var["passif"]), 3) if previous else None,
			"difference_n1": round(flt(totals_n1["actif"]) - flt(totals_n1["passif"]), 3) if previous else None,
		},
		"actif_sections": actif_sections,
		"passif_sections": passif_sections,
		"unmapped_n": unmapped_n,
		"unmapped_n1": unmapped_n1,
		"diagnostics": diagnostics,
		"period": {
			"period_type": filters["period_type"],
			"month": filters["month"],
			"quarter": filters["quarter"],
			"from_date": str(resolved_from),
			"to_date": str(resolved_to),
			"annee_n": annee,
			"annee_n1": annee - 1 if previous else None,
			"has_previous": bool(previous),
			"exercice_debut": str(context.get("date_debut") or ""),
			"exercice_fin": str(context.get("date_fin") or ""),
			"months": MONTH_NAMES,
			"quarters": QUARTERS,
		},
		"context": {
			"entreprise": context.get("entreprise"),
			"entreprise_label": context.get("entreprise_label") or context.get("entreprise"),
			"exercice": context.get("exercice"),
			"exercice_label": context.get("exercice_label") or context.get("exercice"),
		},
	}

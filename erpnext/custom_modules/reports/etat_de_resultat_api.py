# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted JSON API backing the Etat de Resultat Frappe UI Vue 3 island page.

Reuses the exact core computation from:
- erpnext.custom_modules.reports.report.bilan.bilan._balances
- erpnext.custom_modules.reports.sce_mapping.build_etat
- erpnext.custom_modules.reports.bilan_api._enrich_unmapped
- erpnext.custom_modules.reports.report_common (resolve_period, exercice_year, ...)
"""

from __future__ import annotations

import time
from typing import Any

import frappe
from frappe.utils import flt

from erpnext.custom_modules.organization.context import require_context
from erpnext.custom_modules.reports.bilan_api import _enrich_unmapped
from erpnext.custom_modules.reports.report.bilan.bilan import _balances
from erpnext.custom_modules.reports.report_common import (
	MONTHS_FR,
	REPORT_CURRENCY,
	check_ledger_read_permission,
	exercice_year,
	resolve_period,
)
from erpnext.custom_modules.reports.sce_mapping import (
	ETAT_RUBRIQUES,
	build_etat,
	variation,
)

MONTH_NAMES = list(MONTHS_FR.keys())
QUARTERS = ["T1", "T2", "T3", "T4"]


def _format_prefix_label(rubrique: dict) -> str:
	parts = list(rubrique.get("prefixes") or [])
	if not parts:
		return "—"
	if len(parts) <= 3:
		return " ".join(parts)
	return f"{' '.join(parts[:2])} +{len(parts) - 2}"


def _build_sections(etat: dict, rubrique_by_key: dict[str, dict]) -> list[dict]:
	"""Convert build_etat's flat rows into structured collapsible groups and cascade rows."""
	groups: list[dict] = []
	current_group: dict | None = None

	for row in etat.get("rows") or []:
		rtype = row.get("row_type")
		if rtype == "section":
			section_name = row.get("rubrique") or ""
			# Flush section if it will hold regular rubriques
			if section_name == "Résultat":
				current_group = None
				continue
			current_group = {
				"type": "group",
				"id": section_name.lower().replace(" ", "_").replace("'", ""),
				"title": section_name,
				"items": [],
			}
			groups.append(current_group)
			continue

		key = row.get("key") or ""
		meta = rubrique_by_key.get(key) or {}
		prefixes = list(meta.get("prefixes") or [])
		val_n = row.get("exercice_n")
		val_n1 = row.get("exercice_n1")
		var_val, var_pct = variation(val_n, val_n1)

		if rtype == "cascade":
			row_kind = "total" if key == "resultat_net" else "subtotal"
			groups.append(
				{
					"type": row_kind,
					"id": key,
					"title": row.get("rubrique") or "",
					"exercice_n": round(flt(val_n), 3) if val_n is not None else 0.0,
					"exercice_n1": round(flt(val_n1), 3) if val_n1 is not None else None,
					"variation": var_val,
					"variation_pct": var_pct,
				}
			)
			# Start a fresh group container after a subtotal if subsequent rubriques share a section
			if current_group is not None and not current_group["items"]:
				groups.remove(current_group)
			current_group = None
			continue

		item = {
			"key": key,
			"label": row.get("rubrique") or "",
			"code": _format_prefix_label(meta),
			"prefixes": prefixes,
			"saisie_libre": ", ".join(prefixes),
			"side": meta.get("side") or "debit",
			"exercice_n": round(flt(val_n), 3) if val_n is not None else 0.0,
			"exercice_n1": round(flt(val_n1), 3) if val_n1 is not None else None,
			"variation": var_val,
			"variation_pct": var_pct,
		}
		if current_group is None:
			sec_title = row.get("section") or ""
			current_group = {
				"type": "group",
				"id": f"{sec_title.lower().replace(' ', '_').replace(chr(39), '')}_{key}",
				"title": sec_title,
				"items": [],
			}
			groups.append(current_group)
		current_group["items"].append(item)

	# Compute group totals for N and N-1
	for g in groups:
		if g["type"] != "group":
			continue
		sum_n = round(sum(flt(it["exercice_n"]) for it in g["items"]), 3)
		has_n1 = any(it["exercice_n1"] is not None for it in g["items"])
		sum_n1 = round(sum(flt(it["exercice_n1"]) for it in g["items"]), 3) if has_n1 else None
		gv, gpct = variation(sum_n, sum_n1)
		g["exercice_n"] = sum_n
		g["exercice_n1"] = sum_n1
		g["variation"] = gv
		g["variation_pct"] = gpct

	return groups


@frappe.whitelist()
def get_etat_de_resultat(
	period_type: str = "Annuelle",
	month: str = "Janvier",
	quarter: str = "T1",
	from_date: str | None = None,
	to_date: str | None = None,
) -> dict[str, Any]:
	"""Return structured Tunisian SCE Etat de Resultat payload for the Vue 3 island."""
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

	etat = build_etat(balances_n, balances_n1)
	rubrique_by_key = {r["key"]: r for r in ETAT_RUBRIQUES}
	groups = _build_sections(etat, rubrique_by_key)

	row_by_key = {r.get("key"): r for r in (etat.get("rows") or []) if r.get("key")}
	produits_n = round(flt(etat.get("produits_n")), 3)
	charges_n = round(flt(etat.get("charges_n")), 3)
	res_exp_row = row_by_key.get("resultat_exploitation") or {}
	res_ord_row = row_by_key.get("resultat_ordinaire") or {}
	res_net_row = row_by_key.get("resultat_net") or {}
	res_exp_n = round(flt(res_exp_row.get("exercice_n")), 3)
	res_net_n = round(flt(res_net_row.get("exercice_n")), 3)
	marge_exp = round((res_exp_n / produits_n) * 100, 1) if abs(produits_n) > 0.0005 else 0.0

	unmapped_n = _enrich_unmapped(context["entreprise"], (etat.get("unmapped") or {}).get("n") or [])
	elapsed = round(time.perf_counter() - started, 4)

	return {
		"currency": REPORT_CURRENCY,
		"execution_seconds": elapsed,
		"benefice": bool(etat.get("benefice")),
		"kpis": {
			"produits_n": produits_n,
			"charges_n": charges_n,
			"resultat_exploitation_n": res_exp_n,
			"resultat_exploitation_n1": res_exp_row.get("exercice_n1") if previous else None,
			"resultat_ordinaire_n": round(flt(res_ord_row.get("exercice_n")), 3),
			"resultat_ordinaire_n1": res_ord_row.get("exercice_n1") if previous else None,
			"resultat_net_n": res_net_n,
			"resultat_net_n1": res_net_row.get("exercice_n1") if previous else None,
			"marge_exploitation": marge_exp,
		},
		"groups": groups,
		"unmapped_n": unmapped_n,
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

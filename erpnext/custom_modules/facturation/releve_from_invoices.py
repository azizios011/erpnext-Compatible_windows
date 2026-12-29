# Copyright (c) 2026, Axeane Kompta and contributors
# For license information, please see license.txt

"""Create Releve Achat / Releve Vente documents from selected Facture Achat / Facture Vente records."""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import flt, nowdate


def _parse_names(invoice_names: list[str] | str) -> list[str]:
	if isinstance(invoice_names, str):
		invoice_names = json.loads(invoice_names)
	names = list(dict.fromkeys(str(n).strip() for n in (invoice_names or []) if str(n).strip()))
	return names


def _resolve_period_and_date(invoices: list) -> tuple[str, str]:
	dates = [str(d.posting_date) for d in invoices if d.posting_date]
	posting_date = max(dates) if dates else nowdate()
	if dates:
		min_d, max_d = min(dates), max(dates)
		period_label = min_d[:7] if min_d[:7] == max_d[:7] else f"{min_d} - {max_d}"
	else:
		period_label = posting_date[:7]
	return posting_date, period_label


@frappe.whitelist(methods=["POST"])
def create_releve_achat_from_invoices(invoice_names: list[str] | str, period_label: str = "") -> dict:
	"""Create a Releve Achat grouping the selected Facture Achat documents."""
	frappe.has_permission("Releve Achat", "create", throw=True)
	names = _parse_names(invoice_names)
	if not names:
		frappe.throw(_("Select at least one Facture Achat."))

	invoices = []
	for name in names:
		if not frappe.db.exists("Facture Achat", name):
			frappe.throw(_("Facture Achat {0} not found.").format(name))
		frappe.has_permission("Facture Achat", "read", name, throw=True)
		invoices.append(frappe.get_doc("Facture Achat", name))
	invoices.sort(key=lambda d: (str(d.posting_date or ""), d.name))

	posting_date, auto_period = _resolve_period_and_date(invoices)
	entreprises = {d.entreprise for d in invoices if d.entreprise}
	exercices = {d.exercice for d in invoices if d.exercice}
	suppliers = [d.supplier for d in invoices if d.supplier]
	if not suppliers:
		frappe.throw(_("Selected Facture Achat records must have a supplier."))

	lines = []
	for inv in invoices:
		net_ht = flt(inv.total_net_ht, 3) or flt(inv.total_brut_ht, 3)
		tva = flt(inv.total_tva, 3)
		ttc = flt(inv.total_ttc, 3) or flt(net_ht + tva, 3)
		tva_pct = round((tva / net_ht) * 100.0, 2) if net_ht else 0.0
		lines.append(
			{
				"supplier_code": inv.supplier or "",
				"supplier_name": inv.supplier_name_ocr or inv.supplier or "",
				"operation": "Facture",
				"reference": inv.reference_number or inv.mvt or inv.name,
				"date": inv.posting_date,
				"net_ht": net_ht,
				"tva_pct": tva_pct,
				"tva_deductible": tva,
				"ttc": ttc,
				"rs_eligible": 1 if abs(ttc) >= 1000.0 else 0,
			}
		)

	doc = frappe.get_doc(
		{
			"doctype": "Releve Achat",
			"entreprise": next(iter(entreprises)) if len(entreprises) == 1 else (invoices[0].entreprise or None),
			"exercice": next(iter(exercices)) if len(exercices) == 1 else (invoices[0].exercice or None),
			"supplier": suppliers[0],
			"posting_date": posting_date,
			"period_label": period_label or auto_period,
			"status": "Pending",
			"entry_status": "Non saisie",
			"description": _("Generated from Facture Achat: {0}").format(", ".join(d.mvt or d.name for d in invoices)),
			"lines": lines,
		}
	)
	doc.insert()
	return {
		"name": doc.name,
		"mvt": doc.mvt,
		"row_count": doc.row_count,
		"total_ttc": doc.total_ttc,
	}


@frappe.whitelist(methods=["POST"])
def create_releve_vente_from_invoices(invoice_names: list[str] | str, period_label: str = "") -> dict:
	"""Create a Releve Vente and linked Releve Vente Detail rows from selected Facture Vente documents."""
	frappe.has_permission("Releve Vente", "create", throw=True)
	names = _parse_names(invoice_names)
	if not names:
		frappe.throw(_("Select at least one Facture Vente."))

	invoices = []
	for name in names:
		if not frappe.db.exists("Facture Vente", name):
			frappe.throw(_("Facture Vente {0} not found.").format(name))
		frappe.has_permission("Facture Vente", "read", name, throw=True)
		invoices.append(frappe.get_doc("Facture Vente", name))
	invoices.sort(key=lambda d: (str(d.posting_date or ""), d.name))

	posting_date, auto_period = _resolve_period_and_date(invoices)
	entreprises = {d.entreprise for d in invoices if d.entreprise}
	exercices = {d.exercice for d in invoices if d.exercice}

	sum_ht = 0.0
	sum_tva = 0.0
	sum_ttc = 0.0
	detail_rows = []
	for inv in invoices:
		ht = flt(inv.total_brut_ht, 3) or flt(inv.total_net_ht, 3)
		remise = flt(inv.total_remise, 3)
		net_ht = flt(inv.total_net_ht, 3) or flt(ht - remise, 3)
		tva = flt(inv.total_tva, 3)
		ttc = flt(inv.total_ttc, 3) or flt(net_ht + tva, 3)
		tva_pct = round((tva / net_ht) * 100.0, 2) if net_ht else 0.0
		sum_ht += net_ht
		sum_tva += tva
		sum_ttc += ttc
		detail_rows.append(
			{
				"client_code": inv.client_code or inv.customer or "CLI",
				"client_name": inv.client_name or inv.customer or "",
				"operation": "Facture",
				"reference": inv.reference_number or inv.mvt or inv.name,
				"date": inv.posting_date,
				"ht": ht,
				"remise": remise,
				"tot_net_ht": net_ht,
				"tva_percent": tva_pct,
				"montant_tva": tva,
				"ttc": ttc,
			}
		)

	doc = frappe.get_doc(
		{
			"doctype": "Releve Vente",
			"entreprise": next(iter(entreprises)) if len(entreprises) == 1 else (invoices[0].entreprise or None),
			"exercice": next(iter(exercices)) if len(exercices) == 1 else (invoices[0].exercice or None),
			"posting_date": posting_date,
			"period_label": period_label or auto_period,
			"status": "Pending",
			"entry_status": "Non saisie",
			"row_count": len(detail_rows),
			"total_ht": flt(sum_ht, 3),
			"total_tva": flt(sum_tva, 3),
			"total_ttc": flt(sum_ttc, 3),
			"description": _("Generated from Facture Vente: {0}").format(", ".join(d.mvt or d.name for d in invoices)),
		}
	)
	doc.insert()

	for row in detail_rows:
		frappe.get_doc({"doctype": "Releve Vente Detail", "releve_vente": doc.name, **row}).insert()

	return {
		"name": doc.name,
		"mvt": doc.mvt,
		"row_count": doc.row_count,
		"total_ttc": doc.total_ttc,
	}

# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted HTML/PDF (Frappe Jinja) and XLSX (openpyxl DM_*) endpoints for
Déclaration Mensuelle across Facturation, Entries, and Reports."""

from __future__ import annotations

import base64
import json
import os
from typing import Any

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.custom_modules.facturation.dm_export.dm_calcu import compute_summary
from erpnext.custom_modules.facturation.dm_export.dm_main import (
	generate_declaration_bytes,
	generate_workbook_bytes,
)
from erpnext.custom_modules.facturation.dm_export.dm_metadata import build_metadata
from erpnext.custom_modules.facturation.dm_export.dm_values import (
	DEFAULT_VALUES,
	values_from_declaration_transaction,
	values_from_mensuelle,
)
from erpnext.custom_modules.organization.context import require_context, validate_source_context

TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
CHK_ORDER = ("DHOT", "TCL", "DT", "FODEC", "TVA", "DCON", "FOPR", "TFP", "RS")


def _fmt_num(val: Any) -> str:
	return f"{flt(val, 3):,.3f}".replace(",", " ")


def _fmt_opt(val: Any) -> str:
	if val is None or val == "":
		return ""
	if isinstance(val, str):
		try:
			float(val)
		except ValueError:
			return val
	return _fmt_num(val)


def _fmt_pct(val: Any) -> str:
	if val is None or val == "":
		return ""
	try:
		return f"{float(val) * 100:.0f}%"
	except (TypeError, ValueError):
		return str(val)


def _fmt_pct1(val: Any) -> str:
	if val is None or val == "":
		return ""
	try:
		return f"{float(val) * 100:.1f}%"
	except (TypeError, ValueError):
		return str(val)


def _load_template(filename: str) -> str:
	path = os.path.join(TEMPLATES_DIR, filename)
	with open(path, "r", encoding="utf-8") as handle:
		return handle.read()


def _try_pdf(html: str, *, landscape: bool = False) -> tuple[str, str]:
	from frappe.utils.pdf import get_pdf

	opts = {"page-size": "A4", "orientation": "Landscape" if landscape else "Portrait"}
	try:
		pdf_bytes = get_pdf(html, options=opts)
		return base64.b64encode(pdf_bytes).decode("ascii"), ""
	except Exception as exc:
		return "", str(exc).splitlines()[0][:240]


def _wrap_declaration_html(html_code: str, css_code: str = "", title: str = "") -> str:
	body = (html_code or "").strip()
	if "<html" in body.lower() or "<!doctype" in body.lower():
		if (css_code or "").strip() and "<style" not in body.lower() and "</head>" in body.lower():
			idx = body.lower().index("</head>")
			return body[:idx] + f"<style>\n{css_code}\n</style>\n" + body[idx:]
		return body
	title_tag = f"<title>{title}</title>" if title else ""
	style_tag = f"<style>\n{css_code}\n</style>" if (css_code or "").strip() else ""
	return (
		"<!DOCTYPE html>\n"
		'<html lang="ar">\n'
		f"<head>\n<meta charset=\"UTF-8\" />\n{title_tag}\n{style_tag}\n</head>\n"
		f"<body>\n{body}\n</body>\n</html>"
	)


def _resolve_declaration_print_format(month: int | None = None, print_format: str = "") -> dict | None:
	"""Resolve the Declaration Print Format (Mensuelle) to render:
	1. Explicit print_format name when supplied
	2. Month-specific template matching MM (if any)
	3. Default template (is_default=1)
	4. Most recently modified template with non-empty html_code."""
	if print_format == "__builtin__":
		return None
	if not frappe.db.exists("DocType", "Declaration Print Format"):
		return None
	meta_dt = frappe.get_meta("Declaration Print Format")
	fields = ["name", "template_title", "month", "is_default", "html_code", "css_code", "editor_mode"]
	if meta_dt.has_field("status"):
		fields.append("status")

	def _pick(filters: dict) -> dict | None:
		rows = frappe.get_all(
			"Declaration Print Format",
			filters=filters,
			fields=fields,
			order_by="modified desc",
			limit_page_length=20,
		)
		if meta_dt.has_field("status"):
			active = [r for r in rows if r.get("status") == "Active" and (r.get("html_code") or "").strip()]
			if active:
				return active[0]
		for r in rows:
			if (r.get("html_code") or "").strip():
				return r
		return None

	if print_format:
		doc = _pick({"name": print_format, "category": "Mensuelle"})
		if doc:
			return doc
	if month is not None:
		mm = f"{int(month):02d}"
		doc = _pick({"category": "Mensuelle", "month": mm, "is_default": 0})
		if doc:
			return doc
	doc = _pick({"category": "Mensuelle", "is_default": 1})
	if doc:
		return doc
	return _pick({"category": "Mensuelle"})


@frappe.whitelist()
def list_declaration_print_formats() -> list[dict]:
	"""List available Declaration Print Format (Mensuelle) templates for pickers."""
	if not frappe.db.exists("DocType", "Declaration Print Format"):
		return []
	meta_dt = frappe.get_meta("Declaration Print Format")
	fields = ["name", "template_title", "month", "is_default", "editor_mode", "modified"]
	if meta_dt.has_field("status"):
		fields.append("status")
	rows = frappe.get_all(
		"Declaration Print Format",
		filters={"category": "Mensuelle"},
		fields=fields,
		order_by="is_default desc, modified desc",
		limit_page_length=50,
	)
	for r in rows:
		r["is_default"] = int(r.get("is_default") or 0)
		r["modified"] = str(r.get("modified") or "")
	return rows


def _render_dm_jinja(meta: dict, vals: dict, print_format: str = "") -> tuple[str, dict | None]:
	calc = compute_summary(vals)
	year_str = f"{int(meta['year']):04d}"
	month_int = int(meta["month"])
	mf = str(meta.get("matricule_fiscal") or "").replace(" ", "")[:8].ljust(8)
	tpl_doc = _resolve_declaration_print_format(month=month_int, print_format=print_format)
	if tpl_doc and (tpl_doc.get("html_code") or "").strip():
		source = _wrap_declaration_html(
			tpl_doc.get("html_code") or "",
			tpl_doc.get("css_code") or "",
			title=f"التصريح الشهري بالأداءات — {meta.get('sheet_name') or ''}",
		)
	else:
		tpl_doc = None
		source = _load_template("declaration_mensuelle.html")
	html = frappe.render_template(
		source,
		{
			"meta": meta,
			"vals": vals,
			"calc": calc,
			"year_digits": list(year_str),
			"month_d1": month_int // 10,
			"month_d2": month_int % 10,
			"mf_chars": list(mf),
			"chk_order": CHK_ORDER,
			"fmt_num": _fmt_num,
			"fmt_opt": _fmt_opt,
			"fmt_pct": _fmt_pct,
			"fmt_pct1": _fmt_pct1,
		},
	)
	return html, tpl_doc


def _load_entreprise(entreprise: str):
	if not entreprise or not frappe.db.exists("Entreprise", entreprise):
		return None
	return frappe.get_doc("Entreprise", entreprise)


def _resolve_mensuelle_payload(name: str = "", doc_json: str = "") -> tuple[dict, dict, str]:
	if doc_json:
		doc_dict = json.loads(doc_json) if isinstance(doc_json, str) else dict(doc_json)
		entreprise = doc_dict.get("entreprise") or ""
		if not entreprise:
			try:
				entreprise = require_context().get("entreprise") or ""
			except Exception:
				entreprise = ""
	elif name:
		doc = frappe.get_doc("Mensuelle", name)
		doc.check_permission("read")
		doc_dict = doc.as_dict()
		entreprise = doc.entreprise or ""
	else:
		frappe.throw(_("Aucune déclaration Mensuelle fournie."))

	year = int(doc_dict.get("period_year") or 2026)
	month = int(doc_dict.get("period_month") or 1)
	decl_code = int(doc_dict.get("declaration_code") or 0)
	meta = build_metadata(
		year=year,
		month=month,
		declaration_code=decl_code,
		entreprise_doc=_load_entreprise(entreprise),
	)
	vals = {**DEFAULT_VALUES, **values_from_mensuelle(doc_dict)}
	filename = f"DM_{year}_{month:02d}"
	return meta, vals, filename


def _resolve_declaration_transaction_payload(name: str) -> tuple[dict, dict, str]:
	doc = frappe.get_doc("Declaration Transaction", name)
	doc.check_permission("read")
	context = require_context()
	validate_source_context("Declaration Transaction", name, context)

	year = int(doc.annee or 2026)
	month = int(doc.mois or 1)
	decl_code = 0 if (doc.type_declaration or "Principale") == "Principale" else 1
	meta = build_metadata(
		year=year,
		month=month,
		declaration_code=decl_code,
		entreprise_doc=_load_entreprise(doc.entreprise),
	)
	vals = {**DEFAULT_VALUES, **values_from_declaration_transaction(doc.as_dict())}
	filename = f"DM_{year}_{month:02d}_{doc.type_declaration or 'Principale'}"
	return meta, vals, filename


@frappe.whitelist(methods=["POST"])
def render_mensuelle_html(name: str = "", doc_json: str = "", print_format: str = "") -> dict:
	"""Render official Arabic 2-page Déclaration Mensuelle HTML/PDF via Frappe Jinja
	using the active/default Declaration Print Format (falling back to shipped HTML)."""
	meta, vals, filename = _resolve_mensuelle_payload(name=name, doc_json=doc_json)
	html, tpl_doc = _render_dm_jinja(meta, vals, print_format=print_format)
	pdf_b64, pdf_err = _try_pdf(html, landscape=False)
	tpl_title = (tpl_doc or {}).get("template_title") or (tpl_doc or {}).get("name") or "DM_Template"
	return {
		"html": html,
		"pdf_base64": pdf_b64,
		"pdf_error": pdf_err,
		"filename": f"{filename}.pdf",
		"print_format": (tpl_doc or {}).get("name") or "",
		"print_format_title": tpl_title,
		"engine": f"A4 · Frappe Jinja ({tpl_title})",
	}


@frappe.whitelist(methods=["POST"])
def export_mensuelle_xlsx(name: str = "", doc_json: str = "") -> dict:
	"""Export a Mensuelle document as official openpyxl XLSX (with A4 print/PDF setup)."""
	meta, vals, filename = _resolve_mensuelle_payload(name=name, doc_json=doc_json)
	content = generate_declaration_bytes(metadata=meta, values=vals)
	return {
		"filename": f"{filename}.xlsx",
		"xlsx_base64": base64.b64encode(content).decode("ascii"),
	}


@frappe.whitelist(methods=["POST"])
def render_declaration_transaction_html(name: str, print_format: str = "") -> dict:
	"""Render official Arabic 2-page Déclaration Mensuelle HTML/PDF for an Entries doc
	using the active/default Declaration Print Format (falling back to shipped HTML)."""
	meta, vals, filename = _resolve_declaration_transaction_payload(name)
	html, tpl_doc = _render_dm_jinja(meta, vals, print_format=print_format)
	pdf_b64, pdf_err = _try_pdf(html, landscape=False)
	tpl_title = (tpl_doc or {}).get("template_title") or (tpl_doc or {}).get("name") or "DM_Template"
	return {
		"html": html,
		"pdf_base64": pdf_b64,
		"pdf_error": pdf_err,
		"filename": f"{filename}.pdf",
		"print_format": (tpl_doc or {}).get("name") or "",
		"print_format_title": tpl_title,
		"engine": f"A4 · Frappe Jinja ({tpl_title})",
	}


@frappe.whitelist(methods=["POST"])
def export_declaration_transaction_xlsx(name: str) -> dict:
	"""Export an Entries Declaration Transaction as official openpyxl XLSX."""
	meta, vals, filename = _resolve_declaration_transaction_payload(name)
	content = generate_declaration_bytes(metadata=meta, values=vals)
	return {
		"filename": f"{filename}.xlsx",
		"xlsx_base64": base64.b64encode(content).decode("ascii"),
	}


def _recap_source_label(source: str) -> str:
	return {
		"calcule": "Calculé",
		"declare": "Déclaré",
		"liquide": "Portail / Liquidé",
		"ecarts": "Écarts",
	}.get(source, source)


def _fetch_recap_payload(source: str = "calcule") -> dict:
	from erpnext.custom_modules.reports.declaration_mensuelle_api import get_declaration_mensuelle_data

	data = get_declaration_mensuelle_data()
	recap = data.get("recap") or {}
	rows_by_src = recap.get("rows") or {}
	totals_by_src = recap.get("totals") or {}
	columns = recap.get("columns") or []
	if source not in rows_by_src:
		source = "calcule"
	return {
		"data": data,
		"source": source,
		"source_label": _recap_source_label(source),
		"columns": columns,
		"rows": rows_by_src.get(source) or [],
		"totals": totals_by_src.get(source) or {},
		"tolerance": float(recap.get("ecart_tolerance") or 0.005),
	}


@frappe.whitelist(methods=["POST"])
def render_recap_html(source: str = "calcule") -> dict:
	"""Render the Reports Déclaration Mensuelle RECAP table in landscape A4 via Frappe Jinja."""
	ctx = _fetch_recap_payload(source)
	data = ctx["data"]
	context_info = data.get("context") or {}
	year = int(context_info.get("annee") or data.get("year") or 2026)
	columns = ctx["columns"]
	num_cols = max(1, len(columns) - 1)
	col_width = round(96.6 / num_cols, 2)

	source_tpl = _load_template("declaration_recap.html")
	html = frappe.render_template(
		source_tpl,
		{
			"year": year,
			"company_label": context_info.get("entreprise_label") or context_info.get("entreprise") or "",
			"matricule_fiscal": context_info.get("matricule_fiscal") or "",
			"exercice_label": context_info.get("exercice_label") or context_info.get("exercice") or str(year),
			"source_label": ctx["source_label"],
			"columns": columns,
			"col_width": col_width,
			"rows": ctx["rows"],
			"totals": ctx["totals"],
			"is_ecart_mode": ctx["source"] == "ecarts",
			"tolerance": ctx["tolerance"],
			"fmt_opt": _fmt_opt,
		},
	)
	pdf_b64, pdf_err = _try_pdf(html, landscape=True)
	return {
		"html": html,
		"pdf_base64": pdf_b64,
		"pdf_error": pdf_err,
		"filename": f"RECAP_DM_{year}_{ctx['source']}.pdf",
		"engine": "Official A4 Paysage · Frappe Jinja (RECAP)",
	}


@frappe.whitelist(methods=["POST"])
def export_recap_xlsx(source: str = "calcule") -> dict:
	"""Export the full annual workbook: RECAP YYYY sheet + one DM MM sheet per month."""
	ctx = _fetch_recap_payload(source)
	context_info = require_context()
	entreprise = context_info["entreprise"]
	exercice = context_info["exercice"]
	year = int(frappe.db.get_value("Exercice", exercice, "annee") or 2026)
	ent_doc = _load_entreprise(entreprise)

	month_sheets: list[tuple[dict, dict]] = []
	if ctx["source"] == "declare":
		docs = frappe.get_all(
			"Mensuelle",
			filters={"entreprise": entreprise, "exercice": exercice},
			fields=["name", "period_month"],
			order_by="period_month asc",
		)
		for row in docs:
			doc = frappe.get_doc("Mensuelle", row.name)
			month = int(doc.period_month or 1)
			meta = build_metadata(
				year=year,
				month=month,
				declaration_code=int(doc.declaration_code or 0),
				entreprise_doc=ent_doc,
			)
			vals = {**DEFAULT_VALUES, **values_from_mensuelle(doc.as_dict())}
			month_sheets.append((meta, vals))
	else:
		docs = frappe.get_all(
			"Declaration Transaction",
			filters={"entreprise": entreprise, "exercice": exercice, "type_declaration": "Principale"},
			fields=["name", "mois"],
			order_by="mois asc",
		)
		for row in docs:
			doc = frappe.get_doc("Declaration Transaction", row.name)
			month = int(doc.mois or 1)
			meta = build_metadata(year=year, month=month, declaration_code=0, entreprise_doc=ent_doc)
			vals = {**DEFAULT_VALUES, **values_from_declaration_transaction(doc.as_dict())}
			month_sheets.append((meta, vals))

	content = generate_workbook_bytes(
		year=year,
		company_label=context_info.get("entreprise_label") or entreprise,
		columns=ctx["columns"],
		rows=ctx["rows"],
		totals=ctx["totals"],
		source_label=ctx["source_label"],
		month_sheets=month_sheets,
	)
	return {
		"filename": f"DM_RECAP_{year}_{ctx['source']}.xlsx",
		"xlsx_base64": base64.b64encode(content).decode("ascii"),
	}

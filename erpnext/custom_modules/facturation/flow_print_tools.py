# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Code-backed Frappe Flow tools for Facturation Print Formats, Template Validators,
and document inspection. Registered via `flow_tools` in `erpnext/hooks.py` so they
sync automatically on every migrate and fresh install."""

from __future__ import annotations

from typing import Annotated, Any

import frappe
from frappe import _
from frappe.flow.lib.tool import ToolContext, tool

from erpnext.custom_modules.facturation.facturation_base import JOURNAL_BY_DOCTYPE
from erpnext.custom_modules.facturation.print_format_api import (
	PRINT_FORMAT_DOCTYPES,
	validate_print_format,
)
from erpnext.custom_modules.facturation.template_validators.registry import (
	get_validator,
	registered_document_types,
)

TEMPLATE_FIELDS = [
	"name",
	"template_title",
	"category",
	"editor_mode",
	"validated_hash",
	"validated_on",
	"modified",
]


def _assert_print_format_doctype(doctype: str) -> None:
	if doctype not in PRINT_FORMAT_DOCTYPES:
		frappe.throw(
			_("Unsupported Print Format DocType {0}. Expected one of: {1}.").format(
				frappe.bold(doctype), ", ".join(PRINT_FORMAT_DOCTYPES)
			)
		)


@tool(
	name="list_print_formats",
	description="List saved Facturation Print Format templates (Payable, Receivable, Treasury, Declaration, or Reports).",
)
def list_print_formats(
	doctype: Annotated[str, "One of: 'Payable Print Format', 'Receivable Print Format', 'Treasury Print Format', 'Declaration Print Format', 'Reports Print Format'."],
	category: Annotated[str, "Optional category filter (e.g. 'Facture Achat', 'RS Vente', 'Releve Bancaire', 'Mensuelle', 'Ledger')."] = "",
	*,
	ctx: ToolContext,
) -> list[dict[str, Any]]:
	_assert_print_format_doctype(doctype)
	frappe.has_permission(doctype, "read", throw=True)
	filters: dict[str, Any] = {}
	if category.strip():
		filters["category"] = category.strip()
	meta = frappe.get_meta(doctype)
	fields = [f for f in TEMPLATE_FIELDS if f == "name" or f == "modified" or meta.has_field(f)]
	return frappe.get_all(doctype, filters=filters, fields=fields, order_by="modified desc", limit_page_length=100)


@tool(
	name="get_print_format",
	description="Fetch full HTML/CSS/Python code, validation log, and extraction schema of a Facturation Print Format.",
)
def get_print_format(
	doctype: Annotated[str, "Print Format DocType name."],
	name: Annotated[str, "Document name of the Print Format."],
	*,
	ctx: ToolContext,
) -> dict[str, Any]:
	_assert_print_format_doctype(doctype)
	frappe.has_permission(doctype, "read", name, throw=True)
	doc = frappe.get_doc(doctype, name)
	return {
		"doctype": doctype,
		"name": doc.name,
		"template_title": doc.get("template_title"),
		"category": doc.get("category"),
		"editor_mode": doc.get("editor_mode"),
		"html_code": doc.get("html_code") or "",
		"css_code": doc.get("css_code") or "",
		"python_code": doc.get("python_code") or "",
		"validation_log": doc.get("validation_log") or "",
		"extraction_schema": doc.get("extraction_schema") or "",
		"validated_hash": doc.get("validated_hash") or "",
		"validated_on": str(doc.get("validated_on") or ""),
	}


@tool(
	name="get_template_validator_guide",
	description="Return the canonical prompt, field contract, and registered document categories for Facturation template validators.",
)
def get_template_validator_guide(
	category: Annotated[str, "Facturation category (e.g. 'Facture Achat', 'Facture Vente', 'Releve Bancaire', 'Mensuelle'). Leave empty to list all categories."] = "",
	*,
	ctx: ToolContext,
) -> dict[str, Any]:
	all_cats = registered_document_types()
	if not category.strip():
		return {"registered_categories": all_cats}
	validator = get_validator(category.strip())
	if not validator:
		return {
			"error": _("No validator registered for {0}.").format(category),
			"registered_categories": all_cats,
		}
	return {
		"category": category.strip(),
		"contract": validator.describe_contract(),
		"default_prompt": validator.build_default_prompt(),
		"registered_categories": all_cats,
	}


@tool(
	name="validate_print_format_template",
	description="Validate HTML/CSS or Python template code against the Facturation DocType validator without modifying core data.",
)
def validate_print_format_template(
	doctype: Annotated[str, "Print Format DocType name."],
	category: Annotated[str, "Template category (e.g. 'Facture Achat', 'Facture Vente', 'Mensuelle')."],
	editor_mode: Annotated[str, "'HTML/CSS' or 'Python'."] = "HTML/CSS",
	html_code: Annotated[str, "HTML template source."] = "",
	css_code: Annotated[str, "CSS stylesheet source."] = "",
	python_code: Annotated[str, "Python template source (for Python mode)."] = "",
	name: Annotated[str, "Optional existing Print Format docname to persist validation log onto."] = "",
	*,
	ctx: ToolContext,
) -> dict[str, Any]:
	_assert_print_format_doctype(doctype)
	frappe.has_permission(doctype, "read", throw=True)
	return validate_print_format(
		template=name,
		template_doctype=doctype,
		category=category,
		editor_mode=editor_mode,
		html_code=html_code,
		css_code=css_code,
		python_code=python_code,
	)


@tool(
	name="save_print_format_template",
	description="Create or update a Facturation Print Format template (HTML/CSS or Python) after confirmation.",
	requires_confirmation=True,
)
def save_print_format_template(
	doctype: Annotated[str, "Print Format DocType name."],
	category: Annotated[str, "Template category (e.g. 'Facture Achat', 'RS Vente', 'Releve Bancaire', 'Mensuelle')."],
	template_title: Annotated[str, "Human-readable template title."],
	editor_mode: Annotated[str, "'HTML/CSS' or 'Python'."] = "HTML/CSS",
	html_code: Annotated[str, "HTML template source."] = "",
	css_code: Annotated[str, "CSS stylesheet source."] = "",
	python_code: Annotated[str, "Python template source."] = "",
	name: Annotated[str, "Existing Print Format name to update; leave empty to create a new record."] = "",
	*,
	ctx: ToolContext,
) -> dict[str, Any]:
	_assert_print_format_doctype(doctype)
	if name and frappe.db.exists(doctype, name):
		frappe.has_permission(doctype, "write", name, throw=True)
		doc = frappe.get_doc(doctype, name)
	else:
		frappe.has_permission(doctype, "create", throw=True)
		doc = frappe.new_doc(doctype)
	doc.category = category
	doc.template_title = template_title
	doc.editor_mode = editor_mode or "HTML/CSS"
	doc.html_code = html_code or ""
	doc.css_code = css_code or ""
	doc.python_code = python_code or ""
	doc.save()
	return {"ok": True, "doctype": doctype, "name": doc.name, "template_title": doc.template_title}


@tool(
	name="list_facturation_documents",
	description="List recent Facturation documents (e.g. Facture Achat, Facture Vente, RS Achat, Releve Bancaire, Mensuelle) optionally filtered by OCR status.",
)
def list_facturation_documents(
	doctype: Annotated[str, "Facturation DocType name."],
	ocr_status: Annotated[str, "Optional OCR status filter (e.g. 'Pending', 'Completed', 'Failed')."] = "",
	limit: Annotated[int, "Maximum number of rows (1..100)."] = 25,
	*,
	ctx: ToolContext,
) -> list[dict[str, Any]]:
	if doctype not in JOURNAL_BY_DOCTYPE:
		frappe.throw(
			_("Unsupported Facturation DocType {0}. Expected one of: {1}.").format(
				frappe.bold(doctype), ", ".join(sorted(JOURNAL_BY_DOCTYPE))
			)
		)
	frappe.has_permission(doctype, "read", throw=True)
	meta = frappe.get_meta(doctype)
	filters: dict[str, Any] = {}
	if ocr_status.strip() and meta.has_field("ocr_status"):
		filters["ocr_status"] = ocr_status.strip()
	candidate_fields = [
		"name",
		"ocr_status",
		"entry_status",
		"file_name",
		"entreprise",
		"exercice",
		"total_ttc",
		"total_ht",
		"modified",
	]
	fields = [f for f in candidate_fields if f in ("name", "modified") or meta.has_field(f)]
	safe_limit = max(1, min(100, int(limit or 25)))
	return frappe.get_all(doctype, filters=filters, fields=fields, order_by="modified desc", limit_page_length=safe_limit)


@tool(
	name="get_facturation_document",
	description="Read a Facturation document's fields, child tables, and OCR/accounting status.",
)
def get_facturation_document(
	doctype: Annotated[str, "Facturation DocType name."],
	name: Annotated[str, "Document name."],
	*,
	ctx: ToolContext,
) -> dict[str, Any]:
	if doctype not in JOURNAL_BY_DOCTYPE:
		frappe.throw(_("Unsupported Facturation DocType {0}.").format(frappe.bold(doctype)))
	frappe.has_permission(doctype, "read", name, throw=True)
	doc = frappe.get_doc(doctype, name)
	return doc.as_dict(no_nulls=True)

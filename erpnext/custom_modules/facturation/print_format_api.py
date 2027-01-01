# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted endpoints for the Facturation Print Format templates.

Validation and preview run on the CURRENT form contents (the doc does not
need to be saved first). Every function is System Manager only and fully
type-annotated; the heavy lifting is delegated to the frappe-free
template_validators package."""

import json
import os
import shutil
import subprocess
import tempfile

import frappe
from frappe import _
from frappe.utils.pdf import get_pdf

from erpnext.custom_modules.facturation.template_validators import hash_editor_contents
from erpnext.custom_modules.facturation.template_validators.jinja_helpers import asset_uri
from erpnext.custom_modules.facturation.template_validators.registry import get_validator

PRINT_FORMAT_DOCTYPES = (
	"Payable Print Format",
	"Receivable Print Format",
	"Treasury Print Format",
	"Declaration Print Format",
	"Reports Print Format",
)


def _timeout() -> int:
	return int(frappe.db.get_single_value("Document Template Settings", "build_timeout_seconds") or 30)


def _validator(category: str):
	validator = get_validator(category or "")
	if not validator:
		frappe.throw(_("No validator for {0} yet.").format(_(category or "")))
	return validator


def _files(editor_mode: str, html_code: str, css_code: str, python_code: str) -> dict:
	return {"html": html_code or "", "css": css_code or "", "python": python_code or ""}


def _collect_args(template: str, template_doctype: str, category: str, editor_mode: str, html_code: str, css_code: str, python_code: str) -> tuple:
	if template_doctype and template_doctype not in PRINT_FORMAT_DOCTYPES:
		frappe.throw(_("{0} is not a Facturation Print Format doctype.").format(_(template_doctype)))
	mode = editor_mode or "HTML/CSS"
	files = _files(mode, html_code, css_code, python_code)
	code_hash = hash_editor_contents(mode, html_code, css_code, python_code)
	return mode, files, code_hash


def _persist_validation(template: str, template_doctype: str, result: dict, code_hash: str) -> None:
	if not template or not template_doctype:
		return
	if not frappe.db.exists(template_doctype, template):
		return
	meta = frappe.get_meta(template_doctype)
	values = {
		"validation_log": "\n".join(result["log"]),
		"extraction_schema": json.dumps(result["schema"], indent=1),
		"validated_hash": code_hash,
		"validated_on": frappe.utils.now_datetime(),
	}
	if meta.has_field("validation_status"):
		values["validation_status"] = result["status"]
	frappe.db.set_value(template_doctype, template, values)


@frappe.whitelist(methods=["POST"])
def validate_print_format(template: str, template_doctype: str, category: str, editor_mode: str, html_code: str, css_code: str, python_code: str, logo: str = "") -> dict:
	"""Validate the current editor contents against the doctype validator;
	persists the result on the record when it is already saved."""
	frappe.only_for("System Manager")
	validator = _validator(category)
	mode, files, code_hash = _collect_args(
		template, template_doctype, category, editor_mode, html_code, css_code, python_code
	)
	result = validator.validate(mode=mode, files=files, timeout=_timeout())
	_persist_validation(template, template_doctype, result, code_hash)
	return {
		"status": result["status"],
		"log": "\n".join(result["log"]),
		"schema": json.dumps(result["schema"], indent=1),
		"validated_hash": code_hash,
		"validated_on": frappe.utils.now_datetime().strftime("%Y-%m-%d %H:%M:%S"),
	}


@frappe.whitelist(methods=["POST"])
def preview_print_format(template: str, template_doctype: str, category: str, editor_mode: str, html_code: str, css_code: str, python_code: str, logo: str = "") -> dict:
	"""Render a realistic dummy-data preview of the current editor contents:
	HTML/CSS becomes a PDF (Frappe PDF engine), Python produces an XLSX
	(converted to PDF when LibreOffice is available).

	Runs the static safety scan first, then tries strict schema resolution.
	If a draft template has incomplete/mismatched metadata, preview still
	restricts to safe rendering using the doctype's canonical dummy dataset and
	returns the contract warnings in the response."""
	frappe.only_for("System Manager")
	validator = _validator(category)
	mode, files, _code_hash = _collect_args(
		template, template_doctype, category, editor_mode, html_code, css_code, python_code
	)
	engine = validator._mode_engine(mode)
	scan_errors = engine.static_scan(files)
	if scan_errors:
		frappe.throw(_("Security/static scan failed: {0}").format("; ".join(scan_errors)))

	preview_warnings: list[str] = []
	schema: dict = {"page": dict(validator.DEFAULT_PAGE)}
	try:
		resolved_schema, contract_errors, contract_warnings = validator.resolve_schema(mode=mode, files=files)
		schema = resolved_schema or schema
		preview_warnings.extend(contract_warnings or [])
		preview_warnings.extend(contract_errors or [])
	except ValueError as error:
		preview_warnings.append(str(error))

	dataset = validator.build_dummy_dataset(schema=schema, line_count=5)
	if not logo and template and template_doctype and frappe.db.exists(template_doctype, template):
		if frappe.get_meta(template_doctype).has_field("logo"):
			logo = frappe.db.get_value(template_doctype, template, "logo") or ""
	if logo and isinstance(dataset.get("header"), dict):
		resolved_logo = asset_uri(logo)
		if resolved_logo:
			dataset["header"]["logo"] = resolved_logo
	with tempfile.TemporaryDirectory() as tmp:
		try:
			paths = validator.generate(mode=mode, files=files, data=dataset, out_dir=tmp, timeout=_timeout())
		except (RuntimeError, TimeoutError) as error:
			frappe.throw(_("Preview failed: {0}").format(error))
		if not paths or not os.path.isfile(paths[0]):
			frappe.throw(_("Preview failed: the template produced no output."))
		output = paths[0]
		if mode == "HTML/CSS":
			page = schema.get("page") or {}
			pdf_options = {}
			if page.get("size"):
				pdf_options["page-size"] = page["size"]
			if page.get("orientation"):
				pdf_options["orientation"] = str(page["orientation"]).capitalize()
			with open(output, "r", encoding="utf-8") as handle:
				content = get_pdf(handle.read(), options=pdf_options or None)
			kind, extension = "pdf", "pdf"
		else:
			pdf_path = _xlsx_to_pdf(output, tmp)
			if pdf_path:
				output, kind, extension = pdf_path, "pdf", "pdf"
			else:
				kind, extension = "xlsx", "xlsx"
			with open(output, "rb") as handle:
				content = handle.read()
	file_doc = frappe.get_doc({
		"doctype": "File",
		"file_name": f"preview-{frappe.scrub(category or 'template')}-dataset-a.{extension}",
		"is_private": 1,
		"content": content,
		"attached_to_doctype": template_doctype or None,
		"attached_to_name": template or None,
	})
	file_doc.insert()
	return {"file_url": file_doc.file_url, "kind": kind, "warnings": preview_warnings}


def _xlsx_to_pdf(xlsx_path: str, out_dir: str) -> str | None:
	"""Best-effort LibreOffice conversion, the exporter the tunisian_univer
	engine already relies on; None keeps the xlsx as the preview."""
	binary = shutil.which("soffice") or shutil.which("libreoffice")
	if not binary and os.path.isfile("/usr/lib/libreoffice/program/soffice"):
		binary = "/usr/lib/libreoffice/program/soffice"
	if not binary:
		return None
	try:
		subprocess.run(
			[binary, "--headless", "--convert-to", "pdf:calc_pdf_Export", "--outdir", out_dir, xlsx_path],
			capture_output=True,
			timeout=90,
			check=False,
		)
	except Exception:  # noqa: BLE001 — conversion is best effort
		return None
	pdf_path = os.path.splitext(xlsx_path)[0] + ".pdf"
	return pdf_path if os.path.isfile(pdf_path) else None

# ── Unified Facturation Print Format Studio API ──────────────────────────────

PRINT_FORMAT_SECTIONS: dict[str, dict] = {
	"Payable": {
		"doctype": "Payable Print Format",
		"category_options": ("Facture Achat", "RS Achat", "Releve Achat"),
		"single_layout": False,
		"owner_fields": ("supplier",),
	},
	"Receivable": {
		"doctype": "Receivable Print Format",
		"category_options": ("Facture Vente", "RS Vente", "Releve Vente"),
		"single_layout": True,
		"owner_fields": ("client",),
	},
	"Treasury": {
		"doctype": "Treasury Print Format",
		"category_options": ("Releve Bancaire", "Remise de Cheque", "Versement Espece"),
		"single_layout": False,
		"owner_fields": ("bank", "beneficiary"),
	},
	"Declaration": {
		"doctype": "Declaration Print Format",
		"category_options": ("Mensuelle",),
		"single_layout": True,
		"owner_fields": ("month",),
	},
	"Reports": {
		"doctype": "Reports Print Format",
		"category_options": ("Ledger",),
		"single_layout": False,
		"owner_fields": ("ledger_type",),
	},
}

_SECTION_BY_DOCTYPE = {cfg["doctype"]: sec for sec, cfg in PRINT_FORMAT_SECTIONS.items()}


def _owner_label(doc: dict, owner_fields: tuple[str, ...]) -> str:
	if doc.get("is_default"):
		return _("Default")
	parts = [str(doc.get(f)) for f in owner_fields if doc.get(f)]
	return " · ".join(parts)


@frappe.whitelist()
def get_print_format_metadata() -> dict:
	"""Return section -> doctype metadata driving the unified Print Formats UI."""
	sections = []
	for section, cfg in PRINT_FORMAT_SECTIONS.items():
		sections.append(
			{
				"section": section,
				"doctype": cfg["doctype"],
				"category_options": list(cfg["category_options"]),
				"single_layout": bool(cfg["single_layout"]),
				"owner_fields": list(cfg["owner_fields"]),
			}
		)
	return {"sections": sections, "editor_modes": ["HTML/CSS", "Python"]}


@frappe.whitelist()
def list_print_formats(
	section: str = "",
	editor_mode: str = "",
	status: str = "",
	search: str = "",
) -> dict:
	"""List all Print Formats across Payable, Receivable, Treasury, Declaration, Reports."""
	rows: list[dict] = []
	q = (search or "").strip().lower()

	for sec, cfg in PRINT_FORMAT_SECTIONS.items():
		if section and sec != section:
			continue
		dt = cfg["doctype"]
		if not frappe.db.exists("DocType", dt):
			continue
		if not frappe.has_permission(dt, "read"):
			continue
		meta = frappe.get_meta(dt)
		fields = ["name", "category", "editor_mode", "modified"]
		for opt_f in (
			"template_title",
			"layout_id",
			"status",
			"validation_status",
			"is_default",
			*cfg["owner_fields"],
		):
			if meta.has_field(opt_f):
				fields.append(opt_f)

		filters: dict = {}
		if editor_mode:
			filters["editor_mode"] = editor_mode
		if status and meta.has_field("status"):
			filters["status"] = status

		docs = frappe.get_all(dt, filters=filters, fields=fields, order_by="modified desc")
		for d in docs:
			title = d.get("template_title") or d.get("name")
			owner = _owner_label(d, cfg["owner_fields"])
			if q:
				haystack = f"{title} {d.get('name')} {sec} {d.get('category') or ''} {owner} {d.get('editor_mode') or ''}".lower()
				if q not in haystack:
					continue
			rows.append(
				{
					"name": d.get("name"),
					"doctype": dt,
					"section": sec,
					"category": d.get("category") or "",
					"template_title": title,
					"layout_id": d.get("layout_id") or "default",
					"editor_mode": d.get("editor_mode") or "HTML/CSS",
					"status": d.get("status") or "Draft",
					"validation_status": d.get("validation_status") or "Not Validated",
					"owner_label": owner,
					"is_default": int(d.get("is_default") or 0),
					"modified": str(d.get("modified") or ""),
				}
			)

	rows.sort(key=lambda r: r.get("modified") or "", reverse=True)
	return {"rows": rows, "total": len(rows)}


@frappe.whitelist()
def get_print_format(doctype: str, name: str) -> dict:
	"""Fetch full editor record for a Print Format."""
	if doctype not in PRINT_FORMAT_DOCTYPES:
		frappe.throw(_("{0} is not a Facturation Print Format doctype.").format(_(doctype)))
	if not frappe.has_permission(doctype, "read", name):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	doc = frappe.get_doc(doctype, name)
	sec = _SECTION_BY_DOCTYPE.get(doctype, "")
	cfg = PRINT_FORMAT_SECTIONS.get(sec, {})
	return {
		"name": doc.name,
		"doctype": doctype,
		"section": sec,
		"category": doc.get("category") or "",
		"template_title": doc.get("template_title") or "",
		"layout_id": doc.get("layout_id") or "default",
		"editor_mode": doc.get("editor_mode") or "HTML/CSS",
		"status": doc.get("status") or "Draft",
		"is_default": int(doc.get("is_default") or 0),
		"supplier": doc.get("supplier") or "",
		"client": doc.get("client") or "",
		"bank": doc.get("bank") or "",
		"beneficiary": doc.get("beneficiary") or "",
		"month": doc.get("month") or "",
		"ledger_type": doc.get("ledger_type") or "",
		"logo": doc.get("logo") or "",
		"html_code": doc.get("html_code") or "",
		"css_code": doc.get("css_code") or "",
		"python_code": doc.get("python_code") or "",
		"validation_status": doc.get("validation_status") or "Not Validated",
		"validation_log": doc.get("validation_log") or "",
		"extraction_schema": doc.get("extraction_schema") or "",
		"validated_hash": doc.get("validated_hash") or "",
		"validated_on": str(doc.get("validated_on") or ""),
		"single_layout": bool(cfg.get("single_layout")),
		"modified": str(doc.get("modified") or ""),
	}


@frappe.whitelist(methods=["POST"])
def save_print_format(payload: str | dict) -> dict:
	"""Create or update a Print Format in the target section doctype."""
	frappe.only_for("System Manager")
	data = json.loads(payload) if isinstance(payload, str) else (payload or {})
	dt = data.get("doctype") or ""
	if dt not in PRINT_FORMAT_DOCTYPES:
		sec = data.get("section") or ""
		if sec in PRINT_FORMAT_SECTIONS:
			dt = PRINT_FORMAT_SECTIONS[sec]["doctype"]
		else:
			frappe.throw(_("Invalid Print Format section or doctype."))

	name = (data.get("name") or "").strip()
	if name and frappe.db.exists(dt, name):
		doc = frappe.get_doc(dt, name)
	else:
		doc = frappe.new_doc(dt)

	editable_fields = (
		"category",
		"template_title",
		"layout_id",
		"editor_mode",
		"status",
		"is_default",
		"supplier",
		"client",
		"bank",
		"beneficiary",
		"month",
		"ledger_type",
		"logo",
		"html_code",
		"css_code",
		"python_code",
	)
	for field in editable_fields:
		if field in data and doc.meta.has_field(field):
			doc.set(field, data[field])

	if doc.is_new():
		doc.insert()
	else:
		doc.save()
	return get_print_format(dt, doc.name)


@frappe.whitelist(methods=["POST"])
def delete_print_format(doctype: str, name: str) -> dict:
	"""Delete a Facturation Print Format."""
	frappe.only_for("System Manager")
	if doctype not in PRINT_FORMAT_DOCTYPES:
		frappe.throw(_("{0} is not a Facturation Print Format doctype.").format(_(doctype)))
	frappe.delete_doc(doctype, name)
	return {"ok": True, "deleted": name}

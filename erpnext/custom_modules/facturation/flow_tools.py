# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Code-backed Frappe Flow tools for the Facturation workspace.

Each Facturation DocType has a default Imported Flow Tool registered via the
`flow_tools` hook in `erpnext/hooks.py` and synced automatically on migrate by
`frappe.flow.lib.agent.sync_tools`.

Authentication, provider selection, model configuration, and run history stay
inside Frappe Flow (Flow Provider / Flow Model / Flow Agent / Flow Trigger).
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

import frappe
from frappe import _
from frappe.flow.lib.tool import ToolContext, tool

from erpnext.custom_modules.facturation.facturation_base import JOURNAL_BY_DOCTYPE
from erpnext.custom_modules.organization.context import require_context, validate_source_context

LAYOUT_FIELDTYPES = frozenset({"Section Break", "Column Break", "Tab Break", "HTML", "Heading"})

PROTECTED_FIELDS = frozenset(
	{
		"name",
		"owner",
		"creation",
		"modified",
		"modified_by",
		"docstatus",
		"idx",
		"mvt",
		"journal",
		"entreprise",
		"exercice",
		"attachment",
		"file_name",
		"transfer_date",
		"sent_by",
		"entry",
		"entry_doctype",
		"entry_status",
		"source_file",
		"source_sheet",
		"sheet_file",
	}
)

TOTAL_SUMMARY_FIELDS = (
	"total_brut_ht",
	"total_net_ht",
	"total_tva",
	"total_ttc",
	"total_ht",
	"total_retenue",
	"total_servi",
	"total_debit",
	"total_credit",
	"closing_balance",
	"balance_diff",
	"check_count",
	"sum_amount",
	"total_amount",
	"diff_amount",
	"gross_amount",
	"net_amount",
	"amount",
	"declared_total",
	"control_status",
	"check_status",
)

OCR_STATUS_VALUES = ("Non traite", "En cours", "Termine", "Echec")


def _assert_facturation_doctype(doctype: str) -> None:
	if doctype not in JOURNAL_BY_DOCTYPE:
		frappe.throw(_("{0} is not a Facturation document").format(doctype))


def _serialize_json_field(value: Any) -> str:
	if isinstance(value, str):
		return value
	return json.dumps(value, ensure_ascii=False, default=str)


def _allowed_scalar_fields(meta: Any) -> set[str]:
	return {
		df.fieldname
		for df in meta.fields
		if df.fieldtype not in LAYOUT_FIELDTYPES
		and df.fieldtype != "Table"
		and df.fieldname not in PROTECTED_FIELDS
	}


def _table_fields(meta: Any) -> dict[str, str]:
	return {df.fieldname: df.options for df in meta.fields if df.fieldtype == "Table" and df.options}


def _allowed_child_fields(child_doctype: str) -> set[str]:
	child_meta = frappe.get_meta(child_doctype)
	return {
		df.fieldname
		for df in child_meta.fields
		if df.fieldtype not in LAYOUT_FIELDTYPES
		and df.fieldname not in {"name", "owner", "creation", "modified", "modified_by", "parent", "parentfield", "parenttype", "idx", "docstatus"}
	}


def _save_facturation_document(
	doctype: str,
	name: str,
	data: dict[str, Any],
	*,
	ocr_confidence: float | None = None,
	ocr_raw_json: str | dict[str, Any] | None = None,
	ocr_boxes_json: str | list[Any] | dict[str, Any] | None = None,
) -> dict[str, Any]:
	"""Validate permissions & accounting context, apply extracted header and
	child-table fields, set OCR metadata, and save through the DocType controller."""
	_assert_facturation_doctype(doctype)
	if not isinstance(data, dict):
		frappe.throw(_("data must be a JSON object."))

	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")

	context = require_context()
	validate_source_context(doctype, name, context)

	allowed_scalars = _allowed_scalar_fields(doc.meta)
	tables = _table_fields(doc.meta)

	updated_fields: list[str] = []
	child_counts: dict[str, int] = {}

	for key, value in data.items():
		if key in tables:
			if not isinstance(value, list):
				continue
			allowed_child = _allowed_child_fields(tables[key])
			doc.set(key, [])
			for row in value:
				if not isinstance(row, dict):
					continue
				clean_row = {k: v for k, v in row.items() if k in allowed_child}
				if clean_row:
					doc.append(key, clean_row)
			child_counts[key] = len(doc.get(key) or [])
			continue

		if key in allowed_scalars and key not in {"ocr_status", "ocr_confidence", "ocr_raw_json", "ocr_boxes_json"}:
			doc.set(key, value)
			updated_fields.append(key)

	if doc.meta.has_field("ocr_status"):
		doc.ocr_status = "Termine"
	if ocr_confidence is not None and doc.meta.has_field("ocr_confidence"):
		doc.ocr_confidence = float(ocr_confidence)
	if doc.meta.has_field("ocr_raw_json"):
		doc.ocr_raw_json = _serialize_json_field(ocr_raw_json if ocr_raw_json is not None else data)
	if ocr_boxes_json is not None and doc.meta.has_field("ocr_boxes_json"):
		doc.ocr_boxes_json = _serialize_json_field(ocr_boxes_json)

	doc.save()

	summary_totals = {
		field: doc.get(field) for field in TOTAL_SUMMARY_FIELDS if doc.meta.has_field(field) and doc.get(field) is not None
	}
	return {
		"doctype": doc.doctype,
		"name": doc.name,
		"status": doc.get("status"),
		"ocr_status": doc.get("ocr_status"),
		"updated_fields": sorted(updated_fields),
		"child_counts": child_counts,
		"totals": summary_totals,
	}


@tool(requires_confirmation=False)
def get_facturation_prompt(
	doctype: Annotated[str, "Facturation DocType name (e.g. 'Facture Achat', 'Remise de Cheque')."],
	*,
	ctx: ToolContext,
) -> dict[str, Any]:
	"""Return the extraction prompt, canonical contract reference, and optional
	reference image for a Facturation DocType."""
	_assert_facturation_doctype(doctype)
	frappe.has_permission(doctype, "read", throw=True)

	from erpnext.custom_modules.facturation.template_validators.registry import get_validator

	validator = get_validator(doctype)
	row = None
	if frappe.db.exists("DocType", "Template Prompt"):
		row = frappe.db.get_value(
			"Template Prompt",
			{"document_type": doctype},
			["name", "enabled", "prompt", "reference_image"],
			as_dict=True,
		)
	if row and not row.enabled:
		frappe.throw(_("Template Prompt for {0} is disabled in Axeane Settings.").format(_(doctype)))

	if row and (row.prompt or "").strip():
		content = row.prompt.strip()
		if validator and "# Contract reference" not in content:
			content = f"{content}\n\n{validator.describe_contract()}"
	elif validator:
		content = validator.build_default_prompt()
	else:
		content = ""

	meta = frappe.get_meta(doctype)
	return {
		"doctype": doctype,
		"prompt": content,
		"reference_image": (row.reference_image or "") if row else "",
		"fields": sorted(_allowed_scalar_fields(meta)),
		"tables": {
			field: sorted(_allowed_child_fields(child_dt)) for field, child_dt in _table_fields(meta).items()
		},
	}


@tool(requires_confirmation=True)
def mark_facturation_ocr_status(
	doctype: Annotated[str, "Facturation DocType name."],
	name: Annotated[str, "Document name (MVT)."],
	ocr_status: Annotated[Literal["Non traite", "En cours", "Termine", "Echec"], "New OCR status."],
	note: Annotated[str, "Optional error or diagnostic note stored in ocr_raw_json on failure."] = "",
	*,
	ctx: ToolContext,
) -> dict[str, Any]:
	"""Update the OCR processing status of a Facturation document."""
	_assert_facturation_doctype(doctype)
	if ocr_status not in OCR_STATUS_VALUES:
		frappe.throw(_("Invalid ocr_status: {0}").format(ocr_status))

	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")

	context = require_context()
	validate_source_context(doctype, name, context)

	if doc.meta.has_field("ocr_status"):
		doc.ocr_status = ocr_status
	if note and ocr_status == "Echec" and doc.meta.has_field("ocr_raw_json"):
		doc.ocr_raw_json = _serialize_json_field({"error": note})
	doc.save()

	return {"doctype": doc.doctype, "name": doc.name, "ocr_status": doc.get("ocr_status")}


def _make_save_tool(doctype: str, slug: str, description: str):
	"""Build a dedicated module-level @tool function for one Facturation DocType."""

	def _fn(
		name: Annotated[str, "Existing Facturation document name (MVT)."],
		data: Annotated[dict[str, Any], "Extracted header fields and child table rows for this document."],
		ocr_confidence: Annotated[float | None, "Optional extraction confidence score (0-100 or 0-1)."] = None,
		ocr_raw_json: Annotated[str | None, "Optional raw JSON string returned by the VLM."] = None,
		ocr_boxes_json: Annotated[str | None, "Optional OCR bounding-box JSON string."] = None,
		*,
		ctx: ToolContext,
	) -> dict[str, Any]:
		return _save_facturation_document(
			doctype,
			name,
			data,
			ocr_confidence=ocr_confidence,
			ocr_raw_json=ocr_raw_json,
			ocr_boxes_json=ocr_boxes_json,
		)

	_fn.__name__ = slug
	_fn.__qualname__ = slug
	_fn.__module__ = __name__
	_fn.__doc__ = description
	return tool(name=slug, description=description, requires_confirmation=True)(_fn)


save_facture_achat = _make_save_tool(
	"Facture Achat",
	"save_facture_achat",
	"Save VLM-extracted header fields, items, and taxes onto an existing Facture Achat and recompute Tunisian totals.",
)
save_facture_vente = _make_save_tool(
	"Facture Vente",
	"save_facture_vente",
	"Save VLM-extracted header fields, items, and taxes onto an existing Facture Vente and recompute Tunisian totals.",
)
save_rs_achat = _make_save_tool(
	"RS Achat",
	"save_rs_achat",
	"Save VLM-extracted TEJ withholding certificate header and lines onto an existing RS Achat and recompute totals.",
)
save_rs_vente = _make_save_tool(
	"RS Vente",
	"save_rs_vente",
	"Save VLM-extracted TEJ withholding certificate header and lines onto an existing RS Vente and recompute totals.",
)
save_releve_achat = _make_save_tool(
	"Releve Achat",
	"save_releve_achat",
	"Save VLM-extracted purchase statement header and lines onto an existing Releve Achat and recompute totals.",
)
save_releve_vente = _make_save_tool(
	"Releve Vente",
	"save_releve_vente",
	"Save VLM-extracted sales statement header fields onto an existing Releve Vente.",
)
save_releve_bancaire = _make_save_tool(
	"Releve Bancaire",
	"save_releve_bancaire",
	"Save VLM-extracted bank statement header and movement lines onto an existing Releve Bancaire and recompute balance controls.",
)
save_remise_de_cheque = _make_save_tool(
	"Remise de Cheque",
	"save_remise_de_cheque",
	"Save VLM-extracted cheque deposit slip header and cheque lines onto an existing Remise de Cheque and recompute controls.",
)
save_lettre_de_change = _make_save_tool(
	"Lettre de Change",
	"save_lettre_de_change",
	"Save VLM-extracted bill of exchange (LCN) fields onto an existing Lettre de Change and compute maturity days.",
)
save_versement_espece = _make_save_tool(
	"Versement Espece",
	"save_versement_espece",
	"Save VLM-extracted cash deposit slip fields onto an existing Versement Espece and recompute control checks.",
)
save_mensuelle = _make_save_tool(
	"Mensuelle",
	"save_mensuelle",
	"Save extracted monthly declaration fields, lignes, and controles onto an existing Mensuelle document.",
)

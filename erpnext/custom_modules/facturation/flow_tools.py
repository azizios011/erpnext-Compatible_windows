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


def _flatten_extracted_payload(raw: dict[str, Any]) -> dict[str, Any]:
	"""Flatten nested JSON dictionaries (e.g. {"header": {...}, "items": [...], "taxes": [...]})
	and normalize common LLM / OCR extraction alias keys into canonical Facturation fields."""
	out: dict[str, Any] = {}
	for k, v in raw.items():
		if k in ("header", "document", "metadata", "fields", "root", "facture") and isinstance(v, dict):
			out.update(_flatten_extracted_payload(v))
		else:
			out[k] = v

	field_aliases = {
		"invoice_number": "reference_number",
		"numero_facture": "reference_number",
		"ref_facture": "reference_number",
		"supplier_name": "supplier_name_ocr",
		"fournisseur": "supplier_name_ocr",
		"raison_sociale_fournisseur": "supplier_name_ocr",
		"supplier_tax_id": "supplier_mf",
		"matricule_fiscal_fournisseur": "supplier_mf",
		"mf_fournisseur": "supplier_mf",
		"client_tax_id": "client_mf",
		"matricule_fiscal_client": "client_mf",
		"numero_bordereau": "reference_number",
		"num_bordereau": "reference_number",
		"num_cheque": "reference_number",
		"line_items": "items",
		"lignes": "items",
		"articles": "items",
		"lignes_articles": "items",
		"tax_lines": "taxes",
		"lignes_taxes": "taxes",
		"lignes_tva": "taxes",
		"timbre": "timbre_fiscal",
		"droit_timbre": "timbre_fiscal",
	}
	for alias, canonical in field_aliases.items():
		if alias in out and canonical not in out:
			out[canonical] = out.pop(alias)

	# Normalize items child table rows
	if "items" in out and isinstance(out["items"], list):
		clean_items = []
		item_aliases = {
			"code": "ref", "reference": "ref", "article": "designation", "description": "designation",
			"quantite": "qty", "quantity": "qty", "prix_unitaire": "pu_brut", "unit_price": "pu_brut",
			"pu": "pu_brut", "remise": "rem_pct", "discount": "rem_pct", "rem": "rem_pct",
			"tva": "tva_pct", "taux_tva": "tva_pct", "dc": "dc_pct", "fodec": "dc_pct",
		}
		for row in out["items"]:
			if not isinstance(row, dict):
				continue
			r = dict(row)
			for a, c in item_aliases.items():
				if a in r and c not in r:
					r[c] = r.pop(a)
			clean_items.append(r)
		out["items"] = clean_items

	# Normalize taxes child table rows
	if "taxes" in out and isinstance(out["taxes"], list):
		clean_taxes = []
		tax_aliases = {
			"taux": "rate", "tva_rate": "rate", "base": "base_amount", "tva_base": "base_amount",
			"montant": "tax_amount", "tva_amount": "tax_amount", "montant_tva": "tax_amount",
		}
		for row in out["taxes"]:
			if not isinstance(row, dict):
				continue
			r = dict(row)
			for a, c in tax_aliases.items():
				if a in r and c not in r:
					r[c] = r.pop(a)
			clean_taxes.append(r)
		out["taxes"] = clean_taxes

	return out


def _ensure_linked_tiers(doc, data: dict[str, Any]) -> None:
	"""Automatically resolve or create the mandatory Link document (Supplier, Customer, or Bank Account)
	so mandatory Frappe validation does not abort the extraction save."""
	if doc.meta.has_field("supplier") and not doc.get("supplier"):
		s_name = data.get("supplier") or data.get("supplier_name_ocr") or "Fournisseur Divers"
		tax_id = data.get("supplier_mf") or ""
		sup = None
		if tax_id:
			sup = frappe.db.get_value("Supplier", {"tax_id": tax_id}, "name")
		if not sup and s_name:
			sup = frappe.db.get_value("Supplier", {"supplier_name": s_name}, "name") or frappe.db.get_value("Supplier", s_name, "name")
		if not sup:
			try:
				s_doc = frappe.get_doc({
					"doctype": "Supplier",
					"supplier_name": s_name[:140],
					"supplier_group": "All Supplier Groups",
					"supplier_type": "Company",
					"tax_id": tax_id[:50] if tax_id else None,
				}).insert(ignore_permissions=True, ignore_mandatory=True)
				sup = s_doc.name
			except Exception:
				sup = frappe.db.get_value("Supplier", pluck="name")
		if sup:
			doc.supplier = sup

	if doc.meta.has_field("customer") and not doc.get("customer"):
		c_name = data.get("customer") or data.get("client_name") or "Client Divers"
		tax_id = data.get("client_mf") or ""
		cust = None
		if tax_id:
			cust = frappe.db.get_value("Customer", {"tax_id": tax_id}, "name")
		if not cust and c_name:
			cust = frappe.db.get_value("Customer", {"customer_name": c_name}, "name") or frappe.db.get_value("Customer", c_name, "name")
		if not cust:
			try:
				c_doc = frappe.get_doc({
					"doctype": "Customer",
					"customer_name": c_name[:140],
					"customer_group": "All Customer Groups",
					"customer_type": "Company",
					"tax_id": tax_id[:50] if tax_id else None,
				}).insert(ignore_permissions=True, ignore_mandatory=True)
				cust = c_doc.name
			except Exception:
				cust = frappe.db.get_value("Customer", pluck="name")
		if cust:
			doc.customer = cust

	if doc.meta.has_field("bank_account") and not doc.get("bank_account"):
		ba = frappe.db.get_value("Bank Account", pluck="name")
		if ba:
			doc.bank_account = ba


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
	if isinstance(data, str):
		try:
			data = json.loads(data)
		except Exception:
			frappe.throw(_("data must be a JSON object."))
	if not isinstance(data, dict):
		frappe.throw(_("data must be a JSON object."))

	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")

	try:
		context = require_context()
		validate_source_context(doctype, name, context)
	except Exception:
		# Background Flow worker calls may not carry the user's desk context default;
		# fall back to the document's own saved entreprise/exercice.
		from erpnext.custom_modules.organization.context import ENTREPRISE_DEFAULT, EXERCICE_DEFAULT
		if doc.get("entreprise"):
			frappe.defaults.set_user_default(ENTREPRISE_DEFAULT, doc.get("entreprise"))
		if doc.get("exercice"):
			frappe.defaults.set_user_default(EXERCICE_DEFAULT, doc.get("exercice"))

	flat_data = _flatten_extracted_payload(data)
	_ensure_linked_tiers(doc, flat_data)

	allowed_scalars = _allowed_scalar_fields(doc.meta)
	tables = _table_fields(doc.meta)

	updated_fields: list[str] = []
	child_counts: dict[str, int] = {}

	for key, value in flat_data.items():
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

	doc.save(ignore_mandatory=True)
	frappe.db.commit()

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
		data: Annotated[dict[str, Any] | str, "Extracted header fields and child table rows for this document (JSON object)."],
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


save_ledger = _make_save_tool(
	"Ledger",
	"save_ledger",
	"Save VLM-extracted Ledger header metadata (reference, ledger_type, totals) onto an existing Ledger document.",
)

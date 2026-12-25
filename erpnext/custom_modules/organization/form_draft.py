# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

"""Short-TTL Redis draft persistence and Link quick-create helpers for
Frappe UI island creation forms (reusable across custom modules).

Drafts live ONLY in Redis (`frappe.cache`) with automatic TTL expiry:
  - zero DB table bloat
  - strictly scoped per user + doctype + context_key
  - hard size guard so Redis RAM stays lean
  - cleared automatically on successful insert or manual reset
"""

import json

import frappe
from frappe import _

DRAFT_TTL_SECONDS = 30 * 60  # 30 minutes
MAX_DRAFT_BYTES = 128 * 1024  # 128 KB safety cap

# Concise curated schemas for common Link doctypes (fast UX, clean labels).
CURATED_QUICK_CREATE_FIELDS = {
	"Activite": [
		{"fieldname": "code", "label": "Code", "fieldtype": "Data", "reqd": 1},
		{"fieldname": "libelle", "label": "Libellé", "fieldtype": "Data", "reqd": 1},
	],
	"Forme Juridique": [
		{"fieldname": "forme_juridique_name", "label": "Forme Juridique", "fieldtype": "Data", "reqd": 1},
		{"fieldname": "code", "label": "Code", "fieldtype": "Data", "reqd": 0},
	],
	"Convention Collective": [
		{"fieldname": "code", "label": "Code", "fieldtype": "Data", "reqd": 1},
		{"fieldname": "libelle", "label": "Libellé", "fieldtype": "Data", "reqd": 1},
		{"fieldname": "nombre_jours", "label": "Nombre de jours", "fieldtype": "Float", "reqd": 1, "default": 26},
		{"fieldname": "nombre_heures", "label": "Nombre d'heures", "fieldtype": "Float", "reqd": 1, "default": 173.33},
		{"fieldname": "droit_conge", "label": "Droit au congé", "fieldtype": "Float", "reqd": 1, "default": 1.5},
	],
	"Country": [
		{"fieldname": "country_name", "label": "Country Name", "fieldtype": "Data", "reqd": 1},
		{"fieldname": "code", "label": "Code (ISO 2)", "fieldtype": "Data", "reqd": 1},
	],
	"Currency": [
		{"fieldname": "currency_name", "label": "Currency Name", "fieldtype": "Data", "reqd": 1},
		{"fieldname": "symbol", "label": "Symbol", "fieldtype": "Data", "reqd": 0},
	],
}

SUPPORTED_QUICK_FIELD_TYPES = ("Data", "Small Text", "Int", "Float", "Currency", "Percent", "Select", "Check", "Date")


def _draft_key(doctype: str, context_key: str = "new") -> str:
	user = frappe.session.user
	safe_dt = frappe.scrub(str(doctype or "unknown"))
	safe_ctx = frappe.scrub(str(context_key or "new"))
	return f"axeane:form_draft:{user}:{safe_dt}:{safe_ctx}"


@frappe.whitelist(methods=["POST"])
def save_draft(doctype: str, data, context_key: str = "new") -> dict:
	"""Store a temporary form draft in Redis with automatic TTL expiry."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Login required"), frappe.PermissionError)

	raw = json.dumps(data, ensure_ascii=False) if not isinstance(data, str) else data
	if len(raw.encode("utf-8")) > MAX_DRAFT_BYTES:
		return {"saved": False, "reason": "too_large"}

	parsed = json.loads(raw)
	if not isinstance(parsed, dict):
		frappe.throw(_("Invalid draft payload."))

	key = _draft_key(doctype, context_key)
	envelope = {
		"data": parsed,
		"saved_at": frappe.utils.now(),
		"ttl": DRAFT_TTL_SECONDS,
	}
	frappe.cache.set_value(key, json.dumps(envelope, ensure_ascii=False), expires_in_sec=DRAFT_TTL_SECONDS)
	return {"saved": True, "saved_at": envelope["saved_at"], "ttl": DRAFT_TTL_SECONDS}


@frappe.whitelist()
def get_draft(doctype: str, context_key: str = "new") -> dict | None:
	"""Fetch the current user's temporary form draft from Redis (or None if expired)."""
	if frappe.session.user == "Guest":
		return None
	raw = frappe.cache.get_value(_draft_key(doctype, context_key))
	if not raw:
		return None
	try:
		envelope = json.loads(raw) if isinstance(raw, str) else raw
		if isinstance(envelope, dict) and isinstance(envelope.get("data"), dict):
			return envelope
	except ValueError:
		return None
	return None


@frappe.whitelist(methods=["POST"])
def clear_draft(doctype: str, context_key: str = "new") -> dict:
	"""Delete the current user's form draft from Redis."""
	if frappe.session.user == "Guest":
		return {"cleared": False}
	frappe.cache.delete_value(_draft_key(doctype, context_key))
	return {"cleared": True}


@frappe.whitelist()
def get_quick_create_fields(doctype: str) -> dict:
	"""Return minimal required/key fields to quick-create a linked DocType in a modal."""
	if not frappe.db.exists("DocType", doctype):
		frappe.throw(_("DocType introuvable: {0}").format(doctype))
	if not frappe.has_permission(doctype, "create"):
		return {"doctype": doctype, "can_create": False, "fields": []}

	if doctype in CURATED_QUICK_CREATE_FIELDS:
		fields = [dict(f, label=_(f["label"])) for f in CURATED_QUICK_CREATE_FIELDS[doctype]]
		return {"doctype": doctype, "title": _(doctype), "can_create": True, "fields": fields}

	meta = frappe.get_meta(doctype)
	fields = []
	for df in meta.fields:
		if df.fieldtype not in SUPPORTED_QUICK_FIELD_TYPES or df.hidden or df.read_only:
			continue
		if df.reqd or (df.in_list_view and len(fields) < 4):
			fields.append(
				{
					"fieldname": df.fieldname,
					"label": _(df.label or df.fieldname),
					"fieldtype": df.fieldtype,
					"reqd": int(df.reqd or 0),
					"options": df.options or "",
					"default": df.default or "",
				}
			)
	if not fields and meta.title_field:
		df = meta.get_field(meta.title_field)
		if df:
			fields.append(
				{
					"fieldname": df.fieldname,
					"label": _(df.label or df.fieldname),
					"fieldtype": df.fieldtype,
					"reqd": 1,
					"options": df.options or "",
					"default": "",
				}
			)
	return {"doctype": doctype, "title": _(doctype), "can_create": True, "fields": fields}

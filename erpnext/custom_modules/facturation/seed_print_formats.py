# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

"""Seed the shipped Jinja HTML templates into the Facturation Print Format
doctypes so admins can inspect, edit, validate, and preview them directly inside
each section:
  - templates/declaration_mensuelle.html -> Declaration Print Format (Mensuelle)
  - templates/rs_certificate.html        -> Payable Print Format (RS Achat)
  - templates/grand_livre.html           -> Reports Print Format (Ledger)
"""

import os
import re

import frappe

_STYLE_RE = re.compile(r"<style[^>]*>(.*?)</style>", re.DOTALL | re.IGNORECASE)
_BODY_RE = re.compile(r"<body[^>]*>(.*?)</body>", re.DOTALL | re.IGNORECASE)

DEFAULT_PRINT_FORMATS = (
	{
		"doctype": "Declaration Print Format",
		"category": "Mensuelle",
		"template_title": "Official Declaration Mensuelle",
		"template_file": "declaration_mensuelle.html",
	},
	{
		"doctype": "Payable Print Format",
		"category": "RS Achat",
		"template_title": "Official RS Achat (TEJ)",
		"template_file": "rs_certificate.html",
	},
	{
		"doctype": "Reports Print Format",
		"category": "Ledger",
		"template_title": "Official Grand Livre",
		"template_file": "grand_livre.html",
	},
)


def _split_html_css(source: str) -> tuple[str, str]:
	css_match = _STYLE_RE.search(source)
	body_match = _BODY_RE.search(source)
	css_code = css_match.group(1).strip() if css_match else ""
	html_code = body_match.group(1).strip() if body_match else source.strip()
	return html_code, css_code


def _load_template_parts(filename: str) -> tuple[str, str]:
	path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", filename)
	if not os.path.exists(path):
		return "", ""
	with open(path, encoding="utf-8") as fh:
		return _split_html_css(fh.read())


def seed_default_print_formats() -> None:
	"""Idempotently seed official HTML/CSS templates into each section's Print Format.

	If a default record already exists with non-empty HTML code, leave it alone
	so user edits made in the template editor are never overwritten on migrate.
	"""
	for spec in DEFAULT_PRINT_FORMATS:
		dt = spec["doctype"]
		if not frappe.db.exists("DocType", dt):
			continue
		if not frappe.get_meta(dt).has_field("is_default"):
			continue

		html_code, css_code = _load_template_parts(spec["template_file"])
		if not html_code:
			continue

		existing = frappe.db.get_value(
			dt,
			{
				"category": spec["category"],
				"template_title": spec["template_title"],
			},
			["name", "html_code"],
			as_dict=True,
		)

		if existing:
			if not (existing.html_code or "").strip():
				doc = frappe.get_doc(dt, existing.name)
				doc.is_default = 1
				doc.editor_mode = "HTML/CSS"
				doc.html_code = html_code
				doc.css_code = css_code
				doc.save(ignore_permissions=True)
			continue

		doc = frappe.get_doc(
			{
				"doctype": dt,
				"category": spec["category"],
				"template_title": spec["template_title"],
				"is_default": 1,
				"editor_mode": "HTML/CSS",
				"html_code": html_code,
				"css_code": css_code,
			}
		)
		doc.insert(ignore_permissions=True)

# Copyright (c) 2027, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

"""Move any existing Declaration Print Format records with category='Ledger'
into the new Reports Print Format doctype, and refresh the Ledger Template Prompt
with the dual HTML/CSS (Reports Grand Livre) and Python (XLSX) prompts."""

import frappe


def execute() -> None:
	if frappe.db.exists("DocType", "Reports Print Format") and frappe.db.exists("DocType", "Declaration Print Format"):
		legacy = frappe.get_all(
			"Declaration Print Format",
			filters={"category": "Ledger"},
			fields=["name"],
		)
		for row in legacy:
			old = frappe.get_doc("Declaration Print Format", row.name)
			target_title = old.template_title or old.name
			if not frappe.db.exists(
				"Reports Print Format",
				{"category": "Ledger", "template_title": target_title},
			):
				new_doc = frappe.get_doc(
					{
						"doctype": "Reports Print Format",
						"category": "Ledger",
						"template_title": target_title,
						"layout_id": "default",
						"is_default": int(old.get("is_default") or 0),
						"logo": old.get("logo") or "",
						"editor_mode": old.get("editor_mode") or "HTML/CSS",
						"html_code": old.get("html_code") or "",
						"css_code": old.get("css_code") or "",
						"python_code": old.get("python_code") or "",
					}
				)
				new_doc.insert(ignore_permissions=True)
			frappe.delete_doc("Declaration Print Format", old.name, ignore_permissions=True)

	# Refresh Ledger Template Prompt (HTML/CSS + XLSX) directly via db.set_value so
	# Frappe's Markdown Editor sanitizer cannot truncate code tags or Jinja braces.
	if frappe.db.exists("DocType", "Template Prompt") and frappe.db.exists("Template Prompt", "Ledger"):
		from erpnext.custom_modules.facturation.template_validators.ledger import LedgerValidator

		validator = LedgerValidator()
		values = {"prompt": validator.build_html_prompt()}
		if frappe.get_meta("Template Prompt").has_field("xlsx_prompt"):
			values["xlsx_prompt"] = validator.build_xlsx_prompt()
		frappe.db.set_value("Template Prompt", "Ledger", values)

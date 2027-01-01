# Copyright (c) 2027, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Ledger upload document in Facturation -> Reports.

Supports uploading Grand Livre / Balance / Journal documents, validating them
against the current Ecriture Comptable ledger, and importing directly via
reports.ledger_import using Import Configuration ("Ledger" or "Grand Livre")."""

import json

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class Ledger(FacturationDocument):
	journal_code = "LG"

	def validate(self):
		super().validate()
		self.balance_diff = flt(flt(self.total_debit, 3) - flt(self.total_credit, 3), 3)


@frappe.whitelist(methods=["POST"])
def validate_against_current_ledger(name: str) -> dict:
	"""Validate the uploaded Ledger document against the current Ecriture Comptable."""
	from erpnext.custom_modules.reports.ledger_import import validate_against_existing_ledger

	doc = frappe.get_doc("Ledger", name)
	doc.check_permission("write")
	if not doc.attachment:
		frappe.throw(_("Attach a Ledger XLSX file first."))

	res = validate_against_existing_ledger(doc.attachment)
	doc.total_debit = flt(res.get("uploaded_debit") or 0, 3)
	doc.total_credit = flt(res.get("uploaded_credit") or 0, 3)
	doc.balance_diff = flt(doc.total_debit - doc.total_credit, 3)
	doc.import_status = "Validated" if res.get("matches_current") else "Mismatch"
	doc.validation_summary = json.dumps(res, indent=2, ensure_ascii=False, default=str)
	doc.save(ignore_mandatory=True)
	frappe.db.commit()
	return res


@frappe.whitelist(methods=["POST"])
def import_to_ledger(name: str, replace: int = 0, create_journals: int = 1) -> dict:
	"""Import the uploaded Ledger attachment into Ecriture Comptable."""
	from erpnext.custom_modules.reports.ledger_import import import_grand_livre

	doc = frappe.get_doc("Ledger", name)
	doc.check_permission("write")
	if not doc.attachment:
		frappe.throw(_("Attach a Ledger XLSX file first."))

	res = import_grand_livre(doc.attachment, replace=int(replace or 0), create_journals=int(create_journals or 1))
	doc.import_status = "Imported"
	doc.status = "Processed"
	doc.imported_batch = str(res.get("batch") or res.get("import_batch") or "")
	doc.validation_summary = json.dumps(res, indent=2, ensure_ascii=False, default=str)
	doc.save(ignore_mandatory=True)
	frappe.db.commit()
	return res

# Copyright (c) 2027, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Ledger validator: Tunisian Grand Livre / Balance / Journal document."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Ledger")
class LedgerValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Ledger"
	DEFAULT_PAGE = {"size": "A4", "orientation": "landscape"}
	CANONICAL = {
		"header": {
			"reference": {"label": "Reference", "type": "text"},
			"ledger_type": {"label": "Ledger Type", "type": "text"},
			"fiscal_year": {"label": "Fiscal Year", "type": "text", "required": True},
			"period_from": {"label": "Period From", "type": "date"},
			"period_to": {"label": "Period To", "type": "date"},
			"company_name": {"label": "Company Name", "type": "text"},
			"company_tax_id": {"label": "Company Tax ID", "type": "text"},
			"currency": {"label": "Currency", "type": "text"},
		},
		"lines": {
			"date": {"label": "Date", "type": "date", "required": True},
			"mvt": {"label": "Movement Number", "type": "text"},
			"account": {"label": "Account Number", "type": "text", "required": True},
			"label": {"label": "Description", "type": "text"},
			"journal": {"label": "Journal Code", "type": "text"},
			"piece": {"label": "Document Ref", "type": "text"},
			"debit": {"label": "Debit", "type": "money"},
			"credit": {"label": "Credit", "type": "money"},
			"balance": {"label": "Running Balance", "type": "money"},
		},
		"totals": {
			"opening_balance": {"label": "Opening Balance", "type": "money"},
			"total_debit": {"label": "Total Debit", "type": "money", "required": True},
			"total_credit": {"label": "Total Credit", "type": "money", "required": True},
			"closing_balance": {"label": "Closing Balance", "type": "money"},
		},
	}

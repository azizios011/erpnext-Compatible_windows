# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Releve Bancaire validator: Tunisian bank statement."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Releve Bancaire")
class ReleveBancaireValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Releve Bancaire"
	DEFAULT_PAGE = {"size": "A4", "orientation": "portrait"}
	CANONICAL = {
		"header": {
			"statement_number": {"label": "Statement Number", "type": "text"},
			"statement_date": {"label": "Statement Date", "type": "date"},
			"period_from": {"label": "Period From", "type": "date", "required": True},
			"period_to": {"label": "Period To", "type": "date", "required": True},
			"bank_name": {"label": "Bank Name", "type": "text"},
			"branch": {"label": "Branch", "type": "text"},
			"account_number": {"label": "Account Number", "type": "text"},
			"rib": {"label": "RIB", "type": "text", "required": True},
			"iban": {"label": "IBAN", "type": "text"},
			"currency": {"label": "Currency", "type": "text"},
			"account_holder": {"label": "Account Holder", "type": "text"},
			"company_address": {"label": "Company Address", "type": "text"},
		},
		"lines": {
			"operation_date": {"label": "Operation Date", "type": "date"},
			"value_date": {"label": "Value Date", "type": "date"},
			"reference": {"label": "Reference", "type": "text"},
			"designation": {"label": "Designation", "type": "text", "required": True},
			"debit": {"label": "Debit", "type": "money"},
			"credit": {"label": "Credit", "type": "money"},
			"balance": {"label": "Balance", "type": "money"},
		},
		"totals": {
			"opening_balance": {"label": "Opening Balance", "type": "money"},
			"total_debit": {"label": "Total Debit", "type": "money"},
			"total_credit": {"label": "Total Credit", "type": "money"},
			"closing_balance": {"label": "Closing Balance", "type": "money", "required": True},
		},
	}

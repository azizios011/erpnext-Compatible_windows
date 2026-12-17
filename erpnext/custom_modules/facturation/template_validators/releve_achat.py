# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Releve Achat validator: supplier purchase statement."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Releve Achat")
class ReleveAchatValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Releve Achat"
	DEFAULT_PAGE = {"size": "A4", "orientation": "portrait"}
	CANONICAL = {
		"header": {
			"statement_number": {"label": "Statement Number", "type": "text", "required": True},
			"statement_date": {"label": "Statement Date", "type": "date", "required": True},
			"period_from": {"label": "Period From", "type": "date"},
			"period_to": {"label": "Period To", "type": "date"},
			"currency": {"label": "Currency", "type": "text"},
			"company_name": {"label": "Company Name", "type": "text"},
			"company_tax_id": {"label": "Company Tax ID", "type": "text"},
			"supplier_name": {"label": "Supplier Name", "type": "text"},
			"supplier_code": {"label": "Supplier Code", "type": "text"},
			"supplier_tax_id": {"label": "Supplier Tax ID", "type": "text"},
			"supplier_address": {"label": "Supplier Address", "type": "text"},
		},
		"lines": {
			"date": {"label": "Date", "type": "date"},
			"reference": {"label": "Reference", "type": "text", "required": True},
			"operation": {"label": "Operation", "type": "text"},
			"amount_ht": {"label": "Amount HT", "type": "money"},
			"tva_rate": {"label": "TVA Rate", "type": "percent"},
			"tva_amount": {"label": "TVA Amount", "type": "money"},
			"amount_ttc": {"label": "Amount TTC", "type": "money"},
			"debit": {"label": "Debit", "type": "money"},
			"credit": {"label": "Credit", "type": "money"},
			"balance": {"label": "Balance", "type": "money"},
		},
		"totals": {
			"opening_balance": {"label": "Opening Balance", "type": "money"},
			"total_ht": {"label": "Total HT", "type": "money"},
			"total_tva": {"label": "Total TVA", "type": "money"},
			"total_ttc": {"label": "Total TTC", "type": "money"},
			"total_debit": {"label": "Total Debit", "type": "money"},
			"total_credit": {"label": "Total Credit", "type": "money"},
			"closing_balance": {"label": "Closing Balance", "type": "money", "required": True},
		},
	}

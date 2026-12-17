# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Versement Espece validator: bank cash deposit slip."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Versement Espece")
class VersementEspeceValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Versement Espece"
	DEFAULT_PAGE = {"size": "A4", "orientation": "landscape"}
	CANONICAL = {
		"header": {
			"bordereau_number": {"label": "Bordereau Number", "type": "text", "required": True},
			"operation_date": {"label": "Operation Date", "type": "date", "required": True},
			"bank_name": {"label": "Bank Name", "type": "text"},
			"branch": {"label": "Branch", "type": "text"},
			"caisse": {"label": "Caisse", "type": "text"},
			"teller": {"label": "Teller", "type": "text"},
			"depositor_name": {"label": "Depositor Name", "type": "text"},
			"id_document": {"label": "ID Document", "type": "text"},
			"account_holder": {"label": "Account Holder", "type": "text"},
			"account_number": {"label": "Account Number", "type": "text"},
			"rib": {"label": "RIB", "type": "text"},
			"opened_at": {"label": "Opened At", "type": "text"},
			"currency": {"label": "Currency", "type": "text"},
			"motif": {"label": "Motif", "type": "text"},
			"logo": {"label": "Bank Logo", "type": "text"},
		},
		"lines": {
			"denomination": {"label": "Denomination", "type": "text"},
			"qty_received": {"label": "Qty Received", "type": "number"},
			"qty_returned": {"label": "Qty Returned", "type": "number"},
			"amount": {"label": "Amount", "type": "money"},
		},
		"totals": {
			"total_received": {"label": "Total Received", "type": "money"},
			"total_returned": {"label": "Total Returned", "type": "money"},
			"total_amount": {"label": "Total Amount", "type": "money", "required": True},
			"amount_in_words": {"label": "Amount In Words", "type": "text"},
		},
	}

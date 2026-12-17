# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Remise de Cheque validator: bank cheque deposit slip."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Remise de Cheque")
class RemiseDeChequeValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Remise de Cheque"
	DEFAULT_PAGE = {"size": "A4", "orientation": "landscape"}
	CANONICAL = {
		"header": {
			"slip_number": {"label": "Slip Number", "type": "text", "required": True},
			"operation_date": {"label": "Operation Date", "type": "date", "required": True},
			"bank_name": {"label": "Bank Name", "type": "text"},
			"branch": {"label": "Branch", "type": "text"},
			"opened_at": {"label": "Opened At", "type": "text"},
			"rib": {"label": "Beneficiary RIB", "type": "text", "required": True},
			"beneficiary_name": {"label": "Beneficiary Name", "type": "text"},
			"depositor_name": {"label": "Depositor Name", "type": "text"},
			"currency": {"label": "Currency", "type": "text"},
			"logo": {"label": "Bank Logo", "type": "text"},
		},
		"lines": {
			"drawer": {"label": "Drawer (Tireur)", "type": "text", "required": True},
			"drawee_bank": {"label": "Drawee Bank", "type": "text"},
			"check_number": {"label": "Check Number", "type": "text"},
			"check_date": {"label": "Check Date", "type": "date"},
			"amount": {"label": "Amount", "type": "money"},
		},
		"totals": {
			"check_count": {"label": "Check Count", "type": "number"},
			"total_amount": {"label": "Total Amount", "type": "money", "required": True},
			"amount_in_words": {"label": "Amount In Words", "type": "text"},
		},
	}

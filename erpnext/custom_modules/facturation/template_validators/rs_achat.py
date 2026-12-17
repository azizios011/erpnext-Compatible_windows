# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The RS Achat validator: Tunisian Retenue a la Source certificate (purchases)."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("RS Achat")
class RSAchatValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "RS Achat"
	DEFAULT_PAGE = {"size": "A4", "orientation": "portrait"}
	CANONICAL = {
		"header": {
			"reference": {"label": "Reference", "type": "text", "required": True},
			"certificate_number": {"label": "Certificate Number", "type": "text"},
			"created_date": {"label": "Created Date", "type": "date"},
			"fiscal_year": {"label": "Fiscal Year", "type": "text"},
			"payment_date": {"label": "Payment Date", "type": "date", "required": True},
			"place": {"label": "Place", "type": "text"},
			"payer_id_type": {"label": "Payer ID Type", "type": "text"},
			"payer_tax_id": {"label": "Payer Tax ID", "type": "text"},
			"payer_name": {"label": "Payer Name", "type": "text"},
			"payer_address": {"label": "Payer Address", "type": "text"},
			"payer_activity": {"label": "Payer Activity", "type": "text"},
			"beneficiary_id_type": {"label": "Beneficiary ID Type", "type": "text"},
			"beneficiary_tax_id": {"label": "Beneficiary Tax ID", "type": "text"},
			"beneficiary_name": {"label": "Beneficiary Name", "type": "text"},
			"beneficiary_address": {"label": "Beneficiary Address", "type": "text"},
			"beneficiary_activity": {"label": "Beneficiary Activity", "type": "text"},
			"qr_payload": {"label": "QR Payload", "type": "text"},
		},
		"lines": {
			"operation_nature": {"label": "Operation Nature", "type": "text", "required": True},
			"amount_ht": {"label": "Amount HT", "type": "money"},
			"tva_due": {"label": "TVA Due", "type": "money"},
			"amount_ttc": {"label": "Amount TTC", "type": "money"},
			"tva_rs": {"label": "TVA Withheld", "type": "money"},
			"rs_rate": {"label": "Withholding Rate", "type": "percent"},
			"rs_amount": {"label": "Withheld Amount", "type": "money"},
			"amount_served": {"label": "Net Served Amount", "type": "money"},
		},
		"totals": {
			"total_ht": {"label": "Total HT", "type": "money"},
			"total_tva": {"label": "Total TVA", "type": "money"},
			"total_ttc": {"label": "Total TTC", "type": "money"},
			"total_tva_rs": {"label": "Total TVA Withheld", "type": "money"},
			"total_retenue": {"label": "Total Retenue", "type": "money", "required": True},
			"total_servi": {"label": "Total Net Served", "type": "money"},
		},
	}

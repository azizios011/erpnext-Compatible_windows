# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Releve Vente validator: sales statement (matches Releve Vente Detail)."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Releve Vente")
class ReleveVenteValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Releve Vente"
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
			"client_name": {"label": "Client Name", "type": "text"},
			"client_code": {"label": "Client Code", "type": "text"},
			"client_tax_id": {"label": "Client Tax ID", "type": "text"},
		},
		"lines": {
			"client_code": {"label": "Client Code", "type": "text"},
			"client_name": {"label": "Client Name", "type": "text"},
			"operation": {"label": "Operation", "type": "text"},
			"reference": {"label": "Reference", "type": "text", "required": True},
			"date": {"label": "Date", "type": "date"},
			"ht": {"label": "HT", "type": "money"},
			"discount": {"label": "Discount", "type": "money"},
			"net_ht": {"label": "Net HT", "type": "money"},
			"tva_percent": {"label": "TVA %", "type": "percent"},
			"tva_amount": {"label": "TVA Amount", "type": "money"},
			"ttc": {"label": "TTC", "type": "money"},
		},
		"totals": {
			"total_ht": {"label": "Total HT", "type": "money"},
			"total_discount": {"label": "Total Discount", "type": "money"},
			"total_net_ht": {"label": "Total Net HT", "type": "money"},
			"total_tva": {"label": "Total TVA", "type": "money"},
			"total_ttc": {"label": "Total TTC", "type": "money", "required": True},
		},
	}

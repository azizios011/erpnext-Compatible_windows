# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Facture Vente validator: canonical registry of the sales invoice."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Facture Vente")
class FactureVenteValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Facture Vente"
	DEFAULT_PAGE = {"size": "A4", "orientation": "portrait"}
	CANONICAL = {
		"header": {
			"invoice_number": {"label": "Invoice Number", "type": "text", "required": True},
			"invoice_date": {"label": "Invoice Date", "type": "date", "required": True},
			"due_date": {"label": "Due Date", "type": "date"},
			"order_number": {"label": "Order Number", "type": "text"},
			"delivery_number": {"label": "Delivery Number", "type": "text"},
			"payment_method": {"label": "Payment Method", "type": "text"},
			"payment_terms": {"label": "Payment Terms", "type": "text"},
			"currency": {"label": "Currency", "type": "text"},
			"doc_code": {"label": "Document Code", "type": "text"},
			"company_name": {"label": "Company Name", "type": "text"},
			"company_tax_id": {"label": "Company Tax ID", "type": "text"},
			"company_address": {"label": "Company Address", "type": "text"},
			"company_rc": {"label": "Company RC", "type": "text"},
			"company_rib": {"label": "Company RIB", "type": "text"},
			"client_name": {"label": "Client Name", "type": "text"},
			"client_code": {"label": "Client Code", "type": "text"},
			"client_address": {"label": "Client Address", "type": "text"},
			"client_tax_id": {"label": "Client Tax ID", "type": "text"},
			"client_phone": {"label": "Client Phone", "type": "text"},
			"logo": {"label": "Logo", "type": "text"},
		},
		"lines": {
			"code": {"label": "Code", "type": "text"},
			"designation": {"label": "Designation", "type": "text", "required": True},
			"unit": {"label": "Unit", "type": "text"},
			"packages_count": {"label": "Packages Count", "type": "number"},
			"quantity": {"label": "Quantity", "type": "number"},
			"tva_rate": {"label": "TVA Rate", "type": "percent"},
			"unit_price": {"label": "Unit Price", "type": "money"},
			"discount_percent": {"label": "Discount Percent", "type": "percent"},
			"amount_ht": {"label": "Amount HT", "type": "money"},
		},
		"totals": {
			"total_ht": {"label": "Total HT", "type": "money"},
			"discount_total": {"label": "Discount Total", "type": "money"},
			"escompte_total": {"label": "Escompte Total", "type": "money"},
			"net_ht": {"label": "Net HT", "type": "money"},
			"tva_total": {"label": "TVA Total", "type": "money"},
			"tva_by_rate": {
				"label": "TVA By Rate",
				"type": "list",
				"items": {"rate": "percent", "base": "money", "amount": "money"},
			},
			"taxe_supp": {"label": "Additional Tax", "type": "money"},
			"timbre": {"label": "Timbre", "type": "money"},
			"total_ttc": {"label": "Total TTC", "type": "money", "required": True},
			"amount_in_words": {"label": "Amount In Words", "type": "text"},
		},
	}

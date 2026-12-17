# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Mensuelle validator: Tunisian Declaration Mensuelle."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Mensuelle")
class MensuelleValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Mensuelle"
	DEFAULT_PAGE = {"size": "A4", "orientation": "portrait"}
	CANONICAL = {
		"header": {
			"reference_number": {"label": "Reference Number", "type": "text"},
			"period_month": {"label": "Period Month", "type": "text", "required": True},
			"period_year": {"label": "Period Year", "type": "number", "required": True},
			"declaration_type": {"label": "Declaration Type", "type": "text"},
			"company_name": {"label": "Company Name", "type": "text"},
			"company_tax_id": {"label": "Company Tax ID", "type": "text"},
			"company_address": {"label": "Company Address", "type": "text"},
			"activity": {"label": "Activity", "type": "text"},
			"receipt_number": {"label": "Receipt Number", "type": "text"},
		},
		"lines": {
			"code_rubrique": {"label": "Code Rubrique", "type": "text", "required": True},
			"libelle": {"label": "Libelle", "type": "text"},
			"base_declaree": {"label": "Declared Base", "type": "money"},
			"montant_declare": {"label": "Declared Amount", "type": "money"},
		},
		"totals": {
			"tva_collectee": {"label": "TVA Collectee", "type": "money"},
			"tva_deductible": {"label": "TVA Deductible", "type": "money"},
			"tva_a_payer": {"label": "TVA A Payer", "type": "money"},
			"credit_suivant": {"label": "Credit Reportable", "type": "money"},
			"total_rs": {"label": "Total Retenue Source", "type": "money"},
			"total_tfp": {"label": "Total TFP", "type": "money"},
			"total_foprolos": {"label": "Total FOPROLOS", "type": "money"},
			"total_tcl": {"label": "Total TCL", "type": "money"},
			"total_timbre": {"label": "Total Timbre", "type": "money"},
			"declared_total": {"label": "Declared Total", "type": "money", "required": True},
			"amount_in_words": {"label": "Amount In Words", "type": "text"},
		},
	}

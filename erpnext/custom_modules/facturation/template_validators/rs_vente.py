# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The RS Vente validator: Tunisian Retenue a la Source certificate (sales)."""

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register
from erpnext.custom_modules.facturation.template_validators.rs_achat import RSAchatValidator


@register("RS Vente")
class RSVenteValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "RS Vente"
	DEFAULT_PAGE = {"size": "A4", "orientation": "portrait"}
	CANONICAL = RSAchatValidator.CANONICAL

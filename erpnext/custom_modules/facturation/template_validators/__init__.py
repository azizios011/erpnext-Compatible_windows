# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Per-doctype template validators for the Facturation print formats.

Importing the package registers all 10 validators (one module per Facturation
doctype). frappe-free by design: base.py and the validators run inside the
sandboxed subprocess too."""

from erpnext.custom_modules.facturation.template_validators.base import (
	BaseDocumentValidator,
	hash_editor_contents,
)
from erpnext.custom_modules.facturation.template_validators.registry import (
	get_validator,
	register,
	registered_document_types,
)

# Side-effect imports register all 10 Facturation validators
from erpnext.custom_modules.facturation.template_validators import (  # noqa: F401,E402
	facture_achat,
	facture_vente,
	ledger,
	mensuelle,
	releve_achat,
	releve_bancaire,
	releve_vente,
	remise_de_cheque,
	rs_achat,
	rs_vente,
	versement_espece,
)

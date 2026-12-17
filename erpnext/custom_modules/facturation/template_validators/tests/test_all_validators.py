# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""End-to-end tests for all 10 Facturation validators, the shared Jinja helpers
(fmt_tnd, amount_words, split_rib, qr_svg, barcode_svg, asset_uri), single-page
non-line templates (Versement Espece), landscape templates (Remise de Cheque),
and code-backed prompt generation."""

import os
import sys

sys.path.insert(
	0,
	os.path.dirname(
		os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
	),
)

from erpnext.custom_modules.facturation.template_validators.jinja_helpers import (  # noqa: E402
	amount_words,
	asset_uri,
	barcode_svg,
	date_fr,
	fmt_tnd,
	money,
	number,
	qr_svg,
	split_rib,
)
from erpnext.custom_modules.facturation.template_validators.registry import (  # noqa: E402
	get_validator,
	registered_document_types,
)

ALL_10_DOCTYPES = (
	"Facture Achat",
	"RS Achat",
	"Releve Achat",
	"Facture Vente",
	"RS Vente",
	"Releve Vente",
	"Releve Bancaire",
	"Remise de Cheque",
	"Versement Espece",
	"Mensuelle",
)


def test_all_10_validators_registered():
	registered = registered_document_types()
	for dt in ALL_10_DOCTYPES:
		assert dt in registered, f"missing validator: {dt}"
		v = get_validator(dt)
		assert v is not None
		contract = v.describe_contract()
		assert dt in contract
		prompt = v.build_default_prompt()
		assert dt in prompt
		assert "template-meta" in prompt
		assert "fmt_tnd" in prompt
	print(f"OK all {len(ALL_10_DOCTYPES)} validators registered with contracts & default prompts")


def test_jinja_helpers():
	assert money(1234.5) == "1234.500"
	assert fmt_tnd(6510) == "6 510,000"
	assert fmt_tnd(1680.066) == "1 680,066"
	assert number(40.0) == "40"
	assert number(12.35) == "12.35"
	assert date_fr("2026-10-01") == "01/10/2026"
	assert amount_words(6510) == "Six Mille Cinq Cent Dix Dinars"
	assert amount_words(1680.066) == "Mille Six Cent Quatre-Vingts Dinars et Soixante-Six Millimes"
	assert amount_words(1.001, upper=True) == "UN DINAR ET UN MILLIME"
	rib = split_rib("04 908 0794047001 617 88")
	assert rib["bank"] == "04"
	assert rib["branch"] == "908"
	assert rib["account"] == "0794047001617"
	assert rib["key"] == "88"
	assert len(rib["digits"]) == 20
	assert "<svg" in str(qr_svg("RS2610014"))
	assert "<svg" in str(barcode_svg("011992394695"))
	assert asset_uri("https://evil.example/a.png") == ""
	assert asset_uri("data:image/png;base64,AAAA") == "data:image/png;base64,AAAA"
	print("OK jinja helpers unit tests")


def test_versement_espece_single_page_without_lines():
	# Single-page bank cash slip without LINE_COLUMNS passes differential test
	v = get_validator("Versement Espece")
	html = """<script type="application/json" id="template-meta">
{
	"DOCUMENT_TYPE": "Versement Espece",
	"TEMPLATE_NAME": "BTK Versement Test",
	"PAGE": {"size": "A4", "orientation": "landscape"},
	"HEADER_FIELDS": {
		"bordereau_number": {"label": "Bordereau N°", "type": "text"},
		"operation_date": {"label": "Date", "type": "date"},
		"rib": {"label": "RIB", "type": "text"}
	},
	"LINE_COLUMNS": [],
	"TOTAL_FIELDS": {
		"total_amount": {"label": "Total", "type": "money"}
	},
	"LANGUAGES": ["fr", "ar"]
}
</script>
<div class="sheet">
	<div>Bordereau {{ header.bordereau_number }} du {{ header.operation_date|date_fr }}</div>
	<div class="rib">{% for d in split_rib(header.rib).digits %}<span>{{ d }}</span>{% endfor %}</div>
	<div>Montant: {{ totals.total_amount|fmt_tnd }} TND</div>
	<div>{{ amount_words(totals.total_amount) }}</div>
</div>"""
	css = "@page { size: A4 landscape; margin: 8mm; } .sheet { font-family: Arial; }"
	res = v.validate(mode="HTML/CSS", files={"html": html, "css": css}, timeout=60)
	assert res["status"] == "Passed", res["log"]
	print("OK Versement Espece single-page non-line HTML/CSS template: Passed")


def test_remise_de_cheque_with_lines_and_rib():
	v = get_validator("Remise de Cheque")
	html = """<script type="application/json" id="template-meta">
{
	"DOCUMENT_TYPE": "Remise de Cheque",
	"TEMPLATE_NAME": "BTK Remise Test",
	"PAGE": {"size": "A4", "orientation": "landscape"},
	"HEADER_FIELDS": {
		"slip_number": {"label": "N°", "type": "text"},
		"operation_date": {"label": "Date", "type": "date"},
		"rib": {"label": "RIB", "type": "text"}
	},
	"LINE_COLUMNS": [
		{"key": "drawer", "label": "Tireur", "type": "text"},
		{"key": "check_number", "label": "N° Cheque", "type": "text"},
		{"key": "amount", "label": "Montant", "type": "money"}
	],
	"TOTAL_FIELDS": {
		"total_amount": {"label": "Total", "type": "money"}
	},
	"LANGUAGES": ["fr", "ar"]
}
</script>
<div class="remise">
	<p>N° {{ header.slip_number }} — {{ header.operation_date|date_fr }}</p>
	<p>RIB: {{ split_rib(header.rib).formatted }}</p>
	<table>
		<tbody>
		{% for line in lines %}
			<tr><td>{{ line.drawer }}</td><td>{{ line.check_number }}</td><td>{{ line.amount|fmt_tnd }}</td></tr>
		{% endfor %}
		</tbody>
	</table>
	<p>Total: {{ totals.total_amount|fmt_tnd }}</p>
</div>"""
	css = "@page { size: A4 landscape; margin: 8mm; }"
	res = v.validate(mode="HTML/CSS", files={"html": html, "css": css}, timeout=60)
	assert res["status"] == "Passed", res["log"]
	print("OK Remise de Cheque HTML/CSS template: Passed")


def test_rs_achat_with_qr_and_extension_field():
	v = get_validator("RS Achat")
	html = """<script type="application/json" id="template-meta">
{
	"DOCUMENT_TYPE": "RS Achat",
	"TEMPLATE_NAME": "Certificat RS Test",
	"PAGE": {"size": "A4", "orientation": "portrait"},
	"HEADER_FIELDS": {
		"reference": {"label": "Reference", "type": "text"},
		"payment_date": {"label": "Date paiement", "type": "date"},
		"payer_tax_id": {"label": "MF Payeur", "type": "text"}
	},
	"LINE_COLUMNS": [
		{"key": "operation_nature", "label": "Nature", "type": "text"},
		{"key": "amount_ttc", "label": "TTC", "type": "money"},
		{"key": "rs_amount", "label": "Retenue", "type": "money"}
	],
	"TOTAL_FIELDS": {
		"total_retenue": {"label": "Total Retenue", "type": "money"}
	},
	"EXTRA_FIELDS": {
		"declarant_code": {"label": "Code Declarant", "type": "text"}
	},
	"LANGUAGES": ["fr", "ar"]
}
</script>
<div class="cert">
	{{ qr_svg(header.reference) }}
	<p>Ref: {{ header.reference }} | Date: {{ header.payment_date|date_fr }} | MF: {{ header.payer_tax_id }}</p>
	<p>Code: {{ extra.declarant_code }}</p>
	{% for line in lines %}
	<div>{{ line.operation_nature }} — {{ line.amount_ttc|fmt_tnd }} — {{ line.rs_amount|fmt_tnd }}</div>
	{% endfor %}
	<p>Total RS: {{ totals.total_retenue|fmt_tnd }}</p>
</div>"""
	css = "@page { size: A4 portrait; margin: 10mm; }"
	res = v.validate(mode="HTML/CSS", files={"html": html, "css": css}, timeout=60)
	assert res["status"] == "Passed", res["log"]
	print("OK RS Achat HTML/CSS template with qr_svg & extra field: Passed")


def main():
	for name, fn in sorted(globals().items()):
		if name.startswith("test_") and callable(fn):
			fn()
	print("\nALL 10 VALIDATORS & JINJA HELPER TESTS PASSED")


if __name__ == "__main__":
	main()

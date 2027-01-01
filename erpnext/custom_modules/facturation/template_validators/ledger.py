# Copyright (c) 2027, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""The Ledger validator: Tunisian Grand Livre / Balance / Journal document."""

import json

from erpnext.custom_modules.facturation.template_validators.base import BaseDocumentValidator
from erpnext.custom_modules.facturation.template_validators.registry import register


@register("Ledger")
class LedgerValidator(BaseDocumentValidator):
	DOCUMENT_TYPE = "Ledger"
	DEFAULT_PAGE = {"size": "A4", "orientation": "portrait"}
	CANONICAL = {
		"header": {
			"reference": {"label": "Reference", "type": "text"},
			"ledger_type": {"label": "Ledger Type", "type": "text"},
			"fiscal_year": {"label": "Fiscal Year", "type": "text", "required": True},
			"period_from": {"label": "Period From", "type": "date"},
			"period_to": {"label": "Period To", "type": "date"},
			"company_name": {"label": "Company Name", "type": "text"},
			"company_tax_id": {"label": "Company Tax ID", "type": "text"},
			"currency": {"label": "Currency", "type": "text"},
		},
		"lines": {
			"date": {"label": "Date", "type": "date", "required": True},
			"mvt": {"label": "Movement Number", "type": "text"},
			"account": {"label": "Account Number", "type": "text", "required": True},
			"label": {"label": "Description", "type": "text"},
			"journal": {"label": "Journal Code", "type": "text"},
			"piece": {"label": "Document Ref", "type": "text"},
			"debit": {"label": "Debit", "type": "money"},
			"credit": {"label": "Credit", "type": "money"},
			"balance": {"label": "Running Balance", "type": "money"},
		},
		"totals": {
			"opening_balance": {"label": "Opening Balance", "type": "money"},
			"total_debit": {"label": "Total Debit", "type": "money", "required": True},
			"total_credit": {"label": "Total Credit", "type": "money", "required": True},
			"closing_balance": {"label": "Closing Balance", "type": "money"},
		},
	}

	def build_html_prompt(self) -> str:
		"""HTML/CSS Jinja2 prompt tailored to Reports Print Format (Grand Livre PDF)."""
		page = self.DEFAULT_PAGE or {"size": "A4", "orientation": "portrait"}
		meta_example = self._meta_example_json()
		contract = self.describe_contract()
		return "\n".join(
			[
				"# Print Template Prompt (HTML/CSS · Jinja PDF) — Ledger (Grand Livre / Reports)",
				"",
				"Convert the attached scanned/sample Grand Livre (Ledger) PDF into a reusable **HTML/CSS Jinja2** template for Axeane Kompta (**Reports Print Format**, category `Ledger`).",
				"",
				"## STRICT Output Format — Return TWO separate code blocks",
				"",
				"1. **HTML block** (paste into the `HTML / Jinja` editor):",
				"   - Supports **dual rendering** using `{% if pages %} ... {% else %} ... {% endif %}`:",
				"     - **Live Reports Grand Livre mode (`{% if pages %}`)** — receives:",
				"       - `company`: `{name, address, country, tax_id}`",
				"       - `period`: `{from_date, to_date}` (`DD/MM/YYYY`)",
				"       - `extract_label`: optional filter string",
				"       - `col_pct_widths`: list of 9 CSS percentage strings (Date, Mvt, Libellé left/right, Jrn, Réf., Débit, Crédit, Solde)",
				"       - `pages`: list of page objects, each with `body_rows` and `footer_rows`:",
				"         - `body_rows` item `kind` values:",
				'           - `"company"`: `{company_text, show_title}` (4 rows header block; `show_title` is true on first row)',
				'           - `"period"`: `{text}` (centered period + extract label)',
				'           - `"gap"`: spacer row',
				'           - `"acc_title"`: `{account_label}` (account code & name, paired with `Mouvements` & `Solde` rowspan=2)',
				'           - `"acc_cols"`: column header row (Date, Mvt, Libellé écriture, Jrn, Réf., Débit, Crédit)',
				'           - `"entry"`: `{date, mvt, libelle, jrn, ref, debit, credit, solde}` (use `{{ fmt_num(row.debit) }}`)',
				'           - `"acc_total"`: `{label, debit, credit, solde}`',
				"         - `footer_rows` item `kind` values:",
				'           - `"reporter"`: `{debit, credit, solde}` (shaded `A reporter` row)',
				'           - `"footer"`: `{generated_at, page_num, total_pages}`',
				"     - **Studio Validator / Fallback mode (`{% else %}`)** — include `<script type=\"application/json\" id=\"template-meta\">...</script>` matching the skeleton below and use canonical `header`, `lines`, and `totals` fields.",
				"   - Never hardcode company names, dates, document numbers, account numbers, or amounts from the scan.",
				"   - Do not include external `<link>`, `<iframe>`, `on*=` attributes, Tailwind/CDN scripts, or `<button>` print toolbars.",
				"   - Format TND numbers to 3 decimals using `fmt_num(val)` (live mode) or `val|fmt_tnd` (validator mode).",
				"   - Embed logos only as `data:image/...` URIs, inline `<svg>`, or `{{ asset_uri(header.logo) }}`.",
				"",
				"2. **CSS block** (paste into the `CSS` editor):",
				f"   - Include `@page {{ size: {page.get('size', 'A4')} {page.get('orientation', 'portrait')}; margin: 6mm; }}`.",
				"   - Self-contained CSS only (no `@import url(...)`, no external fonts/images).",
				"   - Use `-webkit-print-color-adjust: exact; print-color-adjust: exact;` for borders and shaded `A reporter` / header rows.",
				"   - Keep `.gl-print-sheet { page-break-after: always; }` with `.gl-print-sheet:last-child { page-break-after: auto; }`.",
				"",
				"## Canonical Metadata JSON skeleton (for Studio validation)",
				"",
				"```json",
				meta_example,
				"```",
				"",
				f"Default Page: `{json.dumps(page)}`",
				"",
				contract,
			]
		)

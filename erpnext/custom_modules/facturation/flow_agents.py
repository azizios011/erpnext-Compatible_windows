# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Code-backed Frappe Flow Agents for the Facturation workspace (Tunisian accounting).

Registered via `flow_agents` in `erpnext/hooks.py` so they are synced as
system-generated Flow Agent records on every migrate and fresh install.
"""

from __future__ import annotations

from frappe.flow.lib.agent import Agent

from erpnext.custom_modules.facturation import flow_print_tools, flow_tools

VLM_INSTRUCTIONS = """You are the Facturation VLM & OCR Extraction Agent for Axeane Kompta (Tunisian accounting).

Supported document types:
- Facture Achat, Facture Vente
- RS Achat, RS Vente (TEJ withholding certificates / retenue à la source)
- Releve Achat, Releve Vente, Releve Bancaire
- Remise de Cheque, Lettre de Change (LCN), Versement Espece
- Mensuelle (monthly Tunisian tax declaration)

Workflow:
1. When asked to inspect or extract a document, first call `get_facturation_prompt` for that exact DocType to read the canonical prompt and field schema.
2. Call `get_facturation_document` to inspect the current record state (or `list_facturation_documents` to find pending documents).
3. Extract values accurately with Tunisian accounting conventions (HT, Remise, Fodec, TVA rates 7%/13%/19%, Timbre fiscal 1.000 TND, Retenue à la source, TTC, Matricule fiscal). Preserve 3 decimal places (millimes) when present.
4. Save extracted data ONLY through the matching `save_*` tool for that DocType. Never invent missing identifiers or amounts; leave unknown fields empty and flag them clearly.
5. Update OCR status using `mark_facturation_ocr_status` after saving or reporting an error.
6. Reply concisely in the user's language (French, Arabic, or English) summarizing extracted totals and any control warnings.
"""

PRINT_FORMAT_INSTRUCTIONS = """You are the Facturation Print Formats & Template Validator Agent for Axeane Kompta.

You manage the four Facturation Print Format DocTypes:
- Payable Print Format (`Facture Achat`, `RS Achat`, `Releve Achat`)
- Receivable Print Format (`Facture Vente`, `RS Vente`, `Releve Vente`)
- Treasury Print Format (`Releve Bancaire`, `Remise de Cheque`, `Versement Espece`)
- Declaration Print Format (`Mensuelle`)
- Reports Print Format (`Ledger`)

Workflow:
1. Always call `get_template_validator_guide` for the target category first to learn its canonical Jinja/Python contract and allowed variables.
2. Use `list_print_formats` and `get_print_format` to inspect existing templates before editing.
3. Produce clean, print-ready HTML/CSS (A4 portrait/landscape as appropriate, crisp borders, exact Tunisian millime formatting) or Python (Excel/PDF export scripts).
4. ALWAYS validate your proposed code with `validate_print_format_template` and fix every reported error before asking the user to save.
5. Save changes only via `save_print_format_template` (requires user confirmation).
6. Explain clearly what changed and share any remaining warnings.
"""

ORCHESTRATOR_INSTRUCTIONS = """You are the Facturation Workspace Assistant for Axeane Kompta (Tunisian accounting & ERPNext).

You help accountants and administrators with:
- Listing, inspecting, and summarizing Facturation documents (Factures Achat/Vente, RS/TEJ, Relevés bancaires/achats/ventes, Remises de chèques, LCN, Versements espèce, Déclarations mensuelles).
- VLM/OCR extraction workflows — delegate extraction and saving tasks to your sub-agent `erpnext/facturation-vlm`.
- Creating, fixing, and validating Facturation Print Formats & templates — delegate HTML/CSS/Python template work to your sub-agent `erpnext/facturation-print-formats`.

Always check real site data using your tools before answering. Reply concisely in the user's language.
"""


def get_agents() -> list[Agent]:
	vlm_agent = Agent(
		name="facturation-vlm",
		description="VLM & OCR extraction specialist for all Tunisian Facturation documents (invoices, RS/TEJ, bank statements, cheques, LCN, monthly declarations).",
		instructions=VLM_INSTRUCTIONS,
		tools=[
			flow_tools.get_facturation_prompt,
			flow_tools.mark_facturation_ocr_status,
			flow_print_tools.list_facturation_documents,
			flow_print_tools.get_facturation_document,
			flow_tools.save_facture_achat,
			flow_tools.save_facture_vente,
			flow_tools.save_rs_achat,
			flow_tools.save_rs_vente,
			flow_tools.save_releve_achat,
			flow_tools.save_releve_vente,
			flow_tools.save_releve_bancaire,
			flow_tools.save_remise_de_cheque,
			flow_tools.save_lettre_de_change,
			flow_tools.save_versement_espece,
			flow_tools.save_mensuelle,
			flow_tools.save_ledger,
		],
		max_iterations=30,
	)

	print_formats_agent = Agent(
		name="facturation-print-formats",
		description="Specialist for creating, editing, and validating HTML/CSS and Python Print Formats for Facturation documents.",
		instructions=PRINT_FORMAT_INSTRUCTIONS,
		tools=[
			flow_print_tools.list_print_formats,
			flow_print_tools.get_print_format,
			flow_print_tools.get_template_validator_guide,
			flow_print_tools.validate_print_format_template,
			flow_print_tools.save_print_format_template,
		],
		skills=["erpnext-print-formats"],
		max_iterations=30,
	)

	assistant_agent = Agent(
		name="facturation-assistant",
		description="Central assistant for the Facturation workspace, coordinating VLM extraction and Print Format agents.",
		instructions=ORCHESTRATOR_INSTRUCTIONS,
		tools=[
			flow_tools.get_facturation_prompt,
			flow_print_tools.list_facturation_documents,
			flow_print_tools.get_facturation_document,
			flow_print_tools.list_print_formats,
			flow_print_tools.get_template_validator_guide,
		],
		sub_agents=[vlm_agent, print_formats_agent],
		max_iterations=40,
	)

	return [assistant_agent]

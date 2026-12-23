# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import base64
import json

import frappe
import requests
from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class FactureVente(FacturationDocument):
	journal_code = "VT"

	def validate(self):
		super().validate()
		self.calculate_totals()

	def calculate_totals(self):
		"""Recompute line amounts, TVA breakdown (Facture Vente Tax), and document
		totals using Tunisian fiscal rules (3-decimal millime precision)."""
		items = self.get("items") or []
		timbre = flt(self.timbre_fiscal, 3)

		if items:
			brut = 0.0
			remise = 0.0
			net_ht = 0.0
			tva = 0.0
			by_rate = {}

			for row in items:
				qty = flt(row.qty)
				pu_brut = flt(row.pu_brut, 3)
				rem_pct = flt(row.rem_pct)
				tva_pct = flt(row.tva_pct)

				row_brut = qty * pu_brut
				row_rem = row_brut * (rem_pct / 100.0)
				row_net = row_brut - row_rem
				row_tva = row_net * (tva_pct / 100.0)
				row_ttc = row_net + row_tva

				row.net_ht = flt(row_net, 3)
				row.total_ttc = flt(row_ttc, 3)

				brut += row_brut
				remise += row_rem
				net_ht += row_net
				tva += row_tva

				rate_key = flt(tva_pct, 2)
				bucket = by_rate.setdefault(rate_key, {"base": 0.0, "tax": 0.0})
				bucket["base"] += row_net
				bucket["tax"] += row_tva

			self.total_brut_ht = flt(brut, 3)
			self.total_remise = flt(remise, 3)
			self.total_net_ht = flt(net_ht, 3)
			self.total_tva_base = flt(net_ht, 3)
			self.total_tva = flt(tva, 3)
			self.total_ttc = flt(net_ht + tva + timbre, 3)

			self.set("taxes", [])
			for rate_key in sorted(by_rate.keys()):
				bucket = by_rate[rate_key]
				self.append(
					"taxes",
					{
						"charge_type": "TVA",
						"rate": rate_key,
						"base_amount": flt(bucket["base"], 3),
						"tax_amount": flt(bucket["tax"], 3),
					},
				)
		elif self.get("taxes"):
			tva_base = sum(flt(t.base_amount, 3) for t in self.taxes)
			tva = sum(flt(t.tax_amount, 3) for t in self.taxes)
			self.total_tva_base = flt(tva_base, 3)
			self.total_tva = flt(tva, 3)
			if not self.total_net_ht:
				self.total_net_ht = flt(tva_base, 3)
			self.total_ttc = flt(flt(self.total_net_ht, 3) + tva + timbre, 3)
		elif any(flt(v) for v in (self.total_brut_ht, self.total_net_ht, self.total_tva)):
			net_ht = flt(self.total_net_ht, 3) or flt(
				flt(self.total_brut_ht, 3) - flt(self.total_remise, 3), 3
			)
			self.total_net_ht = net_ht
			self.total_tva_base = flt(self.total_tva_base, 3) or net_ht
			self.total_ttc = flt(net_ht + flt(self.total_tva, 3) + timbre, 3)


EXTRACTION_PROMPT = """Tu es un extracteur comptable tunisien expert des Factures de Vente (B.L FACTURE).
Return ONLY a single JSON object, with no markdown formatting, no code fences, and no commentary.

The JSON object must match this shape:
{
  "enterprise": { "name": null, "mf": null, "rc": null, "address": null, "tel": null, "email": null },
  "invoice": { "number": null, "date": null, "due_date": null },
  "client": { "code": null, "name": null, "mf": null, "address": null, "nbc": null },
  "lines": [
    { "code_art": null, "designation": null, "unit": null, "qty": 1, "pu_ht": 0, "remise_pct": 0, "tva_pct": 19, "total_ht": 0 }
  ],
  "totals": { "total_brut": 0, "remise": 0, "total_ht": 0, "tva": 0, "timbre_fiscal": 1.000, "net_a_payer": 0 }
}

Rules:
- Format dates as YYYY-MM-DD.
- If a value is not present on the invoice, use null (or 0 for missing numeric amounts).
- Verify: total_ht = sum(qty * pu_ht * (1 - remise_pct/100)) and net_a_payer = total_ht + tva + timbre_fiscal."""


def _get_settings():
	settings = frappe.get_single("AI Settings")
	api_key = settings.get_password("api_key")
	if not api_key:
		frappe.throw("No API key configured. Set one in AI Settings.")
	if not settings.model:
		frappe.throw("No model selected in AI Settings. Click 'Refresh Models List' and choose one.")
	return settings.provider, api_key, settings.model


def _load_file_bytes(attachment):
	file_doc = frappe.get_doc("File", {"file_url": attachment})
	file_path = file_doc.get_full_path()
	with open(file_path, "rb") as f:
		content = f.read()
	ext = file_path.lower().rsplit(".", 1)[-1]
	return content, ext


def _pdf_first_page_to_png(pdf_bytes):
	import fitz  # PyMuPDF

	doc = fitz.open(stream=pdf_bytes, filetype="pdf")
	page = doc.load_page(0)
	pix = page.get_pixmap(dpi=200)
	return pix.tobytes("png")


def _call_anthropic(api_key, model, content, ext):
	if ext == "pdf":
		media_type, block_type = "application/pdf", "document"
	elif ext in ("jpg", "jpeg"):
		media_type, block_type = "image/jpeg", "image"
	elif ext == "png":
		media_type, block_type = "image/png", "image"
	else:
		frappe.throw(f"Unsupported attachment type: .{ext}")

	encoded = base64.b64encode(content).decode("utf-8")
	response = requests.post(
		"https://api.anthropic.com/v1/messages",
		headers={
			"x-api-key": api_key,
			"anthropic-version": "2023-06-01",
			"content-type": "application/json",
		},
		json={
			"model": model,
			"max_tokens": 2500,
			"messages": [
				{
					"role": "user",
					"content": [
						{
							"type": block_type,
							"source": {"type": "base64", "media_type": media_type, "data": encoded},
						},
						{"type": "text", "text": EXTRACTION_PROMPT},
					],
				}
			],
		},
		timeout=60,
	)
	response.raise_for_status()
	result = response.json()
	return "".join(
		block.get("text", "") for block in result.get("content", []) if block.get("type") == "text"
	)


def _call_openrouter(api_key, model, content, ext):
	if ext == "pdf":
		content = _pdf_first_page_to_png(content)
		media_type = "image/png"
	elif ext in ("jpg", "jpeg"):
		media_type = "image/jpeg"
	elif ext == "png":
		media_type = "image/png"
	else:
		frappe.throw(f"Unsupported attachment type: .{ext}")

	encoded = base64.b64encode(content).decode("utf-8")
	response = requests.post(
		"https://openrouter.ai/api/v1/chat/completions",
		headers={
			"Authorization": f"Bearer {api_key}",
			"content-type": "application/json",
		},
		json={
			"model": model,
			"max_tokens": 2500,
			"messages": [
				{
					"role": "user",
					"content": [
						{"type": "text", "text": EXTRACTION_PROMPT},
						{
							"type": "image_url",
							"image_url": {"url": f"data:{media_type};base64,{encoded}"},
						},
					],
				}
			],
		},
		timeout=60,
	)
	response.raise_for_status()
	result = response.json()
	choices = result.get("choices", [])
	if not choices:
		frappe.throw("No response from OpenRouter.")
	return choices[0]["message"]["content"]


@frappe.whitelist()
def extract_invoice_data(attachment: str) -> dict:
	if not attachment:
		return {"success": False, "error": "No attachment provided."}

	try:
		provider, api_key, model = _get_settings()
	except Exception as e:
		return {"success": False, "error": str(e)}

	try:
		content, ext = _load_file_bytes(attachment)
	except Exception as e:
		return {"success": False, "error": f"Could not read the attached file: {e}"}

	try:
		if provider == "Anthropic":
			text = _call_anthropic(api_key, model, content, ext)
		elif provider == "OpenRouter":
			text = _call_openrouter(api_key, model, content, ext)
		else:
			return {"success": False, "error": f"Unknown provider: {provider}"}
	except requests.exceptions.RequestException as e:
		return {"success": False, "error": f"API request failed: {e}"}
	except Exception as e:
		return {"success": False, "error": str(e)}

	try:
		cleaned = text.strip()
		if cleaned.startswith("```"):
			cleaned = cleaned.strip("`")
			if cleaned.lower().startswith("json"):
				cleaned = cleaned[4:]
			cleaned = cleaned.strip()
		extracted = json.loads(cleaned)
	except Exception as e:
		return {"success": False, "error": f"Could not parse the extraction response: {e}"}

	invoice = extracted.get("invoice") if isinstance(extracted.get("invoice"), dict) else {}
	data = {
		"posting_date": invoice.get("date") or extracted.get("posting_date"),
		"due_date": invoice.get("due_date") or extracted.get("due_date"),
		"reference_number": invoice.get("number") or extracted.get("reference_number"),
		"enterprise": extracted.get("enterprise") or {},
		"client": extracted.get("client") or {},
		"lines": extracted.get("lines") or [],
		"totals": extracted.get("totals") or {},
		"raw": extracted,
	}

	return {"success": True, "data": data}

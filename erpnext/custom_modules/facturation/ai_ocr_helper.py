# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Unified backend for the Facturation AI & OCR Helper floating panel.

Supports three panel modes using one shared module:
- `extract`: Facturation document list/form views (OCR classification + Flow AI extraction)
- `ocr_only`: Envoi Multiple staging queue (lightweight OCR/structure classification only)
- `generate`: Facturation Print Format forms (Flow AI template generation + validation)
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import unicodedata
from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.utils import cint, nowdate

from erpnext.custom_modules.facturation.facturation_base import JOURNAL_BY_DOCTYPE
from erpnext.custom_modules.facturation.print_format_api import PRINT_FORMAT_DOCTYPES

FACTURATION_DOCTYPES = tuple(JOURNAL_BY_DOCTYPE.keys())

# A PDF goes to Flow as images of its pages, which a vision model reads itself; the text
# extracted from it is only secondary context in the prompt.
PDF_PAGE_MAX_SIDE = 2000  # px, longest side of a rendered page
PDF_PAGE_MAX = 10  # pages per PDF, which is also Flow's cap on attachments per message
IMAGE_FILE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "bmp", "tif", "tiff", "gif"}

# Weighted Tunisian accounting keyword/structure signatures per Facturation DocType.
# Positive weights reward matching signals; negative weights penalize strong signals from other types.
DOCTYPE_SIGNATURES: dict[str, dict[str, float]] = {
	"Releve Bancaire": {
		"releve bancaire": 6.0,
		"releve de compte": 6.0,
		"extrait de compte": 5.5,
		"solde initial": 4.5,
		"solde final": 4.5,
		"solde au": 6.0,
		"encaissement effet": 3.5,
		"paiement effet": 3.5,
		"encaissement chq": 3.0,
		"encaissement cheque": 3.0,
		"comm sur": 3.0,
		"remise tpe": 3.0,
		"vir emis": 3.0,
		"vir recu": 3.0,
		"/ tnd": 2.5,
		"atb": 2.5,
		"solde precedent": 4.0,
		"nouveau solde": 4.0,
		"date valeur": 4.0,
		"rib": 3.0,
		"iban": 3.0,
		"bic": 2.0,
		"debit": 1.8,
		"credit": 1.8,
		"virement": 1.5,
		"biat": 2.5,
		"bna": 2.5,
		"stb": 2.5,
		"attijari": 2.5,
		"amen bank": 2.5,
		"uib": 2.5,
		"banque de tunisie": 2.5,
		"zitouna": 2.5,
		"bh bank": 2.5,
		"qnb": 2.5,
		"wifak": 2.5,
		"btk": 2.5,
		"tva 19": -2.5,
		"certificat de retenue": -5.0,
	},
	"Remise de Cheque": {
		"remise de cheque": 7.0,
		"remise de cheques": 7.0,
		"bordereau de remise": 6.5,
		"bordereau remise cheque": 7.0,
		"n cheque": 4.0,
		"numero cheque": 4.0,
		"banque tiree": 4.0,
		"tireur": 2.5,
		"nombre de cheques": 4.5,
		"nb cheques": 4.0,
		"chq": 2.0,
		"cheque": 2.0,
		"solde initial": -4.5,
		"solde au": -6.0,
		"encaissement chq": -3.5,
		"encaissement cheque": -3.5,
		"encaissement effet": -3.0,
		"paiement effet": -3.0,
	},
	"Versement Espece": {
		"versement espece": 7.5,
		"versement especes": 7.5,
		"bordereau de versement": 7.0,
		"depot espece": 6.5,
		"depot especes": 6.5,
		"versement en especes": 7.0,
		"billets": 3.5,
		"pieces": 2.0,
		"espece": 2.5,
		"especes": 2.5,
		"remise de cheque": -5.0,
		"lettre de change": -5.0,
		"solde au": -6.0,
		"solde initial": -4.5,
		"encaissement effet": -3.0,
		"paiement effet": -3.0,
	},
	"Lettre de Change": {
		"lettre de change": 8.0,
		"lcn": 5.0,
		"traite": 5.0,
		"echeance": 3.5,
		"date d'echeance": 4.5,
		"date echeance": 4.5,
		"acceptation": 3.0,
		"aval": 3.0,
		"tire": 2.5,
		"tireur": 3.0,
		"veuillez payer": 6.0,
		"contre cette lettre": 7.0,
		"domiciliation": 3.0,
	},
	"RS Achat": {
		"certificat de retenue": 6.5,
		"retenue a la source": 6.0,
		"tej": 5.0,
		"redevable": 3.0,
		"beneficiaire": 2.5,
		"taux de retenue": 4.5,
		"montant brut": 3.0,
		"montant net": 3.0,
		"montant retenu": 4.0,
		"net a servir": 3.5,
		"republique tunisienne": 2.0,
		"ministere des finances": 2.5,
		"solde initial": -5.0,
	},
	"RS Vente": {
		"certificat de retenue": 6.0,
		"retenue a la source": 5.5,
		"tej": 4.5,
		"beneficiaire": 2.5,
		"taux de retenue": 4.5,
		"montant retenu": 4.0,
		"montant brut": 2.8,
		"montant net": 2.8,
		"net a servir": 3.5,
		"republique tunisienne": 2.0,
		"ministere des finances": 2.5,
		"solde initial": -5.0,
	},
	"Releve Achat": {
		"releve de factures": 6.5,
		"releve fournisseur": 7.0,
		"releve des achats": 7.0,
		"recapitulatif des factures": 5.5,
		"recap factures": 5.0,
		"extrait fournisseur": 5.5,
		"solde initial": -3.0,
		"certificat de retenue": -5.0,
	},
	"Releve Vente": {
		"releve de factures": 6.5,
		"releve client": 7.0,
		"releve des ventes": 7.0,
		"recapitulatif des factures": 5.5,
		"extrait client": 5.5,
		"solde initial": -3.0,
		"certificat de retenue": -5.0,
	},
	"Mensuelle": {
		"declaration mensuelle": 8.0,
		"declaration d'impots": 7.0,
		"impots": 3.0,
		"tfp": 5.0,
		"foprolos": 5.0,
		"tcl": 4.5,
		"tva collectee": 4.5,
		"tva deductible": 4.5,
		"credit de tva": 4.0,
		"droit de timbre": 3.0,
		"recette des finances": 5.5,
		"code tva": 2.5,
		"fodec": 2.0,
		"quittance": 3.0,
	},
	"Facture Achat": {
		"facture": 3.8,
		"invoice": 3.2,
		"matricule fiscal": 2.8,
		"m.f": 2.2,
		"timbre fiscal": 3.0,
		"droit de timbre": 2.5,
		"total ttc": 3.5,
		"total ht": 3.2,
		"total tva": 3.0,
		"net a payer": 3.2,
		"fodec": 2.5,
		"bon de livraison": 1.8,
		"bon de commande": 2.0,
		"arrete la presente facture": 3.5,
		"arretee la presente facture": 3.5,
		"bl/facture": 5.5,
		"total htva": 3.8,
		"base tva": 3.2,
		"mat. fiscal": 2.8,
		"code client": 2.2,
		"designation": 2.0,
		"mode de reglement": 2.0,
		"millimes": 2.0,
		"tva 19": 2.0,
		"tva 7": 1.8,
		"tva 13": 1.8,
		"certificat de retenue": -6.0,
		"releve bancaire": -6.0,
		"declaration mensuelle": -6.0,
		"remise de cheque": -5.0,
		"lettre de change": -5.0,
	},
	"Facture Vente": {
		"facture": 3.8,
		"invoice": 3.2,
		"matricule fiscal": 2.8,
		"m.f": 2.2,
		"timbre fiscal": 3.0,
		"droit de timbre": 2.5,
		"total ttc": 3.5,
		"total ht": 3.2,
		"total tva": 3.0,
		"net a payer": 3.2,
		"fodec": 2.5,
		"bon de livraison": 1.8,
		"arrete la presente facture": 3.5,
		"arretee la presente facture": 3.5,
		"bl/facture": 5.5,
		"total htva": 3.8,
		"base tva": 3.2,
		"mat. fiscal": 2.8,
		"code client": 2.2,
		"designation": 2.0,
		"mode de reglement": 2.0,
		"millimes": 2.0,
		"tva 19": 2.0,
		"tva 7": 1.8,
		"tva 13": 1.8,
		"certificat de retenue": -6.0,
		"releve bancaire": -6.0,
		"declaration mensuelle": -6.0,
		"remise de cheque": -5.0,
		"lettre de change": -5.0,
	},
}

# Patterns that give extra boost for specific types
REGEX_SIGNALS: list[tuple[str, str, float, str]] = [
	("Releve Bancaire", r"\b\d{2}\s*\d{3}\s*\d{13}\s*\d{2}\b", 1.5, "RIB format (20 digits)"),
	("Releve Bancaire", r"\btn\s*\d{2}(?:\s*\d{4}){5}\b|\btn\d{22}\b", 7.0, "Tunisian IBAN"),
	("Releve Bancaire", r"\b[a-z]{4}tntt\b", 6.0, "Tunisian bank SWIFT/BIC"),
	("Releve Bancaire", r"\bsolde\s+au\s+\d{2}/\d{2}/\d{2,4}\b", 6.0, "Statement balance date"),
	("Releve Bancaire", r"\bft\d{5}[a-z0-9]{9}\b", 4.5, "Bank transaction ref"),
	("Facture Achat", r"\b\d{7}[a-z]\s*/\s*[a-z]\s*/\s*[a-z]\s*/\s*\d{3}\b", 1.8, "Matricule fiscal"),
	("Facture Vente", r"\b\d{7}[a-z]\s*/\s*[a-z]\s*/\s*[a-z]\s*/\s*\d{3}\b", 1.8, "Matricule fiscal"),
	("RS Achat", r"\btej\b|\bretenue\s+a\s+la\s+source\b", 4.0, "TEJ / Retenue"),
	("RS Vente", r"\btej\b|\bretenue\s+a\s+la\s+source\b", 3.5, "TEJ / Retenue"),
	("Mensuelle", r"\b(tfp|foprolos|tcl|recette\s+des\s+finances)\b", 4.0, "Monthly tax code"),
	("Lettre de Change", r"\b(lcn|lettre\s+de\s+change|traite)\b", 4.0, "LCN / Traite"),
]


def _normalize_text(text: str) -> str:
	if not text:
		return ""
	decomposed = unicodedata.normalize("NFKD", text)
	ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
	return re.sub(r"\s+", " ", ascii_text.lower()).strip()


def _resolve_file_path(file_url: str) -> str | None:
	if not file_url:
		return None
	path = urlparse(file_url).path
	if not path:
		return None
	if path.startswith("/private/files/"):
		full = frappe.get_site_path("private", "files", path[len("/private/files/") :])
		return full if os.path.isfile(full) else None
	if path.startswith("/files/"):
		full = frappe.get_site_path("public", "files", path[len("/files/") :])
		return full if os.path.isfile(full) else None
	return None


_RAPIDOCR_ENGINE = None


def _run_rapidocr_bytes(img_bytes: bytes) -> str:
	"""Run RapidOCR (v3 API) on PNG/image bytes using a cached worker singleton."""
	global _RAPIDOCR_ENGINE
	try:
		if _RAPIDOCR_ENGINE is None:
			from rapidocr import RapidOCR

			_RAPIDOCR_ENGINE = RapidOCR()
		out = _RAPIDOCR_ENGINE(img_bytes)
		txts = getattr(out, "txts", None)
		if txts:
			return "\n".join(str(t) for t in txts if str(t).strip())
	except Exception:
		pass
	try:
		from rapidocr_onnxruntime import RapidOCR as RapidOCROnnx

		engine = RapidOCROnnx()
		res, _ = engine(img_bytes)
		if res:
			return "\n".join(str(item[1]) for item in res if len(item) >= 2)
	except Exception:
		pass
	return ""


def render_pdf_pages_to_png(
	pdf_bytes: bytes, *, max_side: int = PDF_PAGE_MAX_SIDE, max_pages: int = PDF_PAGE_MAX
) -> list[bytes]:
	"""Render the first `max_pages` pages of a PDF to PNG bytes, none with a side over
	`max_side` px. Pages are drawn to that size rather than larger and scaled down."""
	import pypdfium2 as pdfium

	pages: list[bytes] = []
	with pdfium.PdfDocument(pdf_bytes) as pdf:
		for index in range(min(len(pdf), max_pages)):
			page = pdf[index]
			try:
				width, height = page.get_size()
				bitmap = page.render(scale=max_side / max(width, height, 1))
				try:
					image = bitmap.to_pil()
				finally:
					bitmap.close()
			finally:
				page.close()
			if max(image.size) > max_side:  # rounding up of fractional point sizes
				image.thumbnail((max_side, max_side))
			buffer = io.BytesIO()
			image.save(buffer, format="PNG", optimize=True)
			pages.append(buffer.getvalue())
	return pages


def _extract_text_from_file(file_path: str) -> dict[str, Any]:
	"""Extract text from PDF/XLSX/image using installed libraries (zero hard crash)."""
	ext = os.path.splitext(file_path)[1].lower()
	result: dict[str, Any] = {
		"text": "",
		"pages": 0,
		"source": "none",
		"needs_vlm": False,
		"ext": ext,
	}

	if ext == ".pdf":
		try:
			import pymupdf

			with pymupdf.open(file_path) as doc:
				result["pages"] = len(doc)
				chunks = []
				for page in doc[:6]:
					chunks.append(page.get_text("text") or "")
				text = "\n".join(chunks).strip()
				if len(text) >= 25:
					result["text"] = text
					result["source"] = "pymupdf"
					return result
		except Exception:
			pass

		try:
			import pdfplumber

			with pdfplumber.open(file_path) as pdf:
				result["pages"] = result["pages"] or len(pdf.pages)
				chunks = [(p.extract_text() or "") for p in pdf.pages[:6]]
				text = "\n".join(chunks).strip()
				if len(text) >= 25:
					result["text"] = text
					result["source"] = "pdfplumber"
					return result
		except Exception:
			pass

		# Scanned PDF (no embedded text layer): render pages with PyMuPDF and run local RapidOCR
		try:
			import pymupdf

			with pymupdf.open(file_path) as doc:
				result["pages"] = result["pages"] or len(doc)
				ocr_chunks = []
				for page in doc[:2]:
					pix = page.get_pixmap(dpi=150)
					page_text = _run_rapidocr_bytes(pix.tobytes("png"))
					if page_text:
						ocr_chunks.append(page_text)
				combined = "\n".join(ocr_chunks).strip()
				if len(combined) >= 20:
					result["text"] = combined
					result["source"] = "rapidocr_pdf"
					return result
		except Exception:
			pass

		result["needs_vlm"] = True
		result["source"] = "scanned_pdf"
		return result

	if ext in (".xlsx", ".xlsm"):
		try:
			import openpyxl

			wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
			sheet_names = list(wb.sheetnames or [])
			samples = list(sheet_names)
			for name in sheet_names[:4]:
				ws = wb[name]
				for i, row in enumerate(ws.iter_rows(values_only=True)):
					if i >= 25:
						break
					line = " ".join(str(v) for v in row if v is not None and str(v).strip())
					if line:
						samples.append(line)
			wb.close()
			result["pages"] = len(sheet_names)
			result["text"] = "\n".join(samples)
			result["source"] = "openpyxl"
			return result
		except Exception:
			result["needs_vlm"] = True
			return result

	if ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"):
		result["pages"] = 1
		# Optional local OCR engines if installed later
		try:
			import pytesseract
			from PIL import Image

			text = pytesseract.image_to_string(Image.open(file_path), lang="fra+eng") or ""
			if len(text.strip()) >= 20:
				result["text"] = text
				result["source"] = "tesseract"
				return result
		except Exception:
			pass
		try:
			with open(file_path, "rb") as f:
				text = _run_rapidocr_bytes(f.read())
			if len(text.strip()) >= 20:
				result["text"] = text
				result["source"] = "rapidocr"
				return result
		except Exception:
			pass
		result["needs_vlm"] = True
		result["source"] = "image_no_ocr"
		return result

	result["needs_vlm"] = True
	return result


def _company_context_hints() -> tuple[str, str]:
	"""Read active company name / matricule fiscal if present to help Achat vs Vente disambiguation."""
	try:
		from erpnext.custom_modules.organization.context import get_context

		ctx = get_context() or {}
		ent = ctx.get("entreprise")
		if ent and frappe.db.exists("Entreprise", ent):
			row = frappe.db.get_value("Entreprise", ent, ["nom", "matricule_fiscal"], as_dict=True) or {}
			return _normalize_text(row.get("nom") or ""), _normalize_text(row.get("matricule_fiscal") or "")
	except Exception:
		pass
	return "", ""


def _score_text(text: str, ext: str = "", expected_doctype: str = "") -> dict[str, Any]:
	"""Score normalized text against every Facturation DocType signature."""
	norm = _normalize_text(text)
	if not norm:
		return {
			"detected_doctype": None,
			"confidence": 0,
			"matched_clues": [],
			"candidates": [],
		}

	scores: dict[str, float] = {dt: 0.0 for dt in FACTURATION_DOCTYPES}
	clues: dict[str, list[str]] = {dt: [] for dt in FACTURATION_DOCTYPES}

	for dt, kws in DOCTYPE_SIGNATURES.items():
		for kw, weight in kws.items():
			if kw in norm:
				scores[dt] += weight
				if weight > 0:
					clues[dt].append(kw)

	for dt, pat, weight, label in REGEX_SIGNALS:
		if re.search(pat, norm):
			scores[dt] += weight
			clues[dt].append(label)

	# Excel workbooks strongly signal Mensuelle declarations
	if ext in (".xlsx", ".xlsm"):
		scores["Mensuelle"] += 4.5
		clues["Mensuelle"].append("Excel workbook")

	# Disambiguate Achat vs Vente using active company position when both invoice/RS scores tie
	comp_name, comp_mf = _company_context_hints()
	head = norm[: len(norm) // 2 + 120]
	tail = norm[max(0, len(norm) // 2 - 60) :]
	if comp_name and len(comp_name) >= 3:
		if comp_name in head and comp_name not in tail:
			scores["Facture Vente"] += 2.2
			clues["Facture Vente"].append("active company in header")
		elif comp_name in tail and comp_name not in head:
			scores["Facture Achat"] += 2.2
			clues["Facture Achat"].append("active company as client")
	if comp_mf and len(comp_mf) >= 7:
		first_pos = norm.find(comp_mf)
		if first_pos != -1 and first_pos < len(norm) * 0.35:
			scores["Facture Vente"] += 2.5
			clues["Facture Vente"].append("company MF in header")

	# Slight tie-breaker when expected_doctype is an Achat/Vente sibling with equal score
	ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
	top_dt, top_score = ranked[0]
	second_dt, second_score = ranked[1] if len(ranked) > 1 else ("", 0.0)

	if top_score <= 1.5:
		return {
			"detected_doctype": None,
			"confidence": 0,
			"matched_clues": [],
			"candidates": [],
		}

	# Normalize confidence cleanly (0..98)
	sibling_pair = (
		{top_dt, second_dt} in ({"Facture Achat", "Facture Vente"}, {"RS Achat", "RS Vente"}, {"Releve Achat", "Releve Vente"})
		and abs(top_score - second_score) < 1.0
	)
	if sibling_pair and expected_doctype in (top_dt, second_dt):
		top_dt = expected_doctype

	raw_conf = min(98, max(20, int(round((top_score / 14.0) * 100))))
	if sibling_pair:
		raw_conf = min(raw_conf, 74)

	candidates = [
		{"doctype": dt, "score": round(sc, 1)}
		for dt, sc in ranked[:4]
		if sc > 0
	]
	return {
		"detected_doctype": top_dt,
		"confidence": raw_conf,
		"matched_clues": list(dict.fromkeys(clues[top_dt]))[:6],
		"candidates": candidates,
		"ambiguous_sibling": sibling_pair,
	}


def _classify_one(file_url: str, file_name: str, expected_doctype: str) -> dict[str, Any]:
	if not file_url:
		return {
			"file_url": "",
			"file_name": file_name or "",
			"expected_doctype": expected_doctype,
			"detected_doctype": None,
			"confidence": 0,
			"status": "no_file",
			"message": _("No attachment found."),
			"pages": 0,
			"source": "none",
			"matched_clues": [],
			"snippet": "",
		}
	path = _resolve_file_path(file_url)
	if not path:
		return {
			"file_url": file_url,
			"file_name": file_name or os.path.basename(urlparse(file_url).path),
			"expected_doctype": expected_doctype,
			"detected_doctype": None,
			"confidence": 0,
			"status": "missing_disk",
			"message": _("File not found on server disk."),
			"pages": 0,
			"source": "none",
			"matched_clues": [],
			"snippet": "",
		}
	ext = _extract_text_from_file(path)
	if ext["needs_vlm"]:
		return {
			"file_url": file_url,
			"file_name": file_name or os.path.basename(path),
			"expected_doctype": expected_doctype,
			"detected_doctype": None,
			"confidence": 0,
			"status": "needs_vlm",
			"message": _("Image / scanned file with no embedded text layer — use AI/VLM Helper or install OCR."),
			"pages": ext["pages"],
			"source": ext["source"],
			"matched_clues": [],
			"snippet": "",
		}

	scored = _score_text(ext["text"], ext["ext"], expected_doctype)
	detected = scored["detected_doctype"]
	conf = scored["confidence"]
	if not detected or conf < 30:
		status = "low_confidence"
		msg = _("Could not confidently classify this document.")
	elif detected == expected_doctype:
		status = "match"
		msg = _("Matches {0}.").format(expected_doctype)
	else:
		status = "mismatch"
		msg = _("Looks like {0} instead of {1}.").format(detected, expected_doctype)

	snippet = re.sub(r"\s+", " ", ext["text"]).strip()[:200]
	return {
		"file_url": file_url,
		"file_name": file_name or os.path.basename(path),
		"expected_doctype": expected_doctype,
		"detected_doctype": detected,
		"confidence": conf,
		"status": status,
		"message": msg,
		"pages": ext["pages"],
		"source": ext["source"],
		"matched_clues": scored["matched_clues"],
		"candidates": scored.get("candidates", []),
		"ambiguous_sibling": scored.get("ambiguous_sibling", False),
		"snippet": snippet,
	}


@frappe.whitelist()
def get_flow_helper_options() -> dict[str, Any]:
	"""Load Providers, Agents, and Models dynamically from Frappe Flow."""
	providers = []
	models = []
	agents = []

	if frappe.db.exists("DocType", "Flow Provider"):
		providers = frappe.get_all(
			"Flow Provider",
			filters={"enabled": 1},
			fields=["name", "provider", "api", "base_url"],
			order_by="name asc",
		)
	if frappe.db.exists("DocType", "Flow Model"):
		rows = frappe.get_all(
			"Flow Model",
			filters={"enabled": 1, "embedding": 0},
			fields=["name", "title", "model_id", "provider"],
			order_by="creation asc",
		)
		for r in rows:
			mid = (r.model_id or "").lower()
			is_free = r.provider in ("omnirouter", "ollama", "ollama_chat") or ":free" in mid
			models.append({**r, "is_free": is_free})
	if frappe.db.exists("DocType", "Flow Agent"):
		agents = frappe.get_all(
			"Flow Agent",
			filters={"enabled": 1},
			fields=["name", "title", "description", "model", "app"],
			order_by="name asc",
		)
	default_model = (
		frappe.db.get_single_value("Flow Settings", "default_model")
		if frappe.db.exists("DocType", "Flow Settings")
		else ""
	)
	return {
		"providers": providers,
		"models": models,
		"agents": agents,
		"default_model": default_model or "",
		"facturation_doctypes": list(FACTURATION_DOCTYPES),
	}


@frappe.whitelist(methods=["POST"])
def classify_facturation_records(doctype: str, names: str | list[str]) -> dict[str, Any]:
	"""Run OCR/structure classification across selected Facturation records."""
	if doctype not in FACTURATION_DOCTYPES:
		frappe.throw(_("Unsupported Facturation DocType: {0}").format(doctype))
	frappe.has_permission(doctype, "read", throw=True)
	name_list = json.loads(names) if isinstance(names, str) else list(names or [])
	if not name_list:
		frappe.throw(_("Select at least one document."))

	meta = frappe.get_meta(doctype)
	fields = ["name"]
	for f in ("mvt", "attachment", "file_name", "source_file", "ocr_status", "entry_status"):
		if meta.has_field(f):
			fields.append(f)

	rows = frappe.get_all(
		doctype,
		filters={"name": ("in", name_list)},
		fields=fields,
		limit_page_length=200,
	)

	results = []
	summary = {"total": 0, "match": 0, "mismatch": 0, "low_confidence": 0, "needs_vlm": 0, "no_file": 0}
	for row in rows:
		file_url = row.get("attachment") or row.get("source_file") or ""
		file_name = row.get("file_name") or ""
		item = _classify_one(file_url, file_name, doctype)
		item["name"] = row.name
		item["mvt"] = row.get("mvt") or row.name
		item["ocr_status"] = row.get("ocr_status") or ""
		item["entry_status"] = row.get("entry_status") or ""
		results.append(item)
		summary["total"] += 1
		key = item["status"] if item["status"] in summary else "low_confidence"
		summary[key] += 1

	return {"doctype": doctype, "summary": summary, "results": results}


@frappe.whitelist(methods=["POST"])
def classify_uploaded_files(files: str | list[dict[str, Any]], expected_doctype: str) -> dict[str, Any]:
	"""OCR-only classification for Envoi Multiple staging queue (before or after sending)."""
	if expected_doctype not in FACTURATION_DOCTYPES:
		frappe.throw(_("Unsupported Facturation DocType: {0}").format(expected_doctype))
	file_list = json.loads(files) if isinstance(files, str) else list(files or [])
	results = []
	summary = {"total": 0, "match": 0, "mismatch": 0, "low_confidence": 0, "needs_vlm": 0, "no_file": 0}
	for entry in file_list:
		url = (entry.get("file_url") or "") if isinstance(entry, dict) else str(entry)
		fname = (entry.get("file_name") or "") if isinstance(entry, dict) else ""
		item = _classify_one(url, fname, expected_doctype)
		item["uid"] = entry.get("uid") if isinstance(entry, dict) else ""
		results.append(item)
		summary["total"] += 1
		key = item["status"] if item["status"] in summary else "low_confidence"
		summary[key] += 1
	return {
		"expected_doctype": expected_doctype,
		"summary": summary,
		"results": results,
		"facturation_doctypes": list(FACTURATION_DOCTYPES),
	}


@frappe.whitelist(methods=["POST"])
def move_facturation_document(source_doctype: str, name: str, target_doctype: str) -> dict[str, Any]:
	"""Move a misfiled Facturation document to its detected target DocType."""
	if source_doctype not in FACTURATION_DOCTYPES or target_doctype not in FACTURATION_DOCTYPES:
		frappe.throw(_("Invalid Facturation DocType."))
	if source_doctype == target_doctype:
		return {"ok": True, "name": name, "doctype": target_doctype}
	frappe.has_permission(source_doctype, "read", name, throw=True)
	frappe.has_permission(source_doctype, "delete", name, throw=True)
	frappe.has_permission(target_doctype, "create", throw=True)

	src = frappe.get_doc(source_doctype, name)
	if src.get("entry_status") == "Comptabilisee":
		frappe.throw(_("Cannot move a document that is already accounted (Comptabilisée)."))

	file_url = src.get("attachment") or src.get("source_file") or ""
	if not file_url:
		frappe.throw(_("Document has no attachment to move."))

	posting_date = str(src.get("posting_date") or nowdate())
	frappe.db.savepoint("move_facturation_doc")
	try:
		target_meta = frappe.get_meta(target_doctype)
		payload = {
			"doctype": target_doctype,
			"posting_date": posting_date,
			"entreprise": src.get("entreprise"),
			"exercice": src.get("exercice"),
			"description": src.get("description") or "",
		}
		if target_meta.has_field("attachment"):
			payload["attachment"] = file_url
		elif target_meta.has_field("source_file"):
			payload["source_file"] = file_url
		if target_meta.has_field("file_name") and src.get("file_name"):
			payload["file_name"] = src.get("file_name")
		new_doc = frappe.get_doc(payload).insert()

		# Re-point File record
		for f_name in frappe.get_all("File", filters={"file_url": file_url, "attached_to_name": name}, pluck="name"):
			frappe.db.set_value(
				"File",
				f_name,
				{
					"attached_to_doctype": target_doctype,
					"attached_to_name": new_doc.name,
					"attached_to_field": "attachment" if target_meta.has_field("attachment") else "source_file",
				},
			)
		frappe.delete_doc(source_doctype, name)
	except Exception:
		frappe.db.rollback(save_point="move_facturation_doc")
		raise

	return {"ok": True, "source_doctype": source_doctype, "target_doctype": target_doctype, "name": new_doc.name, "mvt": new_doc.get("mvt") or new_doc.name}


def _model_sees_images(model: str | None) -> bool:
	"""Flow's own rule: only a model known to be text-only gets no images, and for such a
	model a PDF keeps going as the file it is."""
	try:
		from flow_harness.model.catalog import model_supports_images

		model_id = frappe.db.get_value("Flow Model", model, "model_id") if model else None
		return not model_id or model_supports_images(model_id) is not False
	except Exception:
		return True


def _page_file_name(pdf_name: str, tag: str, page: int) -> str:
	stem = re.sub(r"[^A-Za-z0-9_-]+", "_", os.path.splitext(os.path.basename(pdf_name or ""))[0]).strip("_")[:60]
	return f"{stem or 'document'}-{tag}_page_{page:02d}.png"


def _owned_file(doctype: str, name: str, fieldname: str, file_name: str, content: bytes) -> str:
	"""A private File the session user owns, attached to the document: the one already there
	under that name, else a new one. Flow only takes files their uploader sent."""
	existing = frappe.db.get_value(
		"File",
		{"attached_to_doctype": doctype, "attached_to_name": name, "file_name": file_name, "owner": frappe.session.user},
		"name",
	)
	if existing:
		return existing
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"is_private": 1,
			"content": content,
			"attached_to_doctype": doctype,
			"attached_to_name": name,
			"attached_to_field": fieldname,
		}
	)
	file_doc.insert()
	return file_doc.name


def _flow_attachment_files(file_doc, doctype: str, name: str, fieldname: str, *, vision: bool) -> tuple[list[str], str]:
	"""The Files to send to Flow for a document's attachment, and a line for the prompt.

	Flow only accepts files the caller uploaded: an image someone else owns is copied into
	one the session user owns. A PDF goes as images of its pages when the model can see
	them; its extracted text stays in the prompt as secondary context. The caller must be
	allowed to read the document and the file; attaching follows File's own permission checks.
	"""
	frappe.has_permission(doctype, "read", name, throw=True)
	frappe.has_permission("File", "read", doc=file_doc, throw=True)
	ext = os.path.splitext(file_doc.file_name or file_doc.file_url or "")[1].lower().lstrip(".")

	if ext == "pdf" and vision:
		content = file_doc.get_content()
		tag = hashlib.sha1(content).hexdigest()[:8]  # follows the PDF's bytes: another one renders anew
		pages = render_pdf_pages_to_png(content)
		if not pages:
			return [], ""
		files = [
			_owned_file(doctype, name, fieldname, _page_file_name(file_doc.file_name, tag, index), png)
			for index, png in enumerate(pages, start=1)
		]
		note = _("Pages 1-{0} of {1} are attached as images: read them. The text below is only OCR context and may be wrong.").format(
			len(pages), file_doc.file_name
		)
		return files, note

	if ext in IMAGE_FILE_EXTENSIONS and file_doc.owner != frappe.session.user:
		return [_owned_file(doctype, name, fieldname, file_doc.file_name, file_doc.get_content())], ""

	return [file_doc.name], ""


def _document_file(doctype: str, docname: str, file_url: str):
	"""The File behind a document's attachment: the one attached to that document, else any
	other with that URL."""
	name = frappe.db.get_value(
		"File", {"file_url": file_url, "attached_to_doctype": doctype, "attached_to_name": docname}, "name"
	)
	name = name or frappe.db.get_value("File", {"file_url": file_url}, "name")
	return frappe.get_doc("File", name) if name else None


def _per_doc_prompt_and_attachments(
	doctype: str, docname: str, tab_prompt: str = "", tab_schema: str = "", *, vision: bool = True
) -> tuple[str, list[str]]:
	"""Collect one document's prompt (from tab, Print Format, Template Prompt, validator) + OCR
	text, and the Files to send with it."""
	parts: list[str] = []
	attachment_files: list[str] = []

	if not frappe.db.exists(doctype, docname):
		return f"Document `{docname}` not found.", []

	doc = frappe.get_doc(doctype, docname)
	file_url = doc.get("attachment") or doc.get("source_file") or ""
	file_doc = _document_file(doctype, docname, file_url) if file_url else None
	if file_doc:
		fieldname = "attachment" if doc.get("attachment") else "source_file"
		attachment_files, note = _flow_attachment_files(file_doc, doctype, docname, fieldname, vision=vision)
		if note:
			parts.append(f"**Attached page images:** {note}")

	parts.append(f"### Document: {doctype} `{docname}` (MVT: `{doc.get('mvt') or docname}`, File: `{doc.get('file_name') or file_url or 'none'}`)")

	# 1. Exact prompt & JSON schema from the document's JSON & Prompt tab (when provided)
	if (tab_prompt or "").strip():
		parts.append("**Document Tab Prompt:**\n" + tab_prompt.strip()[:3500])
	if (tab_schema or "").strip():
		parts.append("**Document JSON Schema:**\n```json\n" + tab_schema.strip()[:4500] + "\n```")

	# 2. Check supplier/client/bank/month-specific Print Format extraction_schema if any
	pf_map = {
		"Facture Achat": ("Payable Print Format", "supplier"),
		"RS Achat": ("Payable Print Format", "supplier"),
		"Releve Achat": ("Payable Print Format", "supplier"),
		"Facture Vente": ("Receivable Print Format", "client"),
		"RS Vente": ("Receivable Print Format", "client"),
		"Releve Vente": ("Receivable Print Format", "client"),
		"Releve Bancaire": ("Treasury Print Format", "bank"),
		"Remise de Cheque": ("Treasury Print Format", "bank"),
		"Versement Espece": ("Treasury Print Format", "bank"),
		"Mensuelle": ("Declaration Print Format", "month"),
		"Ledger": ("Reports Print Format", "ledger_type"),
	}
	if doctype in pf_map and not (tab_schema or "").strip():
		pf_dt, link_field = pf_map[doctype]
		meta_pf = frappe.get_meta(pf_dt)
		pf_fields = ["name", "template_title", "extraction_schema", "editor_mode", "html_code", "python_code"]
		for opt in ("status", "validation_status", "is_default"):
			if meta_pf.has_field(opt):
				pf_fields.append(opt)
		candidates = []
		link_val = doc.get(link_field)
		if link_val and meta_pf.has_field(link_field):
			candidates = frappe.get_all(
				pf_dt,
				filters={"category": doctype, link_field: link_val},
				fields=pf_fields,
				order_by="modified desc",
				limit_page_length=3,
			)
		if not candidates:
			candidates = frappe.get_all(
				pf_dt,
				filters={"category": doctype},
				fields=pf_fields,
				order_by="modified desc",
				limit_page_length=5,
			)
		if candidates:
			# Prefer Active + Passed validation + default templates
			candidates.sort(
				key=lambda r: (
					1 if r.get("status") == "Active" else 0,
					1 if str(r.get("validation_status") or "").startswith("Passed") else 0,
					1 if r.get("is_default") else 0,
				),
				reverse=True,
			)
			best_pf = candidates[0]
			pf_label = best_pf.get("template_title") or best_pf.name
			if (best_pf.get("extraction_schema") or "").strip():
				parts.append(
					f"**Matched Print Format Schema ({pf_label} · {best_pf.get('editor_mode') or 'HTML/CSS'}):**\n```json\n{best_pf.extraction_schema[:3500]}\n```"
				)
			# Extract template-meta & Jinja placeholder field hints for higher OCR accuracy
			import re as _re
			code_blob = (best_pf.get("html_code") or "") if (best_pf.get("editor_mode") != "Python") else (best_pf.get("python_code") or "")
			hints: list[str] = []
			m_meta = _re.search(r'<script[^>]*id=["\']template-meta["\'][^>]*>(.*?)</script>', code_blob, _re.S | _re.I)
			if m_meta:
				hints.append("template-meta JSON:\n" + m_meta.group(1).strip()[:2000])
			placeholders = sorted(set(_re.findall(r'\{\{\s*((?:header|line|totals|extra)\.[a-zA-Z0-9_]+)', code_blob)))
			if placeholders:
				hints.append("Expected fields from Print Format: " + ", ".join(placeholders[:60]))
			if hints:
				parts.append(f"**Print Format Detection Hints ({pf_label}):**\n" + "\n".join(hints))

	# 3. Local PyMuPDF / RapidOCR extracted text so both VLM and text LLMs see document contents
	if file_url:
		disk_path = _resolve_file_path(file_url)
		if disk_path:
			ext = _extract_text_from_file(disk_path)
			if (ext.get("text") or "").strip():
				parts.append(f"**Local OCR Text ({ext.get('source')}, {ext.get('pages')} page(s)):**\n```text\n{ext['text'][:6000]}\n```")

	return "\n\n".join(parts), attachment_files


def _canonical_prompt(doctype: str) -> str:
	"""The DocType's prompt & contract, for a session that got no prompt of its own."""
	try:
		from erpnext.custom_modules.facturation.flow_tools import get_facturation_prompt
		from frappe.flow.lib.tool import ToolContext

		pdata = get_facturation_prompt(doctype, ctx=ToolContext(session=None, user=frappe.session.user))
		return (pdata.get("prompt") or "").strip()[:3500]
	except Exception:
		return ""


def _failure_summary(failed: list[dict[str, Any]]) -> str:
	return "; ".join(f"{f['name']}: {f['error']}" for f in failed[:3])[:300]


def _run_extraction(
	doctype: str,
	names: list[str],
	agent: str | None,
	model: str,
	*,
	approval: str,
	extra_prompt: str,
	tab_prompt: str,
	tab_schema: str,
) -> dict[str, Any]:
	"""One Flow session per document: a session that carried several documents' pages and
	OCR text mixed them up. The response keeps the fields of a single session, those of
	the first run, beside `runs` (one per document) and `failed`."""
	from frappe.flow.lib.session import new_session

	vision = _model_sees_images(model)
	canonical: str | None = None  # looked up once, for every document without a prompt of its own
	runs: list[dict[str, Any]] = []
	failed: list[dict[str, Any]] = []
	for index, name in enumerate(names):
		doc_prompt, doc_schema = (tab_prompt, tab_schema) if index == 0 else ("", "")
		try:
			section, attachments = _per_doc_prompt_and_attachments(
				doctype, name, tab_prompt=doc_prompt, tab_schema=doc_schema, vision=vision
			)
			if doc_prompt.strip():
				prompt_prefix = ""
			else:
				canonical = _canonical_prompt(doctype) if canonical is None else canonical
				prompt_prefix = f"**Canonical {doctype} Prompt & Contract:**\n{canonical}\n\n" if canonical else ""
			message = (
				f"Process the following {doctype} document using its prompt, JSON structure, attached file, and OCR text below:\n\n"
				+ prompt_prefix
				+ section
				+ "\n\nWorkflow:\n"
				+ f"1. Verify the document matches `{doctype}`.\n"
				+ f"2. Call `get_facturation_document` if needed, extract all fields matching the document's prompt/schema (Tunisian 3-decimal precision), and save with the matching `save_*` tool.\n"
				+ "3. Update OCR status via `mark_facturation_ocr_status`."
			)
			if (extra_prompt or "").strip():
				message += f"\n\nExtra user instructions: {extra_prompt.strip()}"
			session = new_session(agent, model=model, title=f"Facturation VLM · {doctype} · {name}"[:140], source="Agent", approval_mode=approval)
			run_doc = session.chat(message, attachments=attachments or None, reference_doctype=doctype, reference_name=name)
			runs.append(
				{
					"doctype": doctype,
					"name": name,
					"session_name": session.name,
					"run_name": run_doc.name,
					"status": run_doc.status,
					"agent": session.agent,
					"model": session.model or model,
					"flow_url": f"/flow/{session.name}",
				}
			)
		except Exception as exc:
			failed.append({"doctype": doctype, "name": name, "error": str(exc)[:300]})

	if not runs:
		return {"ok": False, "error": _failure_summary(failed) or _("No Flow session was started."), "flow_url": "/flow", "runs": [], "failed": failed}
	return {"ok": True, **runs[0], "error": _failure_summary(failed), "runs": runs, "failed": failed}


@frappe.whitelist(methods=["POST"])
def run_ai_helper(
	mode: str,
	doctype: str,
	agent: str = "",
	model: str = "",
	names: str | list[str] = "[]",
	prompt: str = "",
	template_context: str | dict[str, Any] = "{}",
	tab_prompt: str = "",
	tab_schema: str = "",
	auto_approve: int = 0,
) -> dict[str, Any]:
	"""Launch a real Frappe Flow session with the chosen Agent & Model: one per document
	when extracting, so that no session mixes the pages and OCR text of several."""
	from frappe.flow.lib.session import new_session

	name_list = json.loads(names) if isinstance(names, str) else list(names or [])
	tpl_ctx = json.loads(template_context) if isinstance(template_context, str) else dict(template_context or {})
	approval = "Auto-approve" if cint(auto_approve) else "Auto"

	if mode == "extract":
		if doctype not in FACTURATION_DOCTYPES:
			frappe.throw(_("Unsupported Facturation DocType: {0}").format(doctype))
		selected_agent = agent or ("erpnext/facturation-vlm" if frappe.db.exists("Flow Agent", "erpnext/facturation-vlm") else None)
		title = message = ""
	elif mode == "generate":
		if doctype not in PRINT_FORMAT_DOCTYPES:
			frappe.throw(_("Unsupported Print Format DocType: {0}").format(doctype))
		selected_agent = agent or ("erpnext/facturation-print-formats" if frappe.db.exists("Flow Agent", "erpnext/facturation-print-formats") else None)
		cat = tpl_ctx.get("category") or ""
		ed_mode = tpl_ctx.get("editor_mode") or "HTML/CSS"
		tpl_name = tpl_ctx.get("name") or ""
		title = f"Print Format AI · {cat or doctype}"
		message = (
			f"Generate or improve a Facturation Print Format template:\n"
			f"- DocType: `{doctype}`\n"
			f"- Name: `{tpl_name or '(new unsaved template)'}`\n"
			f"- Category: `{cat}`\n"
			f"- Editor Mode: `{ed_mode}`\n\n"
			f"User request: {(prompt or 'Generate a clean, validated Tunisian accounting template.').strip()}\n\n"
			f"Always call `get_template_validator_guide` for `{cat}` first, validate your result with `validate_print_format_template`, and ask before saving."
		)
	else:
		frappe.throw(_("Unsupported AI Helper mode: {0}").format(mode))

	selected_model = model or frappe.db.get_single_value("Flow Settings", "default_model") or None
	if not selected_model:
		return {
			"ok": False,
			"error": _("No Flow Model configured. Enable a free model in Flow Dashboard → Free Models."),
			"flow_url": "/flow/dashboard/models",
		}

	if mode == "extract":
		return _run_extraction(
			doctype,
			name_list,
			selected_agent,
			selected_model,
			approval=approval,
			extra_prompt=prompt,
			tab_prompt=tab_prompt,
			tab_schema=tab_schema,
		)

	try:
		session = new_session(
			selected_agent,
			model=selected_model,
			title=title[:140],
			source="Agent",
			approval_mode=approval,
		)
		run_doc = session.chat(message)
		return {
			"ok": True,
			"session_name": session.name,
			"run_name": run_doc.name,
			"status": run_doc.status,
			"agent": session.agent,
			"model": session.model or selected_model,
			"flow_url": f"/flow/{session.name}",
		}
	except Exception as exc:
		return {
			"ok": False,
			"error": str(exc)[:300],
			"flow_url": "/flow",
		}


@frappe.whitelist()
def get_helper_run_status(run_name: str) -> dict[str, Any]:
	"""Poll live status, pending approvals, & output preview of a Flow Run launched from the floating panel."""
	if not run_name or not frappe.db.exists("Flow Run", run_name):
		return {"status": "Unknown", "output": "", "error": _("Run not found.")}
	frappe.has_permission("Flow Run", "read", run_name, throw=True)
	row = frappe.db.get_value(
		"Flow Run",
		run_name,
		["name", "status", "output", "error", "iterations", "session", "questions", "approval_seq"],
		as_dict=True,
	)
	questions = []
	if row.questions:
		try:
			parsed_q = json.loads(row.questions)
			if isinstance(parsed_q, list):
				questions = parsed_q
		except Exception:
			pass
	return {
		"name": row.name,
		"run_name": row.name,
		"status": row.status,
		"output": (row.output or "")[:2500],
		"error": (row.error or "")[:500],
		"iterations": cint(row.iterations),
		"session": row.session,
		"questions": questions,
		"approval_seq": row.approval_seq,
		"flow_url": f"/flow/{row.session}" if row.session else "/flow",
	}


@frappe.whitelist(methods=["POST"])
def resolve_helper_approval(run_name: str, decision: str = "Approve") -> dict[str, Any]:
	"""Approve or deny pending tool calls on a paused Flow Run directly from the floating panel."""
	from frappe.flow.api.api import resume

	dec = "Approve" if str(decision).strip().lower().startswith("app") else "Deny"
	row = frappe.db.get_value(
		"Flow Run",
		run_name,
		["session", "questions", "approval_seq"],
		as_dict=True,
	)
	if not row or not row.session:
		frappe.throw(_("Flow Run {0} not found.").format(run_name))
	questions = json.loads(row.questions or "[]")
	answers = {q["id"]: dec for q in questions if isinstance(q, dict) and q.get("id")}
	if not answers:
		frappe.throw(_("No pending tool calls to resolve."))
	return resume(row.session, answers, approval_seq=row.approval_seq)


@frappe.whitelist()
def list_recent_facturation_records(doctype: str, limit: int = 50) -> list[dict[str, Any]]:
	"""Return recent Facturation records (scoped to active Entreprise/Exercice when set) for the panel picker."""
	if doctype not in FACTURATION_DOCTYPES:
		frappe.throw(_("Unsupported Facturation DocType: {0}").format(doctype))
	frappe.has_permission(doctype, "read", throw=True)
	meta = frappe.get_meta(doctype)
	filters: dict[str, Any] = {}
	try:
		from erpnext.custom_modules.organization.context import get_context

		ctx = get_context() or {}
		if ctx.get("entreprise") and meta.has_field("entreprise"):
			filters["entreprise"] = ctx["entreprise"]
		if ctx.get("exercice") and meta.has_field("exercice"):
			filters["exercice"] = ctx["exercice"]
	except Exception:
		pass
	fields = ["name"]
	for f in ("mvt", "file_name", "posting_date", "ocr_status", "entry_status", "attachment"):
		if meta.has_field(f):
			fields.append(f)
	return frappe.get_all(
		doctype,
		filters=filters,
		fields=fields,
		order_by="creation desc",
		limit_page_length=max(1, min(100, cint(limit) or 50)),
	)

# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Envoi Multiple des documents: upload files and create one Facturation
document per file (supplier/customer/bank_account filled later on the form;
the MVT/journal come from the normal autoname)."""

import json
import os

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from erpnext.custom_modules.facturation.facturation_base import JOURNAL_BY_DOCTYPE
from erpnext.custom_modules.facturation import mensuelle_checks, mensuelle_workbook
from erpnext.custom_modules.organization.context import (
	require_context,
	validate_date_in_exercice,
	validate_exercice_open,
)

FACTURATION_DOCTYPES = tuple(JOURNAL_BY_DOCTYPE)
# File records attached to one of these doctypes are considered consumed
ATTACHED_DOCTYPES = tuple(FACTURATION_DOCTYPES)

PER_FILE_SAVEPOINT = "envoi_multiple_file"


@frappe.whitelist()
def get_upload_targets() -> dict:
	"""Type document options: the Facturation doctypes the user may create,
	grouped Payable / Receivable / Treasury / Declaration."""
	groups = {
		"Payable": ("Facture Achat", "RS Achat", "Releve Achat", "Lettre de Change"),
		"Receivable": ("Facture Vente", "RS Vente", "Releve Vente"),
		"Treasury": ("Releve Bancaire", "Remise de Cheque", "Versement Espece"),
		"Declaration": ("Mensuelle",),
	}
	out = []
	for group, doctypes in groups.items():
		allowed = [doctype for doctype in doctypes if frappe.has_permission(doctype, "create")]
		if allowed:
			out.append({"group": _(group), "doctypes": allowed})
	return {"groups": out}


@frappe.whitelist()
def send_documents(doctype: str, month: int, year: int, files: str) -> dict:
	"""Create one Facturation document per uploaded file_url.

	Files already attached to a Facturation document are skipped; one
	failure rolls back only its own savepoint. The File record is re-attached
	to the created document (attached_to_field = attachment). The documents
	belong to the dock context's Entreprise/Exercice: a closed Exercice or a
	month outside it is refused."""
	if doctype not in FACTURATION_DOCTYPES:
		frappe.throw(_("{0} is not a Facturation document").format(doctype))
	if not frappe.has_permission(doctype, "create"):
		frappe.throw(_("Not permitted to create {0}").format(doctype), frappe.PermissionError)

	month = cint(month)
	year = cint(year)
	if not 1 <= month <= 12 or not year:
		frappe.throw(_("Choose a month and a year."))

	urls = json.loads(files or "[]")
	if not urls:
		frappe.throw(_("No files to attach."))

	context = require_context()
	validate_exercice_open(context)
	posting_date = f"{year:04d}-{month:02d}-01"
	validate_date_in_exercice(posting_date, context, _("Date piece"))

	results = []
	for index, file_url in enumerate(urls):
		savepoint = f"{PER_FILE_SAVEPOINT}_{index}"
		try:
			frappe.db.savepoint(savepoint)
			attached_to = _attached_to_facturation(file_url)
			if attached_to:
				# already consumed by a Facturation document: skipped, not an error
				results.append(
					{"file_url": file_url, "name": attached_to, "ok": 1, "skipped": 1, "error": ""}
				)
				continue
			name = _create_document(doctype, file_url, posting_date)
			_attach_file(file_url, doctype, name)
			results.append({"file_url": file_url, "name": name, "ok": 1, "skipped": 0, "error": ""})
		except Exception as error:
			frappe.db.rollback(save_point=savepoint)
			results.append({"file_url": file_url, "name": "", "ok": 0, "error": str(error)})

	return {"results": results}


def _attached_to_facturation(file_url: str) -> str:
	"""The Facturation document already carrying this file_url, if any."""
	return frappe.db.get_value(
		"File",
		{"file_url": file_url, "attached_to_doctype": ("in", ATTACHED_DOCTYPES)},
		"attached_to_name",
	)


def _create_document(doctype: str, file_url: str, posting_date: str) -> str:
	"""Create the upload document with the base fields only. The Entreprise
	and Exercice come from the context through the doctype's before_insert."""
	doc = frappe.new_doc(doctype)
	doc.posting_date = posting_date
	doc.attachment = file_url
	doc.status = "Pending"
	if doc.meta.has_field("ocr_status"):
		doc.ocr_status = "Non traite"
	doc.insert(ignore_mandatory=True)
	return doc.name


def _attach_file(file_url: str, doctype: str, docname: str) -> None:
	frappe.db.set_value(
		"File",
		{"file_url": file_url},
		{
			"attached_to_doctype": doctype,
			"attached_to_name": docname,
			"attached_to_field": "attachment",
		},
		update_modified=False,
	)

# ── Mensuelle workbook import (goal: one Mensuelle per monthly sheet) ────────

MENSUELLE_DOCTYPE = "Mensuelle"
DECLARATION_DOCTYPE = "Declaration Transaction"


def _resolve_local_path(file_url: str) -> str:
	"""The on-disk path of an uploaded private/public file."""
	file_path = frappe.utils.file_manager.get_file_path(file_url or "")
	if not file_path or not os.path.exists(file_path):
		frappe.throw(_("Fichier introuvable sur le serveur: {0}").format(file_url or ""))
	return file_path


def _normalize_matricule(value: str) -> str:
	return "".join(ch for ch in str(value or "").upper() if ch.isalnum())


def _check_sheet_header(extracted: dict, matricule: str, expected_year: int) -> list[str]:
	"""The header checks beyond the extraction errors: the tax ID must match
	the context Entreprise's matricule fiscal, the year the context Exercice's
	annee, and the sheet-name month the header digits."""
	errors = list(extracted.get("errors") or [])
	sheet_tax_id = _normalize_matricule(extracted.get("tax_id") or "")
	if matricule:
		if not sheet_tax_id:
			errors.append(_("Identifiant fiscal absent de l'entete de la feuille."))
		elif sheet_tax_id != matricule[: len(sheet_tax_id)]:
			errors.append(
				_("Identifiant fiscal de l'entete ({0}) different du matricule de l'entreprise ({1}).").format(
					sheet_tax_id, matricule
				)
			)
	year = (extracted.get("year") or "").strip()
	if expected_year and year and year != str(expected_year):
		errors.append(_("Annee de l'entete ({0}) differente de l'exercice courant ({1}).").format(year, expected_year))
	sheet_month = mensuelle_workbook.parse_sheet_month(extracted.get("sheet") or "")
	header_month = (extracted.get("month") or "").strip()
	if sheet_month and header_month and header_month != f"{sheet_month:02d}":
		errors.append(
			_("Mois de l'entete ({0}) different du mois de la feuille ({1:02d}).").format(header_month, sheet_month)
		)
	return errors


def _existing_mensuelle(entreprise: str, exercice: str, month: str) -> dict | None:
	"""The Mensuelle of the same entreprise / exercice / month, if any."""
	name = frappe.db.get_value(
		MENSUELLE_DOCTYPE,
		{"entreprise": entreprise, "exercice": exercice, "period_month": month},
		["name", "status"],
		as_dict=True,
	)
	return name


def _existing_declaration(entreprise: str, exercice: str, month: str) -> dict | None:
	"""The month's ledger-computed Declaration Transaction (Principale)."""
	name = frappe.db.get_value(
		DECLARATION_DOCTYPE,
		{
			"entreprise": entreprise,
			"exercice": exercice,
			"mois": month,
			"type_declaration": "Principale",
		},
		["name", "status"],
		as_dict=True,
	)
	return name


@frappe.whitelist(methods=["POST"])
def preview_mensuelle_workbook(file_url: str) -> dict:
	"""Dry run over one Déclaration Mensuelle workbook: one row per monthly
	sheet with its month, layout, header/extraction errors and whether a
	Mensuelle document already exists. Nothing is written."""
	if not frappe.has_permission(MENSUELLE_DOCTYPE, "create"):
		frappe.throw(_("Not permitted to create {0}").format(MENSUELLE_DOCTYPE), frappe.PermissionError)
	context = require_context()
	validate_exercice_open(context)

	matricule = _normalize_matricule(
		frappe.db.get_value("Entreprise", context["entreprise"], "matricule_fiscal") or ""
	)
	expected_year = frappe.db.get_value("Exercice", context["exercice"], "annee")

	payload = mensuelle_workbook.extract_workbook(_resolve_local_path(file_url))
	sheets = []
	for extracted in payload["sheets"]:
		month_number = mensuelle_workbook.parse_sheet_month(extracted["sheet"])
		month = f"{month_number:02d}" if month_number else ""
		errors = _check_sheet_header(extracted, matricule, expected_year)
		existing = _existing_mensuelle(context["entreprise"], context["exercice"], month) if month else None
		declaration = _existing_declaration(context["entreprise"], context["exercice"], month) if month else None
		sheets.append(
			{
				"sheet": extracted["sheet"],
				"month": month,
				"layout": extracted["layout"],
				"errors": errors,
				"ok": 1 if not errors else 0,
				"existing_mensuelle": existing.name if existing else "",
				"existing_status": existing.status if existing else "",
				"declaration": declaration.name if declaration else "",
				"declaration_status": declaration.status if declaration else "",
			}
		)
	return {
		"file_url": file_url,
		"entreprise": context["entreprise"],
		"exercice": context["exercice"],
		"sheets": sheets,
		"recap_months": sorted(payload["recap"].keys()),
	}


def _mensuelle_lines(extracted: dict) -> list[dict]:
	"""The declared figures as Mensuelle Ligne rows, mapped to the Axeane
	rubrique codes. For RS 1% and RS 3% the AMOUNT is the typed value (the
	base is back-derived in the sheet) — both travel as declared."""
	rows = []
	for mapping in mensuelle_workbook.RUBRIQUE_MAP:
		base = (extracted["figures"].get(mapping["base"]) or {}) if mapping["base"] else {}
		montant = extracted["figures"].get(mapping["montant"]) or {}
		if montant.get("value") is None and not (base.get("value") is not None):
			continue
		formula = montant.get("formula") or base.get("formula") or ""
		rows.append(
			{
				"code_rubrique": mapping["code"],
				"libelle": mapping["libelle"],
				"base_declaree": float(base["value"]) if base.get("value") is not None else None,
				"montant_declare": float(montant["value"]) if montant.get("value") is not None else None,
				"source_cell": montant.get("cell") or "",
				"raw_formula": str(formula) if formula else "",
			}
		)
	# the taxable pay (the sheet's own cell): the RECAP's S.IMPOS column and
	# the derived CNSS (S.BRUT - S.IMPOS) read it — no Declaration Transaction
	# counterpart, so the checks skip it
	s_impos = extracted["figures"].get("s_impos") or {}
	if s_impos.get("value") is not None:
		rows.append(
			{
				"code_rubrique": "S_IMPOS",
				"libelle": "Salaire imposable",
				"base_declaree": float(s_impos["value"]),
				"montant_declare": None,
				"source_cell": s_impos.get("cell") or "",
				"raw_formula": str(s_impos.get("formula") or ""),
			}
		)
	return rows


def _attach_sheet_file(source_path: str, sheet_name: str, docname: str, month: str, year: int) -> str:
	"""The values-only single-sheet copy as a PRIVATE File attached to the
	Mensuelle (the XLSX view reads it). Returns the file_url."""
	content = mensuelle_workbook.build_sheet_copy(source_path, sheet_name)
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"DM_{year}_{month}_declaree.xlsx",
			"is_private": 1,
			"attached_to_doctype": MENSUELLE_DOCTYPE,
			"attached_to_name": docname,
			"attached_to_field": "sheet_file",
			"folder": "Home/Attachments",
			"content": content,
		}
	)
	file_doc.insert(ignore_permissions=True)
	return file_doc.file_url


@frappe.whitelist(methods=["POST"])
def import_mensuelle_workbook(file_url: str, overwrite: int = 0) -> dict:
	"""Create one Mensuelle (status Pending) per monthly sheet of the
	workbook. Duplicates (same entreprise, exercice, month) are skipped, or
	replaced only when overwrite=1 and their status is still Pending. One
	failing sheet rolls back its own savepoint."""
	if not frappe.has_permission(MENSUELLE_DOCTYPE, "create"):
		frappe.throw(_("Not permitted to create {0}").format(MENSUELLE_DOCTYPE), frappe.PermissionError)
	context = require_context()
	validate_exercice_open(context)
	entreprise, exercice = context["entreprise"], context["exercice"]
	expected_year = frappe.db.get_value("Exercice", exercice, "annee")
	overwrite = cint(overwrite)

	matricule = _normalize_matricule(
		frappe.db.get_value("Entreprise", entreprise, "matricule_fiscal") or ""
	)
	source_path = _resolve_local_path(file_url)
	payload = mensuelle_workbook.extract_workbook(source_path)

	results = []
	first_created = False
	for extracted in payload["sheets"]:
		month_number = mensuelle_workbook.parse_sheet_month(extracted["sheet"])
		month = f"{month_number:02d}" if month_number else ""
		errors = _check_sheet_header(extracted, matricule, expected_year)
		if errors:
			results.append({"sheet": extracted["sheet"], "month": month, "ok": 0, "skipped": 0, "replaced": 0, "name": "", "error": " ; ".join(errors)})
			continue

		savepoint = "mensuelle_sheet"
		try:
			frappe.db.savepoint(savepoint)
			existing = _existing_mensuelle(entreprise, exercice, month)
			if existing and not (overwrite and existing.status == "Pending"):
				frappe.db.rollback(save_point=savepoint)
				reason = (
					_("existe deja (statut {0})").format(existing.status)
					if not overwrite
					else _("statut {0}: seul un document Pending est remplacable").format(existing.status)
				)
				results.append(
					{"sheet": extracted["sheet"], "month": month, "ok": 1, "skipped": 1, "replaced": 0, "name": existing.name, "error": reason}
				)
				continue

			total_figure = (extracted["figures"].get("total") or {}).get("value")
			values = {
				"posting_date": f"{expected_year:04d}-{month}-01",
				"period_month": month,
				"period_year": expected_year,
				"reference_number": f"DM {month}",
				"status": "Pending",
				"ocr_status": "Non traite",
				"attachment": file_url,
				"source_file": file_url,
				"source_sheet": extracted["sheet"],
				"layout_profile": extracted["layout"] or "",
				"declared_total": float(total_figure) if total_figure is not None else None,
				"check_status": "Non verifie",
				"lignes": _mensuelle_lines(extracted),
			}

			if existing:
				doc = frappe.get_doc(MENSUELLE_DOCTYPE, existing.name)
				doc.set("lignes", [])
				for key, value in values.items():
					if key == "lignes":
						continue
					doc.set(key, value)
				doc.save()
				replaced = 1
			else:
				doc = frappe.new_doc(MENSUELLE_DOCTYPE)
				for key, value in values.items():
					if key == "lignes":
						continue
					doc.set(key, value)
				for line in values["lignes"]:
					doc.append("lignes", {k: v for k, v in line.items() if v is not None})
				doc.insert()
				replaced = 0

			# the values-only single-sheet copy (private), attached to the doc
			sheet_url = _attach_sheet_file(source_path, extracted["sheet"], doc.name, month, expected_year)
			frappe.db.set_value(
				MENSUELLE_DOCTYPE,
				doc.name,
				"sheet_file",
				sheet_url,
				update_modified=False,
			)

			# the uploaded workbook's File record follows the first created doc
			if not first_created:
				frappe.db.set_value(
					"File",
					{"file_url": file_url},
					{
						"attached_to_doctype": MENSUELLE_DOCTYPE,
						"attached_to_name": doc.name,
						"attached_to_field": "attachment",
					},
					update_modified=False,
				)
				first_created = True

			results.append(
				{"sheet": extracted["sheet"], "month": month, "ok": 1, "skipped": 0, "replaced": replaced, "name": doc.name, "error": ""}
			)
		except Exception as error:
			frappe.db.rollback(save_point=savepoint)
			results.append(
				{"sheet": extracted["sheet"], "month": month, "ok": 0, "skipped": 0, "replaced": 0, "name": "", "error": str(error)}
			)

	return {"file_url": file_url, "results": results}


def _declaration_payload(entreprise: str, exercice: str, month: str) -> dict | None:
	"""The month's Principale Declaration Transaction as the pure checks read
	it (lines + totals + the portal receipt), or None when the month was never
	computed."""
	name = frappe.db.get_value(
		DECLARATION_DOCTYPE,
		{
			"entreprise": entreprise,
			"exercice": exercice,
			"mois": month,
			"type_declaration": "Principale",
		},
		"name",
	)
	if not name:
		return None
	doc = frappe.get_doc(DECLARATION_DOCTYPE, name)
	return {
		"name": doc.name,
		"status": doc.status,
		"lines": [
			{
				"code": line.code,
				"montant_brut": float(line.montant_brut or 0),
				"retenu": float(line.retenu or 0),
			}
			for line in (doc.rubriques or [])
		],
		"tva_collectee": float(doc.tva_collectee or 0),
		"tva_deductible": float(doc.tva_deductible or 0),
		"tva_a_payer": float(doc.tva_a_payer or 0),
		"credit_suivant": float(doc.credit_suivant or 0),
		"total_a_payer": float(doc.total_a_payer or 0),
		"total_rs": float(doc.total_rs or 0),
		"total_tfp": float(doc.total_tfp or 0),
		"total_foprolos": float(doc.total_foprolos or 0),
		"total_timbre": float(doc.total_timbre or 0),
		"total_tcl": float(doc.total_tcl or 0),
		"portal": {
			"lines": [
				{
					"impot": line.impot,
					"montant_principal": float(line.montant_principal or 0),
					"deduction": float(line.deduction or 0),
					"taxe_due_ou_report": float(line.taxe_due_ou_report or 0),
					"penalites_retard": float(line.penalites_retard or 0),
					"total": float(line.total or 0),
				}
				for line in (doc.portail_lignes or [])
			],
			"montant_liquide": float(doc.montant_liquide or 0),
			"numero_declaration": doc.numero_declaration or "",
		}
		if doc.numero_declaration
		else None,
	}


def _sheet_check_payload(extracted: dict) -> dict:
	"""The extraction + the declared rubrique figures (the RUBRIQUE_MAP
	mapping, S_IMPOS excluded: it has no Declaration Transaction
	counterpart), so the checks' family C compares per rubrique."""
	rubriques = []
	for mapping in mensuelle_workbook.RUBRIQUE_MAP:
		base = None
		if mapping["base"]:
			base = (extracted["figures"].get(mapping["base"]) or {}).get("value")
		montant = (extracted["figures"].get(mapping["montant"]) or {}).get("value")
		rubriques.append({"code": mapping["code"], "base": base, "montant": montant})
	return {**extracted, "rubriques": rubriques}


@frappe.whitelist(methods=["POST"])
def verify_mensuelle(name: str) -> dict:
	"""Re-run the three check families over the stored source sheet and store
	the Controle rows, the check_status and checked_at."""
	doc = frappe.get_doc(MENSUELLE_DOCTYPE, name)
	doc.check_permission("write")
	context = require_context()
	if doc.entreprise != context["entreprise"] or doc.exercice != context["exercice"]:
		frappe.throw(_("La Mensuelle {0} appartient a un autre contexte comptable.").format(name))
	if not (doc.source_file and doc.source_sheet):
		frappe.throw(_("Aucune feuille source: cette Mensuelle n'a pas ete importee depuis un classeur."))

	payload = mensuelle_workbook.extract_workbook(_resolve_local_path(doc.source_file))
	extracted = next(
		(
			sheet
			for sheet in payload["sheets"]
			if sheet["sheet"].strip().lower() == doc.source_sheet.strip().lower()
		),
		None,
	)
	if extracted is None:
		frappe.throw(_("La feuille {0} est absente du classeur source.").format(doc.source_sheet))

	recap_row = payload["recap"].get(int(doc.period_month)) if doc.period_month else None
	dm = _declaration_payload(doc.entreprise, doc.exercice, doc.period_month)
	portal = (dm or {}).get("portal")
	result = mensuelle_checks.run_checks(_sheet_check_payload(extracted), recap_row, dm, portal=portal)

	doc.set("controles", [])
	for control in result["controls"]:
		doc.append(
			"controles",
			{
				"check_code": control["check_code"],
				"severity": control["severity"],
				"message": control["message"],
				"declare": control["declare"],
				"attendu": control["attendu"],
				"ecart": control["ecart"],
			},
		)
	doc.check_status = result["status"]
	doc.checked_at = now_datetime()
	doc.save()
	return {"status": result["status"], "controls": result["controls"]}


@frappe.whitelist()
def get_facture_achat_schema() -> dict:
	"""Return the canonical Facture Achat validator schema and attachment/OCR
	metadata helpers used by the facture-achat Frappe UI island."""
	from erpnext.custom_modules.facturation.template_validators.facture_achat import (
		FactureAchatValidator,
	)

	return {
		"doctype": "Facture Achat",
		"canonical": FactureAchatValidator.CANONICAL,
	}


@frappe.whitelist()
def get_attachment_preview_info(file_url: str) -> dict:
	"""Return preview metadata for a File URL (works for both saved and unsaved
	Facture Achat records in the split-view island viewer)."""
	if not file_url:
		return {"url": "", "kind": "none", "page_count": 0, "filename": ""}

	clean_url = file_url.split("?", 1)[0]
	filename = os.path.basename(clean_url) or file_url
	ext = os.path.splitext(clean_url)[1].lower()
	file_path = ""
	try:
		file_path = _resolve_local_path(file_url)
	except Exception:
		file_path = ""

	if ext == ".pdf":
		page_count = 0
		if file_path and os.path.isfile(file_path):
			try:
				import fitz

				pdf_doc = fitz.open(file_path)
				try:
					page_count = len(pdf_doc)
				finally:
					pdf_doc.close()
			except Exception:
				page_count = 0
		return {"url": file_url, "kind": "pdf", "page_count": page_count, "filename": filename}

	if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"):
		return {"url": file_url, "kind": "image", "page_count": 1, "filename": filename}

	return {"url": file_url, "kind": "other", "page_count": 0, "filename": filename}


@frappe.whitelist()
def render_attachment_pdf_page(file_url: str, page: int = 1, dpi: int = 160) -> dict:
	"""Render a single page of an uploaded PDF file_url to a PNG data URL."""
	import base64

	if not file_url:
		frappe.throw(_("Aucun fichier PDF fourni."))
	file_path = _resolve_local_path(file_url)
	if not file_path or not os.path.isfile(file_path):
		frappe.throw(_("Le fichier source est introuvable sur le serveur."))

	import fitz

	safe_dpi = max(72, min(int(dpi or 160), 240))
	pdf_doc = fitz.open(file_path)
	try:
		page_count = len(pdf_doc)
		if page_count <= 0:
			frappe.throw(_("Le document PDF ne contient aucune page."))
		page_num = max(1, min(int(page or 1), page_count))
		pix = pdf_doc.load_page(page_num - 1).get_pixmap(dpi=safe_dpi, alpha=False)
		b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
		return {
			"page": page_num,
			"page_count": page_count,
			"width": pix.width,
			"height": pix.height,
			"data_url": f"data:image/png;base64,{b64}",
		}
	finally:
		pdf_doc.close()


def _facture_achat_to_canonical(doc: dict) -> dict:
	"""Convert a Facture Achat dict (saved or unsaved) into the canonical
	FactureAchatValidator dataset structure."""
	from frappe.utils import flt

	items = doc.get("items") or []
	lines = []
	for row in items:
		qty = flt(row.get("qty"))
		pu = flt(row.get("pu_brut"), 3)
		rem = flt(row.get("rem_pct"))
		dc = flt(row.get("dc_pct"))
		tva = flt(row.get("tva_pct"))
		row_net = flt(row.get("net_ht"), 3) if row.get("net_ht") is not None else flt(qty * pu * (1 - rem / 100.0), 3)
		row_dc = flt(row_net * (dc / 100.0), 3)
		row_base = flt(row_net + row_dc, 3)
		row_tva = flt(row_base * (tva / 100.0), 3)
		row_ttc = flt(row.get("total_ttc"), 3) if row.get("total_ttc") is not None else flt(row_base + row_tva, 3)
		lines.append({
			"code": row.get("ref") or "",
			"designation": row.get("designation") or "",
			"unit": row.get("unit") or "",
			"quantity": qty,
			"unit_price": pu,
			"discount_percent": rem,
			"dc_percent": dc,
			"tva_rate": tva,
			"amount_ht": row_net,
			"amount_ttc": row_ttc,
		})

	taxes = doc.get("taxes") or []
	tva_by_rate = [
		{
			"rate": flt(t.get("rate")),
			"base": flt(t.get("base_amount"), 3),
			"amount": flt(t.get("tax_amount"), 3),
		}
		for t in taxes
	]

	return {
		"header": {
			"invoice_number": doc.get("reference_number") or doc.get("mvt") or doc.get("name") or "",
			"invoice_date": str(doc.get("posting_date") or ""),
			"due_date": str(doc.get("due_date") or ""),
			"order_number": doc.get("order_ref") or "",
			"delivery_number": doc.get("truck_code") or "",
			"doc_subtype": doc.get("doc_subtype") or "FACTURE ACHAT",
			"internal_stamp": doc.get("internal_stamp") or "",
			"payment_method": doc.get("payment_mode") or "",
			"currency": "TND",
			"supplier_name": doc.get("supplier_name_ocr") or doc.get("supplier") or "",
			"supplier_tax_id": doc.get("supplier_mf") or "",
			"supplier_ets": doc.get("supplier_ets") or "",
			"supplier_address": doc.get("supplier_address") or "",
			"client_name": doc.get("client_name") or "",
			"client_code": doc.get("client_code") or "",
			"client_address": doc.get("client_address") or "",
			"client_tax_id": doc.get("client_mf") or "",
		},
		"lines": lines,
		"totals": {
			"total_ht": flt(doc.get("total_brut_ht"), 3),
			"discount_total": flt(doc.get("total_remise"), 3),
			"net_ht": flt(doc.get("total_net_ht"), 3),
			"dc_total": flt(doc.get("total_dc"), 3),
			"tva_base": flt(doc.get("total_tva_base"), 3),
			"tva_total": flt(doc.get("total_tva"), 3),
			"tva_by_rate": tva_by_rate,
			"timbre": flt(doc.get("timbre_fiscal"), 3),
			"total_ttc": flt(doc.get("total_ttc"), 3),
			"amount_in_words": doc.get("amount_words") or "",
		},
		"extra": {
			"mvt": doc.get("mvt") or "",
			"journal": doc.get("journal") or "AC",
			"status": doc.get("status") or "Pending",
			"description": doc.get("description") or "",
		},
	}


def _fmt_tnd_html(value) -> str:
	from frappe.utils import flt

	return f"{flt(value, 3):,.3f}".replace(",", " ").replace(".", ",")


def _default_facture_achat_html(data: dict) -> str:
	"""Clean A4 Tunisian Facture Achat HTML used by the Print Designer / Chrome
	PDF engine when no Payable Print Format template is assigned to the supplier."""
	from html import escape

	h = data.get("header") or {}
	lines = data.get("lines") or []
	tot = data.get("totals") or {}
	tva_rows = tot.get("tva_by_rate") or []

	rows_html = ""
	for r in lines:
		rows_html += (
			"<tr>"
			f"<td class='mono'>{escape(str(r.get('code') or ''))}</td>"
			f"<td>{escape(str(r.get('designation') or ''))}</td>"
			f"<td class='c'>{escape(str(r.get('unit') or ''))}</td>"
			f"<td class='n'>{r.get('quantity') or 0:g}</td>"
			f"<td class='n'>{_fmt_tnd_html(r.get('unit_price'))}</td>"
			f"<td class='n'>{r.get('discount_percent') or 0:g}%</td>"
			f"<td class='n b'>{_fmt_tnd_html(r.get('amount_ht'))}</td>"
			f"<td class='n'>{r.get('dc_percent') or 0:g}%</td>"
			f"<td class='n'>{r.get('tva_rate') or 0:g}%</td>"
			f"<td class='n b'>{_fmt_tnd_html(r.get('amount_ttc'))}</td>"
			"</tr>"
		)
	if not rows_html:
		rows_html = "<tr><td colspan='10' class='c muted' style='padding:18px;'>Aucune ligne article</td></tr>"

	tva_html = ""
	for t in tva_rows:
		tva_html += (
			"<tr>"
			f"<td class='c'>{t.get('rate') or 0:g}%</td>"
			f"<td class='n'>{_fmt_tnd_html(t.get('base'))}</td>"
			f"<td class='n b'>{_fmt_tnd_html(t.get('amount'))}</td>"
			"</tr>"
		)
	if not tva_html:
		tva_html = "<tr><td colspan='3' class='c muted'>—</td></tr>"

	return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4; margin: 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif; color: #111827; font-size: 11px; margin: 0; padding: 0; }}
  .sheet {{ width: 100%; }}
  .top {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #1f2937; padding-bottom: 12px; margin-bottom: 14px; }}
  .brand h1 {{ margin: 0 0 4px 0; font-size: 16px; color: #111827; }}
  .brand .meta {{ font-size: 10px; color: #4b5563; line-height: 1.5; }}
  .doc-badge {{ text-align: right; }}
  .doc-badge .kind {{ font-size: 13px; font-weight: 700; color: #1d4ed8; text-transform: uppercase; letter-spacing: 0.03em; }}
  .doc-badge .num {{ font-family: ui-monospace, monospace; font-size: 14px; font-weight: 700; margin-top: 3px; }}
  .doc-badge .sub {{ font-size: 10px; color: #6b7280; margin-top: 2px; }}
  .parties {{ display: flex; gap: 12px; margin-bottom: 14px; }}
  .card {{ flex: 1; border: 1px solid #d1d5db; border-radius: 6px; padding: 9px 11px; background: #f9fafb; }}
  .card .lbl {{ font-size: 9px; text-transform: uppercase; letter-spacing: 0.05em; color: #6b7280; font-weight: 700; margin-bottom: 4px; }}
  .card .val {{ font-size: 11.5px; font-weight: 700; color: #111827; margin-bottom: 2px; }}
  .card .line {{ font-size: 10px; color: #374151; line-height: 1.45; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 14px; }}
  th {{ background: #1f2937; color: #fff; font-size: 9.5px; text-transform: uppercase; padding: 6px 5px; border: 1px solid #1f2937; text-align: left; }}
  td {{ padding: 6px 5px; border: 1px solid #e5e7eb; font-size: 10px; vertical-align: top; }}
  .mono {{ font-family: ui-monospace, monospace; }}
  .c {{ text-align: center; }}
  .n {{ text-align: right; font-family: ui-monospace, monospace; white-space: nowrap; }}
  .b {{ font-weight: 700; }}
  .muted {{ color: #9ca3af; }}
  .bottom {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-top: 8px; }}
  .left-box {{ width: 48%; }}
  .right-box {{ width: 46%; }}
  .tva-tbl th {{ background: #f3f4f6; color: #374151; border-color: #d1d5db; }}
  .tot-tbl td {{ border: none; border-bottom: 1px solid #e5e7eb; padding: 5px 6px; }}
  .tot-tbl tr.grand td {{ border-top: 2px solid #111827; border-bottom: none; font-size: 13px; font-weight: 700; color: #1d4ed8; padding-top: 8px; }}
  .words {{ margin-top: 10px; padding: 8px 10px; border-left: 3px solid #1d4ed8; background: #eff6ff; font-size: 10px; }}
  .footer {{ margin-top: 18px; border-top: 1px solid #e5e7eb; padding-top: 8px; font-size: 9px; color: #6b7280; display: flex; justify-content: space-between; }}
</style>
</head>
<body>
<div class="sheet">
  <div class="top">
    <div class="brand">
      <h1>{escape(str(h.get('supplier_name') or 'Fournisseur'))}</h1>
      <div class="meta">
        MF: <span class="mono">{escape(str(h.get('supplier_tax_id') or '—'))}</span>
        {(' &nbsp;|&nbsp; Éts: <span class="mono">' + escape(str(h.get('supplier_ets'))) + '</span>') if h.get('supplier_ets') else ''}
        <br />{escape(str(h.get('supplier_address') or ''))}
      </div>
    </div>
    <div class="doc-badge">
      <div class="kind">{escape(str(h.get('doc_subtype') or 'FACTURE ACHAT'))}</div>
      <div class="num">{escape(str(h.get('invoice_number') or 'BROUILLON'))}</div>
      <div class="sub">Date: {escape(str(h.get('invoice_date') or '—'))}
        {(' · Éch.: ' + escape(str(h.get('due_date')))) if h.get('due_date') else ''}
      </div>
      <div class="sub">
        {('Cmd: ' + escape(str(h.get('order_number')))) if h.get('order_number') else ''}
        {(' · Chrono: ' + escape(str(h.get('internal_stamp')))) if h.get('internal_stamp') else ''}
      </div>
    </div>
  </div>

  <div class="parties">
    <div class="card">
      <div class="lbl">Adressé à (Client)</div>
      <div class="val">{escape(str(h.get('client_name') or '—'))}</div>
      <div class="line">MF / CIN: <span class="mono">{escape(str(h.get('client_tax_id') or '—'))}</span>
        {(' · Code: <span class="mono">' + escape(str(h.get('client_code'))) + '</span>') if h.get('client_code') else ''}
      </div>
      <div class="line">{escape(str(h.get('client_address') or ''))}</div>
    </div>
    <div class="card">
      <div class="lbl">Informations Règlement & Livraison</div>
      <div class="line"><b>Mode de règlement:</b> {escape(str(h.get('payment_method') or '—'))}</div>
      <div class="line"><b>Camion / Livraison:</b> {escape(str(h.get('delivery_number') or '—'))}</div>
      <div class="line"><b>Devise:</b> TND (3 décimales)</div>
      <div class="line"><b>Pièce comptable:</b> <span class="mono">{escape(str(data.get('extra', {}).get('mvt') or '—'))}</span></div>
    </div>
  </div>

  <table>
    <thead>
      <tr>
        <th style="width:12%">Réf.</th>
        <th style="width:30%">Désignation</th>
        <th style="width:5%" class="c">Un.</th>
        <th style="width:6%" class="n">Qté</th>
        <th style="width:10%" class="n">PU Brut HT</th>
        <th style="width:6%" class="n">Rem%</th>
        <th style="width:10%" class="n">Net HT</th>
        <th style="width:5%" class="n">DC%</th>
        <th style="width:5%" class="n">TVA%</th>
        <th style="width:11%" class="n">Total TTC</th>
      </tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>

  <div class="bottom">
    <div class="left-box">
      <table class="tva-tbl">
        <thead>
          <tr><th class="c">Taux TVA</th><th class="n">Base (Net + DC)</th><th class="n">Montant TVA</th></tr>
        </thead>
        <tbody>{tva_html}</tbody>
      </table>
      <div class="words">
        <b>Arrêtée la présente facture à la somme de :</b><br />
        {escape(str(tot.get('amount_in_words') or '—'))}
      </div>
    </div>
    <div class="right-box">
      <table class="tot-tbl">
        <tr><td>TOTAL BRUT HT</td><td class="n">{_fmt_tnd_html(tot.get('total_ht'))}</td></tr>
        <tr><td>TOTAL REMISE</td><td class="n">{_fmt_tnd_html(tot.get('discount_total'))}</td></tr>
        <tr><td class="b">NET HT</td><td class="n b">{_fmt_tnd_html(tot.get('net_ht'))}</td></tr>
        <tr><td>DROIT DE CONSOMMATION (DC)</td><td class="n">{_fmt_tnd_html(tot.get('dc_total'))}</td></tr>
        <tr><td>BASE TVA (Net HT + DC)</td><td class="n">{_fmt_tnd_html(tot.get('tva_base'))}</td></tr>
        <tr><td>TOTAL TVA</td><td class="n">{_fmt_tnd_html(tot.get('tva_total'))}</td></tr>
        <tr><td>DROIT DE TIMBRE (Loi 93-53)</td><td class="n">{_fmt_tnd_html(tot.get('timbre'))}</td></tr>
        <tr class="grand"><td>TOTAL TTC (TND)</td><td class="n">{_fmt_tnd_html(tot.get('total_ttc'))}</td></tr>
      </table>
    </div>
  </div>

  <div class="footer">
    <span>Axeane Kompta · Aperçu généré par le moteur PDF Print Designer</span>
    <span>Journal: {escape(str(data.get('extra', {}).get('journal') or 'AC'))}</span>
  </div>
</div>
</body>
</html>"""


@frappe.whitelist(methods=["POST"])
def render_facture_achat_pdf(name: str = "", doc_json: str = "", template: str = "") -> dict:
	"""Render a Facture Achat preview PDF via the Print Designer / Frappe Chrome
	PDF engine (uses a matching Payable Print Format template when available,
	otherwise falls back to the built-in Tunisian A4 Facture Achat layout)."""
	import base64
	import tempfile

	from frappe.utils.pdf import get_pdf

	if doc_json:
		doc_dict = json.loads(doc_json) if isinstance(doc_json, str) else dict(doc_json)
	elif name:
		doc = frappe.get_doc("Facture Achat", name)
		doc.check_permission("read")
		doc_dict = doc.as_dict()
	else:
		frappe.throw(_("Aucune Facture Achat fournie."))

	supplier = doc_dict.get("supplier") or ""
	available_templates = frappe.get_all(
		"Payable Print Format",
		filters={"category": "Facture Achat"},
		fields=["name", "template_title", "supplier", "editor_mode"],
		order_by="modified desc",
	)

	chosen = None
	if template:
		chosen = next((t for t in available_templates if t["name"] == template), None)
	if not chosen and supplier:
		chosen = next((t for t in available_templates if t.get("supplier") == supplier), None)
	if not chosen and available_templates:
		chosen = available_templates[0]

	data = _facture_achat_to_canonical(doc_dict)
	html_content = ""
	pdf_bytes = b""
	pdf_error = ""
	engine_label = "Built-in A4 · Print Designer HTML/PDF"
	used_template = ""

	if chosen and chosen.get("editor_mode") == "HTML/CSS":
		try:
			from erpnext.custom_modules.facturation.template_validators.facture_achat import (
				FactureAchatValidator,
			)
			from erpnext.custom_modules.facturation.template_validators.jinja_helpers import asset_uri

			tpl_doc = frappe.get_doc("Payable Print Format", chosen["name"])
			if tpl_doc.logo and isinstance(data.get("header"), dict):
				resolved_logo = asset_uri(tpl_doc.logo)
				if resolved_logo:
					data["header"]["logo"] = resolved_logo

			validator = FactureAchatValidator()
			files = {
				"html": tpl_doc.html_code or "",
				"css": tpl_doc.css_code or "",
			}
			with tempfile.TemporaryDirectory() as tmp:
				paths = validator.generate(mode="HTML/CSS", files=files, data=data, out_dir=tmp, timeout=20)
				if paths and os.path.isfile(paths[0]):
					with open(paths[0], "r", encoding="utf-8") as handle:
						html_content = handle.read()
					used_template = chosen["name"]
					engine_label = f"Payable Print Format: {tpl_doc.template_title or tpl_doc.name}"
		except Exception:
			html_content = ""

	if not html_content:
		html_content = _default_facture_achat_html(data)

	try:
		pdf_bytes = get_pdf(html_content, options={"page-size": "A4"})
	except Exception as exc:
		pdf_bytes = b""
		pdf_error = str(exc).splitlines()[0][:240]

	return {
		"pdf_base64": base64.b64encode(pdf_bytes).decode("ascii") if pdf_bytes else "",
		"pdf_error": pdf_error,
		"html": html_content,
		"filename": f"{(doc_dict.get('reference_number') or doc_dict.get('mvt') or 'facture-achat').replace('/', '_')}.pdf",
		"engine": engine_label,
		"template_name": used_template,
		"available_templates": [
			{"name": t["name"], "label": t.get("template_title") or t["name"], "supplier": t.get("supplier") or ""}
			for t in available_templates
		],
	}


@frappe.whitelist()
def get_rs_achat_schema() -> dict:
	"""Return the canonical RS Achat validator schema used by the rs-achat-view island."""
	from erpnext.custom_modules.facturation.template_validators.rs_achat import (
		RSAchatValidator,
	)

	return {
		"doctype": "RS Achat",
		"canonical": RSAchatValidator.CANONICAL,
	}


def _rs_achat_to_canonical(doc: dict) -> dict:
	"""Convert an RS Achat dict into the canonical RSAchatValidator dataset structure."""
	from frappe.utils import flt

	raw_lines = doc.get("lines") or []
	lines = [
		{
			"operation_nature": r.get("operation_nature") or "",
			"amount_ht": flt(r.get("amount_ht"), 3),
			"tva_due": flt(r.get("tva_due"), 3),
			"amount_ttc": flt(r.get("amount_ttc"), 3),
			"tva_rs": flt(r.get("tva_rs"), 3),
			"rs_rate": flt(r.get("rs_rate")),
			"rs_amount": flt(r.get("rs_amount"), 3),
			"amount_served": flt(r.get("amount_served"), 3),
		}
		for r in raw_lines
	]
	return {
		"header": {
			"reference": doc.get("tej_uuid") or doc.get("reference_number") or doc.get("mvt") or "",
			"certificate_number": doc.get("reference_number") or doc.get("mvt") or "",
			"created_date": str(doc.get("posting_date") or ""),
			"fiscal_year": str(doc.get("fiscal_year") or ""),
			"payment_date": str(doc.get("payment_date") or doc.get("posting_date") or ""),
			"payer_id_type": doc.get("payer_id_type") or "Matricule fiscal",
			"payer_tax_id": doc.get("payer_tax_id") or "",
			"payer_name": doc.get("payer_name") or "",
			"payer_address": doc.get("payer_address") or "",
			"payer_activity": doc.get("payer_activity") or "",
			"beneficiary_id_type": doc.get("beneficiary_id_type") or "Matricule fiscal",
			"beneficiary_tax_id": doc.get("beneficiary_tax_id") or "",
			"beneficiary_name": doc.get("beneficiary_name") or doc.get("supplier") or "",
			"beneficiary_address": doc.get("beneficiary_address") or "",
			"beneficiary_activity": doc.get("beneficiary_activity") or "",
			"qr_payload": doc.get("qr_payload") or "",
		},
		"lines": lines,
		"totals": {
			"total_ht": flt(doc.get("total_ht"), 3),
			"total_tva": flt(doc.get("total_tva"), 3),
			"total_ttc": flt(doc.get("total_ttc"), 3),
			"total_tva_rs": flt(doc.get("total_tva_rs"), 3),
			"total_retenue": flt(doc.get("total_retenue"), 3),
			"total_servi": flt(doc.get("total_servi"), 3),
		},
		"extra": {
			"mvt": doc.get("mvt") or "",
			"related_invoice": doc.get("related_invoice") or "",
			"qr_present": doc.get("qr_present") or "",
		},
	}


def _default_rs_achat_html(data: dict) -> str:
	"""Clean A4 Tunisian TEJ Certificat de Retenue à la Source HTML layout."""
	from html import escape

	h = data.get("header") or {}
	lines = data.get("lines") or []
	tot = data.get("totals") or {}

	rows_html = ""
	for r in lines:
		rows_html += (
			"<tr>"
			f"<td>{escape(str(r.get('operation_nature') or ''))}</td>"
			f"<td class='n'>{_fmt_tnd_html(r.get('amount_ht'))}</td>"
			f"<td class='n'>{_fmt_tnd_html(r.get('tva_due'))}</td>"
			f"<td class='n b'>{_fmt_tnd_html(r.get('amount_ttc'))}</td>"
			f"<td class='n'>{_fmt_tnd_html(r.get('tva_rs'))}</td>"
			f"<td class='n'>{r.get('rs_rate') or 0:g}%</td>"
			f"<td class='n b amb'>{_fmt_tnd_html(r.get('rs_amount'))}</td>"
			f"<td class='n b em'>{_fmt_tnd_html(r.get('amount_served'))}</td>"
			"</tr>"
		)
	if not rows_html:
		rows_html = "<tr><td colspan='8' class='c muted' style='padding:18px;'>Aucune ligne de retenue</td></tr>"

	return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4; margin: 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif; color: #111827; font-size: 11px; margin: 0; }}
  .hdr {{ text-align: center; border-bottom: 2px solid #1f2937; padding-bottom: 10px; margin-bottom: 12px; }}
  .hdr .min {{ font-size: 10px; text-transform: uppercase; letter-spacing: 0.08em; color: #4b5563; }}
  .hdr h1 {{ margin: 4px 0 2px; font-size: 15px; letter-spacing: 0.02em; }}
  .hdr .sub {{ font-size: 10px; color: #1d4ed8; font-weight: 600; }}
  .uuid {{ border: 1px solid #d1d5db; background: #f9fafb; border-radius: 6px; padding: 7px 10px; margin-bottom: 10px; font-family: ui-monospace, monospace; font-size: 10.5px; }}
  .meta-grid {{ display: flex; gap: 8px; margin-bottom: 12px; }}
  .meta-cell {{ flex: 1; border: 1px solid #d1d5db; border-radius: 6px; padding: 7px 9px; }}
  .lbl {{ font-size: 9px; text-transform: uppercase; letter-spacing: 0.04em; color: #6b7280; font-weight: 700; margin-bottom: 2px; }}
  .val {{ font-size: 11px; font-weight: 700; color: #111827; }}
  .mono {{ font-family: ui-monospace, monospace; }}
  .party {{ border: 1px solid #d1d5db; border-radius: 6px; padding: 10px 12px; margin-bottom: 12px; background: #fcfcfd; }}
  .party h2 {{ margin: 0 0 6px; font-size: 11px; text-transform: uppercase; color: #374151; border-bottom: 1px solid #e5e7eb; padding-bottom: 4px; }}
  .party p {{ margin: 2px 0; font-size: 10.5px; line-height: 1.45; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; }}
  th {{ background: #1f2937; color: #fff; font-size: 9px; text-transform: uppercase; padding: 6px 5px; border: 1px solid #1f2937; text-align: left; }}
  td {{ padding: 6px 5px; border: 1px solid #e5e7eb; font-size: 10px; vertical-align: top; }}
  .c {{ text-align: center; }}
  .n {{ text-align: right; font-family: ui-monospace, monospace; white-space: nowrap; }}
  .b {{ font-weight: 700; }}
  .amb {{ color: #b45309; }}
  .em {{ color: #047857; }}
  .muted {{ color: #9ca3af; }}
  .sum-grid {{ display: flex; gap: 10px; margin-top: 8px; }}
  .sum-box {{ flex: 1; border: 1px solid #d1d5db; border-radius: 6px; padding: 8px 10px; background: #f9fafb; }}
  .sum-box .big {{ font-family: ui-monospace, monospace; font-size: 13px; font-weight: 700; margin-top: 2px; }}
  .footer {{ margin-top: 18px; border-top: 1px solid #e5e7eb; padding-top: 8px; font-size: 9px; color: #6b7280; display: flex; justify-content: space-between; }}
</style>
</head>
<body>
  <div class="hdr">
    <div class="min">République Tunisienne · Ministère des Finances</div>
    <h1>CERTIFICAT DE RETENUE À LA SOURCE</h1>
    <div class="sub">RS Achat · Plateforme TEJ</div>
  </div>

  <div class="uuid"><b>Référence :</b> {escape(str(h.get('reference') or '—'))}</div>

  <div class="meta-grid">
    <div class="meta-cell"><div class="lbl">Créé le</div><div class="val mono">{escape(str(h.get('created_date') or '—'))}</div></div>
    <div class="meta-cell"><div class="lbl">N° chez déclarant</div><div class="val mono">{escape(str(h.get('certificate_number') or '—'))}</div></div>
    <div class="meta-cell"><div class="lbl">Exercice</div><div class="val mono">{escape(str(h.get('fiscal_year') or '—'))}</div></div>
    <div class="meta-cell"><div class="lbl">Date de paiement</div><div class="val mono">{escape(str(h.get('payment_date') or '—'))}</div></div>
  </div>

  <div class="party">
    <h2>Personne ou organisme Payeur</h2>
    <p><b>Nom / Raison sociale :</b> {escape(str(h.get('payer_name') or '—'))}</p>
    <p><b>{escape(str(h.get('payer_id_type') or 'Matricule fiscal'))} :</b> <span class="mono">{escape(str(h.get('payer_tax_id') or '—'))}</span></p>
    <p><b>Adresse :</b> {escape(str(h.get('payer_address') or '—'))}</p>
    <p><b>Activité :</b> {escape(str(h.get('payer_activity') or '—'))}</p>
  </div>

  <div class="party">
    <h2>Bénéficiaire (Fournisseur)</h2>
    <p><b>Nom / Raison sociale :</b> {escape(str(h.get('beneficiary_name') or '—'))}</p>
    <p><b>{escape(str(h.get('beneficiary_id_type') or 'Matricule fiscal'))} :</b> <span class="mono">{escape(str(h.get('beneficiary_tax_id') or '—'))}</span></p>
    <p><b>Adresse :</b> {escape(str(h.get('beneficiary_address') or '—'))}</p>
    <p><b>Activité :</b> {escape(str(h.get('beneficiary_activity') or '—'))}</p>
  </div>

  <table>
    <thead>
      <tr>
        <th style="width:34%">Nature de l'opération</th>
        <th class="n">HT</th>
        <th class="n">TVA due</th>
        <th class="n">Total TTC</th>
        <th class="n">TVA RS</th>
        <th class="n">Taux %</th>
        <th class="n">Retenue</th>
        <th class="n">Net Servi</th>
      </tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>

  <div class="sum-grid">
    <div class="sum-box"><div class="lbl">Total TTC (Base RS)</div><div class="big">{_fmt_tnd_html(tot.get('total_ttc'))} TND</div></div>
    <div class="sum-box"><div class="lbl">Montant Retenue</div><div class="big amb">{_fmt_tnd_html(tot.get('total_retenue'))} TND</div></div>
    <div class="sum-box"><div class="lbl">Montant Servi (Net)</div><div class="big em">{_fmt_tnd_html(tot.get('total_servi'))} TND</div></div>
  </div>

  <div class="footer">
    <span>Axeane Kompta · Aperçu RS Achat (TEJ)</span>
    <span>Pièce: {escape(str(data.get('extra', {}).get('mvt') or '—'))}</span>
  </div>
</body>
</html>"""


@frappe.whitelist(methods=["POST"])
def render_rs_achat_pdf(name: str = "", doc_json: str = "", template: str = "") -> dict:
	"""Render an RS Achat preview PDF via Print Designer / Frappe Chrome PDF engine
	with safe HTML fallback when Chromium is unavailable."""
	import base64
	import tempfile

	from frappe.utils.pdf import get_pdf

	if doc_json:
		doc_dict = json.loads(doc_json) if isinstance(doc_json, str) else dict(doc_json)
	elif name:
		doc = frappe.get_doc("RS Achat", name)
		doc.check_permission("read")
		doc_dict = doc.as_dict()
	else:
		frappe.throw(_("Aucun certificat RS Achat fourni."))

	supplier = doc_dict.get("supplier") or ""
	available_templates = frappe.get_all(
		"Payable Print Format",
		filters={"category": "RS Achat"},
		fields=["name", "template_title", "supplier", "editor_mode"],
		order_by="modified desc",
	)

	chosen = None
	if template:
		chosen = next((t for t in available_templates if t["name"] == template), None)
	if not chosen and supplier:
		chosen = next((t for t in available_templates if t.get("supplier") == supplier), None)
	if not chosen and available_templates:
		chosen = available_templates[0]

	data = _rs_achat_to_canonical(doc_dict)
	html_content = ""
	pdf_bytes = b""
	pdf_error = ""
	engine_label = "Built-in A4 · TEJ Certificat RS"
	used_template = ""

	if chosen and chosen.get("editor_mode") == "HTML/CSS":
		try:
			from erpnext.custom_modules.facturation.template_validators.jinja_helpers import asset_uri
			from erpnext.custom_modules.facturation.template_validators.rs_achat import (
				RSAchatValidator,
			)

			tpl_doc = frappe.get_doc("Payable Print Format", chosen["name"])
			if tpl_doc.logo and isinstance(data.get("header"), dict):
				resolved_logo = asset_uri(tpl_doc.logo)
				if resolved_logo:
					data["header"]["logo"] = resolved_logo
			validator = RSAchatValidator()
			files = {"html": tpl_doc.html_code or "", "css": tpl_doc.css_code or ""}
			with tempfile.TemporaryDirectory() as tmp:
				paths = validator.generate(mode="HTML/CSS", files=files, data=data, out_dir=tmp, timeout=20)
				if paths and os.path.isfile(paths[0]):
					with open(paths[0], "r", encoding="utf-8") as handle:
						html_content = handle.read()
					used_template = chosen["name"]
					engine_label = f"Payable Print Format: {tpl_doc.template_title or tpl_doc.name}"
		except Exception:
			html_content = ""

	if not html_content:
		html_content = _default_rs_achat_html(data)

	try:
		pdf_bytes = get_pdf(html_content, options={"page-size": "A4"})
	except Exception as exc:
		pdf_bytes = b""
		pdf_error = str(exc).splitlines()[0][:240]

	return {
		"pdf_base64": base64.b64encode(pdf_bytes).decode("ascii") if pdf_bytes else "",
		"pdf_error": pdf_error,
		"html": html_content,
		"filename": f"RS_{(doc_dict.get('reference_number') or doc_dict.get('mvt') or 'rs-achat').replace('/', '_')}.pdf",
		"engine": engine_label,
		"template_name": used_template,
		"available_templates": [
			{"name": t["name"], "label": t.get("template_title") or t["name"], "supplier": t.get("supplier") or ""}
			for t in available_templates
		],
	}

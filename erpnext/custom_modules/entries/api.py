# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted helpers for the Entries forms ("Saisie des ecritures").

Every argument carries a full type annotation — Frappe rejects whitelisted
methods without them.
"""

import base64
import json
import os

import frappe
from frappe import _

from erpnext.custom_modules.entries.entry_base import JOURNAL_CODE_BY_DOCTYPE, PAGE_BY_ENTRY_DOCTYPE, PARTY_RULE_BY_DOCTYPE
from erpnext.custom_modules.facturation.facturation_base import ENTRY_DOCTYPE_BY_DOCTYPE
from erpnext.custom_modules.organization.context import (
	context_for_read,
	get_accounting_context,
	require_context,
	validate_exercice_open,
)

# Releve Vente Detail field feeding each non-manual amount source
AMOUNT_SOURCE_FIELD = {
	"Total TTC": "ttc",
	"Total HT": "ht",
	"Remise": "remise",
	"Net HT": "tot_net_ht",
	"Montant TVA": "montant_tva",
}


@frappe.whitelist()
def get_entry_defaults(entry_doctype: str, source_doctype: str = "", source_name: str = "") -> dict:
	"""Defaults for a new, unsaved entry form: journal, mirrors of the source
	document and the default Journal Model's lines (accounts and sides only,
	amounts left empty for the human)."""
	if source_doctype and ENTRY_DOCTYPE_BY_DOCTYPE.get(source_doctype) != entry_doctype:
		frappe.throw(
			_("{0} documents take their entries from {1}, not {2}.").format(
				source_doctype, ENTRY_DOCTYPE_BY_DOCTYPE.get(source_doctype, _("no entry doctype")), entry_doctype
			)
		)

	journal = JOURNAL_CODE_BY_DOCTYPE.get(entry_doctype, "")
	rule = PARTY_RULE_BY_DOCTYPE.get(entry_doctype, {})
	defaults: dict = {
		"journal": journal,
		"tiers_prefix": rule.get("prefix", ""),
		"tiers_side": rule.get("side", ""),
		"tiers_label": rule.get("label", ""),
		"mvt": "",
		"ref_doc": "",
		"attachment": "",
		"lines": [],
	}

	if source_doctype and source_name:
		source = frappe.get_doc(source_doctype, source_name)  # enforces read permission
		defaults["mvt"] = source.get("mvt") or ""
		defaults["ref_doc"] = source.get("reference_number") or ""
		defaults["attachment"] = source.get("attachment") or ""

	model_name = frappe.db.get_value("Journal Model", {"journal": journal, "is_default": 1}, "name")
	if model_name:
		doc = frappe.get_doc("Journal Model", model_name)
		defaults["lines"] = [
			{
				"account": line.account,
				"side": line.side,
				"libelle": line.libelle or "",
				"amount_source": line.amount_source or "Manual",
			}
			for line in doc.lines
		]
	return defaults


@frappe.whitelist()
def get_tresorerie_options() -> list[dict]:
	"""Visible Operation Tresorerie of the context's plan type, for the
	Tresorerie column of the payable / receivable islands. Mirrors exactly what
	the classic forms show through setup_tresorerie_query's link query:
	visible = 1, type_plan from the accounting context (Societe when no
	context is set), ordered by ordre, fields name + libelle.

	frappe.get_all reads with the user's permissions bypassed: the operations
	are the Entreprise's shared cash-flow configuration, a read-only list the
	classic form shows to anyone who may open an entry."""
	type_plan = get_accounting_context().get("type_plan") or "Societe"
	return frappe.get_all(
		"Operation Tresorerie",
		filters={"visible": 1, "type_plan": type_plan},
		fields=["name", "libelle"],
		order_by="ordre asc, name asc",
		limit_page_length=0,
	)


@frappe.whitelist()
def get_model_lines(source_doctype: str, source_name: str, journal: str = "") -> dict:
	"""Releve Vente sources: group the Releve Vente Detail rows by operation,
	match each group against the Journal Models of the journal
	(match_keyword contained in the operation, case-insensitive) and resolve
	the model's amount sources from the group's summed figures. Groups
	without a matching model come back in `warnings` for manual entry."""
	if source_doctype != "Releve Vente":
		return {"lines": [], "warnings": []}

	journal = journal or JOURNAL_CODE_BY_DOCTYPE.get("Receivable Transaction", "VT")
	details = frappe.get_all(
		"Releve Vente Detail",
		filters={"parent": source_name, "parenttype": "Releve Vente"},
		fields=["operation", "ttc", "ht", "remise", "tot_net_ht", "montant_tva"],
		order_by="idx asc",
	)

	groups: dict[str, dict] = {}
	for row in details:
		operation = row.operation or ""
		sums = groups.setdefault(
			operation, {"ttc": 0.0, "ht": 0.0, "remise": 0.0, "tot_net_ht": 0.0, "montant_tva": 0.0}
		)
		for field in ("ttc", "ht", "remise", "tot_net_ht", "montant_tva"):
			sums[field] += row.get(field) or 0.0

	models = frappe.get_all(
		"Journal Model",
		filters={"journal": journal},
		fields=["name", "model_name", "match_keyword"],
		order_by="is_default desc, creation asc",
	)

	lines: list[dict] = []
	warnings: list[str] = []
	for operation, sums in groups.items():
		model = next(
			(
				m
				for m in models
				if m.match_keyword and m.match_keyword.lower() in (operation or "").lower()
			),
			None,
		)
		if not model:
			warnings.append(operation or _("(blank operation)"))
			continue
		for model_line in frappe.get_doc("Journal Model", model.name).lines:
			field = AMOUNT_SOURCE_FIELD.get(model_line.amount_source or "Manual")
			amount = sums.get(field, 0.0) if field else 0.0
			debit, credit = (amount, 0.0) if (model_line.side or "Debit") == "Debit" else (0.0, amount)
			lines.append(
				{
					"account": model_line.account,
					"side": model_line.side or "Debit",
					"libelle": model_line.libelle or operation,
					"debit": debit,
					"credit": credit,
				}
			)
	return {"lines": lines, "warnings": warnings}


@frappe.whitelist()
def get_journal_models(journal: str) -> list[dict]:
	"""Journal Models of one journal, for the Appel Modele dialog."""
	rows = frappe.get_all(
		"Journal Model",
		filters={"journal": journal},
		fields=["name", "model_name", "is_default", "match_keyword"],
		order_by="is_default desc, model_name asc",
	)
	for row in rows:
		row["line_count"] = frappe.db.count("Journal Model Line", {"parent": row["name"]})
	return rows


@frappe.whitelist()
def get_journal_model_lines(model: str) -> dict:
	"""One Journal Model's lines, for loading into the entry grid."""
	doc = frappe.get_doc("Journal Model", model)  # enforces read permission
	return {
		"journal": doc.journal,
		"model_name": doc.model_name,
		"lines": [
			{
				"account": line.account,
				"side": line.side or "Debit",
				"libelle": line.libelle or "",
				"amount_source": line.amount_source or "Manual",
				"debit": 0.0,
				"credit": 0.0,
			}
			for line in doc.lines
		],
	}


@frappe.whitelist()
def save_journal_model(journal: str, model_name: str, lines: str) -> dict:
	"""Enreg. Modele: store the current grid lines (accounts and sides) as a
	new Journal Model of the journal. `lines` arrives as a JSON array string."""
	parsed = json.loads(lines or "[]")
	if not parsed:
		frappe.throw(_("No lines to save into the model."))
	doc = frappe.get_doc(
		{
			"doctype": "Journal Model",
			"journal": journal,
			"model_name": model_name,
			"lines": [
				{
					"account": line.get("account"),
					"side": line.get("side") or "Debit",
					"libelle": line.get("libelle") or "",
					"amount_source": line.get("amount_source") or "Manual",
				}
				for line in parsed
			],
		}
	)
	doc.insert()  # permission-checked
	return {"name": doc.name}


def _can_modify(entry_doctype: str, name: str = "") -> bool:
	"""Write permission on the entry doctype AND an open context Exercice —
	the two gates the inspect view needs before offering its Modifier button."""
	try:
		context = require_context()
		validate_exercice_open(context)
		if name:
			return bool(frappe.has_permission(entry_doctype, "write", doc=name))
		return bool(frappe.has_permission(entry_doctype, "write"))
	except Exception:
		return False


@frappe.whitelist()
def open_entry(entry_doctype: str = "", mode: str = "auto", name: str = "", source_doctype: str = "", source_name: str = "") -> dict:
	"""One resolver for every entry point (Facturation pen and form buttons,
	reports, islands): resolves where an entry opens for the requested mode.

	Input is either a Facturation source (`source_doctype` + `source_name`, the
	entry doctype resolved through ENTRY_DOCTYPE_BY_DOCTYPE) or an entry
	(`entry_doctype` + `name`). `mode`: "auto" (the pen: a source with an entry
	is modified, one without is created), "creation", "modify" or "inspect".

	Returns {"entry_doctype", "mode", "name", "kind", "route", "query",
	"defaults", "can_modify"}: kind "page" drives the payable / receivable /
	treasury / declaration islands (route + query land in the island's props).
	"""
	mode = (mode or "auto").strip().lower()
	if mode not in ("auto", "creation", "modify", "inspect"):
		frappe.throw(_("Unknown mode: {0}.").format(mode))

	# the source's side must match the entry doctype when both are given
	source_side = ENTRY_DOCTYPE_BY_DOCTYPE.get(source_doctype) if source_doctype else ""
	if source_doctype and not source_side:
		frappe.throw(_("{0} is not a Facturation document").format(source_doctype))
	if source_side and entry_doctype and source_side != entry_doctype:
		frappe.throw(
			_("{0} documents take their entries from {1}, not {2}.").format(source_doctype, source_side, entry_doctype)
		)

	target = None
	if mode in ("auto", "creation"):
		if not (source_doctype and source_name):
			frappe.throw(_("auto and creation need a source document (source_doctype + source_name)."))
		# get_entry_target: read permission on the source, require_context(),
		# validate_source_context() and the prefill defaults — reused as-is
		target = get_entry_target(source_doctype, source_name)
		entry_doctype = target["entry_doctype"]

		if mode == "auto":
			mode = "modify" if target["existing_entry"] else "creation"

		if target["existing_entry"]:
			# one entry per source: an explicit creation is refused, with the
			# existing entry named for modify / inspect
			frappe.throw(
				_("{0} {1} already has an entry: {2} — modify or inspect it instead.").format(
					source_doctype, source_name, frappe.bold(target["existing_entry"])
				)
			)
	elif not entry_doctype:
		frappe.throw(_("entry_doctype is required for modify and inspect."))

	if mode in ("modify", "inspect"):
		if not name:
			frappe.throw(_("modify and inspect need an entry name."))
		if not frappe.db.exists(entry_doctype, name):
			frappe.throw(_("The entry {0} does not exist.").format(name), frappe.DoesNotExistError)
		permission_type = "write" if mode == "modify" else "read"
		if not frappe.has_permission(entry_doctype, permission_type, doc=name):
			frappe.throw(
				_("You do not have {0} permission on {1} {2}.").format(permission_type, _(entry_doctype), name),
				frappe.PermissionError,
			)
		# the entry must belong to the user's current Entreprise/Exercice —
		# inspect stays possible on a closed Exercice (only can_modify gates it)
		entry_entreprise, entry_exercice = frappe.db.get_value(entry_doctype, name, ["entreprise", "exercice"])
		entreprise, exercice = context_for_read()
		if entry_entreprise != entreprise or entry_exercice != exercice:
			frappe.throw(
				_("L'ecriture appartient a un autre contexte comptable ({0} · {1}).").format(entry_entreprise, entry_exercice)
			)

	can_modify = _can_modify(entry_doctype, name if mode != "creation" else "")
	defaults = (target or {}).get("defaults", {}) or {}

	if entry_doctype in PAGE_BY_ENTRY_DOCTYPE:
		kind = "page"
		page = PAGE_BY_ENTRY_DOCTYPE[entry_doctype]
		if mode == "creation":
			route = [page, "creation"]
			query = {
				"source_doctype": defaults.get("source_doctype", source_doctype),
				"source_name": defaults.get("source_name", source_name),
				"date_operation": defaults.get("date_operation", "") or "",
				"ref_doc": defaults.get("ref_doc", "") or "",
				"journal": defaults.get("journal", "") or "",
			}
		else:
			route = [page, mode, name]
			query = {}
	else:
		kind = "form"
		query = {}
		if mode == "creation":
			route = [entry_doctype]
		else:
			route = ["Form", entry_doctype, name]

	return {
		"entry_doctype": entry_doctype,
		"mode": mode,
		"name": name or (target or {}).get("existing_entry", ""),
		"kind": kind,
		"route": route,
		"query": query,
		"defaults": defaults,
		"can_modify": can_modify,
	}

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"}


def _resolve_source_attachment(source_doctype: str, source_name: str) -> tuple[str, str]:
	"""Return (attachment_url, local_file_path) after enforcing read permission
	on the source document."""
	if not source_doctype or not source_name:
		return "", ""
	source = frappe.get_doc(source_doctype, source_name)
	attachment = source.get("attachment") or ""
	if not attachment:
		return "", ""

	file_name = frappe.db.get_value("File", {"file_url": attachment}, "name")
	if not file_name:
		return attachment, ""

	file_path = frappe.get_doc("File", file_name).get_full_path()
	if not file_path or not os.path.isfile(file_path):
		return attachment, ""
	return attachment, file_path


@frappe.whitelist()
def get_source_attachment_info(source_doctype: str, source_name: str) -> dict:
	"""Return attachment metadata (kind, filename, PDF page_count) for the
	split-view document viewer."""
	attachment, file_path = _resolve_source_attachment(source_doctype, source_name)
	if not attachment:
		return {"url": "", "kind": "none", "page_count": 0, "filename": ""}

	clean_url = attachment.split("?", 1)[0]
	filename = os.path.basename(clean_url) or attachment
	ext = os.path.splitext(clean_url)[1].lower()

	if ext == ".pdf":
		page_count = 0
		if file_path:
			try:
				import fitz

				pdf_doc = fitz.open(file_path)
				try:
					page_count = len(pdf_doc)
				finally:
					pdf_doc.close()
			except Exception:
				page_count = 0
		return {"url": attachment, "kind": "pdf", "page_count": page_count, "filename": filename}

	if ext in _IMAGE_EXTS:
		return {"url": attachment, "kind": "image", "page_count": 1, "filename": filename}

	return {"url": attachment, "kind": "other", "page_count": 0, "filename": filename}


@frappe.whitelist()
def render_source_pdf_page(source_doctype: str, source_name: str, page: int = 1, dpi: int = 160) -> dict:
	"""Render a single page of a source PDF attachment to a PNG data URL for
	interactive pan/zoom/rotate inside the split-view viewer."""
	attachment, file_path = _resolve_source_attachment(source_doctype, source_name)
	if not attachment or not file_path:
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


@frappe.whitelist()
def get_treasury_list_stats(date_from: str = "", date_to: str = "") -> dict:
	"""Aggregate counts and volume by journal for the Treasury Transaction island
	list KPIs and journal filter pills, scoped to the current Entreprise/Exercice."""
	if not frappe.has_permission("Treasury Transaction", "read"):
		frappe.throw(_("Permission insuffisante sur Treasury Transaction."), frappe.PermissionError)

	entreprise, exercice = context_for_read()
	conditions = ["entreprise = %(entreprise)s", "exercice = %(exercice)s"]
	params: dict = {"entreprise": entreprise, "exercice": exercice}
	if date_from:
		conditions.append("date_operation >= %(date_from)s")
		params["date_from"] = date_from
	if date_to:
		conditions.append("date_operation <= %(date_to)s")
		params["date_to"] = date_to

	where_sql = " AND ".join(conditions)
	rows = frappe.db.sql(
		f"""
		SELECT
			COALESCE(journal, '') AS journal,
			COUNT(name) AS count,
			COALESCE(SUM(total_debit), 0) AS total_debit,
			COALESCE(SUM(total_credit), 0) AS total_credit,
			SUM(CASE WHEN status = 'Comptabilise' THEN 1 ELSE 0 END) AS posted_count
		FROM `tabTreasury Transaction`
		WHERE {where_sql}
		GROUP BY journal
		ORDER BY count DESC, journal ASC
		""",
		params,
		as_dict=True,
	)
	total_count = sum(int(r.count or 0) for r in rows)
	total_debit = sum(float(r.total_debit or 0) for r in rows)
	total_credit = sum(float(r.total_credit or 0) for r in rows)
	posted_count = sum(int(r.posted_count or 0) for r in rows)
	return {
		"total_count": total_count,
		"total_debit": total_debit,
		"total_credit": total_credit,
		"posted_count": posted_count,
		"by_journal": [
			{
				"journal": r.journal or "—",
				"count": int(r.count or 0),
				"total_debit": float(r.total_debit or 0),
				"total_credit": float(r.total_credit or 0),
			}
			for r in rows
		],
	}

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
from erpnext.custom_modules.facturation.facturation_base import ENTRY_DOCTYPE_BY_DOCTYPE, get_entry_target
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


# ── Facturation attachment & suggestion helpers ─────────────────────────────

_SOURCE_DOCTYPES_BY_ENTRY: dict[str, list[str]] = {}
for _src_dt, _ent_dt in ENTRY_DOCTYPE_BY_DOCTYPE.items():
	_SOURCE_DOCTYPES_BY_ENTRY.setdefault(_ent_dt, []).append(_src_dt)

_PARTY_FIELDS_BY_SOURCE = {
	"Facture Achat": ("supplier", "supplier_name_ocr"),
	"RS Achat": ("supplier", "beneficiary_name", "payer_name"),
	"Releve Achat": ("supplier", "period_label"),
	"Lettre de Change": ("supplier", "drawer_name"),
	"Facture Vente": ("customer", "client_name"),
	"RS Vente": ("customer", "payer_name"),
	"Releve Vente": ("period_label",),
	"Releve Bancaire": ("bank_account", "bank_name", "period_label"),
	"Remise de Cheque": ("bank_account", "bank_name", "beneficiary_name"),
	"Versement Espece": ("bank_account", "bank_name", "branch"),
	"Mensuelle": ("period_month", "period_year"),
}


def _safe_filename(attachment: str, file_name: str = "") -> str:
	if file_name:
		return file_name
	if not attachment:
		return ""
	return os.path.basename(attachment.split("?", 1)[0])


@frappe.whitelist()
def get_entries_source_attachments(entry_doctype: str, names: str | list) -> dict:
	"""Batch-fetch linked Facturation attachment metadata for Entries list views."""
	if entry_doctype not in PAGE_BY_ENTRY_DOCTYPE:
		frappe.throw(_("Type d'écriture non supporté: {0}").format(entry_doctype))
	if not frappe.has_permission(entry_doctype, "read"):
		frappe.throw(_("Permission insuffisante sur {0}.").format(entry_doctype), frappe.PermissionError)

	parsed = json.loads(names) if isinstance(names, str) else list(names or [])
	parsed = [str(n) for n in parsed if n]
	if not parsed:
		return {}

	is_decl = entry_doctype == "Declaration Transaction"
	if is_decl:
		rows = frappe.get_all(
			entry_doctype,
			filters={"name": ("in", parsed)},
			fields=["name", "mensuelle"],
		)
		link_map = {r.name: ("Mensuelle", r.mensuelle) for r in rows if r.mensuelle}
	else:
		rows = frappe.get_all(
			entry_doctype,
			filters={"name": ("in", parsed)},
			fields=["name", "source_doctype", "source_name"],
		)
		link_map = {
			r.name: (r.source_doctype, r.source_name)
			for r in rows
			if r.source_doctype and r.source_name and r.source_doctype in ENTRY_DOCTYPE_BY_DOCTYPE
		}

	by_dt: dict[str, set[str]] = {}
	for src_dt, src_name in link_map.values():
		by_dt.setdefault(src_dt, set()).add(src_name)

	meta_cache: dict[tuple[str, str], dict] = {}
	for src_dt, src_names in by_dt.items():
		if not frappe.db.exists("DocType", src_dt) or not frappe.has_permission(src_dt, "read"):
			continue
		meta = frappe.get_meta(src_dt)
		fields = ["name"]
		for f in ("attachment", "file_name", "reference_number", "mvt"):
			if meta.has_field(f):
				fields.append(f)
		for doc in frappe.get_all(src_dt, filters={"name": ("in", list(src_names))}, fields=fields):
			att = doc.get("attachment") or ""
			meta_cache[(src_dt, doc.name)] = {
				"source_doctype": src_dt,
				"source_name": doc.name,
				"attachment": att,
				"file_name": _safe_filename(att, doc.get("file_name") or ""),
				"reference_number": doc.get("reference_number") or "",
				"mvt": doc.get("mvt") or doc.name,
			}

	out: dict[str, dict] = {}
	for ent_name, (src_dt, src_name) in link_map.items():
		info = meta_cache.get((src_dt, src_name))
		if info:
			out[ent_name] = info
	return out


@frappe.whitelist()
def list_attachable_facturation_docs(
	entry_doctype: str,
	search: str = "",
	source_doctype: str = "all",
	with_attachment_only: int = 0,
) -> dict:
	"""List Facturation documents in the active context that belong to entry_doctype,
	for the floating 'Joindre document' picker inside the Entries workspace."""
	if entry_doctype not in PAGE_BY_ENTRY_DOCTYPE:
		frappe.throw(_("Type d'écriture non supporté: {0}").format(entry_doctype))
	if not frappe.has_permission(entry_doctype, "read"):
		frappe.throw(_("Permission insuffisante sur {0}.").format(entry_doctype), frappe.PermissionError)

	entreprise, exercice = context_for_read()
	allowed_sources = list(_SOURCE_DOCTYPES_BY_ENTRY.get(entry_doctype, []))
	target_sources = (
		[source_doctype]
		if source_doctype and source_doctype != "all" and source_doctype in allowed_sources
		else allowed_sources
	)

	q = (search or "").strip().lower()
	att_only = bool(int(with_attachment_only or 0))
	rows: list[dict] = []

	for src_dt in target_sources:
		if not frappe.db.exists("DocType", src_dt) or not frappe.has_permission(src_dt, "read"):
			continue
		meta = frappe.get_meta(src_dt)
		fields = ["name"]
		for f in ("mvt", "reference_number", "posting_date", "attachment", "file_name", "entry", "entry_status", "status"):
			if meta.has_field(f):
				fields.append(f)
		party_fields = [f for f in _PARTY_FIELDS_BY_SOURCE.get(src_dt, ()) if meta.has_field(f)]
		for f in party_fields:
			if f not in fields:
				fields.append(f)

		docs = frappe.get_list(
			src_dt,
			filters={"entreprise": entreprise, "exercice": exercice},
			fields=fields,
			order_by="modified desc",
			limit_page_length=150,
		)
		for d in docs:
			att = d.get("attachment") or ""
			if att_only and not att:
				continue
			party_parts = [str(d.get(f) or "").strip() for f in party_fields if d.get(f)]
			party_label = " · ".join(dict.fromkeys(party_parts))
			fname = _safe_filename(att, d.get("file_name") or "")
			if q:
				hay = f"{src_dt} {d.name} {d.get('mvt') or ''} {d.get('reference_number') or ''} {fname} {party_label}".lower()
				if q not in hay:
					continue
			rows.append(
				{
					"source_doctype": src_dt,
					"source_name": d.name,
					"mvt": d.get("mvt") or d.name,
					"reference_number": d.get("reference_number") or "",
					"posting_date": str(d.get("posting_date")) if d.get("posting_date") else "",
					"attachment": att,
					"file_name": fname,
					"party_label": party_label,
					"entry": d.get("entry") or "",
					"entry_status": d.get("entry_status") or "",
					"status": d.get("status") or "",
				}
			)

	# Show unlinked documents with attachments first, newest posting_date first
	rows.sort(
		key=lambda r: (
			1 if r["entry"] else 0,
			0 if r["attachment"] else 1,
			r["posting_date"] or "",
		),
		reverse=False,
	)
	return {"source_doctypes": allowed_sources, "rows": rows[:200]}


@frappe.whitelist(methods=["POST"])
def attach_facturation_source(
	entry_doctype: str,
	source_doctype: str,
	source_name: str,
	entry_name: str = "",
) -> dict:
	"""Attach a Facturation source document to a new or existing Entry.
	When entry_name is empty (creation mode), validates and returns defaults/attachment
	without writing. When entry_name is set, links both records bidirectionally."""
	if entry_doctype not in PAGE_BY_ENTRY_DOCTYPE:
		frappe.throw(_("Type d'écriture non supporté: {0}").format(entry_doctype))
	if ENTRY_DOCTYPE_BY_DOCTYPE.get(source_doctype) != entry_doctype:
		frappe.throw(
			_("{0} ne correspond pas à {1}.").format(source_doctype, entry_doctype)
		)

	source = frappe.get_doc(source_doctype, source_name)
	source.check_permission("read")
	context = require_context()
	from erpnext.custom_modules.organization.context import validate_source_context

	validate_source_context(source_doctype, source_name, context)

	# Check single-entry-per-source constraint
	existing_entry = source.get("entry") or ""
	if not existing_entry and entry_doctype != "Declaration Transaction":
		existing_entry = (
			frappe.db.get_value(
				entry_doctype,
				{"source_doctype": source_doctype, "source_name": source_name},
				"name",
			)
			or ""
		)
	if existing_entry and existing_entry != entry_name:
		frappe.throw(
			_("{0} {1} est déjà rattaché à l'écriture {2}.").format(
				source_doctype, source_name, frappe.bold(existing_entry)
			)
		)

	if entry_name:
		if not frappe.db.exists(entry_doctype, entry_name):
			frappe.throw(_("Écriture introuvable: {0}").format(entry_name))
		frappe.has_permission(entry_doctype, "write", doc=entry_name, throw=True)
		validate_exercice_open(context)

		ent_entreprise, ent_exercice = frappe.db.get_value(
			entry_doctype, entry_name, ["entreprise", "exercice"]
		)
		if ent_entreprise != context["entreprise"] or ent_exercice != context["exercice"]:
			frappe.throw(_("L'écriture appartient à un autre contexte comptable."))

		if entry_doctype == "Declaration Transaction":
			old_src = frappe.db.get_value(entry_doctype, entry_name, "mensuelle") or ""
			if old_src and old_src != source_name and frappe.db.exists("Mensuelle", old_src):
				frappe.db.set_value(
					"Mensuelle",
					old_src,
					{"entry": None, "entry_doctype": None, "entry_status": "Non saisie"},
					update_modified=False,
				)
			frappe.db.set_value(entry_doctype, entry_name, "mensuelle", source_name, update_modified=False)
		else:
			old_dt, old_name = frappe.db.get_value(
				entry_doctype, entry_name, ["source_doctype", "source_name"]
			) or ("", "")
			if old_dt and old_name and (old_dt != source_doctype or old_name != source_name):
				if old_dt in ENTRY_DOCTYPE_BY_DOCTYPE and frappe.db.exists(old_dt, old_name):
					frappe.db.set_value(
						old_dt,
						old_name,
						{"entry": None, "entry_doctype": None, "entry_status": "Non saisie"},
						update_modified=False,
					)
			frappe.db.set_value(
				entry_doctype,
				entry_name,
				{"source_doctype": source_doctype, "source_name": source_name},
				update_modified=False,
			)
			# Keep Ecriture Comptable rows aligned with the new source link
			frappe.db.sql(
				"""
				UPDATE `tabEcriture Comptable`
				SET source_doctype = %(sdt)s, source_name = %(sname)s
				WHERE source_entry_doctype = %(edt)s AND source_entry = %(ename)s
				""",
				{"sdt": source_doctype, "sname": source_name, "edt": entry_doctype, "ename": entry_name},
			)

		source_meta = frappe.get_meta(source_doctype)
		stamp = {}
		if source_meta.has_field("entry"):
			stamp["entry"] = entry_name
		if source_meta.has_field("entry_doctype"):
			stamp["entry_doctype"] = entry_doctype
		if source_meta.has_field("entry_status"):
			stamp["entry_status"] = "Comptabilisee"
		if stamp:
			frappe.db.set_value(source_doctype, source_name, stamp, update_modified=False)

	att = source.get("attachment") or ""
	return {
		"source_doctype": source_doctype,
		"source_name": source_name,
		"attachment": att,
		"file_name": _safe_filename(att, source.get("file_name") or ""),
		"reference_number": source.get("reference_number") or "",
		"mvt": source.get("mvt") or "",
		"date_operation": str(source.get("posting_date")) if source.get("posting_date") else "",
		"journal": source.get("journal") or JOURNAL_CODE_BY_DOCTYPE.get(entry_doctype, ""),
	}


@frappe.whitelist()
def resolve_suggested_lines(
	entry_doctype: str,
	source_doctype: str = "",
	source_name: str = "",
	lines: str | list = "[]",
) -> list[dict]:
	"""Resolve Facturation preview/OCR/LLM suggested accounting lines to actual
	leaf Chart of Account records in the current Entreprise."""
	parsed = json.loads(lines) if isinstance(lines, str) else list(lines or [])
	if not parsed:
		return []

	try:
		entreprise, _exercice = context_for_read()
	except Exception:
		entreprise = ""

	coa_rows = []
	if entreprise:
		coa_rows = frappe.get_all(
			"Chart of Account",
			filters={"entreprise": entreprise, "is_group": 0, "disabled": 0},
			fields=["name", "account_number", "account_name"],
			order_by="account_number asc",
			limit_page_length=0,
		)

	by_number = {str(a.account_number or "").strip(): a for a in coa_rows if a.account_number}
	by_name = {a.name: a for a in coa_rows}

	# Resolve linked supplier / customer / bank accounts from the Facturation source
	party_account = None
	bank_account = None
	if source_doctype and source_name and frappe.db.exists(source_doctype, source_name):
		src = frappe.get_doc(source_doctype, source_name)
		sup = src.get("supplier")
		cli = src.get("customer")
		bnk = src.get("bank_account")
		if sup and frappe.db.exists("Fournisseur", sup):
			acc = frappe.db.get_value("Fournisseur", sup, "tiers_account") or frappe.db.get_value("Fournisseur", sup, "account")
			if acc and acc in by_name:
				party_account = by_name[acc]
		elif cli and frappe.db.exists("Client", cli):
			acc = frappe.db.get_value("Client", cli, "tiers_account") or frappe.db.get_value("Client", cli, "account")
			if acc and acc in by_name:
				party_account = by_name[acc]
		if bnk and frappe.db.exists("Banque", bnk):
			acc = frappe.db.get_value("Banque", bnk, "account")
			if acc and acc in by_name:
				bank_account = by_name[acc]

	import re

	def _match_coa(raw_hint: str) -> dict | None:
		hint = (raw_hint or "").strip()
		if not hint:
			return None
		if hint in by_name:
			return by_name[hint]

		# Extract leading numeric code (e.g. "607000 · Achats" -> "607000", "401*" -> "401")
		m = re.match(r"^(\d{2,10})\*?", hint)
		code = m.group(1) if m else ""

		if party_account:
			if (entry_doctype == "Payable Transaction" and code.startswith("401")) or (
				entry_doctype == "Receivable Transaction" and code.startswith("411")
			):
				return party_account
		if bank_account and (code.startswith("532") or "banque" in hint.lower()):
			return bank_account

		if code:
			if code in by_number:
				return by_number[code]
			# Exact prefix match (e.g. 607000 -> 607xxx, 401 -> 401xxx)
			for length in range(len(code), 1, -1):
				prefix = code[:length]
				matches = [a for num, a in by_number.items() if num.startswith(prefix)]
				if len(matches) == 1:
					return matches[0]
				if matches and length >= 3:
					return matches[0]

		# Fallback: case-insensitive substring on account_name
		label_part = hint.split("·", 1)[1].strip().lower() if "·" in hint else hint.lower()
		if len(label_part) >= 4:
			for a in coa_rows:
				if label_part in str(a.account_name or "").lower():
					return a
		return None

	out = []
	for line in parsed:
		raw_acc = str(line.get("account") or line.get("acct") or "").strip()
		matched = _match_coa(raw_acc)
		out.append(
			{
				"account": matched.name if matched else "",
				"account_number": matched.account_number if matched else "",
				"account_name": matched.account_name if matched else "",
				"suggested_account": raw_acc,
				"libelle": str(line.get("libelle") or line.get("lib") or "").strip(),
				"debit": round(float(line.get("debit") or line.get("d") or 0), 3),
				"credit": round(float(line.get("credit") or line.get("c") or 0), 3),
				"tresorerie": str(line.get("tresorerie") or "").strip(),
			}
		)
	return out

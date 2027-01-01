# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted API for the Grand Livre (Ledger Data) Vue island."""

from __future__ import annotations

import base64
import json
from datetime import timedelta
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime

from erpnext.custom_modules.organization.context import require_context
from erpnext.custom_modules.reports.grand_livre_logic import (
	ALL_COLUMNS,
	BALANCE_TOLERANCE,
	DEFAULT_VISIBLE_COLUMNS,
	PAGE_SIZES,
	SORT_COLUMN_SQL,
	apply_running_balance,
	build_grand_livre_sheet_pages,
	match_extract_accounts,
	normalize_visible_columns,
	round3,
	row_lock_status,
)
from erpnext.custom_modules.reports.report_common import (
	AUX_CLIENT_PREFIX,
	AUX_FOURNISSEUR_PREFIX,
	REPORT_CURRENCY,
	as_list,
	check_ledger_read_permission,
	resolve_period,
)

LEDGER_DOCTYPE = "Ecriture Comptable"
AUDIT_ROLES = {"Accounts Manager", "System Manager"}
PREFS_PREFIX = "gl_visible_columns::"


def _parse_json_arg(raw: str | dict | list | None, default: Any) -> Any:
	if raw is None or raw == "":
		return default
	if isinstance(raw, (dict, list)):
		return raw
	try:
		parsed = json.loads(raw)
		return parsed if isinstance(parsed, type(default)) else default
	except (ValueError, TypeError):
		return default


def _can_see_audit() -> bool:
	if frappe.session.user == "Administrator":
		return True
	return bool(AUDIT_ROLES & set(frappe.get_roles()))


def _is_exercice_closed(context: dict[str, Any]) -> bool:
	status = frappe.db.get_value("Exercice", context["exercice"], "status")
	return bool(status and status != "Ouvert")


def _prefs_key() -> str:
	return f"{PREFS_PREFIX}{frappe.session.user}"


def _load_user_columns(can_see_audit: bool) -> list[str]:
	raw = frappe.db.get_default(_prefs_key())
	if not raw:
		return normalize_visible_columns(list(DEFAULT_VISIBLE_COLUMNS), can_see_audit=can_see_audit)
	parsed = _parse_json_arg(raw, [])
	return normalize_visible_columns(parsed, can_see_audit=can_see_audit)


def _resolve_account_scope(filters: dict[str, Any], entreprise: str) -> list[str] | None:
	"""Intersect ledger_type (General / Auxiliaire) and extract_type filters."""
	ledger_type = filters.get("ledger_type") or "General"
	ledger_accounts: list[str] | None = None
	if ledger_type == "Auxiliaire Tous":
		ledger_accounts = frappe.get_all(
			"Chart of Account",
			filters=[
				["entreprise", "=", entreprise],
				[
					"account_number",
					"like",
					f"{AUX_CLIENT_PREFIX}%",
				],
			],
			pluck="name",
		) + frappe.get_all(
			"Chart of Account",
			filters=[
				["entreprise", "=", entreprise],
				[
					"account_number",
					"like",
					f"{AUX_FOURNISSEUR_PREFIX}%",
				],
			],
			pluck="name",
		)
	elif ledger_type == "Auxiliaire Client":
		ledger_accounts = frappe.get_all(
			"Chart of Account",
			filters={"entreprise": entreprise, "account_number": ("like", f"{AUX_CLIENT_PREFIX}%")},
			pluck="name",
		)
	elif ledger_type == "Auxiliaire Fournisseur":
		ledger_accounts = frappe.get_all(
			"Chart of Account",
			filters={"entreprise": entreprise, "account_number": ("like", f"{AUX_FOURNISSEUR_PREFIX}%")},
			pluck="name",
		)

	extract_type = filters.get("extract_type") or "Tous les comptes"
	extract_accounts: list[str] | None = None
	if extract_type not in ("Tous les comptes", "Comptes non soldes"):
		coas = frappe.get_all(
			"Chart of Account",
			filters={"entreprise": entreprise},
			fields=["name", "account_number", "account_name"],
		)
		extract_accounts = match_extract_accounts(
			extract_type=extract_type,
			coa_rows=coas,
			account=filters.get("account") or "",
			from_account=filters.get("from_account") or "",
			to_account=filters.get("to_account") or "",
			saisie_libre=filters.get("saisie_libre") or "",
		)

	if ledger_accounts is not None and extract_accounts is not None:
		return sorted(set(ledger_accounts) & set(extract_accounts))
	if ledger_accounts is not None:
		return sorted(set(ledger_accounts))
	if extract_accounts is not None:
		return sorted(set(extract_accounts))
	return None


def _build_where(
	filters: dict[str, Any],
	column_query: dict[str, Any],
	context: dict[str, Any],
	from_date,
	to_date,
	can_see_audit: bool,
) -> tuple[str, dict[str, Any], bool]:
	"""Build parameterized SQL WHERE clause over `tabEcriture Comptable ec`."""
	clauses = [
		"ec.entreprise = %(entreprise)s",
		"ec.exercice = %(exercice)s",
		"ec.posting_date >= %(from_date)s",
		"ec.posting_date <= %(to_date)s",
	]
	params: dict[str, Any] = {
		"entreprise": context["entreprise"],
		"exercice": context["exercice"],
		"from_date": from_date,
		"to_date": to_date,
	}

	journals = as_list(filters.get("journal")) if filters.get("journal") else []
	if journals:
		clauses.append("ec.journal IN %(journals)s")
		params["journals"] = tuple(journals)

	devises = as_list(filters.get("devise")) if filters.get("devise") else []
	if devises:
		clauses.append("ec.devise IN %(devises)s")
		params["devises"] = tuple(devises)

	lettrage = filters.get("lettrage") or "Tous"
	if lettrage == "Lettre":
		clauses.append("ec.lettrage_status = 'Lettre'")
	elif lettrage == "Partiel":
		clauses.append("ec.lettrage_status = 'Partiel'")
	elif lettrage == "Non lettre":
		clauses.append("coalesce(ec.lettrage_status, 'Non lettre') = 'Non lettre'")

	has_piece = filters.get("has_piece") or "Tous"
	file_exists_sql = (
		"EXISTS (SELECT 1 FROM `tabFile` f "
		"WHERE f.attached_to_doctype = ec.source_doctype "
		"AND f.attached_to_name = ec.source_name)"
	)
	if has_piece == "Avec":
		clauses.append(f"(coalesce(ec.source_doctype, '') != '' AND coalesce(ec.source_name, '') != '' AND {file_exists_sql})")
	elif has_piece == "Sans":
		clauses.append(f"(coalesce(ec.source_doctype, '') = '' OR coalesce(ec.source_name, '') = '' OR NOT {file_exists_sql})")

	scoped_accounts = _resolve_account_scope(filters, context["entreprise"])
	if scoped_accounts is not None:
		if not scoped_accounts:
			return "1 = 0", params, True
		clauses.append("ec.account IN %(scoped_accounts)s")
		params["scoped_accounts"] = tuple(scoped_accounts)

	# Quick column search bar filters (debounced client inputs)
	mvt_q = str(column_query.get("mvt") or filters.get("mvt") or "").strip()
	if mvt_q:
		if "," in mvt_q:
			tokens = [t.strip() for t in mvt_q.split(",") if t.strip()]
			clauses.append("ec.mvt IN %(mvt_tokens)s")
			params["mvt_tokens"] = tuple(tokens)
		else:
			clauses.append("coalesce(ec.mvt, '') LIKE %(q_mvt)s")
			params["q_mvt"] = f"%{mvt_q}%"

	jrn_q = str(column_query.get("journal") or "").strip()
	if jrn_q:
		clauses.append("coalesce(ec.journal, '') LIKE %(q_journal)s")
		params["q_journal"] = f"%{jrn_q}%"

	acc_q = str(column_query.get("account") or "").strip()
	if acc_q:
		clauses.append(
			"(ec.account LIKE %(q_acc)s OR coalesce(ca.account_number, '') LIKE %(q_acc)s OR coalesce(ca.account_name, '') LIKE %(q_acc)s)"
		)
		params["q_acc"] = f"%{acc_q}%"

	date_q = str(column_query.get("posting_date") or "").strip()
	if date_q:
		clauses.append("DATE_FORMAT(ec.posting_date, '%%d/%%m/%%Y') LIKE %(q_date)s")
		params["q_date"] = f"%{date_q}%"

	libelle_q = str(column_query.get("libelle") or filters.get("libelle") or "").strip()
	if libelle_q:
		clauses.append("coalesce(ec.libelle, '') LIKE %(q_libelle)s")
		params["q_libelle"] = f"%{libelle_q}%"

	treso_q = str(column_query.get("tresorerie") or "").strip()
	if treso_q:
		clauses.append("(coalesce(ec.tresorerie, '') LIKE %(q_treso)s OR coalesce(ot.libelle, '') LIKE %(q_treso)s)")
		params["q_treso"] = f"%{treso_q}%"

	let_q = str(column_query.get("lettrage") or "").strip()
	if let_q:
		clauses.append("coalesce(ec.lettrage, '') LIKE %(q_lettrage)s")
		params["q_lettrage"] = f"%{let_q}%"

	ref_q = str(column_query.get("ref_doc") or filters.get("ref_doc") or "").strip()
	if ref_q:
		clauses.append("coalesce(ec.ref_doc, '') LIKE %(q_ref_doc)s")
		params["q_ref_doc"] = f"%{ref_q}%"

	for num_field in ("debit", "credit"):
		raw_num = str(column_query.get(num_field) or "").strip().replace(",", ".").replace(" ", "")
		if raw_num:
			try:
				val = float(raw_num)
				clauses.append(f"ABS(coalesce(ec.{num_field}, 0) - %(q_{num_field})s) < 0.001")
				params[f"q_{num_field}"] = val
			except ValueError:
				clauses.append(f"CAST(coalesce(ec.{num_field}, 0) AS CHAR) LIKE %(q_{num_field}_txt)s")
				params[f"q_{num_field}_txt"] = f"%{raw_num}%"

	if can_see_audit:
		owner_q = str(column_query.get("owner") or "").strip()
		if owner_q:
			clauses.append("coalesce(ec.owner, '') LIKE %(q_owner)s")
			params["q_owner"] = f"%{owner_q}%"
		mod_q = str(column_query.get("modified_by") or "").strip()
		if mod_q:
			clauses.append("coalesce(ec.modified_by, '') LIKE %(q_mod)s")
			params["q_mod"] = f"%{mod_q}%"

	return " AND ".join(clauses), params, False


def _attach_documents(rows: list[dict[str, Any]]) -> None:
	"""Attach latest File metadata per (source_doctype, source_name) in batched queries."""
	by_doctype: dict[str, set[str]] = {}
	for row in rows:
		if row.get("source_doctype") and row.get("source_name"):
			by_doctype.setdefault(row["source_doctype"], set()).add(row["source_name"])

	files: dict[tuple[str, str], dict[str, Any]] = {}
	for doctype, names in by_doctype.items():
		for file_row in frappe.get_all(
			"File",
			filters={"attached_to_doctype": doctype, "attached_to_name": ("in", sorted(names))},
			fields=["name", "attached_to_name", "file_url"],
			order_by="creation desc",
		):
			files.setdefault((doctype, file_row.attached_to_name), file_row)

	for row in rows:
		file_row = files.get((row.get("source_doctype") or "", row.get("source_name") or ""))
		row["has_document"] = bool(file_row)
		row["document_file"] = file_row.file_url if file_row else ""
		row["document_file_name"] = file_row.name if file_row else ""


def _compute_single_account_opening(context: dict[str, Any], account: str, from_date) -> float:
	exercice_debut = getdate(context["date_debut"]) if context.get("date_debut") else None
	if not exercice_debut or from_date <= exercice_debut:
		return 0.0
	res = frappe.db.sql(
		"""
		SELECT coalesce(SUM(debit) - SUM(credit), 0) AS bal
		FROM `tabEcriture Comptable`
		WHERE entreprise = %(entreprise)s
		  AND exercice = %(exercice)s
		  AND account = %(account)s
		  AND posting_date >= %(debut)s
		  AND posting_date < %(from_date)s
		""",
		{
			"entreprise": context["entreprise"],
			"exercice": context["exercice"],
			"account": account,
			"debut": exercice_debut,
			"from_date": from_date,
		},
		as_dict=True,
	)
	return round3(res[0].bal if res else 0.0)


@frappe.whitelist()
def get_filter_options() -> dict[str, Any]:
	"""Filter dropdown options, column preferences, and user capabilities for Grand Livre."""
	check_ledger_read_permission()
	context = require_context()
	entreprise = context["entreprise"]
	can_see_audit = _can_see_audit()

	journals = frappe.get_all(
		"Journal",
		filters={"disabled": 0},
		fields=["name", "journal_code", "journal_name", "journal_type"],
		order_by="name asc",
		limit_page_length=0,
	)
	currencies = frappe.get_all(
		"Currency",
		filters={"enabled": 1},
		fields=["name"],
		order_by="name asc",
		limit_page_length=0,
	)
	accounts = frappe.get_all(
		"Chart of Account",
		filters={"entreprise": entreprise, "is_group": 0, "disabled": 0},
		fields=["name", "account_number", "account_name"],
		order_by="account_number asc, name asc",
		limit_page_length=0,
	)
	return {
		"journals": [
			{
				"value": j.name,
				"label": f"{j.journal_code or j.name} — {j.journal_name}" if j.journal_name else j.name,
				"code": j.journal_code or j.name,
			}
			for j in journals
		],
		"currencies": [c.name for c in currencies] or [REPORT_CURRENCY],
		"accounts": [
			{
				"value": a.name,
				"account_number": a.account_number or "",
				"account_name": a.account_name or "",
				"label": f"{a.account_number} · {a.account_name}" if a.account_number else a.name,
			}
			for a in accounts
		],
		"visible_columns": _load_user_columns(can_see_audit),
		"default_columns": normalize_visible_columns(list(DEFAULT_VISIBLE_COLUMNS), can_see_audit=can_see_audit),
		"all_columns": [col for col in ALL_COLUMNS if can_see_audit or col not in ("owner", "modified_by")],
		"can_see_audit": can_see_audit,
		"exercice_closed": _is_exercice_closed(context),
		"context": {
			"entreprise": context["entreprise"],
			"entreprise_label": context.get("entreprise_label") or context["entreprise"],
			"exercice": context["exercice"],
			"exercice_label": context.get("exercice_label") or context["exercice"],
			"date_debut": str(context.get("date_debut") or ""),
			"date_fin": str(context.get("date_fin") or ""),
		},
	}


@frappe.whitelist()
def save_column_preferences(visible_columns: str = "[]") -> dict[str, Any]:
	"""Persist the current user's visible column list for Grand Livre."""
	check_ledger_read_permission()
	can_see_audit = _can_see_audit()
	parsed = _parse_json_arg(visible_columns, [])
	normalized = normalize_visible_columns(parsed, can_see_audit=can_see_audit)
	frappe.db.set_default(_prefs_key(), json.dumps(normalized))
	return {"visible_columns": normalized}


@frappe.whitelist()
def reset_column_preferences() -> dict[str, Any]:
	"""Restore default Grand Livre columns for the current user."""
	check_ledger_read_permission()
	can_see_audit = _can_see_audit()
	frappe.db.set_default(_prefs_key(), "")
	return {"visible_columns": normalize_visible_columns(list(DEFAULT_VISIBLE_COLUMNS), can_see_audit=can_see_audit)}


@frappe.whitelist()
def get_ledger_data(
	filters: str = "{}",
	column_query: str = "{}",
	sort_by: str = "posting_date",
	sort_dir: str = "asc",
	page: int = 1,
	page_size: int = 25,
) -> dict[str, Any]:
	"""Paginated Grand Livre query with global totals, currency breakdown, and row locks."""
	check_ledger_read_permission()
	context = require_context()
	can_see_audit = _can_see_audit()
	exercice_closed = _is_exercice_closed(context)

	parsed_filters = _parse_json_arg(filters, {})
	parsed_query = _parse_json_arg(column_query, {})

	page_size_i = cint(page_size)
	if page_size_i not in PAGE_SIZES:
		page_size_i = 25
	page_i = max(cint(page), 1)

	sort_col = sort_by if sort_by in SORT_COLUMN_SQL else "posting_date"
	sort_order = "DESC" if str(sort_dir).lower() == "desc" else "ASC"
	order_expr = f"{SORT_COLUMN_SQL[sort_col]} {sort_order}, ec.posting_date ASC, ec.mvt ASC, ec.creation ASC"

	from_date, to_date = resolve_period(parsed_filters, context)
	where_sql, params, empty_early = _build_where(
		parsed_filters,
		parsed_query,
		context,
		from_date,
		to_date,
		can_see_audit,
	)

	empty_response = {
		"rows": [],
		"opening_row": None,
		"show_running_balance": False,
		"total_count": 0,
		"page": 1,
		"pages": 1,
		"page_size": page_size_i,
		"totals": {"total_debit": 0.0, "total_credit": 0.0, "solde": 0.0, "balanced": True},
		"totals_by_currency": [],
		"period": {"from_date": str(from_date), "to_date": str(to_date)},
		"exercice_closed": exercice_closed,
	}
	if empty_early:
		return empty_response

	joins_sql = """
		FROM `tabEcriture Comptable` ec
		LEFT JOIN `tabChart of Account` ca ON ca.name = ec.account
		LEFT JOIN `tabOperation Tresorerie` ot ON ot.name = ec.tresorerie
	"""

	# Special mode: Comptes non soldes — exclude accounts whose filtered period balance is zero
	if (parsed_filters.get("extract_type") or "Tous les comptes") == "Comptes non soldes":
		unsettled = frappe.db.sql(
			f"""
			SELECT ec.account
			{joins_sql}
			WHERE {where_sql}
			GROUP BY ec.account
			HAVING ABS(coalesce(SUM(ec.debit), 0) - coalesce(SUM(ec.credit), 0)) > %(tol)s
			""",
			{**params, "tol": BALANCE_TOLERANCE},
			pluck="account",
		)
		if not unsettled:
			return empty_response
		where_sql = f"{where_sql} AND ec.account IN %(unsettled_accounts)s"
		params["unsettled_accounts"] = tuple(unsettled)

	# 1. Global totals + total count + currency breakdown (always over ALL matching rows)
	currency_rows = frappe.db.sql(
		f"""
		SELECT
			coalesce(NULLIF(ec.devise, ''), %(default_currency)s) AS devise,
			COUNT(*) AS cnt,
			coalesce(SUM(ec.debit), 0) AS total_debit,
			coalesce(SUM(ec.credit), 0) AS total_credit
		{joins_sql}
		WHERE {where_sql}
		GROUP BY coalesce(NULLIF(ec.devise, ''), %(default_currency)s)
		""",
		{**params, "default_currency": REPORT_CURRENCY},
		as_dict=True,
	)

	total_count = sum(cint(r.cnt) for r in currency_rows)
	if not total_count:
		return empty_response

	totals_by_currency = sorted(
		[
			{
				"devise": r.devise,
				"total_debit": round3(r.total_debit),
				"total_credit": round3(r.total_credit),
				"solde": round3(flt(r.total_debit) - flt(r.total_credit)),
				"count": cint(r.cnt),
			}
			for r in currency_rows
		],
		key=lambda item: (0 if item["devise"] == REPORT_CURRENCY else 1, item["devise"]),
	)
	global_debit = round3(sum(flt(r.total_debit) for r in currency_rows))
	global_credit = round3(sum(flt(r.total_credit) for r in currency_rows))
	global_solde = round3(global_debit - global_credit)

	pages = max((total_count + page_size_i - 1) // page_size_i, 1)
	page_i = min(page_i, pages)
	offset = (page_i - 1) * page_size_i

	audit_select = ", ec.owner, ec.modified_by" if can_see_audit else ""
	rows = frappe.db.sql(
		f"""
		SELECT
			ec.name,
			ec.posting_date,
			ec.journal,
			ec.mvt,
			ec.account,
			ca.account_number,
			ca.account_name,
			ec.libelle,
			ec.debit,
			ec.credit,
			coalesce(NULLIF(ec.devise, ''), %(default_currency)s) AS devise,
			ec.ref_doc,
			ec.tresorerie,
			ot.libelle AS tresorerie_libelle,
			ec.lettrage,
			ec.lettrage_status,
			ec.pointe,
			ec.rapprochement_manuel,
			ec.declaration_cloture,
			ec.source_entry_doctype,
			ec.source_entry,
			ec.source_doctype,
			ec.source_name
			{audit_select}
		{joins_sql}
		WHERE {where_sql}
		ORDER BY {order_expr}
		LIMIT %(limit)s OFFSET %(offset)s
		""",
		{**params, "default_currency": REPORT_CURRENCY, "limit": page_size_i, "offset": offset},
		as_dict=True,
	)

	_attach_documents(rows)

	for row in rows:
		num = row.get("account_number") or ""
		name = row.get("account_name") or ""
		row["account_display"] = f"{num} · {name}".strip(" ·") if (num or name) else row["account"]
		row["debit"] = round3(row.get("debit"))
		row["credit"] = round3(row.get("credit"))
		row["posting_date"] = str(row["posting_date"]) if row.get("posting_date") else ""
		row["lock"] = row_lock_status(row, exercice_closed=exercice_closed)

	# Single-account progressive balance + opening row ("Solde précédent")
	opening_row = None
	show_running_balance = False
	if (parsed_filters.get("extract_type") or "") == "Compte" and sort_col == "posting_date" and sort_order == "ASC":
		matched_accounts = _resolve_account_scope(parsed_filters, context["entreprise"]) or []
		if len(matched_accounts) == 1:
			single_account = matched_accounts[0]
			opening_bal = _compute_single_account_opening(context, single_account, from_date)
			show_running_balance = True
			prior_net = 0.0
			if offset > 0:
				prior_res = frappe.db.sql(
					f"""
					SELECT coalesce(SUM(t.net), 0) AS net_sum FROM (
						SELECT (coalesce(ec.debit, 0) - coalesce(ec.credit, 0)) AS net
						{joins_sql}
						WHERE {where_sql}
						ORDER BY {order_expr}
						LIMIT %(offset)s
					) t
					""",
					{**params, "offset": offset},
					as_dict=True,
				)
				prior_net = round3(prior_res[0].net_sum if prior_res else 0.0)
			apply_running_balance(rows, starting_balance=round3(opening_bal + prior_net))
			if page_i == 1 and abs(opening_bal) > BALANCE_TOLERANCE:
				opening_until = (getdate(from_date) - timedelta(days=1)).strftime("%d/%m/%Y")
				opening_row = {
					"account": single_account,
					"account_display": rows[0]["account_display"] if rows else single_account,
					"libelle": _("Solde precedent au {0}").format(opening_until),
					"debit": round3(opening_bal) if opening_bal > 0 else 0.0,
					"credit": round3(-opening_bal) if opening_bal < 0 else 0.0,
					"solde_progressif": opening_bal,
					"devise": REPORT_CURRENCY,
				}

	return {
		"rows": rows,
		"opening_row": opening_row,
		"show_running_balance": show_running_balance,
		"total_count": total_count,
		"page": page_i,
		"pages": pages,
		"page_size": page_size_i,
		"totals": {
			"total_debit": global_debit,
			"total_credit": global_credit,
			"solde": global_solde,
			"balanced": abs(global_solde) <= BALANCE_TOLERANCE,
		},
		"totals_by_currency": totals_by_currency,
		"period": {"from_date": str(from_date), "to_date": str(to_date)},
		"exercice_closed": exercice_closed,
	}


def _sheet_company_info(entreprise: str) -> dict[str, str]:
	doc = frappe.db.get_value(
		"Entreprise",
		entreprise,
		[
			"raison_sociale",
			"matricule_fiscal",
			"numero",
			"rue",
			"code_postal",
			"ville",
			"pays_adresse",
			"pays",
		],
		as_dict=True,
	)
	if not doc:
		return {"name": entreprise, "address": "", "country": "", "tax_id": ""}
	address_parts = [
		part
		for part in (
			doc.numero,
			doc.rue,
			" ".join(part for part in (doc.code_postal, doc.ville) if part),
		)
		if part
	]
	return {
		"name": doc.raison_sociale or entreprise,
		"address": ", ".join(address_parts),
		"country": doc.pays_adresse or doc.pays or "",
		"tax_id": doc.matricule_fiscal or "",
	}


def _sheet_extract_label(filters: dict[str, Any]) -> str:
	extract_type = filters.get("extract_type") or "Tous les comptes"
	if extract_type == "Compte":
		target = (filters.get("account") or "").strip()
		if not target:
			return ""
		num = target.split(" · ")[0].split(" - ")[0].strip() if (" · " in target or " - " in target) else ""
		if not num:
			num = frappe.db.get_value("Chart of Account", target, "account_number") or target
		return f"Compte {num}"
	if extract_type == "Intervalle des comptes":
		fr = (filters.get("from_account") or "").strip()
		to = (filters.get("to_account") or "").strip()
		fr = fr.split(" · ")[0].split(" - ")[0].strip() if (" · " in fr or " - " in fr) else fr
		to = to.split(" · ")[0].split(" - ")[0].strip() if (" · " in to or " - " in to) else to
		parts = []
		if fr:
			parts.append(f"Du {fr}")
		if to:
			parts.append(f"au {to}")
		return " ".join(parts)
	if extract_type == "Saisie libre":
		raw = (filters.get("saisie_libre") or "").strip()
		return f"Saisie libre: {raw}" if raw else ""
	return ""


def _prepare_sheet_payload(
	filters: str = "{}",
	column_query: str = "{}",
	sheet_page: int = 1,
	pages_per_view: int = 10,
) -> dict[str, Any]:
	check_ledger_read_permission()
	context = require_context()
	can_see_audit = _can_see_audit()
	parsed_filters = _parse_json_arg(filters, {})
	parsed_query = _parse_json_arg(column_query, {})

	from_date, to_date = resolve_period(parsed_filters, context)
	where_sql, params, empty_early = _build_where(
		parsed_filters,
		parsed_query,
		context,
		from_date,
		to_date,
		can_see_audit,
	)

	joins_sql = """
		FROM `tabEcriture Comptable` ec
		LEFT JOIN `tabChart of Account` ca ON ca.name = ec.account
		LEFT JOIN `tabOperation Tresorerie` ot ON ot.name = ec.tresorerie
	"""

	rows = []
	if not empty_early:
		extract_type = parsed_filters.get("extract_type") or "Tous les comptes"
		if extract_type == "Comptes non soldes":
			unsettled = frappe.db.sql(
				f"""
				SELECT ec.account
				{joins_sql}
				WHERE {where_sql}
				GROUP BY ec.account
				HAVING ABS(coalesce(SUM(ec.debit), 0) - coalesce(SUM(ec.credit), 0)) > %(tol)s
				""",
				{**params, "tol": BALANCE_TOLERANCE},
				pluck="account",
			)
			if unsettled:
				where_sql = f"{where_sql} AND ec.account IN %(unsettled_accounts)s"
				params["unsettled_accounts"] = tuple(unsettled)
			else:
				empty_early = True

		if not empty_early:
			rows = frappe.db.sql(
				f"""
				SELECT
					ec.posting_date,
					ec.mvt,
					ec.account,
					ca.account_number,
					ca.account_name,
					ec.libelle,
					ec.journal,
					ec.ref_doc,
					ec.debit,
					ec.credit,
					ec.source_entry_doctype,
					ec.source_entry
				{joins_sql}
				WHERE {where_sql}
				ORDER BY coalesce(ca.account_number, ec.account) ASC, ec.posting_date ASC, ec.mvt ASC, ec.creation ASC
				""",
				params,
				as_dict=True,
			)

	exercice_debut = getdate(context["date_debut"]) if context.get("date_debut") else None
	openings: dict[str, float] = {}
	if exercice_debut and from_date > exercice_debut:
		opening_until = from_date - timedelta(days=1)
		opening_rows = frappe.db.sql(
			"""
			SELECT account, coalesce(SUM(debit) - SUM(credit), 0) AS balance
			FROM `tabEcriture Comptable`
			WHERE entreprise = %(entreprise)s
			  AND exercice = %(exercice)s
			  AND posting_date >= %(debut)s
			  AND posting_date <= %(until)s
			GROUP BY account
			""",
			{
				"entreprise": context["entreprise"],
				"exercice": context["exercice"],
				"debut": exercice_debut,
				"until": opening_until,
			},
			as_dict=True,
		)
		for r in opening_rows:
			openings[r.account] = round3(r.balance)

	accounts_map: dict[str, dict[str, Any]] = {}
	for r in rows:
		acc_id = r.account
		code = r.account_number or acc_id
		name = r.account_name or acc_id
		acc = accounts_map.get(acc_id)
		if acc is None:
			acc = {
				"account": acc_id,
				"code": code,
				"name": name,
				"opening_solde": openings.get(acc_id, 0.0),
				"entries": [],
			}
			accounts_map[acc_id] = acc
		acc["entries"].append(
			{
				"date": getdate(r.posting_date).strftime("%d/%m/%Y") if r.posting_date else "",
				"mvt": r.mvt or "",
				"libelle": r.libelle or "",
				"jrn": r.journal or "",
				"ref": r.ref_doc or "",
				"debit": round3(r.debit),
				"credit": round3(r.credit),
				"source_entry_doctype": r.source_entry_doctype or "",
				"source_entry": r.source_entry or "",
			}
		)

	has_quick_query = any(str(v or "").strip() for v in parsed_query.values())
	extract_type = parsed_filters.get("extract_type") or "Tous les comptes"
	if openings and not has_quick_query and extract_type != "Comptes non soldes":
		scoped_accounts = _resolve_account_scope(parsed_filters, context["entreprise"])
		scoped_set = set(scoped_accounts) if scoped_accounts is not None else None
		missing_ids = [
			acc_id
			for acc_id, bal in openings.items()
			if acc_id not in accounts_map
			and (scoped_set is None or acc_id in scoped_set)
			and abs(bal) > BALANCE_TOLERANCE
		]
		if missing_ids:
			coa_info = {
				a.name: a
				for a in frappe.get_all(
					"Chart of Account",
					filters={"name": ("in", missing_ids)},
					fields=["name", "account_number", "account_name"],
				)
			}
			for acc_id in missing_ids:
				info = coa_info.get(acc_id) or {}
				accounts_map[acc_id] = {
					"account": acc_id,
					"code": info.get("account_number") or acc_id,
					"name": info.get("account_name") or acc_id,
					"opening_solde": openings[acc_id],
					"entries": [],
				}

	accounts = sorted(accounts_map.values(), key=lambda a: (a["code"], a["account"]))
	company_info = _sheet_company_info(context["entreprise"])
	period_fmt = {
		"from_date": getdate(from_date).strftime("%d/%m/%Y"),
		"to_date": getdate(to_date).strftime("%d/%m/%Y"),
	}
	extract_label = _sheet_extract_label(parsed_filters)
	generated_at = now_datetime().strftime("%d/%m/%Y à %H:%M:%S")

	result = build_grand_livre_sheet_pages(
		company_info=company_info,
		period=period_fmt,
		accounts=accounts,
		generated_at=generated_at,
		extract_label=extract_label,
		sheet_page=max(cint(sheet_page), 1),
		pages_per_view=max(min(cint(pages_per_view) or 100000, 100000), 1),
	)
	result["company"] = company_info
	result["period"] = period_fmt
	result["extract_label"] = extract_label
	result["context_label"] = context.get("entreprise_label") or context["entreprise"]
	return result


@frappe.whitelist()
def get_grand_livre_sheet(
	filters: str = "{}",
	column_query: str = "{}",
	sheet_page: int = 1,
	pages_per_view: int = 10,
) -> dict[str, Any]:
	"""Return structured openpyxl-compatible Grand Livre sheet pages for native Sheet & PDF views."""
	return _prepare_sheet_payload(
		filters=filters,
		column_query=column_query,
		sheet_page=sheet_page,
		pages_per_view=max(min(cint(pages_per_view) or 10, 25), 1),
	)


def _fmt_fr_num(value: Any) -> str:
	if value is None or value == "":
		return ""
	n = round3(value)
	formatted = f"{n:,.3f}".replace(",", " ").replace(".", ",")
	return formatted


def _wrap_grand_livre_html(html_code: str, css_code: str = "", title: str = "Grand Livre") -> str:
	body = (html_code or "").strip()
	if "<html" in body.lower() or "<!doctype" in body.lower():
		if (css_code or "").strip() and "<style" not in body.lower() and "</head>" in body.lower():
			idx = body.lower().index("</head>")
			return body[:idx] + f"<style>\n{css_code}\n</style>\n" + body[idx:]
		return body
	style_tag = f"<style>\n{css_code}\n</style>" if (css_code or "").strip() else ""
	return (
		"<!DOCTYPE html>\n"
		'<html lang="fr">\n'
		f"<head>\n<meta charset=\"UTF-8\" />\n<title>{title}</title>\n{style_tag}\n</head>\n"
		f"<body>\n{body}\n</body>\n</html>"
	)


def _resolve_ledger_print_format(print_format: str = "", ledger_type: str = "") -> dict[str, Any] | None:
	"""Resolve the Reports Print Format (Ledger) to use for preview/PDF.
	Pass print_format='__builtin__' to force the built-in PyMuPDF layout."""
	if print_format == "__builtin__":
		return None
	if not frappe.db.exists("DocType", "Reports Print Format"):
		return None
	fields = ["name", "template_title", "layout_id", "ledger_type", "is_default", "editor_mode", "html_code", "css_code", "modified"]

	def _pick(filters: dict[str, Any]) -> dict[str, Any] | None:
		rows = frappe.get_all(
			"Reports Print Format",
			filters=filters,
			fields=fields,
			order_by="modified desc",
			limit_page_length=20,
		)
		for r in rows:
			if (r.get("html_code") or "").strip():
				return r
		return None

	if print_format:
		doc = _pick({"name": print_format, "category": "Ledger"})
		if doc:
			return doc
	if ledger_type:
		doc = _pick({"category": "Ledger", "ledger_type": ledger_type, "is_default": 0})
		if doc:
			return doc
	doc = _pick({"category": "Ledger", "is_default": 1})
	if doc:
		return doc
	return _pick({"category": "Ledger"})


@frappe.whitelist()
def get_ledger_print_formats() -> list[dict[str, Any]]:
	"""List saved Reports Print Format (Ledger) records for the Reports PDF picker."""
	check_ledger_read_permission()
	if not frappe.db.exists("DocType", "Reports Print Format"):
		return []
	rows = frappe.get_all(
		"Reports Print Format",
		filters={"category": "Ledger"},
		fields=["name", "template_title", "layout_id", "ledger_type", "is_default", "editor_mode", "html_code", "modified"],
		order_by="is_default desc, modified desc",
		limit_page_length=50,
	)
	out: list[dict[str, Any]] = []
	for r in rows:
		out.append(
			{
				"name": r.get("name"),
				"template_title": r.get("template_title") or r.get("name"),
				"layout_id": r.get("layout_id") or "default",
				"ledger_type": r.get("ledger_type") or "",
				"is_default": int(r.get("is_default") or 0),
				"editor_mode": r.get("editor_mode") or "HTML/CSS",
				"has_html": bool((r.get("html_code") or "").strip()),
				"modified": str(r.get("modified") or ""),
			}
		)
	return out


def _render_grand_livre_template_html(payload: dict[str, Any], tpl_doc: dict[str, Any]) -> str:
	default_widths = [10.5, 5.5, 15.0, 22.0, 4.5, 14.5, 12.5, 12.5, 13.5]
	col_widths = payload.get("col_widths") or default_widths
	total_w = sum(col_widths) or 110.5
	col_pct_widths = [f"{(w / total_w) * 100:.3f}%" for w in col_widths]

	prepared_pages: list[dict[str, Any]] = []
	for page_obj in payload.get("pages") or []:
		rows = page_obj.get("rows") or []
		footer_rows = [r for r in rows if r.get("kind") in ("reporter", "footer")]
		body_rows = [r for r in rows if r.get("kind") not in ("reporter", "footer")]
		while body_rows and body_rows[-1].get("kind") == "gap":
			body_rows.pop()
		prepared_pages.append(
			{
				**page_obj,
				"body_rows": body_rows,
				"footer_rows": footer_rows,
			}
		)

	company = payload.get("company") or {}
	period = payload.get("period") or {}
	flat_lines: list[dict[str, Any]] = []
	for p in prepared_pages:
		current_acc = ""
		for r in p["body_rows"]:
			if r.get("kind") == "acc_title":
				current_acc = r.get("account_label") or ""
			elif r.get("kind") == "entry":
				flat_lines.append(
					{
						"date": r.get("date") or "",
						"mvt": r.get("mvt") or "",
						"account": current_acc,
						"label": r.get("libelle") or "",
						"journal": r.get("jrn") or "",
						"piece": r.get("ref") or "",
						"debit": _fmt_fr_num(r.get("debit")),
						"credit": _fmt_fr_num(r.get("credit")),
						"balance": _fmt_fr_num(r.get("solde")),
					}
				)

	source = _wrap_grand_livre_html(
		tpl_doc.get("html_code") or "",
		tpl_doc.get("css_code") or "",
		title=f"Grand Livre — {company.get('name') or ''}",
	)
	return frappe.render_template(
		source,
		{
			"pages": prepared_pages,
			"col_pct_widths": col_pct_widths,
			"company": company,
			"period": period,
			"extract_label": payload.get("extract_label") or "",
			"totals": payload.get("totals") or {},
			"header": {
				"company_name": company.get("name") or "",
				"company_tax_id": company.get("tax_id") or "",
				"period_from": period.get("from_date") or "",
				"period_to": period.get("to_date") or "",
				"ledger_type": payload.get("extract_label") or "Grand Livre",
			},
			"lines": flat_lines,
			"fmt_num": _fmt_fr_num,
		},
	)


@frappe.whitelist()
def render_grand_livre_html(
	filters: str = "{}",
	column_query: str = "{}",
	sheet_page: int = 1,
	pages_per_view: int = 10,
	print_format: str = "",
) -> dict[str, Any]:
	"""Render Grand Livre pages using the chosen Reports Print Format Jinja template."""
	check_ledger_read_permission()
	parsed_filters = _parse_json_arg(filters, {})
	ledger_type = parsed_filters.get("ledger_type") or "General"
	tpl_doc = _resolve_ledger_print_format(print_format=print_format, ledger_type=ledger_type)
	if not tpl_doc:
		return {"use_builtin": True, "print_format": "", "print_format_title": ""}

	payload = _prepare_sheet_payload(
		filters=filters,
		column_query=column_query,
		sheet_page=sheet_page,
		pages_per_view=max(min(cint(pages_per_view) or 10, 25), 1),
	)
	html = _render_grand_livre_template_html(payload, tpl_doc)
	return {
		"use_builtin": False,
		"html": html,
		"print_format": tpl_doc.get("name") or "",
		"print_format_title": tpl_doc.get("template_title") or tpl_doc.get("name") or "",
		"total_pages": payload.get("total_pages") or 1,
		"sheet_page": payload.get("sheet_page") or 1,
		"total_sheet_views": payload.get("total_sheet_views") or 1,
		"page_range_start": payload.get("page_range_start") or 1,
		"page_range_end": payload.get("page_range_end") or 1,
		"total_accounts": payload.get("total_accounts") or 0,
		"total_entries": payload.get("total_entries") or 0,
		"totals": payload.get("totals") or {},
		"company": payload.get("company") or {},
		"period": payload.get("period") or {},
	}


@frappe.whitelist()
def download_grand_livre_pdf(
	filters: str = "{}",
	column_query: str = "{}",
	print_format: str = "",
) -> dict[str, Any]:
	"""Render the Grand Livre A4 PDF using the selected Reports Print Format
	(Frappe Jinja -> PDF) or fall back to the built-in PyMuPDF renderer."""
	parsed_filters = _parse_json_arg(filters, {})
	ledger_type = parsed_filters.get("ledger_type") or "General"
	tpl_doc = _resolve_ledger_print_format(print_format=print_format, ledger_type=ledger_type)
	if tpl_doc and (tpl_doc.get("html_code") or "").strip():
		from frappe.utils.pdf import get_pdf

		payload = _prepare_sheet_payload(
			filters=filters,
			column_query=column_query,
			sheet_page=1,
			pages_per_view=100000,
		)
		html = _render_grand_livre_template_html(payload, tpl_doc)
		try:
			pdf_bytes = get_pdf(html, options={"page-size": "A4", "orientation": "Portrait"})
			period = payload.get("period") or {}
			f_dt = (period.get("from_date") or "").replace("/", "-")
			t_dt = (period.get("to_date") or "").replace("/", "-")
			label = (payload.get("context_label") or "Grand Livre").replace("/", "_")
			filename = f"Grand Livre {label} {f_dt} - {t_dt}.pdf".strip()
			return {
				"filename": filename,
				"content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
				"print_format": tpl_doc.get("name") or "",
				"print_format_title": tpl_doc.get("template_title") or tpl_doc.get("name") or "",
			}
		except Exception:  # noqa: BLE001 — fall back to PyMuPDF if Chromium/wkhtmltopdf fails
			frappe.log_error("Grand Livre Jinja PDF failed; falling back to PyMuPDF", frappe.get_traceback())
	try:
		import pymupdf as fitz
	except ImportError:
		try:
			import fitz
		except ImportError:
			return {"fallback": True}

	payload = _prepare_sheet_payload(
		filters=filters,
		column_query=column_query,
		sheet_page=1,
		pages_per_view=100000,
	)
	pages = payload.get("pages") or []
	col_widths = payload.get("col_widths") or [10.5, 5.5, 15.0, 22.0, 4.5, 14.5, 12.5, 12.5, 13.5]

	page_w, page_h = 595.0, 842.0
	margin_x, margin_y = 16.0, 16.0
	usable_w = page_w - (2.0 * margin_x)
	total_units = sum(col_widths) or 110.5
	col_w = [(w / total_units) * usable_w for w in col_widths]
	col_x = [margin_x]
	for w in col_w[:-1]:
		col_x.append(col_x[-1] + w)

	def span_x(c_start: int, c_end: int) -> tuple[float, float]:
		x0 = col_x[c_start]
		w = sum(col_w[c_start : c_end + 1])
		return x0, w

	y_scale = (page_h - 2.0 * margin_y) / 910.0
	navy = (0.0, 0.0, 0.5)
	black = (0.0, 0.0, 0.0)
	border_col = (0.2, 0.25, 0.33)
	reporter_fill = (0.722, 0.722, 0.902)
	header_fill = (0.973, 0.980, 0.988)

	doc = fitz.open()

	def draw_cell(
		pdf_page,
		x: float,
		y: float,
		w: float,
		h: float,
		text: str = "",
		fontsize: float = 7.5,
		fontname: str = "helv",
		color: tuple[float, float, float] = black,
		align: int = fitz.TEXT_ALIGN_LEFT,
		border: bool = True,
		fill: tuple[float, float, float] | None = None,
	) -> None:
		rect = fitz.Rect(x, y, x + w, y + h)
		if fill is not None or border:
			pdf_page.draw_rect(
				rect,
				color=border_col if border else None,
				fill=fill,
				width=0.5 if border else 0,
			)
		if text:
			pad_x = 2.5
			lines = str(text).count("\n") + 1
			text_h = lines * fontsize * 1.25
			pad_top = max(1.5, (h - text_h) / 2.0)
			inner = fitz.Rect(x + pad_x, y + pad_top, x + w - pad_x, y + h - 1.0)
			pdf_page.insert_textbox(
				inner,
				str(text),
				fontsize=fontsize,
				fontname=fontname,
				color=color,
				align=align,
			)

	for page_obj in pages:
		pdf_page = doc.new_page(width=page_w, height=page_h)
		rows = page_obj.get("rows") or []
		footer_rows = [r for r in rows if r.get("kind") in ("reporter", "footer")]
		body_rows = [r for r in rows if r.get("kind") not in ("reporter", "footer")]
		# Trim trailing gap rows before footer
		while body_rows and body_rows[-1].get("kind") == "gap":
			body_rows.pop()

		y = margin_y
		idx = 0
		while idx < len(body_rows):
			row = body_rows[idx]
			kind = row.get("kind")
			h = float(row.get("height") or 14.0) * y_scale

			if kind == "company":
				x0, w0 = span_x(0, 2)
				draw_cell(pdf_page, x0, y, w0, h, row.get("company_text") or "", fontsize=8.0, fontname="hebo", border=False)
				if row.get("show_title"):
					tx, tw = span_x(3, 6)
					th = sum(float(body_rows[idx + k].get("height") or 14.0) * y_scale for k in range(min(4, len(body_rows) - idx)))
					draw_cell(pdf_page, tx, y, tw, th, "Grand Livre", fontsize=16.0, fontname="helv", color=navy, align=fitz.TEXT_ALIGN_CENTER, border=False)
			elif kind == "period":
				x0, w0 = span_x(0, 8)
				draw_cell(pdf_page, x0, y, w0, h, row.get("text") or "", fontsize=8.0, fontname="hebo", align=fitz.TEXT_ALIGN_CENTER, border=False)
			elif kind == "acc_title":
				x0, w0 = span_x(0, 5)
				draw_cell(pdf_page, x0, y, w0, h, row.get("account_label") or "", fontsize=8.5, fontname="heit", fill=(0.98, 0.99, 1.0))
				x1, w1 = span_x(6, 7)
				draw_cell(pdf_page, x1, y, w1, h, "Mouvements", fontsize=8.0, color=navy, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
				next_h = float(body_rows[idx + 1].get("height") or 16.0) * y_scale if idx + 1 < len(body_rows) else h
				draw_cell(pdf_page, col_x[8], y, col_w[8], h + next_h, "Solde", fontsize=8.0, color=navy, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
			elif kind == "acc_cols":
				draw_cell(pdf_page, col_x[0], y, col_w[0], h, "Date", fontsize=7.8, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
				draw_cell(pdf_page, col_x[1], y, col_w[1], h, "Mvt", fontsize=7.8, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
				lx, lw = span_x(2, 3)
				draw_cell(pdf_page, lx, y, lw, h, "Libellé écriture", fontsize=7.8, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
				draw_cell(pdf_page, col_x[4], y, col_w[4], h, "Jrn", fontsize=7.8, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
				draw_cell(pdf_page, col_x[5], y, col_w[5], h, "Réf.", fontsize=7.8, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
				draw_cell(pdf_page, col_x[6], y, col_w[6], h, "Débit", fontsize=7.8, color=navy, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
				draw_cell(pdf_page, col_x[7], y, col_w[7], h, "Crédit", fontsize=7.8, color=navy, align=fitz.TEXT_ALIGN_CENTER, fill=header_fill)
			elif kind == "entry":
				draw_cell(pdf_page, col_x[0], y, col_w[0], h, row.get("date") or "", fontsize=7.0, align=fitz.TEXT_ALIGN_CENTER)
				draw_cell(pdf_page, col_x[1], y, col_w[1], h, str(row.get("mvt") or ""), fontsize=7.0, align=fitz.TEXT_ALIGN_CENTER)
				lx, lw = span_x(2, 3)
				draw_cell(pdf_page, lx, y, lw, h, row.get("libelle") or "", fontsize=7.0, align=fitz.TEXT_ALIGN_LEFT)
				draw_cell(pdf_page, col_x[4], y, col_w[4], h, row.get("jrn") or "", fontsize=7.0, align=fitz.TEXT_ALIGN_CENTER)
				draw_cell(pdf_page, col_x[5], y, col_w[5], h, row.get("ref") or "", fontsize=6.3, align=fitz.TEXT_ALIGN_LEFT)
				draw_cell(pdf_page, col_x[6], y, col_w[6], h, _fmt_fr_num(row.get("debit")), fontsize=7.0, align=fitz.TEXT_ALIGN_RIGHT)
				draw_cell(pdf_page, col_x[7], y, col_w[7], h, _fmt_fr_num(row.get("credit")), fontsize=7.0, align=fitz.TEXT_ALIGN_RIGHT)
				draw_cell(pdf_page, col_x[8], y, col_w[8], h, _fmt_fr_num(row.get("solde")), fontsize=7.0, align=fitz.TEXT_ALIGN_RIGHT)
			elif kind == "acc_total":
				lx, lw = span_x(0, 5)
				draw_cell(pdf_page, lx, y, lw, h, row.get("label") or "", fontsize=7.3, fontname="hebi", align=fitz.TEXT_ALIGN_LEFT)
				draw_cell(pdf_page, col_x[6], y, col_w[6], h, _fmt_fr_num(row.get("debit")), fontsize=7.5, fontname="hebo", align=fitz.TEXT_ALIGN_RIGHT)
				draw_cell(pdf_page, col_x[7], y, col_w[7], h, _fmt_fr_num(row.get("credit")), fontsize=7.5, fontname="hebo", align=fitz.TEXT_ALIGN_RIGHT)
				draw_cell(pdf_page, col_x[8], y, col_w[8], h, _fmt_fr_num(row.get("solde")), fontsize=7.5, fontname="hebo", align=fitz.TEXT_ALIGN_RIGHT)

			y += h
			idx += 1

		# Pin page footer near bottom of A4 sheet
		rep_h = 18.0 * y_scale
		ftr_h = 14.0 * y_scale
		fy = page_h - margin_y - rep_h - 4.0 - ftr_h
		for frow in footer_rows:
			if frow.get("kind") == "reporter":
				lx, lw = span_x(0, 5)
				draw_cell(pdf_page, lx, fy, lw, rep_h, "A reporter", fontsize=7.5, fontname="hebi", fill=reporter_fill)
				draw_cell(pdf_page, col_x[6], fy, col_w[6], rep_h, _fmt_fr_num(frow.get("debit")), fontsize=7.5, fontname="hebo", align=fitz.TEXT_ALIGN_RIGHT, fill=reporter_fill)
				draw_cell(pdf_page, col_x[7], fy, col_w[7], rep_h, _fmt_fr_num(frow.get("credit")), fontsize=7.5, fontname="hebo", align=fitz.TEXT_ALIGN_RIGHT, fill=reporter_fill)
				draw_cell(pdf_page, col_x[8], fy, col_w[8], rep_h, _fmt_fr_num(frow.get("solde")), fontsize=7.5, fontname="hebo", align=fitz.TEXT_ALIGN_RIGHT, fill=reporter_fill)
			elif frow.get("kind") == "footer":
				fy2 = fy + rep_h + 4.0
				lx, lw = span_x(0, 4)
				draw_cell(pdf_page, lx, fy2, lw, ftr_h, f"Date de tirage {frow.get('generated_at') or ''}", fontsize=7.0, border=False)
				px, pw = span_x(7, 8)
				draw_cell(pdf_page, px, fy2, pw, ftr_h, f"Page {frow.get('page_num', 1)}/{frow.get('total_pages', 1)}", fontsize=7.2, fontname="hebo", align=fitz.TEXT_ALIGN_RIGHT, border=False)

	pdf_bytes = doc.tobytes(deflate=True)
	doc.close()

	period = payload.get("period") or {}
	f_dt = (period.get("from_date") or "").replace("/", "-")
	t_dt = (period.get("to_date") or "").replace("/", "-")
	label = (payload.get("context_label") or "Grand Livre").replace("/", "_")
	filename = f"Grand Livre {label} {f_dt} - {t_dt}.pdf".strip()
	return {
		"filename": filename,
		"content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
	}

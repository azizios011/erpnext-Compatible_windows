# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Pure, Frappe-free core logic for the Grand Livre (Ledger Data) island."""

from __future__ import annotations

from typing import Any

from erpnext.custom_modules.organization.account_interval import match_lower, match_upper

BALANCE_TOLERANCE = 0.0005

LEDGER_TYPES = (
	"General",
	"Auxiliaire Tous",
	"Auxiliaire Client",
	"Auxiliaire Fournisseur",
)

EXTRACT_TYPES = (
	"Tous les comptes",
	"Compte",
	"Intervalle des comptes",
	"Saisie libre",
	"Comptes non soldes",
)

LETTRAGE_FILTERS = ("Tous", "Lettre", "Partiel", "Non lettre")
PIECE_FILTERS = ("Tous", "Avec", "Sans")
PAGE_SIZES = (15, 25, 50, 100, 250)

ALL_COLUMNS = (
	"mvt",
	"journal",
	"account",
	"posting_date",
	"libelle",
	"tresorerie",
	"debit",
	"credit",
	"solde_progressif",
	"lettrage",
	"ref_doc",
	"source_name",
	"owner",
	"modified_by",
)

DEFAULT_VISIBLE_COLUMNS = (
	"mvt",
	"journal",
	"account",
	"posting_date",
	"libelle",
	"tresorerie",
	"debit",
	"credit",
	"lettrage",
	"ref_doc",
	"source_name",
)

SORT_COLUMN_SQL = {
	"posting_date": "ec.posting_date",
	"account": "coalesce(ca.account_number, ec.account)",
	"journal": "ec.journal",
	"mvt": "ec.mvt",
	"debit": "ec.debit",
	"credit": "ec.credit",
	"lettrage": "ec.lettrage",
	"ref_doc": "ec.ref_doc",
}


def round3(value: Any) -> float:
	try:
		return round(float(value or 0.0), 3)
	except (TypeError, ValueError):
		return 0.0


def match_extract_accounts(
	extract_type: str,
	coa_rows: list[dict[str, Any]],
	account: str = "",
	from_account: str = "",
	to_account: str = "",
	saisie_libre: str = "",
) -> list[str] | None:
	"""Resolve Chart of Account names matching Type Extrait.

	Returns None when no account restriction applies (Tous les comptes / Comptes non soldes).
	"""
	mode = (extract_type or "Tous les comptes").strip()
	if mode in ("Tous les comptes", "Comptes non soldes"):
		return None

	if mode == "Compte":
		target = (account or "").strip()
		if not target:
			return []
		target_clean = target.split(" · ")[0].split(" - ")[0].strip()
		matched: list[str] = []
		for acc in coa_rows:
			num = str(acc.get("account_number") or "")
			name = str(acc.get("name") or "")
			if (
				target in (name, num)
				or (num and target_clean == num)
				or (num and target.startswith(f"{num} ·"))
				or (num and target.startswith(f"{num} -"))
			):
				matched.append(name)
		return matched

	if mode == "Intervalle des comptes":
		from_raw = (from_account or "").strip()
		to_raw = (to_account or "").strip()
		if not from_raw and not to_raw:
			return []
		from_acc = from_raw.split(" - ")[0].split(" · ")[0].strip() if from_raw else ""
		to_acc = to_raw.split(" - ")[0].split(" · ")[0].strip() if to_raw else ""
		for acc in coa_rows:
			num = str(acc.get("account_number") or "")
			if acc.get("name") == from_raw and num:
				from_acc = num
			if acc.get("name") == to_raw and num:
				to_acc = num
		matched = []
		for acc in coa_rows:
			num = str(acc.get("account_number") or "")
			if not num:
				continue
			if from_acc and not match_lower(num, from_acc):
				continue
			if to_acc and not match_upper(num, to_acc):
				continue
			matched.append(str(acc.get("name") or ""))
		return matched

	if mode == "Saisie libre":
		raw = (saisie_libre or "").strip()
		if not raw:
			return []
		tokens = [t.strip() for t in raw.split(",") if t.strip()]
		if not tokens:
			return []
		matched = []
		for acc in coa_rows:
			num = str(acc.get("account_number") or "")
			if not num:
				continue
			hit = False
			for token in tokens:
				if "-" in token:
					parts = [p.strip() for p in token.split("-", 1)]
					lower, upper = parts[0], parts[1] if len(parts) > 1 else ""
					if (not lower or match_lower(num, lower)) and (not upper or match_upper(num, upper)):
						hit = True
						break
				else:
					if num == token or num.startswith(token):
						hit = True
						break
			if hit:
				matched.append(str(acc.get("name") or ""))
		return matched

	return None


def normalize_visible_columns(raw_columns: list[str] | None, can_see_audit: bool = False) -> list[str]:
	"""Keep valid columns in canonical order and guarantee at least one visible."""
	allowed = set(ALL_COLUMNS)
	if not can_see_audit:
		allowed -= {"owner", "modified_by"}
	chosen = [col for col in ALL_COLUMNS if col in allowed and col in set(raw_columns or [])]
	if chosen:
		return chosen
	return [col for col in DEFAULT_VISIBLE_COLUMNS if col in allowed]


def compute_totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
	total_debit = round3(sum(round3(r.get("debit")) for r in rows))
	total_credit = round3(sum(round3(r.get("credit")) for r in rows))
	solde = round3(total_debit - total_credit)
	return {
		"total_debit": total_debit,
		"total_credit": total_credit,
		"solde": solde,
		"balanced": abs(solde) <= BALANCE_TOLERANCE,
	}


def compute_totals_by_currency(rows: list[dict[str, Any]], default_currency: str = "TND") -> list[dict[str, Any]]:
	buckets: dict[str, dict[str, Any]] = {}
	for row in rows:
		code = str(row.get("devise") or default_currency).strip() or default_currency
		bucket = buckets.setdefault(
			code,
			{"devise": code, "total_debit": 0.0, "total_credit": 0.0, "solde": 0.0, "count": 0},
		)
		bucket["total_debit"] = round3(bucket["total_debit"] + round3(row.get("debit")))
		bucket["total_credit"] = round3(bucket["total_credit"] + round3(row.get("credit")))
		bucket["solde"] = round3(bucket["total_debit"] - bucket["total_credit"])
		bucket["count"] += 1
	return sorted(
		buckets.values(),
		key=lambda item: (0 if item["devise"] == default_currency else 1, item["devise"]),
	)


def apply_running_balance(rows: list[dict[str, Any]], starting_balance: float = 0.0) -> list[dict[str, Any]]:
	"""Attach `solde_progressif` sequentially starting from `starting_balance`."""
	running = round3(starting_balance)
	for row in rows:
		running = round3(running + round3(row.get("debit")) - round3(row.get("credit")))
		row["solde_progressif"] = running
	return rows


def row_lock_status(row: dict[str, Any], exercice_closed: bool = False) -> dict[str, Any]:
	"""Evaluate edit/inspect locks matching Axeane & entries.ledger_lock rules."""
	has_entry = bool(row.get("source_entry_doctype") and row.get("source_entry"))
	if not has_entry:
		return {
			"can_inspect": False,
			"can_modify": False,
			"lock_reason": "no_source_entry",
		}
	if exercice_closed:
		return {
			"can_inspect": True,
			"can_modify": False,
			"lock_reason": "closed_exercice",
		}
	if row.get("declaration_cloture"):
		return {
			"can_inspect": True,
			"can_modify": False,
			"lock_reason": "declaration_cloture",
		}
	if row.get("rapprochement_manuel"):
		return {
			"can_inspect": True,
			"can_modify": False,
			"lock_reason": "rapprochement_manuel",
		}
	if row.get("lettrage"):
		return {
			"can_inspect": True,
			"can_modify": False,
			"lock_reason": "lettrage",
		}
	return {
		"can_inspect": True,
		"can_modify": True,
		"lock_reason": "",
	}


SHEET_COL_WIDTHS = (10.5, 5.5, 15.0, 22.0, 4.5, 14.5, 12.5, 12.5, 13.5)
SHEET_COL_LETTERS = ("A", "B", "C", "D", "E", "F", "G", "H", "I")

ROW_H_COMPANY = 14.0
ROW_H_PERIOD = 16.0
ROW_H_PERIOD_WITH_EXTRACT = 24.0
ROW_H_HEADER_GAP = 8.0

ROW_H_ACC_TITLE = 17.0
ROW_H_ACC_COLS = 16.0
ROW_H_ENTRY_DEFAULT = 14.0
ROW_H_ACC_TOTAL = 26.0
ROW_H_ACC_GAP = 8.0

ROW_H_FOOTER_GAP = 4.0
ROW_H_REPORTER = 18.0
ROW_H_FOOTER = 14.0

PAGE_HEADER_HEIGHT = (4 * ROW_H_COMPANY) + ROW_H_PERIOD + ROW_H_HEADER_GAP
PAGE_FOOTER_HEIGHT = (2 * ROW_H_FOOTER_GAP) + ROW_H_REPORTER + ROW_H_FOOTER
ACC_HEADER_HEIGHT = ROW_H_ACC_TITLE + ROW_H_ACC_COLS
MAX_PAGE_HEIGHT_PT = 910.0


def _estimate_sheet_entry_height(entry: dict[str, Any]) -> float:
	libelle = str(entry.get("libelle") or "")
	ref = str(entry.get("ref") or "")
	lines = max(
		1,
		(len(libelle) + 35) // 36,
		(len(ref) + 15) // 16,
	)
	return ROW_H_ENTRY_DEFAULT if lines == 1 else (11.0 * lines + 2.0)


def build_grand_livre_sheet_pages(
	company_info: dict[str, str],
	period: dict[str, str],
	accounts: list[dict[str, Any]],
	generated_at: str = "",
	extract_label: str = "",
	sheet_page: int = 1,
	pages_per_view: int = 10,
) -> dict[str, Any]:
	"""Build paginated openpyxl-compatible Grand Livre sheet pages in pure Python."""
	page_header_height = PAGE_HEADER_HEIGHT + (
		ROW_H_PERIOD_WITH_EXTRACT - ROW_H_PERIOD if extract_label else 0.0
	)
	body_budget_pt = MAX_PAGE_HEIGHT_PT - page_header_height - PAGE_FOOTER_HEIGHT

	pages: list[dict[str, Any]] = []
	current_row = 1
	used_body_pt = 0.0
	cum_debit = 0.0
	cum_credit = 0.0
	cum_solde = 0.0
	total_entries = 0

	company_lines = [
		company_info.get("name", ""),
		company_info.get("address", ""),
		company_info.get("country", ""),
		company_info.get("tax_id", ""),
	]
	period_text = f"Du {period.get('from_date', '')} Au {period.get('to_date', '')}"
	if extract_label:
		period_text = f"{period_text}\n{extract_label}"

	def make_page_header_rows() -> list[dict[str, Any]]:
		nonlocal current_row
		out: list[dict[str, Any]] = []
		for offset, text in enumerate(company_lines):
			out.append(
				{
					"row_num": current_row,
					"kind": "company",
					"height": ROW_H_COMPANY,
					"company_text": text,
					"show_title": offset == 0,
				}
			)
			current_row += 1
		out.append(
			{
				"row_num": current_row,
				"kind": "period",
				"height": ROW_H_PERIOD_WITH_EXTRACT if extract_label else ROW_H_PERIOD,
				"text": period_text,
			}
		)
		current_row += 1
		out.append({"row_num": current_row, "kind": "gap", "height": ROW_H_HEADER_GAP})
		current_row += 1
		return out

	def make_account_header_rows(acc: dict[str, Any]) -> list[dict[str, Any]]:
		nonlocal current_row
		r1 = {
			"row_num": current_row,
			"kind": "acc_title",
			"height": ROW_H_ACC_TITLE,
			"account_label": f"{acc.get('code', '')} {acc.get('name', '')}".strip(),
		}
		current_row += 1
		r2 = {
			"row_num": current_row,
			"kind": "acc_cols",
			"height": ROW_H_ACC_COLS,
		}
		current_row += 1
		return [r1, r2]

	def make_page_footer_rows() -> list[dict[str, Any]]:
		nonlocal current_row
		r_gap1 = {"row_num": current_row, "kind": "gap", "height": ROW_H_FOOTER_GAP}
		current_row += 1
		r_rep = {
			"row_num": current_row,
			"kind": "reporter",
			"height": ROW_H_REPORTER,
			"debit": round3(cum_debit),
			"credit": round3(cum_credit),
			"solde": round3(cum_solde),
		}
		current_row += 1
		r_gap2 = {"row_num": current_row, "kind": "gap", "height": ROW_H_FOOTER_GAP}
		current_row += 1
		r_ftr = {
			"row_num": current_row,
			"kind": "footer",
			"height": ROW_H_FOOTER,
			"generated_at": generated_at,
			"page_num": 0,
			"total_pages": 0,
		}
		current_row += 1
		return [r_gap1, r_rep, r_gap2, r_ftr]

	current_page_rows: list[dict[str, Any]] = make_page_header_rows()

	def flush_and_start_page() -> None:
		nonlocal current_page_rows, used_body_pt
		current_page_rows.extend(make_page_footer_rows())
		pages.append({"page_num": len(pages) + 1, "rows": current_page_rows})
		current_page_rows = make_page_header_rows()
		used_body_pt = 0.0

	for acc in accounts:
		entries = acc.get("entries") or []
		acc_solde = round3(acc.get("opening_solde") or 0.0)
		acc_debit = 0.0
		acc_credit = 0.0

		first_row_h = _estimate_sheet_entry_height(entries[0]) if entries else ROW_H_ACC_TOTAL
		if used_body_pt + ACC_HEADER_HEIGHT + first_row_h > body_budget_pt:
			flush_and_start_page()

		current_page_rows.extend(make_account_header_rows(acc))
		used_body_pt += ACC_HEADER_HEIGHT

		for entry in entries:
			total_entries += 1
			row_h = _estimate_sheet_entry_height(entry)
			if used_body_pt + row_h > body_budget_pt:
				flush_and_start_page()
				current_page_rows.extend(make_account_header_rows(acc))
				used_body_pt += ACC_HEADER_HEIGHT

			debit = round3(entry.get("debit"))
			credit = round3(entry.get("credit"))
			acc_debit = round3(acc_debit + debit)
			acc_credit = round3(acc_credit + credit)
			acc_solde = round3(acc_solde + debit - credit)

			cum_debit = round3(cum_debit + debit)
			cum_credit = round3(cum_credit + credit)
			cum_solde = round3(cum_solde + debit - credit)

			current_page_rows.append(
				{
					"row_num": current_row,
					"kind": "entry",
					"height": row_h,
					"date": entry.get("date") or "",
					"mvt": entry.get("mvt") or "",
					"libelle": entry.get("libelle") or "",
					"jrn": entry.get("jrn") or "",
					"ref": entry.get("ref") or "",
					"debit": debit if debit != 0 else None,
					"credit": credit if credit != 0 else None,
					"solde": acc_solde,
					"source_entry_doctype": entry.get("source_entry_doctype") or "",
					"source_entry": entry.get("source_entry") or "",
				}
			)
			current_row += 1
			used_body_pt += row_h

		if used_body_pt + ROW_H_ACC_TOTAL > body_budget_pt:
			flush_and_start_page()
			current_page_rows.extend(make_account_header_rows(acc))
			used_body_pt += ACC_HEADER_HEIGHT

		current_page_rows.append(
			{
				"row_num": current_row,
				"kind": "acc_total",
				"height": ROW_H_ACC_TOTAL,
				"label": f"Total Compte : {acc.get('code', '')}\ndu {period.get('from_date', '')} Au {period.get('to_date', '')}",
				"debit": acc_debit if acc_debit != 0 else None,
				"credit": acc_credit if acc_credit != 0 else None,
				"solde": acc_solde,
			}
		)
		current_row += 1
		used_body_pt += ROW_H_ACC_TOTAL

		current_page_rows.append({"row_num": current_row, "kind": "gap", "height": ROW_H_ACC_GAP})
		current_row += 1
		used_body_pt += ROW_H_ACC_GAP

	current_page_rows.extend(make_page_footer_rows())
	pages.append({"page_num": len(pages) + 1, "rows": current_page_rows})

	total_pages = len(pages)
	for idx, p in enumerate(pages, start=1):
		for row in p["rows"]:
			if row.get("kind") == "footer":
				row["page_num"] = idx
				row["total_pages"] = total_pages

	per_view = max(int(pages_per_view or 10), 1)
	total_views = max((total_pages + per_view - 1) // per_view, 1)
	view_idx = max(1, min(int(sheet_page or 1), total_views))
	start_idx = (view_idx - 1) * per_view
	end_idx = min(start_idx + per_view, total_pages)

	return {
		"col_widths": list(SHEET_COL_WIDTHS),
		"col_letters": list(SHEET_COL_LETTERS),
		"pages": pages[start_idx:end_idx],
		"total_pages": total_pages,
		"sheet_page": view_idx,
		"total_sheet_views": total_views,
		"pages_per_view": per_view,
		"page_range_start": start_idx + 1,
		"page_range_end": end_idx,
		"total_accounts": len(accounts),
		"total_entries": total_entries,
		"totals": {
			"total_debit": round3(cum_debit),
			"total_credit": round3(cum_credit),
			"solde": round3(cum_solde),
			"balanced": abs(cum_solde) <= BALANCE_TOLERANCE,
		},
	}

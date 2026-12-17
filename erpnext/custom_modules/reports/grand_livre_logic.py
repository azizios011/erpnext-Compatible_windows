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

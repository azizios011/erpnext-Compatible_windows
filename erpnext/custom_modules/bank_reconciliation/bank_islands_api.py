# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Backend endpoints for the Bank Reconciliation Frappe UI Vue 3 islands:
- solde_initial_banque (list, detail, save via rapprochement_api.set_solde_initial, delete)
- bank_reconciliation_tool (core ERPNext Bank Reconciliation Tool wrapper — no core edits)
- bank_transaction_rule (core ERPNext Bank Transaction Rule CRUD + live evaluator)
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from erpnext.custom_modules.bank_reconciliation.bank_statement_logic import compute_statement, r3
from erpnext.custom_modules.bank_reconciliation.rapprochement_api import (
	BANK_JOURNAL_TYPE,
	LEDGER,
	_check_write,
	_context,
	set_solde_initial as _upsert_solde_initial,
)
from erpnext.custom_modules.organization.context import require_context
from erpnext.custom_modules.reports.report_common import MONTHS_FR


def _parse_json_arg(value: str | dict | list | None, default):
	if value is None or value == "":
		return default
	if isinstance(value, str):
		return json.loads(value)
	return value


def _month_end_date(month_name: str, context: dict[str, Any]):
	"""Map a French month name to the end date within the context Exercice."""
	ex_start = getdate(context["start_date"]) if context.get("start_date") else getdate(nowdate())
	ex_end = getdate(context["end_date"]) if context.get("end_date") else getdate(nowdate())
	if month_name not in MONTHS_FR:
		return ex_end
	month_idx = MONTHS_FR.index(month_name) + 1
	year = ex_start.year if month_idx >= ex_start.month else ex_end.year
	import calendar

	last_day = calendar.monthrange(year, month_idx)[1]
	candidate = getdate(f"{year:04d}-{month_idx:02d}-{last_day:02d}")
	if candidate < ex_start:
		return ex_start
	if candidate > ex_end:
		return ex_end
	return candidate


def _signed_initial(amount, sens: str | None) -> float:
	val = abs(r3(amount))
	return -val if (sens or "Debit") == "Credit" else val


def _bank_accounts_options() -> list[dict[str, str]]:
	rows = frappe.get_all(
		"Chart of Account",
		filters={"account_type": "Bank", "is_group": 0, "disabled": 0},
		fields=["name", "account_number", "account_name"],
		order_by="account_number asc",
	)
	return [
		{
			"value": r.name,
			"account_number": r.account_number or "",
			"account_name": r.account_name or "",
			"label": " · ".join(x for x in (r.account_number, r.account_name) if x) or r.name,
		}
		for r in rows
	]


def _ledger_rows_for_account(context: dict[str, Any], account: str) -> list[dict]:
	bank_journals = frappe.get_all("Journal", filters={"journal_type": BANK_JOURNAL_TYPE}, pluck="name")
	if not bank_journals:
		return []
	rows = frappe.get_all(
		LEDGER,
		filters=[
			["entreprise", "=", context["entreprise"]],
			["exercice", "=", context["exercice"]],
			["account", "=", account],
			["journal", "in", bank_journals],
		],
		fields=["name", "posting_date", "debit", "credit", "rapprochement_manuel", "date_rapprochement"],
		order_by="posting_date asc, creation asc",
	)
	for row in rows:
		row["posting_date"] = getdate(row.posting_date) if row.posting_date else None
		row["date_rapprochement"] = getdate(row.date_rapprochement) if row.date_rapprochement else None
	return rows


# ── Solde Initial Banque ─────────────────────────────────────────────────────


@frappe.whitelist()
def get_solde_initial_list(
	search: str | None = None,
	sens: str | None = None,
	mois: str | None = None,
) -> dict[str, Any]:
	"""Context-scoped list of Solde Initial Banque rows enriched with book balance."""
	_check_write()
	context = require_context()
	rows = frappe.get_all(
		"Solde Initial Banque",
		filters={"entreprise": context["entreprise"], "exercice": context["exercice"]},
		fields=["name", "entreprise", "exercice", "account", "solde_initial", "sens", "mois", "modified"],
		order_by="account asc",
	)
	account_opts = _bank_accounts_options()
	acc_map = {a["value"]: a for a in account_opts}

	q = (search or "").strip().lower()
	enriched = []
	total_signed_initial = 0.0
	total_book = 0.0
	total_gap = 0.0
	debit_count = 0
	credit_count = 0

	for row in rows:
		meta = acc_map.get(row.account) or {}
		label = meta.get("label") or row.account
		signed_init = _signed_initial(row.solde_initial, row.sens)
		as_of = _month_end_date(row.mois, context)
		ledger_rows = _ledger_rows_for_account(context, row.account)
		stmt = compute_statement(ledger_rows, as_of, solde_initial=signed_init)
		book_bal = stmt["solde_comptable"]
		releve_theo = stmt["solde_releve_theorique"]
		gap = r3(signed_init - book_bal)

		total_signed_initial += signed_init
		total_book += book_bal
		total_gap += gap
		if (row.sens or "Debit") == "Debit":
			debit_count += 1
		else:
			credit_count += 1

		item = {
			"name": row.name,
			"entreprise": row.entreprise,
			"exercice": row.exercice,
			"account": row.account,
			"account_number": meta.get("account_number", ""),
			"account_name": meta.get("account_name", ""),
			"account_label": label,
			"solde_initial": r3(row.solde_initial),
			"signed_initial": signed_init,
			"sens": row.sens or "Debit",
			"mois": row.mois,
			"book_balance": book_bal,
			"solde_releve_theorique": releve_theo,
			"ecart": gap,
			"count_non_rapprochees": stmt["count_non_rapprochees"],
			"count_rapprochees": stmt["count_rapprochees"],
			"as_of": str(as_of),
			"modified": str(row.modified) if row.modified else "",
		}
		if sens and sens != "ALL" and item["sens"] != sens:
			continue
		if mois and mois != "ALL" and item["mois"] != mois:
			continue
		if q and q not in f"{item['name']} {item['account']} {item['account_label']} {item['mois']}".lower():
			continue
		enriched.append(item)

	return {
		"rows": enriched,
		"total_count": len(rows),
		"kpis": {
			"count": len(rows),
			"debit_count": debit_count,
			"credit_count": credit_count,
			"total_initial": r3(total_signed_initial),
			"total_book": r3(total_book),
			"total_gap": r3(total_gap),
			"bank_accounts_count": len(account_opts),
		},
		"options": {
			"accounts": account_opts,
			"months": list(MONTHS_FR),
		},
		"context": {
			"entreprise": context["entreprise"],
			"exercice": context["exercice"],
			"start_date": str(context.get("start_date") or ""),
			"end_date": str(context.get("end_date") or ""),
		},
	}


@frappe.whitelist()
def get_solde_initial_book_balance(account: str, mois: str | None = None) -> dict[str, Any]:
	"""Return the live book balance (Grand Livre) and statement breakdown for one bank account."""
	_check_write()
	context = require_context()
	account = (account or "").strip()
	if not account:
		return {"book_balance": 0.0, "solde_releve_theorique": 0.0, "count_non_rapprochees": 0, "count_rapprochees": 0}
	as_of = _month_end_date(mois or "Decembre", context)
	stmt = compute_statement(_ledger_rows_for_account(context, account), as_of)
	stmt["as_of"] = str(as_of)
	return stmt


@frappe.whitelist(methods=["POST"])
def save_solde_initial(account: str, solde_initial, mois: str, sens: str) -> dict[str, Any]:
	"""Delegate directly to rapprochement_api.set_solde_initial (same gates & upsert logic)."""
	return _upsert_solde_initial(account=account, solde_initial=solde_initial, mois=mois, sens=sens)


@frappe.whitelist(methods=["POST"])
def delete_solde_initial(name: str) -> dict[str, Any]:
	"""Context-scoped delete of a Solde Initial Banque record."""
	_check_write()
	context = _context()
	name = (name or "").strip()
	if not name:
		frappe.throw(_("Document manquant."))
	owner = frappe.db.get_value(
		"Solde Initial Banque",
		name,
		["entreprise", "exercice"],
		as_dict=True,
	)
	if not owner:
		frappe.throw(_("Solde Initial Banque introuvable: {0}.").format(frappe.bold(name)))
	if owner.entreprise != context["entreprise"] or owner.exercice != context["exercice"]:
		frappe.throw(_("Ce solde initial n'appartient pas au contexte comptable actif."), frappe.PermissionError)
	frappe.delete_doc("Solde Initial Banque", name, ignore_permissions=True)
	return {"deleted": name}


# ── Bank Reconciliation Tool (core wrapper — zero core edits) ───────────────


@frappe.whitelist()
def get_brt_options() -> dict[str, Any]:
	"""Return Company and Bank Account options plus saved Bank Reconciliation Tool defaults."""
	_check_write()
	companies = frappe.get_all("Company", fields=["name", "default_currency"], order_by="name asc")
	bank_accounts = frappe.get_all(
		"Bank Account",
		filters={"is_company_account": 1},
		fields=["name", "account", "bank", "company", "account_type", "iban", "bank_account_no", "is_default"],
		order_by="is_default desc, name asc",
	)
	defaults = {}
	if frappe.db.exists("DocType", "Bank Reconciliation Tool"):
		try:
			doc = frappe.get_single("Bank Reconciliation Tool")
			defaults = {
				"company": doc.company or "",
				"bank_account": doc.bank_account or "",
				"from_date": str(doc.bank_statement_from_date) if doc.bank_statement_from_date else "",
				"to_date": str(doc.bank_statement_to_date) if doc.bank_statement_to_date else "",
				"closing_balance": flt(doc.bank_statement_closing_balance),
				"filter_by_reference_date": int(doc.filter_by_reference_date or 0),
				"from_reference_date": str(doc.from_reference_date) if doc.from_reference_date else "",
				"to_reference_date": str(doc.to_reference_date) if doc.to_reference_date else "",
			}
		except Exception:
			defaults = {}
	return {
		"companies": companies,
		"bank_accounts": bank_accounts,
		"defaults": defaults,
		"accounts": frappe.get_all(
			"Account",
			filters={"is_group": 0, "disabled": 0},
			fields=["name", "account_name", "company", "root_type", "account_type"],
			order_by="name asc",
			limit_page_length=500,
		),
	}


@frappe.whitelist()
def get_brt_data(
	company: str | None = None,
	bank_account: str | None = None,
	from_date: str | None = None,
	to_date: str | None = None,
	all_transactions: int | str = 1,
) -> dict[str, Any]:
	"""Read Bank Transactions and balances through core Bank Reconciliation Tool methods."""
	_check_write()
	if not bank_account:
		return {
			"transactions": [],
			"opening_balance": 0.0,
			"account_balance": 0.0,
			"currency": "TND",
		}
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		get_account_balance,
		get_account_opening_balance,
		get_bank_transactions,
	)

	ba = frappe.db.get_value("Bank Account", bank_account, ["company", "account", "bank"], as_dict=True)
	if not ba:
		frappe.throw(_("Bank Account introuvable: {0}").format(frappe.bold(bank_account)))
	company = company or ba.company
	currency = (
		frappe.db.get_value("Account", ba.account, "account_currency")
		or frappe.db.get_value("Company", company, "default_currency")
		or "TND"
	)

	txs = get_bank_transactions(
		bank_account=bank_account,
		from_date=from_date or None,
		to_date=to_date or None,
		all_transactions=bool(int(all_transactions or 0)),
	)
	for tx in txs:
		if tx.get("date"):
			tx["date"] = str(tx["date"])
		if tx.get("reference_date"):
			tx["reference_date"] = str(tx["reference_date"])

	opening = 0.0
	if from_date:
		try:
			opening = flt(get_account_opening_balance(bank_account, from_date))
		except Exception:
			opening = 0.0

	book_balance = 0.0
	if to_date and company:
		try:
			book_balance = flt(get_account_balance(bank_account, to_date, company))
		except Exception:
			book_balance = 0.0

	return {
		"transactions": txs,
		"opening_balance": opening,
		"account_balance": book_balance,
		"currency": currency,
		"gl_account": ba.account or "",
		"bank": ba.bank or "",
	}


# ── Bank Transaction Rule (core wrapper — zero core edits) ──────────────────


@frappe.whitelist()
def get_btr_list(
	search: str | None = None,
	company: str | None = None,
	transaction_type: str | None = None,
	classify_as: str | None = None,
) -> dict[str, Any]:
	"""List core Bank Transaction Rule docs with child conditions and account rows."""
	_check_write()
	names = frappe.get_all(
		"Bank Transaction Rule",
		fields=["name"],
		order_by="priority asc, modified desc",
		limit_page_length=0,
	)
	all_rules = []
	q = (search or "").strip().lower()
	filtered = []
	for row in names:
		doc = frappe.get_doc("Bank Transaction Rule", row.name)
		item = {
			"name": doc.name,
			"rule_name": doc.rule_name,
			"priority": int(doc.priority or 0),
			"company": doc.company or "",
			"transaction_type": doc.transaction_type or "Any",
			"min_amount": flt(doc.min_amount) if doc.min_amount else None,
			"max_amount": flt(doc.max_amount) if doc.max_amount else None,
			"rule_description": doc.rule_description or "",
			"classify_as": doc.classify_as or "Bank Entry",
			"account": doc.account or "",
			"party_type": doc.party_type or "",
			"party": doc.party or "",
			"bank_entry_type": doc.bank_entry_type or "Single Account",
			"description_rules": [
				{"check": c.check or "Contains", "value": c.value or ""}
				for c in (doc.description_rules or [])
			],
			"accounts": [
				{
					"account": a.account or "",
					"party_type": a.party_type or "",
					"party": a.party or "",
					"debit": a.debit or "",
					"credit": a.credit or "",
					"user_remark": a.user_remark or "",
				}
				for a in (doc.accounts or [])
			],
			"modified": str(doc.modified) if doc.modified else "",
		}
		all_rules.append(item)

		if company and company != "ALL" and item["company"] != company:
			continue
		if transaction_type and transaction_type != "ALL" and item["transaction_type"] != transaction_type:
			continue
		if classify_as and classify_as != "ALL" and item["classify_as"] != classify_as:
			continue
		kws = " ".join(c["value"] for c in item["description_rules"])
		if q and q not in f"{item['rule_name']} {item['rule_description']} {item['account']} {item['party']} {kws}".lower():
			continue
		filtered.append(item)

	companies = frappe.get_all("Company", pluck="name", order_by="name asc")
	accounts = frappe.get_all(
		"Account",
		filters={"is_group": 0, "disabled": 0},
		fields=["name", "account_name", "company", "root_type"],
		order_by="name asc",
		limit_page_length=500,
	)
	return {
		"rows": filtered,
		"total_count": len(all_rules),
		"kpis": {
			"total": len(all_rules),
			"bank_entry": sum(1 for r in all_rules if r["classify_as"] == "Bank Entry"),
			"payment_entry": sum(1 for r in all_rules if r["classify_as"] == "Payment Entry"),
			"transfer": sum(1 for r in all_rules if r["classify_as"] == "Transfer"),
		},
		"options": {
			"companies": companies,
			"accounts": accounts,
			"party_types": ["Customer", "Supplier", "Employee", "Shareholder"],
		},
	}


@frappe.whitelist(methods=["POST"])
def save_btr(doc: str | dict) -> dict[str, Any]:
	"""Create or update a core Bank Transaction Rule using Frappe validation."""
	_check_write()
	payload = _parse_json_arg(doc, {})
	if not isinstance(payload, dict):
		frappe.throw(_("Payload invalide."))

	orig_name = (payload.get("name") or "").strip()
	is_new = not orig_name or not frappe.db.exists("Bank Transaction Rule", orig_name)
	if is_new:
		target = frappe.new_doc("Bank Transaction Rule")
		target.rule_name = (payload.get("rule_name") or "").strip()
	else:
		target = frappe.get_doc("Bank Transaction Rule", orig_name)

	for field in (
		"priority",
		"company",
		"transaction_type",
		"min_amount",
		"max_amount",
		"rule_description",
		"classify_as",
		"account",
		"party_type",
		"party",
		"bank_entry_type",
	):
		if field in payload:
			val = payload[field]
			if field in ("min_amount", "max_amount"):
				val = flt(val) if val not in (None, "") else 0
			elif field == "priority":
				val = int(val or 0)
			setattr(target, field, val)

	if "description_rules" in payload:
		target.set("description_rules", [])
		for cond in payload.get("description_rules") or []:
			if (cond.get("value") or "").strip():
				target.append(
					"description_rules",
					{"check": cond.get("check") or "Contains", "value": cond.get("value").strip()},
				)

	if "accounts" in payload:
		target.set("accounts", [])
		for acc in payload.get("accounts") or []:
			if (acc.get("account") or "").strip():
				target.append(
					"accounts",
					{
						"account": acc.get("account"),
						"party_type": acc.get("party_type") or "",
						"party": acc.get("party") or "",
						"debit": acc.get("debit") or "",
						"credit": acc.get("credit") or "",
						"user_remark": acc.get("user_remark") or "",
					},
				)

	target.save()
	return {"name": target.name, "rule_name": target.rule_name}


@frappe.whitelist(methods=["POST"])
def delete_btr(name: str) -> dict[str, Any]:
	"""Delete a core Bank Transaction Rule (respecting permissions)."""
	_check_write()
	name = (name or "").strip()
	if not name or not frappe.db.exists("Bank Transaction Rule", name):
		frappe.throw(_("Règle introuvable."))
	frappe.delete_doc("Bank Transaction Rule", name)
	return {"deleted": name}


@frappe.whitelist()
def test_btr(description: str, amount, company: str, transaction_type: str | None = None) -> dict[str, Any]:
	"""Evaluate core Bank Transaction Rules in priority order against a simulated line."""
	_check_write()
	amt = flt(amount)
	tx_type = transaction_type or ("Withdrawal" if amt < 0 else "Deposit")
	abs_amt = abs(amt)
	fake_tx = frappe._dict(
		{
			"company": company or "",
			"description": description or "",
			"withdrawal": abs_amt if tx_type == "Withdrawal" else 0.0,
			"deposit": abs_amt if tx_type == "Deposit" else 0.0,
		}
	)
	names = frappe.get_all(
		"Bank Transaction Rule",
		filters={"company": company} if company else {},
		pluck="name",
		order_by="priority asc, modified desc",
		limit_page_length=0,
	)
	for name in names:
		rule = frappe.get_doc("Bank Transaction Rule", name)
		try:
			if rule.evaluate_rule(fake_tx):
				matched_cond = None
				desc_low = (description or "").lower()
				for c in rule.description_rules or []:
					val = (c.value or "").lower()
					if c.check == "Contains" and val in desc_low:
						matched_cond = {"check": c.check, "value": c.value}
						break
					if c.check == "Starts With" and desc_low.startswith(val):
						matched_cond = {"check": c.check, "value": c.value}
						break
					if c.check == "Ends With" and desc_low.endswith(val):
						matched_cond = {"check": c.check, "value": c.value}
						break
					if c.check == "Regex":
						import re

						if re.search(val, desc_low):
							matched_cond = {"check": c.check, "value": c.value}
							break
				return {
					"matched": True,
					"rule": {
						"name": rule.name,
						"rule_name": rule.rule_name,
						"priority": int(rule.priority or 0),
						"classify_as": rule.classify_as,
						"account": rule.account or "",
						"party_type": rule.party_type or "",
						"party": rule.party or "",
						"bank_entry_type": rule.bank_entry_type or "Single Account",
					},
					"condition": matched_cond,
					"amount": abs_amt,
					"direction": tx_type,
				}
		except Exception:
			continue
	return {"matched": False, "rule": None, "condition": None, "amount": abs_amt, "direction": tx_type}

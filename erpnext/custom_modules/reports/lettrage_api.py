# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Lettrage API — the whitelisted endpoints behind the "Lettrage" Script
Report (report/lettrage; formerly the lettrage Page + Single doctype, which
shared the /app/lettrage slug with the report route and resolved to an
empty form).

Everything is scoped to the dock context's Entreprise and Exercice: every
query and every write carries the context conditions, and every entry
point calls require_context(). Ledger rows are only ever touched with
frappe.db.set_value after the lettrage role check — the ledger itself
stays read-only for users.
"""

import json
from typing import Any

import frappe
from frappe.utils import cint
from frappe import _
from frappe.utils import cint, flt, nowdate

from erpnext.custom_modules.organization.context import require_context
from erpnext.custom_modules.entries.ledger_lock import (
	assert_rows_not_declaration_locked,
	locked_row_names,
)
from erpnext.custom_modules.reports.lettrage_rules import run_rules
from erpnext.custom_modules.reports.report_common import check_ledger_read_permission

LEDGER = "Ecriture Comptable"
TOLERANCE = 0.001
SUGGEST_LIMIT = 50

# Tunisian PCG (plan comptable) prefixes per lettrage category. No PCT seed
# data ships in the organization module, so the standard prefixes stand.
CATEGORY_PREFIXES = {
	"Clients": "41",
	"Fournisseurs": "40",
	"Salaries": "42",
	"Debiteurs-Crediteurs": "46",
}
CATEGORIES = ("Tous",) + tuple(CATEGORY_PREFIXES) + ("Autres",)

TREASURY_ACCOUNT_TYPES = ("Bank", "Cash")

# the accountant role set the old Lettrage single doctype granted write to —
# kept as the write gate now that the doctype is gone (the ledger itself is
# read-only for Accounts User / Accounts Manager: they letter the ledger
# through this API only)
LETTRAGE_ROLES = ("Accounts User", "Accounts Manager", "System Manager")


# ── permissions and context scope ────────────────────────────────────────────


def _check_read() -> None:
	check_ledger_read_permission()


def _check_write() -> None:
	if frappe.session.user == "Administrator":
		return
	if not set(LETTRAGE_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("Not permitted to letter the ledger"), frappe.PermissionError)


def _context() -> dict[str, Any]:
	"""The strict write context every query and write of this tool obeys."""
	return require_context()


def _scope_filters(context: dict[str, Any]) -> list[list]:
	"""entreprise/exercice conditions for frappe.get_all on the ledger."""
	return [
		["entreprise", "=", context["entreprise"]],
		["exercice", "=", context["exercice"]],
	]


# ── accounts panel ───────────────────────────────────────────────────────────


@frappe.whitelist()
def get_accounts(category: str = "Tous", search: str = "", hide_settled: int = 1, sort_by: str = "numero") -> dict:
	"""Left panel: one card per account with its balance and the number of
	non-lettered lines, plus the panel totals."""
	_check_read()
	context = _context()
	rows = frappe.get_all(
		LEDGER,
		fields=["account", "debit", "credit", "lettrage_status"],
		filters=_scope_filters(context),
	)
	by_account: dict[str, Any] = {}
	for row in rows:
		agg = by_account.setdefault(
			row.account, {"total_debit": 0.0, "total_credit": 0.0, "a_lettrer": 0}
		)
		agg["total_debit"] += flt(row.debit)
		agg["total_credit"] += flt(row.credit)
		if row.lettrage_status == "Non lettre":
			agg["a_lettrer"] += 1

	accounts = []
	for account in frappe.get_all(
		"Chart of Account",
		filters={"is_group": 0, "disabled": 0},
		fields=["name", "account_number", "account_name", "account_type"],
		order_by="account_number asc",
	):
		if category == "Autres":
			if not _in_category(account.account_number, "Autres"):
				continue
		elif category != "Tous" and not _in_category(account.account_number, category):
			continue
		if search and search.lower() not in (
			f"{account.account_number or ''} {account.account_name or ''}".lower()
		):
			continue

		agg = by_account.get(account.name)
		a_lettrer = int(agg["a_lettrer"]) if agg else 0
		solde = flt(agg["total_debit"] - agg["total_credit"], 3) if agg else 0.0
		accounts.append(
			{
				"account": account.name,
				"number": account.account_number or "",
				"name": account.account_name or account.name,
				"solde": solde,
				"side": "D" if solde >= 0 else "C",
				"a_lettrer": a_lettrer,
				"type": account.account_type or "",
			}
		)

	hidden = 0
	if hide_settled:
		before = len(accounts)
		accounts = [a for a in accounts if a["a_lettrer"] > 0]
		hidden = before - len(accounts)

	if sort_by == "montant":
		accounts.sort(key=lambda a: abs(a["solde"]), reverse=True)
	elif sort_by == "libelle":
		accounts.sort(key=lambda a: a["name"].lower())
	else:
		accounts.sort(key=lambda a: a["number"] or a["name"])

	return {
		"accounts": accounts,
		"totals": {
			"account_count": len(accounts),
			"hidden_settled": hidden,
			"total_a_lettrer": sum(a["a_lettrer"] for a in accounts),
		},
	}


def _in_category(account_number: str | None, category: str) -> bool:
	"""Category membership by PCG prefix; 'Autres' is the complement."""
	number = (account_number or "").strip()
	if category == "Autres":
		return bool(number) and not any(
			number.startswith(prefix) for prefix in CATEGORY_PREFIXES.values()
		)
	prefix = CATEGORY_PREFIXES.get(category)
	return bool(prefix) and number.startswith(prefix)


# ── letter / unletter ────────────────────────────────────────────────────────


@frappe.whitelist()
def letter_lines(account: str, names: str, allow_partial: int = 0) -> dict:
	"""Letter the selected lines together: balanced → Lettre, otherwise
	Partiel when allowed (the ecart is returned in the error otherwise).
	Selections touching a partial group pull the whole group in and reuse
	its group and letter code."""
	_check_write()
	context = _context()
	selected = json.loads(names or "[]")
	if len(selected) < 2:
		frappe.throw(_("Select at least two lines to letter."))

	lines = _fetch_lines(selected, context)
	if not lines:
		frappe.throw(_("No ledger lines found for the selection."))
	if len(lines) < len(set(selected)):
		# names outside the context's Entreprise/Exercice vanish on purpose
		frappe.throw(_("Certaines lignes n'appartiennent pas au contexte comptable."))

	accounts = {line.account for line in lines}
	if len(accounts) > 1:
		frappe.throw(_("All lettered lines must belong to the same account."))
	if account and accounts != {account}:
		frappe.throw(_("The lines belong to another account."))

	# a partial group joins whole: its rows and its letter code are reused
	group_name = None
	partial_groups = {
		line.lettrage_groupe
		for line in lines
		if line.lettrage_status == "Partiel" and line.lettrage_groupe
	}
	if len(partial_groups) > 1:
		frappe.throw(_("The selection spans several partial groups; letter them separately."))
	if partial_groups:
		group_name = partial_groups.pop()
		group_rows = frappe.get_all(
			LEDGER, filters=_scope_filters(context) + [("lettrage_groupe", "=", group_name)], pluck="name"
		)
		lines = _fetch_lines(sorted(set([line.name for line in lines]) | set(group_rows)), context)

	any_pointe = any(line.pointe for line in lines)
	if any_pointe:
		frappe.throw(_("Ecriture pointee: departager d'abord."))

	total_debit = flt(sum(flt(line.debit) for line in lines), 3)
	total_credit = flt(sum(flt(line.credit) for line in lines), 3)
	ecart = flt(total_debit - total_credit, 3)

	if abs(ecart) <= TOLERANCE:
		status = "Lettre"
	elif int(allow_partial or 0):
		status = "Partiel"
	else:
		frappe.throw(
			_("Ecart de {0}: lettrage non equilibre (autorisez le lettrage partiel pour continuer).").format(
				f"{ecart:,.3f}"
			)
		)

	today = nowdate()
	if group_name:
		code = frappe.db.get_value("Lettrage Groupe", group_name, "code")
		frappe.db.set_value(
			"Lettrage Groupe",
			group_name,
			{
				"status": status,
				"total_debit": total_debit,
				"total_credit": total_credit,
				"ecart": ecart,
				"line_count": len(lines),
			},
		)
	else:
		code = _next_code(context["entreprise"], next(iter(accounts)))
		group = frappe.get_doc(
			{
				"doctype": "Lettrage Groupe",
				"entreprise": context["entreprise"],
				"exercice": context["exercice"],
				"account": next(iter(accounts)),
				"code": code,
				"date": today,
				"user": frappe.session.user,
				"status": status,
				"mode": "Manuel",
				"rule": "",
				"total_debit": total_debit,
				"total_credit": total_credit,
				"ecart": ecart,
				"line_count": len(lines),
			}
		)
		group.insert(ignore_permissions=True)
		group_name = group.name

	assert_rows_not_declaration_locked([line.name for line in lines], action="letttrer")
	for line in lines:
		frappe.db.set_value(
			LEDGER,
			line.name,
			{
				"lettrage": code,
				"lettrage_status": status,
				"lettrage_date": today,
				"lettrage_groupe": group_name,
			},
			update_modified=False,
		)

	return {
		"group": group_name,
		"code": code,
		"status": status,
		"ecart": ecart,
		"count": len(lines),
	}


@frappe.whitelist()
def unletter(names: str) -> dict:
	"""Clear the letter on the selected lines and mark their groups Delettre
	(groups stay for audit)."""
	_check_write()
	context = _context()
	selected = json.loads(names or "[]")
	if not selected:
		frappe.throw(_("No lines selected."))
	lines = _fetch_lines(selected, context)
	if len(lines) < len(set(selected)):
		frappe.throw(_("Certaines lignes n'appartiennent pas au contexte comptable."))

	assert_rows_not_declaration_locked([line.name for line in lines], action="delettrer")
	today = nowdate()
	groups = {line.lettrage_groupe for line in lines if line.lettrage_groupe}
	for line in lines:
		frappe.db.set_value(
			LEDGER,
			line.name,
			{"lettrage": "", "lettrage_status": "Non lettre", "lettrage_date": None, "lettrage_groupe": None},
			update_modified=False,
		)
	for group in groups:
		frappe.db.set_value("Lettrage Groupe", group, {"status": "Delettre"}, update_modified=False)

	return {"cleared": len(lines), "groups": sorted(groups)}


@frappe.whitelist()
def suggest(account: str) -> dict:
	"""Candidate sets that would balance — rules only, nothing is written."""
	_check_read()
	context = _context()
	lines = _account_lines(context, account)
	candidates = run_rules(lines, ["R1", "R2"])
	out = []
	for candidate in candidates[:SUGGEST_LIMIT]:
		out.append(
			{
				"rule": candidate["rule"],
				"key": candidate["key"],
				"names": [line["name"] for line in candidate["lines"]],
				"count": len(candidate["lines"]),
				"total_debit": candidate["total_debit"],
				"total_credit": candidate["total_credit"],
				"preview": [
					{"mvt": line["mvt"], "ref_doc": line["ref_doc"], "debit": line["debit"], "credit": line["credit"]}
					for line in candidate["lines"][:6]
				],
			}
		)
	return {"candidates": out, "total_candidates": len(candidates)}


# ── pointage ─────────────────────────────────────────────────────────────────


@frappe.whitelist()
def toggle_pointe(names: str, value: int) -> dict:
	"""Pointage is a treasury-only flag (Bank/Cash accounts)."""
	_check_write()
	context = _context()
	selected = json.loads(names or "[]")
	if not selected:
		frappe.throw(_("No lines selected."))
	lines = _fetch_lines(selected, context)
	if len(lines) < len(set(selected)):
		frappe.throw(_("Certaines lignes n'appartiennent pas au contexte comptable."))

	value = 1 if int(value or 0) else 0
	account_types = {
		row.name: row.account_type
		for row in frappe.get_all(
			"Chart of Account",
			filters={"name": ("in", {line.account for line in lines})},
			fields=["name", "account_type"],
		)
	}
	non_treasury = [
		line.name
		for line in lines
		if account_types.get(line.account) not in TREASURY_ACCOUNT_TYPES
	]
	if non_treasury:
		frappe.throw(
			_("Le pointage est reserve aux comptes de tresorerie ({0}).").format(
				", ".join(non_treasury[:3])
			)
		)

	assert_rows_not_declaration_locked([line.name for line in lines], action="pointer")
	today = nowdate() if value else None
	for line in lines:
		frappe.db.set_value(
			LEDGER, line.name, {"pointe": value, "pointe_date": today}, update_modified=False
		)
	return {"pointed": len(lines), "value": value}


# ── automatic lettrage ───────────────────────────────────────────────────────


@frappe.whitelist()
def run_auto_lettrage(category: str = "Tous", account: str = "ALL", rules: str = '["R1", "R2"]') -> dict:
	"""Background pass: per account in scope, apply the rules and letter the
	balanced sets (groups mode Automatique). Progress is published realtime."""
	_check_write()
	context = _context()
	user = frappe.session.user
	frappe.enqueue(
		method="erpnext.custom_modules.reports.lettrage_api._auto_lettrage_job",
		queue="long",
		is_async=True,
		enqueue_after_commit=True,
		entreprise=context["entreprise"],
		exercice=context["exercice"],
		category=category,
		account=account,
		rules=json.loads(rules or '["R1", "R2"]'),
		user=user,
	)
	return {"started": 1}


def _auto_lettrage_job(entreprise: str, exercice: str, category: str, account: str, rules: list[str], user: str) -> None:
	frappe.set_user(user)
	context = _job_context(entreprise, exercice)
	scope = _scope_accounts(context, category, account)
	groups_created = 0
	lines_lettered = 0
	skipped = 0
	total = len(scope) if scope else 0

	for i, acct in enumerate(scope or [], start=1):
		lines = _account_lines(context, acct)
		candidates = run_rules(lines, rules)
		for candidate in candidates:
			code = _next_code(entreprise, acct)
			group = frappe.get_doc(
				{
					"doctype": "Lettrage Groupe",
					"entreprise": entreprise,
					"exercice": exercice,
					"account": acct,
					"code": code,
					"date": nowdate(),
					"user": user,
					"status": "Lettre",
					"mode": "Automatique",
					"rule": candidate["rule"],
					"total_debit": candidate["total_debit"],
					"total_credit": candidate["total_credit"],
					"ecart": flt(candidate["total_debit"] - candidate["total_credit"], 3),
					"line_count": len(candidate["lines"]),
				}
			)
			if locked_row_names([line["name"] for line in candidate["lines"]]):
				skipped += len(candidate["lines"])
				continue
			group.insert(ignore_permissions=True)
			groups_created += 1
			for line in candidate["lines"]:
				frappe.db.set_value(
					LEDGER,
					line["name"],
					{
						"lettrage": code,
						"lettrage_status": "Lettre",
						"lettrage_date": nowdate(),
						"lettrage_groupe": group.name,
					},
					update_modified=False,
				)
			lines_lettered += len(candidate["lines"])
		skipped += len(lines) - sum(
			len(c["lines"]) for c in candidates
		)
		frappe.publish_realtime(
			"lettrage_progress",
			{
				"phase": "run",
				"progress": round(i / total * 100) if total else 100,
				"current": i,
				"total": total,
				"groups": groups_created,
				"lines": lines_lettered,
			},
			user=user,
		)

	frappe.publish_realtime(
		"lettrage_progress",
		{
			"phase": "done",
			"progress": 100,
			"groups": groups_created,
			"lines": lines_lettered,
			"skipped": skipped,
		},
		user=user,
	)


@frappe.whitelist()
def run_auto_delettrage(category: str = "Tous", account: str = "ALL") -> dict:
	"""Background pass: undo every Automatique group in scope."""
	_check_write()
	context = _context()
	user = frappe.session.user
	frappe.enqueue(
		method="erpnext.custom_modules.reports.lettrage_api._auto_delettrage_job",
		queue="long",
		is_async=True,
		enqueue_after_commit=True,
		entreprise=context["entreprise"],
		exercice=context["exercice"],
		category=category,
		account=account,
		user=user,
	)
	return {"started": 1}


def _auto_delettrage_job(entreprise: str, exercice: str, category: str, account: str, user: str) -> None:
	frappe.set_user(user)
	context = _job_context(entreprise, exercice)
	scope = _scope_accounts(context, category, account)
	filters: list[list] = _scope_filters(context) + [
		["mode", "=", "Automatique"],
		["status", "!=", "Delettre"],
	]
	if account and account != "ALL":
		filters.append(["account", "=", account])
	elif scope is not None:
		filters.append(["account", "in", scope])
	groups = frappe.get_all("Lettrage Groupe", filters=filters, pluck="name")
	total = len(groups)
	cleared = 0

	for i, group in enumerate(groups, start=1):
		rows = frappe.get_all(LEDGER, filters={"lettrage_groupe": group}, pluck="name")
		locked = {row["name"] for row in locked_row_names(rows)}
		rows = [name for name in rows if name not in locked]
		for name in rows:
			frappe.db.set_value(
				LEDGER,
				name,
				{"lettrage": "", "lettrage_status": "Non lettre", "lettrage_date": None, "lettrage_groupe": None},
				update_modified=False,
			)
		frappe.db.set_value("Lettrage Groupe", group, {"status": "Delettre"}, update_modified=False)
		cleared += len(rows)
		frappe.publish_realtime(
			"lettrage_progress",
			{"phase": "run", "progress": round(i / total * 100) if total else 100, "current": i, "total": total, "lines": cleared},
			user=user,
		)

	frappe.publish_realtime(
		"lettrage_progress", {"phase": "done", "progress": 100, "groups": total, "lines": cleared, "skipped": 0}, user=user
	)


# ── shared helpers ───────────────────────────────────────────────────────────


def _job_context(entreprise: str, exercice: str) -> dict[str, Any]:
	"""The context the background job was enqueued with. The user defaults
	are already set for the enqueuing user (frappe.set_user restored them);
	read them back so every query inside the job carries the same scope."""
	return {
		"entreprise": entreprise,
		"exercice": exercice,
	}


def _fetch_lines(names: list[str], context: dict[str, Any]) -> list[frappe._dict]:
	return frappe.get_all(
		LEDGER,
		filters=_scope_filters(context) + [("name", ("in", names))],
		fields=[
			"name",
			"entreprise",
			"exercice",
			"account",
			"posting_date",
			"mvt",
			"ref_doc",
			"libelle",
			"debit",
			"credit",
			"lettrage",
			"lettrage_status",
			"lettrage_groupe",
			"pointe",
		],
		order_by="posting_date asc, creation asc",
	)


def _account_lines(context: dict[str, Any], account: str) -> list[dict]:
	"""Non-lettered lines of one account, oldest first (rule input)."""
	return frappe.get_all(
		LEDGER,
		filters=_scope_filters(context)
		+ [
			["account", "=", account],
			["lettrage_status", "=", "Non lettre"],
		],
		fields=["name", "posting_date", "ref_doc", "libelle", "debit", "credit", "lettrage_status"],
		order_by="posting_date asc, creation asc",
	)


def _scope_accounts(context: dict[str, Any], category: str, account: str) -> list[str] | None:
	"""Accounts the automatic passes cover: one account, the category, or
	everything (None = all accounts with ledger rows in the context)."""
	if account and account != "ALL":
		return [account]
	if category and category not in ("Tous", "Autres"):
		prefix = CATEGORY_PREFIXES.get(category)
		return frappe.get_all("Chart of Account", filters={"account_number": ("like", f"{prefix}%")}, pluck="name")
	rows = frappe.get_all(
		LEDGER, filters=_scope_filters(context), fields=["distinct account as account"]
	)
	return [row.account for row in rows]


def _next_code(entreprise: str, account: str) -> str:
	"""The next letter code for one (entreprise, account): A..Z then AA..ZZ.

	Serialized by a parameterized SELECT ... FOR UPDATE on the account's
	latest group row; a MySQL named lock covers the empty-table case where
	no row exists to lock yet."""
	existing = frappe.db.sql(
		"""select code
			from `tabLettrage Groupe`
			where entreprise = %(entreprise)s and account = %(account)s
			order by creation desc, code desc
			limit 1
			for update""",
		{"entreprise": entreprise, "account": account},
		pluck="code",
	)
	if not existing:
		lock_key = f"lettrage_{entreprise}_{account}"
		frappe.db.sql("select get_lock(%(key)s, 10) as locked", {"key": lock_key})
		try:
			existing = frappe.db.sql(
				"""select code
					from `tabLettrage Groupe`
					where entreprise = %(entreprise)s and account = %(account)s
					order by creation desc, code desc
					limit 1""",
				{"entreprise": entreprise, "account": account},
				pluck="code",
			)
		finally:
			frappe.db.sql("select release_lock(%(key)s)", {"key": lock_key})

	code = _increment_code(existing[0] if existing else None)
	if not code:
		frappe.throw(_("Plus de codes de lettrage disponibles pour {0} - {1}.").format(entreprise, account))
	return code


def peek_next_code(entreprise: str, account: str) -> str:
	"""The code the next group of this account would take — read-only peek
	for the report's "Prochaine lettre" card (no lock, nothing written)."""
	existing = frappe.get_all(
		"Lettrage Groupe",
		filters={"entreprise": entreprise, "account": account},
		fields=["code"],
		order_by="creation desc, code desc",
		limit=1,
	)
	return _increment_code(existing[0].code if existing else None) or ""


def _increment_code(current: str | None) -> str | None:
	"""A..Z then AA..ZZ: base-26 increment of the letter code."""
	if not current:
		return "A"
	index = 0
	for char in current.upper():
		if not "A" <= char <= "Z":
			return None
		index = index * 26 + (ord(char) - ord("A") + 1)
	index += 1
	letters = ""
	while index > 0:
		index, remainder = divmod(index - 1, 26)
		letters = chr(ord("A") + remainder) + letters
	if len(letters) > 2:
		return None
	return letters


@frappe.whitelist()
def get_lettrage_data(filters: str | dict | None = None) -> dict:
	"""Island data endpoint: delegates line query, running solde, stats, and
	pagination to report/lettrage/lettrage.py while adding total_debit/total_credit
	and journal filter options."""
	import json
	from erpnext.custom_modules.reports.report.lettrage.lettrage import (
		_get_line_rows,
		_paginate,
	)

	_check_read()
	context = _context()
	if isinstance(filters, str):
		parsed = json.loads(filters) if filters.strip() else {}
	else:
		parsed = dict(filters or {})

	account = (parsed.get("account") or "").strip()
	journals = [
		{"value": j.name, "label": f"{j.name} — {j.journal_name}" if j.get("journal_name") else j.name}
		for j in frappe.get_all("Journal", fields=["name", "journal_name"], order_by="name asc")
	]

	if not account:
		return {
			"rows": [],
			"total_count": 0,
			"page": 1,
			"pages": 1,
			"page_size": cint(parsed.get("page_size")) or 25,
			"totals": {"total_debit": 0.0, "total_credit": 0.0, "solde": 0.0},
			"stats": {"solde": 0.0, "non_lettre": 0, "lignes_a_lettrer": 0},
			"next_code": "",
			"account_type": "",
			"journals": journals,
		}

	all_rows, stats = _get_line_rows(parsed, context, account)
	acct_type = frappe.db.get_value("Chart of Account", account, "account_type") or ""
	tot_debit = flt(sum(flt(r.get("debit")) for r in all_rows), 3)
	tot_credit = flt(sum(flt(r.get("credit")) for r in all_rows), 3)

	page_size = cint(parsed.get("page_size")) or 25
	page_size = min(max(page_size, 1), 250)
	req_page = max(cint(parsed.get("page")), 1)
	total_count = len(all_rows)
	pages = max((total_count + page_size - 1) // page_size, 1)
	cur_page = min(req_page, pages)

	page_rows, _msg = _paginate(all_rows, {"page": cur_page, "page_size": page_size})
	for r in page_rows:
		r["account_type"] = acct_type
		r["posting_date_iso"] = str(r.get("posting_date") or "")

	return {
		"rows": page_rows,
		"total_count": total_count,
		"page": cur_page,
		"pages": pages,
		"page_size": page_size,
		"totals": {
			"total_debit": tot_debit,
			"total_credit": tot_credit,
			"solde": flt(tot_debit - tot_credit, 3),
		},
		"stats": stats,
		"next_code": peek_next_code(context["entreprise"], account),
		"account_type": acct_type,
		"journals": journals,
	}

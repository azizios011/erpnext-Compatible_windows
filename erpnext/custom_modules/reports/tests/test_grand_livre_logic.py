# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Frappe-free unit tests for grand_livre_logic.py. Run from app root:

	python3 erpnext/custom_modules/reports/tests/test_grand_livre_logic.py -v
"""

import pathlib
import sys
import types
import unittest

if "frappe" not in sys.modules:
	try:
		import frappe  # noqa: F401
	except ImportError:
		_repo_root = str(pathlib.Path(__file__).resolve().parents[4])
		if _repo_root not in sys.path:
			sys.path.insert(0, _repo_root)
		_frappe = types.ModuleType("frappe")
		_frappe._ = lambda value, *a, **kw: value
		_utils = types.ModuleType("frappe.utils")
		_utils.cstr = lambda value: str(value) if value is not None else ""
		_frappe.utils = _utils
		sys.modules["frappe"] = _frappe
		sys.modules["frappe.utils"] = _utils

_repo_root = str(pathlib.Path(__file__).resolve().parents[4])
if _repo_root not in sys.path:
	sys.path.insert(0, _repo_root)

from erpnext.custom_modules.reports.grand_livre_logic import (
	DEFAULT_VISIBLE_COLUMNS,
	apply_running_balance,
	compute_totals,
	compute_totals_by_currency,
	match_extract_accounts,
	normalize_visible_columns,
	build_grand_livre_sheet_pages,
	row_lock_status,
)


class TestGrandLivreLogic(unittest.TestCase):
	COA = [
		{"name": "411000 - Client A", "account_number": "411000"},
		{"name": "411001 - Client B", "account_number": "411001"},
		{"name": "434204 - RS/CLTS", "account_number": "434204"},
		{"name": "607000 - Achats", "account_number": "607000"},
	]

	def test_extract_tous_returns_none(self):
		self.assertIsNone(match_extract_accounts("Tous les comptes", self.COA))
		self.assertIsNone(match_extract_accounts("Comptes non soldes", self.COA))

	def test_extract_single_compte(self):
		self.assertEqual(
			match_extract_accounts("Compte", self.COA, account="434204 · RS/CLTS"),
			["434204 - RS/CLTS"],
		)
		self.assertEqual(match_extract_accounts("Compte", self.COA, account=""), [])

	def test_extract_intervalle(self):
		self.assertEqual(
			match_extract_accounts("Intervalle des comptes", self.COA, from_account="411", to_account="434"),
			["411000 - Client A", "411001 - Client B", "434204 - RS/CLTS"],
		)

	def test_extract_saisie_libre(self):
		self.assertEqual(
			match_extract_accounts("Saisie libre", self.COA, saisie_libre="411000, 607"),
			["411000 - Client A", "607000 - Achats"],
		)
		self.assertEqual(
			match_extract_accounts("Saisie libre", self.COA, saisie_libre="411-434"),
			["411000 - Client A", "411001 - Client B", "434204 - RS/CLTS"],
		)

	def test_running_balance(self):
		rows = [
			{"debit": 100.0, "credit": 0.0},
			{"debit": 0.0, "credit": 35.125},
			{"debit": 10.0, "credit": 0.0},
		]
		apply_running_balance(rows, starting_balance=50.0)
		self.assertEqual([r["solde_progressif"] for r in rows], [150.0, 114.875, 124.875])

	def test_totals_and_currency(self):
		rows = [
			{"debit": 12.461, "credit": 0.0, "devise": "TND"},
			{"debit": 0.0, "credit": 12.461, "devise": "TND"},
			{"debit": 100.0, "credit": 0.0, "devise": "EUR"},
		]
		totals = compute_totals(rows)
		self.assertEqual(totals["total_debit"], 112.461)
		self.assertEqual(totals["total_credit"], 12.461)
		self.assertEqual(totals["solde"], 100.0)
		self.assertFalse(totals["balanced"])

		by_cur = compute_totals_by_currency(rows)
		self.assertEqual(by_cur[0]["devise"], "TND")
		self.assertEqual(by_cur[1]["devise"], "EUR")

	def test_row_lock_status(self):
		base = {"source_entry_doctype": "Payable Transaction", "source_entry": "MVT-1"}
		self.assertEqual(row_lock_status(base)["can_modify"], True)
		self.assertEqual(row_lock_status({**base, "lettrage": "A"})["lock_reason"], "lettrage")
		self.assertEqual(row_lock_status({**base, "rapprochement_manuel": 1})["lock_reason"], "rapprochement_manuel")
		self.assertEqual(row_lock_status({**base, "declaration_cloture": "DEC-1"})["lock_reason"], "declaration_cloture")
		self.assertEqual(row_lock_status(base, exercice_closed=True)["lock_reason"], "closed_exercice")
		self.assertEqual(row_lock_status({})["can_inspect"], False)

	def test_normalize_columns(self):
		self.assertEqual(normalize_visible_columns([], can_see_audit=False), list(DEFAULT_VISIBLE_COLUMNS))
		self.assertEqual(
			normalize_visible_columns(["mvt", "owner", "invalid"], can_see_audit=False),
			["mvt"],
		)
		self.assertEqual(
			normalize_visible_columns(["mvt", "owner"], can_see_audit=True),
			["mvt", "owner"],
		)


	def test_sheet_pages_empty_and_populated(self):
		company = {"name": "CPR", "address": "Tunis", "country": "Tunisie", "tax_id": "123"}
		period = {"from_date": "01/01/2026", "to_date": "31/01/2026"}
		empty_sheet = build_grand_livre_sheet_pages(company, period, [], generated_at="18/12/2026")
		self.assertEqual(empty_sheet["total_pages"], 1)
		self.assertEqual(empty_sheet["total_accounts"], 0)
		self.assertEqual(empty_sheet["pages"][0]["rows"][0]["kind"], "company")
		self.assertEqual(empty_sheet["pages"][0]["rows"][-1]["page_num"], 1)

		accounts = [
			{
				"code": "411000",
				"name": "Client A",
				"opening_solde": 50.0,
				"entries": [
					{"date": "05/01/2026", "mvt": "1", "libelle": "Facture", "jrn": "VE", "ref": "F1", "debit": 100.0, "credit": 0.0},
					{"date": "06/01/2026", "mvt": "2", "libelle": "Regl", "jrn": "BQ", "ref": "R1", "debit": 0.0, "credit": 150.0},
				],
			}
		]
		sheet = build_grand_livre_sheet_pages(company, period, accounts, generated_at="18/12/2026", extract_label="Compte 411000")
		self.assertEqual(sheet["total_pages"], 1)
		self.assertEqual(sheet["total_entries"], 2)
		self.assertEqual(sheet["totals"]["total_debit"], 100.0)
		self.assertEqual(sheet["totals"]["total_credit"], 150.0)
		self.assertEqual(sheet["totals"]["solde"], -50.0)
		entry_rows = [r for r in sheet["pages"][0]["rows"] if r["kind"] == "entry"]
		self.assertEqual([r["solde"] for r in entry_rows], [150.0, 0.0])
		total_rows = [r for r in sheet["pages"][0]["rows"] if r["kind"] == "acc_total"]
		self.assertEqual(total_rows[0]["solde"], 0.0)

	def test_sheet_pages_multi_page_window(self):
		company = {"name": "CPR", "address": "", "country": "", "tax_id": ""}
		period = {"from_date": "01/01/2026", "to_date": "31/01/2026"}
		entries = [
			{"date": "01/01/2026", "mvt": str(i), "libelle": f"Ligne {i}", "jrn": "AC", "ref": f"R{i}", "debit": 10.0, "credit": 0.0}
			for i in range(90)
		]
		accounts = [{"code": "607000", "name": "Achats", "opening_solde": 0.0, "entries": entries}]
		sheet = build_grand_livre_sheet_pages(company, period, accounts, pages_per_view=1, sheet_page=2)
		self.assertGreater(sheet["total_pages"], 1)
		self.assertEqual(len(sheet["pages"]), 1)
		self.assertEqual(sheet["pages"][0]["page_num"], 2)


if __name__ == "__main__":
	unittest.main()

# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Frappe-free unit tests for axeane_bridge.parse_tax_account. Run OUTSIDE a site:

	python3 erpnext/custom_modules/organization/tests/test_axeane_bridge_taxes.py -v
"""

import pathlib
import sys
import types
import unittest
from datetime import date, datetime

if "frappe" not in sys.modules:
	try:
		import frappe  # noqa: F401
	except ImportError:
		_frappe = types.ModuleType("frappe")
		_frappe._ = lambda value, *a, **kw: value
		_frappe.whitelist = lambda **kwargs: (lambda fn: fn)
		_utils = types.ModuleType("frappe.utils")
		_utils.cint = lambda value: int(value or 0) if isinstance(value, (int, float)) or str(value).lstrip("-").isdigit() else 0
		_utils.cstr = lambda value: str(value) if value is not None else ""
		_utils.flt = lambda value, precision=None: round(float(value or 0), precision) if precision else float(value or 0)
		_utils.getdate = lambda value=None: value if isinstance(value, date) else datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
		_utils.formatdate = lambda value: str(value)
		_utils.now_datetime = datetime.now
		_utils.file_manager = types.ModuleType("frappe.utils.file_manager")
		_utils.file_manager.save_file = lambda *a, **kw: None
		_utils.nestedset = types.ModuleType("frappe.utils.nestedset")
		_utils.nestedset.rebuild_tree = lambda *a, **kw: None
		_frappe.utils = _utils
		sys.modules["frappe"] = _frappe
		sys.modules["frappe.utils"] = _utils
		sys.modules["frappe.utils.file_manager"] = _utils.file_manager
		sys.modules["frappe.utils.nestedset"] = _utils.nestedset

if "openpyxl" not in sys.modules:
	_openpyxl = types.ModuleType("openpyxl")
	_openpyxl.load_workbook = None
	sys.modules["openpyxl"] = _openpyxl

_repo_root = str(pathlib.Path(__file__).resolve().parents[4])
if _repo_root not in sys.path:
	sys.path.insert(0, _repo_root)

from erpnext.custom_modules.organization.axeane_bridge import parse_tax_account


class TestParseTaxAccount(unittest.TestCase):
	def test_tva_deductible_including_axeane_typo(self):
		r19 = parse_tax_account("436600", "TVA DECTUBLE 19%")
		self.assertEqual(r19["type_taxe"], "TVA")
		self.assertEqual(r19["taux"], 19.0)
		self.assertEqual(r19["deductible"], 1)
		self.assertEqual(r19["sens"], "Achat")

		r7 = parse_tax_account("436607", "TVA DEDUCTIBLE 7%")
		self.assertEqual((r7["type_taxe"], r7["taux"], r7["deductible"], r7["sens"]), ("TVA", 7.0, 1, "Achat"))

		r13 = parse_tax_account("436613", "TVA/ACHAT 13%")
		self.assertEqual((r13["type_taxe"], r13["taux"], r13["deductible"], r13["sens"]), ("TVA", 13.0, 1, "Achat"))

	def test_tva_collectee(self):
		r7 = parse_tax_account("436707", "TVA COLLECTE 7%")
		self.assertEqual((r7["type_taxe"], r7["taux"], r7["deductible"], r7["sens"]), ("TVA", 7.0, 0, "Vente"))

		r19 = parse_tax_account("436719", "TVA COLLECTE 19%")
		self.assertEqual((r19["type_taxe"], r19["taux"], r19["deductible"], r19["sens"]), ("TVA", 19.0, 0, "Vente"))

	def test_rs_and_css(self):
		tva_rs = parse_tax_account("436666", "TVA.RS/VTES")
		self.assertEqual((tva_rs["type_taxe"], tva_rs["sens"]), ("Retenue a la source", "Vente"))

		css = parse_tax_account("432110", "RS/CSS 1%")
		self.assertEqual((css["type_taxe"], css["taux"], css["sens"]), ("Retenue a la source", 1.0, "Achat"))

		clts = parse_tax_account("434204", "RS/CLTS")
		self.assertEqual((clts["type_taxe"], clts["sens"]), ("Retenue a la source", "Vente"))

		hon = parse_tax_account("432200", "Retenue à la source sur honoraires")
		self.assertIsNotNone(hon)
		self.assertEqual(hon["type_taxe"], "Retenue a la source")

	def test_skips_supplier_rs_subaccounts_without_rate(self):
		self.assertIsNone(parse_tax_account("432001", "RS/ARTES GROS"))
		self.assertIsNone(parse_tax_account("432002", "RS/STAFIM"))

	def test_skips_settlement_and_non_tax_accounts(self):
		self.assertIsNone(parse_tax_account("436510", "TVA à payer"))
		self.assertIsNone(parse_tax_account("436670", "Crédit de TVA à reporter"))
		self.assertIsNone(parse_tax_account("436671", "TV A A REGULARISER"))
		self.assertIsNone(parse_tax_account("436520", "TCL à payer"))
		self.assertIsNone(parse_tax_account("411001", "CLIENT TEST"))
		self.assertIsNone(parse_tax_account("532005", "BQ BTK"))

	def test_timbre_tcl_and_other(self):
		timbre = parse_tax_account("665400", "Droits d'enregistrement et de timbre")
		self.assertEqual((timbre["type_taxe"], timbre["charge_type"], timbre["montant"]), ("Timbre fiscal", "Actual", 1.0))

		tcl = parse_tax_account("436000", "TCL")
		self.assertEqual(tcl["type_taxe"], "Autre")

		regl = parse_tax_account("437502", "REGL FRS 1%")
		self.assertEqual((regl["type_taxe"], regl["taux"]), ("Autre", 1.0))


if __name__ == "__main__":
	unittest.main()

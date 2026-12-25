# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Frappe-free unit tests for axeane_bridge DM month/mapping helpers."""

import pathlib
import sys
import types
import unittest
from datetime import date, datetime

if "frappe" not in sys.modules:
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

from erpnext.custom_modules.organization.axeane_bridge import (
	map_axeane_dm_calcul,
	normalize_dm_month,
)


class TestAxeaneDmMapping(unittest.TestCase):
	def test_normalize_dm_month(self):
		self.assertEqual(normalize_dm_month("JANVIER"), "01")
		self.assertEqual(normalize_dm_month("Février"), "02")
		self.assertEqual(normalize_dm_month("Août"), "08")
		self.assertEqual(normalize_dm_month("DÉCEMBRE"), "12")
		self.assertEqual(normalize_dm_month("3"), "03")
		self.assertEqual(normalize_dm_month({"libelle": "Novembre"}), "11")
		self.assertEqual(normalize_dm_month(""), "")

	def test_map_axeane_dm_calcul_full(self):
		raw = {
			"id": 42,
			"mois": "FÉVRIER",
			"depose": True,
			"detail": {
				"reportCreditAnterieur": -120.5,
				"calculDeclarationRubriques": [
					{"code": "F5_1_1", "libelle": "CA 19%", "taux": 19, "montantBrut": 1000.0, "retenu": 190.0},
					{"code": "F5_2_1", "libelle": "TVA ded", "taux": 19, "montantBrut": 500.0, "retenu": 95.0},
				],
			},
		}
		mapped = map_axeane_dm_calcul(raw, status_map={"FEVRIER": "CLOTURE"})
		self.assertEqual(mapped["mois"], "02")
		self.assertEqual(mapped["status"], "Depose")
		self.assertEqual(mapped["type_declaration"], "Principale")
		self.assertEqual(mapped["report_credit_anterieur"], -120.5)
		self.assertEqual(len(mapped["lines"]), 2)
		self.assertEqual(mapped["lines"][0]["famille"], "F5")


if __name__ == "__main__":
	unittest.main()

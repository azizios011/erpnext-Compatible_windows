# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Frappe-free unit tests for axeane_bridge._to_iso_date. Run OUTSIDE a site,
from the app root:

	python3 erpnext/custom_modules/organization/tests/test_axeane_bridge_dates.py -v

Axeane sends epoch milliseconds at 00:00 Africa/Tunis (UTC+1 normally, UTC+2
during historical DST such as summer 2008), so converting with UTC shifts the
calendar date back by one day.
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
		_repo_root = str(pathlib.Path(__file__).resolve().parents[4])
		if _repo_root not in sys.path:
			sys.path.insert(0, _repo_root)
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
	try:
		import openpyxl  # noqa: F401
	except ImportError:
		_openpyxl = types.ModuleType("openpyxl")
		_openpyxl.load_workbook = None
		sys.modules["openpyxl"] = _openpyxl

_repo_root = str(pathlib.Path(__file__).resolve().parents[4])
if _repo_root not in sys.path:
	sys.path.insert(0, _repo_root)

from erpnext.custom_modules.organization.axeane_bridge import _to_iso_date


class TestAxeaneToIsoDate(unittest.TestCase):
	def test_epoch_ms_new_year_converts_to_tunis_date(self):
		# 2024-01-01 00:00 Africa/Tunis == 2023-12-31 23:00 UTC
		self.assertEqual(_to_iso_date(1704063600000), "2024-01-01")

	def test_epoch_ms_year_end_converts_to_tunis_date(self):
		# 2024-12-31 00:00 Africa/Tunis == 2024-12-30 23:00 UTC
		self.assertEqual(_to_iso_date(1735599600000), "2024-12-31")

	def test_epoch_ms_digit_string(self):
		self.assertEqual(_to_iso_date("1704063600000"), "2024-01-01")
		self.assertEqual(_to_iso_date("1735599600000"), "2024-12-31")

	def test_epoch_float_and_seconds(self):
		self.assertEqual(_to_iso_date(1704063600), "2024-01-01")
		self.assertEqual(_to_iso_date(1704063600.0), "2024-01-01")

	def test_2025_epoch_bounds(self):
		self.assertEqual(_to_iso_date(1735686000000), "2025-01-01")
		self.assertEqual(_to_iso_date(1767135600000), "2025-12-31")

	def test_epoch_ms_summer_2008_dst(self):
		# 2008-07-01 00:00 Africa/Tunis (UTC+2 during 2008 summer time)
		self.assertEqual(_to_iso_date(1214863200000), "2008-07-01")

	def test_non_epoch_values_unchanged(self):
		self.assertEqual(_to_iso_date(date(2024, 1, 1)), "2024-01-01")
		self.assertEqual(_to_iso_date(datetime(2024, 1, 1, 12, 0)), "2024-01-01")
		self.assertEqual(_to_iso_date("01/01/2024"), "2024-01-01")
		self.assertEqual(_to_iso_date("2024-01-01"), "2024-01-01")
		self.assertEqual(_to_iso_date(None, "fallback"), "fallback")
		self.assertEqual(_to_iso_date("", "fallback"), "fallback")


if __name__ == "__main__":
	unittest.main()

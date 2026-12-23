# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whitelisted JSON API backing the Declaration Mensuelle Frappe UI Vue 3 island page.

Delegates straight to build_report_data in
erpnext.custom_modules.reports.report.declaration_mensuelle.declaration_mensuelle.
"""

from __future__ import annotations

import time
from typing import Any

import frappe

from erpnext.custom_modules.organization.context import require_context
from erpnext.custom_modules.reports.report.declaration_mensuelle.declaration_mensuelle import (
	build_report_data,
)
from erpnext.custom_modules.reports.report_common import (
	REPORT_CURRENCY,
	check_ledger_read_permission,
	exercice_year,
)


@frappe.whitelist()
def get_declaration_mensuelle_data() -> dict[str, Any]:
	"""Return all Declaration Mensuelle report views' data for the global context."""
	started = time.perf_counter()
	context = require_context()
	check_ledger_read_permission()
	data = build_report_data(context)
	data["annee"] = exercice_year(context)
	data["currency"] = REPORT_CURRENCY
	data["execution_seconds"] = round(time.perf_counter() - started, 4)
	return data

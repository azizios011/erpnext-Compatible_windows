# Copyright (c) 2027, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from erpnext.custom_modules.facturation.print_format_base import PrintFormatDocument


class ReportsPrintFormat(PrintFormatDocument):
	# Reports sidebar section (Ledger / Grand Livre PDF & XLSX templates);
	# allows multiple layout_ids so users can choose between formats in Reports.
	CATEGORY = "other"
	SINGLE_LAYOUT = False
	CATEGORY_OPTIONS = ("Ledger",)
	OWNER_FIELDS = ("ledger_type",)

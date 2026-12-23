# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class ReleveBancaire(FacturationDocument):
	journal_code = "BQ"

	def validate(self):
		super().validate()
		self.calculate_totals()

	def calculate_totals(self):
		"""Recompute line count, debit/credit sums (ignoring memorandum pairs when
		marked), and the statement balance control check (3-decimal millime precision)."""
		lines = self.get("lines") or []
		self.row_count = len(lines)

		if lines and not (flt(self.total_debit, 3) or flt(self.total_credit, 3)):
			sum_debit = 0.0
			sum_credit = 0.0
			for row in lines:
				if row.is_memo:
					continue
				sum_debit += flt(row.debit, 3)
				sum_credit += flt(row.credit, 3)
			self.total_debit = flt(sum_debit, 3)
			self.total_credit = flt(sum_credit, 3)

		opening = flt(self.opening_balance, 3)
		debit = flt(self.total_debit, 3)
		credit = flt(self.total_credit, 3)
		closing = flt(self.closing_balance, 3)

		if not (opening or debit or credit or closing):
			self.balance_diff = 0.0
			self.control_status = "Non vérifié"
			return

		expected = flt(opening - debit + credit, 3)
		diff = flt(abs(expected - closing), 3)
		self.balance_diff = diff
		self.control_status = "Vérifié" if diff <= 0.001 else "Écart"

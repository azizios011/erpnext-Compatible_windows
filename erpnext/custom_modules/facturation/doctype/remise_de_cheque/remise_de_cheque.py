# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class RemiseDeCheque(FacturationDocument):
	journal_code = "BQ"

	def validate(self):
		super().validate()
		self.calculate_totals()

	def calculate_totals(self):
		"""Recompute cheque count, sum of line amounts, and handwritten-total
		discrepancy check (3-decimal millime precision)."""
		cheques = self.get("cheques") or []
		self.check_count = len(cheques)
		sum_amount = flt(sum(flt(row.amount, 3) for row in cheques), 3)
		self.sum_amount = sum_amount

		manual_total = flt(self.total_amount, 3)
		if not manual_total:
			self.diff_amount = 0.0
			self.control_status = "Non vérifié"
			return

		diff = flt(manual_total - sum_amount, 3)
		self.diff_amount = diff
		self.control_status = "Vérifié" if abs(diff) <= 0.001 else "Écart"

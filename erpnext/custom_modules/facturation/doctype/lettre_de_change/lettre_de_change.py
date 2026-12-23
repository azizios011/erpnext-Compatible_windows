# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.utils import date_diff, flt, getdate

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class LettreDeChange(FacturationDocument):
	journal_code = "AC"

	def validate(self):
		super().validate()
		self.calculate_fields()

	def calculate_fields(self):
		"""Normalize amount to 3-decimal millime precision, sync reference_number
		from lcn_number, and compute days to maturity."""
		self.amount = flt(self.amount, 3)
		if self.lcn_number and not self.reference_number:
			self.reference_number = self.lcn_number
		elif self.reference_number and not self.lcn_number:
			self.lcn_number = self.reference_number

		if self.posting_date and self.due_date:
			self.days_to_maturity = date_diff(getdate(self.due_date), getdate(self.posting_date))
		else:
			self.days_to_maturity = 0

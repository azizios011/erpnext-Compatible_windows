# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class VersementEspece(FacturationDocument):
	journal_code = "BQ"

	def validate(self):
		super().validate()
		self.calculate_totals()

	def calculate_totals(self):
		"""Recompute gross - commission - tva vs net amount control check
		(3-decimal millime precision)."""
		gross = flt(self.gross_amount, 3)
		comm = flt(self.commission_amount, 3)
		tva = flt(self.tva_amount, 3)
		net = flt(self.net_amount, 3)

		if not (gross or comm or tva or net):
			self.diff_amount = 0.0
			self.control_status = "Non vérifié"
			return

		if gross and not net:
			net = flt(gross - comm - tva, 3)
			self.net_amount = net

		expected = flt(gross - comm - tva, 3)
		diff = flt(net - expected, 3)
		self.diff_amount = diff
		self.control_status = "Vérifié" if abs(diff) <= 0.001 else "Écart"

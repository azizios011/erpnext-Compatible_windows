# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import math

from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class RSVente(FacturationDocument):
	journal_code = "RS"

	def validate(self):
		super().validate()
		self.calculate_totals()

	def calculate_totals(self):
		"""Recompute RS Vente summary totals from lines (3-decimal millime precision).
		Preserves explicitly entered TEJ-truncated rs_amount/amount_served values;
		only auto-fills them when zero/blank."""
		lines = self.get("lines") or []
		if not lines:
			return

		sum_ht = 0.0
		sum_tva = 0.0
		sum_ttc = 0.0
		sum_tva_rs = 0.0
		sum_rs = 0.0
		sum_servi = 0.0

		for row in lines:
			ht = flt(row.amount_ht, 3)
			tva_due = flt(row.tva_due, 3)
			ttc = flt(row.amount_ttc, 3) or flt(ht + tva_due, 3)
			tva_rs = flt(row.tva_rs, 3)
			rate = flt(row.rs_rate)
			rs_amt = flt(row.rs_amount, 3)
			if not rs_amt and ttc and rate:
				# TEJ platform truncates withholding to 3 decimals
				rs_amt = math.floor((ttc * (rate / 100.0)) * 1000.0 + 1e-9) / 1000.0
			served = flt(row.amount_served, 3)
			if not served and ttc:
				served = flt(ttc - rs_amt - tva_rs, 3)

			row.amount_ttc = ttc
			row.rs_amount = flt(rs_amt, 3)
			row.amount_served = served

			sum_ht += ht
			sum_tva += tva_due
			sum_ttc += ttc
			sum_tva_rs += tva_rs
			sum_rs += flt(rs_amt, 3)
			sum_servi += served

		self.total_ht = flt(sum_ht, 3)
		self.total_tva = flt(sum_tva, 3)
		self.total_ttc = flt(sum_ttc, 3)
		self.total_tva_rs = flt(sum_tva_rs, 3)
		self.total_retenue = flt(sum_rs, 3)
		self.total_servi = flt(sum_servi, 3)

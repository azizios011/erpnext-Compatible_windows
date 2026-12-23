# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class ReleveAchat(FacturationDocument):
	journal_code = "AC"

	def validate(self):
		super().validate()
		self.calculate_totals()

	def calculate_totals(self):
		"""Recompute signed Net HT / TVA / TTC totals and RS eligibility (>= 1 000 TND)
		from bulk purchase lines (3-decimal millime precision)."""
		lines = self.get("lines") or []
		if not lines:
			self.row_count = 0
			self.rs_eligible_count = 0
			return

		sum_net = 0.0
		sum_tva = 0.0
		sum_ttc = 0.0
		rs_count = 0

		for row in lines:
			op = (row.operation or "Facture").strip()
			net = flt(row.net_ht, 3)
			tva = flt(row.tva_deductible, 3)
			ttc = flt(row.ttc, 3)
			if not ttc and (net or tva):
				ttc = flt(net + tva, 3)
			if op == "Avoir":
				net_signed = -abs(net)
				tva_signed = -abs(tva)
				ttc_signed = -abs(ttc)
				eligible = 0
			else:
				net_signed = net
				tva_signed = tva
				ttc_signed = abs(ttc)
				eligible = 1 if ttc_signed >= 1000.0 else 0

			row.rs_eligible = eligible
			sum_net += net_signed
			sum_tva += tva_signed
			sum_ttc += ttc_signed
			rs_count += eligible

		self.row_count = len(lines)
		self.total_ht = flt(sum_net, 3)
		self.total_tva = flt(sum_tva, 3)
		self.total_ttc = flt(sum_ttc, 3)
		self.rs_eligible_count = rs_count

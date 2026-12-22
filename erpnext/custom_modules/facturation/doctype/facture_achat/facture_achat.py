# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.utils import flt

from erpnext.custom_modules.facturation.facturation_base import FacturationDocument


class FactureAchat(FacturationDocument):
	journal_code = "AC"

	def validate(self):
		super().validate()
		self.calculate_totals()

	def calculate_totals(self):
		"""Recompute row amounts, TVA breakdown, and document totals using
		Tunisian fiscal rules (3-decimal millime precision, TVA base = Net HT + DC)."""
		items = self.get("items") or []
		timbre = flt(self.timbre_fiscal, 3)

		if items:
			brut = 0.0
			remise = 0.0
			net_ht = 0.0
			dc = 0.0
			tva_base = 0.0
			tva = 0.0
			by_rate = {}

			for row in items:
				qty = flt(row.qty)
				pu_brut = flt(row.pu_brut, 3)
				rem_pct = flt(row.rem_pct)
				dc_pct = flt(row.dc_pct)
				tva_pct = flt(row.tva_pct)

				row_brut = qty * pu_brut
				row_rem = row_brut * (rem_pct / 100.0)
				row_net = row_brut - row_rem
				row_dc = row_net * (dc_pct / 100.0)
				row_base = row_net + row_dc
				row_tva = row_base * (tva_pct / 100.0)
				row_ttc = row_base + row_tva

				row.net_ht = flt(row_net, 3)
				row.total_ttc = flt(row_ttc, 3)

				brut += row_brut
				remise += row_rem
				net_ht += row_net
				dc += row_dc
				tva_base += row_base
				tva += row_tva

				rate_key = flt(tva_pct, 2)
				bucket = by_rate.setdefault(rate_key, {"base": 0.0, "tax": 0.0})
				bucket["base"] += row_base
				bucket["tax"] += row_tva

			self.total_brut_ht = flt(brut, 3)
			self.total_remise = flt(remise, 3)
			self.total_net_ht = flt(net_ht, 3)
			self.total_dc = flt(dc, 3)
			self.total_tva_base = flt(tva_base, 3)
			self.total_tva = flt(tva, 3)
			self.total_ttc = flt(tva_base + tva + timbre, 3)

			self.set("taxes", [])
			for rate_key in sorted(by_rate.keys()):
				bucket = by_rate[rate_key]
				self.append(
					"taxes",
					{
						"rate": rate_key,
						"base_amount": flt(bucket["base"], 3),
						"tax_amount": flt(bucket["tax"], 3),
					},
				)
		elif self.get("taxes"):
			tva_base = sum(flt(t.base_amount, 3) for t in self.taxes)
			tva = sum(flt(t.tax_amount, 3) for t in self.taxes)
			self.total_tva_base = flt(tva_base, 3)
			self.total_tva = flt(tva, 3)
			if not self.total_net_ht:
				self.total_net_ht = flt(tva_base - flt(self.total_dc, 3), 3)
			self.total_ttc = flt(tva_base + tva + timbre, 3)
		elif any(flt(v) for v in (self.total_brut_ht, self.total_net_ht, self.total_dc, self.total_tva)):
			net_ht = flt(self.total_net_ht, 3) or flt(flt(self.total_brut_ht, 3) - flt(self.total_remise, 3), 3)
			self.total_net_ht = net_ht
			tva_base = flt(net_ht + flt(self.total_dc, 3), 3)
			self.total_tva_base = tva_base
			self.total_ttc = flt(tva_base + flt(self.total_tva, 3) + timbre, 3)

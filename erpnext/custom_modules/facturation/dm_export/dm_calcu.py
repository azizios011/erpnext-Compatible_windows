# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Excel formulas + equivalent 3-decimal Python evaluator for Jinja HTML/PDF rendering."""


def _num(val) -> float:
	if isinstance(val, (int, float)):
		return float(val)
	if val is None or val == "":
		return 0.0
	try:
		return float(str(val).replace(" ", "").replace(",", "."))
	except ValueError:
		return 0.0


def _r3(val: float) -> float:
	return round(float(val), 3)


def apply_formulas(ws):
	# Retenue à la source
	ws["A19"] = '=IF(J19="","",ROUND(J19*H19,3))'
	ws["A21"] = '=IF(J21="","",ROUND(J21*H21,3))'
	ws["A23"] = '=IF(J23="","",ROUND(J23*H23,3))'
	ws["A24"] = "=ROUND(SUM(A17:A23),3)"

	# TFP
	ws["A27"] = '=IF(J27="","",ROUND(J27*H27,3))'
	ws["A28"] = '=IF(J28="","",ROUND(J28*H28,3))'
	ws["A29"] = "=ROUND(SUM(A27:A28),3)"

	# FOPROLOS
	ws["J31"] = "=J28"
	ws["A31"] = '=IF(J31="","",ROUND(J31*H31,3))'

	# TVA Sales & Totals
	ws["E34"] = '=IF(K34="","",ROUND(K34*I34,3))'
	ws["E35"] = '=IF(K35="","",ROUND(K35*I35,3))'
	ws["E36"] = '=IF(K36="","",ROUND(K36*I36,3))'
	ws["A48"] = "=ROUND(SUM(A34:A47),3)"
	ws["E48"] = "=ROUND(SUM(E34:E47),3)"

	# TVA Carryforward / Balance (Rows 50-52)
	ws["G50"] = "=ROUND(ABS(E48-A48),3)"
	ws["O50"] = '=IF(E48>=A48,"ب","R")'
	ws["G52"] = "=ROUND(ABS(E48-A48-G51),3)"
	ws["O52"] = '=IF(E48-A48-G51>=0,"ب","R")'

	# Other Turnover Taxes
	ws["A64"] = '=IF(ISNUMBER(H64),ROUND(H64*E64,3),"")'
	ws["A65"] = '=IF(ISNUMBER(H65),ROUND(H65*E65,3),"")'
	ws["A66"] = '=IF(ISNUMBER(H66),ROUND(H66*E66,3),"")'

	# Stamp Duty
	ws["A69"] = '=IF(H69="","",ROUND(H69*1,3))'
	ws["A70"] = "=ROUND(A69,3)"

	# TCL
	ws["H73"] = "=ROUND(K34+E34+K36+E36,3)"
	ws["A73"] = '=IF(H73="","",ROUND(H73*E73,3))'
	ws["A74"] = '=IF(H74="","",ROUND(H74*E74,3))'
	ws["A75"] = "=ROUND(SUM(A73:A74),3)"

	# Summary Table (Rows 79-89)
	ws["P79"] = "=A24"
	ws["P80"] = "=A29"
	ws["P81"] = "=A31"
	ws["P83"] = '=IF(O52="R","R",G52)'
	ws["P84"] = '=IF(SUM(A64:A66)=0,"",ROUND(SUM(A64:A66),3))'
	ws["P85"] = "=A70"
	ws["P86"] = "=A75"
	ws["P89"] = "=ROUND(SUM(P79:P88),3)"


def compute_summary(values: dict) -> dict:
	"""Mirror apply_formulas() in pure Python for Jinja HTML/PDF templates."""
	a17 = _num(values.get("rs_salaries_tax"))
	a18 = _num(values.get("rs_css_tax"))
	a19 = _r3(_num(values.get("rs_fees_10_base")) * _num(values.get("rs_fees_10_rate"))) if values.get("rs_fees_10_base") not in (None, "") else None
	a21 = _r3(_num(values.get("rs_fees_5_base")) * _num(values.get("rs_fees_5_rate"))) if values.get("rs_fees_5_base") not in (None, "") else None
	a23 = _r3(_num(values.get("rs_1000_base")) * _num(values.get("rs_1000_rate"))) if values.get("rs_1000_base") not in (None, "") else None
	a24 = _r3(a17 + a18 + (a19 or 0) + (a21 or 0) + (a23 or 0))

	a27 = _r3(_num(values.get("tfp_ind_base")) * _num(values.get("tfp_ind_rate"))) if values.get("tfp_ind_base") not in (None, "") else None
	a28 = _r3(_num(values.get("tfp_other_base")) * _num(values.get("tfp_other_rate"))) if values.get("tfp_other_base") not in (None, "") else None
	a29 = _r3((a27 or 0) + (a28 or 0))

	j31 = values.get("tfp_other_base")
	a31 = _r3(_num(j31) * _num(values.get("foprolos_rate"))) if j31 not in (None, "") else None

	e34 = _r3(_num(values.get("tva_sales_7_base")) * _num(values.get("tva_sales_7_rate"))) if values.get("tva_sales_7_base") not in (None, "") else None
	e35 = _r3(_num(values.get("tva_sales_13_base")) * _num(values.get("tva_sales_13_rate"))) if values.get("tva_sales_13_base") not in (None, "") else None
	e36 = _r3(_num(values.get("tva_sales_19_base")) * _num(values.get("tva_sales_19_rate"))) if values.get("tva_sales_19_base") not in (None, "") else None
	e48 = _r3((e34 or 0) + (e35 or 0) + (e36 or 0))

	a38 = _num(values.get("tva_equip_local_vat"))
	a39 = _num(values.get("tva_equip_import_vat"))
	a41 = _num(values.get("tva_other_local_vat"))
	a42 = _num(values.get("tva_other_import_vat"))
	a48 = _r3(a38 + a39 + a41 + a42)

	diff50 = _r3(e48 - a48)
	g50 = abs(diff50)
	o50 = "ب" if diff50 >= 0 else "R"

	g51 = _num(values.get("tva_prev_credit"))
	diff52 = _r3(e48 - a48 - g51)
	g52 = abs(diff52)
	o52 = "ب" if diff52 >= 0 else "R"

	a64 = _r3(_num(values.get("other_fodec_base")) * _num(values.get("other_fodec_rate"))) if isinstance(values.get("other_fodec_base"), (int, float)) else None
	a65 = _r3(_num(values.get("other_comp_base")) * _num(values.get("other_comp_rate"))) if isinstance(values.get("other_comp_base"), (int, float)) else None
	a66 = _r3(_num(values.get("other_sante_base")) * _num(values.get("other_sante_rate"))) if isinstance(values.get("other_sante_base"), (int, float)) else None

	a69 = _r3(_num(values.get("stamp_count"))) if values.get("stamp_count") not in (None, "") else 0.0
	a70 = a69

	h73 = _r3(_num(values.get("tva_sales_7_base")) + (e34 or 0) + _num(values.get("tva_sales_19_base")) + (e36 or 0))
	a73 = _r3(h73 * _num(values.get("tcl_local_rate")))
	a74 = _r3(_num(values.get("tcl_export_base")) * _num(values.get("tcl_export_rate"))) if values.get("tcl_export_base") not in (None, "") else None
	a75 = _r3(a73 + (a74 or 0))

	p79 = a24
	p80 = a29
	p81 = a31 or 0.0
	p83_is_credit = o52 == "R"
	p83_val = None if p83_is_credit else g52
	p84_sum = _r3((a64 or 0) + (a65 or 0) + (a66 or 0))
	p84 = p84_sum if p84_sum != 0 else None
	p85 = a70
	p86 = a75
	p88 = _num(values.get("licence_fee")) if values.get("licence_fee") not in (None, "") else None
	p89 = _r3(p79 + p80 + p81 + (p83_val or 0) + (p84 or 0) + p85 + p86 + (p88 or 0))

	return {
		"A17": values.get("rs_salaries_tax"),
		"A18": values.get("rs_css_tax"),
		"A19": a19, "A21": a21, "A23": a23, "A24": a24,
		"A27": a27, "A28": a28, "A29": a29,
		"J31": j31, "A31": a31,
		"E34": e34, "E35": e35, "E36": e36, "E48": e48, "A48": a48,
		"G50": g50, "O50": o50, "G51": g51, "G52": g52, "O52": o52,
		"A64": a64, "A65": a65, "A66": a66,
		"A69": a69, "A70": a70,
		"H73": h73, "A73": a73, "A74": a74, "A75": a75,
		"P79": p79, "P80": p80, "P81": p81,
		"P83_is_credit": p83_is_credit, "P83": p83_val,
		"P84": p84, "P85": p85, "P86": p86, "P88": p88, "P89": p89,
	}

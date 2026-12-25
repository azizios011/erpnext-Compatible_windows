# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import json

DEFAULT_VALUES = {
	# 1. Retenue à la source
	"rs_salaries_base": None,
	"rs_salaries_tax": None,
	"rs_css_tax": None,
	"rs_fees_10_base": None,
	"rs_fees_10_rate": 0.10,
	"rs_fees_5_base": None,
	"rs_fees_5_rate": 0.05,
	"rs_1000_base": None,
	"rs_1000_rate": 0.01,
	# 2. TFP
	"tfp_ind_base": None,
	"tfp_ind_rate": 0.01,
	"tfp_other_base": None,
	"tfp_other_rate": 0.02,
	# 3. FOPROLOS
	"foprolos_rate": 0.01,
	# 4. TVA
	"tva_sales_7_base": None,
	"tva_sales_7_rate": 0.07,
	"tva_sales_13_base": None,
	"tva_sales_13_rate": 0.13,
	"tva_sales_19_base": None,
	"tva_sales_19_rate": 0.19,
	"tva_equip_local_base": 0.0,
	"tva_equip_local_vat": 0.0,
	"tva_equip_import_base": None,
	"tva_equip_import_vat": None,
	"tva_other_local_base": None,
	"tva_other_local_vat": 0.0,
	"tva_other_import_base": None,
	"tva_other_import_vat": None,
	"tva_prev_credit": 0.0,
	# 5. Other Information
	"info_exempt_purchases": None,
	"info_exports": None,
	"info_suspended_sales": None,
	"info_exempt_turnover": None,
	# 6. Other Turnover Taxes
	"other_fodec_base": None,
	"other_fodec_rate": 0.01,
	"other_comp_base": None,
	"other_comp_rate": 0.01,
	"other_sante_base": None,
	"other_sante_rate": 0.01,
	# 7. Stamp Duty & TCL & Licence
	"stamp_count": 0,
	"tcl_local_rate": 0.002,
	"tcl_export_base": None,
	"tcl_export_rate": 0.001,
	"licence_fee": None,
}


def _to_num(value):
	if value is None or value == "":
		return None
	try:
		return float(value)
	except (TypeError, ValueError):
		return None


def values_from_mensuelle(doc: dict) -> dict:
	"""Build DM_Values dict from a Mensuelle document (dm_values_json + lignes fallback)."""
	v = dict(DEFAULT_VALUES)

	# 1. Fallback from Mensuelle Ligne rows (imported Excel workbooks)
	lines = {row.get("code_rubrique"): row for row in (doc.get("lignes") or []) if row.get("code_rubrique")}
	if "S_IMPOS" in lines:
		v["rs_salaries_base"] = _to_num(lines["S_IMPOS"].get("base_declaree"))
	if "F1_1" in lines:
		v["rs_salaries_tax"] = _to_num(lines["F1_1"].get("montant_declare"))
		if v["tfp_other_base"] is None:
			v["tfp_other_base"] = _to_num(lines["F1_1"].get("base_declaree"))
	if "F1_3" in lines:
		v["rs_css_tax"] = _to_num(lines["F1_3"].get("montant_declare"))
	if "F1_4_1" in lines:
		v["rs_fees_10_base"] = _to_num(lines["F1_4_1"].get("base_declaree"))
	if "F1_6" in lines:
		v["rs_fees_5_base"] = _to_num(lines["F1_6"].get("base_declaree"))
	if "F1_17_1" in lines:
		v["rs_1000_base"] = _to_num(lines["F1_17_1"].get("base_declaree"))
	if "F5_1_1" in lines:
		v["tva_sales_7_base"] = _to_num(lines["F5_1_1"].get("base_declaree"))
	if "F5_1_3" in lines:
		v["tva_sales_19_base"] = _to_num(lines["F5_1_3"].get("base_declaree"))
	if "F5_2_4" in lines:
		v["tva_other_local_base"] = _to_num(lines["F5_2_4"].get("base_declaree"))
		v["tva_other_local_vat"] = _to_num(lines["F5_2_4"].get("montant_declare")) or 0.0
	if "F7" in lines:
		stamp = _to_num(lines["F7"].get("base_declaree"))
		if stamp is None:
			stamp = _to_num(lines["F7"].get("montant_declare"))
		v["stamp_count"] = int(round(stamp)) if stamp is not None else 0

	# 2. Explicit dm_values_json wins whenever present
	raw_json = doc.get("dm_values_json")
	if raw_json:
		try:
			parsed = json.loads(raw_json) if isinstance(raw_json, str) else dict(raw_json)
			if isinstance(parsed, dict):
				for key in DEFAULT_VALUES:
					if key in parsed and parsed[key] not in ("", None):
						v[key] = parsed[key]
		except Exception:
			pass
	return v


def values_from_declaration_transaction(doc: dict) -> dict:
	"""Build DM_Values dict from a ledger-calculated Declaration Transaction doc."""
	v = dict(DEFAULT_VALUES)
	lines = {row.get("code"): row for row in (doc.get("rubriques") or []) if row.get("code")}

	def base(code):
		return _to_num((lines.get(code) or {}).get("montant_brut"))

	def ret(code):
		return _to_num((lines.get(code) or {}).get("retenu"))

	v["rs_salaries_base"] = base("F1_1")
	v["rs_salaries_tax"] = ret("F1_1")
	v["rs_css_tax"] = ret("F1_3")
	v["rs_fees_10_base"] = base("F1_4_1")
	v["rs_fees_5_base"] = base("F1_6")
	v["rs_1000_base"] = base("F1_17_1")

	v["tfp_other_base"] = base("F2_1") or base("F1_1")
	v["tva_sales_7_base"] = base("F5_1_1")
	v["tva_sales_19_base"] = base("F5_1_3")
	v["tva_other_local_base"] = base("F5_2_4")
	v["tva_other_local_vat"] = ret("F5_2_4") or 0.0
	v["tva_prev_credit"] = _to_num(doc.get("report_credit_anterieur")) or 0.0

	stamp_amt = ret("F7") or _to_num(doc.get("total_timbre"))
	stamp_base = base("F7")
	if stamp_base is not None and stamp_base > 0:
		v["stamp_count"] = int(round(stamp_base))
	elif stamp_amt is not None and stamp_amt > 0:
		v["stamp_count"] = int(round(stamp_amt))

	return v


def apply_values(ws, values=None):
	v = {**DEFAULT_VALUES, **(values or {})}

	ws["J17"] = v["rs_salaries_base"]
	ws["A17"] = v["rs_salaries_tax"]
	ws["A18"] = v["rs_css_tax"]
	ws["J19"] = v["rs_fees_10_base"]
	ws["H19"] = v["rs_fees_10_rate"]
	ws["J21"] = v["rs_fees_5_base"]
	ws["H21"] = v["rs_fees_5_rate"]
	ws["J23"] = v["rs_1000_base"]
	ws["H23"] = v["rs_1000_rate"]

	ws["J27"] = v["tfp_ind_base"]
	ws["H27"] = v["tfp_ind_rate"]
	ws["J28"] = v["tfp_other_base"]
	ws["H28"] = v["tfp_other_rate"]

	ws["H31"] = v["foprolos_rate"]

	ws["K34"] = v["tva_sales_7_base"]
	ws["I34"] = v["tva_sales_7_rate"]
	ws["K35"] = v["tva_sales_13_base"]
	ws["I35"] = v["tva_sales_13_rate"]
	ws["K36"] = v["tva_sales_19_base"]
	ws["I36"] = v["tva_sales_19_rate"]

	ws["K38"] = v["tva_equip_local_base"]
	ws["A38"] = v["tva_equip_local_vat"]
	ws["K39"] = v["tva_equip_import_base"]
	ws["A39"] = v["tva_equip_import_vat"]
	ws["K41"] = v["tva_other_local_base"]
	ws["A41"] = v["tva_other_local_vat"]
	ws["K42"] = v["tva_other_import_base"]
	ws["A42"] = v["tva_other_import_vat"]

	ws["G51"] = v["tva_prev_credit"]

	ws["M57"] = v["info_exempt_purchases"]
	ws["M58"] = v["info_exports"]
	ws["M59"] = v["info_suspended_sales"]
	ws["M60"] = v["info_exempt_turnover"]

	ws["H64"] = v["other_fodec_base"]
	ws["E64"] = v["other_fodec_rate"]
	ws["H65"] = v["other_comp_base"]
	ws["E65"] = v["other_comp_rate"]
	ws["H66"] = v["other_sante_base"]
	ws["E66"] = v["other_sante_rate"]

	ws["H69"] = v["stamp_count"]
	ws["E73"] = v["tcl_local_rate"]
	ws["H74"] = v["tcl_export_base"]
	ws["E74"] = v["tcl_export_rate"]
	ws["P88"] = v["licence_fee"]

# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from openpyxl.utils import get_column_letter

DEFAULT_METADATA = {
	"sheet_name": "DM 01",
	"year": 2026,
	"month": 1,
	"declaration_code": 0,
	"category_code": "M",
	"tva_code": "A",
	"matricule_fiscal": "",
	"registre_commerce": "",
	"company_name": "",
	"address": "",
	"taxes_checked": {
		"DHOT": False,
		"TCL": True,
		"DT": True,
		"FODEC": False,
		"TVA": True,
		"DCON": False,
		"FOPR": True,
		"TFP": True,
		"RS": True,
	},
	"city": "تونس",
	"recette": "القباضة المالية بـ ...............",
}


def build_metadata(
	*,
	year: int,
	month: int,
	declaration_code: int = 0,
	entreprise_doc=None,
	override: dict | None = None,
) -> dict:
	"""Merge default metadata with live Entreprise fields and optional overrides."""
	meta = {
		**DEFAULT_METADATA,
		"sheet_name": f"DM {int(month):02d}",
		"year": int(year),
		"month": int(month),
		"declaration_code": int(declaration_code or 0),
	}
	if entreprise_doc:
		address_parts = [
			str(entreprise_doc.get(k) or "").strip()
			for k in ("numero", "rue", "code_postal", "ville")
		]
		meta["company_name"] = entreprise_doc.get("raison_sociale") or entreprise_doc.get("name") or ""
		meta["matricule_fiscal"] = entreprise_doc.get("matricule_fiscal") or ""
		meta["registre_commerce"] = entreprise_doc.get("numero_rne") or ""
		meta["address"] = " ".join(p for p in address_parts if p)
		if entreprise_doc.get("ville"):
			meta["city"] = entreprise_doc.get("ville")
	if override:
		chk = {**meta["taxes_checked"], **(override.get("taxes_checked") or override.get("chk") or {})}
		for key in ("category_code", "tva_code", "matricule_fiscal", "registre_commerce", "company_name", "address", "city", "recette", "declaration_code"):
			if override.get(key) not in (None, ""):
				meta[key] = override[key]
		meta["taxes_checked"] = chk
	return meta


def apply_metadata(ws, meta=None):
	m = {**DEFAULT_METADATA, **(meta or {})}

	year_str = f"{int(m['year']):04d}"
	for idx, ch in enumerate(year_str):
		ws.cell(row=5, column=1 + idx, value=int(ch))

	month = int(m["month"])
	ws["G5"] = month // 10
	ws["H5"] = month % 10
	ws["L5"] = int(m["declaration_code"] or 0)

	ws["A8"] = m["category_code"]
	ws["E8"] = m["tva_code"]

	mf = str(m["matricule_fiscal"] or "").replace(" ", "")[:8].ljust(8)
	for idx, ch in enumerate(mf):
		col = get_column_letter(8 + idx)
		ws[f"{col}8"] = int(ch) if ch.isdigit() else ch

	if m.get("registre_commerce"):
		ws["P8"] = m["registre_commerce"]

	ws["J9"] = m["company_name"]
	ws["J10"] = m.get("address", "")

	chk = {**DEFAULT_METADATA["taxes_checked"], **(m.get("taxes_checked") or {})}
	chk_map = {
		"DHOT": "A15",
		"TCL": "E15",
		"DT": "H15",
		"FODEC": "L15",
		"TVA": "O15",
		"DCON": "Q15",
		"FOPR": "T15",
		"TFP": "W15",
		"RS": "Z15",
	}
	for key, cell_ref in chk_map.items():
		ws[cell_ref] = "V" if chk.get(key) else ""

	ws["G92"] = m["city"]
	ws["W92"] = m["recette"]

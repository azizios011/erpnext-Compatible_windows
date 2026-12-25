# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Orchestrator to build official Déclaration Mensuelle XLSX workbooks (with optional RECAP tab)."""

from __future__ import annotations

import io

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from erpnext.custom_modules.facturation.dm_export.dm_calcu import apply_formulas
from erpnext.custom_modules.facturation.dm_export.dm_metadata import DEFAULT_METADATA, apply_metadata
from erpnext.custom_modules.facturation.dm_export.dm_template import build_template
from erpnext.custom_modules.facturation.dm_export.dm_values import DEFAULT_VALUES, apply_values


def generate_declaration_bytes(metadata: dict | None = None, values: dict | None = None) -> bytes:
	"""Generate a single-month official Déclaration Mensuelle XLSX as bytes."""
	meta = {**DEFAULT_METADATA, **(metadata or {})}
	vals = {**DEFAULT_VALUES, **(values or {})}

	wb = openpyxl.Workbook()
	ws = build_template(wb, sheet_name=meta["sheet_name"])
	apply_metadata(ws, meta)
	apply_values(ws, vals)
	apply_formulas(ws)

	buf = io.BytesIO()
	wb.save(buf)
	return buf.getvalue()


def build_recap_sheet(ws, *, year: int, company_label: str, columns: list[dict], rows: list[dict], totals: dict, source_label: str = ""):
	"""Write the annual RECAP YYYY sheet in landscape A4 with clean print settings."""
	ws.title = f"RECAP {year}"
	ws.views.sheetView[0].showGridLines = True

	thin = Side(style="thin", color="000000")
	border = Border(left=thin, right=thin, top=thin, bottom=thin)
	fill_title = PatternFill("solid", fgColor="1F2937")
	fill_hdr = PatternFill("solid", fgColor="DDE3EC")
	fill_tot = PatternFill("solid", fgColor="F3F4F6")

	last_col = get_column_letter(max(1, len(columns)))
	ws.merge_cells(f"A1:{last_col}1")
	ws["A1"] = f"RÉCAPITULATIF DÉCLARATION MENSUELLE {year} — {company_label}" + (f" ({source_label})" if source_label else "")
	ws["A1"].font = Font(name="Arial", size=12, bold=True, color="FFFFFF")
	ws["A1"].fill = fill_title
	ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
	ws.row_dimensions[1].height = 24

	for idx, col in enumerate(columns, start=1):
		cell = ws.cell(row=2, column=idx, value=col["label"])
		cell.font = Font(name="Arial", size=8.5, bold=True, color="111827")
		cell.fill = fill_hdr
		cell.border = border
		cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
		ws.column_dimensions[get_column_letter(idx)].width = 7 if col["key"] == "mois" else 11.5
	ws.row_dimensions[2].height = 22

	for r_offset, row in enumerate(rows, start=3):
		for c_idx, col in enumerate(columns, start=1):
			key = col["key"]
			val = row.get(key)
			cell = ws.cell(row=r_offset, column=c_idx, value=val)
			cell.border = border
			if key == "mois":
				cell.font = Font(name="Arial", size=8.5, bold=True)
				cell.alignment = Alignment(horizontal="center", vertical="center")
			else:
				cell.font = Font(name="Arial", size=8.5)
				cell.alignment = Alignment(horizontal="right", vertical="center")
				if isinstance(val, (int, float)):
					cell.number_format = "#,##0.000"
		ws.row_dimensions[r_offset].height = 17

	tot_row = 3 + len(rows)
	for c_idx, col in enumerate(columns, start=1):
		key = col["key"]
		cell = ws.cell(row=tot_row, column=c_idx)
		cell.fill = fill_tot
		cell.border = border
		if key == "mois":
			cell.value = "TOTAL"
			cell.font = Font(name="Arial", size=8.5, bold=True)
			cell.alignment = Alignment(horizontal="center", vertical="center")
		else:
			val = (totals or {}).get(key)
			cell.value = val
			cell.font = Font(name="Arial", size=8.5, bold=True)
			cell.alignment = Alignment(horizontal="right", vertical="center")
			if isinstance(val, (int, float)):
				cell.number_format = "#,##0.000"
	ws.row_dimensions[tot_row].height = 19

	ws.print_area = f"A1:{last_col}{tot_row}"
	ws.page_setup.paperSize = ws.PAPERSIZE_A4
	ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
	ws.page_setup.fitToWidth = 1
	ws.page_setup.fitToHeight = 1
	ws.sheet_properties.pageSetUpPr.fitToPage = True
	ws.page_margins.left = 0.25
	ws.page_margins.right = 0.25
	ws.page_margins.top = 0.35
	ws.page_margins.bottom = 0.35
	return ws


def generate_workbook_bytes(
	*,
	year: int,
	company_label: str,
	columns: list[dict],
	rows: list[dict],
	totals: dict,
	source_label: str = "",
	month_sheets: list[tuple[dict, dict]] | None = None,
) -> bytes:
	"""Generate a full annual workbook: RECAP YYYY tab + one DM MM tab per month."""
	wb = openpyxl.Workbook()
	recap_ws = wb.active
	build_recap_sheet(
		recap_ws,
		year=year,
		company_label=company_label,
		columns=columns,
		rows=rows,
		totals=totals,
		source_label=source_label,
	)

	for metadata, values in (month_sheets or []):
		meta = {**DEFAULT_METADATA, **(metadata or {})}
		vals = {**DEFAULT_VALUES, **(values or {})}
		ws = wb.create_sheet(title=meta["sheet_name"])
		build_template(wb, sheet_name=meta["sheet_name"], ws=ws)
		apply_metadata(ws, meta)
		apply_values(ws, vals)
		apply_formulas(ws)

	buf = io.BytesIO()
	wb.save(buf)
	return buf.getvalue()

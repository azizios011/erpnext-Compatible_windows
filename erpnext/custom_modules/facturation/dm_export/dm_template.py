# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Official Tunisian Déclaration Mensuelle (التصريح الشهري بالأداءات) 26-column XLSX template."""

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import range_boundaries
from openpyxl.worksheet.pagebreak import Break


def style_range(ws, cell_range, font=None, fill=None, border=None, alignment=None, num_format=None):
	min_col, min_row, max_col, max_row = range_boundaries(cell_range)
	for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
		for cell in row:
			if font:
				cell.font = font
			if fill:
				cell.fill = fill
			if border:
				cell.border = border
			if alignment:
				cell.alignment = alignment
			if num_format:
				cell.number_format = num_format


def apply_box_border(ws, cell_range, side_style="thin"):
	side = Side(style=side_style, color="000000")
	min_col, min_row, max_col, max_row = range_boundaries(cell_range)
	for r in range(min_row, max_row + 1):
		for c in range(min_col, max_col + 1):
			cell = ws.cell(row=r, column=c)
			b = cell.border
			cell.border = Border(
				top=side if r == min_row else b.top,
				bottom=side if r == max_row else b.bottom,
				left=side if c == min_col else b.left,
				right=side if c == max_col else b.right,
			)


def build_template(wb, sheet_name="DM 07", ws=None):
	if ws is None:
		ws = wb.active
	ws.title = sheet_name
	ws.views.sheetView[0].rightToLeft = False

	# Fonts
	font_title = Font(name="Arial", size=16, bold=True, color="000000")
	font_comp = Font(name="Arial", size=11, bold=True, color="000000")
	font_sec = Font(name="Arial", size=9.5, bold=True, color="000000")
	font_hdr_top = Font(name="Arial", size=9, bold=True, color="000000")
	font_hdr = Font(name="Arial", size=8.5, bold=True, color="000000")
	font_reg = Font(name="Arial", size=8.5, bold=False, color="000000")
	font_bold = Font(name="Arial", size=8.5, bold=True, color="000000")

	# Fills & Borders
	fill_hdr = PatternFill("solid", fgColor="F2F2F2")
	fill_total = PatternFill("solid", fgColor="F7F7F7")
	thin = Side(style="thin", color="000000")
	border_thin = Border(left=thin, right=thin, top=thin, bottom=thin)

	# Alignments
	align_c = Alignment(horizontal="center", vertical="center", wrap_text=True)
	align_r = Alignment(horizontal="right", vertical="center", wrap_text=True)

	# Number Formats
	fmt_tnd = "#,##0.000"
	fmt_pct = "0%"
	fmt_pct1 = "0.0%"

	# 26-column grid (A..Z) totaling ~87.3 units
	col_widths = {
		"A": 3.43, "B": 3.20, "C": 3.20, "D": 2.40, "E": 3.43,
		"F": 3.20, "G": 3.20, "H": 3.20, "I": 3.20, "J": 3.20,
		"K": 3.00, "L": 3.43, "M": 3.20, "N": 3.20, "O": 3.20,
		"P": 3.20, "Q": 3.20, "R": 3.20, "S": 5.75, "T": 3.43,
		"U": 3.20, "V": 3.20, "W": 3.20, "X": 3.20, "Y": 3.20,
		"Z": 4.86,
	}
	for col, w in col_widths.items():
		ws.column_dimensions[col].width = w

	# Row heights
	for r in range(1, 97):
		ws.row_dimensions[r].height = 14.1
	ws.row_dimensions[1].height = 15.0
	ws.row_dimensions[2].height = 15.0
	ws.row_dimensions[3].height = 15.0
	ws.row_dimensions[4].height = 10.0
	ws.row_dimensions[6].height = 6.0
	ws.row_dimensions[9].height = 18.0
	ws.row_dimensions[11].height = 5.5
	ws.row_dimensions[21].height = 14.5
	ws.row_dimensions[22].height = 14.5
	ws.row_dimensions[25].height = 6.0
	ws.row_dimensions[32].height = 6.0
	ws.row_dimensions[49].height = 7.0
	ws.row_dimensions[53].height = 3.0
	ws.row_dimensions[61].height = 7.0
	ws.row_dimensions[64].height = 16.0
	ws.row_dimensions[65].height = 16.0
	ws.row_dimensions[66].height = 16.0
	ws.row_dimensions[67].height = 7.0
	ws.row_dimensions[71].height = 7.0
	ws.row_dimensions[77].height = 14.5
	ws.row_dimensions[78].height = 14.5
	ws.row_dimensions[81].height = 14.5
	ws.row_dimensions[82].height = 14.5
	ws.row_dimensions[86].height = 14.5
	ws.row_dimensions[87].height = 14.5
	ws.row_dimensions[90].height = 7.0

	# PAGE 1: HEADER & TAXPAYER BLOCK (Rows 1-15)
	ws.merge_cells("U1:Z1"); ws["U1"] = "الجمهورية التونسية"
	ws.merge_cells("U2:Z2"); ws["U2"] = "وزارة المالية"
	ws.merge_cells("U3:Z3"); ws["U3"] = "الإدارة العامة للأداءات"
	style_range(ws, "U1:Z3", font=font_hdr_top, alignment=align_c)

	ws.merge_cells("G1:T3"); ws["G1"] = "التصريح الشهري بالأداءات"
	style_range(ws, "G1:T3", font=font_title, alignment=align_c)

	ws.merge_cells("E5:F5"); ws["E5"] = "السنة"
	ws.merge_cells("I5:K5"); ws["I5"] = "الشهر"
	ws.merge_cells("M5:P5"); ws["M5"] = "رمز التصريح"
	for box in ("A5", "B5", "C5", "D5", "G5", "H5", "L5"):
		style_range(ws, f"{box}:{box}", font=font_bold, border=border_thin, alignment=align_c, num_format="0")
	style_range(ws, "E5:F5", font=font_reg, alignment=align_c)
	style_range(ws, "I5:K5", font=font_reg, alignment=align_c)
	style_range(ws, "M5:P5", font=font_reg, alignment=align_c)
	apply_box_border(ws, "A1:Z5", "thin")

	# Taxpayer ID Grid
	ws.merge_cells("A7:D7"); ws["A7"] = "رمز الصنف"
	ws.merge_cells("E7:G7"); ws["E7"] = "TVA"
	ws.merge_cells("H7:O7"); ws["H7"] = "المعرف الجبائي"
	ws.merge_cells("P7:Z7"); ws["P7"] = "رقم السجل التجاري"
	style_range(ws, "A7:Z7", font=font_hdr, fill=fill_hdr, border=border_thin, alignment=align_c)

	ws.merge_cells("A8:D8")
	ws.merge_cells("E8:G8")
	style_range(ws, "A8:Z8", font=font_reg, border=border_thin, alignment=align_c)

	ws.merge_cells("J9:S9")
	ws.merge_cells("T9:Z9"); ws["T9"] = "الاسم التجاري أو الاسم الاجتماعي :"
	style_range(ws, "J9:S9", font=font_comp, alignment=align_c)
	style_range(ws, "T9:Z9", font=font_hdr, alignment=align_r)

	ws.merge_cells("J10:S10")
	ws.merge_cells("T10:Z10"); ws["T10"] = "العنوان أو المقر الاجتماعي :"
	style_range(ws, "J10:S10", font=font_reg, alignment=align_c)
	style_range(ws, "T10:Z10", font=font_hdr, alignment=align_r)

	# Checkboxes Header & Row
	ws.merge_cells("A12:Z12")
	ws["A12"] = "نوع الأداء أو المعلوم المدفوع على أساس هذا التصريح : ضع علامة (×) في الخانة المناسبة"
	style_range(ws, "A12:Z12", font=font_hdr, border=border_thin, alignment=align_c)

	ws.merge_cells("A13:G13"); ws["A13"] = "المعاليم الراجعة للجماعات المحلية"
	ws.merge_cells("A14:D14"); ws["A14"] = "D HOT"
	ws.merge_cells("E14:G14"); ws["E14"] = "T C L"
	ws.merge_cells("H13:I14"); ws["H13"] = "D.T"
	ws.merge_cells("J13:K14")
	ws.merge_cells("L13:N14"); ws["L13"] = "FODEC"
	ws.merge_cells("O13:P14"); ws["O13"] = "TVA"
	ws.merge_cells("Q13:S14"); ws["Q13"] = "D.CON"
	ws.merge_cells("T13:V14"); ws["T13"] = "FOPR"
	ws.merge_cells("W13:Y14"); ws["W13"] = "TFP"
	ws.merge_cells("Z13:Z14"); ws["Z13"] = "R S"
	style_range(ws, "A13:Z14", font=font_hdr, fill=fill_hdr, border=border_thin, alignment=align_c)

	for rng in ("A15:D15", "E15:G15", "H15:I15", "J15:K15", "L15:N15", "O15:P15", "Q15:S15", "T15:V15", "W15:Y15"):
		ws.merge_cells(rng)
	style_range(ws, "A15:Z15", font=font_bold, border=border_thin, alignment=align_c)

	# SECTION 1: RETENUE A LA SOURCE (Rows 16-24)
	ws.merge_cells("A16:G16")
	ws.merge_cells("H16:I16"); ws["H16"] = "النسبة"
	ws.merge_cells("J16:N16")
	ws.merge_cells("O16:Z16"); ws["O16"] = "البيــــــانـــــــــــــات"
	style_range(ws, "A16:Z16", font=font_hdr, fill=fill_hdr, border=border_thin, alignment=align_c)

	rs_layout = [
		(17, 17, "1- المرتبات و الأجور و الجرايات و الإيرادات العمرية"),
		(18, 18, "المساهمات الاجتماعية  R CSS"),
		(19, 20, "3- الأتعاب و العمولات و أجور الوساطة و الأكرية"),
		(21, 22, "4- الأتعاب المدفوعة للأشخاص المعنويين و للأشخاص الطبيعيين الخاضعين للنظام الحقيقي"),
		(23, 23, "15- الخصم من المورد للمبالغ التي تساوي أو تفوق 1000د"),
	]
	for r1, r2, label in rs_layout:
		ws.merge_cells(f"A{r1}:G{r2}")
		ws.merge_cells(f"H{r1}:I{r2}")
		ws.merge_cells(f"J{r1}:N{r2}")
		ws.merge_cells(f"O{r1}:Z{r2}"); ws[f"O{r1}"] = label
		style_range(ws, f"A{r1}:G{r2}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"H{r1}:I{r2}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_pct)
		style_range(ws, f"J{r1}:N{r2}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"O{r1}:Z{r2}", font=font_reg, border=border_thin, alignment=align_r)

	ws.merge_cells("A24:G24")
	ws.merge_cells("H24:R24")
	ws.merge_cells("S24:Z24"); ws["S24"] = "المجموع"
	style_range(ws, "A24:G24", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "H24:Z24", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c)

	# SECTION 2: TFP (Rows 26-29)
	ws.merge_cells("A26:Z26"); ws["A26"] = "الأداء على التكوين المهني"
	style_range(ws, "A26:Z26", font=font_sec, alignment=align_r)

	for r, label in [(27, "- الصناعات المعملية"), (28, "- الأنشطة الأخرى")]:
		ws.merge_cells(f"A{r}:G{r}")
		ws.merge_cells(f"H{r}:I{r}")
		ws.merge_cells(f"J{r}:N{r}")
		ws.merge_cells(f"O{r}:Z{r}"); ws[f"O{r}"] = label
		style_range(ws, f"A{r}:G{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"H{r}:I{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_pct)
		style_range(ws, f"J{r}:N{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"O{r}:Z{r}", font=font_reg, border=border_thin, alignment=align_r)

	ws.merge_cells("A29:G29")
	ws.merge_cells("H29:R29")
	ws.merge_cells("S29:Z29"); ws["S29"] = "المجموع"
	style_range(ws, "A29:G29", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "H29:Z29", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c)

	# SECTION 3: FOPROLOS (Rows 30-31)
	ws.merge_cells("A30:Z30"); ws["A30"] = "المساهمة في صندوق النهوض بالمسكن لفائدة الأجراء"
	style_range(ws, "A30:Z30", font=font_sec, alignment=align_r)

	ws.merge_cells("A31:G31")
	ws.merge_cells("H31:I31")
	ws.merge_cells("J31:N31")
	ws.merge_cells("O31:Z31"); ws["O31"] = "اساس المساهمة"
	style_range(ws, "A31:G31", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "H31:I31", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_pct)
	style_range(ws, "J31:N31", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "O31:Z31", font=font_reg, border=border_thin, alignment=align_r)

	# SECTION 4: TVA (Rows 33-48) + CARRYFORWARD (Rows 50-52)
	ws.merge_cells("A33:Z33"); ws["A33"] = "الأداء على القيمة المضافة (أ.ق.م)"
	style_range(ws, "A33:Z33", font=font_sec, alignment=align_r)

	ws.merge_cells("A34:D36")
	ws.merge_cells("P34:Z36"); ws["P34"] = "1- رقم المعاملات الخاضع للأداء على ق م"
	for r in (34, 35, 36):
		ws.merge_cells(f"E{r}:H{r}")
		ws.merge_cells(f"I{r}:J{r}")
		ws.merge_cells(f"K{r}:O{r}")
		style_range(ws, f"E{r}:H{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"I{r}:J{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_pct)
		style_range(ws, f"K{r}:O{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "A34:D36", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "P34:Z36", font=font_reg, border=border_thin, alignment=align_r)

	vat_labels = [
		(37, "2- شراء معدات خاضعة لـ.أ.ق.م :"),
		(38, "   محلية"),
		(39, "   موردة"),
		(40, "3- شراءات أخرى :"),
		(41, "   محلية"),
		(42, "   موردة"),
		(43, "3- طروحات أخرى :"),
		(44, "أ.ق.م. المستوجب على المبالغ التي"),
		(45, "تساوي أو تفوق 1000 دينار"),
		(46, "4- التعديلات :"),
		(47, "   - طرح إضافي (مبرر)"),
	]
	for r, label in vat_labels:
		ws.merge_cells(f"A{r}:D{r}")
		ws.merge_cells(f"E{r}:H{r}")
		ws.merge_cells(f"I{r}:J{r}")
		ws.merge_cells(f"K{r}:O{r}")
		ws.merge_cells(f"P{r}:Z{r}"); ws[f"P{r}"] = label
		style_range(ws, f"A{r}:H{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"I{r}:J{r}", font=font_reg, border=border_thin, alignment=align_c)
		style_range(ws, f"K{r}:O{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"P{r}:Z{r}", font=font_reg, border=border_thin, alignment=align_r)

	ws.merge_cells("A48:D48")
	ws.merge_cells("E48:H48")
	ws.merge_cells("I48:P48")
	ws.merge_cells("Q48:Z48"); ws["Q48"] = "المجموع"
	style_range(ws, "A48:H48", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "I48:Z48", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c)

	carry_labels = [
		(50, "الباقي : (ب) مستوجب أو (ف) فائض (II) - I"),
		(51, "الفائض من الشهر السابق"),
		(52, "الباقي : (ب) مستوجب أو (ف) فائض"),
	]
	for r, label in carry_labels:
		ws.merge_cells(f"A{r}:F{r}")
		ws.merge_cells(f"G{r}:L{r}")
		ws.merge_cells(f"M{r}:N{r}")
		ws.merge_cells(f"O{r}:P{r}")
		ws.merge_cells(f"Q{r}:Z{r}"); ws[f"Q{r}"] = label
		style_range(ws, f"G{r}:L{r}", font=font_bold if r != 51 else font_reg, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"O{r}:P{r}", font=font_bold, border=border_thin, alignment=align_c)
		style_range(ws, f"Q{r}:Z{r}", font=font_reg, alignment=align_r)
	apply_box_border(ws, "A50:Z52", "thin")

	ws.row_breaks.append(Break(id=52))

	# PAGE 2: OTHER INFORMATION (Rows 54-60)
	ws.merge_cells("A54:Z54"); ws["A54"] = "إرشـــــادات أخـــــــرى"
	style_range(ws, "A54:Z54", font=font_sec, alignment=align_r)

	ws.merge_cells("A55:E56")
	ws.merge_cells("F55:L56"); ws["F55"] = "أ.ق.م. القابل للطرح (د)"
	ws.merge_cells("M55:R56"); ws["M55"] = "المبلغ (د)"
	ws.merge_cells("S55:Z56"); ws["S55"] = "البيـــــــــــــــانات"
	style_range(ws, "A55:Z56", font=font_hdr, fill=fill_hdr, border=border_thin, alignment=align_c)

	info_labels = [
		(57, "شراءات معفـــــاة", "0"),
		(58, "تصدير بضائع و خدمات (2)", "General"),
		(59, "بيوعات بتأجيل توظيف أ.ق.م. (2)", fmt_tnd),
		(60, "رقم المعاملات المعفى من أ.ق.م. (2)", fmt_tnd),
	]
	for r, label, nf in info_labels:
		ws.merge_cells(f"A{r}:E{r}")
		ws.merge_cells(f"F{r}:L{r}")
		ws.merge_cells(f"M{r}:R{r}")
		ws.merge_cells(f"S{r}:Z{r}"); ws[f"S{r}"] = label
		style_range(ws, f"A{r}:L{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"M{r}:R{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=nf)
		style_range(ws, f"S{r}:Z{r}", font=font_reg, border=border_thin, alignment=align_r)

	# OTHER TURNOVER TAXES (Rows 62-66)
	ws.merge_cells("A62:Z62"); ws["A62"] = "معاليم أخرى على رقم المعاملات :"
	style_range(ws, "A62:Z62", font=font_sec, alignment=align_r)

	ws.merge_cells("A63:D63")
	ws.merge_cells("E63:G63"); ws["E63"] = "النسبة"
	ws.merge_cells("H63:N63"); ws["H63"] = "الأساس (د)"
	ws.merge_cells("O63:Z63"); ws["O63"] = "المعلـــــــــــــــــوم"
	style_range(ws, "A63:Z63", font=font_hdr, fill=fill_hdr, border=border_thin, alignment=align_c)

	other_tax_labels = [
		(64, "1- استخلاصات لفائدة صندوق تنمية القدرة التنافسية الصناعية (*)"),
		(65, "12- أتوات الدعم لفائدة الصندوق العام للتعويض"),
		(66, "15- معلوم لفائدة صندوق دعم الصحة العمومية"),
	]
	for r, label in other_tax_labels:
		ws.merge_cells(f"A{r}:D{r}")
		ws.merge_cells(f"E{r}:G{r}")
		ws.merge_cells(f"H{r}:N{r}")
		ws.merge_cells(f"O{r}:Z{r}"); ws[f"O{r}"] = label
		style_range(ws, f"A{r}:D{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"E{r}:G{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_pct)
		style_range(ws, f"H{r}:N{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"O{r}:Z{r}", font=font_reg, border=border_thin, alignment=align_r)

	# STAMP DUTY (Rows 68-70)
	ws.merge_cells("A68:Z68"); ws["A68"] = "معلوم الطابع الجبائي :"
	style_range(ws, "A68:Z68", font=font_sec, alignment=align_r)

	ws.merge_cells("A69:D69")
	ws.merge_cells("E69:G69"); ws["E69"] = "العدد"
	ws.merge_cells("H69:N69")
	ws.merge_cells("O69:Z69"); ws["O69"] = "نوع الوثيقة"
	style_range(ws, "A69:D69", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "E69:G69", font=font_reg, border=border_thin, alignment=align_c)
	style_range(ws, "H69:N69", font=font_reg, border=border_thin, alignment=align_c, num_format="0")
	style_range(ws, "O69:Z69", font=font_reg, border=border_thin, alignment=align_c)

	ws.merge_cells("A70:D70")
	ws.merge_cells("E70:Z70"); ws["E70"] = "المجموع"
	style_range(ws, "A70:D70", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "E70:Z70", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c)

	# TCL (Rows 72-75)
	ws.merge_cells("A72:Z72"); ws["A72"] = "المعلوم على المؤسسات :"
	style_range(ws, "A72:Z72", font=font_sec, alignment=align_r)

	for r, label in [(73, "رقم المعاملات المحلي الخام"), (74, "رقم المعاملات عند التصدير أو المنتفعة بنظام جبائي")]:
		ws.merge_cells(f"A{r}:D{r}")
		ws.merge_cells(f"E{r}:G{r}")
		ws.merge_cells(f"H{r}:M{r}")
		ws.merge_cells(f"N{r}:Z{r}"); ws[f"N{r}"] = label
		style_range(ws, f"A{r}:D{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"E{r}:G{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_pct1)
		style_range(ws, f"H{r}:M{r}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)
		style_range(ws, f"N{r}:Z{r}", font=font_reg, border=border_thin, alignment=align_r)

	ws.merge_cells("A75:D75")
	ws.merge_cells("E75:Z75"); ws["E75"] = "المجموع"
	style_range(ws, "A75:D75", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c, num_format=fmt_tnd)
	style_range(ws, "E75:Z75", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c)

	# SUMMARY TABLE (Rows 76-89)
	ws.merge_cells("A76:Z76"); ws["A76"] = "خلاصة اللأداءات و المعاليم الواجب دفعها ( خاص بالإدارة)"
	style_range(ws, "A76:Z76", font=font_sec, alignment=align_c)

	ws.merge_cells("A77:C78"); ws["A77"] = "المجموع"
	ws.merge_cells("D77:G78"); ws["D77"] = "خطايا التأخير"
	ws.merge_cells("H77:K78"); ws["H77"] = "الأداء المستوجب"
	ws.merge_cells("L77:O78"); ws["L77"] = "الطرح (الأداء المدفوع II)"
	ws.merge_cells("P77:S78"); ws["P77"] = "مبلغ أصل الأداء"
	ws.merge_cells("T77:Z78"); ws["T77"] = "الضريبة أو المعلوم"
	style_range(ws, "A77:Z78", font=font_hdr, fill=fill_hdr, border=border_thin, alignment=align_c)

	summary_labels = [
		(79, 79, "الخصم من المورد"),
		(80, 80, "الأداء على التكوين المهني"),
		(81, 82, "المساهمة في صندوق النهوض بالمسكن لفائدة الأجراء"),
		(83, 83, "الأداء على القيمة المضافة"),
		(84, 84, "معاليم أخرى على رقم المعاملات"),
		(85, 85, "معاليم الطابع الجبائي"),
		(86, 87, "المعلوم على المؤسسات ذات الصبغة الصناعية أو التجارية أو المهنية"),
		(88, 88, "معلوم الإجازة"),
	]
	for r1, r2, label in summary_labels:
		for col_rng in (f"A{r1}:C{r2}", f"D{r1}:G{r2}", f"H{r1}:K{r2}", f"L{r1}:O{r2}", f"P{r1}:S{r2}", f"T{r1}:Z{r2}"):
			ws.merge_cells(col_rng)
		ws[f"T{r1}"] = label
		style_range(ws, f"A{r1}:Z{r2}", font=font_reg, border=border_thin, alignment=align_c, num_format=fmt_tnd)

	for col_rng in ("A89:C89", "D89:G89", "H89:K89", "L89:O89", "P89:S89", "T89:Z89"):
		ws.merge_cells(col_rng)
	ws["T89"] = "المجمــــــوع"
	style_range(ws, "A89:Z89", font=font_bold, fill=fill_total, border=border_thin, alignment=align_c, num_format=fmt_tnd)

	# ADMINISTRATIVE FOOTER (Rows 91-96)
	ws.merge_cells("E92:F93"); ws["E92"] = "في"
	ws.merge_cells("G92:K93")
	ws.merge_cells("M91:M93")
	ws.merge_cells("N92:Q92"); ws["N92"] = "رمز الدفع (3)"
	ws.merge_cells("R91:R93"); ws.merge_cells("S91:S93"); ws.merge_cells("T91:T93")
	ws.merge_cells("U92:V92"); ws["U92"] = "المعرف"
	ws.merge_cells("W92:Z92")

	ws.merge_cells("S94:T94"); ws["S94"] = "السنة"
	ws.merge_cells("V94:W94"); ws["V94"] = "الشهر"
	ws.merge_cells("Y94:Z94"); ws["Y94"] = "اليوم"
	ws.merge_cells("Q95:S95"); ws.merge_cells("V95:W95"); ws.merge_cells("Y95:Z95")
	ws.merge_cells("S96:W96"); ws["S96"] = "طابع القباضة"

	style_range(ws, "A91:Z96", font=font_reg, alignment=align_c)
	for rng in ("E92:F93", "G92:K93", "M91:M93", "R91:R93", "S91:S93", "T91:T93", "Q95:S95", "V95:W95", "Y95:Z95"):
		style_range(ws, rng, border=border_thin)
	apply_box_border(ws, "A91:Z96", "thin")

	# PRINT / PDF SETTINGS & PAGINATION
	ws.print_area = "A1:Z96"
	ws.print_options.gridLines = False
	ws.print_options.horizontalCentered = True
	ws.print_options.verticalCentered = False

	ws.page_setup.paperSize = ws.PAPERSIZE_A4
	ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
	ws.page_setup.scale = 100

	ws.page_margins.left = 0.35
	ws.page_margins.right = 0.35
	ws.page_margins.top = 0.50
	ws.page_margins.bottom = 0.55
	ws.page_margins.header = 0.20
	ws.page_margins.footer = 0.25

	ws.oddFooter.center.text = "&P / &N"
	ws.oddFooter.center.size = 9
	ws.oddFooter.center.font = "Arial"

	return ws

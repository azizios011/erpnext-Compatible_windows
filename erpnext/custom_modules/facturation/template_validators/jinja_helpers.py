# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Shared Jinja filters and helper functions for Facturation templates.

This module is frappe-free by design so the exact same implementation runs in:
1. the validator's sandboxed subprocess (_sandbox_runner.py)
2. Frappe's own Jinja environment (registered via erpnext/hooks.py).
"""

import hashlib
import re

from markupsafe import Markup

_FR_UNITS = (
	"",
	"Un",
	"Deux",
	"Trois",
	"Quatre",
	"Cinq",
	"Six",
	"Sept",
	"Huit",
	"Neuf",
	"Dix",
	"Onze",
	"Douze",
	"Treize",
	"Quatorze",
	"Quinze",
	"Seize",
	"Dix-Sept",
	"Dix-Huit",
	"Dix-Neuf",
)

_FR_TENS = (
	"",
	"Dix",
	"Vingt",
	"Trente",
	"Quarante",
	"Cinquante",
	"Soixante",
	"Soixante",
	"Quatre-Vingt",
	"Quatre-Vingt",
)


def _to_float(value) -> float | None:
	if value is None or value == "":
		return None
	if isinstance(value, bool):
		return None
	if isinstance(value, (int, float)):
		return float(value)
	text = str(value).strip().replace("\u00a0", "").replace(" ", "")
	if "," in text and "." in text:
		if text.rfind(",") > text.rfind("."):
			text = text.replace(".", "").replace(",", ".")
		else:
			text = text.replace(",", "")
	elif "," in text:
		text = text.replace(",", ".")
	try:
		return float(text)
	except (TypeError, ValueError):
		return None


def money(value) -> str:
	"""money: 3 decimals, dot decimal, no grouping (e.g. 1234.567)."""
	if value is None or value == "":
		return ""
	number_val = _to_float(value)
	if number_val is None:
		return str(value)
	return f"{number_val:.3f}"


def fmt_tnd(value, thousands_sep: str = " ", decimal_sep: str = ",") -> str:
	"""fmt_tnd: Tunisian 3-decimal currency format (e.g. '1 234,567')."""
	if value is None or value == "":
		return ""
	number_val = _to_float(value)
	if number_val is None:
		return str(value)
	sign = "-" if number_val < 0 else ""
	abs_val = abs(number_val)
	fixed = f"{abs_val:.3f}"
	int_part, dec_part = fixed.split(".")
	grouped = re.sub(r"\B(?=(\d{3})+(?!\d))", thousands_sep, int_part)
	return f"{sign}{grouped}{decimal_sep}{dec_part}"


def number(value) -> str:
	"""number: thousands-free, up to 3 decimals, trailing zeros trimmed."""
	if value is None or value == "":
		return ""
	number_val = _to_float(value)
	if number_val is None:
		return str(value)
	if number_val == int(number_val):
		return str(int(number_val))
	return f"{number_val:.3f}".rstrip("0").rstrip(".")


def date_fr(value) -> str:
	"""date_fr: ISO date (YYYY-MM-DD...) becomes DD/MM/YYYY; else pass through."""
	if value is None:
		return ""
	text = str(value).strip()
	match = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s].*)?$", text)
	if match:
		return f"{match.group(3)}/{match.group(2)}/{match.group(1)}"
	return text


def _under_100(x: int) -> str:
	if x < 20:
		return _FR_UNITS[x]
	t, u = divmod(x, 10)
	if t in (7, 9):
		sep = " et " if (t == 7 and u == 1) else "-"
		return f"{_FR_TENS[t]}{sep}{_FR_UNITS[10 + u]}"
	if t == 8:
		return "Quatre-Vingts" if u == 0 else f"Quatre-Vingt-{_FR_UNITS[u]}"
	if u == 0:
		return _FR_TENS[t]
	if u == 1:
		return f"{_FR_TENS[t]} et Un"
	return f"{_FR_TENS[t]}-{_FR_UNITS[u]}"


def _under_1000(x: int) -> str:
	h, r = divmod(x, 100)
	parts = []
	if h == 1:
		parts.append("Cent")
	elif h > 1:
		parts.append(f"{_FR_UNITS[h]} Cent{'s' if r == 0 else ''}")
	if r > 0:
		parts.append(_under_100(r))
	return " ".join(parts)


def _int_to_french(n: int) -> str:
	if n == 0:
		return "Zéro"
	parts = []
	billions, rem = divmod(n, 1_000_000_000)
	millions, rem = divmod(rem, 1_000_000)
	thousands, units = divmod(rem, 1000)
	if billions:
		parts.append("Un Milliard" if billions == 1 else f"{_under_1000(billions)} Milliards")
	if millions:
		parts.append("Un Million" if millions == 1 else f"{_under_1000(millions)} Millions")
	if thousands:
		parts.append("Mille" if thousands == 1 else f"{_under_1000(thousands)} Mille")
	if units:
		parts.append(_under_1000(units))
	return " ".join(parts)


def amount_words(value, currency: str = "dinar", upper: bool = False) -> str:
	"""amount_words: convert a TND amount into French words (Dinars + Millimes)."""
	number_val = _to_float(value)
	if number_val is None:
		return ""
	abs_val = abs(number_val)
	total_millimes = int(round(abs_val * 1000))
	dinars, millimes = divmod(total_millimes, 1000)

	unit_singular = (currency or "dinar").strip().rstrip("s").capitalize()
	unit_plural = f"{unit_singular}s"
	dinar_label = unit_plural if dinars > 1 else unit_singular
	out = f"{_int_to_french(dinars)} {dinar_label}"
	if millimes > 0:
		millime_label = "Millimes" if millimes > 1 else "Millime"
		out = f"{out} et {_int_to_french(millimes)} {millime_label}"
	if number_val < 0:
		out = f"Moins {out}"
	return out.upper() if upper else out


def split_rib(value) -> dict:
	"""split_rib: split a 20-digit Tunisian RIB into bank(2), branch(3),
	account(13), key(2), digits(20), groups, and formatted."""
	digits_only = re.sub(r"\D", "", str(value or ""))
	padded = digits_only[:20].ljust(20, " ")
	bank = padded[0:2].strip()
	branch = padded[2:5].strip()
	account = padded[5:18].strip()
	key = padded[18:20].strip()
	digits = [ch if ch.isdigit() else "" for ch in padded]
	groups = [bank, branch, account, key]
	formatted = " ".join(part for part in groups if part)
	return {
		"bank": bank,
		"branch": branch,
		"account": account,
		"key": key,
		"groups": groups,
		"digits": digits,
		"raw": digits_only[:20],
		"formatted": formatted,
	}


def qr_svg(value, size: int = 64) -> Markup:
	"""qr_svg: inline SVG QR code for a text payload (offline, zero network)."""
	payload = str(value or "").strip()
	if not payload:
		return Markup("")
	size_px = max(int(size or 64), 24)
	try:
		import qrcode
		import qrcode.image.svg

		qr = qrcode.QRCode(border=1, box_size=4)
		qr.add_data(payload)
		qr.make(fit=True)
		matrix = qr.get_matrix()
		n = len(matrix)
		rects = [
			f'<rect x="{x}" y="{y}" width="1" height="1" fill="#111827"/>'
			for y, row in enumerate(matrix)
			for x, cell in enumerate(row)
			if cell
		]
		return Markup(
			f'<svg xmlns="http://www.w3.org/2000/svg" width="{size_px}" height="{size_px}" '
			f'viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
			f'<rect width="{n}" height="{n}" fill="#ffffff"/>{"".join(rects)}</svg>'
		)
	except Exception:  # noqa: BLE001 — fallback deterministic SVG matrix
		n = 29
		rects = []
		for ox, oy in ((0, 0), (n - 7, 0), (0, n - 7)):
			rects.append(f'<rect x="{ox}" y="{oy}" width="7" height="7" fill="#111827"/>')
			rects.append(f'<rect x="{ox + 1}" y="{oy + 1}" width="5" height="5" fill="#ffffff"/>')
			rects.append(f'<rect x="{ox + 2}" y="{oy + 2}" width="3" height="3" fill="#111827"/>')
		digest = hashlib.sha256(payload.encode("utf-8")).digest()
		for y in range(n):
			for x in range(n):
				if (x < 8 and y < 8) or (x >= n - 8 and y < 8) or (x < 8 and y >= n - 8):
					continue
				bit_idx = (y * n + x) % (len(digest) * 8)
				if (digest[bit_idx // 8] >> (bit_idx % 8)) & 1:
					rects.append(f'<rect x="{x}" y="{y}" width="1" height="1" fill="#111827"/>')
		return Markup(
			f'<svg xmlns="http://www.w3.org/2000/svg" width="{size_px}" height="{size_px}" '
			f'viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
			f'<rect width="{n}" height="{n}" fill="#ffffff"/>{"".join(rects)}</svg>'
		)


def barcode_svg(value, width: int = 240, height: int = 36) -> Markup:
	"""barcode_svg: inline SVG barcode for a serial/code string (offline)."""
	payload = str(value or "").strip()
	if not payload:
		return Markup("")
	w_px = max(int(width or 240), 60)
	h_px = max(int(height or 36), 16)
	bars = []
	x = 4.0
	bars.append(f'<rect x="{x}" y="0" width="2" height="{h_px}" fill="#111827"/>')
	x += 4.0
	bars.append(f'<rect x="{x}" y="0" width="1.5" height="{h_px}" fill="#111827"/>')
	x += 4.0
	for ch in payload:
		code = ord(ch)
		w1 = (code % 3) + 1.5
		g1 = ((code >> 1) % 3) + 1.5
		w2 = ((code >> 2) % 3) + 1.5
		g2 = ((code >> 3) % 2) + 2.0
		w3 = ((code >> 4) % 2) + 1.5
		bars.append(f'<rect x="{x}" y="0" width="{w1}" height="{h_px - 2}" fill="#111827"/>')
		x += w1 + g1
		bars.append(f'<rect x="{x}" y="0" width="{w2}" height="{h_px - 2}" fill="#111827"/>')
		x += w2 + g2
		bars.append(f'<rect x="{x}" y="0" width="{w3}" height="{h_px - 2}" fill="#111827"/>')
		x += w3 + 2.5
	bars.append(f'<rect x="{x}" y="0" width="2" height="{h_px}" fill="#111827"/>')
	x += 4.0
	bars.append(f'<rect x="{x}" y="0" width="1.5" height="{h_px}" fill="#111827"/>')
	vw = max(int(x + 6), 120)
	return Markup(
		f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_px}" height="{h_px}" '
		f'viewBox="0 0 {vw} {h_px}" preserveAspectRatio="none">{"".join(bars)}</svg>'
	)


def asset_uri(value) -> str:
	"""asset_uri: keep safe data:image/ URIs, reject external URLs, and resolve
	local Frappe file paths into data: URIs when running inside a Frappe site."""
	url = str(value or "").strip()
	if not url:
		return ""
	lower = url.lower()
	if lower.startswith("data:image/"):
		return url
	if lower.startswith(("http://", "https://", "//", "ftp:", "ws:", "data:application")):
		return ""
	if url.startswith(("/files/", "/private/files/")):
		try:
			import base64
			import mimetypes
			import os
			import frappe

			if getattr(frappe.local, "site", None):
				file_path = frappe.utils.file_manager.get_file_path(url)
				if file_path and os.path.isfile(file_path):
					mime, _ = mimetypes.guess_type(file_path)
					if mime and mime.startswith("image/"):
						with open(file_path, "rb") as handle:
							encoded = base64.b64encode(handle.read()).decode("ascii")
						return f"data:{mime};base64,{encoded}"
		except Exception:  # noqa: BLE001 — fallback cleanly outside Frappe
			return ""
	return url


JINJA_FILTERS = {
	"money": money,
	"fmt_tnd": fmt_tnd,
	"number": number,
	"date_fr": date_fr,
	"amount_words": amount_words,
	"split_rib": split_rib,
	"qr_svg": qr_svg,
	"barcode_svg": barcode_svg,
	"asset_uri": asset_uri,
}

JINJA_GLOBALS = dict(JINJA_FILTERS)


def register_jinja(environment) -> None:
	"""Register all Facturation helpers on a Jinja environment."""
	environment.filters.update(JINJA_FILTERS)
	environment.globals.update(JINJA_GLOBALS)

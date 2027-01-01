<!-- Native, light-themed Island PDF Document Preview for the Grand Livre.
     Renders A4 Portrait Grand Livre pages directly from
     erpnext.custom_modules.reports.grand_livre_api.get_grand_livre_sheet
     with instant browser print and vector PDF download (no LibreOffice needed). -->
<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { Button } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	filters: { type: Object, required: true },
	columnQuery: { type: Object, default: () => ({}) },
	reloadToken: { type: Number, default: 0 },
});

const emit = defineEmits(["open-entry", "download-pdf-fallback"]);

const SHEET_API = "erpnext.custom_modules.reports.grand_livre_api.get_grand_livre_sheet";
const RENDER_API = "erpnext.custom_modules.reports.grand_livre_api.render_grand_livre_html";
const FORMATS_API = "erpnext.custom_modules.reports.grand_livre_api.get_ledger_print_formats";
const PDF_API = "erpnext.custom_modules.reports.grand_livre_api.download_grand_livre_pdf";
const DEFAULT_COL_WIDTHS = [10.5, 5.5, 15.0, 22.0, 4.5, 14.5, 12.5, 12.5, 13.5];

const NUMBER_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});

function fmt(val) {
	if (val === null || val === undefined || val === "") return "";
	const n = parseFloat(val);
	return Number.isFinite(n) ? NUMBER_FMT.format(n) : "";
}

const loading = ref(false);
const downloading = ref(false);
const error_text = ref("");
const sheet_page = ref(1);
const zoom_pct = ref(100);
const stage_ref = ref(null);
const custom_iframe_ref = ref(null);
const print_formats = ref([]);
const selected_print_format = ref("");
const active_print_format_title = ref("");
const custom_html = ref("");
const use_custom_template = ref(false);

const doc_data = reactive({
	col_widths: [...DEFAULT_COL_WIDTHS],
	pages: [],
	total_pages: 1,
	sheet_page: 1,
	total_sheet_views: 1,
	page_range_start: 1,
	page_range_end: 1,
	total_accounts: 0,
	total_entries: 0,
	totals: { total_debit: 0, total_credit: 0, solde: 0, balanced: true },
	company: { name: "" },
	period: { from_date: "", to_date: "" },
});

const col_pct_widths = computed(() => {
	const widths = doc_data.col_widths?.length === 9 ? doc_data.col_widths : DEFAULT_COL_WIDTHS;
	const total = widths.reduce((sum, w) => sum + w, 0) || 110.5;
	return widths.map((w) => `${((w / total) * 100).toFixed(3)}%`);
});

const paper_style = computed(() => {
	const scale = zoom_pct.value / 100;
	return {
		width: `${Math.round(794 * scale)}px`,
		minHeight: `${Math.round(1123 * scale)}px`,
		padding: `${Math.round(22 * scale)}px ${Math.round(24 * scale)}px`,
		fontSize: `${(10.5 * scale).toFixed(2)}px`,
	};
});

function split_page_rows(rows) {
	const list = rows || [];
	const footer = list.filter((r) => r.kind === "reporter" || r.kind === "footer");
	const body = list.filter((r) => r.kind !== "reporter" && r.kind !== "footer");
	while (body.length && body[body.length - 1].kind === "gap") {
		body.pop();
	}
	return { body, footer };
}

async function load_print_formats() {
	try {
		const rows = (await frappe.xcall(FORMATS_API)) || [];
		print_formats.value = Array.isArray(rows) ? rows : [];
	} catch {
		print_formats.value = [];
	}
}

function on_print_format_change() {
	sheet_page.value = 1;
	load_pdf_pages(1);
}

function open_print_formats_studio() {
	frappe.set_route("print-formats-view");
}

function apply_meta_fields(res) {
	doc_data.total_pages = res.total_pages || 1;
	doc_data.sheet_page = res.sheet_page || 1;
	sheet_page.value = doc_data.sheet_page;
	doc_data.total_sheet_views = res.total_sheet_views || 1;
	doc_data.page_range_start = res.page_range_start || 1;
	doc_data.page_range_end = res.page_range_end || 1;
	doc_data.total_accounts = res.total_accounts || 0;
	doc_data.total_entries = res.total_entries || 0;
	doc_data.totals = res.totals || { total_debit: 0, total_credit: 0, solde: 0, balanced: true };
	doc_data.company = res.company || { name: "" };
	doc_data.period = res.period || { from_date: "", to_date: "" };
}

let load_seq = 0;
async function load_pdf_pages(target_page = sheet_page.value) {
	const seq = ++load_seq;
	loading.value = true;
	error_text.value = "";
	const common_args = {
		filters: JSON.stringify({ ...(props.filters || {}) }),
		column_query: JSON.stringify({ ...(props.columnQuery || {}) }),
		sheet_page: target_page,
		pages_per_view: 10,
	};
	try {
		if (selected_print_format.value !== "__builtin__") {
			const rendered =
				(await frappe.xcall(RENDER_API, {
					...common_args,
					print_format: selected_print_format.value || "",
				})) || {};
			if (seq !== load_seq) return;
			if (!rendered.use_builtin && rendered.html) {
				use_custom_template.value = true;
				custom_html.value = rendered.html;
				active_print_format_title.value = rendered.print_format_title || "";
				apply_meta_fields(rendered);
				return;
			}
		}
		use_custom_template.value = false;
		custom_html.value = "";
		active_print_format_title.value = "";
		const res = (await frappe.xcall(SHEET_API, common_args)) || {};
		if (seq !== load_seq) return;
		doc_data.col_widths = res.col_widths || [...DEFAULT_COL_WIDTHS];
		doc_data.pages = res.pages || [];
		apply_meta_fields(res);
	} catch (err) {
		if (seq !== load_seq) return;
		error_text.value = err?.message || __("Impossible de charger l'apercu PDF du Grand Livre.");
	} finally {
		if (seq === load_seq) loading.value = false;
	}
}

function goto_sheet_view(next_page) {
	const target = Math.max(1, Math.min(next_page, doc_data.total_sheet_views || 1));
	if (target === sheet_page.value) return;
	sheet_page.value = target;
	load_pdf_pages(target);
}

function on_entry_dblclick(row) {
	if (row?.source_entry_doctype && row?.source_entry) {
		emit("open-entry", row, "inspect");
	}
}

function print_pages() {
	if (use_custom_template.value && custom_iframe_ref.value?.contentWindow) {
		custom_iframe_ref.value.contentWindow.focus();
		custom_iframe_ref.value.contentWindow.print();
		return;
	}
	const stage = stage_ref.value;
	if (!stage) return;
	const sheets = stage.querySelectorAll(".gl-pdf-paper");
	if (!sheets.length) return;

	const iframe = document.createElement("iframe");
	iframe.style.position = "fixed";
	iframe.style.right = "0";
	iframe.style.bottom = "0";
	iframe.style.width = "0";
	iframe.style.height = "0";
	iframe.style.border = "0";
	document.body.appendChild(iframe);

	const html_pages = Array.from(sheets)
		.map((el) => `<div class="gl-print-sheet">${el.innerHTML}</div>`)
		.join("");

	const doc = iframe.contentWindow.document;
	doc.open();
	doc.write(`<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<title>Grand Livre</title>
<style>
@page { size: A4 portrait; margin: 6mm; }
* { box-sizing: border-box; }
body { margin: 0; font-family: Arial, "Helvetica Neue", sans-serif; color: #000; font-size: 9.5pt; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.gl-print-sheet { display: flex; flex-direction: column; justify-content: space-between; min-height: 282mm; page-break-after: always; }
.gl-print-sheet:last-child { page-break-after: auto; }
.gl-pdf-table { width: 100%; table-layout: fixed; border-collapse: collapse; }
.gl-pdf-cell { padding: 2px 4px; vertical-align: middle; overflow: hidden; }
.gl-pdf-box { border: 1px solid #334155; }
.gl-pdf-company { font-weight: 700; font-size: 10pt; text-align: left; }
.gl-pdf-title { font-size: 18pt; color: #000080; text-align: center; }
.gl-pdf-period { font-weight: 700; font-size: 10pt; text-align: center; white-space: pre-line; }
.gl-pdf-gap { height: 6px; padding: 0; }
.gl-pdf-acc-name { font-style: italic; font-size: 10.5pt; text-align: left; background: #fafcff; }
.gl-pdf-hdr-navy { color: #000080; text-align: center; background: #f8fafc; }
.gl-pdf-hdr-black { color: #000000; text-align: center; background: #f8fafc; }
.gl-pdf-center { text-align: center; }
.gl-pdf-left { text-align: left; }
.gl-pdf-right { text-align: right; }
.gl-pdf-wrap { white-space: normal; word-break: break-word; line-height: 1.25; }
.gl-pdf-ref { font-size: 8.2pt; white-space: normal; word-break: break-word; }
.gl-pdf-num { font-variant-numeric: tabular-nums; white-space: nowrap; }
.gl-pdf-total-lbl { font-weight: 700; font-style: italic; font-size: 9pt; white-space: pre-line; text-align: left; }
.gl-pdf-total-num { font-weight: 700; font-size: 9.2pt; text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.gl-pdf-reporter { background: #b8b8e6; }
.gl-pdf-footer-left { font-size: 8.5pt; text-align: left; color: #334155; padding-top: 4px; }
.gl-pdf-footer-page { font-size: 8.5pt; font-weight: 700; text-align: right; padding-top: 4px; }
</style>
</head>
<body>${html_pages}</body>
</html>`);
	doc.close();
	iframe.contentWindow.focus();
	setTimeout(() => {
		iframe.contentWindow.print();
		setTimeout(() => iframe.remove(), 1500);
	}, 150);
}

async function download_pdf() {
	downloading.value = true;
	try {
		const res =
			(await frappe.xcall(PDF_API, {
				filters: JSON.stringify({ ...(props.filters || {}) }),
				column_query: JSON.stringify({ ...(props.columnQuery || {}) }),
				print_format: selected_print_format.value || "",
			})) || {};
		if (res.fallback) {
			emit("download-pdf-fallback");
			return;
		}
		if (!res.content_base64) {
			frappe.msgprint({ message: __("Impossible de generer le PDF."), indicator: "red" });
			return;
		}
		const binary = atob(res.content_base64);
		const bytes = new Uint8Array(binary.length);
		for (let i = 0; i < binary.length; i += 1) {
			bytes[i] = binary.charCodeAt(i);
		}
		const blob = new Blob([bytes], { type: "application/pdf" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		a.href = url;
		a.download = res.filename || "grand-livre.pdf";
		document.body.appendChild(a);
		a.click();
		a.remove();
		setTimeout(() => URL.revokeObjectURL(url), 5000);
	} catch (err) {
		frappe.msgprint({ message: err?.message || __("La generation du PDF a echoue."), indicator: "red" });
	} finally {
		downloading.value = false;
	}
}

watch(
	() => props.reloadToken,
	() => {
		sheet_page.value = 1;
		load_pdf_pages(1);
	}
);

onMounted(() => {
	load_print_formats();
	load_pdf_pages(1);
});
</script>

<template>
	<div class="gl-pdf-shell">
		<!-- Light Document Viewer Toolbar -->
		<div class="gl-pdf-toolbar">
			<div class="gl-pdf-toolbar-left">
				<span class="gl-pdf-badge">
					<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2">
						<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
						<polyline points="14 2 14 8 20 8" />
					</svg>
					<span>{{ __("PDF · Grand Livre") }}</span>
				</span>

				<span v-if="doc_data.period.from_date" class="gl-pdf-meta">
					{{ doc_data.period.from_date }} &rarr; {{ doc_data.period.to_date }}
				</span>

				<span class="gl-pdf-pill">
					{{ doc_data.total_accounts }} {{ __("comptes") }} &middot; {{ doc_data.total_entries }} {{ __("ecritures") }}
				</span>

				<span v-if="!loading && doc_data.total_entries === 0 && doc_data.total_accounts === 0" class="gl-pdf-empty-hint">
					{{ __("Aucune ecriture pour cette periode") }}
				</span>
			</div>

			<div class="gl-pdf-toolbar-right">
				<div v-if="doc_data.total_sheet_views > 1" class="gl-pdf-pager">
					<button
						type="button"
						class="gl-pdf-nav-btn"
						:disabled="doc_data.sheet_page <= 1 || loading"
						@click="goto_sheet_view(doc_data.sheet_page - 1)"
					>
						&lsaquo;
					</button>
					<span class="gl-pdf-page-lbl">
						{{ __("Pages {0}-{1} / {2}", [doc_data.page_range_start, doc_data.page_range_end, doc_data.total_pages]) }}
					</span>
					<button
						type="button"
						class="gl-pdf-nav-btn"
						:disabled="doc_data.sheet_page >= doc_data.total_sheet_views || loading"
						@click="goto_sheet_view(doc_data.sheet_page + 1)"
					>
						&rsaquo;
					</button>
				</div>

				<div class="gl-pf-picker">
					<select
						v-model="selected_print_format"
						class="gl-pf-select"
						:title="__('Format d\'impression (Reports Print Format)')"
						@change="on_print_format_change"
					>
						<option value="">
							{{ active_print_format_title ? __("Auto ({0})", [active_print_format_title]) : __("Auto (Par défaut)") }}
						</option>
						<option v-for="pf in print_formats" :key="pf.name" :value="pf.name">
							{{ pf.template_title }}{{ pf.ledger_type ? ` · ${pf.ledger_type}` : "" }}{{ pf.is_default ? " ★" : "" }}
						</option>
						<option value="__builtin__">{{ __("Standard (intégré PyMuPDF)") }}</option>
					</select>
					<button type="button" class="gl-pdf-nav-btn" :title="__('Gérer les formats')" @click="open_print_formats_studio">
						&#9998;
					</button>
				</div>

				<div class="gl-zoom-group" :title="__('Zoom')">
					<button
						v-for="z in [75, 90, 100, 115]"
						:key="z"
						type="button"
						class="gl-zoom-btn"
						:class="{ active: zoom_pct === z }"
						@click="zoom_pct = z"
					>
						{{ z }}%
					</button>
				</div>

				<Button variant="subtle" size="sm" :disabled="loading || (!use_custom_template && !doc_data.pages.length) || (use_custom_template && !custom_html)" @click="print_pages">
					{{ __("Imprimer") }}
				</Button>
				<Button variant="subtle" size="sm" :loading="downloading" :disabled="loading" @click="download_pdf">
					{{ __("Telecharger .pdf") }}
				</Button>
				<Button variant="subtle" size="sm" :loading="loading" @click="load_pdf_pages(sheet_page)">
					{{ __("Actualiser") }}
				</Button>
			</div>
		</div>

		<!-- A4 Portrait Light Paper Stage -->
		<div ref="stage_ref" class="gl-pdf-stage">
			<div v-if="loading && !doc_data.pages.length && !custom_html" class="gl-pdf-state text-muted">
				{{ __("Preparation de l'apercu PDF...") }}
			</div>
			<div v-else-if="error_text" class="gl-pdf-state gl-pdf-err">
				<span>{{ error_text }}</span>
				<Button variant="solid" size="sm" @click="load_pdf_pages(sheet_page)">{{ __("Reessayer") }}</Button>
			</div>

			<iframe
				v-else-if="use_custom_template && custom_html"
				ref="custom_iframe_ref"
				class="gl-pdf-custom-frame"
				:title="__('Aperçu Grand Livre')"
				:srcdoc="custom_html"
			/>

			<div v-else class="gl-pdf-pages">
				<div
					v-for="page_obj in doc_data.pages"
					:key="page_obj.page_num"
					class="gl-pdf-paper"
					:style="paper_style"
				>
					<!-- Page Body -->
					<table class="gl-pdf-table">
						<colgroup>
							<col v-for="(w, idx) in col_pct_widths" :key="idx" :style="{ width: w }" />
						</colgroup>
						<tbody>
							<tr
								v-for="row in split_page_rows(page_obj.rows).body"
								:key="`${page_obj.page_num}-b-${row.row_num}`"
								:class="{ 'gl-pdf-row-entry': row.kind === 'entry' }"
								@dblclick="row.kind === 'entry' && on_entry_dblclick(row)"
							>
								<template v-if="row.kind === 'company'">
									<td colspan="3" class="gl-pdf-cell gl-pdf-company">{{ row.company_text }}</td>
									<td v-if="row.show_title" colspan="4" rowspan="4" class="gl-pdf-cell gl-pdf-title">Grand Livre</td>
									<td class="gl-pdf-cell"></td>
									<td class="gl-pdf-cell"></td>
								</template>

								<template v-else-if="row.kind === 'period'">
									<td colspan="9" class="gl-pdf-cell gl-pdf-period">{{ row.text }}</td>
								</template>

								<template v-else-if="row.kind === 'gap'">
									<td colspan="9" class="gl-pdf-cell gl-pdf-gap"></td>
								</template>

								<template v-else-if="row.kind === 'acc_title'">
									<td colspan="6" class="gl-pdf-cell gl-pdf-box gl-pdf-acc-name">{{ row.account_label }}</td>
									<td colspan="2" class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-navy">Mouvements</td>
									<td rowspan="2" class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-navy">Solde</td>
								</template>

								<template v-else-if="row.kind === 'acc_cols'">
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-black">Date</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-black">Mvt</td>
									<td colspan="2" class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-black">Libellé écriture</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-black">Jrn</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-black">Réf.</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-navy">Débit</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-hdr-navy">Crédit</td>
								</template>

								<template v-else-if="row.kind === 'entry'">
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-center">{{ row.date }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-center">{{ row.mvt }}</td>
									<td colspan="2" class="gl-pdf-cell gl-pdf-box gl-pdf-left gl-pdf-wrap">{{ row.libelle }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-center">{{ row.jrn }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-left gl-pdf-ref">{{ row.ref }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-right gl-pdf-num">{{ fmt(row.debit) }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-right gl-pdf-num">{{ fmt(row.credit) }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-right gl-pdf-num">{{ fmt(row.solde) }}</td>
								</template>

								<template v-else-if="row.kind === 'acc_total'">
									<td colspan="6" class="gl-pdf-cell gl-pdf-box gl-pdf-total-lbl">{{ row.label }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-total-num">{{ fmt(row.debit) }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-total-num">{{ fmt(row.credit) }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-total-num">{{ fmt(row.solde) }}</td>
								</template>
							</tr>
						</tbody>
					</table>

					<!-- Pinned Page Footer: "A reporter" + Date de tirage & Page X/Y -->
					<table class="gl-pdf-table gl-pdf-footer-table">
						<colgroup>
							<col v-for="(w, idx) in col_pct_widths" :key="idx" :style="{ width: w }" />
						</colgroup>
						<tbody>
							<tr v-for="frow in split_page_rows(page_obj.rows).footer" :key="`${page_obj.page_num}-f-${frow.row_num}`">
								<template v-if="frow.kind === 'reporter'">
									<td colspan="6" class="gl-pdf-cell gl-pdf-box gl-pdf-reporter gl-pdf-total-lbl">A reporter</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-reporter gl-pdf-total-num">{{ fmt(frow.debit) }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-reporter gl-pdf-total-num">{{ fmt(frow.credit) }}</td>
									<td class="gl-pdf-cell gl-pdf-box gl-pdf-reporter gl-pdf-total-num">{{ fmt(frow.solde) }}</td>
								</template>

								<template v-else-if="frow.kind === 'footer'">
									<td colspan="5" class="gl-pdf-cell gl-pdf-footer-left">Date de tirage {{ frow.generated_at }}</td>
									<td class="gl-pdf-cell"></td>
									<td class="gl-pdf-cell"></td>
									<td colspan="2" class="gl-pdf-cell gl-pdf-footer-page">
										Page {{ frow.page_num }}/{{ frow.total_pages }}
									</td>
								</template>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</div>

		<!-- Bottom Summary Bar -->
		<div class="gl-pdf-bottom">
			<span class="text-muted">
				{{ __("Pages affichees : {0}-{1} / {2}", [doc_data.page_range_start, doc_data.page_range_end, doc_data.total_pages]) }}
			</span>
			<div class="gl-pdf-summary">
				<span>
					{{ __("Total Debit") }}:
					<strong>{{ fmt(doc_data.totals.total_debit) }}</strong>
				</span>
				<span>
					{{ __("Total Credit") }}:
					<strong>{{ fmt(doc_data.totals.total_credit) }}</strong>
				</span>
				<span :class="doc_data.totals.balanced ? 'gl-sum-ok' : 'gl-sum-warn'">
					{{ __("Solde") }}:
					<strong>{{ fmt(doc_data.totals.solde) }}</strong>
				</span>
			</div>
		</div>
	</div>
</template>

<style scoped>
.gl-pdf-shell {
	display: flex;
	flex-direction: column;
	flex: 1 1 auto;
	min-height: 0;
	background: var(--gl-surface, #ffffff);
	border: 1px solid var(--gl-border, #e2e8f0);
	border-radius: 12px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	overflow: hidden;
	color: var(--gl-text, #0f172a);
}

.gl-pdf-toolbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 9px 14px;
	background: var(--gl-surface-alt, rgba(248, 250, 252, 0.75));
	border-bottom: 1px solid var(--gl-border, #e2e8f0);
	font-size: 12px;
}
.gl-pdf-toolbar-left,
.gl-pdf-toolbar-right {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}
.gl-pdf-badge {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	padding: 3px 10px;
	border-radius: 6px;
	background: var(--gl-badge-pdf-bg, #fef2f2);
	color: var(--gl-badge-pdf-fg, #b91c1c);
	border: 1px solid var(--gl-badge-pdf-bd, #fecaca);
	font-weight: 600;
	font-size: 12px;
}
.gl-pdf-meta {
	color: var(--gl-text-muted, #475569);
	font-weight: 500;
}
.gl-pdf-pill {
	padding: 2px 8px;
	border-radius: 999px;
	background: var(--gl-surface-track, #ffffff);
	border: 1px solid var(--gl-border, #e2e8f0);
	color: var(--gl-text-secondary, #475569);
	font-size: 11px;
}
.gl-pdf-empty-hint {
	font-size: 11px;
	color: #b45309;
	background: #fffbeb;
	border: 1px solid #fde68a;
	padding: 2px 8px;
	border-radius: 999px;
}

.gl-pdf-pager {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	background: var(--gl-surface-track, #ffffff);
	border: 1px solid var(--gl-border-input, #cbd5e1);
	border-radius: 5px;
	padding: 1px 4px;
}
.gl-pdf-nav-btn {
	border: 0;
	background: transparent;
	color: var(--gl-text-secondary, #334155);
	cursor: pointer;
	padding: 1px 6px;
	font-size: 13px;
	border-radius: 3px;
}
.gl-pdf-nav-btn:hover:not(:disabled) {
	background: #f1f5f9;
}
.gl-pdf-nav-btn:disabled {
	opacity: 0.35;
	cursor: not-allowed;
}
.gl-pdf-page-lbl {
	font-size: 11px;
	font-weight: 600;
	color: var(--gl-text-secondary, #334155);
	padding: 0 4px;
}

.gl-pf-picker {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	background: var(--gl-surface-track, #ffffff);
	border: 1px solid var(--gl-border-input, #cbd5e1);
	border-radius: 6px;
	padding: 1px 4px;
}
.gl-pf-select {
	border: 0;
	background: transparent;
	color: var(--gl-text-secondary, #334155);
	font-size: 11px;
	font-weight: 500;
	outline: none;
	max-width: 210px;
	padding: 2px 4px;
	cursor: pointer;
}
.gl-pdf-custom-frame {
	width: 100%;
	min-height: 760px;
	height: calc(100vh - 250px);
	border: 1px solid var(--gl-border, #e2e8f0);
	border-radius: 6px;
	background: #ffffff;
	box-shadow: 0 2px 8px rgba(15, 23, 42, 0.08);
}

.gl-zoom-group {
	display: inline-flex;
	align-items: center;
	padding: 2px;
	gap: 2px;
	background: var(--gl-surface-track, #f1f5f9);
	border: 1px solid var(--gl-border, #e2e8f0);
	border-radius: 8px;
}
.gl-zoom-btn {
	border: 0;
	background: transparent;
	padding: 3px 8px;
	border-radius: 6px;
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
	font-size: 11px;
	color: var(--gl-text-muted, #64748b);
	cursor: pointer;
	transition: background-color 0.15s ease, color 0.15s ease;
}
.gl-zoom-btn:hover {
	color: var(--gl-text, #0f172a);
}
.gl-zoom-btn.active {
	background: var(--gl-surface, #ffffff);
	color: var(--gl-text, #0f172a);
	font-weight: 600;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.gl-pdf-stage {
	flex: 1 1 auto;
	min-height: 0;
	overflow: auto;
	background: var(--gl-stage-bg, #e2e8f0);
	padding: 18px 16px;
}
.gl-pdf-state {
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	gap: 10px;
	min-height: 380px;
	background: var(--gl-surface, #ffffff);
	border: 1px solid var(--gl-border, #cbd5e1);
	border-radius: 8px;
}
.gl-pdf-err {
	color: #dc2626;
}

.gl-pdf-pages {
	display: flex;
	flex-direction: column;
	align-items: center;
	gap: 20px;
}
.gl-pdf-paper {
	background: #ffffff;
	border: 1px solid #cbd5e1;
	box-shadow: 0 6px 20px rgba(15, 23, 42, 0.14);
	display: flex;
	flex-direction: column;
	justify-content: space-between;
	gap: 14px;
	font-family: Arial, "Helvetica Neue", sans-serif;
	color: #000000;
}

.gl-pdf-table {
	width: 100%;
	table-layout: fixed;
	border-collapse: collapse;
}
.gl-pdf-cell {
	padding: 2px 5px;
	vertical-align: middle;
	overflow: hidden;
}
.gl-pdf-box {
	border: 1px solid #334155;
}
.gl-pdf-company {
	font-weight: 700;
	font-size: 1.05em;
	text-align: left;
}
.gl-pdf-title {
	font-size: 2.05em;
	font-weight: 400;
	color: #000080;
	text-align: center;
}
.gl-pdf-period {
	font-weight: 700;
	font-size: 1.05em;
	text-align: center;
	white-space: pre-line;
	padding-top: 4px;
}
.gl-pdf-gap {
	height: 8px;
	padding: 0;
}
.gl-pdf-acc-name {
	font-style: italic;
	font-size: 1.08em;
	text-align: left;
	background: #fafcff;
}
.gl-pdf-hdr-navy {
	color: #000080;
	text-align: center;
	font-weight: 500;
	background: #f8fafc;
}
.gl-pdf-hdr-black {
	color: #000000;
	text-align: center;
	font-weight: 500;
	background: #f8fafc;
}
.gl-pdf-center {
	text-align: center;
}
.gl-pdf-left {
	text-align: left;
}
.gl-pdf-right {
	text-align: right;
}
.gl-pdf-wrap {
	white-space: normal;
	word-break: break-word;
	line-height: 1.25;
}
.gl-pdf-ref {
	font-size: 0.88em;
	white-space: normal;
	word-break: break-word;
}
.gl-pdf-num {
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}
.gl-pdf-row-entry:hover td {
	background: #f8fafc;
}
.gl-pdf-total-lbl {
	font-weight: 700;
	font-style: italic;
	font-size: 0.96em;
	white-space: pre-line;
	text-align: left;
	line-height: 1.25;
}
.gl-pdf-total-num {
	font-weight: 700;
	font-size: 0.98em;
	text-align: right;
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}
.gl-pdf-reporter {
	background: #b8b8e6;
}
.gl-pdf-footer-table {
	margin-top: auto;
}
.gl-pdf-footer-left {
	font-size: 0.9em;
	text-align: left;
	color: #334155;
	padding-top: 4px;
}
.gl-pdf-footer-page {
	font-size: 0.9em;
	font-weight: 700;
	text-align: right;
	color: #0f172a;
	padding-top: 4px;
}

.gl-pdf-bottom {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 6px 12px;
	background: #f8fafc;
	border-top: 1px solid #cbd5e1;
	font-size: 12px;
}
.gl-pdf-summary {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 14px;
	color: #475569;
	font-variant-numeric: tabular-nums;
}
.gl-sum-ok strong {
	color: #1d4ed8;
}
.gl-sum-warn strong {
	color: #c2410c;
}
</style>

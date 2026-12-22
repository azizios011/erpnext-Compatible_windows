<!-- Native, light-themed Island Sheet Grid for the Grand Livre XLSX view.
     Mirrors the GenOffice / Univer / openpyxl Grand Livre layout directly from
     erpnext.custom_modules.reports.grand_livre_api.get_grand_livre_sheet. -->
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

const emit = defineEmits(["download-xlsx", "open-entry"]);

const API = "erpnext.custom_modules.reports.grand_livre_api.get_grand_livre_sheet";
const COL_LETTERS = ["A", "B", "C", "D", "E", "F", "G", "H", "I"];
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
const error_text = ref("");
const sheet_page = ref(1);
const zoom_pct = ref(100);

const sheet_data = reactive({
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

const selected_cell = ref({
	ref: "A1",
	col_idx: 0,
	row_num: 1,
	value: "",
});

const col_pct_widths = computed(() => {
	const widths = sheet_data.col_widths?.length === 9 ? sheet_data.col_widths : DEFAULT_COL_WIDTHS;
	const total = widths.reduce((sum, w) => sum + w, 0) || 110.5;
	return widths.map((w) => `${((w / total) * 100).toFixed(3)}%`);
});

function select_cell(col_letter, col_idx, row_num, raw_value) {
	selected_cell.value = {
		ref: `${col_letter}${row_num}`,
		col_idx,
		row_num,
		value: raw_value === null || raw_value === undefined ? "" : String(raw_value),
	};
}

function is_cell_selected(col_idx, row_num) {
	return selected_cell.value.col_idx === col_idx && selected_cell.value.row_num === row_num;
}

let load_seq = 0;
async function load_sheet(target_page = sheet_page.value) {
	const seq = ++load_seq;
	loading.value = true;
	error_text.value = "";
	try {
		const res =
			(await frappe.xcall(API, {
				filters: JSON.stringify({ ...(props.filters || {}) }),
				column_query: JSON.stringify({ ...(props.columnQuery || {}) }),
				sheet_page: target_page,
				pages_per_view: 10,
			})) || {};
		if (seq !== load_seq) return;
		sheet_data.col_widths = res.col_widths || [...DEFAULT_COL_WIDTHS];
		sheet_data.pages = res.pages || [];
		sheet_data.total_pages = res.total_pages || 1;
		sheet_data.sheet_page = res.sheet_page || 1;
		sheet_page.value = sheet_data.sheet_page;
		sheet_data.total_sheet_views = res.total_sheet_views || 1;
		sheet_data.page_range_start = res.page_range_start || 1;
		sheet_data.page_range_end = res.page_range_end || 1;
		sheet_data.total_accounts = res.total_accounts || 0;
		sheet_data.total_entries = res.total_entries || 0;
		sheet_data.totals = res.totals || { total_debit: 0, total_credit: 0, solde: 0, balanced: true };
		sheet_data.company = res.company || { name: "" };
		sheet_data.period = res.period || { from_date: "", to_date: "" };

		const first_row = sheet_data.pages[0]?.rows?.[0];
		if (first_row) {
			select_cell("A", 0, first_row.row_num, first_row.company_text || "");
		}
	} catch (err) {
		if (seq !== load_seq) return;
		error_text.value = err?.message || __("Impossible de charger la feuille Grand Livre.");
	} finally {
		if (seq === load_seq) loading.value = false;
	}
}

function goto_sheet_view(next_page) {
	const target = Math.max(1, Math.min(next_page, sheet_data.total_sheet_views || 1));
	if (target === sheet_page.value) return;
	sheet_page.value = target;
	load_sheet(target);
}

function on_entry_dblclick(row) {
	if (row?.source_entry_doctype && row?.source_entry) {
		emit("open-entry", row, "inspect");
	}
}

watch(
	() => props.reloadToken,
	() => {
		sheet_page.value = 1;
		load_sheet(1);
	}
);

onMounted(() => load_sheet(1));
</script>

<template>
	<div class="gl-sheet-shell">
		<!-- Light GenOffice / Univer style Sheet Toolbar -->
		<div class="gl-sheet-toolbar">
			<div class="gl-sheet-toolbar-left">
				<span class="gl-sheet-badge">
					<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2">
						<rect x="3" y="3" width="18" height="18" rx="2" />
						<line x1="3" y1="9" x2="21" y2="9" />
						<line x1="3" y1="15" x2="21" y2="15" />
						<line x1="9" y1="3" x2="9" y2="21" />
					</svg>
					<span>{{ __("Grand Livre") }}</span>
				</span>

				<span v-if="sheet_data.period.from_date" class="gl-sheet-meta">
					{{ sheet_data.period.from_date }} &rarr; {{ sheet_data.period.to_date }}
				</span>

				<span class="gl-sheet-pill">
					{{ sheet_data.total_accounts }} {{ __("comptes") }} &middot; {{ sheet_data.total_entries }} {{ __("ecritures") }}
				</span>

				<span v-if="!loading && sheet_data.total_entries === 0 && sheet_data.total_accounts === 0" class="gl-sheet-empty-hint">
					{{ __("Aucune ecriture pour cette periode") }}
				</span>
			</div>

			<div class="gl-sheet-toolbar-right">
				<div v-if="sheet_data.total_sheet_views > 1" class="gl-sheet-pager">
					<button
						type="button"
						class="gl-sheet-nav-btn"
						:disabled="sheet_data.sheet_page <= 1 || loading"
						@click="goto_sheet_view(sheet_data.sheet_page - 1)"
					>
						&lsaquo;
					</button>
					<span class="gl-sheet-page-lbl">
						{{ __("Pages {0}-{1} / {2}", [sheet_data.page_range_start, sheet_data.page_range_end, sheet_data.total_pages]) }}
					</span>
					<button
						type="button"
						class="gl-sheet-nav-btn"
						:disabled="sheet_data.sheet_page >= sheet_data.total_sheet_views || loading"
						@click="goto_sheet_view(sheet_data.sheet_page + 1)"
					>
						&rsaquo;
					</button>
				</div>

				<div class="gl-zoom-group" :title="__('Zoom')">
					<button
						v-for="z in [90, 100, 115]"
						:key="z"
						type="button"
						class="gl-zoom-btn"
						:class="{ active: zoom_pct === z }"
						@click="zoom_pct = z"
					>
						{{ z }}%
					</button>
				</div>

				<Button variant="subtle" size="sm" @click="emit('download-xlsx')">
					{{ __("Telecharger .xlsx") }}
				</Button>
				<Button variant="subtle" size="sm" :loading="loading" @click="load_sheet(sheet_page)">
					{{ __("Actualiser") }}
				</Button>
			</div>
		</div>

		<!-- Univer / Excel Formula Bar -->
		<div class="gl-formula-bar">
			<div class="gl-name-box">{{ selected_cell.ref }}</div>
			<div class="gl-fx-glyph">fx</div>
			<div class="gl-formula-val" :title="selected_cell.value">{{ selected_cell.value }}</div>
		</div>

		<!-- Main Light Spreadsheet Canvas -->
		<div class="gl-sheet-viewport">
			<div v-if="loading && !sheet_data.pages.length" class="gl-sheet-state text-muted">
				{{ __("Chargement de la feuille Grand Livre...") }}
			</div>
			<div v-else-if="error_text" class="gl-sheet-state gl-sheet-err">
				<span>{{ error_text }}</span>
				<Button variant="solid" size="sm" @click="load_sheet(sheet_page)">{{ __("Reessayer") }}</Button>
			</div>
			<div v-else class="gl-sheet-canvas" :style="{ fontSize: `${(11 * zoom_pct) / 100}px` }">
				<table class="gl-xl-grid">
					<colgroup>
						<col class="gl-xl-gutter-col" />
						<col v-for="(w, idx) in col_pct_widths" :key="idx" :style="{ width: w }" />
					</colgroup>

					<thead>
						<tr>
							<th class="gl-xl-corner"></th>
							<th
								v-for="(letter, idx) in COL_LETTERS"
								:key="letter"
								class="gl-xl-col-hdr"
								:class="{ active: selected_cell.col_idx === idx }"
							>
								{{ letter }}
							</th>
						</tr>
					</thead>

					<tbody>
						<template v-for="(page_obj, p_idx) in sheet_data.pages" :key="page_obj.page_num">
							<tr v-if="p_idx > 0" class="gl-xl-page-break">
								<td class="gl-xl-row-hdr gl-xl-break-gutter"></td>
								<td colspan="9" class="gl-xl-break-cell">
									<span>{{ __("Page {0} / {1}", [page_obj.page_num, sheet_data.total_pages]) }}</span>
								</td>
							</tr>

							<tr
								v-for="row in page_obj.rows"
								:key="`${page_obj.page_num}-${row.row_num}`"
								:class="`gl-xl-row-${row.kind}`"
								:style="{ height: `${Math.round((row.height * zoom_pct) / 78)}px` }"
								@dblclick="row.kind === 'entry' && on_entry_dblclick(row)"
							>
								<th class="gl-xl-row-hdr" :class="{ active: selected_cell.row_num === row.row_num }">
									{{ row.row_num }}
								</th>

								<!-- Company Header Rows (4 rows per page) -->
								<template v-if="row.kind === 'company'">
									<td
										colspan="3"
										class="gl-xl-cell gl-xl-company"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, row.company_text)"
									>
										{{ row.company_text }}
									</td>
									<td
										v-if="row.show_title"
										colspan="4"
										rowspan="4"
										class="gl-xl-cell gl-xl-title"
										:class="{ 'is-sel': is_cell_selected(3, row.row_num) }"
										@click="select_cell('D', 3, row.row_num, 'Grand Livre')"
									>
										Grand Livre
									</td>
									<td
										class="gl-xl-cell"
										:class="{ 'is-sel': is_cell_selected(7, row.row_num) }"
										@click="select_cell('H', 7, row.row_num, '')"
									></td>
									<td
										class="gl-xl-cell"
										:class="{ 'is-sel': is_cell_selected(8, row.row_num) }"
										@click="select_cell('I', 8, row.row_num, '')"
									></td>
								</template>

								<!-- Period + Optional Extract Label Row -->
								<template v-else-if="row.kind === 'period'">
									<td
										colspan="9"
										class="gl-xl-cell gl-xl-period"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, row.text)"
									>
										{{ row.text }}
									</td>
								</template>

								<!-- Spacer Row -->
								<template v-else-if="row.kind === 'gap'">
									<td colspan="9" class="gl-xl-cell gl-xl-gap"></td>
								</template>

								<!-- Account Header Row 1: Code/Name + Mouvements + Solde (rowspan=2) -->
								<template v-else-if="row.kind === 'acc_title'">
									<td
										colspan="6"
										class="gl-xl-cell gl-xl-box gl-xl-acc-name"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, row.account_label)"
									>
										{{ row.account_label }}
									</td>
									<td
										colspan="2"
										class="gl-xl-cell gl-xl-box gl-xl-hdr-navy"
										:class="{ 'is-sel': is_cell_selected(6, row.row_num) }"
										@click="select_cell('G', 6, row.row_num, 'Mouvements')"
									>
										Mouvements
									</td>
									<td
										rowspan="2"
										class="gl-xl-cell gl-xl-box gl-xl-hdr-navy"
										:class="{ 'is-sel': is_cell_selected(8, row.row_num) }"
										@click="select_cell('I', 8, row.row_num, 'Solde')"
									>
										Solde
									</td>
								</template>

								<!-- Account Header Row 2: Column Captions -->
								<template v-else-if="row.kind === 'acc_cols'">
									<td
										class="gl-xl-cell gl-xl-box gl-xl-hdr-black"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, 'Date')"
									>
										Date
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-hdr-black"
										:class="{ 'is-sel': is_cell_selected(1, row.row_num) }"
										@click="select_cell('B', 1, row.row_num, 'Mvt')"
									>
										Mvt
									</td>
									<td
										colspan="2"
										class="gl-xl-cell gl-xl-box gl-xl-hdr-black"
										:class="{ 'is-sel': is_cell_selected(2, row.row_num) }"
										@click="select_cell('C', 2, row.row_num, 'Libellé écriture')"
									>
										Libellé écriture
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-hdr-black"
										:class="{ 'is-sel': is_cell_selected(4, row.row_num) }"
										@click="select_cell('E', 4, row.row_num, 'Jrn')"
									>
										Jrn
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-hdr-black"
										:class="{ 'is-sel': is_cell_selected(5, row.row_num) }"
										@click="select_cell('F', 5, row.row_num, 'Réf.')"
									>
										Réf.
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-hdr-navy"
										:class="{ 'is-sel': is_cell_selected(6, row.row_num) }"
										@click="select_cell('G', 6, row.row_num, 'Débit')"
									>
										Débit
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-hdr-navy"
										:class="{ 'is-sel': is_cell_selected(7, row.row_num) }"
										@click="select_cell('H', 7, row.row_num, 'Crédit')"
									>
										Crédit
									</td>
								</template>

								<!-- Ledger Entry Row -->
								<template v-else-if="row.kind === 'entry'">
									<td
										class="gl-xl-cell gl-xl-box gl-xl-center"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, row.date)"
									>
										{{ row.date }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-center"
										:class="{ 'is-sel': is_cell_selected(1, row.row_num) }"
										@click="select_cell('B', 1, row.row_num, row.mvt)"
									>
										{{ row.mvt }}
									</td>
									<td
										colspan="2"
										class="gl-xl-cell gl-xl-box gl-xl-left gl-xl-wrap"
										:class="{ 'is-sel': is_cell_selected(2, row.row_num) }"
										@click="select_cell('C', 2, row.row_num, row.libelle)"
									>
										{{ row.libelle }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-center"
										:class="{ 'is-sel': is_cell_selected(4, row.row_num) }"
										@click="select_cell('E', 4, row.row_num, row.jrn)"
									>
										{{ row.jrn }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-left gl-xl-ref"
										:class="{ 'is-sel': is_cell_selected(5, row.row_num) }"
										@click="select_cell('F', 5, row.row_num, row.ref)"
									>
										{{ row.ref }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-right gl-xl-num"
										:class="{ 'is-sel': is_cell_selected(6, row.row_num) }"
										@click="select_cell('G', 6, row.row_num, row.debit !== null ? fmt(row.debit) : '')"
									>
										{{ fmt(row.debit) }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-right gl-xl-num"
										:class="{ 'is-sel': is_cell_selected(7, row.row_num) }"
										@click="select_cell('H', 7, row.row_num, row.credit !== null ? fmt(row.credit) : '')"
									>
										{{ fmt(row.credit) }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-right gl-xl-num"
										:class="{ 'is-sel': is_cell_selected(8, row.row_num) }"
										@click="select_cell('I', 8, row.row_num, fmt(row.solde))"
									>
										{{ fmt(row.solde) }}
									</td>
								</template>

								<!-- Account Total Row -->
								<template v-else-if="row.kind === 'acc_total'">
									<td
										colspan="6"
										class="gl-xl-cell gl-xl-box gl-xl-total-lbl"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, row.label)"
									>
										{{ row.label }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-total-num"
										:class="{ 'is-sel': is_cell_selected(6, row.row_num) }"
										@click="select_cell('G', 6, row.row_num, row.debit !== null ? fmt(row.debit) : '')"
									>
										{{ fmt(row.debit) }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-total-num"
										:class="{ 'is-sel': is_cell_selected(7, row.row_num) }"
										@click="select_cell('H', 7, row.row_num, row.credit !== null ? fmt(row.credit) : '')"
									>
										{{ fmt(row.credit) }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-total-num"
										:class="{ 'is-sel': is_cell_selected(8, row.row_num) }"
										@click="select_cell('I', 8, row.row_num, fmt(row.solde))"
									>
										{{ fmt(row.solde) }}
									</td>
								</template>

								<!-- Page "A reporter" Cumulative Bar -->
								<template v-else-if="row.kind === 'reporter'">
									<td
										colspan="6"
										class="gl-xl-cell gl-xl-box gl-xl-reporter gl-xl-total-lbl"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, 'A reporter')"
									>
										A reporter
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-reporter gl-xl-total-num"
										:class="{ 'is-sel': is_cell_selected(6, row.row_num) }"
										@click="select_cell('G', 6, row.row_num, fmt(row.debit))"
									>
										{{ fmt(row.debit) }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-reporter gl-xl-total-num"
										:class="{ 'is-sel': is_cell_selected(7, row.row_num) }"
										@click="select_cell('H', 7, row.row_num, fmt(row.credit))"
									>
										{{ fmt(row.credit) }}
									</td>
									<td
										class="gl-xl-cell gl-xl-box gl-xl-reporter gl-xl-total-num"
										:class="{ 'is-sel': is_cell_selected(8, row.row_num) }"
										@click="select_cell('I', 8, row.row_num, fmt(row.solde))"
									>
										{{ fmt(row.solde) }}
									</td>
								</template>

								<!-- Page Footer Row -->
								<template v-else-if="row.kind === 'footer'">
									<td
										colspan="5"
										class="gl-xl-cell gl-xl-footer-left"
										:class="{ 'is-sel': is_cell_selected(0, row.row_num) }"
										@click="select_cell('A', 0, row.row_num, `Date de tirage ${row.generated_at}`)"
									>
										Date de tirage {{ row.generated_at }}
									</td>
									<td class="gl-xl-cell"></td>
									<td class="gl-xl-cell"></td>
									<td
										colspan="2"
										class="gl-xl-cell gl-xl-footer-page"
										:class="{ 'is-sel': is_cell_selected(7, row.row_num) }"
										@click="select_cell('H', 7, row.row_num, `Page ${row.page_num}/${row.total_pages}`)"
									>
										Page {{ row.page_num }}/{{ row.total_pages }}
									</td>
								</template>
							</tr>
						</template>
					</tbody>
				</table>
			</div>
		</div>

		<!-- Bottom Univer / GenOffice Sheet Tabs + Summary Bar -->
		<div class="gl-sheet-bottom">
			<div class="gl-sheet-tabs">
				<span class="gl-sheet-tab active">Grand Livre</span>
			</div>
			<div class="gl-sheet-summary">
				<span>
					{{ __("Total Debit") }}:
					<strong>{{ fmt(sheet_data.totals.total_debit) }}</strong>
				</span>
				<span>
					{{ __("Total Credit") }}:
					<strong>{{ fmt(sheet_data.totals.total_credit) }}</strong>
				</span>
				<span :class="sheet_data.totals.balanced ? 'gl-sum-ok' : 'gl-sum-warn'">
					{{ __("Solde") }}:
					<strong>{{ fmt(sheet_data.totals.solde) }}</strong>
				</span>
			</div>
		</div>
	</div>
</template>

<style scoped>
.gl-sheet-shell {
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

.gl-sheet-toolbar {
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
.gl-sheet-toolbar-left,
.gl-sheet-toolbar-right {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}
.gl-sheet-badge {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	padding: 3px 10px;
	border-radius: 6px;
	background: var(--gl-badge-xls-bg, #ecfdf5);
	color: var(--gl-badge-xls-fg, #107c41);
	border: 1px solid var(--gl-badge-xls-bd, #bbf7d0);
	font-weight: 600;
	font-size: 12px;
}
.gl-sheet-meta {
	color: var(--gl-text-muted, #475569);
	font-weight: 500;
}
.gl-sheet-pill {
	padding: 2px 8px;
	border-radius: 999px;
	background: var(--gl-surface-track, #ffffff);
	border: 1px solid var(--gl-border, #e2e8f0);
	color: var(--gl-text-secondary, #475569);
	font-size: 11px;
}
.gl-sheet-empty-hint {
	font-size: 11px;
	color: #b45309;
	background: #fffbeb;
	border: 1px solid #fde68a;
	padding: 2px 8px;
	border-radius: 999px;
}

.gl-sheet-pager {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	background: var(--gl-surface-track, #ffffff);
	border: 1px solid var(--gl-border-input, #cbd5e1);
	border-radius: 5px;
	padding: 1px 4px;
}
.gl-sheet-nav-btn {
	border: 0;
	background: transparent;
	color: var(--gl-text-secondary, #334155);
	cursor: pointer;
	padding: 1px 6px;
	font-size: 13px;
	border-radius: 3px;
}
.gl-sheet-nav-btn:hover:not(:disabled) {
	background: #f1f5f9;
}
.gl-sheet-nav-btn:disabled {
	opacity: 0.35;
	cursor: not-allowed;
}
.gl-sheet-page-lbl {
	font-size: 11px;
	font-weight: 600;
	color: var(--gl-text-secondary, #334155);
	padding: 0 4px;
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

.gl-formula-bar {
	display: flex;
	align-items: center;
	gap: 8px;
	padding: 4px 10px;
	background: var(--gl-surface, #ffffff);
	border-bottom: 1px solid var(--gl-border, #e2e8f0);
	font-size: 12px;
}
.gl-name-box {
	min-width: 54px;
	text-align: center;
	padding: 2px 6px;
	border: 1px solid var(--gl-border-input, #cbd5e1);
	border-radius: 4px;
	background: var(--gl-surface-track, #f8fafc);
	font-weight: 600;
	font-size: 11px;
	color: var(--gl-text-secondary, #334155);
}
.gl-fx-glyph {
	font-family: Georgia, serif;
	font-style: italic;
	font-weight: 600;
	color: var(--gl-text-muted, #64748b);
	font-size: 12px;
	padding: 0 4px;
	border-right: 1px solid var(--gl-border, #e2e8f0);
}
.gl-formula-val {
	flex: 1 1 auto;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
	color: var(--gl-text, #0f172a);
	font-size: 12px;
}

.gl-sheet-viewport {
	flex: 1 1 auto;
	min-height: 0;
	overflow: auto;
	background: var(--gl-sheet-stage-bg, #f1f5f9);
	padding: 12px;
}
.gl-sheet-state {
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	gap: 10px;
	min-height: 360px;
	background: var(--gl-surface, #ffffff);
	border: 1px solid var(--gl-border, #e2e8f0);
	border-radius: 6px;
}
.gl-sheet-err {
	color: #dc2626;
}

.gl-sheet-canvas {
	background: #ffffff;
	border: 1px solid #cbd5e1;
	box-shadow: 0 2px 10px rgba(15, 23, 42, 0.06);
	min-width: 860px;
	width: 100%;
}

.gl-xl-grid {
	width: 100%;
	table-layout: fixed;
	border-collapse: collapse;
	font-family: Arial, "Helvetica Neue", sans-serif;
	background: #ffffff;
}
.gl-xl-gutter-col {
	width: 40px;
}
.gl-xl-corner,
.gl-xl-col-hdr,
.gl-xl-row-hdr {
	background: #f8fafc;
	color: #64748b;
	font-weight: 600;
	font-size: 11px;
	border: 1px solid #e2e8f0;
	user-select: none;
}
.gl-xl-corner {
	position: sticky;
	top: 0;
	left: 0;
	z-index: 15;
}
.gl-xl-col-hdr {
	position: sticky;
	top: 0;
	z-index: 10;
	text-align: center;
	padding: 4px 2px;
}
.gl-xl-row-hdr {
	position: sticky;
	left: 0;
	z-index: 5;
	text-align: center;
	padding: 1px 4px;
	font-weight: 500;
}
.gl-xl-col-hdr.active,
.gl-xl-row-hdr.active {
	background: #dbeafe;
	color: #1d4ed8;
	font-weight: 700;
}

.gl-xl-cell {
	position: relative;
	padding: 2px 5px;
	border: 1px solid #eef2f7;
	vertical-align: middle;
	color: #000000;
	cursor: cell;
	overflow: hidden;
}
.gl-xl-cell.is-sel {
	outline: 2px solid #1a73e8;
	outline-offset: -2px;
	background-color: rgba(26, 115, 232, 0.05) !important;
	z-index: 3;
}
.gl-xl-box {
	border: 1px solid #334155 !important;
}

.gl-xl-company {
	font-weight: 700;
	font-size: 1.05em;
	text-align: left;
}
.gl-xl-title {
	font-size: 2em;
	font-weight: 400;
	color: #000080;
	text-align: center;
	vertical-align: middle;
}
.gl-xl-period {
	font-weight: 700;
	font-size: 1.05em;
	text-align: center;
	white-space: pre-line;
}
.gl-xl-gap {
	padding: 0;
	border-color: transparent;
}
.gl-xl-acc-name {
	font-style: italic;
	font-size: 1.1em;
	text-align: left;
	background: #fafcff;
}
.gl-xl-hdr-navy {
	color: #000080;
	text-align: center;
	font-weight: 500;
	background: #f8fafc;
}
.gl-xl-hdr-black {
	color: #000000;
	text-align: center;
	font-weight: 500;
	background: #f8fafc;
}
.gl-xl-center {
	text-align: center;
}
.gl-xl-left {
	text-align: left;
}
.gl-xl-right {
	text-align: right;
}
.gl-xl-wrap {
	white-space: normal;
	word-break: break-word;
	line-height: 1.25;
}
.gl-xl-ref {
	font-size: 0.88em;
	white-space: normal;
	word-break: break-word;
}
.gl-xl-num {
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}
.gl-xl-row-entry:hover td.gl-xl-cell {
	background: #f8fafc;
}
.gl-xl-total-lbl {
	font-weight: 700;
	font-style: italic;
	font-size: 0.96em;
	white-space: pre-line;
	text-align: left;
	line-height: 1.25;
}
.gl-xl-total-num {
	font-weight: 700;
	font-size: 0.98em;
	text-align: right;
	font-variant-numeric: tabular-nums;
	white-space: nowrap;
}
.gl-xl-reporter {
	background: #b8b8e6 !important;
}
.gl-xl-footer-left {
	font-size: 0.9em;
	text-align: left;
	color: #334155;
}
.gl-xl-footer-page {
	font-size: 0.9em;
	font-weight: 700;
	text-align: right;
	color: #0f172a;
}

.gl-xl-page-break td.gl-xl-break-cell {
	background: #eff6ff;
	border-top: 2px dashed #93c5fd;
	border-bottom: 1px solid #cbd5e1;
	color: #1d4ed8;
	font-size: 10px;
	font-weight: 600;
	text-align: center;
	padding: 2px 6px;
}
.gl-xl-break-gutter {
	background: #eff6ff;
	border-top: 2px dashed #93c5fd;
}

.gl-sheet-bottom {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 0 12px;
	background: #f1f5f9;
	border-top: 1px solid #cbd5e1;
	min-height: 32px;
	font-size: 12px;
}
.gl-sheet-tabs {
	display: flex;
	align-items: flex-end;
	gap: 4px;
}
.gl-sheet-tab {
	padding: 5px 14px;
	background: #ffffff;
	border: 1px solid #cbd5e1;
	border-top: 0;
	border-bottom: 3px solid #107c41;
	border-radius: 0 0 4px 4px;
	font-weight: 600;
	color: #107c41;
	font-size: 12px;
}
.gl-sheet-summary {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 14px;
	color: #475569;
	font-variant-numeric: tabular-nums;
	padding: 4px 0;
}
.gl-sum-ok strong {
	color: #1d4ed8;
}
.gl-sum-warn strong {
	color: #c2410c;
}
</style>

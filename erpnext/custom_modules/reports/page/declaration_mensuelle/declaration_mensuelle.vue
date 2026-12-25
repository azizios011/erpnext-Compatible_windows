<!-- Declaration Mensuelle — Annual Fiscal Recap Frappe UI Vue 3 island.

     Four modes matching the studio design:
       - Recap: annual 12-month matrix (Calculé / Déclaré / Liquidé / Écarts)
       - Tableau de bord: 4 KPI cards + monthly TVA Collectée vs TVA Déductible bar chart
       - Fiche mois: detailed single-month card with direct links to Declaration Transaction & Mensuelle
       - Vue XLSX: spreadsheet-style matrix ready for CSV export

     Backed by erpnext.custom_modules.reports.declaration_mensuelle_api.get_declaration_mensuelle_data.
     No year dropdown: Entreprise/Exercice come exclusively from the global context chooser. -->
<script setup>
import DmPreviewDrawer from "../../../facturation/page/components/dm_preview_drawer.vue";
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref } from "vue";
import { useHost } from "@framework/ui/island";

const frappe = window.frappe;
const __ = window.__;
const host = useHost();
const is_dark = computed(
	() => host?.theme === "dark" || document.documentElement.getAttribute("data-theme") === "dark"
);
const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};

const API = "erpnext.custom_modules.reports.declaration_mensuelle_api.get_declaration_mensuelle_data";
const MONTHS = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12"];
const MONTH_NAMES = {
	"01": "Janvier", "02": "Février", "03": "Mars", "04": "Avril",
	"05": "Mai", "06": "Juin", "07": "Juillet", "08": "Août",
	"09": "Septembre", "10": "Octobre", "11": "Novembre", "12": "Décembre",
};

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

const active_mode = ref("recap"); // recap | dashboard | fiche | xlsx
const source = ref("calcule"); // calcule | declare | liquide | ecarts
const month_filter = ref("Tous");
const fiche_month = ref("01");

const loading = ref(false);
const api_error = ref("");
const payload = ref(null);

const SOURCE_LABELS = {
	calcule: "Calculé",
	declare: "Déclaré",
	liquide: "Liquidé",
	ecarts: "Écarts",
};

const context_headline = computed(() => {
	const ctx = payload.value || window.axeane?.context?.get?.() || frappe.boot?.axeane_context || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
});
const annee = computed(() => payload.value?.annee || "");
const ecart_tol = computed(() => flt(payload.value?.recap?.ecart_tolerance || 0.005));
const columns = computed(() => payload.value?.recap?.columns || []);
const numeric_columns = computed(() => columns.value.filter((c) => c.key !== "mois"));

const raw_rows = computed(() => payload.value?.recap?.rows?.[source.value] || []);
const visible_rows = computed(() => {
	const list = raw_rows.value;
	if (month_filter.value === "Tous") return list;
	return list.filter((r) => String(r.mois || "").startsWith(month_filter.value));
});

const totals_row = computed(() => {
	const t = payload.value?.recap?.totals?.[source.value];
	if (!t) return null;
	if (source.value === "ecarts") {
		// ecarts totals is a dict of comparison pairs; return first pair for single footer or null
		const values = Object.values(t);
		return values.length ? values : null;
	}
	return t;
});

const ecart_months = computed(() => new Set((payload.value?.recap?.ecart_months || []).map((m) => String(m).padStart(2, "0"))));

const calcule_rows = computed(() => payload.value?.recap?.rows?.calcule || []);
const calcule_totals = computed(() => payload.value?.recap?.totals?.calcule || {});
const declare_totals = computed(() => payload.value?.recap?.totals?.declare || {});
const dash = computed(() => payload.value?.dashboard || {});

// Dashboard bar chart scaling: TVA Collectée (tva7 + tva19) vs TVA Déductible (tva_deductible)
const chart_bars = computed(() => {
	const rows = MONTHS.map((m) => {
		const row = calcule_rows.value.find((r) => String(r.mois).padStart(2, "0") === m) || {};
		const col = flt(row.tva7) + flt(row.tva19);
		const ded = Math.abs(flt(row.tva_deductible));
		return { m, col, ded };
	});
	const maxVal = Math.max(...rows.map((r) => Math.max(r.col, r.ded)), 1);
	return rows.map((r) => ({
		...r,
		hCol: r.col > 0 ? Math.max(6, Math.round((r.col / maxVal) * 180)) : 2,
		hDed: r.ded > 0 ? Math.max(6, Math.round((r.ded / maxVal) * 180)) : 2,
	}));
});

// Fiche mois details
const fiche_int = computed(() => parseInt(fiche_month.value, 10) || 1);
const fiche_row = computed(() => {
	const list = payload.value?.recap?.rows?.[source.value === "ecarts" ? "calcule" : source.value] || [];
	return list.find((r) => String(r.mois).padStart(2, "0") === fiche_month.value) || {};
});
const fiche_calc_doc = computed(() => payload.value?.details?.calcule?.[fiche_int.value] || null);
const fiche_decl_doc = computed(() => payload.value?.details?.declare?.[fiche_int.value] || null);

// ── Formatting ───────────────────────────────────────────────────────────────
const TN_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});
function fmt(val) {
	if (val === null || val === undefined || val === "") return "—";
	return TN_FMT.format(flt(val));
}
function fmt_raw(val) {
	if (val === null || val === undefined || val === "") return "";
	return flt(val).toFixed(3);
}
function is_ecart_alert(val) {
	return source.value === "ecarts" && val !== null && val !== undefined && Math.abs(flt(val)) > ecart_tol.value;
}
function excel_col_letter(idx) {
	let n = idx;
	let s = "";
	while (n >= 0) {
		s = String.fromCharCode((n % 26) + 65) + s;
		n = Math.floor(n / 26) - 1;
	}
	return s;
}

// ── Data fetching ────────────────────────────────────────────────────────────
async function load_data() {
	loading.value = true;
	api_error.value = "";
	try {
		const res = await frappe.xcall(API);
		payload.value = res || null;
		// Default fiche month to first month with data
		if (res?.details?.calcule) {
			const keys = Object.keys(res.details.calcule).map((k) => String(k).padStart(2, "0")).sort();
			if (keys.length && !keys.includes(fiche_month.value)) {
				fiche_month.value = keys[0];
			}
		}
	} catch (error) {
		api_error.value = error?.message || __("Erreur lors du chargement de la Déclaration Mensuelle.");
	} finally {
		loading.value = false;
	}
}

function open_month_fiche(mois) {
	const m = String(mois || "").slice(0, 2);
	if (MONTHS.includes(m)) {
		fiche_month.value = m;
		active_mode.value = "fiche";
	}
}

function open_declaration_doc(name) {
	if (name) frappe.set_route("declaration", "inspect", name);
}
function open_mensuelle_doc(name) {
	if (name) frappe.set_route("Form", "Mensuelle", name);
}

// ── CSV Export & Print ───────────────────────────────────────────────────────
function export_csv() {
	if (!payload.value || !columns.value.length) return;
	const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
	const header = columns.value.map((c) => esc(c.label)).join(";");
	const body = visible_rows.value.map((r) =>
		columns.value
			.map((c) => (c.key === "mois" ? esc(r.mois) : r[c.key] === null || r[c.key] === undefined ? "" : flt(r[c.key]).toFixed(3)))
			.join(";")
	);
	const lines = [header, ...body];
	if (totals_row.value && !Array.isArray(totals_row.value)) {
		lines.push(
			columns.value
				.map((c) => (c.key === "mois" ? esc("TOTAL") : totals_row.value[c.key] === null || totals_row.value[c.key] === undefined ? "" : flt(totals_row.value[c.key]).toFixed(3)))
				.join(";")
		);
	}
	const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
	const url = URL.createObjectURL(blob);
	const a = document.createElement("a");
	a.href = url;
	a.download = `declaration_mensuelle_${source.value}_${annee.value || "EX"}.csv`;
	a.click();
	URL.revokeObjectURL(url);
	frappe.show_alert({ message: __("Export CSV téléchargé"), indicator: "green" });
}

// ── Native Frappe Desk page-head buttons ─────────────────────────────────────
function get_desk_page() {
	return window.frappe?.get_current_page?.() || window.cur_page?.page?.page || null;
}
function clear_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}
function sync_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	p.add_inner_button(__("Actualiser"), () => load_data());
	p.add_inner_button(__("Imprimer"), () => window.print());
	p.set_primary_action(__("Exporter"), () => export_csv());
}

function on_context_changed() {
	load_data();
}

onMounted(async () => {
	window.$(document).on("page-change.dmr-island", () => nextTick(sync_desk_buttons));
	window.$(document).on("axeane-context-change.dmr-island", on_context_changed);
	setTimeout(sync_desk_buttons, 60);
	await load_data();
});

onUnmounted(() => {
	window.$(document).off("page-change.dmr-island");
	window.$(document).off("axeane-context-change.dmr-island");
	clear_desk_buttons();
});

// ── Official RECAP Jinja HTML/PDF & multi-sheet XLSX export ─────────────────
const DM_EXPORT_API = "erpnext.custom_modules.facturation.dm_api";
const recap_preview_open = ref(false);
const recap_preview_loading = ref(false);
const recap_preview_exporting = ref(false);
const recap_preview_error = ref("");
const recap_preview_warning = ref("");
const recap_preview_view = ref("html");
const recap_preview_engine = ref("");
const recap_preview_filename = ref("recap.pdf");
const recap_preview_html = ref("");
const recap_preview_pdf_url = ref("");

function _recap_revoke_url() {
	if (recap_preview_pdf_url.value) {
		URL.revokeObjectURL(recap_preview_pdf_url.value);
		recap_preview_pdf_url.value = "";
	}
}

function _recap_download_b64(b64, filename, mime) {
	const bin = atob(b64);
	const bytes = new Uint8Array(bin.length);
	for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
	const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
	const a = document.createElement("a");
	a.href = url;
	a.download = filename;
	document.body.appendChild(a);
	a.click();
	a.remove();
	setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function refresh_recap_preview() {
	recap_preview_loading.value = true;
	recap_preview_error.value = "";
	recap_preview_warning.value = "";
	try {
		const res = await frappe.xcall(`${DM_EXPORT_API}.render_recap_html`, { source: source.value });
		recap_preview_html.value = res.html || "";
		recap_preview_engine.value = res.engine || "";
		recap_preview_filename.value = res.filename || "recap.pdf";
		_recap_revoke_url();
		if (res.pdf_base64) {
			const bin = atob(res.pdf_base64);
			const bytes = new Uint8Array(bin.length);
			for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
			recap_preview_pdf_url.value = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
			recap_preview_view.value = "pdf";
		} else {
			recap_preview_warning.value = res.pdf_error || __("Rendu Chromium indisponible — affichage HTML.");
			recap_preview_view.value = "html";
		}
	} catch (err) {
		recap_preview_error.value = err?.message || String(err);
	} finally {
		recap_preview_loading.value = false;
	}
}

function open_recap_preview() {
	recap_preview_open.value = true;
	refresh_recap_preview();
}

async function export_recap_xlsx() {
	recap_preview_exporting.value = true;
	try {
		const res = await frappe.xcall(`${DM_EXPORT_API}.export_recap_xlsx`, { source: source.value });
		if (res?.xlsx_base64) {
			_recap_download_b64(
				res.xlsx_base64,
				res.filename || "DM_RECAP.xlsx",
				"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
			);
		}
	} catch (err) {
		recap_preview_error.value = err?.message || String(err);
	} finally {
		recap_preview_exporting.value = false;
	}
}
</script>

<template>
	<div class="dmr-island h-full overflow-y-auto" :class="is_dark ? 'is-dark' : ''">
		<div v-if="render_error" class="mx-auto w-full max-w-[1440px] px-4 pt-4">
			<pre class="dmr-err-box whitespace-pre-wrap rounded-xl p-3.5 text-[13px]">{{ render_error }}</pre>
		</div>

		<main class="mx-auto w-full max-w-[1440px] space-y-4 p-4 pb-16">
			<!-- Sub-bar with context & 4-mode toggle -->
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="dmr-lbl flex items-center gap-2 text-[11.5px]">
					<span class="dmr-strong font-semibold">{{ context_headline || __("Contexte comptable") }}</span>
					<span class="dmr-faint">·</span>
					<span>{{ __("Synthèse fiscale mensuelle (01 → 12)") }}</span>
					<span v-if="payload?.execution_seconds !== undefined" class="dmr-faint font-mono text-[10.5px]">
						· {{ (payload.execution_seconds * 1000).toFixed(0) }} ms
					</span>
				</div>

				<!-- 4 Report Modes -->
				<div class="dmr-mode-track no-print inline-flex rounded-lg p-0.5">
					<button type="button" class="dmr-mode-btn" :class="active_mode === 'recap' ? 'is-active' : ''" @click="active_mode = 'recap'">
						{{ __("Recap") }}
					</button>
					<button type="button" class="dmr-mode-btn" :class="active_mode === 'dashboard' ? 'is-active' : ''" @click="active_mode = 'dashboard'">
						{{ __("Tableau de bord") }}
					</button>
					<button type="button" class="dmr-mode-btn" :class="active_mode === 'fiche' ? 'is-active' : ''" @click="active_mode = 'fiche'">
						{{ __("Fiche mois") }}
					</button>
					<button type="button" class="dmr-mode-btn" :class="active_mode === 'xlsx' ? 'is-active' : ''" @click="active_mode = 'xlsx'">
						{{ __("Vue XLSX") }}
					</button>
				</div>
			</div>

			<!-- Filter Row -->
			<section class="dmr-card no-print flex flex-wrap items-center justify-between gap-3 rounded-xl p-3">
				<div class="flex flex-wrap items-center gap-3">
					<div class="flex items-center gap-1.5">
						<span class="dmr-lbl text-[11px] font-semibold uppercase tracking-wider">{{ __("Source :") }}</span>
						<select v-model="source" class="dmr-input w-32 font-medium">
							<option value="calcule">{{ __("Calculé") }}</option>
							<option value="declare">{{ __("Déclaré") }}</option>
							<option value="liquide">{{ __("Liquidé") }}</option>
							<option value="ecarts">{{ __("Écarts") }}</option>
						</select>
					</div>
					<div class="flex items-center gap-1.5">
						<span class="dmr-lbl text-[11px] font-semibold uppercase tracking-wider">{{ __("Mois :") }}</span>
						<select v-model="month_filter" class="dmr-input w-36 font-mono">
							<option value="Tous">{{ __("Tous (01–12)") }}</option>
							<option v-for="m in MONTHS" :key="m" :value="m">{{ m }} — {{ MONTH_NAMES[m] }}</option>
						</select>
					</div>
				</div>
				<div class="flex items-center gap-2 text-[11.5px]">
					<span v-if="ecart_months.size" class="dmr-pill-warn font-mono">
						{{ ecart_months.size }} {{ __("mois avec écarts") }}
					</span>
					<span v-else-if="payload" class="dmr-pill-ok">
						{{ __("Aucun écart détecté") }}
					</span>
				</div>
			</section>

			<!-- API Error -->
			<div v-if="api_error" class="dmr-err-box rounded-xl p-4 text-[13px]">{{ api_error }}</div>

			<!-- ══ VIEW 1: RECAP ══════════════════════════════════════════════════ -->
			<section v-if="active_mode === 'recap'" class="dmr-card overflow-hidden rounded-xl">
				<div class="dmr-card-bar flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-[12px]">
					<span class="dmr-strong font-semibold">
						{{ __("Récapitulatif annuel — Colonnes fiscales") }}
						({{ __("Source :") }} <span class="dmr-link">{{ SOURCE_LABELS[source] }}</span>)
					</span>
					<div class="flex items-center gap-1.5">
						<span class="dmr-pill-neutral font-mono">{{ payload?.currency || "TND" }} · 3 {{ __("décimales") }}</span>
						<button type="button" class="h-7 rounded border border-gray-300 bg-white px-2.5 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50" @click="open_recap_preview">{{ __("Aperçu HTML/PDF") }}</button>
						<button type="button" class="dmr-xlsx-btn h-7 rounded px-2.5 text-[11.5px] font-medium" :disabled="recap_preview_exporting" @click="export_recap_xlsx">{{ __("Exporter XLSX") }}</button>
					</div>
				</div>
				<div class="overflow-x-auto">
					<table class="w-full border-collapse text-left text-[11.5px]">
						<thead>
							<tr class="dmr-grid-head text-[10.5px] uppercase tracking-wider">
								<th
									v-for="col in columns"
									:key="col.key"
									class="whitespace-nowrap px-2.5 py-2.5 font-semibold"
									:class="[
										col.key === 'mois' ? 'dmr-sticky-col sticky left-0 z-10' : 'text-right',
										col.key === 'tva_a_payer' || col.key === 'total' ? 'dmr-highlight-col' : '',
									]"
								>
									{{ col.label }}
								</th>
							</tr>
						</thead>
						<tbody class="dmr-grid-body font-mono">
							<template v-if="loading && !payload">
								<tr v-for="i in 6" :key="i">
									<td :colspan="Math.max(columns.length, 6)" class="px-3 py-2.5">
										<div class="dmr-skeleton h-4 w-3/4 animate-pulse rounded" />
									</td>
								</tr>
							</template>
							<template v-else-if="visible_rows.length">
								<tr
									v-for="(row, ridx) in visible_rows"
									:key="`${row.mois}-${ridx}`"
									class="dmr-grid-row cursor-pointer transition-colors"
									@click="open_month_fiche(row.mois)"
								>
									<td
										v-for="col in columns"
										:key="col.key"
										class="whitespace-nowrap px-2.5 py-2 tabular-nums"
										:class="[
											col.key === 'mois' ? 'dmr-sticky-col dmr-link sticky left-0 z-10 font-semibold' : 'text-right',
											col.key === 'tva_a_payer' || col.key === 'total' ? 'dmr-highlight-col font-bold' : '',
											col.key === 'tva_deductible' ? 'dmr-ok-text' : '',
											is_ecart_alert(row[col.key]) ? 'dmr-ecart-cell font-bold' : '',
										]"
									>
										<template v-if="col.key === 'mois'">
											{{ row.mois }}
											<span v-if="ecart_months.has(String(row.mois).padStart(2, '0')) && source !== 'ecarts'" class="ml-1 text-amber-500">●</span>
										</template>
										<template v-else>{{ fmt(row[col.key]) }}</template>
									</td>
								</tr>
							</template>
							<template v-else>
								<tr>
									<td :colspan="Math.max(columns.length, 6)" class="dmr-lbl px-6 py-10 text-center font-sans">
										{{ __("Aucune donnée disponible.") }}
									</td>
								</tr>
							</template>
						</tbody>
						<tfoot v-if="totals_row && !loading" class="dmr-total-row font-mono font-bold">
							<template v-if="Array.isArray(totals_row)">
								<tr v-for="(tr, tidx) in totals_row" :key="tidx">
									<td
										v-for="col in columns"
										:key="col.key"
										class="whitespace-nowrap px-2.5 py-2.5 tabular-nums"
										:class="col.key === 'mois' ? 'sticky left-0 z-10 dmr-total-row' : 'text-right'"
									>
										{{ col.key === "mois" ? (tr.mois || "TOTAL") : fmt(tr[col.key]) }}
									</td>
								</tr>
							</template>
							<tr v-else>
								<td
									v-for="col in columns"
									:key="col.key"
									class="whitespace-nowrap px-2.5 py-2.5 tabular-nums"
									:class="[
										col.key === 'mois' ? 'sticky left-0 z-10 dmr-total-row' : 'text-right',
										col.key === 'tva_deductible' ? 'dmr-net-pos' : '',
										col.key === 'total' ? 'dmr-net-amber' : '',
									]"
								>
									{{ col.key === "mois" ? "TOTAL" : fmt(totals_row[col.key]) }}
								</td>
							</tr>
						</tfoot>
					</table>
				</div>
			</section>

			<!-- ══ VIEW 2: TABLEAU DE BORD ════════════════════════════════════════ -->
			<section v-else-if="active_mode === 'dashboard'" class="space-y-4">
				<div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
					<div class="dmr-card rounded-xl p-3.5">
						<div class="dmr-lbl text-[11px] font-semibold uppercase tracking-wider">{{ __("Chiffre d'affaires TTC") }}</div>
						<div class="dmr-strong mt-1 font-mono text-[18px] font-bold tabular-nums">{{ fmt(calcule_totals.ttc) }}</div>
					</div>
					<div class="dmr-card rounded-xl p-3.5">
						<div class="dmr-link text-[11px] font-semibold uppercase tracking-wider">{{ __("TVA Collectée (7%+19%)") }}</div>
						<div class="dmr-link mt-1 font-mono text-[18px] font-bold tabular-nums">{{ fmt(flt(calcule_totals.tva7) + flt(calcule_totals.tva19)) }}</div>
					</div>
					<div class="dmr-card rounded-xl p-3.5">
						<div class="dmr-ok-text text-[11px] font-semibold uppercase tracking-wider">{{ __("TVA Déductible (AC)") }}</div>
						<div class="dmr-ok-text mt-1 font-mono text-[18px] font-bold tabular-nums">{{ fmt(calcule_totals.tva_deductible) }}</div>
					</div>
					<div class="dmr-kpi-dark rounded-xl p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wider opacity-75">{{ __("Total à payer (Calculé)") }}</div>
						<div class="dmr-net-amber mt-1 font-mono text-[18px] font-bold tabular-nums">{{ fmt(dash.total_a_payer_cumule ?? calcule_totals.total) }}</div>
					</div>
				</div>

				<div class="dmr-card rounded-xl p-4">
					<div class="mb-4 flex flex-wrap items-center justify-between gap-2">
						<div>
							<h2 class="dmr-strong text-[14px] font-semibold">{{ __("Évolution mensuelle — TVA Collectée vs TVA Déductible (AC)") }}</h2>
							<p class="dmr-lbl text-[12px]">
								{{ __("Exercice") }} {{ annee }} ·
								{{ __("Déclaré cumulé :") }} <span class="font-mono">{{ fmt(declare_totals.total) }}</span>
							</p>
						</div>
						<div class="flex items-center gap-3 text-[11px]">
							<span class="dmr-lbl inline-flex items-center gap-1.5"><span class="size-2.5 rounded-sm bg-blue-600" />{{ __("TVA Collectée") }}</span>
							<span class="dmr-lbl inline-flex items-center gap-1.5"><span class="size-2.5 rounded-sm bg-emerald-500" />{{ __("TVA Déductible") }}</span>
						</div>
					</div>

					<div class="dmr-chart-axis grid h-[210px] grid-cols-12 items-end gap-2 px-1 pt-4">
						<div
							v-for="b in chart_bars"
							:key="b.m"
							class="flex h-full cursor-pointer items-end justify-center gap-1"
							:title="`${b.m} — Collectée: ${fmt(b.col)} | Déductible: ${fmt(b.ded)}`"
							@click="open_month_fiche(b.m)"
						>
							<div class="w-3 rounded-t bg-blue-600 transition-all sm:w-4" :style="{ height: `${b.hCol}px` }" />
							<div class="w-3 rounded-t bg-emerald-500 transition-all sm:w-4" :style="{ height: `${b.hDed}px` }" />
						</div>
					</div>
					<div class="dmr-faint grid grid-cols-12 gap-2 px-1 pt-2 text-center font-mono text-[11px]">
						<div v-for="b in chart_bars" :key="b.m">{{ b.m }}</div>
					</div>
				</div>
			</section>

			<!-- ══ VIEW 3: FICHE MOIS ═════════════════════════════════════════════ -->
			<section v-else-if="active_mode === 'fiche'">
				<div class="dmr-card mx-auto max-w-[900px] space-y-4 rounded-xl p-5">
					<div class="dmr-head-border flex flex-wrap items-center justify-between gap-2 pb-3">
						<div>
							<h2 class="dmr-strong text-[16px] font-bold">
								{{ __("Fiche Mensuelle de Déclaration — Mois") }}
								<span class="dmr-link font-mono">{{ fiche_month }}</span> / {{ annee }}
							</h2>
							<p class="dmr-lbl text-[12px]">{{ context_headline }} · {{ __("Aide à la saisie sur le portail fiscal") }}</p>
						</div>
						<div class="flex items-center gap-2">
							<select v-model="fiche_month" class="dmr-input w-36 font-mono font-semibold">
								<option v-for="m in MONTHS" :key="m" :value="m">{{ m }} — {{ MONTH_NAMES[m] }}</option>
							</select>
							<button
								v-if="fiche_calc_doc?.name"
								type="button"
								class="dmr-btn-outline h-8 px-2.5 text-[11.5px]"
								@click="open_declaration_doc(fiche_calc_doc.name)"
							>
								{{ __("Ouvrir DM") }}
							</button>
							<button
								v-if="fiche_decl_doc?.name"
								type="button"
								class="dmr-btn-outline h-8 px-2.5 text-[11.5px]"
								@click="open_mensuelle_doc(fiche_decl_doc.name)"
							>
								{{ __("Ouvrir Mensuelle") }}
							</button>
						</div>
					</div>

					<div class="grid grid-cols-1 gap-3 text-[12px] md:grid-cols-2">
						<div class="dmr-subcard space-y-2 rounded-xl p-3.5">
							<div class="dmr-strong dmr-head-border pb-1.5 font-semibold">{{ __("1. TVA Collectée (Ventes)") }}</div>
							<div class="flex justify-between"><span class="dmr-lbl">Base HT 7%</span><span class="font-mono">{{ fmt(fiche_row.ht7) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">TVA 7%</span><span class="font-mono font-semibold">{{ fmt(fiche_row.tva7) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">Base HT 19%</span><span class="font-mono">{{ fmt(fiche_row.ht19) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">TVA 19%</span><span class="font-mono font-semibold">{{ fmt(fiche_row.tva19) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">VT en suspension</span><span class="font-mono">{{ fmt(fiche_row.vt_susp) }}</span></div>
							<div class="dmr-top-border dmr-link flex justify-between pt-1.5 font-bold"><span>Total TTC</span><span class="font-mono">{{ fmt(fiche_row.ttc) }}</span></div>
						</div>

						<div class="dmr-subcard space-y-2 rounded-xl p-3.5">
							<div class="dmr-strong dmr-head-border pb-1.5 font-semibold">{{ __("2. TVA Déductible & Taxes") }}</div>
							<div class="flex justify-between"><span class="dmr-lbl">Base Achats (AC)</span><span class="font-mono">{{ fmt(fiche_row.ded_base) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">TVA Déductible (AC)</span><span class="dmr-ok-text font-mono font-semibold">{{ fmt(fiche_row.tva_deductible) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">TCL</span><span class="font-mono">{{ fmt(fiche_row.tcl) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">Droit de Timbre (DT)</span><span class="font-mono">{{ fmt(fiche_row.timbre) }}</span></div>
							<div class="flex justify-between"><span class="dmr-lbl">TVA à payer (P)</span><span class="dmr-link font-mono font-semibold">{{ fmt(fiche_row.tva_a_payer) }}</span></div>
							<div class="dmr-top-border flex justify-between pt-1.5 font-bold"><span class="dmr-strong">Crédit à reporter (R)</span><span class="dmr-ok-text font-mono">{{ fmt(fiche_row.credit_suivant) }}</span></div>
						</div>

						<div class="dmr-subcard space-y-2 rounded-xl p-3.5 md:col-span-2">
							<div class="dmr-strong dmr-head-border pb-1.5 font-semibold">{{ __("3. Retenues & Charges Sociales") }}</div>
							<div class="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-3">
								<div class="flex justify-between"><span class="dmr-lbl">S.BRUT</span><span class="font-mono">{{ fmt(fiche_row.gross) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">CNSS</span><span class="font-mono">{{ fmt(fiche_row.cnss) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">S.IMPOS</span><span class="font-mono">{{ fmt(fiche_row.s_impos) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">IRPP</span><span class="font-mono">{{ fmt(fiche_row.irpp) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">CSS</span><span class="font-mono">{{ fmt(fiche_row.css) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">TFP</span><span class="font-mono">{{ fmt(fiche_row.tfp) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">FOPROLOS</span><span class="font-mono">{{ fmt(fiche_row.foprolos) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">RS 1%</span><span class="font-mono">{{ fmt(fiche_row.rs1) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">RS 3%</span><span class="font-mono">{{ fmt(fiche_row.rs3) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">Loyer</span><span class="font-mono">{{ fmt(fiche_row.loyer) }}</span></div>
								<div class="flex justify-between"><span class="dmr-lbl">RS Loyer</span><span class="font-mono">{{ fmt(fiche_row.rs_loyer) }}</span></div>
								<div class="dmr-link flex justify-between font-bold"><span>TOTAL</span><span class="font-mono">{{ fmt(fiche_row.total) }}</span></div>
							</div>
						</div>
					</div>
				</div>
			</section>

			<!-- ══ VIEW 4: VUE XLSX ═══════════════════════════════════════════════ -->
			<section v-else-if="active_mode === 'xlsx'" class="dmr-card overflow-hidden rounded-xl">
				<div class="dmr-xlsx-bar flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-[12px]">
					<span class="dmr-ok-text font-semibold">{{ __("Aperçu matriciel prêt pour export Excel (.csv)") }}</span>
					<div class="flex items-center gap-1.5">
						<button type="button" class="h-7 rounded border border-gray-300 bg-white px-2.5 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50" @click="open_recap_preview">{{ __("Aperçu HTML/PDF") }}</button>
						<button type="button" class="dmr-xlsx-btn h-7 rounded px-2.5 font-medium" :disabled="recap_preview_exporting" @click="export_recap_xlsx">{{ __("Exporter XLSX") }}</button>
					<button type="button" class="dmr-xlsx-btn h-7 rounded px-2.5 font-medium" @click="export_csv">
						{{ __("Télécharger CSV") }}
					</button>
					</div>
				</div>
				<div class="overflow-x-auto">
					<table class="w-full border-collapse text-left font-mono text-[11px]">
						<thead>
							<tr class="dmr-grid-head">
								<th
									v-for="(col, idx) in columns"
									:key="col.key"
									class="dmr-cell-border whitespace-nowrap px-2 py-1.5 font-semibold"
									:class="col.key === 'mois' ? 'text-left' : 'text-right'"
								>
									{{ excel_col_letter(idx) }}:{{ col.label }}
								</th>
							</tr>
						</thead>
						<tbody class="dmr-grid-body">
							<tr v-for="(row, ridx) in visible_rows" :key="`${row.mois}-${ridx}`" class="dmr-grid-row">
								<td
									v-for="col in columns"
									:key="col.key"
									class="dmr-cell-border whitespace-nowrap px-2 py-1.5"
									:class="col.key === 'mois' ? 'dmr-strong font-semibold' : 'text-right'"
								>
									{{ col.key === "mois" ? row.mois : fmt_raw(row[col.key]) }}
								</td>
							</tr>
							<tr v-if="totals_row && !Array.isArray(totals_row)" class="dmr-xlsx-total font-bold">
								<td
									v-for="col in columns"
									:key="col.key"
									class="dmr-cell-border whitespace-nowrap px-2 py-1.5"
									:class="col.key === 'mois' ? 'text-left' : 'text-right'"
								>
									{{ col.key === "mois" ? "TOTAL" : fmt_raw(totals_row[col.key]) }}
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>
		</main>
		<DmPreviewDrawer
			:open="recap_preview_open"
			:title="__('Récapitulatif Déclaration Mensuelle (Jinja / XLSX)')"
			:engine="recap_preview_engine"
			:filename="recap_preview_filename"
			:loading="recap_preview_loading"
			:exporting="recap_preview_exporting"
			:error="recap_preview_error"
			:pdf-warning="recap_preview_warning"
			:html="recap_preview_html"
			:pdf-url="recap_preview_pdf_url"
			v-model:view="recap_preview_view"
			@close="recap_preview_open = false"
			@refresh="refresh_recap_preview"
			@export-xlsx="export_recap_xlsx"
		/>
	</div>
</template>

<style scoped>
/* ── Light Design Tokens ─────────────────────────────────────────────────── */
.dmr-island {
	--dm-canvas: #f5f6f8;
	--dm-surface: #ffffff;
	--dm-surface-alt: rgba(248, 250, 252, 0.72);
	--dm-surface-head: #f8fafc;
	--dm-surface-track: #f1f5f9;
	--dm-surface-hover: rgba(239, 246, 255, 0.45);
	--dm-border: #e2e8f0;
	--dm-border-input: #d1d5db;
	--dm-divider: #f1f5f9;
	--dm-text: #0f172a;
	--dm-text-sec: #334155;
	--dm-text-muted: #64748b;
	--dm-text-faint: #94a3b8;
	--dm-link: #1d4ed8;
	--dm-ok-bg: #ecfdf5;
	--dm-ok-fg: #047857;
	--dm-ok-bd: #a7f3d0;
	--dm-warn-bg: #fffbeb;
	--dm-warn-fg: #92400e;
	--dm-warn-bd: #fde68a;
	--dm-err-bg: #fef2f2;
	--dm-err-fg: #b91c1c;
	--dm-err-bd: #fecaca;
	--dm-hi-bg: rgba(239, 246, 255, 0.55);
	--dm-total-bg: #0f172a;
	--dm-total-fg: #ffffff;
	--dm-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	--dm-skeleton: #e2e8f0;

	background: var(--dm-canvas);
	color: var(--dm-text);
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	-webkit-font-smoothing: antialiased;
}

/* ── Exact Frappe Espresso Dark Mode Tokens ──────────────────────────────── */
.dmr-island.is-dark,
:global([data-theme="dark"] .dmr-island) {
	--dm-canvas: #171717;
	--dm-surface: #1f1f1f;
	--dm-surface-alt: #242424;
	--dm-surface-head: #242424;
	--dm-surface-track: #292929;
	--dm-surface-hover: #292929;
	--dm-border: #383838;
	--dm-border-input: #424242;
	--dm-divider: #292929;
	--dm-text: #f8f8f8;
	--dm-text-sec: #d9d9d9;
	--dm-text-muted: #999999;
	--dm-text-faint: #7a7a7a;
	--dm-link: #76bef9;
	--dm-ok-bg: #0a3020;
	--dm-ok-fg: #7edaa1;
	--dm-ok-bd: #173b2c;
	--dm-warn-bg: #3d2c0a;
	--dm-warn-fg: #fcd34d;
	--dm-warn-bd: #5c4312;
	--dm-err-bg: #4c0d0d;
	--dm-err-fg: #f79596;
	--dm-err-bd: #6b1515;
	--dm-hi-bg: rgba(15, 35, 61, 0.72);
	--dm-total-bg: #292929;
	--dm-total-fg: #f8f8f8;
	--dm-shadow: none;
	--dm-skeleton: #292929;

	color-scheme: dark;
}

.dmr-card { background: var(--dm-surface); border: 1px solid var(--dm-border); box-shadow: var(--dm-shadow); }
.dmr-subcard { background: var(--dm-surface-head); border: 1px solid var(--dm-border); }
.dmr-card-bar { background: var(--dm-surface-alt); border-bottom: 1px solid var(--dm-border); }
.dmr-head-border { border-bottom: 1px solid var(--dm-border); }
.dmr-top-border { border-top: 1px solid var(--dm-border); }
.dmr-chart-axis { border-bottom: 1px solid var(--dm-border); }
.dmr-grid-head { background: var(--dm-surface-head); border-bottom: 1px solid var(--dm-border); color: var(--dm-text-muted); }
.dmr-grid-body > tr + tr { border-top: 1px solid var(--dm-divider); }
.dmr-grid-row:hover { background: var(--dm-surface-hover); }
.dmr-sticky-col { background: var(--dm-surface); }
.dmr-grid-head .dmr-sticky-col { background: var(--dm-surface-head); }
.dmr-highlight-col { background: var(--dm-hi-bg); }
.dmr-ecart-cell { background: var(--dm-warn-bg); color: var(--dm-warn-fg); }
.dmr-total-row { background: var(--dm-total-bg); color: var(--dm-total-fg); }
.dmr-kpi-dark { background: var(--dm-total-bg); color: var(--dm-total-fg); border: 1px solid var(--dm-border); }
.dmr-net-pos { color: #6ee7b7; }
.dmr-net-amber { color: #fcd34d; }
.dmr-strong { color: var(--dm-text); }
.dmr-lbl { color: var(--dm-text-muted); }
.dmr-faint { color: var(--dm-text-faint); }
.dmr-link { color: var(--dm-link); }
.dmr-ok-text { color: var(--dm-ok-fg); }
.dmr-skeleton { background: var(--dm-skeleton); }

.dmr-pill-ok { display: inline-flex; padding: 2px 8px; border-radius: 9999px; background: var(--dm-ok-bg); color: var(--dm-ok-fg); border: 1px solid var(--dm-ok-bd); }
.dmr-pill-warn { display: inline-flex; padding: 2px 8px; border-radius: 9999px; background: var(--dm-warn-bg); color: var(--dm-warn-fg); border: 1px solid var(--dm-warn-bd); }
.dmr-pill-neutral { display: inline-flex; padding: 2px 8px; border-radius: 9999px; background: var(--dm-surface-track); color: var(--dm-text-sec); border: 1px solid var(--dm-border); }
.dmr-err-box { background: var(--dm-err-bg); color: var(--dm-err-fg); border: 1px solid var(--dm-err-bd); }

.dmr-mode-track { background: var(--dm-surface-track); border: 1px solid var(--dm-border); }
.dmr-mode-btn {
	padding: 5px 11px;
	border-radius: 7px;
	font-size: 12px;
	font-weight: 500;
	color: var(--dm-text-muted);
	white-space: nowrap;
	background: transparent;
	border: 0;
	cursor: pointer;
	transition: all 0.15s ease;
}
.dmr-mode-btn:hover { color: var(--dm-text); }
.dmr-mode-btn.is-active {
	background: var(--dm-surface);
	color: var(--dm-link);
	font-weight: 600;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.dmr-xlsx-bar { background: var(--dm-ok-bg); border-bottom: 1px solid var(--dm-ok-bd); }
.dmr-xlsx-btn { background: #047857; color: #ffffff; border: 0; cursor: pointer; }
.dmr-xlsx-total { background: var(--dm-surface-track); color: var(--dm-text); }
.dmr-cell-border { border-right: 1px solid var(--dm-border); }

.dmr-input {
	height: 32px;
	background: var(--dm-surface);
	border: 1px solid var(--dm-border-input);
	border-radius: 8px;
	padding: 0 9px;
	font-size: 12px;
	color: var(--dm-text);
}
.dmr-input:focus { outline: none; border-color: var(--dm-link); box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14); }
.dmr-btn-outline {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	border-radius: 8px;
	background: var(--dm-surface);
	border: 1px solid var(--dm-border);
	color: var(--dm-text-sec);
	font-weight: 500;
	cursor: pointer;
}
.dmr-btn-outline:hover { background: var(--dm-surface-track); color: var(--dm-text); }

@media print {
	.no-print { display: none !important; }
	.dmr-card { box-shadow: none; }
}
</style>

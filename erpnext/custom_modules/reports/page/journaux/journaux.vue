<!-- Journaux — Consultation des journaux auxiliaires (Détaillé, Centralisé par
     compte, Centralisé Journal/Mois, Général).

     Backed by erpnext.custom_modules.reports.journaux_api.get_journaux.
     No year dropdown: the active Exercice comes exclusively from the global
     accounting context chooser (axeane_context). -->
<script setup>
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref, watch } from "vue";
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

const API = "erpnext.custom_modules.reports.journaux_api";
const PAGE_SIZE = 200;

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── Filters (NO year dropdown — global fiscal year chooser drives Exercice) ──
const type_journal = ref("Detaille");
const journal = ref("Tous");
const period_type = ref("Mensuelle");
const month = ref("Janvier");
const quarter = ref("T1");
const from_date = ref("");
const to_date = ref("");
const search_q = ref("");
const devise = ref("TND");
const page = ref(1);

const journal_options = ref([]);
const currency_options = ref(["TND", "EUR", "USD"]);
const months = ref([
	"Janvier", "Fevrier", "Mars", "Avril", "Mai", "Juin",
	"Juillet", "Aout", "Septembre", "Octobre", "Novembre", "Decembre",
]);
const quarters = ref(["T1", "T2", "T3", "T4"]);

const loading = ref(false);
const exporting = ref(false);
const api_error = ref("");
const payload = ref(null);
const hovered_mvt = ref("");

const context_headline = computed(() => {
	const ctx = payload.value?.context || window.axeane?.context?.get?.() || frappe.boot?.axeane_context || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
});
const annee = computed(() => payload.value?.period?.annee || "");
const totals = computed(() => payload.value?.totals || { debit: 0, credit: 0, solde: 0, equilibre: true, subtotal_debit: 0, subtotal_credit: 0, subtotal_solde: 0, raw_count: 0, filtered_count: 0 });
const rows = computed(() => payload.value?.rows || []);
const total_rows = computed(() => payload.value?.total_rows || 0);
const total_pages = computed(() => Math.max(1, Math.ceil(total_rows.value / PAGE_SIZE)));

const range_label = computed(() => {
	if (!total_rows.value) return "";
	const start = (page.value - 1) * PAGE_SIZE + 1;
	const end = Math.min(page.value * PAGE_SIZE, total_rows.value);
	return `${start}–${end} sur ${total_rows.value}`;
});

const period_label = computed(() => {
	if (period_type.value === "Mensuelle") return month.value;
	if (period_type.value === "Trimestrielle") return quarter.value;
	if (period_type.value === "Personnalisee" && from_date.value && to_date.value) {
		return `${from_date.value} → ${to_date.value}`;
	}
	return annee.value ? `Annuelle ${annee.value}` : __("Annuelle");
});

const table_title = computed(() => {
	const j = journal.value === "Tous" ? __("Tous journaux") : journal.value;
	if (type_journal.value === "Detaille") return `${__("Écritures détaillées")} — ${j} · ${period_label.value}`;
	if (type_journal.value === "Centralise_compte") return `${__("Journal centralisé par compte")} (${j} · ${period_label.value})`;
	if (type_journal.value === "Centralise") return `${__("Journal centralisé (Journal / Mois)")} (${j} · ${period_label.value})`;
	return `${__("Journal général par mois")} (${period_label.value})`;
});

// ── Formatting ───────────────────────────────────────────────────────────────
const TN_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});
function fmt_tn(val) {
	return TN_FMT.format(flt(val));
}
function fmt_date_fr(iso) {
	if (!iso || typeof iso !== "string" || !iso.includes("-")) return iso || "—";
	const [y, m, d] = iso.slice(0, 10).split("-");
	return y && m && d ? `${d}-${m}-${y}` : iso;
}

// ── Data fetching ────────────────────────────────────────────────────────────
async function load_options() {
	try {
		const res = await frappe.xcall(`${API}.get_journaux_options`);
		if (res?.journals) journal_options.value = res.journals;
		if (res?.currencies?.length) currency_options.value = res.currencies;
		if (res?.months?.length) months.value = res.months;
		if (res?.quarters?.length) quarters.value = res.quarters;
	} catch {
		// keep defaults
	}
}

async function load_report() {
	loading.value = true;
	api_error.value = "";
	try {
		const res = await frappe.xcall(`${API}.get_journaux`, {
			type_journal: type_journal.value,
			journal: journal.value,
			period_type: period_type.value,
			month: month.value,
			quarter: quarter.value,
			from_date: period_type.value === "Personnalisee" ? from_date.value : null,
			to_date: period_type.value === "Personnalisee" ? to_date.value : null,
			devise: devise.value,
			search: search_q.value,
			page: page.value,
			page_size: PAGE_SIZE,
		});
		payload.value = res || null;
		if (res?.period && !from_date.value) {
			from_date.value = res.period.from_date || "";
			to_date.value = res.period.to_date || "";
		}
	} catch (error) {
		api_error.value = error?.message || __("Erreur lors du chargement des journaux.");
	} finally {
		loading.value = false;
	}
}

let search_timer = null;
function on_search_input() {
	if (search_timer) clearTimeout(search_timer);
	search_timer = setTimeout(() => {
		page.value = 1;
		load_report();
	}, 280);
}

function go_to_page(target) {
	if (target < 1 || target > total_pages.value || target === page.value) return;
	page.value = target;
	load_report();
}

function open_source_entry(row) {
	if (!row?.source_entry_doctype || !row?.source_entry) return;
	const slug = {
		"Payable Transaction": "payable",
		"Receivable Transaction": "receivable",
		"Treasury Transaction": "treasury",
		"Declaration Transaction": "declaration",
	}[row.source_entry_doctype];
	if (slug) frappe.set_route(slug, "inspect", row.source_entry);
	else frappe.set_route("Form", row.source_entry_doctype, row.source_entry);
}

function open_lettrage() {
	frappe.set_route("lettrage");
}

// ── CSV Export & Print ───────────────────────────────────────────────────────
async function export_csv() {
	exporting.value = true;
	try {
		const res = await frappe.xcall(`${API}.get_journaux`, {
			type_journal: type_journal.value,
			journal: journal.value,
			period_type: period_type.value,
			month: month.value,
			quarter: quarter.value,
			from_date: period_type.value === "Personnalisee" ? from_date.value : null,
			to_date: period_type.value === "Personnalisee" ? to_date.value : null,
			devise: devise.value,
			search: search_q.value,
			page: 1,
			page_size: 2000,
		});
		const export_rows = res?.rows || [];
		const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
		let lines = [];
		if (type_journal.value === "Detaille") {
			lines.push(["Mvt", "Jrn", "Compte", "Date", "Libelle", "Tresorerie", "Debit", "Credit", "Lettrage", "NDoc"].join(";"));
			export_rows.forEach((r) =>
				lines.push([esc(r.mvt), esc(r.journal), esc(r.compte), r.posting_date, esc(r.libelle), esc(r.tresorerie), flt(r.debit).toFixed(3), flt(r.credit).toFixed(3), esc(r.lettrage), esc(r.ref_doc)].join(";"))
			);
		} else if (type_journal.value === "Centralise_compte") {
			lines.push(["Jrn", "Compte", "Nb_lignes", "Debit", "Credit", "Solde"].join(";"));
			export_rows.forEach((r) =>
				lines.push([esc(r.journal), esc(r.compte), r.count, flt(r.debit).toFixed(3), flt(r.credit).toFixed(3), flt(r.solde).toFixed(3)].join(";"))
			);
		} else if (type_journal.value === "Centralise") {
			lines.push(["Jrn", "Mois", "Nb_lignes", "Debit", "Credit", "Solde"].join(";"));
			export_rows.forEach((r) =>
				lines.push([esc(r.journal), r.mois, r.count, flt(r.debit).toFixed(3), flt(r.credit).toFixed(3), flt(r.solde).toFixed(3)].join(";"))
			);
		} else {
			lines.push(["Mois", "Nb_lignes", "Debit", "Credit", "Solde"].join(";"));
			export_rows.forEach((r) =>
				lines.push([r.mois, r.count, flt(r.debit).toFixed(3), flt(r.credit).toFixed(3), flt(r.solde).toFixed(3)].join(";"))
			);
		}
		const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		a.href = url;
		a.download = `journaux_${type_journal.value}_${journal.value}_${annee.value || "EX"}.csv`;
		a.click();
		URL.revokeObjectURL(url);
		frappe.show_alert({ message: __("Export CSV téléchargé ({0} lignes)", [export_rows.length]), indicator: "green" });
	} catch (error) {
		frappe.show_alert({ message: error?.message || __("Erreur d'export"), indicator: "red" });
	} finally {
		exporting.value = false;
	}
}

function journal_badge_class(code) {
	const j = String(code || "").trim().toUpperCase();
	if (j === "ATB") return "jrn-b-ATB";
	if (j === "BTK") return "jrn-b-BTK";
	if (j === "AC") return "jrn-b-AC";
	if (j === "VT") return "jrn-b-VT";
	if (j === "BQ" || j === "CA") return "jrn-b-BQ";
	return "jrn-b-default";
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
	p.add_inner_button(__("Lettrage"), () => open_lettrage());
	p.add_inner_button(__("Actualiser"), () => load_report());
	p.add_inner_button(__("Imprimer"), () => window.print());
	p.set_primary_action(__("Exporter"), () => export_csv());
}

function on_context_changed() {
	from_date.value = "";
	to_date.value = "";
	page.value = 1;
	load_report();
}

watch([type_journal, journal, period_type, month, quarter, devise], () => {
	page.value = 1;
	if (period_type.value !== "Personnalisee") load_report();
});

onMounted(async () => {
	window.$(document).on("page-change.jrn-island", () => nextTick(sync_desk_buttons));
	window.$(document).on("axeane-context-change.jrn-island", on_context_changed);
	setTimeout(sync_desk_buttons, 60);
	await load_options();
	await load_report();
});

onUnmounted(() => {
	window.$(document).off("page-change.jrn-island");
	window.$(document).off("axeane-context-change.jrn-island");
	clear_desk_buttons();
});
</script>

<template>
	<div class="jrn-island h-full overflow-y-auto" :class="is_dark ? 'is-dark' : ''">
		<div v-if="render_error" class="mx-auto w-full max-w-[1440px] px-4 pt-4">
			<pre class="jrn-err-box whitespace-pre-wrap rounded-xl p-3.5 text-[13px]">{{ render_error }}</pre>
		</div>

		<main class="mx-auto w-full max-w-[1440px] space-y-4 p-4 pb-16">
			<!-- Context Sub-bar -->
			<div class="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
				<div class="jrn-lbl flex items-center gap-2">
					<span class="jrn-strong font-semibold">{{ context_headline || __("Contexte comptable") }}</span>
					<span class="jrn-faint">·</span>
					<span>{{ __("Journaux auxiliaires") }}</span>
				</div>
				<div class="flex items-center gap-2">
					<span class="jrn-pill-blue font-mono">
						{{ annee ? `EX ${annee}` : "" }} · {{ payload?.currency || devise }}
					</span>
					<span class="font-mono" :class="totals.equilibre ? 'jrn-pill-ok' : 'jrn-pill-warn'">
						{{ totals.equilibre ? `${__("Équilibré")} (${fmt_tn(totals.solde)})` : `${__("Écart")} (${fmt_tn(totals.solde)})` }}
					</span>
					<span v-if="payload?.execution_seconds !== undefined" class="jrn-faint font-mono text-[10.5px]">
						{{ (payload.execution_seconds * 1000).toFixed(0) }} ms
					</span>
				</div>
			</div>

			<!-- Filter Bar (NO year dropdown — Exercice comes from global chooser) -->
			<section class="jrn-card no-print grid grid-cols-2 gap-2.5 rounded-xl p-3 md:grid-cols-3 lg:grid-cols-6">
				<div>
					<label class="jrn-flabel">{{ __("Type journal") }}</label>
					<select v-model="type_journal" class="jrn-input font-medium">
						<option value="Detaille">{{ __("Détaillé") }}</option>
						<option value="Centralise_compte">{{ __("Centralisé (par compte)") }}</option>
						<option value="Centralise">{{ __("Centralisé (Jrn / Mois)") }}</option>
						<option value="General">{{ __("Général (par mois)") }}</option>
					</select>
				</div>
				<div>
					<label class="jrn-flabel">{{ __("Code Journal") }}</label>
					<select v-model="journal" class="jrn-input font-mono">
						<option value="Tous">{{ __("Tous") }}</option>
						<option v-for="j in journal_options" :key="j.name" :value="j.name">
							{{ j.name }}{{ j.journal_name ? ` — ${j.journal_name}` : "" }}
						</option>
					</select>
				</div>
				<div>
					<label class="jrn-flabel">{{ __("Périodicité") }}</label>
					<select v-model="period_type" class="jrn-input">
						<option value="Mensuelle">{{ __("Mensuelle") }}</option>
						<option value="Trimestrielle">{{ __("Trimestrielle") }}</option>
						<option value="Annuelle">{{ __("Annuelle") }}</option>
						<option value="Personnalisee">{{ __("Personnalisée") }}</option>
					</select>
				</div>
				<div>
					<template v-if="period_type === 'Mensuelle'">
						<label class="jrn-flabel">{{ __("Mois") }}</label>
						<select v-model="month" class="jrn-input">
							<option v-for="m in months" :key="m" :value="m">{{ m }}</option>
						</select>
					</template>
					<template v-else-if="period_type === 'Trimestrielle'">
						<label class="jrn-flabel">{{ __("Trimestre") }}</label>
						<select v-model="quarter" class="jrn-input font-mono font-semibold">
							<option v-for="q in quarters" :key="q" :value="q">{{ q }}</option>
						</select>
					</template>
					<template v-else-if="period_type === 'Personnalisee'">
						<label class="jrn-flabel">{{ __("Du → Au") }}</label>
						<div class="flex gap-1">
							<input v-model="from_date" type="date" class="jrn-input px-1.5 font-mono text-[11px]" @change="load_report" />
							<input v-model="to_date" type="date" class="jrn-input px-1.5 font-mono text-[11px]" @change="load_report" />
						</div>
					</template>
					<template v-else>
						<label class="jrn-flabel">{{ __("Période") }}</label>
						<input :value="annee ? `EX ${annee}` : __('Année active')" readonly class="jrn-input font-mono opacity-75" />
					</template>
				</div>
				<div>
					<label class="jrn-flabel">{{ __("Recherche / Pièce") }}</label>
					<input
						v-model="search_q"
						type="search"
						:placeholder="__('Mvt, compte, libellé, N° doc...')"
						class="jrn-input"
						@input="on_search_input"
					/>
				</div>
				<div>
					<label class="jrn-flabel">{{ __("Devise") }}</label>
					<select v-model="devise" class="jrn-input font-mono font-semibold">
						<option value="Toutes">{{ __("Toutes") }}</option>
						<option v-for="c in currency_options" :key="c" :value="c">{{ c }}</option>
					</select>
				</div>
			</section>

			<!-- API Error -->
			<div v-if="api_error" class="jrn-err-box rounded-xl p-4 text-[13px]">{{ api_error }}</div>

			<!-- 3 Global Control KPI Cards -->
			<section class="grid grid-cols-1 gap-3 md:grid-cols-3">
				<div class="jrn-card flex items-center justify-between rounded-xl p-3.5">
					<div>
						<div class="jrn-debit text-[11px] font-semibold uppercase tracking-wider">
							{{ __("Total Debit") }} ({{ period_label }})
						</div>
						<div class="jrn-debit mt-1 font-mono text-[20px] font-bold tabular-nums">
							{{ fmt_tn(totals.debit) }} <span class="text-[12px] font-medium">{{ payload?.currency || devise }}</span>
						</div>
					</div>
					<span class="jrn-kpi-icon-ok flex size-9 items-center justify-center rounded-lg">
						<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<path d="M17 7 7 17M17 17H7V7" />
						</svg>
					</span>
				</div>
				<div class="jrn-card flex items-center justify-between rounded-xl p-3.5">
					<div>
						<div class="jrn-credit text-[11px] font-semibold uppercase tracking-wider">
							{{ __("Total Credit") }} ({{ period_label }})
						</div>
						<div class="jrn-credit mt-1 font-mono text-[20px] font-bold tabular-nums">
							{{ fmt_tn(totals.credit) }} <span class="text-[12px] font-medium">{{ payload?.currency || devise }}</span>
						</div>
					</div>
					<span class="jrn-kpi-icon-err flex size-9 items-center justify-center rounded-lg">
						<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<path d="M7 17 17 7M7 7h10v10" />
						</svg>
					</span>
				</div>
				<div class="jrn-card flex items-center justify-between rounded-xl p-3.5">
					<div>
						<div class="jrn-link text-[11px] font-semibold uppercase tracking-wider">
							{{ __("Solde (contrôle D − C)") }}
						</div>
						<div class="mt-1 font-mono text-[20px] font-bold tabular-nums" :class="totals.equilibre ? 'jrn-link' : 'jrn-credit'">
							{{ fmt_tn(totals.solde) }} <span class="text-[12px] font-medium">{{ payload?.currency || devise }}</span>
						</div>
					</div>
					<span class="jrn-kpi-icon-blue flex size-9 items-center justify-center rounded-lg">
						<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1ZM2 16l3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1ZM7 21h10M12 3v18M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2" />
						</svg>
					</span>
				</div>
			</section>

			<!-- Main Journal Table -->
			<section class="jrn-card overflow-hidden rounded-xl">
				<div class="jrn-card-bar flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-[12px]">
					<div class="flex items-center gap-2">
						<h2 class="jrn-strong font-semibold">{{ table_title }}</h2>
						<span class="jrn-pill-neutral font-mono">{{ total_rows }} {{ type_journal === 'Detaille' ? __('lignes') : __('entrées') }}</span>
					</div>
					<span v-if="type_journal === 'Detaille'" class="jrn-lbl text-[11px]">
						{{ __("Survolez un Mvt pour surligner toutes les lignes de la même écriture.") }}
					</span>
				</div>

				<div class="overflow-x-auto">
					<!-- DETAILLE TABLE -->
					<table v-if="type_journal === 'Detaille'" class="w-full min-w-[980px] border-collapse text-left text-[12px]">
						<thead>
							<tr class="jrn-grid-head text-[10.5px] uppercase tracking-wider">
								<th class="w-10 px-2 py-2.5 text-center">#</th>
								<th class="w-[115px] px-2 py-2.5">{{ __("Mvt") }}</th>
								<th class="w-[62px] px-2 py-2.5">{{ __("Jrn") }}</th>
								<th class="min-w-[220px] px-2 py-2.5">{{ __("Compte") }}</th>
								<th class="w-[95px] px-2 py-2.5">{{ __("Date") }}</th>
								<th class="min-w-[180px] px-2 py-2.5">{{ __("Libelle") }}</th>
								<th class="w-[95px] px-2 py-2.5">{{ __("Tresorerie") }}</th>
								<th class="w-[115px] px-2 py-2.5 text-right">{{ __("Debit") }}</th>
								<th class="w-[115px] px-2 py-2.5 text-right">{{ __("Credit") }}</th>
								<th class="w-[75px] px-2 py-2.5">{{ __("Lettrage") }}</th>
								<th class="w-[120px] px-3 py-2.5">{{ __("N Doc") }}</th>
							</tr>
						</thead>
						<tbody class="jrn-grid-body">
							<template v-if="loading">
								<tr v-for="i in 8" :key="i">
									<td colspan="11" class="px-3 py-2.5"><div class="jrn-skeleton h-4 w-3/4 animate-pulse rounded" /></td>
								</tr>
							</template>
							<template v-else-if="rows.length">
								<tr
									v-for="(r, idx) in rows"
									:key="r.name || idx"
									class="jrn-grid-row transition-colors"
									:class="[
										hovered_mvt && r.mvt === hovered_mvt ? 'jrn-mvt-highlight' : '',
										r.source_entry ? 'cursor-pointer' : '',
									]"
									@mouseenter="hovered_mvt = r.mvt"
									@mouseleave="hovered_mvt = ''"
									@click="open_source_entry(r)"
								>
									<td class="jrn-faint px-2 py-2 text-center font-mono">{{ (page - 1) * PAGE_SIZE + idx + 1 }}</td>
									<td class="jrn-link px-2 py-2 font-mono font-semibold">{{ r.mvt || "—" }}</td>
									<td class="px-2 py-2"><span class="jrn-badge font-mono" :class="journal_badge_class(r.journal)">{{ r.journal }}</span></td>
									<td class="jrn-strong px-2 py-2 font-medium">{{ r.compte }}</td>
									<td class="jrn-lbl whitespace-nowrap px-2 py-2 font-mono">{{ fmt_date_fr(r.posting_date) }}</td>
									<td class="jrn-lbl max-w-[260px] truncate px-2 py-2" :title="r.libelle">{{ r.libelle || "—" }}</td>
									<td class="jrn-faint px-2 py-2">{{ r.tresorerie || "—" }}</td>
									<td class="px-2 py-2 text-right font-mono tabular-nums" :class="r.debit > 0 ? 'jrn-debit font-semibold' : 'jrn-faint'">
										{{ fmt_tn(r.debit) }}
									</td>
									<td class="px-2 py-2 text-right font-mono tabular-nums" :class="r.credit > 0 ? 'jrn-credit font-semibold' : 'jrn-faint'">
										{{ fmt_tn(r.credit) }}
									</td>
									<td class="jrn-faint px-2 py-2 font-mono">{{ r.lettrage || "—" }}</td>
									<td class="jrn-lbl px-3 py-2 font-mono">{{ r.ref_doc || "—" }}</td>
								</tr>
							</template>
							<template v-else>
								<tr>
									<td colspan="11" class="jrn-lbl px-6 py-12 text-center">{{ __("Aucune écriture pour les filtres actifs.") }}</td>
								</tr>
							</template>
						</tbody>
						<tfoot v-if="rows.length" class="jrn-grid-foot font-mono font-bold">
							<tr>
								<td colspan="7" class="jrn-lbl px-3 py-2.5 font-sans font-semibold">
									{{ __("Sous-total filtré") }} ({{ totals.filtered_count }} {{ __("lignes") }})
								</td>
								<td class="jrn-debit px-2 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_debit) }}</td>
								<td class="jrn-credit px-2 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_credit) }}</td>
								<td colspan="2" class="jrn-lbl px-3 py-2.5 font-sans text-[11px] font-normal">
									{{ __("Solde :") }} {{ fmt_tn(totals.subtotal_solde) }}
								</td>
							</tr>
						</tfoot>
					</table>

					<!-- CENTRALISE PAR COMPTE -->
					<table v-else-if="type_journal === 'Centralise_compte'" class="w-full min-w-[760px] border-collapse text-left text-[12px]">
						<thead>
							<tr class="jrn-grid-head text-[10.5px] uppercase tracking-wider">
								<th class="w-[75px] px-3 py-2.5">{{ __("Jrn") }}</th>
								<th class="min-w-[280px] px-3 py-2.5">{{ __("Compte") }}</th>
								<th class="w-[100px] px-3 py-2.5 text-center">{{ __("Nb lignes") }}</th>
								<th class="w-[150px] px-3 py-2.5 text-right">{{ __("Total Debit") }}</th>
								<th class="w-[150px] px-3 py-2.5 text-right">{{ __("Total Credit") }}</th>
								<th class="w-[150px] px-3 py-2.5 text-right">{{ __("Solde (D − C)") }}</th>
							</tr>
						</thead>
						<tbody class="jrn-grid-body">
							<tr v-for="(g, i) in rows" :key="i" class="jrn-grid-row">
								<td class="px-3 py-2.5"><span class="jrn-badge font-mono" :class="journal_badge_class(g.journal)">{{ g.journal }}</span></td>
								<td class="jrn-strong px-3 py-2.5 font-semibold">{{ g.compte }}</td>
								<td class="jrn-lbl px-3 py-2.5 text-center font-mono">{{ g.count }}</td>
								<td class="jrn-debit px-3 py-2.5 text-right font-mono font-semibold tabular-nums">{{ fmt_tn(g.debit) }}</td>
								<td class="jrn-credit px-3 py-2.5 text-right font-mono font-semibold tabular-nums">{{ fmt_tn(g.credit) }}</td>
								<td class="px-3 py-2.5 text-right font-mono font-bold tabular-nums" :class="g.solde >= 0 ? 'jrn-link' : 'jrn-credit'">{{ fmt_tn(g.solde) }}</td>
							</tr>
							<tr v-if="!rows.length && !loading">
								<td colspan="6" class="jrn-lbl px-6 py-12 text-center">{{ __("Aucune donnée pour les filtres actifs.") }}</td>
							</tr>
						</tbody>
						<tfoot v-if="rows.length" class="jrn-grid-foot font-mono font-bold">
							<tr>
								<td colspan="3" class="jrn-lbl px-3 py-2.5 font-sans font-semibold">{{ __("Totaux centralisés") }}</td>
								<td class="jrn-debit px-3 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_debit) }}</td>
								<td class="jrn-credit px-3 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_credit) }}</td>
								<td class="jrn-link px-3 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_solde) }}</td>
							</tr>
						</tfoot>
					</table>

					<!-- CENTRALISE JOURNAL / MOIS OR GENERAL -->
					<table v-else class="w-full min-w-[600px] border-collapse text-left text-[12px]">
						<thead>
							<tr class="jrn-grid-head text-[10.5px] uppercase tracking-wider">
								<th v-if="type_journal === 'Centralise'" class="w-[100px] px-3 py-2.5">{{ __("Journal") }}</th>
								<th class="w-[100px] px-3 py-2.5">{{ __("Mois") }}</th>
								<th class="w-[100px] px-3 py-2.5 text-center">{{ __("Nb lignes") }}</th>
								<th class="w-[160px] px-3 py-2.5 text-right">{{ __("Total Debit") }}</th>
								<th class="w-[160px] px-3 py-2.5 text-right">{{ __("Total Credit") }}</th>
								<th class="w-[160px] px-3 py-2.5 text-right">{{ __("Solde (D − C)") }}</th>
							</tr>
						</thead>
						<tbody class="jrn-grid-body">
							<tr v-for="(g, i) in rows" :key="i" class="jrn-grid-row">
								<td v-if="type_journal === 'Centralise'" class="px-3 py-2.5">
									<span class="jrn-badge font-mono" :class="journal_badge_class(g.journal)">{{ g.journal }}</span>
								</td>
								<td class="jrn-strong px-3 py-2.5 font-mono font-semibold">{{ g.mois }}</td>
								<td class="jrn-lbl px-3 py-2.5 text-center font-mono">{{ g.count }}</td>
								<td class="jrn-debit px-3 py-2.5 text-right font-mono font-semibold tabular-nums">{{ fmt_tn(g.debit) }}</td>
								<td class="jrn-credit px-3 py-2.5 text-right font-mono font-semibold tabular-nums">{{ fmt_tn(g.credit) }}</td>
								<td class="px-3 py-2.5 text-right font-mono font-bold tabular-nums" :class="g.solde >= 0 ? 'jrn-link' : 'jrn-credit'">{{ fmt_tn(g.solde) }}</td>
							</tr>
							<tr v-if="!rows.length && !loading">
								<td :colspan="type_journal === 'Centralise' ? 6 : 5" class="jrn-lbl px-6 py-12 text-center">{{ __("Aucune donnée pour les filtres actifs.") }}</td>
							</tr>
						</tbody>
						<tfoot v-if="rows.length" class="jrn-grid-foot font-mono font-bold">
							<tr>
								<td :colspan="type_journal === 'Centralise' ? 3 : 2" class="jrn-lbl px-3 py-2.5 font-sans font-semibold">{{ __("Totaux") }}</td>
								<td class="jrn-debit px-3 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_debit) }}</td>
								<td class="jrn-credit px-3 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_credit) }}</td>
								<td class="jrn-link px-3 py-2.5 text-right tabular-nums">{{ fmt_tn(totals.subtotal_solde) }}</td>
							</tr>
						</tfoot>
					</table>
				</div>

				<!-- Pagination (Detaille mode) -->
				<div v-if="type_journal === 'Detaille' && !loading && total_rows > PAGE_SIZE" class="jrn-card-foot no-print flex items-center justify-between px-4 py-2.5">
					<span class="jrn-lbl text-[12px]">{{ range_label }}</span>
					<div class="flex items-center gap-1.5">
						<button type="button" class="jrn-btn-outline h-7 px-2.5 text-[11.5px]" :disabled="page <= 1" @click="go_to_page(page - 1)">
							{{ __("Précédent") }}
						</button>
						<button type="button" class="jrn-btn-outline h-7 px-2.5 text-[11.5px]" :disabled="page >= total_pages" @click="go_to_page(page + 1)">
							{{ __("Suivant") }}
						</button>
					</div>
				</div>
			</section>
		</main>
	</div>
</template>

<style scoped>
/* ── Light Design Tokens ─────────────────────────────────────────────────── */
.jrn-island {
	--jn-canvas: #f5f6f8;
	--jn-surface: #ffffff;
	--jn-surface-alt: rgba(248, 250, 252, 0.72);
	--jn-surface-head: #f8fafc;
	--jn-surface-track: #f1f5f9;
	--jn-surface-hover: rgba(239, 246, 255, 0.45);
	--jn-mvt-hi: #eff6ff;
	--jn-border: #e2e8f0;
	--jn-border-input: #d1d5db;
	--jn-divider: #f1f5f9;
	--jn-text: #0f172a;
	--jn-text-sec: #334155;
	--jn-text-muted: #64748b;
	--jn-text-faint: #94a3b8;
	--jn-link: #1d4ed8;
	--jn-debit: #047857;
	--jn-credit: #be123c;
	--jn-blue-bg: #eff6ff;
	--jn-blue-fg: #1d4ed8;
	--jn-blue-bd: #bfdbfe;
	--jn-ok-bg: #ecfdf5;
	--jn-ok-fg: #047857;
	--jn-ok-bd: #a7f3d0;
	--jn-warn-bg: #fffbeb;
	--jn-warn-fg: #92400e;
	--jn-warn-bd: #fde68a;
	--jn-err-bg: #fef2f2;
	--jn-err-fg: #b91c1c;
	--jn-err-bd: #fecaca;
	--jn-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	--jn-skeleton: #e2e8f0;

	background: var(--jn-canvas);
	color: var(--jn-text);
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	-webkit-font-smoothing: antialiased;
}

/* ── Exact Frappe Espresso Dark Mode Tokens ──────────────────────────────── */
.jrn-island.is-dark,
:global([data-theme="dark"] .jrn-island) {
	--jn-canvas: #171717;
	--jn-surface: #1f1f1f;
	--jn-surface-alt: #242424;
	--jn-surface-head: #242424;
	--jn-surface-track: #292929;
	--jn-surface-hover: #292929;
	--jn-mvt-hi: #0f233d;
	--jn-border: #383838;
	--jn-border-input: #424242;
	--jn-divider: #292929;
	--jn-text: #f8f8f8;
	--jn-text-sec: #d9d9d9;
	--jn-text-muted: #999999;
	--jn-text-faint: #7a7a7a;
	--jn-link: #76bef9;
	--jn-debit: #7edaa1;
	--jn-credit: #f79596;
	--jn-blue-bg: #0f233d;
	--jn-blue-fg: #76bef9;
	--jn-blue-bd: #063465;
	--jn-ok-bg: #0a3020;
	--jn-ok-fg: #7edaa1;
	--jn-ok-bd: #173b2c;
	--jn-warn-bg: #3d2c0a;
	--jn-warn-fg: #fcd34d;
	--jn-warn-bd: #5c4312;
	--jn-err-bg: #4c0d0d;
	--jn-err-fg: #f79596;
	--jn-err-bd: #6b1515;
	--jn-shadow: none;
	--jn-skeleton: #292929;

	color-scheme: dark;
}

.jrn-card { background: var(--jn-surface); border: 1px solid var(--jn-border); box-shadow: var(--jn-shadow); }
.jrn-card-bar { background: var(--jn-surface-alt); border-bottom: 1px solid var(--jn-border); }
.jrn-card-foot { background: var(--jn-surface-alt); border-top: 1px solid var(--jn-border); }
.jrn-grid-head { background: var(--jn-surface-head); border-bottom: 1px solid var(--jn-border); color: var(--jn-text-muted); }
.jrn-grid-body > tr + tr { border-top: 1px solid var(--jn-divider); }
.jrn-grid-row:hover { background: var(--jn-surface-hover); }
.jrn-mvt-highlight { background: var(--jn-mvt-hi) !important; }
.jrn-grid-foot { background: var(--jn-surface-head); border-top: 1px solid var(--jn-border); }
.jrn-strong { color: var(--jn-text); }
.jrn-lbl { color: var(--jn-text-muted); }
.jrn-faint { color: var(--jn-text-faint); }
.jrn-link { color: var(--jn-link); }
.jrn-debit { color: var(--jn-debit); }
.jrn-credit { color: var(--jn-credit); }
.jrn-skeleton { background: var(--jn-skeleton); }

.jrn-kpi-icon-ok { background: var(--jn-ok-bg); color: var(--jn-ok-fg); }
.jrn-kpi-icon-err { background: var(--jn-err-bg); color: var(--jn-err-fg); }
.jrn-kpi-icon-blue { background: var(--jn-blue-bg); color: var(--jn-blue-fg); }

.jrn-pill-blue { display: inline-flex; padding: 2px 8px; border-radius: 9999px; font-size: 11px; font-weight: 500; background: var(--jn-blue-bg); color: var(--jn-blue-fg); border: 1px solid var(--jn-blue-bd); }
.jrn-pill-ok { display: inline-flex; padding: 2px 8px; border-radius: 9999px; font-size: 11px; font-weight: 500; background: var(--jn-ok-bg); color: var(--jn-ok-fg); border: 1px solid var(--jn-ok-bd); }
.jrn-pill-warn { display: inline-flex; padding: 2px 8px; border-radius: 9999px; font-size: 11px; font-weight: 500; background: var(--jn-warn-bg); color: var(--jn-warn-fg); border: 1px solid var(--jn-warn-bd); }
.jrn-pill-neutral { display: inline-flex; padding: 2px 8px; border-radius: 9999px; font-size: 11px; font-weight: 500; background: var(--jn-surface-track); color: var(--jn-text-sec); border: 1px solid var(--jn-border); }
.jrn-err-box { background: var(--jn-err-bg); color: var(--jn-err-fg); border: 1px solid var(--jn-err-bd); }

.jrn-badge {
	display: inline-flex;
	padding: 1px 6px;
	border-radius: 9999px;
	font-size: 10.5px;
	font-weight: 600;
	border: 1px solid var(--jn-border);
}
.jrn-b-AC { background: #fffbeb; color: #b45309; border-color: #fde68a; }
.jrn-b-VT { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }
.jrn-b-ATB { background: #fef2f2; color: #b91c1c; border-color: #fecaca; }
.jrn-b-BTK { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }
.jrn-b-BQ, .jrn-b-default { background: var(--jn-surface-track); color: var(--jn-text-sec); }

.jrn-island.is-dark .jrn-b-AC,
:global([data-theme="dark"] .jrn-island .jrn-b-AC) { background: #3d2c0a; color: #fcd34d; border-color: #5c4312; }
.jrn-island.is-dark .jrn-b-VT,
:global([data-theme="dark"] .jrn-island .jrn-b-VT) { background: #0a3020; color: #7edaa1; border-color: #173b2c; }
.jrn-island.is-dark .jrn-b-ATB,
:global([data-theme="dark"] .jrn-island .jrn-b-ATB) { background: #4c0d0d; color: #fca5a5; border-color: #6b1515; }
.jrn-island.is-dark .jrn-b-BTK,
:global([data-theme="dark"] .jrn-island .jrn-b-BTK) { background: #0f233d; color: #76bef9; border-color: #063465; }

.jrn-flabel {
	display: block;
	font-size: 10px;
	text-transform: uppercase;
	letter-spacing: 0.04em;
	font-weight: 600;
	color: var(--jn-text-muted);
	margin-bottom: 4px;
}
.jrn-input {
	height: 32px;
	width: 100%;
	background: var(--jn-surface);
	border: 1px solid var(--jn-border-input);
	border-radius: 8px;
	padding: 0 9px;
	font-size: 12px;
	color: var(--jn-text);
}
.jrn-input:focus { outline: none; border-color: var(--jn-link); box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14); }
.jrn-btn-outline {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	border-radius: 8px;
	background: var(--jn-surface);
	border: 1px solid var(--jn-border);
	color: var(--jn-text-sec);
	font-weight: 500;
	cursor: pointer;
}
.jrn-btn-outline:disabled { opacity: 0.45; cursor: not-allowed; }
.jrn-btn-outline:hover:not(:disabled) { background: var(--jn-surface-track); color: var(--jn-text); }

@media print {
	.no-print { display: none !important; }
	.jrn-card { box-shadow: none; }
}
</style>

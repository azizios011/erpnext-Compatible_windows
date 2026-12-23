<!-- Etat de Resultat — Tunisian SCE Income Statement Frappe UI Vue 3 island.

     Backed by erpnext.custom_modules.reports.etat_de_resultat_api.get_etat_de_resultat.
     No year dropdown: the active Exercice comes exclusively from the global
     accounting context chooser (axeane_context). Clicking any rubrique row
     drills down into Ledger Data prefiltered to its SCE account prefixes. -->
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

const API = "erpnext.custom_modules.reports.etat_de_resultat_api.get_etat_de_resultat";

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── Filters (NO year dropdown — global fiscal year chooser drives N & N-1) ───
const period_type = ref("Annuelle");
const month = ref("Janvier");
const quarter = ref("T1");
const from_date = ref("");
const to_date = ref("");
const sans_millimes = ref(false);
const compare_n1 = ref(true);
const search_q = ref("");
const collapsed_ids = ref(new Set());
const all_collapsed = ref(false);

const loading = ref(false);
const api_error = ref("");
const payload = ref(null);

const months = computed(
	() =>
		payload.value?.period?.months || [
			"Janvier", "Fevrier", "Mars", "Avril", "Mai", "Juin",
			"Juillet", "Aout", "Septembre", "Octobre", "Novembre", "Decembre",
		]
);
const quarters = computed(() => payload.value?.period?.quarters || ["T1", "T2", "T3", "T4"]);
const annee_n = computed(() => payload.value?.period?.annee_n || "");
const annee_n1 = computed(() => payload.value?.period?.annee_n1 || (annee_n.value ? Number(annee_n.value) - 1 : ""));
const has_previous = computed(() => Boolean(payload.value?.period?.has_previous));
const show_n1 = computed(() => compare_n1.value && has_previous.value);

const context_headline = computed(() => {
	const ctx = payload.value?.context || window.axeane?.context?.get?.() || frappe.boot?.axeane_context || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
});

const period_label = computed(() => {
	if (period_type.value === "Mensuelle") return `${month.value} ${annee_n.value}`;
	if (period_type.value === "Trimestrielle") return `${quarter.value} ${annee_n.value}`;
	if (period_type.value === "Personnalisee" && from_date.value && to_date.value) {
		return `${from_date.value} → ${to_date.value}`;
	}
	return `Annuelle ${annee_n.value}`;
});

// ── Formatting ───────────────────────────────────────────────────────────────
function fmt(val) {
	if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
	const num = Number(val);
	const abs = Math.abs(num);
	const str = sans_millimes.value ? Math.round(abs).toString() : abs.toFixed(3);
	const [i, d] = str.split(".");
	const spaced = i.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
	const sign = num < 0 ? "−" : "";
	return sans_millimes.value ? `${sign}${spaced}` : `${sign}${spaced},${d}`;
}

function fmt_pct(val) {
	if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
	const num = Number(val);
	const sign = num > 0 ? "+" : "";
	return `${sign}${num.toFixed(1).replace(".", ",")}%`;
}

// ── Load data ────────────────────────────────────────────────────────────────
async function load_report() {
	loading.value = true;
	api_error.value = "";
	try {
		const res = await frappe.xcall(API, {
			period_type: period_type.value,
			month: month.value,
			quarter: quarter.value,
			from_date: period_type.value === "Personnalisee" ? from_date.value : null,
			to_date: period_type.value === "Personnalisee" ? to_date.value : null,
		});
		payload.value = res || null;
		if (res?.period && !from_date.value) {
			from_date.value = res.period.exercice_debut || res.period.from_date || "";
			to_date.value = res.period.to_date || "";
		}
	} catch (error) {
		api_error.value = error?.message || __("Erreur lors du chargement de l'État de Résultat.");
	} finally {
		loading.value = false;
	}
}

// ── Collapsible groups & filtering ───────────────────────────────────────────
const visible_rows = computed(() => {
	const groups = payload.value?.groups || [];
	const q = search_q.value.trim().toLowerCase();
	if (!q) return groups;
	return groups
		.map((row) => {
			if (row.type !== "group") return row;
			const items = (row.items || []).filter(
				(it) =>
					String(it.label || "").toLowerCase().includes(q) ||
					String(it.code || "").toLowerCase().includes(q) ||
					String(it.saisie_libre || "").toLowerCase().includes(q)
			);
			return { ...row, items };
		})
		.filter((row) => row.type !== "group" || row.items.length > 0);
});

function toggle_group(id) {
	const next = new Set(collapsed_ids.value);
	if (next.has(id)) next.delete(id);
	else next.add(id);
	collapsed_ids.value = next;
	const group_ids = (payload.value?.groups || []).filter((g) => g.type === "group").map((g) => g.id);
	all_collapsed.value = group_ids.length > 0 && group_ids.every((gid) => next.has(gid));
}

function toggle_all_groups() {
	const group_ids = (payload.value?.groups || []).filter((g) => g.type === "group").map((g) => g.id);
	all_collapsed.value = !all_collapsed.value;
	collapsed_ids.value = all_collapsed.value ? new Set(group_ids) : new Set();
}

function is_collapsed(id) {
	if (search_q.value.trim()) return false;
	return collapsed_ids.value.has(id);
}

// ── Drill-down into Ledger Data ──────────────────────────────────────────────
function drill_to_ledger(item) {
	if (!item?.saisie_libre) return;
	frappe.route_options = {
		ledger_type: "General",
		extract_type: "Saisie libre",
		saisie_libre: item.saisie_libre,
		period_type: period_type.value === "Personnalisee" ? "Personnalisee" : period_type.value,
		month: month.value,
		quarter: quarter.value,
		from_date: payload.value?.period?.from_date || undefined,
		to_date: payload.value?.period?.to_date || undefined,
	};
	frappe.set_route("query-report", "Ledger Data");
}

function drill_unmapped(u) {
	if (!u?.number) return;
	frappe.route_options = {
		ledger_type: "General",
		extract_type: "Saisie libre",
		saisie_libre: u.number,
		period_type: "Annuelle",
	};
	frappe.set_route("query-report", "Ledger Data");
}

// ── CSV Export & Print ───────────────────────────────────────────────────────
function export_csv() {
	if (!payload.value) return;
	const dec = sans_millimes.value ? 0 : 3;
	const fmt_csv = (v) => (v === null || v === undefined ? "" : Number(v).toFixed(dec));
	const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
	const header = ["Rubrique", "Comptes SCE", `N_${annee_n.value}`];
	if (has_previous.value) header.push(`N1_${annee_n1.value}`, "Variation", "Var_%");
	const lines = [header.join(";")];

	for (const row of payload.value.groups || []) {
		if (row.type === "group") {
			lines.push(
				[
					esc(row.title),
					esc("Groupe"),
					fmt_csv(row.exercice_n),
					...(has_previous.value ? [fmt_csv(row.exercice_n1), fmt_csv(row.variation), row.variation_pct ?? ""] : []),
				].join(";")
			);
			for (const it of row.items || []) {
				lines.push(
					[
						esc(`  ${it.label}`),
						esc(it.code),
						fmt_csv(it.exercice_n),
						...(has_previous.value ? [fmt_csv(it.exercice_n1), fmt_csv(it.variation), it.variation_pct ?? ""] : []),
					].join(";")
				);
			}
		} else {
			lines.push(
				[
					esc(row.title),
					esc(row.type === "total" ? "Net" : "Sous-total"),
					fmt_csv(row.exercice_n),
					...(has_previous.value ? [fmt_csv(row.exercice_n1), fmt_csv(row.variation), row.variation_pct ?? ""] : []),
				].join(";")
			);
		}
	}

	const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
	const url = URL.createObjectURL(blob);
	const a = document.createElement("a");
	a.href = url;
	a.download = `Etat_de_Resultat_SCE_${annee_n.value || "EX"}.csv`;
	a.click();
	URL.revokeObjectURL(url);
	frappe.show_alert({ message: __("Export CSV téléchargé"), indicator: "green" });
}

function print_report() {
	window.print();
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
	p.add_inner_button(__("Actualiser"), () => load_report());
	p.add_inner_button(__("Imprimer"), () => print_report());
	p.set_primary_action(__("Exporter"), () => export_csv());
}

function on_context_changed() {
	from_date.value = "";
	to_date.value = "";
	load_report();
}

watch([period_type, month, quarter], () => {
	if (period_type.value !== "Personnalisee") load_report();
});

onMounted(async () => {
	window.$(document).on("page-change.edr-island", () => nextTick(sync_desk_buttons));
	window.$(document).on("axeane-context-change.edr-island", on_context_changed);
	setTimeout(sync_desk_buttons, 60);
	await load_report();
});

onUnmounted(() => {
	window.$(document).off("page-change.edr-island");
	window.$(document).off("axeane-context-change.edr-island");
	clear_desk_buttons();
});
</script>

<template>
	<div class="edr-island h-full overflow-y-auto" :class="is_dark ? 'is-dark' : ''">
		<div v-if="render_error" class="mx-auto w-full max-w-[1360px] px-4 pt-4">
			<pre class="edr-err-box whitespace-pre-wrap rounded-xl p-3.5 text-[13px]">{{ render_error }}</pre>
		</div>

		<main class="mx-auto w-full max-w-[1360px] space-y-4 p-4 pb-16">
			<!-- Context Sub-bar -->
			<div class="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
				<div class="edr-lbl flex items-center gap-2">
					<span class="edr-strong font-semibold">{{ context_headline || __("Contexte comptable") }}</span>
					<span class="edr-faint">·</span>
					<span>{{ __("Exercice") }} {{ annee_n || "—" }}</span>
					<span class="edr-faint">·</span>
					<span>{{ __("Devise :") }} {{ payload?.currency || "TND" }}</span>
				</div>
				<div class="flex items-center gap-2">
					<span class="edr-pill-blue">{{ __("SCE Tunisie") }}</span>
					<span v-if="payload?.execution_seconds !== undefined" class="edr-faint font-mono text-[10.5px]">
						{{ (payload.execution_seconds * 1000).toFixed(0) }} ms
					</span>
				</div>
			</div>

			<!-- Filter Bar (NO year dropdown — year comes from global chooser) -->
			<section class="edr-card no-print flex flex-wrap items-center justify-between gap-3 rounded-xl p-3">
				<div class="flex flex-wrap items-center gap-2.5">
					<select v-model="period_type" class="edr-input w-40 font-medium">
						<option value="Annuelle">{{ __("Annuelle") }}</option>
						<option value="Trimestrielle">{{ __("Trimestrielle") }}</option>
						<option value="Mensuelle">{{ __("Mensuelle") }}</option>
						<option value="Personnalisee">{{ __("Personnalisée") }}</option>
					</select>

					<select v-if="period_type === 'Mensuelle'" v-model="month" class="edr-input w-36">
						<option v-for="m in months" :key="m" :value="m">{{ m }}</option>
					</select>

					<select v-if="period_type === 'Trimestrielle'" v-model="quarter" class="edr-input w-24 font-mono font-semibold">
						<option v-for="q in quarters" :key="q" :value="q">{{ q }}</option>
					</select>

					<template v-if="period_type === 'Personnalisee'">
						<input v-model="from_date" type="date" class="edr-input w-[138px] font-mono text-[12px]" />
						<span class="edr-faint text-[11px]">→</span>
						<input v-model="to_date" type="date" class="edr-input w-[138px] font-mono text-[12px]" />
						<button type="button" class="edr-btn-outline h-[34px] px-3 text-[12px]" @click="load_report">
							{{ __("Appliquer") }}
						</button>
					</template>

					<label class="edr-toggle-chip inline-flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium">
						<input v-model="sans_millimes" type="checkbox" class="size-4 rounded border-slate-300 text-blue-600" />
						<span>{{ __("Sans millimes") }}</span>
					</label>

					<label
						class="edr-toggle-chip inline-flex cursor-pointer items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium"
						:class="!has_previous && payload ? 'opacity-60' : ''"
					>
						<input v-model="compare_n1" type="checkbox" class="size-4 rounded border-slate-300 text-blue-600" />
						<span>{{ __("Comparer N-1") }}</span>
					</label>
				</div>

				<div class="flex items-center gap-2">
					<div class="relative w-52">
						<svg class="edr-faint pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<circle cx="11" cy="11" r="8" />
							<path d="m21 21-4.3-4.3" />
						</svg>
						<input
							v-model="search_q"
							type="search"
							:placeholder="__('Filtrer rubrique / compte...')"
							class="edr-input w-full pl-8"
						/>
					</div>
					<button type="button" class="edr-btn-outline h-[34px] px-3 text-[12px]" @click="toggle_all_groups">
						{{ all_collapsed ? __("Déplier") : __("Replier") }}
					</button>
				</div>
			</section>

			<!-- API Error -->
			<div v-if="api_error" class="edr-err-box rounded-xl p-4 text-[13px]">{{ api_error }}</div>

			<!-- No N-1 notice -->
			<div v-if="payload && !has_previous && compare_n1" class="edr-warn-box rounded-xl px-4 py-2.5 text-[12px]">
				{{ __("Aucun Exercice {0} pour cette Entreprise : la colonne N-1 est masquée.", [Number(annee_n) - 1]) }}
			</div>

			<!-- 4 KPI Cards -->
			<section v-if="payload" class="grid grid-cols-2 gap-3 lg:grid-cols-4">
				<div class="edr-card rounded-xl p-3.5">
					<div class="edr-debit text-[11px] font-semibold uppercase tracking-wider">{{ __("Produits d'exploitation") }}</div>
					<div class="edr-debit mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt(payload.kpis.produits_n) }}</div>
					<div class="edr-lbl mt-0.5 text-[12px]">{{ __("Classes 70–75, 78") }}</div>
				</div>
				<div class="edr-card rounded-xl p-3.5">
					<div class="edr-credit text-[11px] font-semibold uppercase tracking-wider">{{ __("Charges d'exploitation") }}</div>
					<div class="edr-credit mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt(payload.kpis.charges_n) }}</div>
					<div class="edr-lbl mt-0.5 text-[12px]">{{ __("Classes 60–65, 68") }}</div>
				</div>
				<div class="edr-card rounded-xl p-3.5">
					<div class="edr-link text-[11px] font-semibold uppercase tracking-wider">{{ __("Résultat d'exploitation") }}</div>
					<div class="edr-link mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt(payload.kpis.resultat_exploitation_n) }}</div>
					<div class="edr-lbl mt-0.5 text-[12px]">
						{{ __("Marge d'exploitation :") }} {{ String(payload.kpis.marge_exploitation ?? 0).replace(".", ",") }}%
					</div>
				</div>
				<div class="edr-kpi-dark rounded-xl p-3.5">
					<div class="text-[11px] font-semibold uppercase tracking-wider opacity-75">
						{{ payload.benefice ? __("Bénéfice Net") : __("Perte Nette") }}
					</div>
					<div
						class="mt-1 font-mono text-[20px] font-bold tabular-nums"
						:class="payload.benefice ? 'edr-net-pos' : 'edr-net-neg'"
					>
						{{ fmt(payload.kpis.resultat_net_n) }}
					</div>
					<div class="mt-0.5 text-[12px] opacity-65">{{ __("Résultat Net de l'exercice") }}</div>
				</div>
			</section>

			<!-- Main SCE Income Statement Table -->
			<section class="edr-card overflow-hidden rounded-xl">
				<div class="edr-card-bar flex flex-wrap items-center justify-between gap-2 px-4 py-3">
					<div>
						<h2 class="edr-strong text-[14px] font-semibold">{{ __("État de Résultat (Modèle autorisé SCE Tunisie)") }}</h2>
						<p class="edr-lbl mt-0.5 text-[11px]">
							{{ __("Période :") }} {{ period_label }} ·
							{{ sans_millimes ? __("Montants arrondis en dinars (sans millimes)") : __("Montants exprimés en TND (3 décimales)") }}
						</p>
					</div>
					<span class="edr-pill-neutral font-mono text-[11px]">
						{{ __("Format :") }} {{ sans_millimes ? "DT (0)" : "TND (0,000)" }}
					</span>
				</div>

				<div class="overflow-x-auto">
					<table class="w-full min-w-[760px] border-collapse text-left text-[12px]">
						<thead>
							<tr class="edr-grid-head text-[10.5px] uppercase tracking-wider">
								<th class="min-w-[300px] px-4 py-2.5 font-semibold">{{ __("Rubrique / Compte SCE") }}</th>
								<th class="w-[115px] px-2 py-2.5 font-mono font-semibold">{{ __("Préfixes") }}</th>
								<th class="w-[150px] px-3 py-2.5 text-right font-semibold">{{ annee_n ? `${annee_n} (N)` : "N" }}</th>
								<th v-if="show_n1" class="w-[150px] px-3 py-2.5 text-right font-semibold">{{ annee_n1 ? `${annee_n1} (N-1)` : "N-1" }}</th>
								<th v-if="show_n1" class="w-[110px] px-4 py-2.5 text-right font-semibold">{{ __("Var. %") }}</th>
							</tr>
						</thead>
						<tbody class="edr-grid-body">
							<template v-if="loading && !payload">
								<tr v-for="i in 8" :key="i">
									<td :colspan="show_n1 ? 5 : 3" class="px-4 py-3">
										<div class="edr-skeleton h-4 w-3/4 animate-pulse rounded" />
									</td>
								</tr>
							</template>
							<template v-else v-for="row in visible_rows" :key="row.id">
								<!-- Collapsible Group Header -->
								<template v-if="row.type === 'group'">
									<tr class="edr-group-row cursor-pointer font-semibold" @click="toggle_group(row.id)">
										<td class="px-4 py-2.5">
											<span class="inline-flex items-center gap-2">
												<svg
													class="edr-lbl size-4 transition-transform"
													:class="is_collapsed(row.id) ? '-rotate-90' : ''"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
												>
													<path d="m6 9 6 6 6-6" />
												</svg>
												<span class="edr-strong">{{ row.title }}</span>
											</span>
										</td>
										<td class="edr-faint px-2 py-2.5 font-mono text-[11px]">{{ __("Groupe") }}</td>
										<td class="edr-strong px-3 py-2.5 text-right font-mono tabular-nums">{{ fmt(row.exercice_n) }}</td>
										<td v-if="show_n1" class="edr-lbl px-3 py-2.5 text-right font-mono tabular-nums">{{ fmt(row.exercice_n1) }}</td>
										<td v-if="show_n1" class="edr-lbl px-4 py-2.5 text-right font-mono text-[11px]">{{ fmt_pct(row.variation_pct) }}</td>
									</tr>
									<tr
										v-for="it in is_collapsed(row.id) ? [] : row.items"
										:key="it.key"
										class="edr-grid-row cursor-pointer transition-colors"
										:title="__('Cliquez pour ouvrir dans Ledger Data')"
										@click="drill_to_ledger(it)"
									>
										<td class="edr-text-sec py-2 pl-10 pr-4 hover:underline">{{ it.label }}</td>
										<td class="edr-faint px-2 py-2 font-mono text-[11px]">{{ it.code }}</td>
										<td class="edr-strong px-3 py-2 text-right font-mono tabular-nums">{{ fmt(it.exercice_n) }}</td>
										<td v-if="show_n1" class="edr-lbl px-3 py-2 text-right font-mono tabular-nums">{{ fmt(it.exercice_n1) }}</td>
										<td
											v-if="show_n1"
											class="px-4 py-2 text-right font-mono text-[11px]"
											:class="it.variation_pct === null ? 'edr-faint' : flt(it.variation_pct) >= 0 ? 'edr-debit' : 'edr-credit'"
										>
											{{ fmt_pct(it.variation_pct) }}
										</td>
									</tr>
								</template>

								<!-- Subtotal Cascade Row -->
								<tr v-else-if="row.type === 'subtotal'" class="edr-subtotal-row font-bold">
									<td class="px-4 py-2.5">{{ row.title }}</td>
									<td class="px-2 py-2.5 font-mono text-[11px] opacity-75">{{ __("Sous-total") }}</td>
									<td class="px-3 py-2.5 text-right font-mono tabular-nums">{{ fmt(row.exercice_n) }}</td>
									<td v-if="show_n1" class="px-3 py-2.5 text-right font-mono tabular-nums opacity-85">{{ fmt(row.exercice_n1) }}</td>
									<td v-if="show_n1" class="px-4 py-2.5 text-right font-mono text-[11px]">{{ fmt_pct(row.variation_pct) }}</td>
								</tr>

								<!-- Grand Total Row -->
								<tr v-else-if="row.type === 'total'" class="edr-total-row text-[13px] font-bold">
									<td class="px-4 py-3">{{ row.title }}</td>
									<td class="px-2 py-3 font-mono text-[11px] opacity-65">{{ __("Net") }}</td>
									<td class="px-3 py-3 text-right font-mono tabular-nums" :class="flt(row.exercice_n) >= 0 ? 'edr-net-pos' : 'edr-net-neg'">
										{{ fmt(row.exercice_n) }}
									</td>
									<td v-if="show_n1" class="px-3 py-3 text-right font-mono tabular-nums opacity-80">{{ fmt(row.exercice_n1) }}</td>
									<td v-if="show_n1" class="px-4 py-3 text-right font-mono text-[11px]" :class="flt(row.variation_pct) >= 0 ? 'edr-net-pos' : 'edr-net-neg'">
										{{ fmt_pct(row.variation_pct) }}
									</td>
								</tr>
							</template>
						</tbody>
					</table>
				</div>
			</section>

			<!-- Unmapped class 6/7 accounts notice (real diagnostics) -->
			<section v-if="payload?.unmapped_n?.length" class="edr-warn-box rounded-xl p-4 text-[12px]">
				<div class="font-semibold">
					{{ __("Comptes classes 6/7 non classés dans l'État de Résultat ({0})", [payload.unmapped_n.length]) }}
				</div>
				<div class="mt-2 flex flex-wrap gap-2">
					<button
						v-for="u in payload.unmapped_n.slice(0, 12)"
						:key="u.number"
						type="button"
						class="edr-unmapped-chip rounded-md px-2 py-1 font-mono text-[11px]"
						@click="drill_unmapped(u)"
					>
						{{ u.number }} ({{ fmt(u.net) }})
					</button>
				</div>
			</section>
		</main>
	</div>
</template>

<style scoped>
/* ── Light Design Tokens ─────────────────────────────────────────────────── */
.edr-island {
	--er-canvas: #f5f6f8;
	--er-surface: #ffffff;
	--er-surface-alt: rgba(248, 250, 252, 0.72);
	--er-surface-head: #f8fafc;
	--er-surface-track: #f1f5f9;
	--er-surface-hover: rgba(239, 246, 255, 0.45);
	--er-border: #e2e8f0;
	--er-border-input: #d1d5db;
	--er-divider: #f1f5f9;
	--er-text: #0f172a;
	--er-text-sec: #334155;
	--er-text-muted: #64748b;
	--er-text-faint: #94a3b8;
	--er-link: #1d4ed8;
	--er-debit: #047857;
	--er-credit: #be123c;
	--er-blue-bg: #eff6ff;
	--er-blue-fg: #1d4ed8;
	--er-blue-bd: #bfdbfe;
	--er-sub-bg: rgba(239, 246, 255, 0.72);
	--er-sub-fg: #1e3a8a;
	--er-sub-bd: #bfdbfe;
	--er-total-bg: #0f172a;
	--er-total-fg: #ffffff;
	--er-warn-bg: #fffbeb;
	--er-warn-fg: #92400e;
	--er-warn-bd: #fde68a;
	--er-err-bg: #fef2f2;
	--er-err-fg: #b91c1c;
	--er-err-bd: #fecaca;
	--er-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	--er-skeleton: #e2e8f0;

	background: var(--er-canvas);
	color: var(--er-text);
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	-webkit-font-smoothing: antialiased;
}

/* ── Exact Frappe Espresso Dark Mode Tokens ──────────────────────────────── */
.edr-island.is-dark,
:global([data-theme="dark"] .edr-island) {
	--er-canvas: #171717;
	--er-surface: #1f1f1f;
	--er-surface-alt: #242424;
	--er-surface-head: #242424;
	--er-surface-track: #292929;
	--er-surface-hover: #292929;
	--er-border: #383838;
	--er-border-input: #424242;
	--er-divider: #292929;
	--er-text: #f8f8f8;
	--er-text-sec: #d9d9d9;
	--er-text-muted: #999999;
	--er-text-faint: #7a7a7a;
	--er-link: #76bef9;
	--er-debit: #7edaa1;
	--er-credit: #f79596;
	--er-blue-bg: #0f233d;
	--er-blue-fg: #76bef9;
	--er-blue-bd: #063465;
	--er-sub-bg: #0f233d;
	--er-sub-fg: #bfdbfe;
	--er-sub-bd: #1e3a5f;
	--er-total-bg: #292929;
	--er-total-fg: #f8f8f8;
	--er-warn-bg: #3d2c0a;
	--er-warn-fg: #fcd34d;
	--er-warn-bd: #5c4312;
	--er-err-bg: #4c0d0d;
	--er-err-fg: #f79596;
	--er-err-bd: #6b1515;
	--er-shadow: none;
	--er-skeleton: #292929;

	color-scheme: dark;
}

.edr-card { background: var(--er-surface); border: 1px solid var(--er-border); box-shadow: var(--er-shadow); }
.edr-card-bar { background: var(--er-surface-alt); border-bottom: 1px solid var(--er-border); }
.edr-grid-head { background: var(--er-surface-head); border-bottom: 1px solid var(--er-border); color: var(--er-text-muted); }
.edr-grid-body > tr + tr { border-top: 1px solid var(--er-divider); }
.edr-group-row { background: var(--er-surface-alt); }
.edr-group-row:hover { background: var(--er-surface-hover); }
.edr-grid-row:hover { background: var(--er-surface-hover); }
.edr-subtotal-row { background: var(--er-sub-bg); color: var(--er-sub-fg); border-top: 1px solid var(--er-sub-bd); border-bottom: 1px solid var(--er-sub-bd); }
.edr-total-row { background: var(--er-total-bg); color: var(--er-total-fg); }
.edr-kpi-dark { background: var(--er-total-bg); color: var(--er-total-fg); border: 1px solid var(--er-border); }
.edr-net-pos { color: #34d399; }
.edr-net-neg { color: #fb7185; }
.edr-strong { color: var(--er-text); }
.edr-text-sec { color: var(--er-text-sec); }
.edr-lbl { color: var(--er-text-muted); }
.edr-faint { color: var(--er-text-faint); }
.edr-link { color: var(--er-link); }
.edr-debit { color: var(--er-debit); }
.edr-credit { color: var(--er-credit); }
.edr-skeleton { background: var(--er-skeleton); }

.edr-pill-blue { display: inline-flex; padding: 2px 8px; border-radius: 9999px; font-size: 11px; font-weight: 500; background: var(--er-blue-bg); color: var(--er-blue-fg); border: 1px solid var(--er-blue-bd); }
.edr-pill-neutral { display: inline-flex; padding: 2px 8px; border-radius: 9999px; background: var(--er-surface-track); color: var(--er-text-sec); border: 1px solid var(--er-border); }
.edr-warn-box { background: var(--er-warn-bg); color: var(--er-warn-fg); border: 1px solid var(--er-warn-bd); }
.edr-err-box { background: var(--er-err-bg); color: var(--er-err-fg); border: 1px solid var(--er-err-bd); }
.edr-unmapped-chip { background: var(--er-surface); border: 1px solid var(--er-warn-bd); color: var(--er-warn-fg); cursor: pointer; }
.edr-toggle-chip { background: var(--er-surface-head); border: 1px solid var(--er-border); color: var(--er-text-sec); }

.edr-input {
	height: 34px;
	background: var(--er-surface);
	border: 1px solid var(--er-border-input);
	border-radius: 8px;
	padding: 0 10px;
	font-size: 12.5px;
	color: var(--er-text);
}
.edr-input:focus { outline: none; border-color: var(--er-link); box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14); }
.edr-btn-outline {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	border-radius: 8px;
	background: var(--er-surface);
	border: 1px solid var(--er-border);
	color: var(--er-text-sec);
	font-weight: 500;
	cursor: pointer;
}
.edr-btn-outline:hover { background: var(--er-surface-track); color: var(--er-text); }

@media print {
	.no-print { display: none !important; }
	.edr-card { box-shadow: none; }
}
</style>

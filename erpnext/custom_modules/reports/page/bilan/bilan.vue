<!-- Bilan (SCE Tunisie) — Frappe UI Vue 3 island page.
     Replaces the Script Report UI with the side-by-side Actif / Passif SCE
     design while reusing reports/report/bilan/bilan.py and sce_mapping.py
     through reports/bilan_api.py. Supports native Desk header actions and
     Frappe Espresso dark mode. -->
<script setup>
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";
import { useHost } from "@framework/ui/island";

const frappe = window.frappe;
const __ = window.__;
const host = useHost();
const is_dark = computed(
	() => host?.theme === "dark" || document.documentElement.getAttribute("data-theme") === "dark"
);

const emit = defineEmits(["title"]);

const API_METHOD = "erpnext.custom_modules.reports.bilan_api.get_bilan";
const PERIOD_OPTIONS = ["Annuelle", "Trimestrielle", "Mensuelle", "Personnalisee"];
const MONTH_OPTIONS = [
	"Janvier",
	"Fevrier",
	"Mars",
	"Avril",
	"Mai",
	"Juin",
	"Juillet",
	"Aout",
	"Septembre",
	"Octobre",
	"Novembre",
	"Decembre",
];
const QUARTER_OPTIONS = ["T1", "T2", "T3", "T4"];

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

function context_obj() {
	return window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
}

const current_context = ref(context_obj());
const has_context = computed(() => Boolean(current_context.value?.has_context));
const context_headline = computed(() => {
	const ctx = current_context.value || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice].filter(Boolean).join(" · ");
});

// Filters
const filters = reactive({
	period_type: "Annuelle",
	month: "Janvier",
	quarter: "T1",
	from_date: "",
	to_date: "",
	sans_millimes: false,
});

// View options
const active_tab = ref("bilan"); // "bilan" | "unmapped" | "diagnostics"
const hide_zero_rows = ref(false);
const show_n1_cols = ref(false);
const unmapped_scope = ref("n"); // "n" | "n1"

// Data state
const loading = ref(false);
const load_error = ref(null);
const payload = ref(null);

const has_previous = computed(() => Boolean(payload.value?.period?.has_previous));
const currency = computed(() => payload.value?.currency || "TND");
const annee_n = computed(() => payload.value?.period?.annee_n || "");
const annee_n1 = computed(() => payload.value?.period?.annee_n1 || "");
const equilibre = computed(() => Boolean(payload.value?.equilibre));
const unmapped_n = computed(() => payload.value?.unmapped_n || []);
const unmapped_n1 = computed(() => payload.value?.unmapped_n1 || []);
const active_unmapped = computed(() => (unmapped_scope.value === "n1" ? unmapped_n1.value : unmapped_n.value));
const diagnostics = computed(() => payload.value?.diagnostics || null);

const diagnostic_issue_count = computed(() => {
	const d = diagnostics.value;
	if (!d) return 0;
	let n = 0;
	if (Math.abs(d.raw_imbalance || 0) > 0.0005) n += 1;
	if ((d.unmapped_bs_count || 0) > 0) n += 1;
	if ((d.unmapped_etat || []).length > 0) n += 1;
	if ((d.other_classes || []).length > 0) n += 1;
	if ((d.no_number_accounts || []).length > 0) n += 1;
	return n;
});

function format_amount(value, { blank_zero = false, show_sign = false } = {}) {
	if (value === null || value === undefined || value === "") return "—";
	const n = Number(value);
	if (!Number.isFinite(n)) return "—";
	if (blank_zero && Math.abs(n) < 0.0005) return "—";
	const abs_val = Math.abs(n);
	const formatted = filters.sans_millimes
		? Math.round(abs_val)
				.toString()
				.replace(/\B(?=(\d{3})+(?!\d))/g, " ")
		: abs_val
				.toFixed(3)
				.replace(".", ",")
				.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
	if (n < -0.0005) return `-${formatted}`;
	if (show_sign && n > 0.0005) return `+${formatted}`;
	return formatted;
}

function format_pct(value) {
	if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
	const n = Number(value);
	const digits = filters.sans_millimes ? 0 : 1;
	const str = Math.abs(n).toFixed(digits).replace(".", ",");
	return `${n < 0 ? "-" : n > 0 ? "+" : ""}${str} %`;
}

function filtered_rows(rows) {
	if (!hide_zero_rows.value) return rows || [];
	return (rows || []).filter((r) => {
		const n = Math.abs(Number(r.exercice_n || 0));
		const n1 = Math.abs(Number(r.exercice_n1 || 0));
		return n >= 0.0005 || n1 >= 0.0005;
	});
}

function call_bilan() {
	if (!has_context.value) return;
	loading.value = true;
	load_error.value = null;
	frappe.call({
		method: API_METHOD,
		args: {
			period_type: filters.period_type,
			month: filters.month,
			quarter: filters.quarter,
			from_date: filters.period_type === "Personnalisee" ? filters.from_date : null,
			to_date: filters.period_type === "Personnalisee" ? filters.to_date : null,
		},
		callback(r) {
			loading.value = false;
			if (!r || !r.message) {
				load_error.value = __("Réponse vide du serveur.");
				return;
			}
			payload.value = r.message;
			if (filters.period_type !== "Personnalisee") {
				filters.from_date = r.message.period?.from_date || filters.from_date;
				filters.to_date = r.message.period?.to_date || filters.to_date;
			}
			update_title();
		},
		error(err) {
			loading.value = false;
			load_error.value = err?.message || __("Erreur lors du calcul du Bilan.");
		},
	});
}

function on_period_change() {
	if (filters.period_type === "Personnalisee" && !filters.from_date && payload.value?.period) {
		filters.from_date = payload.value.period.from_date;
		filters.to_date = payload.value.period.to_date;
	}
	call_bilan();
}

function drill_to_ledger(tokens) {
	if (!tokens) return;
	frappe.route_options = {
		ledger_type: "General",
		extract_type: "Saisie libre",
		saisie_libre: tokens,
		period_type: filters.period_type,
		month: filters.month,
		quarter: filters.quarter,
		from_date: payload.value?.period?.from_date || filters.from_date,
		to_date: payload.value?.period?.to_date || filters.to_date,
	};
	frappe.set_route("ledger_data");
}

function open_ledger_general() {
	frappe.route_options = {
		ledger_type: "General",
		period_type: filters.period_type,
		from_date: payload.value?.period?.from_date || filters.from_date,
		to_date: payload.value?.period?.to_date || filters.to_date,
	};
	frappe.set_route("ledger_data");
}

function copy_text(text) {
	if (!text) return;
	if (navigator.clipboard?.writeText) {
		navigator.clipboard.writeText(text).then(() => {
			frappe.show_alert({ message: __("Copié : {0}", [text]), indicator: "green" });
		});
	}
}

function csv_escape(value) {
	const s = value === null || value === undefined ? "" : String(value);
	if (/[;"\n\r]/.test(s)) {
		return `"${s.replace(/"/g, '""')}"`;
	}
	return s;
}

function export_csv() {
	if (!payload.value) return;
	const p = payload.value;
	const lines = [];
	const fmt = (v) => (v === null || v === undefined ? "" : Number(v).toFixed(filters.sans_millimes ? 0 : 3).replace(".", ","));
	lines.push(
		[
			"Côté",
			"Section",
			"Poste SCE",
			"Préfixes",
			`Exercice ${p.period.annee_n}`,
			p.period.has_previous ? `Exercice ${p.period.annee_n1}` : "Exercice N-1",
			"Variation",
			"Variation %",
		]
			.map(csv_escape)
			.join(";")
	);

	const dump_side = (side_label, sections, total_n, total_n1, total_var) => {
		for (const sec of sections || []) {
			for (const row of sec.rows || []) {
				lines.push(
					[
						side_label,
						sec.section,
						row.label,
						row.saisie_libre || row.prefix_label,
						fmt(row.exercice_n),
						fmt(row.exercice_n1),
						fmt(row.variation),
						row.variation_pct === null || row.variation_pct === undefined ? "" : Number(row.variation_pct).toFixed(2).replace(".", ","),
					]
						.map(csv_escape)
						.join(";")
				);
			}
			lines.push(
				[
					side_label,
					sec.section,
					`Total ${sec.section}`,
					"",
					fmt(sec.total?.exercice_n),
					fmt(sec.total?.exercice_n1),
					fmt(sec.total?.variation),
					"",
				]
					.map(csv_escape)
					.join(";")
			);
		}
		lines.push([side_label, "TOTAL", `TOTAL ${side_label.toUpperCase()}`, "", fmt(total_n), fmt(total_n1), fmt(total_var), ""].map(csv_escape).join(";"));
	};

	dump_side("Actifs", p.actif_sections, p.totals.actif_n, p.totals.actif_n1, p.totals.actif_var);
	dump_side(
		"Capitaux Propres & Passifs",
		p.passif_sections,
		p.totals.passif_n,
		p.totals.passif_n1,
		p.totals.passif_var
	);

	if ((p.unmapped_n || []).length) {
		lines.push("");
		lines.push(["Comptes non mappés (N)", "Intitulé", "Débit", "Crédit", "Solde Net"].map(csv_escape).join(";"));
		for (const u of p.unmapped_n) {
			lines.push([u.number, u.label, fmt(u.debit), fmt(u.credit), fmt(u.net)].map(csv_escape).join(";"));
		}
	}

	const blob = new Blob(["\uFEFF" + lines.join("\r\n")], { type: "text/csv;charset=utf-8;" });
	const url = URL.createObjectURL(blob);
	const a = document.createElement("a");
	a.href = url;
	a.download = `Bilan_SCE_${p.period.annee_n}_${p.period.to_date}.csv`;
	document.body.appendChild(a);
	a.click();
	document.body.removeChild(a);
	URL.revokeObjectURL(url);
	frappe.show_alert({ message: __("Export CSV téléchargé."), indicator: "green" });
}

function print_bilan() {
	window.print();
}

// ── Native Frappe Desk Page Header Buttons ──────────────────────────────────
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
	if (!has_context.value) return;

	p.add_inner_button(__("Actualiser"), () => call_bilan());
	p.add_inner_button(__("Imprimer"), () => print_bilan());
	p.set_primary_action(__("Exporter"), () => export_csv());
}

watch(has_context, () => nextTick(sync_desk_buttons));

function update_title() {
	emit("title", [__("Bilan"), context_headline.value].filter(Boolean).join(" · "));
}

function on_context_changed(_event, ctx) {
	current_context.value = ctx || context_obj();
	filters.from_date = "";
	filters.to_date = "";
	payload.value = null;
	update_title();
	if (has_context.value) {
		call_bilan();
	}
	nextTick(sync_desk_buttons);
}

onMounted(() => {
	window.$(document).on("axeane-context-changed.bl-island", on_context_changed);
	window.$(document).on("page-change.bl-island", () => nextTick(sync_desk_buttons));
	update_title();
	if (has_context.value) {
		call_bilan();
	}
	setTimeout(sync_desk_buttons, 60);
});

onBeforeUnmount(() => {
	window.$(document).off("axeane-context-changed.bl-island");
	window.$(document).off("page-change.bl-island");
	clear_desk_buttons();
});
</script>

<template>
	<div class="bl-island" :class="{ 'is-dark': is_dark }">
		<!-- Unexpected render error boundary -->
		<div v-if="render_error" class="bl-alert is-err">
			<strong>{{ __("Erreur d'affichage") }} :</strong> {{ render_error }}
		</div>

		<!-- Missing context empty state -->
		<div v-else-if="!has_context" class="bl-empty-state">
			<div class="bl-empty-icon">
				<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8">
					<path d="M12 3v18M3 9h18M5 9l-2 6h6l-2-6zM17 9l-2 6h6l-2-6z" />
				</svg>
			</div>
			<h3>{{ __("Aucune entreprise / exercice sélectionné") }}</h3>
			<p>{{ __("Sélectionnez un contexte dans la barre latérale Axeane pour afficher le Bilan SCE.") }}</p>
		</div>

		<template v-else>
			<!-- Print-only header -->
			<div class="bl-print-header">
				<h1>{{ __("Bilan — SCE Tunisie") }}</h1>
				<p>
					{{ context_headline }}
					<span v-if="payload?.period">
						· {{ payload.period.from_date }} → {{ payload.period.to_date }}
					</span>
				</p>
			</div>

			<!-- Filter Bar -->
			<section class="bl-card bl-filter-bar no-print">
				<div class="bl-filters-left">
					<select v-model="filters.period_type" class="bl-input bl-period-select" @change="on_period_change">
						<option v-for="opt in PERIOD_OPTIONS" :key="opt" :value="opt">{{ opt }}</option>
					</select>

					<select
						v-if="filters.period_type === 'Mensuelle'"
						v-model="filters.month"
						class="bl-input"
						@change="call_bilan"
					>
						<option v-for="m in MONTH_OPTIONS" :key="m" :value="m">{{ m }}</option>
					</select>

					<select
						v-if="filters.period_type === 'Trimestrielle'"
						v-model="filters.quarter"
						class="bl-input bl-mono"
						@change="call_bilan"
					>
						<option v-for="q in QUARTER_OPTIONS" :key="q" :value="q">{{ q }}</option>
					</select>

					<div class="bl-date-range">
						<input
							v-model="filters.from_date"
							type="date"
							class="bl-input bl-mono bl-date-input"
							:disabled="filters.period_type !== 'Personnalisee'"
							@change="filters.period_type === 'Personnalisee' && call_bilan()"
						/>
						<span class="bl-arrow">→</span>
						<input
							v-model="filters.to_date"
							type="date"
							class="bl-input bl-mono bl-date-input"
							:disabled="filters.period_type !== 'Personnalisee'"
							@change="filters.period_type === 'Personnalisee' && call_bilan()"
						/>
					</div>

					<label class="bl-check-pill">
						<input v-model="filters.sans_millimes" type="checkbox" />
						<span>{{ __("Sans millimes") }}</span>
					</label>

					<span v-if="payload?.period" class="bl-ctx-pill">
						<span class="bl-dot" :class="has_previous ? 'is-ok' : 'is-muted'"></span>
						<template v-if="has_previous">N-1 : {{ annee_n1 }}</template>
						<template v-else>{{ __("Sans N-1") }}</template>
					</span>
				</div>

				<div class="bl-filters-right">
					<span v-if="loading" class="bl-muted bl-mono">{{ __("Calcul…") }}</span>
					<span v-else-if="payload" class="bl-exec-time bl-mono">
						{{ __("Calculé en") }} {{ Number(payload.execution_seconds).toFixed(4) }} s
					</span>
				</div>
			</section>

			<!-- Load Error -->
			<div v-if="load_error" class="bl-alert is-err">
				<div class="bl-alert-body">
					<div class="bl-alert-title">{{ __("Impossible de charger le Bilan") }}</div>
					<p>{{ load_error }}</p>
				</div>
				<button type="button" class="bl-btn bl-btn-err" @click="call_bilan">{{ __("Réessayer") }}</button>
			</div>

			<!-- Skeleton while first load -->
			<div v-else-if="!payload && loading" class="bl-card bl-loading-card">
				<div class="bl-spinner"></div>
				<span>{{ __("Calcul du Bilan SCE en cours…") }}</span>
			</div>

			<template v-else-if="payload">
				<!-- Diagnostic Alert Banner -->
				<section class="bl-alert" :class="equilibre ? 'is-ok' : 'is-err'">
					<div class="bl-alert-main">
						<div class="bl-alert-icon" :class="equilibre ? 'is-ok' : 'is-err'">
							<svg v-if="equilibre" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.2">
								<path d="M20 6L9 17l-5-5" stroke-linecap="round" stroke-linejoin="round" />
							</svg>
							<svg v-else viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.2">
								<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
								<line x1="12" y1="9" x2="12" y2="13" stroke-linecap="round" />
								<line x1="12" y1="17" x2="12.01" y2="17" stroke-linecap="round" />
							</svg>
						</div>
						<div class="bl-alert-body">
							<div class="bl-alert-title">
								{{ equilibre ? __("Bilan équilibré") : __("Bilan NON équilibré") }}
							</div>
							<p>
								{{ __("Total Actifs") }}
								(<strong class="bl-mono">{{ format_amount(payload.totals.actif_n) }}</strong> {{ currency }})
								{{ equilibre ? "=" : "vs" }}
								{{ __("Capitaux Propres + Passifs") }}
								(<strong class="bl-mono">{{ format_amount(payload.totals.passif_n) }}</strong> {{ currency }})
								<template v-if="!equilibre">
									— {{ __("différence") }}
									<strong class="bl-mono">{{ format_amount(payload.difference) }}</strong> {{ currency }}.
								</template>
							</p>
							<p v-if="!has_previous" class="bl-alert-sub">
								{{ __("Aucun Exercice {0} pour cette Entreprise : la colonne N-1 est vide.", [Number(annee_n) - 1]) }}
							</p>
							<p v-if="unmapped_n.length" class="bl-alert-sub">
								{{ __("Compte(s) non classé(s) dans le Bilan (préfixe absent du mapping SCE) :") }}
								<button
									v-for="u in unmapped_n.slice(0, 6)"
									:key="u.number"
									type="button"
									class="bl-code-chip"
									@click="drill_to_ledger(u.number)"
								>
									{{ u.number }} ({{ format_amount(u.net) }} {{ currency }})
								</button>
								<span v-if="unmapped_n.length > 6" class="bl-muted">
									+{{ unmapped_n.length - 6 }} {{ __("autres") }}
								</span>
							</p>
						</div>
					</div>
					<div class="bl-alert-actions no-print">
						<button
							v-if="unmapped_n.length"
							type="button"
							class="bl-btn bl-btn-err"
							@click="active_tab = 'unmapped'"
						>
							{{ __("Voir comptes non mappés") }}
						</button>
						<button
							v-else-if="!equilibre"
							type="button"
							class="bl-btn bl-btn-err"
							@click="active_tab = 'diagnostics'"
						>
							{{ __("Voir diagnostic") }}
						</button>
					</div>
				</section>

				<!-- KPI Cards Strip -->
				<section class="bl-kpi-grid">
					<div class="bl-kpi-card">
						<div class="bl-kpi-head">
							<span>{{ __("Total Actifs") }}</span>
							<span class="bl-badge is-blue">{{ __("Actif") }}</span>
						</div>
						<div class="bl-kpi-val bl-mono">
							<span>{{ format_amount(payload.totals.actif_n) }}</span>
							<span class="bl-kpi-cur">{{ currency }}</span>
						</div>
						<div v-if="has_previous" class="bl-kpi-foot bl-mono">
							<span>N-1 ({{ annee_n1 }}) : {{ format_amount(payload.totals.actif_n1) }}</span>
							<span :class="(payload.totals.actif_var || 0) >= 0 ? 'bl-txt-ok' : 'bl-txt-err'">
								{{ format_amount(payload.totals.actif_var, { show_sign: true }) }}
							</span>
						</div>
					</div>

					<div class="bl-kpi-card">
						<div class="bl-kpi-head">
							<span>{{ __("Total Capitaux Propres + Passifs") }}</span>
							<span class="bl-badge is-indigo">{{ __("Passif") }}</span>
						</div>
						<div class="bl-kpi-val bl-mono">
							<span>{{ format_amount(payload.totals.passif_n) }}</span>
							<span class="bl-kpi-cur">{{ currency }}</span>
						</div>
						<div v-if="has_previous" class="bl-kpi-foot bl-mono">
							<span>N-1 ({{ annee_n1 }}) : {{ format_amount(payload.totals.passif_n1) }}</span>
							<span :class="(payload.totals.passif_var || 0) >= 0 ? 'bl-txt-ok' : 'bl-txt-err'">
								{{ format_amount(payload.totals.passif_var, { show_sign: true }) }}
							</span>
						</div>
					</div>

					<div class="bl-kpi-card" :class="equilibre ? 'is-ok' : 'is-err'">
						<div class="bl-kpi-head">
							<span :class="equilibre ? 'bl-txt-ok' : 'bl-txt-err'">{{ __("Écart de contrôle") }}</span>
							<span class="bl-badge" :class="equilibre ? 'is-ok' : 'is-err'">
								{{ equilibre ? __("Équilibré") : __("Non équilibré") }}
							</span>
						</div>
						<div class="bl-kpi-val bl-mono" :class="equilibre ? 'bl-txt-ok' : 'bl-txt-err'">
							<span>{{ format_amount(payload.difference) }}</span>
							<span class="bl-kpi-cur" :class="equilibre ? 'bl-txt-ok-soft' : 'bl-txt-err-soft'">{{ currency }}</span>
						</div>
						<div class="bl-kpi-foot bl-mono" v-if="diagnostics">
							<span>{{ diagnostics.entry_count }} {{ __("écritures analysées") }}</span>
							<span v-if="!equilibre && unmapped_n.length">
								{{ __("Hors non mappés") }} : {{ format_amount(diagnostics.residual_after_unmapped) }}
							</span>
						</div>
					</div>
				</section>

				<!-- Main Tabs Card -->
				<section class="bl-card bl-main-card">
					<div class="bl-tabbar no-print">
						<div class="bl-tabs">
							<button
								type="button"
								class="bl-tab"
								:class="{ active: active_tab === 'bilan' }"
								@click="active_tab = 'bilan'"
							>
								<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2">
									<rect x="3" y="4" width="7" height="16" rx="1.5" />
									<rect x="14" y="4" width="7" height="16" rx="1.5" />
								</svg>
								{{ __("Vue Bilan (SCE)") }}
							</button>

							<button
								type="button"
								class="bl-tab"
								:class="{ active: active_tab === 'unmapped' }"
								@click="active_tab = 'unmapped'"
							>
								<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" :class="unmapped_n.length ? 'bl-txt-err' : ''">
									<circle cx="12" cy="12" r="9" />
									<line x1="12" y1="8" x2="12" y2="12" stroke-linecap="round" />
									<line x1="12" y1="16" x2="12.01" y2="16" stroke-linecap="round" />
								</svg>
								{{ __("Comptes non mappés") }}
								<span class="bl-tab-count bl-mono" :class="unmapped_n.length ? 'is-err' : ''">
									{{ unmapped_n.length }}
								</span>
							</button>

							<button
								type="button"
								class="bl-tab"
								:class="{ active: active_tab === 'diagnostics' }"
								@click="active_tab = 'diagnostics'"
							>
								<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2">
									<circle cx="18" cy="18" r="3" />
									<circle cx="6" cy="6" r="3" />
									<path d="M13 6h3a2 2 0 0 1 2 2v7" />
									<line x1="6" y1="9" x2="6" y2="21" />
								</svg>
								{{ __("Diagnostic d'écart") }}
								<span v-if="diagnostic_issue_count" class="bl-tab-count bl-mono is-warn">
									{{ diagnostic_issue_count }}
								</span>
							</button>
						</div>

						<div v-if="active_tab === 'bilan'" class="bl-tab-tools">
							<label class="bl-mini-toggle">
								<input v-model="hide_zero_rows" type="checkbox" />
								<span>{{ __("Masquer zéros") }}</span>
							</label>
							<label v-if="has_previous" class="bl-mini-toggle">
								<input v-model="show_n1_cols" type="checkbox" />
								<span>{{ __("Afficher N-1 / Var") }}</span>
							</label>
						</div>
					</div>

					<!-- TAB 1: SIDE-BY-SIDE ACTIF / PASSIF -->
					<div v-show="active_tab === 'bilan'" class="bl-panel">
						<div class="bl-side-grid" :class="{ 'is-wide-cols': show_n1_cols && has_previous }">
							<!-- ACTIF -->
							<div class="bl-side-box">
								<div class="bl-side-head is-blue">
									<h2>{{ __("Actifs") }}</h2>
									<span class="bl-mono bl-side-head-val">{{ format_amount(payload.totals.actif_n) }}</span>
								</div>
								<div class="bl-table-wrap">
									<table class="bl-table">
										<thead>
											<tr>
												<th class="ta-left">{{ __("Poste SCE") }}</th>
												<th class="ta-center w-prefix">{{ __("Préfixes") }}</th>
												<th class="ta-right w-amt">{{ __("Solde") }} {{ annee_n }}</th>
												<template v-if="show_n1_cols && has_previous">
													<th class="ta-right w-amt">{{ annee_n1 }}</th>
													<th class="ta-right w-pct">{{ __("Var %") }}</th>
												</template>
											</tr>
										</thead>
										<tbody>
											<template v-for="sec in payload.actif_sections" :key="sec.section">
												<tr class="bl-sec-row">
													<td :colspan="show_n1_cols && has_previous ? 5 : 3">{{ sec.section }}</td>
												</tr>
												<tr v-for="row in filtered_rows(sec.rows)" :key="row.key" class="bl-data-row">
													<td class="ta-left">
														<button
															v-if="row.saisie_libre"
															type="button"
															class="bl-drill-link"
															:title="__('Ouvrir dans Grand Livre : {0}', [row.saisie_libre])"
															@click="drill_to_ledger(row.saisie_libre)"
														>
															{{ row.label }}
														</button>
														<span v-else>{{ row.label }}</span>
													</td>
													<td class="ta-center bl-mono bl-prefix-cell" :title="row.prefix_title">
														{{ row.prefix_label }}
													</td>
													<td
														class="ta-right bl-mono"
														:class="Math.abs(row.exercice_n || 0) >= 0.0005 ? 'bl-val-nonzero' : 'bl-val-zero'"
													>
														{{ format_amount(row.exercice_n, { blank_zero: true }) }}
													</td>
													<template v-if="show_n1_cols && has_previous">
														<td class="ta-right bl-mono bl-val-n1">
															{{ format_amount(row.exercice_n1, { blank_zero: true }) }}
														</td>
														<td class="ta-right bl-mono bl-val-pct">
															{{ format_pct(row.variation_pct) }}
														</td>
													</template>
												</tr>
												<tr class="bl-subtotal-row">
													<td colspan="2" class="ta-left">{{ __("Total") }} {{ sec.section }}</td>
													<td class="ta-right bl-mono">{{ format_amount(sec.total?.exercice_n) }}</td>
													<template v-if="show_n1_cols && has_previous">
														<td class="ta-right bl-mono">{{ format_amount(sec.total?.exercice_n1) }}</td>
														<td class="ta-right bl-mono">{{ format_pct(sec.total?.variation_pct) }}</td>
													</template>
												</tr>
											</template>
											<tr class="bl-grand-total-row">
												<td colspan="2" class="ta-left">{{ __("TOTAL ACTIFS") }}</td>
												<td class="ta-right bl-mono">{{ format_amount(payload.totals.actif_n) }}</td>
												<template v-if="show_n1_cols && has_previous">
													<td class="ta-right bl-mono">{{ format_amount(payload.totals.actif_n1) }}</td>
													<td class="ta-right bl-mono">—</td>
												</template>
											</tr>
										</tbody>
									</table>
								</div>
							</div>

							<!-- CAPITAUX PROPRES & PASSIFS -->
							<div class="bl-side-box">
								<div class="bl-side-head is-indigo">
									<h2>{{ __("Capitaux Propres & Passifs") }}</h2>
									<span class="bl-mono bl-side-head-val">{{ format_amount(payload.totals.passif_n) }}</span>
								</div>
								<div class="bl-table-wrap">
									<table class="bl-table">
										<thead>
											<tr>
												<th class="ta-left">{{ __("Poste SCE") }}</th>
												<th class="ta-center w-prefix">{{ __("Préfixes") }}</th>
												<th class="ta-right w-amt">{{ __("Solde") }} {{ annee_n }}</th>
												<template v-if="show_n1_cols && has_previous">
													<th class="ta-right w-amt">{{ annee_n1 }}</th>
													<th class="ta-right w-pct">{{ __("Var %") }}</th>
												</template>
											</tr>
										</thead>
										<tbody>
											<template v-for="sec in payload.passif_sections" :key="sec.section">
												<tr class="bl-sec-row">
													<td :colspan="show_n1_cols && has_previous ? 5 : 3">{{ sec.section }}</td>
												</tr>
												<tr v-for="row in filtered_rows(sec.rows)" :key="row.key" class="bl-data-row">
													<td class="ta-left">
														<button
															v-if="row.saisie_libre"
															type="button"
															class="bl-drill-link"
															:title="__('Ouvrir dans Grand Livre : {0}', [row.saisie_libre])"
															@click="drill_to_ledger(row.saisie_libre)"
														>
															{{ row.label }}
														</button>
														<span v-else class="bl-computed-lbl">
															{{ row.label }}
															<span class="bl-computed-tag">{{ __("Calculé") }}</span>
														</span>
													</td>
													<td class="ta-center bl-mono bl-prefix-cell" :title="row.prefix_title">
														{{ row.prefix_label }}
													</td>
													<td
														class="ta-right bl-mono"
														:class="Math.abs(row.exercice_n || 0) >= 0.0005 ? 'bl-val-nonzero' : 'bl-val-zero'"
													>
														{{ format_amount(row.exercice_n, { blank_zero: true }) }}
													</td>
													<template v-if="show_n1_cols && has_previous">
														<td class="ta-right bl-mono bl-val-n1">
															{{ format_amount(row.exercice_n1, { blank_zero: true }) }}
														</td>
														<td class="ta-right bl-mono bl-val-pct">
															{{ format_pct(row.variation_pct) }}
														</td>
													</template>
												</tr>
												<tr class="bl-subtotal-row">
													<td colspan="2" class="ta-left">{{ __("Total") }} {{ sec.section }}</td>
													<td class="ta-right bl-mono">{{ format_amount(sec.total?.exercice_n) }}</td>
													<template v-if="show_n1_cols && has_previous">
														<td class="ta-right bl-mono">{{ format_amount(sec.total?.exercice_n1) }}</td>
														<td class="ta-right bl-mono">{{ format_pct(sec.total?.variation_pct) }}</td>
													</template>
												</tr>
											</template>
											<tr class="bl-grand-total-row">
												<td colspan="2" class="ta-left">{{ __("TOTAL CAPITAUX PROPRES + PASSIFS") }}</td>
												<td class="ta-right bl-mono">{{ format_amount(payload.totals.passif_n) }}</td>
												<template v-if="show_n1_cols && has_previous">
													<td class="ta-right bl-mono">{{ format_amount(payload.totals.passif_n1) }}</td>
													<td class="ta-right bl-mono">—</td>
												</template>
											</tr>
										</tbody>
									</table>
								</div>
							</div>
						</div>
					</div>

					<!-- TAB 2: COMPTES NON MAPPÉS -->
					<div v-show="active_tab === 'unmapped'" class="bl-panel">
						<div class="bl-unmapped-head">
							<p class="bl-muted">
								{{ __("Comptes portant un solde non nul dont le préfixe n'est affecté à aucune rubrique dans sce_mapping.py. Ils ne sont jamais devinés dans une ligne.") }}
							</p>
							<div v-if="unmapped_n1.length" class="bl-scope-switch">
								<button
									type="button"
									class="bl-scope-btn"
									:class="{ active: unmapped_scope === 'n' }"
									@click="unmapped_scope = 'n'"
								>
									N ({{ unmapped_n.length }})
								</button>
								<button
									type="button"
									class="bl-scope-btn"
									:class="{ active: unmapped_scope === 'n1' }"
									@click="unmapped_scope = 'n1'"
								>
									N-1 ({{ unmapped_n1.length }})
								</button>
							</div>
						</div>

						<div v-if="!active_unmapped.length" class="bl-sub-empty">
							<span class="bl-badge is-ok">{{ __("Complet") }}</span>
							<span>{{ __("Tous les comptes de bilan mouvementés sont mappés dans la structure SCE.") }}</span>
						</div>

						<div v-else class="bl-side-box">
							<div class="bl-table-wrap">
								<table class="bl-table">
									<thead>
										<tr>
											<th class="ta-left">{{ __("Compte PCN") }}</th>
											<th class="ta-left">{{ __("Intitulé") }}</th>
											<th class="ta-left">{{ __("Cause") }}</th>
											<th class="ta-right">{{ __("Débit") }}</th>
											<th class="ta-right">{{ __("Crédit") }}</th>
											<th class="ta-right">{{ __("Solde Net") }} ({{ currency }})</th>
											<th class="ta-right no-print">{{ __("Actions") }}</th>
										</tr>
									</thead>
									<tbody>
										<tr v-for="u in active_unmapped" :key="u.number" class="bl-data-row">
											<td class="ta-left bl-mono bl-txt-err bl-fw-bold">{{ u.number }}</td>
											<td class="ta-left">{{ u.label || "—" }}</td>
											<td class="ta-left bl-muted">
												{{ __("Préfixe") }}
												<span class="bl-mono bl-fw-semi">{{ u.prefix }}</span>
												{{ __("absent du mapping SCE") }}
											</td>
											<td class="ta-right bl-mono">{{ format_amount(u.debit) }}</td>
											<td class="ta-right bl-mono">{{ format_amount(u.credit) }}</td>
											<td class="ta-right bl-mono bl-txt-err bl-fw-bold">{{ format_amount(u.net) }}</td>
											<td class="ta-right no-print">
												<div class="bl-row-actions">
													<button type="button" class="bl-btn bl-btn-outline bl-btn-xs" @click="copy_text(u.number)">
														{{ __("Copier") }}
													</button>
													<button type="button" class="bl-btn bl-btn-dark bl-btn-xs" @click="drill_to_ledger(u.number)">
														{{ __("Grand Livre") }}
													</button>
												</div>
											</td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>
					</div>

					<!-- TAB 3: DIAGNOSTIC D'ÉCART -->
					<div v-show="active_tab === 'diagnostics'" class="bl-panel bl-diag-panel" v-if="diagnostics">
						<div class="bl-diag-box">
							<div class="bl-diag-title">
								{{ __("Décomposition exacte de l'écart") }} :
								<span class="bl-mono" :class="equilibre ? 'bl-txt-ok' : 'bl-txt-err'">
									{{ format_amount(payload.difference) }} {{ currency }}
								</span>
							</div>
							<div class="bl-diag-grid">
								<div class="bl-diag-item">
									<span class="bl-diag-lbl">{{ __("Total Débit (Grand Livre)") }}</span>
									<strong class="bl-mono">{{ format_amount(diagnostics.raw_debit) }} {{ currency }}</strong>
								</div>
								<div class="bl-diag-item">
									<span class="bl-diag-lbl">{{ __("Total Crédit (Grand Livre)") }}</span>
									<strong class="bl-mono">{{ format_amount(diagnostics.raw_credit) }} {{ currency }}</strong>
								</div>
								<div class="bl-diag-item">
									<span class="bl-diag-lbl">{{ __("Déséquilibre brut écritures") }}</span>
									<strong class="bl-mono" :class="Math.abs(diagnostics.raw_imbalance) > 0.0005 ? 'bl-txt-err' : 'bl-txt-ok'">
										{{ format_amount(diagnostics.raw_imbalance) }} {{ currency }}
									</strong>
								</div>
								<div class="bl-diag-item">
									<span class="bl-diag-lbl">{{ __("Impact comptes non mappés (Bilan)") }}</span>
									<strong class="bl-mono" :class="Math.abs(diagnostics.unmapped_bs_net) > 0.0005 ? 'bl-txt-warn' : 'bl-txt-ok'">
										{{ format_amount(diagnostics.unmapped_bs_net) }} {{ currency }}
									</strong>
								</div>
								<div class="bl-diag-item">
									<span class="bl-diag-lbl">{{ __("Comptes classes 6/7 non mappés (État)") }}</span>
									<strong class="bl-mono" :class="Math.abs(diagnostics.unmapped_etat_net) > 0.0005 ? 'bl-txt-err' : 'bl-txt-ok'">
										{{ format_amount(diagnostics.unmapped_etat_net) }} {{ currency }}
									</strong>
								</div>
								<div class="bl-diag-item">
									<span class="bl-diag-lbl">{{ __("Autres classes (8/9) / sans numéro") }}</span>
									<strong class="bl-mono" :class="Math.abs(diagnostics.other_classes_net + diagnostics.no_number_net) > 0.0005 ? 'bl-txt-err' : 'bl-txt-ok'">
										{{ format_amount(diagnostics.other_classes_net + diagnostics.no_number_net) }} {{ currency }}
									</strong>
								</div>
							</div>
						</div>

						<!-- Résultat intégré check -->
						<div class="bl-diag-box">
							<div class="bl-diag-title">{{ __("Résultat net de l'exercice intégré aux Capitaux propres") }}</div>
							<div class="bl-diag-inline">
								<span>{{ __("Produits (Classe 7)") }} : <strong class="bl-mono">{{ format_amount(diagnostics.produits_total) }} {{ currency }}</strong></span>
								<span>−</span>
								<span>{{ __("Charges (Classe 6)") }} : <strong class="bl-mono">{{ format_amount(diagnostics.charges_total) }} {{ currency }}</strong></span>
								<span>=</span>
								<strong class="bl-mono" :class="diagnostics.resultat_net >= 0 ? 'bl-txt-ok' : 'bl-txt-err'">
									{{ format_amount(diagnostics.resultat_net) }} {{ currency }}
								</strong>
							</div>
						</div>

						<!-- Unmapped Class 6/7 accounts (huge diagnostic value!) -->
						<div v-if="diagnostics.unmapped_etat?.length" class="bl-diag-box is-err-soft">
							<div class="bl-diag-title bl-txt-err">
								{{ __("Comptes de gestion (classes 6 / 7) absents du mapping État de Résultat") }}
							</div>
							<div class="bl-table-wrap bl-mt-8">
								<table class="bl-table">
									<thead>
										<tr>
											<th class="ta-left">{{ __("Compte") }}</th>
											<th class="ta-left">{{ __("Intitulé") }}</th>
											<th class="ta-right">{{ __("Débit") }}</th>
											<th class="ta-right">{{ __("Crédit") }}</th>
											<th class="ta-right">{{ __("Solde Net") }}</th>
										</tr>
									</thead>
									<tbody>
										<tr v-for="u in diagnostics.unmapped_etat" :key="u.number" class="bl-data-row">
											<td class="ta-left bl-mono bl-fw-bold bl-txt-err">{{ u.number }}</td>
											<td class="ta-left">{{ u.label || "—" }}</td>
											<td class="ta-right bl-mono">{{ format_amount(u.debit) }}</td>
											<td class="ta-right bl-mono">{{ format_amount(u.credit) }}</td>
											<td class="ta-right bl-mono bl-fw-bold bl-txt-err">{{ format_amount(u.net) }}</td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>

						<!-- Class 8 / 9 accounts -->
						<div v-if="diagnostics.other_classes?.length" class="bl-diag-box is-err-soft">
							<div class="bl-diag-title bl-txt-err">
								{{ __("Comptes hors classes 1 à 7 (classes 8 / 9)") }}
							</div>
							<div class="bl-table-wrap bl-mt-8">
								<table class="bl-table">
									<thead>
										<tr>
											<th class="ta-left">{{ __("Compte") }}</th>
											<th class="ta-left">{{ __("Intitulé") }}</th>
											<th class="ta-right">{{ __("Débit") }}</th>
											<th class="ta-right">{{ __("Crédit") }}</th>
											<th class="ta-right">{{ __("Solde Net") }}</th>
										</tr>
									</thead>
									<tbody>
										<tr v-for="u in diagnostics.other_classes" :key="u.number" class="bl-data-row">
											<td class="ta-left bl-mono bl-fw-bold bl-txt-err">{{ u.number }}</td>
											<td class="ta-left">{{ u.label || "—" }}</td>
											<td class="ta-right bl-mono">{{ format_amount(u.debit) }}</td>
											<td class="ta-right bl-mono">{{ format_amount(u.credit) }}</td>
											<td class="ta-right bl-mono bl-fw-bold bl-txt-err">{{ format_amount(u.net) }}</td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>

						<!-- Accounts without account_number -->
						<div v-if="diagnostics.no_number_accounts?.length" class="bl-diag-box is-err-soft">
							<div class="bl-diag-title bl-txt-err">
								{{ __("Écritures sur comptes sans numéro de compte dans le Plan Comptable") }}
							</div>
							<div class="bl-table-wrap bl-mt-8">
								<table class="bl-table">
									<thead>
										<tr>
											<th class="ta-left">{{ __("Compte") }}</th>
											<th class="ta-right">{{ __("Débit") }}</th>
											<th class="ta-right">{{ __("Crédit") }}</th>
											<th class="ta-right">{{ __("Solde Net") }}</th>
										</tr>
									</thead>
									<tbody>
										<tr v-for="a in diagnostics.no_number_accounts" :key="a.account" class="bl-data-row">
											<td class="ta-left bl-mono bl-fw-bold">{{ a.account }}</td>
											<td class="ta-right bl-mono">{{ format_amount(a.debit) }}</td>
											<td class="ta-right bl-mono">{{ format_amount(a.credit) }}</td>
											<td class="ta-right bl-mono bl-fw-bold bl-txt-err">{{ format_amount(a.net) }}</td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>

						<div class="bl-diag-foot no-print">
							<button type="button" class="bl-btn bl-btn-outline" @click="open_ledger_general">
								{{ __("Ouvrir le Grand Livre sur la période") }}
							</button>
						</div>
					</div>
				</section>
			</template>
		</template>
	</div>
</template>

<style scoped>
/* ── Design Tokens (matching lettrage.vue + Frappe Espresso Dark Mode) ───── */
.bl-island {
	--bl-surface: #ffffff;
	--bl-surface-alt: #f8fafc;
	--bl-surface-track: #f1f5f9;
	--bl-surface-hover: #f8fafc;
	--bl-border: #e2e8f0;
	--bl-border-input: #d1d5db;
	--bl-divider: #f1f5f9;
	--bl-text: #0f172a;
	--bl-text-secondary: #334155;
	--bl-text-muted: #64748b;
	--bl-text-faint: #94a3b8;
	--bl-primary: #2563eb;
	--bl-blue-bg: #eff6ff;
	--bl-blue-head: #eff6ff;
	--bl-blue-fg: #1e3a8a;
	--bl-blue-bd: #bfdbfe;
	--bl-indigo-bg: #eef2ff;
	--bl-indigo-head: #eef2ff;
	--bl-indigo-fg: #312e81;
	--bl-indigo-bd: #c7d2fe;
	--bl-ok-bg: #ecfdf5;
	--bl-ok-fg: #047857;
	--bl-ok-soft: #10b981;
	--bl-ok-bd: #a7f3d0;
	--bl-warn-bg: #fffbeb;
	--bl-warn-fg: #92400e;
	--bl-warn-bd: #fde68a;
	--bl-err-bg: #fff1f2;
	--bl-err-fg: #be123c;
	--bl-err-soft: #fb7185;
	--bl-err-bd: #fecdd3;
	--bl-err-solid: #be123c;
	--bl-err-solid-hover: #9f1239;
	--bl-grand-bg: #0f172a;
	--bl-grand-fg: #ffffff;
	--bl-dark-btn: #0f172a;
	--bl-dark-btn-fg: #ffffff;

	display: flex;
	flex-direction: column;
	gap: 14px;
	box-sizing: border-box;
	padding: 12px 16px 24px;
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	color: var(--bl-text);
	-webkit-font-smoothing: antialiased;
}

.bl-island.is-dark,
:global([data-theme="dark"] .bl-island) {
	--bl-surface: #1f1f1f;
	--bl-surface-alt: #242424;
	--bl-surface-track: #292929;
	--bl-surface-hover: #292929;
	--bl-border: #383838;
	--bl-border-input: #424242;
	--bl-divider: #292929;
	--bl-text: #f8f8f8;
	--bl-text-secondary: #d9d9d9;
	--bl-text-muted: #999999;
	--bl-text-faint: #7a7a7a;
	--bl-primary: #60a5fa;
	--bl-blue-bg: #0f233d;
	--bl-blue-head: #11223a;
	--bl-blue-fg: #93c5fd;
	--bl-blue-bd: #1e3a5f;
	--bl-indigo-bg: #1e1b4b;
	--bl-indigo-head: #1f1d3d;
	--bl-indigo-fg: #c7d2fe;
	--bl-indigo-bd: #3730a3;
	--bl-ok-bg: #0a3020;
	--bl-ok-fg: #7edaa1;
	--bl-ok-soft: #4ade80;
	--bl-ok-bd: #173b2c;
	--bl-warn-bg: #3d2c0a;
	--bl-warn-fg: #fcd34d;
	--bl-warn-bd: #5c4312;
	--bl-err-bg: #3b1116;
	--bl-err-fg: #fca5a5;
	--bl-err-soft: #f87171;
	--bl-err-bd: #6b1d26;
	--bl-err-solid: #e11d48;
	--bl-err-solid-hover: #be123c;
	--bl-grand-bg: #141414;
	--bl-grand-fg: #f8f8f8;
	--bl-dark-btn: #f8f8f8;
	--bl-dark-btn-fg: #171717;
	color-scheme: dark;
}

.bl-mono {
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
	font-variant-numeric: tabular-nums;
}

.bl-print-header { display: none; }

/* Card base */
.bl-card {
	background: var(--bl-surface);
	border: 1px solid var(--bl-border);
	border-radius: 12px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

/* Filter bar */
.bl-filter-bar {
	padding: 12px 14px;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
}
.bl-filters-left,
.bl-filters-right,
.bl-date-range {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}
.bl-input {
	height: 34px;
	background: var(--bl-surface);
	border: 1px solid var(--bl-border-input);
	border-radius: 8px;
	padding: 0 10px;
	font-size: 12.5px;
	font-weight: 500;
	color: var(--bl-text);
	transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.bl-input:focus {
	outline: none;
	border-color: #2563eb;
	box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}
.bl-input:disabled {
	opacity: 0.72;
	background: var(--bl-surface-alt);
	cursor: default;
}
.bl-period-select { min-width: 140px; }
.bl-date-input { font-size: 12px; }
.bl-arrow { color: var(--bl-text-faint); font-size: 12px; }

.bl-check-pill {
	display: inline-flex;
	align-items: center;
	gap: 7px;
	height: 34px;
	padding: 0 10px;
	border-radius: 8px;
	background: var(--bl-surface-alt);
	border: 1px solid var(--bl-border);
	font-size: 12px;
	font-weight: 500;
	color: var(--bl-text-secondary);
	cursor: pointer;
	user-select: none;
	margin: 0;
}
.bl-check-pill input { width: 14px; height: 14px; accent-color: #2563eb; margin: 0; }

.bl-ctx-pill {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 4px 10px;
	border-radius: 999px;
	background: var(--bl-surface-track);
	border: 1px solid var(--bl-border);
	font-size: 11px;
	font-weight: 500;
	color: var(--bl-text-muted);
}
.bl-dot { width: 6px; height: 6px; border-radius: 999px; }
.bl-dot.is-ok { background: #10b981; }
.bl-dot.is-muted { background: var(--bl-text-faint); }
.bl-exec-time { font-size: 11px; color: var(--bl-text-faint); }
.bl-muted { color: var(--bl-text-muted); font-size: 12px; }

/* Alert banner */
.bl-alert {
	border-radius: 12px;
	padding: 14px 16px;
	border: 1px solid var(--bl-border);
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
}
.bl-alert.is-err {
	background: var(--bl-err-bg);
	border-color: var(--bl-err-bd);
	color: var(--bl-err-fg);
}
.bl-alert.is-ok {
	background: var(--bl-ok-bg);
	border-color: var(--bl-ok-bd);
	color: var(--bl-ok-fg);
}
.bl-alert-main { display: flex; align-items: flex-start; gap: 12px; min-width: 0; flex: 1; }
.bl-alert-icon {
	width: 32px;
	height: 32px;
	border-radius: 8px;
	display: flex;
	align-items: center;
	justify-content: center;
	flex-shrink: 0;
	margin-top: 2px;
}
.bl-alert-icon.is-err { background: rgba(225, 29, 72, 0.14); color: var(--bl-err-fg); }
.bl-alert-icon.is-ok { background: rgba(16, 185, 129, 0.16); color: var(--bl-ok-fg); }
.bl-alert-body { font-size: 12px; line-height: 1.5; }
.bl-alert-body p { margin: 2px 0 0; }
.bl-alert-title { font-size: 13.5px; font-weight: 700; }
.bl-alert-sub { margin-top: 4px !important; opacity: 0.92; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.bl-code-chip {
	background: var(--bl-surface);
	border: 1px solid var(--bl-err-bd);
	color: var(--bl-err-fg);
	border-radius: 6px;
	padding: 1px 7px;
	font-size: 11px;
	font-weight: 700;
	font-family: "JetBrains Mono", ui-monospace, monospace;
	cursor: pointer;
}
.bl-code-chip:hover { text-decoration: underline; }

/* KPI Strip */
.bl-kpi-grid {
	display: grid;
	grid-template-columns: repeat(3, minmax(0, 1fr));
	gap: 14px;
}
.bl-kpi-card {
	background: var(--bl-surface);
	border: 1px solid var(--bl-border);
	border-radius: 12px;
	padding: 18px 20px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.bl-kpi-card.is-err { border-color: var(--bl-err-bd); }
.bl-kpi-card.is-ok { border-color: var(--bl-ok-bd); }
.bl-kpi-head {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	font-size: 12px;
	font-weight: 500;
	color: var(--bl-text-muted);
}
.bl-kpi-val {
	margin-top: 8px;
	font-size: 24px;
	font-weight: 700;
	letter-spacing: -0.02em;
	color: var(--bl-text);
	display: flex;
	align-items: baseline;
	gap: 6px;
}
.bl-kpi-cur { font-family: "Inter", sans-serif; font-size: 12px; font-weight: 500; color: var(--bl-text-faint); }
.bl-kpi-foot {
	margin-top: 8px;
	padding-top: 8px;
	border-top: 1px solid var(--bl-divider);
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	font-size: 11px;
	color: var(--bl-text-muted);
}

/* Badges */
.bl-badge {
	padding: 2px 8px;
	border-radius: 999px;
	font-size: 10.5px;
	font-weight: 600;
	border: 1px solid transparent;
	white-space: nowrap;
}
.bl-badge.is-blue { background: var(--bl-blue-bg); color: var(--bl-blue-fg); border-color: var(--bl-blue-bd); }
.bl-badge.is-indigo { background: var(--bl-indigo-bg); color: var(--bl-indigo-fg); border-color: var(--bl-indigo-bd); }
.bl-badge.is-ok { background: var(--bl-ok-bg); color: var(--bl-ok-fg); border-color: var(--bl-ok-bd); }
.bl-badge.is-err { background: var(--bl-err-bg); color: var(--bl-err-fg); border-color: var(--bl-err-bd); }

.bl-txt-ok { color: var(--bl-ok-fg) !important; }
.bl-txt-ok-soft { color: var(--bl-ok-soft) !important; }
.bl-txt-err { color: var(--bl-err-fg) !important; }
.bl-txt-err-soft { color: var(--bl-err-soft) !important; }
.bl-txt-warn { color: var(--bl-warn-fg) !important; }
.bl-fw-bold { font-weight: 700; }
.bl-fw-semi { font-weight: 600; }

/* Main Tabs Card */
.bl-main-card { overflow: hidden; }
.bl-tabbar {
	padding: 0 18px;
	border-bottom: 1px solid var(--bl-border);
	background: var(--bl-surface-alt);
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
}
.bl-tabs { display: flex; align-items: center; gap: 6px; overflow-x: auto; }
.bl-tab {
	appearance: none;
	background: transparent;
	border: none;
	border-bottom: 2px solid transparent;
	padding: 12px 10px;
	font-size: 12.5px;
	font-weight: 500;
	color: var(--bl-text-muted);
	display: inline-flex;
	align-items: center;
	gap: 6px;
	cursor: pointer;
	white-space: nowrap;
	transition: color 0.12s ease, border-color 0.12s ease;
}
.bl-tab:hover { color: var(--bl-text); }
.bl-tab.active {
	border-bottom-color: #2563eb;
	color: #2563eb;
	font-weight: 600;
}
.bl-tab-count {
	padding: 1px 6px;
	border-radius: 999px;
	font-size: 10px;
	font-weight: 700;
	background: var(--bl-surface-track);
	color: var(--bl-text-muted);
}
.bl-tab-count.is-err { background: var(--bl-err-bg); color: var(--bl-err-fg); }
.bl-tab-count.is-warn { background: var(--bl-warn-bg); color: var(--bl-warn-fg); }

.bl-tab-tools { display: flex; align-items: center; gap: 12px; padding: 6px 0; }
.bl-mini-toggle {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	font-size: 11.5px;
	font-weight: 500;
	color: var(--bl-text-muted);
	cursor: pointer;
	user-select: none;
	margin: 0;
}
.bl-mini-toggle input { width: 13px; height: 13px; accent-color: #2563eb; margin: 0; }

.bl-panel { padding: 16px; }

/* Side-by-side tables */
.bl-side-grid {
	display: grid;
	grid-template-columns: repeat(2, minmax(0, 1fr));
	gap: 16px;
	align-items: start;
}
.bl-side-grid.is-wide-cols { grid-template-columns: minmax(0, 1fr); }

.bl-side-box {
	border: 1px solid var(--bl-border);
	border-radius: 10px;
	overflow: hidden;
	background: var(--bl-surface);
}
.bl-side-head {
	padding: 10px 14px;
	border-bottom: 1px solid var(--bl-border);
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
}
.bl-side-head h2 {
	margin: 0;
	font-size: 11.5px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.05em;
}
.bl-side-head-val { font-size: 12px; font-weight: 700; }
.bl-side-head.is-blue { background: var(--bl-blue-head); color: var(--bl-blue-fg); }
.bl-side-head.is-indigo { background: var(--bl-indigo-head); color: var(--bl-indigo-fg); }

.bl-table-wrap { overflow-x: auto; }
.bl-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.bl-table thead th {
	padding: 8px 12px;
	background: var(--bl-surface-alt);
	border-bottom: 1px solid var(--bl-border);
	font-size: 10px;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.04em;
	color: var(--bl-text-muted);
	white-space: nowrap;
}
.bl-table tbody td { padding: 8px 12px; border-bottom: 1px solid var(--bl-divider); }
.bl-table tbody tr:last-child td { border-bottom: none; }

.ta-left { text-align: left; }
.ta-center { text-align: center; }
.ta-right { text-align: right; }
.w-prefix { width: 92px; }
.w-amt { width: 132px; }
.w-pct { width: 84px; }

.bl-sec-row td {
	background: var(--bl-surface-track);
	font-size: 10.5px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.04em;
	color: var(--bl-text-secondary);
	padding: 7px 12px;
}
.bl-data-row:hover td { background: var(--bl-surface-hover); }
.bl-prefix-cell { font-size: 10.5px; color: var(--bl-text-faint); white-space: nowrap; }
.bl-val-nonzero { font-weight: 600; color: var(--bl-text); white-space: nowrap; }
.bl-val-zero { color: var(--bl-text-faint); white-space: nowrap; }
.bl-val-n1 { color: var(--bl-text-muted); white-space: nowrap; }
.bl-val-pct { font-size: 11px; color: var(--bl-text-muted); white-space: nowrap; }

.bl-drill-link {
	background: none;
	border: none;
	padding: 0;
	font: inherit;
	color: var(--bl-text-secondary);
	text-align: left;
	cursor: pointer;
	transition: color 0.12s ease;
}
.bl-drill-link:hover {
	color: var(--bl-primary);
	text-decoration: underline;
	text-underline-offset: 2px;
}
.bl-computed-lbl { display: inline-flex; align-items: center; gap: 6px; color: var(--bl-text); font-weight: 500; }
.bl-computed-tag {
	padding: 1px 5px;
	border-radius: 4px;
	font-size: 9.5px;
	font-weight: 600;
	text-transform: uppercase;
	background: var(--bl-blue-bg);
	color: var(--bl-blue-fg);
	border: 1px solid var(--bl-blue-bd);
}

.bl-subtotal-row td {
	background: var(--bl-surface-alt);
	font-weight: 600;
	font-size: 11.5px;
	color: var(--bl-text);
	border-top: 1px solid var(--bl-border);
}
.bl-grand-total-row td {
	background: var(--bl-grand-bg);
	color: var(--bl-grand-fg);
	font-weight: 700;
	font-size: 12px;
	padding: 11px 12px;
	border-top: none;
}

/* Unmapped tab */
.bl-unmapped-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
	margin-bottom: 12px;
}
.bl-unmapped-head p { margin: 0; }
.bl-scope-switch {
	display: inline-flex;
	padding: 2px;
	border-radius: 8px;
	background: var(--bl-surface-track);
	border: 1px solid var(--bl-border);
}
.bl-scope-btn {
	background: transparent;
	border: none;
	border-radius: 6px;
	padding: 4px 10px;
	font-size: 11.5px;
	font-weight: 600;
	color: var(--bl-text-muted);
	cursor: pointer;
}
.bl-scope-btn.active {
	background: var(--bl-surface);
	color: var(--bl-text);
	box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}
.bl-sub-empty {
	padding: 24px;
	border: 1px dashed var(--bl-border);
	border-radius: 10px;
	display: flex;
	align-items: center;
	justify-content: center;
	gap: 10px;
	font-size: 12.5px;
	color: var(--bl-text-muted);
}
.bl-row-actions { display: inline-flex; align-items: center; gap: 6px; }

/* Diagnostics tab */
.bl-diag-panel { display: flex; flex-direction: column; gap: 12px; }
.bl-diag-box {
	padding: 14px 16px;
	border-radius: 10px;
	background: var(--bl-surface-alt);
	border: 1px solid var(--bl-border);
}
.bl-diag-box.is-err-soft {
	background: var(--bl-err-bg);
	border-color: var(--bl-err-bd);
}
.bl-diag-title { font-size: 12.5px; font-weight: 700; color: var(--bl-text); margin-bottom: 10px; }
.bl-diag-grid {
	display: grid;
	grid-template-columns: repeat(3, minmax(0, 1fr));
	gap: 10px;
}
.bl-diag-item {
	background: var(--bl-surface);
	border: 1px solid var(--bl-border);
	border-radius: 8px;
	padding: 10px 12px;
	display: flex;
	flex-direction: column;
	gap: 4px;
	font-size: 12.5px;
}
.bl-diag-lbl { font-size: 11px; color: var(--bl-text-muted); }
.bl-diag-inline { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; font-size: 12.5px; }
.bl-diag-foot { display: flex; justify-content: flex-end; }
.bl-mt-8 { margin-top: 8px; }

/* Buttons */
.bl-btn {
	height: 32px;
	padding: 0 12px;
	border-radius: 8px;
	border: 1px solid transparent;
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	white-space: nowrap;
	transition: all 0.12s ease;
}
.bl-btn-xs { height: 26px; padding: 0 9px; font-size: 11px; border-radius: 6px; }
.bl-btn-err { background: var(--bl-err-solid); color: #ffffff; }
.bl-btn-err:hover { background: var(--bl-err-solid-hover); }
.bl-btn-dark { background: var(--bl-dark-btn); color: var(--bl-dark-btn-fg); }
.bl-btn-dark:hover { opacity: 0.9; }
.bl-btn-outline { background: var(--bl-surface); border-color: var(--bl-border-input); color: var(--bl-text-secondary); }
.bl-btn-outline:hover { background: var(--bl-surface-track); }

/* Empty & Loading states */
.bl-empty-state {
	background: var(--bl-surface);
	border: 1px dashed var(--bl-border);
	border-radius: 12px;
	padding: 60px 24px;
	text-align: center;
	color: var(--bl-text-muted);
}
.bl-empty-icon {
	width: 48px;
	height: 48px;
	margin: 0 auto 12px;
	border-radius: 12px;
	background: var(--bl-surface-track);
	color: var(--bl-text-muted);
	display: flex;
	align-items: center;
	justify-content: center;
}
.bl-empty-state h3 { margin: 0 0 6px; font-size: 15px; font-weight: 600; color: var(--bl-text); }
.bl-empty-state p { margin: 0; font-size: 13px; }

.bl-loading-card {
	padding: 48px 20px;
	display: flex;
	align-items: center;
	justify-content: center;
	gap: 10px;
	font-size: 13px;
	color: var(--bl-text-muted);
}
.bl-spinner {
	width: 18px;
	height: 18px;
	border-radius: 999px;
	border: 2px solid var(--bl-border);
	border-top-color: #2563eb;
	animation: bl-spin 0.7s linear infinite;
}
@keyframes bl-spin { to { transform: rotate(360deg); } }

/* Responsive */
@media (max-width: 1100px) {
	.bl-side-grid { grid-template-columns: minmax(0, 1fr); }
	.bl-diag-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 768px) {
	.bl-kpi-grid,
	.bl-diag-grid { grid-template-columns: minmax(0, 1fr); }
}

/* Print */
@media print {
	.no-print { display: none !important; }
	.bl-print-header { display: block !important; margin-bottom: 12px; }
	.bl-print-header h1 { margin: 0; font-size: 18px; }
	.bl-print-header p { margin: 2px 0 0; font-size: 12px; color: #475569; }
	.bl-island { gap: 10px; color: #0f172a !important; }
	.bl-card,
	.bl-kpi-card,
	.bl-side-box { box-shadow: none !important; border-color: #cbd5e1 !important; }
	.bl-side-grid { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }
	.bl-grand-total-row td { background: #0f172a !important; color: #ffffff !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
</style>

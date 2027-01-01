<script setup>
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, ref, watch } from "vue";
import { Badge, Button, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__ || ((s) => s);

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.organization.doctype.axeane_bridge.axeane_bridge";
const DEFAULT_BASE_URL = "https://axeaneapi.ch/service";

const render_error = ref(null);
onErrorCaptured((error, _inst, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── UI State ────────────────────────────────────────────────────────────────
const active_tab = ref("live"); // "live" | "companies" | "results"

// ── Auth & discovery state ──────────────────────────────────────────────────
const jwt_token = ref("");
const base_url = ref(DEFAULT_BASE_URL);
const inspecting = ref(false);
const token_info = ref(null);
const onboarding = ref(null);

const import_all = ref(true);
const selected_company_id = ref(null);
const selected_exercices = ref({});

// ── Scope options ───────────────────────────────────────────────────────────
const options = ref({
	import_master_data: 1,
	import_exercices: 1,
	import_chart_of_accounts: 1,
	create_clients_suppliers: 1,
	import_journals: 1,
	import_tax_models: 1,
	import_banques: 1,
	import_journal_models: 1,
	import_dm_declarations: 1,
	import_transactions: 1,
	include_pdfs: 1,
	replace_existing_ledger: 1,
	dry_run: 0,
});

const SCOPE_ITEMS = [
	{ key: "import_master_data", label: "Master Data (Entreprise)" },
	{ key: "import_exercices", label: "Exercices Comptables" },
	{ key: "import_chart_of_accounts", label: "Plan Comptable" },
	{ key: "create_clients_suppliers", label: "Clients (411) & Fournisseurs (401)" },
	{ key: "import_journals", label: "Journaux Comptables" },
	{ key: "import_tax_models", label: "Modèles de Taxe" },
	{ key: "import_banques", label: "Banques (532)" },
	{ key: "import_journal_models", label: "Modèles d'écriture" },
	{ key: "import_dm_declarations", label: "Déclarations Mensuelles (DM)" },
	{ key: "import_transactions", label: "Transactions (Grand Livre)" },
	{ key: "replace_existing_ledger", label: "Remplacer l'import précédent" },
];

const PIPELINE_STEPS = [
	{ key: "auth", label: "Auth" },
	{ key: "companies", label: "Entreprises" },
	{ key: "referential", label: "Référentiel" },
	{ key: "ledger", label: "Grand Livre" },
	{ key: "pieces", label: "PDF Facturation" },
	{ key: "dm", label: "DM" },
	{ key: "done", label: "Terminé" },
];

// ── Job & results state ─────────────────────────────────────────────────────
const importing = ref(false);
const job_state = ref(null);
const import_result = ref(null);
let poll_timer = null;

// ── Derived state ───────────────────────────────────────────────────────────
const companies = computed(() => token_info.value?.companies || []);
const total_exercices = computed(() =>
	companies.value.reduce((acc, c) => acc + (c.exercices?.length || 0), 0)
);

const token_badge = computed(() => {
	if (!token_info.value) return { theme: "gray", label: __("En attente") };
	if (!token_info.value.has_token) return { theme: "red", label: __("Absent") };
	return token_info.value.valid
		? { theme: "green", label: __("Valide") }
		: { theme: "red", label: __("Expiré") };
});

const current_phase_index = computed(() => {
	const p = job_state.value?.phase || (job_state.value?.status === "done" ? "done" : "");
	const idx = PIPELINE_STEPS.findIndex((s) => s.key === p);
	return idx;
});

const live_stats = computed(() => {
	const s = job_state.value?.live_stats || {};
	return {
		companies_done: s.companies_done || 0,
		companies_total: s.companies_total || companies.value.length || 0,
		exercices_done: s.exercices_done || 0,
		accounts_inserted: s.accounts_inserted || 0,
		tiers_total: (s.clients_created || 0) + (s.fournisseurs_created || 0),
		gl_rows_inserted: s.gl_rows_inserted || 0,
		pieces_created: s.pieces_created || 0,
		pdfs_saved: s.pdfs_saved || 0,
		pdfs_skipped: s.pdfs_skipped || 0,
		dm_declarations_created: s.dm_declarations_created || 0,
	};
});

const live_feed = computed(() => {
	const items = job_state.value?.feed || [];
	return [...items].reverse();
});

// ── Live Console Terminal state ─────────────────────────────────────────────
const term_el = ref(null);
const term_filter = ref("ALL");
const term_search = ref("");
const term_autoscroll = ref(true);
const term_cleared_at = ref(0);

const TERM_LEVELS = ["ALL", "HTTP", "SAVE", "OK", "WARN", "ERR"];

const raw_terminal = computed(() => {
	const lines = job_state.value?.terminal || [];
	return lines.slice(term_cleared_at.value);
});

const filtered_terminal = computed(() => {
	const lvl = term_filter.value;
	const q = (term_search.value || "").trim().toLowerCase();
	return raw_terminal.value.filter((line) => {
		if (lvl !== "ALL" && line.level !== lvl) return false;
		if (q) {
			const hay = `${line.ts} ${line.level} ${line.tag || ""} ${line.msg || ""}`.toLowerCase();
			if (!hay.includes(q)) return false;
		}
		return true;
	});
});

function term_level_class(level) {
	if (level === "HTTP") return "text-cyan-400";
	if (level === "SAVE") return "text-sky-400";
	if (level === "OK") return "text-emerald-400";
	if (level === "WARN") return "text-amber-400";
	if (level === "ERR") return "text-rose-400";
	return "text-slate-400";
}

function clear_terminal() {
	term_cleared_at.value = (job_state.value?.terminal || []).length;
}

function copy_terminal() {
	const text = filtered_terminal.value
		.map((l) => `[${l.ts}] [${l.level}] [${l.tag || "SYS"}] ${l.msg}`)
		.join("\n");
	if (!text) return;
	navigator.clipboard?.writeText(text).then(() => {
		frappe.show_alert({ message: __("Journal terminal copié."), indicator: "green" });
	}).catch(() => {});
}

watch(
	() => (job_state.value?.terminal || []).length,
	() => {
		if (!term_autoscroll.value) return;
		nextTick(() => {
			if (term_el.value) {
				term_el.value.scrollTop = term_el.value.scrollHeight;
			}
		});
	}
);

const result_summary = computed(() => {
	const res = import_result.value;
	if (!res) return null;
	const is_dry = Boolean(res.dry_run);
	const is_agg = Boolean(res.all_companies) || Array.isArray(res.companies);
	const totals = is_agg ? res.totals || {} : res;
	const company_results = is_agg ? res.companies || [] : [];
	const has_failures = Boolean(res.companies_failed) || res.ok === false;
	const ledger_sources = is_agg
		? company_results.flatMap((c) => c.ledger || [])
		: res.ledger || [];

	let mat_vt = 0;
	let mat_ac = 0;
	let mat_bq = 0;
	let total_gl_rows = 0;
	for (const item of ledger_sources) {
		total_gl_rows += item.rows_inserted || 0;
		const created = item.materialization?.created || {};
		mat_vt += created.receivable || 0;
		mat_ac += created.payable || 0;
		mat_bq += created.treasury || 0;
	}

	return {
		is_dry,
		is_agg,
		has_failures,
		totals,
		company_results,
		companies_ok: res.companies_ok ?? (res.ok ? 1 : 0),
		companies_failed: res.companies_failed || 0,
		companies_count: res.companies_count || (is_agg ? company_results.length : 1),
		total_gl_rows,
		mat_vt,
		mat_ac,
		mat_bq,
		status_theme: has_failures ? "amber" : is_dry ? "blue" : "green",
		status_label: has_failures ? __("PARTIEL") : is_dry ? __("SIMULATION") : __("SUCCÈS"),
		warnings: res.warnings || [],
	};
});

// ── Helpers ─────────────────────────────────────────────────────────────────
function stop_polling() {
	if (poll_timer) {
		clearInterval(poll_timer);
		poll_timer = null;
	}
}

function init_company_selection(list) {
	if (!list?.length) {
		selected_company_id.value = null;
		selected_exercices.value = {};
		return;
	}
	if (!selected_company_id.value || !list.some((c) => c.entreprise_id === selected_company_id.value)) {
		selected_company_id.value = list[0].entreprise_id;
	}
	const next_map = {};
	for (const c of list) {
		next_map[c.entreprise_id] = (c.exercices || []).map((ex) => ex.exercice_id);
	}
	selected_exercices.value = next_map;
}

function is_ex_checked(eid, ex_id) {
	return (selected_exercices.value[eid] || []).includes(ex_id);
}

function toggle_ex(eid, ex_id) {
	const cur = selected_exercices.value[eid] || [];
	selected_exercices.value = {
		...selected_exercices.value,
		[eid]: cur.includes(ex_id) ? cur.filter((id) => id !== ex_id) : [...cur, ex_id],
	};
}

function toggle_all_ex(company) {
	const all_ids = (company.exercices || []).map((ex) => ex.exercice_id);
	const cur = selected_exercices.value[company.entreprise_id] || [];
	selected_exercices.value = {
		...selected_exercices.value,
		[company.entreprise_id]: cur.length < all_ids.length ? all_ids : [],
	};
}

function gl_count(company_row) {
	return (company_row.ledger || []).reduce((acc, it) => acc + (it.rows_inserted || 0), 0);
}

function feed_dot_class(level) {
	if (level === "success") return "bg-surface-green-5";
	if (level === "warning") return "bg-surface-amber-5";
	if (level === "error") return "bg-surface-red-5";
	return "bg-surface-blue-5";
}

function step_state(idx) {
	const cur = current_phase_index.value;
	if (!job_state.value) return "idle";
	if (job_state.value.status === "done") return "done";
	if (job_state.value.status === "error" && idx === cur) return "error";
	if (cur < 0) return idx === 0 ? "active" : "idle";
	if (idx < cur) return "done";
	if (idx === cur) return "active";
	return "idle";
}

// ── API calls ───────────────────────────────────────────────────────────────
function load_onboarding() {
	frappe
		.xcall(`${API}.get_bridge_onboarding`)
		.then((res) => {
			if (res) onboarding.value = res;
		})
		.catch(() => {});
}

function inspect_token() {
	inspecting.value = true;
	frappe
		.xcall(`${API}.get_cached_or_inspect_token`, {
			jwt_token: (jwt_token.value || "").trim(),
			base_url: (base_url.value || "").trim(),
		})
		.then((res) => {
			if (!res) return;
			if (res.token && !jwt_token.value.trim()) {
				jwt_token.value = res.token;
			}
			token_info.value = res;
			init_company_selection(res.companies || []);
			if (!importing.value && (res.companies || []).length) {
				active_tab.value = "companies";
			}
		})
		.finally(() => {
			inspecting.value = false;
		});
}

function start_polling(job_id) {
	stop_polling();
	const poll = () => {
		frappe
			.xcall(`${API}.get_import_job_status`, { job_id })
			.then((state) => {
				if (!state) return;
				job_state.value = state;
				if (state.status === "done" && state.result) {
					stop_polling();
					importing.value = false;
					import_result.value = state.result;
					active_tab.value = "results";
				} else if (state.status === "error" || state.status === "unknown") {
					stop_polling();
					importing.value = false;
				}
			})
			.catch(() => {});
	};
	poll();
	poll_timer = setInterval(poll, 1000);
}

function run_import() {
	const token = (jwt_token.value || "").trim();
	const url = (base_url.value || "").trim();

	let entreprise_id = 0;
	let ex_ids = [];
	if (!import_all.value) {
		if (!selected_company_id.value) {
			frappe.msgprint({
				title: __("Sélection requise"),
				message: __("Sélectionnez une entreprise ou activez « Importer TOUT »."),
				indicator: "orange",
			});
			return;
		}
		entreprise_id = selected_company_id.value;
		ex_ids = selected_exercices.value[entreprise_id] || [];
		if (!ex_ids.length && options.value.import_transactions) {
			frappe.msgprint({
				title: __("Exercice requis"),
				message: __("Cochez au moins un exercice pour importer les transactions."),
				indicator: "orange",
			});
			return;
		}
	}

	const payload_opts = import_all.value
		? {
				import_master_data: 1,
				import_exercices: 1,
				import_chart_of_accounts: 1,
				create_clients_suppliers: 1,
				import_tax_models: 1,
				import_banques: 1,
				import_journal_models: 1,
				import_dm_declarations: 1,
				import_journals: 1,
				import_transactions: 1,
				import_pieces: 1,
				include_pdfs: options.value.include_pdfs ? 1 : 0,
				replace_existing_ledger: 1,
				dry_run: options.value.dry_run ? 1 : 0,
			}
		: {
				...options.value,
				import_pieces: 1,
			};

	stop_polling();
	import_result.value = null;
	term_cleared_at.value = 0;
	importing.value = true;
	active_tab.value = "terminal";
	job_state.value = {
		status: "queued",
		phase: "auth",
		pct: 2,
		message: __("Démarrage du flux Axeane → ERPNext (lecture seule)..."),
		live_stats: {},
		feed: [],
	};

	frappe
		.xcall(`${API}.run_bridge_import`, {
			jwt_token: token,
			base_url: url,
			entreprise_id,
			exercice_ids: JSON.stringify(ex_ids),
			options: JSON.stringify(payload_opts),
			all_companies: import_all.value ? 1 : 0,
		})
		.then((msg) => {
			if (!msg) {
				importing.value = false;
				return;
			}
			if (msg.queued && msg.job_id) {
				start_polling(msg.job_id);
			} else {
				importing.value = false;
				import_result.value = msg;
				active_tab.value = "results";
			}
		})
		.catch((err) => {
			importing.value = false;
			job_state.value = {
				status: "error",
				phase: "auth",
				pct: 100,
				message: __("Erreur lors du lancement de la synchronisation."),
				error: err?.message || "",
			};
		});
}

onMounted(() => {
	emit("title", __("Axeane Bridge · Live Sync"));
	load_onboarding();
	inspect_token();
});

onBeforeUnmount(stop_polling);
</script>

<template>
	<div class="h-full overflow-y-auto bg-surface-gray-1/60 p-5 md:p-6">
		<div v-if="render_error" class="rounded-lg border border-surface-red-3 bg-surface-red-1 p-4 text-sm text-ink-red-7">
			{{ render_error }}
		</div>

		<div v-else class="mx-auto max-w-7xl space-y-4">
			<!-- Compact Command Header -->
			<div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-surface-gray-2 bg-surface-white px-5 py-4 shadow-xs">
				<div class="space-y-1">
					<div class="flex flex-wrap items-center gap-2">
						<h1 class="text-lg font-semibold text-ink-gray-9">
							{{ __("Pont Axeane Kompta → ERPNext") }}
						</h1>
						<Badge theme="green" size="sm" :label="__('Lecture seule Axeane')" />
						<Badge :theme="token_badge.theme" size="sm" :label="token_badge.label" />
						<Badge v-if="options.dry_run" theme="amber" size="sm" :label="__('Simulation')" />
					</div>
					<p class="text-xs text-ink-gray-5">
						{{ __("Synchronisation progressive en continu : sauvegarde immédiate dans ERPNext et dépôt des PDF dans Facturation (Home/Facturation).") }}
					</p>
				</div>
				<div class="flex flex-wrap items-center gap-2">
					<Button
						variant="outline"
						icon-left="refresh-cw"
						:loading="inspecting"
						:label="__('Analyser JWT')"
						@click="inspect_token"
					/>
					<Button
						variant="solid"
						icon-left="play"
						:loading="importing"
						:disabled="importing"
						:label="import_all ? __('Lancer Sync Complète') : __('Lancer Sync Ciblée')"
						@click="run_import"
					/>
				</div>
			</div>

			<!-- Horizontal Pipeline Stepper -->
			<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-4 py-3 shadow-xs">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<div
						v-for="(step, idx) in PIPELINE_STEPS"
						:key="step.key"
						class="flex flex-1 items-center gap-2"
					>
						<div class="flex items-center gap-2">
							<span
								class="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold transition"
								:class="
									step_state(idx) === 'done'
										? 'bg-surface-green-2 text-ink-green-7 border border-surface-green-4'
										: step_state(idx) === 'active'
											? 'bg-surface-blue-2 text-ink-blue-7 border border-surface-blue-4'
											: step_state(idx) === 'error'
												? 'bg-surface-red-2 text-ink-red-7 border border-surface-red-4'
												: 'bg-surface-gray-1 text-ink-gray-5 border border-surface-gray-2'
								"
							>
								{{ idx + 1 }}
							</span>
							<span
								class="whitespace-nowrap text-xs font-medium"
								:class="
									step_state(idx) === 'active'
										? 'text-ink-blue-7'
										: step_state(idx) === 'done'
											? 'text-ink-green-7'
											: 'text-ink-gray-6'
								"
							>
								{{ __(step.label) }}
							</span>
						</div>
						<div
							v-if="idx < PIPELINE_STEPS.length - 1"
							class="mx-1 hidden h-0.5 flex-1 rounded-full sm:block"
							:class="step_state(idx) === 'done' ? 'bg-surface-green-4' : 'bg-surface-gray-2'"
						/>
					</div>
				</div>
			</div>

			<!-- Real-Time Streaming Counter Strip -->
			<div class="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-3.5 py-3 shadow-xs">
					<div class="text-[11px] font-medium uppercase tracking-wide text-ink-gray-5">{{ __("Entreprises") }}</div>
					<div class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
						{{ live_stats.companies_done }}
						<span class="text-xs font-normal text-ink-gray-5">/ {{ live_stats.companies_total || companies.length }}</span>
					</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-3.5 py-3 shadow-xs">
					<div class="text-[11px] font-medium uppercase tracking-wide text-ink-gray-5">{{ __("Comptes / Tiers") }}</div>
					<div class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
						{{ live_stats.accounts_inserted }}
						<span class="text-xs font-normal text-ink-gray-5">· {{ live_stats.tiers_total }}</span>
					</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-3.5 py-3 shadow-xs">
					<div class="text-[11px] font-medium uppercase tracking-wide text-ink-gray-5">{{ __("Lignes GL") }}</div>
					<div class="mt-1 text-xl font-semibold tabular-nums text-ink-blue-7">
						{{ live_stats.gl_rows_inserted }}
					</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-3.5 py-3 shadow-xs">
					<div class="text-[11px] font-medium uppercase tracking-wide text-ink-gray-5">{{ __("Pièces Fact.") }}</div>
					<div class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
						{{ live_stats.pieces_created }}
					</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-3.5 py-3 shadow-xs">
					<div class="text-[11px] font-medium uppercase tracking-wide text-ink-gray-5">{{ __("PDF Facturation") }}</div>
					<div class="mt-1 text-xl font-semibold tabular-nums text-ink-green-7">
						{{ live_stats.pdfs_saved }}
						<span v-if="live_stats.pdfs_skipped" class="text-[11px] font-normal text-ink-gray-5">+{{ live_stats.pdfs_skipped }} déjà</span>
					</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-3.5 py-3 shadow-xs">
					<div class="text-[11px] font-medium uppercase tracking-wide text-ink-gray-5">{{ __("DM calculées") }}</div>
					<div class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
						{{ live_stats.dm_declarations_created }}
					</div>
				</div>
			</div>

			<!-- Main Two-Column Console -->
			<div class="grid grid-cols-1 gap-4 lg:grid-cols-12">
				<!-- Left Workspace: Tabbed Live Console -->
				<div class="space-y-4 lg:col-span-8">
					<!-- Segmented Tab Switcher -->
					<div class="inline-flex rounded-lg border border-surface-gray-2 bg-surface-white p-1 shadow-xs">
						<button
							type="button"
							class="rounded-md px-3.5 py-1.5 text-xs font-medium transition"
							:class="active_tab === 'live' ? 'bg-surface-gray-9 text-white' : 'text-ink-gray-6 hover:bg-surface-gray-1'"
							@click="active_tab = 'live'"
						>
							{{ __("Flux en direct") }}
							<span v-if="importing" class="ml-1 inline-block h-1.5 w-1.5 rounded-full bg-surface-green-4" />
						</button>
						<button
							type="button"
							class="rounded-md px-3.5 py-1.5 text-xs font-medium transition"
							:class="active_tab === 'companies' ? 'bg-surface-gray-9 text-white' : 'text-ink-gray-6 hover:bg-surface-gray-1'"
							@click="active_tab = 'companies'"
						>
							{{ __("Entreprises") }} ({{ companies.length }})
						</button>
						<button
							type="button"
							class="rounded-md px-3.5 py-1.5 text-xs font-medium transition"
							:class="active_tab === 'terminal' ? 'bg-surface-gray-9 text-white' : 'text-ink-gray-6 hover:bg-surface-gray-1'"
							@click="active_tab = 'terminal'"
						>
							{{ __("Terminal") }}
							<span v-if="raw_terminal.length" class="ml-1 font-mono text-[10px] opacity-75">{{ raw_terminal.length }}</span>
						</button>
						<button
							type="button"
							class="rounded-md px-3.5 py-1.5 text-xs font-medium transition"
							:class="active_tab === 'results' ? 'bg-surface-gray-9 text-white' : 'text-ink-gray-6 hover:bg-surface-gray-1'"
							@click="active_tab = 'results'"
						>
							{{ __("Résultats") }}
						</button>
					</div>

					<!-- TAB: LIVE STREAM -->
					<div v-if="active_tab === 'live'" class="space-y-4 rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<div class="flex flex-wrap items-center justify-between gap-2">
							<div>
								<div class="text-sm font-semibold text-ink-gray-9">
									{{ job_state?.current_company || __("Prêt à synchroniser") }}
									<span v-if="job_state?.current_exercice" class="ml-1 font-normal text-ink-gray-5">
										· {{ __("Exercice") }} {{ job_state.current_exercice }}
									</span>
								</div>
								<div class="mt-0.5 text-xs text-ink-gray-6">
									{{ job_state?.message || __("Les données sont sauvegardées dans ERPNext étape par étape dès leur lecture depuis Axeane.") }}
								</div>
							</div>
							<span class="font-mono text-sm font-semibold tabular-nums text-ink-blue-7">
								{{ job_state?.pct || 0 }}%
							</span>
						</div>

						<div class="h-2.5 w-full overflow-hidden rounded-full bg-surface-gray-2">
							<div
								class="h-full rounded-full transition-all duration-300"
								:class="job_state?.status === 'error' ? 'bg-surface-red-5' : job_state?.status === 'done' ? 'bg-surface-green-5' : 'bg-surface-blue-5'"
								:style="{ width: `${Math.max(0, Math.min(100, job_state?.pct || 0))}%` }"
							/>
						</div>

						<div
							v-if="job_state?.status === 'error' && job_state?.error"
							class="rounded-md border border-surface-red-3 bg-surface-red-1 p-3 text-xs text-ink-red-7 whitespace-pre-wrap"
						>
							{{ job_state.error }}
						</div>

						<!-- Live Activity Feed -->
						<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/50">
							<div class="flex items-center justify-between border-b border-surface-gray-2 px-3.5 py-2">
								<span class="text-[11px] font-semibold uppercase tracking-wide text-ink-gray-6">
									{{ __("Journal d'exécution en temps réel") }}
								</span>
								<span class="text-[11px] text-ink-gray-5">{{ live_feed.length }} {{ __("événement(s)") }}</span>
							</div>
							<div v-if="!live_feed.length" class="p-6 text-center text-xs text-ink-gray-5">
								{{ __("Cliquez sur « Lancer Sync Complète » pour suivre chaque sauvegarde en direct.") }}
							</div>
							<ul v-else class="max-h-80 divide-y divide-surface-gray-2/70 overflow-y-auto text-xs">
								<li
									v-for="(ev, idx) in live_feed"
									:key="idx"
									class="flex items-start gap-2.5 px-3.5 py-2"
								>
									<span class="mt-1.5 h-2 w-2 shrink-0 rounded-full" :class="feed_dot_class(ev.level)" />
									<span class="shrink-0 font-mono text-[11px] text-ink-gray-5">{{ ev.ts }}</span>
									<span class="flex-1 text-ink-gray-8">{{ ev.msg }}</span>
								</li>
							</ul>
						</div>
					</div>

					<!-- TAB: COMPANIES & EXERCICES -->
					<div v-else-if="active_tab === 'companies'" class="space-y-4 rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<div class="flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 pb-3">
							<div>
								<h2 class="text-sm font-semibold text-ink-gray-9">
									{{ __("Entreprises & Exercices découverts") }}
									<span class="ml-1 font-normal text-ink-gray-5">({{ companies.length }} · {{ total_exercices }} ex.)</span>
								</h2>
							</div>
							<label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-8">
								<input v-model="import_all" type="checkbox" />
								{{ __("Tout importer") }}
							</label>
						</div>

						<div
							v-if="!companies.length"
							class="rounded-md border border-dashed border-surface-gray-3 bg-surface-gray-1/40 p-6 text-center text-xs text-ink-gray-5"
						>
							{{ __("Aucune entreprise détectée. Vérifiez le jeton JWT puis cliquez « Analyser JWT ».") }}
						</div>

						<div v-else class="grid grid-cols-1 gap-3 md:grid-cols-2">
							<div
								v-for="c in companies"
								:key="c.entreprise_id"
								class="rounded-lg border p-3.5 transition"
								:class="
									!import_all && selected_company_id === c.entreprise_id
										? 'border-surface-blue-4 bg-surface-blue-1/20'
										: 'border-surface-gray-2 bg-surface-gray-1/30 hover:border-surface-gray-3'
								"
							>
								<div class="flex items-start justify-between gap-2">
									<label class="flex cursor-pointer items-start gap-2">
										<input
											v-if="!import_all"
											v-model="selected_company_id"
											type="radio"
											name="selected_axeane_company"
											:value="c.entreprise_id"
											class="mt-1"
										/>
										<div>
											<div class="text-sm font-semibold text-ink-gray-9">{{ c.raison_sociale || c.code }}</div>
											<div class="font-mono text-[11px] text-ink-gray-5">
												[{{ c.code }}] · ID {{ c.entreprise_id }}
												<template v-if="c.mat_fiscal"> · {{ c.mat_fiscal }}</template>
											</div>
										</div>
									</label>
								</div>
								<div class="mt-3 flex flex-wrap items-center gap-1.5">
									<label
										v-for="ex in c.exercices || []"
										:key="ex.exercice_id"
										class="inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11px] font-medium"
										:class="
											!ex.closed
												? 'border-surface-blue-3 bg-surface-blue-1 text-ink-blue-7'
												: 'border-surface-gray-2 bg-surface-white text-ink-gray-6'
										"
									>
										<input
											v-if="!import_all"
											type="checkbox"
											:checked="is_ex_checked(c.entreprise_id, ex.exercice_id)"
											@change="toggle_ex(c.entreprise_id, ex.exercice_id)"
										/>
										<span>{{ ex.annee || ex.libelle }}</span>
									</label>
									<button
										v-if="!import_all && (c.exercices || []).length > 1"
										type="button"
										class="ml-auto text-[11px] text-ink-blue-7 hover:underline"
										@click="toggle_all_ex(c)"
									>
										{{ __("Tous") }}
									</button>
								</div>
							</div>
						</div>
					</div>

					<!-- TAB: LIVE CONSOLE TERMINAL -->
					<div v-else-if="active_tab === 'terminal'" class="overflow-hidden rounded-lg border border-slate-800 bg-slate-950 shadow-xs">
						<!-- Terminal Chrome Header -->
						<div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900 px-3.5 py-2">
							<div class="flex items-center gap-2">
								<div class="flex items-center gap-1.5">
									<span class="h-2.5 w-2.5 rounded-full bg-rose-500/80" />
									<span class="h-2.5 w-2.5 rounded-full bg-amber-500/80" />
									<span class="h-2.5 w-2.5 rounded-full bg-emerald-500/80" />
								</div>
								<span class="ml-1 font-mono text-[11px] font-semibold text-slate-200">
									axeane-bridge · live-console
								</span>
								<span
									v-if="importing"
									class="inline-flex items-center gap-1 rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[10px] text-emerald-400"
								>
									<span class="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
									LIVE {{ job_state?.pct || 0 }}%
								</span>
							</div>
							<div class="flex flex-wrap items-center gap-1.5">
								<label class="mr-1 flex cursor-pointer items-center gap-1 font-mono text-[10px] text-slate-400">
									<input v-model="term_autoscroll" type="checkbox" class="accent-emerald-500" />
									auto-scroll
								</label>
								<button
									type="button"
									class="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-200 hover:bg-slate-700"
									@click="copy_terminal"
								>
									Copy
								</button>
								<button
									type="button"
									class="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 font-mono text-[10px] text-slate-200 hover:bg-slate-700"
									@click="clear_terminal"
								>
									Clear
								</button>
							</div>
						</div>

						<!-- Filter Bar -->
						<div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/70 px-3.5 py-2">
							<div class="flex flex-wrap items-center gap-1">
								<button
									v-for="lvl in TERM_LEVELS"
									:key="lvl"
									type="button"
									class="rounded px-2 py-0.5 font-mono text-[10px] font-medium transition"
									:class="term_filter === lvl ? 'bg-slate-700 text-white' : 'text-slate-400 hover:bg-slate-800 hover:text-slate-200'"
									@click="term_filter = lvl"
								>
									{{ lvl }}
								</button>
							</div>
							<input
								v-model="term_search"
								type="text"
								placeholder="filter logs..."
								class="w-44 rounded border border-slate-700 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-slate-200 placeholder-slate-500 outline-none focus:border-cyan-500"
							/>
						</div>

						<!-- Terminal Output -->
						<div
							ref="term_el"
							class="h-[420px] overflow-y-auto p-3 font-mono text-[11px] leading-relaxed"
						>
							<div v-if="!filtered_terminal.length" class="py-12 text-center text-slate-500">
								$ waiting for axeane bridge logs...
							</div>
							<div
								v-for="(line, i) in filtered_terminal"
								:key="i"
								class="flex items-start gap-2 border-b border-slate-900/60 py-0.5 hover:bg-slate-900/50"
							>
								<span class="shrink-0 text-slate-500">{{ line.ts }}</span>
								<span class="w-11 shrink-0 font-semibold" :class="term_level_class(line.level)">
									{{ line.level }}
								</span>
								<span class="w-16 shrink-0 truncate text-slate-400">[{{ line.tag || "SYS" }}]</span>
								<span class="flex-1 break-all text-slate-200">{{ line.msg }}</span>
							</div>
						</div>

						<!-- Mini Progress Footer -->
						<div class="flex items-center justify-between border-t border-slate-800 bg-slate-900 px-3.5 py-1.5 font-mono text-[10px] text-slate-400">
							<span>{{ job_state?.current_company || "idle" }}<template v-if="job_state?.current_exercice"> · {{ job_state.current_exercice }}</template></span>
							<span>{{ filtered_terminal.length }} / {{ raw_terminal.length }} lines</span>
						</div>
					</div>

					<!-- TAB: RESULTS -->
					<div v-else class="space-y-4 rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<div v-if="!result_summary" class="p-6 text-center text-xs text-ink-gray-5">
							{{ __("Aucun résultat terminé pour cette session.") }}
						</div>
						<template v-else>
							<div class="flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 pb-3">
								<h2 class="text-sm font-semibold text-ink-gray-9">
									{{ __("Rapport de synchronisation") }}
									<span v-if="result_summary.is_agg" class="ml-1 font-normal text-ink-gray-5">
										({{ result_summary.companies_ok }}/{{ result_summary.companies_count }} OK)
									</span>
								</h2>
								<Badge :theme="result_summary.status_theme" :label="result_summary.status_label" />
							</div>

							<div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
								<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/50 p-3">
									<div class="text-[11px] uppercase text-ink-gray-5">{{ __("Comptes / Tiers") }}</div>
									<div class="mt-0.5 text-lg font-semibold text-ink-gray-9">
										{{ result_summary.totals.accounts_inserted || 0 }}
										<span class="text-xs font-normal text-ink-gray-5">
											· {{ (result_summary.totals.clients_created || 0) + (result_summary.totals.fournisseurs_created || 0) }}
										</span>
									</div>
								</div>
								<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/50 p-3">
									<div class="text-[11px] uppercase text-ink-gray-5">{{ __("Lignes GL") }}</div>
									<div class="mt-0.5 text-lg font-semibold text-ink-blue-7">{{ result_summary.total_gl_rows }}</div>
								</div>
								<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/50 p-3">
									<div class="text-[11px] uppercase text-ink-gray-5">{{ __("Pièces Fact.") }}</div>
									<div class="mt-0.5 text-lg font-semibold text-ink-gray-9">{{ result_summary.totals.pieces_created || 0 }}</div>
								</div>
								<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/50 p-3">
									<div class="text-[11px] uppercase text-ink-gray-5">{{ __("PDF Facturation") }}</div>
									<div class="mt-0.5 text-lg font-semibold text-ink-green-7">{{ result_summary.totals.pdfs_saved || 0 }}</div>
								</div>
							</div>

							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/40 p-3">
								<div class="mb-2 text-xs font-semibold text-ink-gray-8">{{ __("Accès rapide aux workspaces") }}</div>
								<div class="flex flex-wrap gap-2">
									<Button variant="outline" size="sm" :label="`Payable : ${result_summary.mat_ac}`" @click="frappe.set_route('payable')" />
									<Button variant="outline" size="sm" :label="`Receivable : ${result_summary.mat_vt}`" @click="frappe.set_route('receivable')" />
									<Button variant="outline" size="sm" :label="`Treasury : ${result_summary.mat_bq}`" @click="frappe.set_route('treasury-transaction')" />
									<Button variant="outline" size="sm" :label="__('Factures Achat')" @click="frappe.set_route('facture-achat-view')" />
									<Button variant="outline" size="sm" :label="__('Factures Vente')" @click="frappe.set_route('facture-vente-view')" />
								</div>
							</div>

							<div v-if="result_summary.is_agg && result_summary.company_results.length" class="overflow-x-auto rounded-md border border-surface-gray-2">
								<table class="w-full text-left text-xs">
									<thead>
										<tr class="border-b border-surface-gray-2 bg-surface-gray-1/70 text-[11px] uppercase text-ink-gray-5">
											<th class="px-3 py-2 font-medium">{{ __("Entreprise") }}</th>
											<th class="px-3 py-2 font-medium">{{ __("Statut") }}</th>
											<th class="px-3 py-2 text-right font-medium">{{ __("Comptes") }}</th>
											<th class="px-3 py-2 text-right font-medium">{{ __("GL") }}</th>
											<th class="px-3 py-2 text-right font-medium">{{ __("Pièces") }}</th>
											<th class="px-3 py-2 text-right font-medium">{{ __("PDF") }}</th>
										</tr>
									</thead>
									<tbody>
										<tr
											v-for="c in result_summary.company_results"
											:key="c.entreprise_id"
											class="border-b border-surface-gray-2/70 last:border-b-0"
										>
											<td class="px-3 py-2 font-medium text-ink-gray-9">{{ c.entreprise || c.entreprise_id }}</td>
											<td class="px-3 py-2">
												<Badge v-if="c.ok" size="sm" theme="green" label="OK" />
												<span v-else class="text-ink-red-7">{{ c.error || __("Échec") }}</span>
											</td>
											<td class="px-3 py-2 text-right font-mono text-ink-gray-7">{{ c.accounts_inserted || 0 }}</td>
											<td class="px-3 py-2 text-right font-mono text-ink-gray-7">{{ gl_count(c) }}</td>
											<td class="px-3 py-2 text-right font-mono text-ink-gray-7">{{ c.pieces_created || 0 }}</td>
											<td class="px-3 py-2 text-right font-mono text-ink-green-7">{{ c.pdfs_saved || 0 }}</td>
										</tr>
									</tbody>
								</table>
							</div>

							<details
								v-if="result_summary.warnings.length"
								class="rounded-md border border-surface-amber-3 bg-surface-amber-1 p-3 text-xs text-ink-amber-7"
							>
								<summary class="cursor-pointer font-semibold">
									{{ __("Avertissements") }} ({{ result_summary.warnings.length }})
								</summary>
								<ul class="mt-2 list-disc space-y-0.5 pl-4">
									<li v-for="(w, i) in result_summary.warnings" :key="i">{{ w }}</li>
								</ul>
							</details>
						</template>
					</div>
				</div>

				<!-- Right Configuration Rail -->
				<div class="space-y-4 lg:col-span-4">
					<!-- Auth Card -->
					<div class="space-y-3 rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="flex items-center justify-between border-b border-surface-gray-2 pb-2">
							<h3 class="text-xs font-semibold uppercase tracking-wide text-ink-gray-7">{{ __("Connexion JWT") }}</h3>
							<span v-if="token_info?.valid" class="text-[11px] text-ink-green-7">{{ token_info.expires_in }}</span>
						</div>
						<FormControl v-model="base_url" type="text" :label="__('API Axeane')" placeholder="https://axeaneapi.ch/service" />
						<FormControl
							v-model="jwt_token"
							type="textarea"
							:rows="2"
							:label="__('Token JWT')"
							:placeholder="__('Auto-détecté depuis le bridge local...')"
						/>
						<div v-if="token_info?.user" class="truncate text-[11px] text-ink-gray-5">
							{{ __("Compte") }} : <strong class="text-ink-gray-7">{{ token_info.user }}</strong>
						</div>
					</div>

					<!-- Scope & PDF Options -->
					<div class="space-y-3 rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<h3 class="border-b border-surface-gray-2 pb-2 text-xs font-semibold uppercase tracking-wide text-ink-gray-7">
							{{ __("Périmètre & PDF Facturation") }}
						</h3>
						<div class="space-y-1.5">
							<label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-9">
								<input v-model="options.include_pdfs" type="checkbox" :true-value="1" :false-value="0" />
								<span>{{ __("Enregistrer les PDF dans Facturation") }}</span>
							</label>
							<p class="pl-5 text-[11px] text-ink-gray-5">
								{{ __("Stockés dans Home/Facturation (les PDF déjà présents ne sont pas retéléchargés).") }}
							</p>
							<label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-9">
								<input v-model="options.dry_run" type="checkbox" :true-value="1" :false-value="0" />
								<span>{{ __("Mode Simulation (Dry Run)") }}</span>
							</label>
						</div>

						<details class="border-t border-surface-gray-2 pt-2.5" :open="!import_all">
							<summary class="cursor-pointer text-xs font-medium text-ink-gray-7">
								{{ __("Filtres détaillés") }}
								<span v-if="import_all" class="text-[11px] text-ink-gray-5">({{ __("tout actif") }})</span>
							</summary>
							<div class="mt-2 space-y-1.5">
								<label
									v-for="item in SCOPE_ITEMS"
									:key="item.key"
									class="flex cursor-pointer items-center gap-2 text-xs text-ink-gray-8"
									:class="import_all ? 'opacity-50' : ''"
								>
									<input
										v-model="options[item.key]"
										type="checkbox"
										:true-value="1"
										:false-value="0"
										:disabled="import_all"
									/>
									<span>{{ __(item.label) }}</span>
								</label>
							</div>
						</details>
					</div>

					<!-- Security Guarantee Card -->
					<div class="space-y-2 rounded-lg border border-surface-green-3 bg-surface-green-1/60 p-4 text-xs text-ink-green-7">
						<div class="font-semibold">{{ __("Protection Lecture Seule Axeane") }}</div>
						<p class="leading-relaxed text-ink-gray-7">
							{{ __("Une liste blanche stricte bloque toute requête d'écriture, validation, clôture ou suppression vers Axeane avant l'envoi réseau. Seule la base ERPNext est écrite.") }}
						</p>
					</div>

					<!-- Extension Onboarding -->
					<details class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<summary class="cursor-pointer text-xs font-semibold uppercase tracking-wide text-ink-gray-7">
							{{ __("Extension navigateur Kompta") }}
						</summary>
						<ol v-if="onboarding?.steps?.length" class="mt-2.5 list-decimal space-y-1 pl-4 text-xs leading-relaxed text-ink-gray-7">
							<li v-for="(s, idx) in onboarding.steps" :key="idx">{{ s }}</li>
						</ol>
					</details>
				</div>
			</div>
		</div>
	</div>
</template>

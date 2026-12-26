<script setup>
import { computed, onBeforeUnmount, onErrorCaptured, onMounted, ref } from "vue";
import { Badge, Button, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;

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
	{ key: "import_master_data", label: "1. Master Data (Entreprise & légal)" },
	{ key: "import_exercices", label: "2. Exercices Comptables" },
	{ key: "import_chart_of_accounts", label: "3. Plan Comptable" },
	{ key: "create_clients_suppliers", label: "4. Clients (411xxx) & Fournisseurs (401xxx)" },
	{ key: "import_journals", label: "5. Journaux Comptables" },
	{ key: "import_tax_models", label: "5b. Modèles de Taxe (taux_taxe)" },
	{ key: "import_banques", label: "5c. Banques (532xxx + journaux BQ)" },
	{ key: "import_journal_models", label: "5d. Modèles d'écriture (Journal Model)" },
	{ key: "import_dm_declarations", label: "5e. Déclarations Mensuelles (DM)" },
	{ key: "import_transactions", label: "6. Transactions (Grand Livre)" },
	{ key: "replace_existing_ledger", label: "Remplacer l'import précédent" },
];

// ── Job & results state ─────────────────────────────────────────────────────
const importing = ref(false);
const job_state = ref(null);
const import_result = ref(null);
let poll_timer = null;

// ── Derived metrics ─────────────────────────────────────────────────────────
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
		const created = item.materialized?.created || {};
		mat_ac += created["Payable Transaction"] || 0;
		mat_vt += created["Receivable Transaction"] || 0;
		mat_bq += created["Treasury Transaction"] || 0;
	}

	return {
		is_dry,
		is_agg,
		totals,
		company_results,
		has_failures,
		mat_vt,
		mat_ac,
		mat_bq,
		total_gl_rows,
		title_suffix: is_agg
			? `${res.companies_count || company_results.length} entreprise(s) · ${res.companies_ok || 0} OK · ${res.companies_failed || 0} échec(s)`
			: `Entreprise ${res.entreprise || ""}`,
		badge_theme: has_failures ? "red" : is_dry ? "amber" : "green",
		badge_label: has_failures ? __("PARTIEL") : is_dry ? __("SIMULATION") : __("SUCCÈS"),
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
				} else if (state.status === "error" || state.status === "unknown") {
					stop_polling();
					importing.value = false;
				}
			})
			.catch(() => {});
	};
	poll();
	poll_timer = setInterval(poll, 1500);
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
				message: __("Veuillez sélectionner une entreprise à importer, ou cocher « Importer toutes les entreprises du JWT »."),
				indicator: "orange",
			});
			return;
		}
		entreprise_id = selected_company_id.value;
		ex_ids = selected_exercices.value[entreprise_id] || [];
		if (!ex_ids.length && options.value.import_transactions) {
			frappe.msgprint({
				title: __("Exercice requis"),
				message: __("Veuillez cocher au moins un exercice pour importer les transactions."),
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
	importing.value = true;
	job_state.value = { status: "queued", pct: 2, message: __("Démarrage de la tâche d'importation...") };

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
			}
		})
		.catch((err) => {
			importing.value = false;
			job_state.value = {
				status: "error",
				pct: 100,
				message: __("Erreur lors du lancement de l'importation."),
				error: err?.message || "",
			};
		});
}

onMounted(() => {
	emit("title", __("Pont Axeane Kompta → ERPNext"));
	load_onboarding();
	inspect_token();
});

onBeforeUnmount(stop_polling);
</script>

<template>
	<div class="h-full overflow-y-auto bg-surface-gray-1/50 p-6">
		<div v-if="render_error" class="rounded-lg border border-surface-red-3 bg-surface-red-1 p-4 text-sm text-ink-red-7">
			{{ render_error }}
		</div>

		<div v-else class="mx-auto max-w-6xl space-y-5">
			<!-- Header -->
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div>
					<h1 class="text-xl font-semibold text-ink-gray-9">
						{{ __("Pont Axeane Kompta → ERPNext") }}
					</h1>
					<p class="text-xs text-ink-gray-5">
						{{ __("Lecture seule depuis Axeane : entreprises, exercices, plan comptable, tiers, taxes, banques, DM et Grand Livre.") }}
					</p>
				</div>
				<div class="flex flex-wrap items-center gap-2">
					<Button
						variant="outline"
						icon-left="search"
						:loading="inspecting"
						:label="__('1. Analyser le JWT')"
						@click="inspect_token"
					/>
					<Button
						variant="solid"
						icon-left="download"
						:loading="importing"
						:disabled="importing"
						:label="import_all ? __('2. Importer TOUT') : __('2. Importer la sélection')"
						@click="run_import"
					/>
				</div>
			</div>

			<!-- KPI cards -->
			<div class="grid grid-cols-2 gap-3 md:grid-cols-4">
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Statut du jeton") }}</div>
					<div class="mt-1.5 flex items-center gap-2">
						<Badge :theme="token_badge.theme" :label="token_badge.label" />
						<span v-if="token_info?.valid" class="truncate text-xs text-ink-gray-6">{{ token_info.expires_in }}</span>
					</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Entreprises JWT") }}</div>
					<div class="mt-1 text-2xl font-semibold text-ink-gray-9">{{ companies.length }}</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Exercices détectés") }}</div>
					<div class="mt-1 text-2xl font-semibold text-ink-blue-7">{{ total_exercices }}</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Mode d'import") }}</div>
					<div class="mt-1.5 flex items-center gap-2">
						<Badge :theme="import_all ? 'blue' : 'gray'" :label="import_all ? __('Complet') : __('Ciblé')" />
						<Badge v-if="options.dry_run" theme="amber" :label="__('Dry Run')" />
					</div>
				</div>
			</div>

			<!-- Main 2-column workspace -->
			<div class="grid grid-cols-1 gap-5 lg:grid-cols-3">
				<!-- Left column -->
				<div class="space-y-5 lg:col-span-2">
					<!-- Progress card -->
					<div
						v-if="job_state && (importing || job_state.status === 'error' || job_state.status === 'unknown')"
						class="rounded-lg border bg-surface-white p-5 shadow-xs"
						:class="job_state.status === 'error' || job_state.status === 'unknown' ? 'border-surface-red-3' : 'border-surface-blue-3'"
					>
						<div class="mb-2 flex items-center justify-between gap-2">
							<div
								class="text-sm font-semibold"
								:class="job_state.status === 'error' || job_state.status === 'unknown' ? 'text-ink-red-7' : 'text-ink-blue-7'"
							>
								{{
									job_state.status === "error" || job_state.status === "unknown"
										? __("Échec de l'importation")
										: __("Importation en cours (arrière-plan)...")
								}}
							</div>
							<span class="font-mono text-xs font-semibold text-ink-gray-7">{{ job_state.pct || 0 }}%</span>
						</div>
						<div class="mb-2 h-2 overflow-hidden rounded-full bg-surface-gray-2">
							<div
								class="h-full rounded-full transition-all duration-300"
								:class="[
									job_state.status === 'error' || job_state.status === 'unknown' ? 'bg-red-500' : 'bg-blue-600',
									importing && job_state.status !== 'error' && job_state.status !== 'unknown' ? 'animate-pulse' : '',
								]"
								:style="{
									width: `${Math.max(0, Math.min(100, Number(job_state.pct || 0)))}%`,
									minWidth: Number(job_state.pct || 0) > 0 ? '8px' : '0px',
									backgroundColor: job_state.status === 'error' || job_state.status === 'unknown' ? '#dc2626' : '#2563eb',
								}"
							/>
						</div>
						<div class="text-xs text-ink-gray-6">{{ job_state.message }}</div>
						<pre
							v-if="job_state.error"
							class="mt-3 max-h-48 overflow-auto whitespace-pre-wrap rounded-md border border-surface-red-3 bg-surface-red-1 p-3 font-mono text-[11px] text-ink-red-7"
						>{{ job_state.error }}</pre>
					</div>

					<!-- Results report card -->
					<div
						v-if="result_summary"
						class="space-y-4 rounded-lg border bg-surface-white p-5 shadow-xs"
						:class="result_summary.has_failures ? 'border-surface-red-3' : result_summary.is_dry ? 'border-surface-amber-3' : 'border-surface-green-3'"
					>
						<div class="flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 pb-3">
							<h2 class="text-base font-semibold text-ink-gray-9">
								{{ result_summary.is_dry ? __("Rapport de Simulation (Dry Run)") : __("Importation Terminée") }}
								— <span class="font-normal text-ink-gray-6">{{ result_summary.title_suffix }}</span>
							</h2>
							<Badge :theme="result_summary.badge_theme" :label="result_summary.badge_label" />
						</div>

						<div class="grid grid-cols-2 gap-3 sm:grid-cols-3">
							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-3">
								<div class="text-[11px] font-medium uppercase text-ink-gray-5">{{ __("Plan Comptable") }}</div>
								<div class="mt-0.5 text-lg font-semibold text-ink-gray-9">
									{{ result_summary.totals.accounts_inserted || 0 }}
									<span class="text-xs font-normal text-ink-gray-5">{{ __("comptes") }}</span>
								</div>
							</div>
							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-3">
								<div class="text-[11px] font-medium uppercase text-ink-gray-5">{{ __("Clients (411xxx)") }}</div>
								<div class="mt-0.5 text-lg font-semibold text-ink-gray-9">
									{{ result_summary.totals.clients_created || 0 }}
									<span class="text-xs font-normal text-ink-gray-5">{{ __("créés") }}</span>
								</div>
							</div>
							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-3">
								<div class="text-[11px] font-medium uppercase text-ink-gray-5">{{ __("Fournisseurs (401xxx)") }}</div>
								<div class="mt-0.5 text-lg font-semibold text-ink-gray-9">
									{{ result_summary.totals.fournisseurs_created || 0 }}
									<span class="text-xs font-normal text-ink-gray-5">{{ __("créés") }}</span>
								</div>
							</div>
							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-3">
								<div class="text-[11px] font-medium uppercase text-ink-gray-5">{{ __("Modèles de Taxe") }}</div>
								<a
									class="mt-0.5 block text-lg font-semibold text-ink-gray-9 hover:text-ink-blue-6"
									href="/app/modele-taxe-view"
									@click.prevent="frappe.set_route('modele-taxe-view')"
								>
									{{ result_summary.totals.tax_models_created || 0 }}
									<span class="text-xs font-normal text-ink-gray-5">· {{ result_summary.totals.tax_models_updated || 0 }} màj</span>
								</a>
							</div>
							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-3">
								<div class="text-[11px] font-medium uppercase text-ink-gray-5">{{ __("Banques & Modèles") }}</div>
								<a
									class="mt-0.5 block text-lg font-semibold text-ink-gray-9 hover:text-ink-blue-6"
									href="/app/banque-view"
									@click.prevent="frappe.set_route('banque-view')"
								>
									{{ result_summary.totals.banques_created || 0 }} BQ
									<span class="text-xs font-normal text-ink-gray-5">· {{ result_summary.totals.journal_models_created || 0 }} Mod</span>
								</a>
							</div>
							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-3">
								<div class="text-[11px] font-medium uppercase text-ink-gray-5">{{ __("Journaux & Exercices") }}</div>
								<div class="mt-0.5 text-lg font-semibold text-ink-gray-9">
									{{ result_summary.totals.journals_created || 0 }} Jrn
									<span class="text-xs font-normal text-ink-gray-5">· {{ result_summary.totals.exercices || 0 }} Ex</span>
								</div>
							</div>
						</div>

						<div class="text-[11px] text-ink-gray-5">
							API Axeane :
							<code class="rounded bg-surface-gray-2 px-1 py-0.5">taux_taxe ({{ result_summary.totals.tax_rates_api_count || 0 }})</code> ·
							<code class="rounded bg-surface-gray-2 px-1 py-0.5">tier_novia ({{ result_summary.totals.tiers_novia_count || 0 }})</code> ·
							<code class="rounded bg-surface-gray-2 px-1 py-0.5">listTierComptable ({{ result_summary.totals.tiers_comptable_count || 0 }})</code> ·
							DM ({{ result_summary.totals.dm_calculs_count || 0 }} → {{ result_summary.totals.dm_declarations_created || 0 }}) ·
							Brouillons ({{ result_summary.totals.drafts_count || 0 }})
						</div>

						<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-3">
							<div class="mb-2 text-xs font-semibold text-ink-gray-8">
								{{ __("Transactions affectées ({0} lignes GL)", [result_summary.total_gl_rows]) }}
							</div>
							<div class="flex flex-wrap gap-2">
								<Button variant="outline" size="sm" :label="`Payable : ${result_summary.mat_ac}`" @click="frappe.set_route('payable')" />
								<Button variant="outline" size="sm" :label="`Receivable : ${result_summary.mat_vt}`" @click="frappe.set_route('receivable')" />
								<Button variant="outline" size="sm" :label="`Treasury : ${result_summary.mat_bq}`" @click="frappe.set_route('treasury-transaction')" />
							</div>
						</div>

						<div v-if="result_summary.is_agg && result_summary.company_results.length" class="overflow-x-auto rounded-md border border-surface-gray-2">
							<table class="w-full text-left text-xs">
								<thead>
									<tr class="border-b border-surface-gray-2 bg-surface-gray-1/70 text-[11px] uppercase text-ink-gray-5">
										<th class="px-3 py-2 font-medium">{{ __("Entreprise ID") }}</th>
										<th class="px-3 py-2 font-medium">{{ __("Statut") }}</th>
										<th class="px-3 py-2 text-right font-medium">{{ __("Comptes") }}</th>
										<th class="px-3 py-2 text-right font-medium">{{ __("Pièces") }}</th>
										<th class="px-3 py-2 text-right font-medium">{{ __("Lignes GL") }}</th>
									</tr>
								</thead>
								<tbody>
									<tr
										v-for="c in result_summary.company_results"
										:key="c.entreprise_id"
										class="border-b border-surface-gray-2/70 last:border-b-0"
									>
										<td class="px-3 py-2 font-mono font-semibold text-ink-gray-9">{{ c.entreprise_id }}</td>
										<td class="px-3 py-2">
											<Badge v-if="c.ok" size="sm" theme="green" label="OK" />
											<span v-else class="text-ink-red-7">{{ c.error || __("Échec") }}</span>
										</td>
										<td class="px-3 py-2 text-right font-mono text-ink-gray-7">{{ c.accounts_inserted || 0 }}</td>
										<td class="px-3 py-2 text-right font-mono text-ink-gray-7">{{ c.pieces_created || 0 }}</td>
										<td class="px-3 py-2 text-right font-mono text-ink-gray-7">{{ gl_count(c) }}</td>
									</tr>
								</tbody>
							</table>
						</div>

						<div
							v-if="result_summary.warnings.length"
							class="rounded-md border border-surface-amber-3 bg-surface-amber-1 p-3 text-xs text-ink-amber-7"
						>
							<div class="mb-1 font-semibold">{{ __("Avertissements") }} ({{ result_summary.warnings.length }})</div>
							<ul class="list-disc space-y-0.5 pl-4">
								<li v-for="(w, i) in result_summary.warnings" :key="i">{{ w }}</li>
							</ul>
						</div>
					</div>

					<!-- JWT Authentication card -->
					<div class="space-y-4 rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<div class="flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 pb-3">
							<h2 class="text-base font-semibold text-ink-gray-9">{{ __("Jeton d'authentification Axeane (JWT)") }}</h2>
							<Badge :theme="token_badge.theme" :label="token_badge.label" />
						</div>

						<div class="space-y-3">
							<FormControl
								v-model="base_url"
								type="text"
								:label="__('URL de l\'API Axeane')"
								placeholder="https://axeaneapi.ch/service"
							/>
							<FormControl
								v-model="jwt_token"
								type="textarea"
								:rows="3"
								:label="__('Token JWT Axeane')"
								:placeholder="__('Auto-détecté depuis le bridge local ou collez votre JWT ici...')"
							/>
						</div>

						<div
							v-if="token_info"
							class="rounded-md border px-3.5 py-2.5 text-xs"
							:class="
								token_info.has_token && token_info.valid
									? 'border-surface-green-3 bg-surface-green-1 text-ink-green-7'
									: 'border-surface-red-3 bg-surface-red-1 text-ink-red-7'
							"
						>
							<template v-if="token_info.has_token">
								<div class="font-semibold">{{ __("Jeton Axeane") }} : {{ token_info.expires_in }}</div>
								<div class="mt-0.5 text-ink-gray-6">
									{{ __("Utilisateur") }} : <strong>{{ token_info.user || __("Inconnu") }}</strong>
									(Acteur ID : {{ token_info.acteur_id || "N/A" }}) · {{ __("Rôles") }} : {{ token_info.roles?.length || 0 }}
								</div>
							</template>
							<div v-else>
								{{ token_info.message || __("Aucun jeton JWT détecté. Collez votre token.") }}
							</div>
						</div>
					</div>

					<!-- Discovered companies & exercices card -->
					<div class="space-y-4 rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<div class="flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 pb-3">
							<h2 class="text-base font-semibold text-ink-gray-9">
								{{ __("Entreprises & Exercices détectés") }}
								<span class="ml-1 text-sm font-normal text-ink-gray-5">({{ companies.length }})</span>
							</h2>
							<label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-8">
								<input v-model="import_all" type="checkbox" />
								{{ __("Importer TOUT (toutes entreprises & exercices)") }}
							</label>
						</div>

						<div
							v-if="!companies.length"
							class="rounded-md border border-dashed border-surface-gray-3 bg-surface-gray-1/50 p-6 text-center text-xs text-ink-gray-5"
						>
							{{ __("Aucune entreprise découverte avec ce token. Vérifiez la validité du JWT puis cliquez « Analyser le JWT ».") }}
						</div>

						<div v-else class="space-y-2.5">
							<div
								v-for="c in companies"
								:key="c.entreprise_id"
								class="rounded-md border border-surface-gray-2 bg-surface-gray-1/40 p-3.5 transition hover:border-surface-gray-3"
								:class="!import_all && selected_company_id === c.entreprise_id ? 'border-surface-blue-4 bg-surface-blue-1/20' : ''"
							>
								<div class="flex flex-wrap items-center justify-between gap-2">
									<label class="flex cursor-pointer items-center gap-2">
										<input
											v-if="!import_all"
											v-model="selected_company_id"
											type="radio"
											name="selected_axeane_company"
											:value="c.entreprise_id"
										/>
										<span class="font-mono text-xs font-semibold text-ink-gray-6">[{{ c.code }}]</span>
										<span class="text-sm font-semibold text-ink-gray-9">{{ c.raison_sociale || c.code }}</span>
									</label>
									<span class="font-mono text-[11px] text-ink-gray-5">
										ID: {{ c.entreprise_id }}<template v-if="c.mat_fiscal"> · MF: {{ c.mat_fiscal }}</template>
									</span>
								</div>

								<div class="mt-2.5 flex flex-wrap items-center gap-2">
									<label
										v-for="ex in c.exercices || []"
										:key="ex.exercice_id"
										class="inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs"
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
										<span class="font-semibold">{{ ex.annee || ex.libelle }}</span>
										<span class="text-[10px] opacity-80">({{ !ex.closed ? __("Ouvert") : __("Clôturé") }})</span>
									</label>
									<span v-if="!c.exercices?.length" class="text-xs text-ink-gray-5">{{ __("Aucun exercice configuré") }}</span>
									<Button
										v-if="!import_all && (c.exercices || []).length > 1"
										variant="subtle"
										size="sm"
										:label="__('Tout cocher / décocher')"
										@click="toggle_all_ex(c)"
									/>
								</div>
							</div>
						</div>
					</div>
				</div>

				<!-- Right column -->
				<div class="space-y-5">
					<!-- Scope options card -->
					<div class="space-y-3 rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<h3 class="border-b border-surface-gray-2 pb-2 text-sm font-semibold text-ink-gray-9">
							{{ __("Périmètre d'importation") }}
						</h3>
						<p v-if="import_all" class="text-[11px] text-ink-gray-5">
							{{ __("En mode « Importer TOUT », les options 1 à 6 sont forcées actives. Seuls les PDF et le Dry Run restent réglables.") }}
						</p>
						<div class="space-y-2">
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

						<div class="space-y-2 border-t border-surface-gray-2 pt-3">
							<label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-9">
								<input v-model="options.include_pdfs" type="checkbox" :true-value="1" :false-value="0" />
								<span>{{ __("Télécharger les pièces justificatives (PDF)") }}</span>
							</label>
							<p class="pl-5 text-[11px] text-ink-gray-5">
								{{ __("Décocher pour importer beaucoup plus rapidement les écritures comptables.") }}
							</p>
							<label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-9">
								<input v-model="options.dry_run" type="checkbox" :true-value="1" :false-value="0" />
								<span>{{ __("Mode Simulation (Dry Run)") }}</span>
							</label>
						</div>
					</div>

					<!-- Extension onboarding card -->
					<details open class="rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<summary class="cursor-pointer text-sm font-semibold text-ink-gray-9">
							{{ __("Extension navigateur Kompta") }}
						</summary>
						<div class="mt-3 space-y-2 border-t border-surface-gray-2 pt-3 text-xs text-ink-gray-7">
							<ol v-if="onboarding?.steps?.length" class="list-decimal space-y-1 pl-4 leading-relaxed">
								<li v-for="(s, idx) in onboarding.steps" :key="idx">{{ s }}</li>
							</ol>
							<p v-else class="text-ink-gray-5">{{ __("Chargement des instructions...") }}</p>
							<div v-if="onboarding" class="space-y-1 pt-2 text-[11px] text-ink-gray-5">
								<div class="break-all">
									{{ __("Dossier") }} : <code class="rounded bg-surface-gray-2 px-1 py-0.5 text-ink-gray-8">{{ onboarding.extension_dir_windows || onboarding.extension_dir_wsl }}</code>
								</div>
								<div>
									Chrome : <code class="rounded bg-surface-gray-2 px-1 py-0.5 text-ink-gray-8">{{ onboarding.chrome_extensions_url }}</code>
								</div>
								<div>
									Edge : <code class="rounded bg-surface-gray-2 px-1 py-0.5 text-ink-gray-8">{{ onboarding.edge_extensions_url }}</code>
								</div>
								<div>
									Bridge : <code class="rounded bg-surface-gray-2 px-1 py-0.5 text-ink-gray-8">{{ onboarding.bridge_url }}</code>
								</div>
							</div>
						</div>
					</details>

					<!-- Routing rules card -->
					<details class="rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
						<summary class="cursor-pointer text-sm font-semibold text-ink-gray-9">
							{{ __("Règles d'affectation automatique") }}
						</summary>
						<ul class="mt-3 list-disc space-y-1.5 border-t border-surface-gray-2 pl-4 pt-3 text-xs leading-relaxed text-ink-gray-7">
							<li><strong>401*</strong> → <code>Payable Transaction</code> (Journal AC)</li>
							<li><strong>411*</strong> → <code>Receivable Transaction</code> (Journal VT)</li>
							<li><strong>5* / OD</strong> → <code>Treasury Transaction</code> (Journaux BQ / OD)</li>
							<li><strong>Tiers Axeane</strong> → Crée/enrichit <code>Client</code> &amp; <code>Fournisseur</code> (<code>tier_novia</code> &amp; <code>listTierComptable</code>)</li>
							<li><strong>Taxes nommées</strong> → Crée/màj <code>Modele Taxe</code> (TVA, RS, Timbre, FODEC, TCL)</li>
							<li><strong>532xxx &amp; modèles</strong> → Crée <code>Banque</code> (BQ) et <code>Journal Model</code></li>
						</ul>
					</details>
				</div>
			</div>
		</div>
	</div>
</template>

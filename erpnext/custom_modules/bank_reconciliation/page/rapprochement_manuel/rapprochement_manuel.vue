<!-- Rapprochement Manuel — Frappe UI Vue 3 island page.
     Keeps 100% of rapprochement_api.py logic (Ecriture Comptable ledger,
     context-scoped Banque journals, Mensuelle/Annuelle/Date a date period
     resolution, rapprochement_manuel + date_rapprochement writes, and
     Solde Initial Banque upsert) with the redesigned card/KPI/sticky-bar UI,
     native Frappe Desk header buttons, and Espresso light/dark theme. -->
<script setup>
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";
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

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.bank_reconciliation.rapprochement_api.";
const MONTHS = [
	"Janvier", "Fevrier", "Mars", "Avril", "Mai", "Juin",
	"Juillet", "Aout", "Septembre", "Octobre", "Novembre", "Decembre",
];
const PERIODS = ["Mensuelle", "Annuelle", "Date a date"];

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── Layout ───────────────────────────────────────────────────────────────────
const island_ref = ref(null);
const island_height = ref("");
const filters_open = ref(true);

function update_island_height() {
	const el = island_ref.value;
	if (!el) return;
	const top = el.getBoundingClientRect().top;
	const avail = Math.max(520, Math.floor(window.innerHeight - top - 4));
	island_height.value = `${avail}px`;
}

// ── Filters & State ──────────────────────────────────────────────────────────
const filters = reactive({
	account: "",
	journal: "",
	period_type: "Mensuelle",
	month: MONTHS[new Date().getMonth()],
	from_date: "",
	to_date: "",
	type_ecriture: "Toutes",
	tresorerie: "",
	date_rapprochement: "",
});
const search_q = ref("");
const options = reactive({ accounts: [], journals: [], tresoreries: [] });
const rows = ref([]);
const totals = reactive({ total_debit: 0, total_credit: 0, solde: 0 });
const loading = ref(false);
const selected = ref(new Set());

const context_obj = () => window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
const has_context = computed(() => {
	const ctx = context_obj() || {};
	return Boolean(ctx.entreprise && ctx.exercice);
});
const context_headline = computed(() => {
	const ctx = context_obj() || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
});

function fmt(value) {
	const v = Math.round(flt(value) * 1000) / 1000;
	const [i, d] = Math.abs(v).toFixed(3).split(".");
	const grouped = i.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
	return `${v < -0.0004 ? "−" : ""}${grouped},${d}`;
}

function fmt_date(value) {
	if (!value) return "";
	const str = String(value).slice(0, 10);
	const parts = str.split("-");
	if (parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`;
	return str;
}

// ── Derived / Filtered Rows ──────────────────────────────────────────────────
const visible_rows = computed(() => {
	const q = search_q.value.trim().toLowerCase();
	if (!q) return rows.value;
	return rows.value.filter((r) =>
		[r.mvt, r.ref_doc, r.libelle, r.journal, r.account, r.tresorerie, r.date_rapprochement]
			.filter(Boolean)
			.join(" ")
			.toLowerCase()
			.includes(q)
	);
});

const kpis = computed(() => {
	const total = rows.value.length;
	const matched = rows.value.filter((r) => Boolean(r.rapprochement_manuel && r.date_rapprochement)).length;
	const pending = total - matched;
	const pct = total ? Math.round((matched / total) * 100) : 0;
	return { total, matched, pending, pct };
});

// ── Selection ────────────────────────────────────────────────────────────────
const all_selected = computed(
	() => visible_rows.value.length > 0 && visible_rows.value.every((r) => selected.value.has(r.name))
);

function toggle_row(name) {
	const next = new Set(selected.value);
	if (next.has(name)) next.delete(name);
	else next.add(name);
	selected.value = next;
}

function toggle_all(event) {
	selected.value = event.target.checked ? new Set(visible_rows.value.map((r) => r.name)) : new Set();
}

const selection_sums = computed(() => {
	let debit = 0;
	let credit = 0;
	let count = 0;
	let matched_count = 0;
	let open_count = 0;
	rows.value.forEach((row) => {
		if (!selected.value.has(row.name)) return;
		count += 1;
		debit += flt(row.debit);
		credit += flt(row.credit);
		if (row.rapprochement_manuel && row.date_rapprochement) matched_count += 1;
		else open_count += 1;
	});
	return { count, matched_count, open_count, debit, credit, ecart: debit - credit };
});

// ── Read ─────────────────────────────────────────────────────────────────────
async function load() {
	if (!has_context.value) return;
	loading.value = true;
	try {
		const result = (await frappe.xcall(API + "lignes", { filters: { ...filters } })) || {};
		rows.value = result.rows || [];
		Object.assign(totals, { total_debit: 0, total_credit: 0, solde: 0 }, result.totals || {});
		Object.assign(options, result.options || {});
		selected.value = new Set();
	} catch (err) {
		render_error.value = err?.message || String(err);
	} finally {
		loading.value = false;
		nextTick(update_island_height);
	}
}

function set_type_tab(val) {
	filters.type_ecriture = val;
	load();
}

function reset_filters() {
	filters.account = "";
	filters.journal = "";
	filters.period_type = "Mensuelle";
	filters.month = MONTHS[new Date().getMonth()];
	filters.from_date = "";
	filters.to_date = "";
	filters.type_ecriture = "Toutes";
	filters.tresorerie = "";
	filters.date_rapprochement = "";
	search_q.value = "";
	load();
}

// ── Writes ───────────────────────────────────────────────────────────────────
function selected_names(overrideNames = null) {
	const names = overrideNames || rows.value.filter((r) => selected.value.has(r.name)).map((r) => r.name);
	if (!names.length) {
		frappe.msgprint({ message: __("Aucune ligne sélectionnée."), indicator: "orange" });
		return null;
	}
	return names;
}

function rapprocher(overrideNames = null) {
	const names = selected_names(overrideNames);
	if (!names) return;
	frappe.prompt(
		{
			fieldname: "date_rapprochement",
			fieldtype: "Date",
			label: __("Date de rapprochement"),
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		(values) => {
			frappe.xcall(API + "rapprocher", {
				ecriture_names: names,
				date_rapprochement: values.date_rapprochement,
			}).then((result) => {
				frappe.show_alert({
					message: __("Rapproché : {0} ligne(s) au {1}.", [result.rapprochees, fmt_date(result.date_rapprochement)]),
					indicator: "green",
				});
				load();
			});
		},
		__("Rapprocher ({0} ligne(s))", [names.length]),
		__("Valider")
	);
}

function de_rapprocher(overrideNames = null) {
	const names = selected_names(overrideNames);
	if (!names) return;
	frappe.confirm(__("Annuler le rapprochement de {0} ligne(s) ?", [names.length]), () => {
		frappe.xcall(API + "de_rapprocher", { ecriture_names: names }).then((result) => {
			frappe.show_alert({
				message: __("Rapprochement annulé : {0} ligne(s).", [result.annulees]),
				indicator: "blue",
			});
			load();
		});
	});
}

function set_solde_initial() {
	if (!filters.account) {
		frappe.set_route("solde_initial_banque");
		return;
	}
	frappe.prompt(
		[
			{
				fieldname: "solde_initial",
				fieldtype: "Currency",
				label: __("Solde initial"),
				reqd: 1,
				precision: 3,
			},
			{
				fieldname: "mois",
				fieldtype: "Select",
				label: __("Mois"),
				options: MONTHS.join("\n"),
				default: filters.month || MONTHS[0],
				reqd: 1,
			},
			{
				fieldname: "sens",
				fieldtype: "Select",
				label: __("Sens (relevé banque)"),
				options: "Debit\nCredit",
				default: "Debit",
				reqd: 1,
				description: __("Debit = solde créditeur banque (argent disponible)."),
			},
		],
		(values) => {
			frappe.xcall(API + "set_solde_initial", {
				account: filters.account,
				solde_initial: values.solde_initial,
				mois: values.mois,
				sens: values.sens,
			}).then((result) => {
				frappe.show_alert({
					message: __("Solde initial enregistré ({0}).", [result.name]),
					indicator: "green",
				});
			});
		},
		__("Solde initial banque"),
		__("Enregistrer")
	);
}

function open_entry(row) {
	if (!row?.source_entry_doctype || !row?.source_entry) return;
	const dt_slug = {
		"Payable Transaction": "payable",
		"Receivable Transaction": "receivable",
		"Treasury Transaction": "treasury",
		"Declaration Transaction": "declaration",
	}[row.source_entry_doctype];
	if (dt_slug) {
		frappe.set_route(dt_slug, "inspect", row.source_entry);
	} else {
		frappe.set_route("Form", row.source_entry_doctype, row.source_entry);
	}
}

// ── Native Frappe Desk Page Header ──────────────────────────────────────────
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

	p.add_inner_button(__("Solde initial"), () => set_solde_initial());
	p.add_inner_button(filters_open.value ? __("Masquer filtres") : __("Filtres"), () => {
		filters_open.value = !filters_open.value;
		nextTick(update_island_height);
	});
	p.add_inner_button(__("Annuler rapprochement"), () => de_rapprocher());
	p.add_inner_button(__("Actualiser"), () => load());
	p.set_primary_action(__("Rapprocher"), () => rapprocher());
}

function update_title() {
	emit("title", [__("Rapprochement Manuel"), context_headline.value].filter(Boolean).join(" · "));
}

watch([has_context, filters_open], () => nextTick(sync_desk_buttons));

function on_context_changed() {
	update_title();
	sync_desk_buttons();
	load();
}

onMounted(() => {
	update_title();
	sync_desk_buttons();
	load();
	window.$(document).on("axeane-context-changed.rm-island", on_context_changed);
	window.$(document).on("page-change.rm-island", () => nextTick(sync_desk_buttons));
	window.addEventListener("resize", update_island_height);
	nextTick(update_island_height);
});

onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.rm-island");
	window.$(document).off("page-change.rm-island");
	window.removeEventListener("resize", update_island_height);
});
</script>

<template>
	<div
		ref="island_ref"
		class="rm-island"
		:class="{ 'is-dark': is_dark }"
		:style="island_height ? { height: island_height } : undefined"
	>
		<div v-if="render_error" class="rm-banner-err">{{ render_error }}</div>

		<div v-if="!has_context" class="rm-empty-context">
			<div class="rm-empty-title">{{ __("Aucun contexte comptable sélectionné") }}</div>
			<div class="rm-empty-sub">{{ __("Choisissez une entreprise et un exercice dans le contexte comptable.") }}</div>
		</div>

		<template v-else>
			<!-- KPI Strip -->
			<section class="rm-kpi-grid">
				<div class="rm-card rm-kpi-card">
					<div class="rm-kpi-lbl">{{ __("Total Débit") }}</div>
					<div class="rm-kpi-val rm-mono rm-val-debit">{{ fmt(totals.total_debit) }}</div>
					<div class="rm-kpi-sub">{{ __("TND · Période filtrée") }}</div>
				</div>
				<div class="rm-card rm-kpi-card">
					<div class="rm-kpi-lbl">{{ __("Total Crédit") }}</div>
					<div class="rm-kpi-val rm-mono rm-val-credit">{{ fmt(totals.total_credit) }}</div>
					<div class="rm-kpi-sub">{{ __("TND · Période filtrée") }}</div>
				</div>
				<div class="rm-card rm-kpi-card">
					<div class="rm-kpi-lbl">{{ __("Solde (Débit − Crédit)") }}</div>
					<div class="rm-kpi-val rm-mono">{{ fmt(totals.solde) }}</div>
					<div class="rm-kpi-sub">{{ __("Mouvements journaux Banque") }}</div>
				</div>
				<div class="rm-card rm-kpi-card">
					<div class="rm-kpi-head">
						<span class="rm-kpi-lbl">{{ __("Progression rapprochement") }}</span>
						<span class="rm-mono rm-kpi-pct">{{ kpis.pct }}%</span>
					</div>
					<div class="rm-kpi-val rm-mono">{{ kpis.matched }} / {{ kpis.total }}</div>
					<div class="rm-progress">
						<div class="rm-progress-fill" :style="{ width: kpis.pct + '%' }" />
					</div>
				</div>
			</section>

			<!-- Collapsible Filter Panel -->
			<section v-show="filters_open" class="rm-card rm-filters-card">
				<div class="rm-filters-grid">
					<div class="rm-field rm-field-wide">
						<label>{{ __("Compte de banque (532*)") }}</label>
						<select v-model="filters.account" class="rm-input" @change="load">
							<option value="">{{ __("Tous les comptes bancaires") }}</option>
							<option v-for="o in options.accounts" :key="o.value" :value="o.value">{{ o.label }}</option>
						</select>
					</div>

					<div class="rm-field">
						<label>{{ __("Journal") }}</label>
						<select v-model="filters.journal" class="rm-input" @change="load">
							<option value="">{{ __("Tous journaux") }}</option>
							<option v-for="o in options.journals" :key="o.value" :value="o.value">{{ o.label }}</option>
						</select>
					</div>

					<div class="rm-field">
						<label>{{ __("Période") }}</label>
						<select v-model="filters.period_type" class="rm-input" @change="load">
							<option v-for="p in PERIODS" :key="p" :value="p">{{ __(p) }}</option>
						</select>
					</div>

					<div v-if="filters.period_type === 'Mensuelle'" class="rm-field">
						<label>{{ __("Mois") }}</label>
						<select v-model="filters.month" class="rm-input" @change="load">
							<option v-for="m in MONTHS" :key="m" :value="m">{{ __(m) }}</option>
						</select>
					</div>

					<template v-if="filters.period_type === 'Date a date'">
						<div class="rm-field">
							<label>{{ __("Du") }}</label>
							<input v-model="filters.from_date" type="date" class="rm-input rm-mono" @change="load" />
						</div>
						<div class="rm-field">
							<label>{{ __("Au") }}</label>
							<input v-model="filters.to_date" type="date" class="rm-input rm-mono" @change="load" />
						</div>
					</template>

					<div class="rm-field">
						<label>{{ __("Pièce de trésorerie") }}</label>
						<select v-model="filters.tresorerie" class="rm-input" @change="load">
							<option value="">{{ __("Toutes") }}</option>
							<option v-for="o in options.tresoreries" :key="o.value" :value="o.value">{{ o.label }}</option>
						</select>
					</div>

					<div class="rm-field">
						<label>{{ __("Date rapprochement") }}</label>
						<input v-model="filters.date_rapprochement" type="date" class="rm-input rm-mono" @change="load" />
					</div>

					<div class="rm-field rm-field-actions">
						<button type="button" class="rm-btn-ghost" @click="reset_filters">{{ __("Réinitialiser") }}</button>
					</div>
				</div>
			</section>

			<!-- Main Table Card -->
			<section class="rm-card rm-table-card">
				<div class="rm-table-topbar">
					<div class="rm-topbar-left">
						<div class="rm-tabs">
							<button
								type="button"
								class="rm-tab"
								:class="{ active: filters.type_ecriture === 'Toutes' }"
								@click="set_type_tab('Toutes')"
							>
								{{ __("Toutes") }} <span class="rm-tab-count">{{ kpis.total }}</span>
							</button>
							<button
								type="button"
								class="rm-tab"
								:class="{ active: filters.type_ecriture === 'Non rapprochees' }"
								@click="set_type_tab('Non rapprochees')"
							>
								{{ __("À pointer") }} <span class="rm-tab-count">{{ kpis.pending }}</span>
							</button>
							<button
								type="button"
								class="rm-tab"
								:class="{ active: filters.type_ecriture === 'Rapprochees' }"
								@click="set_type_tab('Rapprochees')"
							>
								{{ __("Rapprochées") }} <span class="rm-tab-count">{{ kpis.matched }}</span>
							</button>
						</div>
					</div>
					<div class="rm-topbar-right">
						<input
							v-model="search_q"
							type="text"
							class="rm-input rm-input-sm rm-search"
							:placeholder="__('Filtrer MVT, libellé, pièce, compte…')"
						/>
					</div>
				</div>

				<div class="rm-table-scroll">
					<table class="rm-table">
						<thead>
							<tr>
								<th class="rm-col-check">
									<input type="checkbox" :checked="all_selected" @change="toggle_all" />
								</th>
								<th>{{ __("Date") }}</th>
								<th>{{ __("JRN") }}</th>
								<th>{{ __("MVT") }}</th>
								<th>{{ __("Réf. pièce") }}</th>
								<th>{{ __("Libellé") }}</th>
								<th>{{ __("Compte") }}</th>
								<th>{{ __("Trésorerie") }}</th>
								<th class="rm-num">{{ __("Débit") }}</th>
								<th class="rm-num">{{ __("Crédit") }}</th>
								<th class="rm-center">{{ __("Statut / Date rappr.") }}</th>
								<th class="rm-num">{{ __("Action") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="loading">
								<td colspan="12" class="rm-empty-row">{{ __("Chargement des écritures bancaires…") }}</td>
							</tr>
							<tr v-else-if="!visible_rows.length">
								<td colspan="12" class="rm-empty-row">{{ __("Aucune écriture bancaire pour ces filtres.") }}</td>
							</tr>
							<tr
								v-for="row in visible_rows"
								:key="row.name"
								class="rm-row"
								:class="{
									'is-selected': selected.has(row.name),
									'is-cleared': Boolean(row.rapprochement_manuel && row.date_rapprochement),
								}"
								@click="toggle_row(row.name)"
							>
								<td class="rm-col-check" @click.stop>
									<input type="checkbox" :checked="selected.has(row.name)" @change="toggle_row(row.name)" />
								</td>
								<td class="rm-mono rm-muted">{{ fmt_date(row.posting_date) }}</td>
								<td><span class="rm-jrn-pill">{{ row.journal }}</span></td>
								<td class="rm-mono" @click.stop>
									<button
										v-if="row.source_entry"
										type="button"
										class="rm-link"
										@click="open_entry(row)"
									>
										{{ row.mvt || row.name }}
									</button>
									<span v-else>{{ row.mvt || row.name }}</span>
								</td>
								<td class="rm-mono rm-muted">{{ row.ref_doc || "—" }}</td>
								<td class="rm-libelle" :title="row.libelle">{{ row.libelle || "—" }}</td>
								<td class="rm-mono rm-muted">{{ row.account || "—" }}</td>
								<td class="rm-muted">{{ row.tresorerie || "—" }}</td>
								<td class="rm-num rm-mono" :class="flt(row.debit) ? 'rm-val-debit' : 'rm-dash'">
									{{ flt(row.debit) ? fmt(row.debit) : "—" }}
								</td>
								<td class="rm-num rm-mono" :class="flt(row.credit) ? 'rm-val-credit' : 'rm-dash'">
									{{ flt(row.credit) ? fmt(row.credit) : "—" }}
								</td>
								<td class="rm-center">
									<span v-if="row.rapprochement_manuel && row.date_rapprochement" class="rm-badge rm-badge-ok">
										<span class="rm-dot" />{{ fmt_date(row.date_rapprochement) }}
									</span>
									<span v-else class="rm-badge rm-badge-open">
										<span class="rm-dot" />{{ __("À pointer") }}
									</span>
								</td>
								<td class="rm-num" @click.stop>
									<button
										v-if="row.rapprochement_manuel && row.date_rapprochement"
										type="button"
										class="rm-row-btn rm-row-btn-undo"
										@click="de_rapprocher([row.name])"
									>
										{{ __("Dépointer") }}
									</button>
									<button
										v-else
										type="button"
										class="rm-row-btn rm-row-btn-ok"
										@click="rapprocher([row.name])"
									>
										{{ __("Rapprocher") }}
									</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<!-- Sticky Footer Action Bar -->
				<footer class="rm-footer-bar">
					<div class="rm-footer-left">
						<span v-if="selection_sums.count" class="rm-sel-pill">
							{{ selection_sums.count }} {{ __("sélectionnée(s)") }}
						</span>
						<span v-else class="rm-muted-lbl">
							{{ __("Cochez des lignes pour rapprocher ou annuler en lot") }}
						</span>
					</div>
					<div class="rm-footer-right">
						<div class="rm-sum-chip">
							<span class="rm-sum-lbl">{{ __("Débit sél.") }}</span>
							<span class="rm-mono rm-val-debit">{{ fmt(selection_sums.debit) }}</span>
						</div>
						<div class="rm-sum-chip">
							<span class="rm-sum-lbl">{{ __("Crédit sél.") }}</span>
							<span class="rm-mono rm-val-credit">{{ fmt(selection_sums.credit) }}</span>
						</div>
						<div class="rm-sum-chip">
							<span class="rm-sum-lbl">{{ __("Écart") }}</span>
							<span class="rm-mono rm-sum-ecart">{{ fmt(selection_sums.ecart) }}</span>
						</div>
						<button
							type="button"
							class="rm-btn-secondary"
							:disabled="!selection_sums.count"
							@click="de_rapprocher()"
						>
							{{ __("Dépointer") }}
						</button>
						<button
							type="button"
							class="rm-btn-primary"
							:disabled="!selection_sums.count"
							@click="rapprocher()"
						>
							{{ __("Rapprocher") }}
						</button>
					</div>
				</footer>
			</section>
		</template>
	</div>
</template>

<style scoped>
.rm-island {
	--rm-surface: #ffffff;
	--rm-surface-alt: #f8fafc;
	--rm-surface-track: #f1f5f9;
	--rm-surface-hover: #f8fafc;
	--rm-surface-sel: #eff6ff;
	--rm-border: #e2e8f0;
	--rm-border-input: #d1d5db;
	--rm-divider: #f1f5f9;
	--rm-text: #0f172a;
	--rm-text-secondary: #334155;
	--rm-text-muted: #64748b;
	--rm-dash: #cbd5e1;
	--rm-accent: #2563eb;
	--rm-ok-bg: #ecfdf5;
	--rm-ok-fg: #047857;
	--rm-ok-bd: #a7f3d0;
	--rm-ok-dot: #10b981;
	--rm-credit-fg: #be123c;
	--rm-btn-bg: #0f172a;
	--rm-btn-fg: #ffffff;

	display: flex;
	flex-direction: column;
	gap: 12px;
	box-sizing: border-box;
	padding: 12px 16px;
	height: calc(100vh - var(--page-head-height, 48px) - 18px);
	min-height: 520px;
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	color: var(--rm-text);
	-webkit-font-smoothing: antialiased;
}

.rm-island.is-dark,
:global([data-theme="dark"] .rm-island) {
	--rm-surface: #1f1f1f;
	--rm-surface-alt: #242424;
	--rm-surface-track: #292929;
	--rm-surface-hover: #292929;
	--rm-surface-sel: #0f233d;
	--rm-border: #383838;
	--rm-border-input: #424242;
	--rm-divider: #2e2e2e;
	--rm-text: #f3f3f3;
	--rm-text-secondary: #d4d4d4;
	--rm-text-muted: #a3a3a3;
	--rm-dash: #525252;
	--rm-accent: #60a5fa;
	--rm-ok-bg: #0a3020;
	--rm-ok-fg: #7edaa1;
	--rm-ok-bd: #173b2c;
	--rm-ok-dot: #22c55e;
	--rm-credit-fg: #fda4af;
	--rm-btn-bg: #f3f3f3;
	--rm-btn-fg: #171717;
}

.rm-mono {
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
	font-variant-numeric: tabular-nums;
}

.rm-card {
	background: var(--rm-surface);
	border: 1px solid var(--rm-border);
	border-radius: 12px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}

.rm-banner-err {
	background: #fef2f2;
	border: 1px solid #fecaca;
	color: #b91c1c;
	border-radius: 10px;
	padding: 10px 14px;
	font-size: 12.5px;
}

.rm-empty-context {
	background: var(--rm-surface);
	border: 1px dashed var(--rm-border-input);
	border-radius: 14px;
	padding: 48px 24px;
	text-align: center;
}
.rm-empty-title { font-size: 15px; font-weight: 600; }
.rm-empty-sub { font-size: 13px; color: var(--rm-text-muted); margin-top: 4px; }

/* KPIs */
.rm-kpi-grid {
	display: grid;
	grid-template-columns: repeat(4, minmax(0, 1fr));
	gap: 10px;
	flex-shrink: 0;
}
@media (max-width: 1024px) { .rm-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.rm-kpi-card { padding: 12px 14px; }
.rm-kpi-head { display: flex; justify-content: space-between; align-items: center; }
.rm-kpi-lbl { font-size: 11px; font-weight: 500; color: var(--rm-text-muted); }
.rm-kpi-pct { font-size: 11px; font-weight: 600; color: var(--rm-ok-fg); }
.rm-kpi-val { font-size: 18px; font-weight: 700; margin-top: 3px; color: var(--rm-text); }
.rm-kpi-sub { font-size: 11px; color: var(--rm-text-muted); margin-top: 2px; }
.rm-progress { height: 5px; background: var(--rm-surface-track); border-radius: 99px; margin-top: 6px; overflow: hidden; }
.rm-progress-fill { height: 100%; background: var(--rm-ok-dot); border-radius: 99px; transition: width 0.25s ease; }

/* Filters */
.rm-filters-card { padding: 12px 14px; flex-shrink: 0; }
.rm-filters-grid {
	display: flex;
	flex-wrap: wrap;
	gap: 10px;
	align-items: flex-end;
}
.rm-field { display: flex; flex-direction: column; gap: 4px; min-width: 138px; flex: 1 1 138px; max-width: 220px; }
.rm-field-wide { flex: 1.6 1 220px; max-width: 320px; }
.rm-field-actions { flex: 0 0 auto; min-width: auto; }
.rm-field label { font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.03em; color: var(--rm-text-muted); }

.rm-input {
	height: 32px;
	background: var(--rm-surface);
	border: 1px solid var(--rm-border-input);
	border-radius: 8px;
	padding: 0 9px;
	font-size: 12.5px;
	color: var(--rm-text);
	width: 100%;
	box-sizing: border-box;
}
.rm-input:focus { outline: none; border-color: var(--rm-accent); box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14); }
.rm-input-sm { height: 30px; font-size: 12px; }
.rm-search { min-width: 240px; max-width: 320px; }

/* Table card */
.rm-table-card {
	display: flex;
	flex-direction: column;
	flex: 1 1 auto;
	min-height: 0;
	overflow: hidden;
}
.rm-table-topbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 9px 14px;
	background: var(--rm-surface-alt);
	border-bottom: 1px solid var(--rm-border);
	flex-shrink: 0;
}
.rm-tabs { display: inline-flex; align-items: center; gap: 2px; background: var(--rm-surface-track); border-radius: 8px; padding: 2px; }
.rm-tab {
	border: none;
	background: transparent;
	color: var(--rm-text-muted);
	font-size: 11.5px;
	font-weight: 600;
	padding: 5px 10px;
	border-radius: 6px;
	cursor: pointer;
	display: inline-flex;
	align-items: center;
	gap: 5px;
}
.rm-tab.active { background: var(--rm-surface); color: var(--rm-text); box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08); }
.rm-tab-count { font-family: "JetBrains Mono", monospace; font-size: 10.5px; opacity: 0.8; }

.rm-table-scroll { flex: 1 1 auto; overflow: auto; min-height: 0; }
.rm-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.rm-table thead th {
	position: sticky;
	top: 0;
	z-index: 2;
	background: var(--rm-surface-alt);
	border-bottom: 1px solid var(--rm-border);
	padding: 8px 10px;
	text-align: left;
	font-size: 10.5px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.03em;
	color: var(--rm-text-muted);
	white-space: nowrap;
}
.rm-table tbody td {
	border-bottom: 1px solid var(--rm-divider);
	padding: 7px 10px;
	white-space: nowrap;
	color: var(--rm-text);
}
.rm-row { cursor: pointer; transition: background-color 0.12s ease; }
.rm-row:hover { background: var(--rm-surface-hover); }
.rm-row.is-selected { background: var(--rm-surface-sel); }
.rm-col-check { width: 34px; text-align: center !important; }
.rm-num { text-align: right !important; }
.rm-center { text-align: center !important; }
.rm-muted { color: var(--rm-text-muted) !important; }
.rm-dash { color: var(--rm-dash) !important; }
.rm-libelle { max-width: 280px; overflow: hidden; text-overflow: ellipsis; }
.rm-empty-row { text-align: center !important; padding: 36px 16px !important; color: var(--rm-text-muted) !important; }

.rm-val-debit { color: var(--rm-ok-fg) !important; font-weight: 600; }
.rm-val-credit { color: var(--rm-credit-fg) !important; font-weight: 600; }

.rm-jrn-pill {
	display: inline-block;
	padding: 1px 7px;
	border-radius: 6px;
	font-family: "JetBrains Mono", monospace;
	font-size: 10.5px;
	font-weight: 700;
	background: var(--rm-surface-track);
	border: 1px solid var(--rm-border);
	color: var(--rm-text-secondary);
}
.rm-link {
	background: none;
	border: none;
	padding: 0;
	color: var(--rm-accent);
	font-weight: 600;
	cursor: pointer;
}
.rm-link:hover { text-decoration: underline; }

.rm-badge {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	padding: 2px 8px;
	border-radius: 99px;
	font-size: 11px;
	font-weight: 600;
	border: 1px solid transparent;
}
.rm-dot { width: 6px; height: 6px; border-radius: 99px; background: currentColor; }
.rm-badge-ok { background: var(--rm-ok-bg); color: var(--rm-ok-fg); border-color: var(--rm-ok-bd); }
.rm-badge-open { background: var(--rm-surface-track); color: var(--rm-text-muted); border-color: var(--rm-border); }

.rm-row-btn {
	height: 25px;
	padding: 0 9px;
	border-radius: 6px;
	font-size: 11px;
	font-weight: 600;
	cursor: pointer;
	border: 1px solid var(--rm-border);
	background: var(--rm-surface);
	color: var(--rm-text-secondary);
}
.rm-row-btn-ok:hover { background: var(--rm-ok-bg); color: var(--rm-ok-fg); border-color: var(--rm-ok-bd); }
.rm-row-btn-undo:hover { background: #fef2f2; color: #b91c1c; border-color: #fecaca; }

/* Footer action bar */
.rm-footer-bar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
	padding: 9px 14px;
	background: var(--rm-surface-alt);
	border-top: 1px solid var(--rm-border);
	flex-shrink: 0;
}
.rm-footer-left, .rm-footer-right { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.rm-muted-lbl { font-size: 11.5px; color: var(--rm-text-muted); }
.rm-sel-pill {
	font-size: 11.5px;
	font-weight: 600;
	padding: 3px 10px;
	border-radius: 99px;
	background: var(--rm-surface-sel);
	color: var(--rm-accent);
	border: 1px solid var(--rm-border);
}
.rm-sum-chip { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; }
.rm-sum-lbl { font-size: 10.5px; font-weight: 600; text-transform: uppercase; color: var(--rm-text-muted); }
.rm-sum-ecart { font-weight: 700; color: var(--rm-text); }

.rm-btn-primary, .rm-btn-secondary, .rm-btn-ghost {
	height: 30px;
	padding: 0 12px;
	border-radius: 8px;
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	border: 1px solid var(--rm-border-input);
}
.rm-btn-primary { background: var(--rm-btn-bg); color: var(--rm-btn-fg); border-color: var(--rm-btn-bg); }
.rm-btn-primary:disabled, .rm-btn-secondary:disabled { opacity: 0.45; cursor: not-allowed; }
.rm-btn-secondary { background: var(--rm-surface); color: var(--rm-text); }
.rm-btn-ghost { background: transparent; color: var(--rm-text-muted); border-color: transparent; }
.rm-btn-ghost:hover { background: var(--rm-surface-track); color: var(--rm-text); }
</style>

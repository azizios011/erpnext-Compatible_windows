<!-- Lettrage — Frappe UI Vue 3 island page.
     Replaces the Script Report UI with a clean two-column island backed by
     reports/lettrage_api.py + report/lettrage/lettrage.py while keeping all
     lettrage rules, group-linked selection, pointage, suggestions, and
     background auto-lettrage / auto-delettrage workflows. -->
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

const API = "erpnext.custom_modules.reports.lettrage_api.";
const CATEGORIES = ["Tous", "Clients", "Fournisseurs", "Salaries", "Debiteurs-Crediteurs", "Autres"];
const TABS = [
	{ value: "Non lettrees", label: "Non lettrees" },
	{ value: "Partielles", label: "Partielles" },
	{ value: "Lettrees", label: "Lettrees" },
	{ value: "Toutes", label: "Toutes" },
];
const PAGE_SIZES = [15, 25, 50, 100, 250];
const TOLERANCE = 0.001;
const TREASURY_TYPES = new Set(["Bank", "Cash"]);

const ALL_COLUMNS = [
	{ key: "date", label: "Date", always: true },
	{ key: "journal", label: "Jrn" },
	{ key: "mvt", label: "MVT" },
	{ key: "ref_doc", label: "N° Doc / Réf" },
	{ key: "libelle", label: "Libellé" },
	{ key: "debit", label: "Débit", always: true, numeric: true },
	{ key: "credit", label: "Crédit", always: true, numeric: true },
	{ key: "solde_prog", label: "Solde Prog.", numeric: true },
	{ key: "lettrage", label: "Lettre" },
	{ key: "pointe", label: "Pointé", center: true },
];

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

const island_ref = ref(null);
const island_height = ref("");
const left_collapsed = ref(false);
const filters_open = ref(false);
const columns_open = ref(false);

// Left panel state
const category = ref("Tous");
const acct_search = ref("");
const hide_settled = ref(true);
const sort_by = ref("numero"); // "numero" | "montant" | "libelle"
const accounts_loading = ref(false);
const accounts = ref([]);
const acct_totals = reactive({ account_count: 0, hidden_settled: 0, total_a_lettrer: 0 });
const active_account = ref("");

// Right panel filters & state
const tab = ref("Non lettrees");
const filters = reactive({
	from_date: "",
	to_date: "",
	journal: "",
	amount_min: "",
	amount_max: "",
	libelle: "",
});
const page = ref(1);
const page_size = ref(25);
const lines_loading = ref(false);
const data_state = reactive({
	rows: [],
	total_count: 0,
	page: 1,
	pages: 1,
	page_size: 25,
	totals: { total_debit: 0, total_credit: 0, solde: 0 },
	stats: { solde: 0, non_lettre: 0, lignes_a_lettrer: 0 },
	next_code: "",
	account_type: "",
	journals: [],
});

const visible_cols = reactive({
	mvt: true,
	journal: true,
	ref_doc: true,
	libelle: true,
	solde_prog: true,
	lettrage: true,
	pointe: true,
});

// Multi-page group-linked selection
const selection = reactive({});
// Inline suggestions
const suggest_state = reactive({
	visible: false,
	candidates: [],
	selected_idx: 0,
	highlighted_names: new Set(),
});
// Background job progress
const progress_state = reactive({
	active: false,
	pct: 0,
	label: "",
});

let search_timer = null;
let filter_timer = null;

const NUMBER_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});
function fmt(val) {
	return NUMBER_FMT.format(flt(val));
}

function journal_badge_class(code) {
	const j = String(code || "").trim().toUpperCase();
	if (["AC", "BQ", "ATB", "OD", "VT", "CA"].includes(j)) return `lt-jrn-${j}`;
	return "lt-jrn-default";
}

function category_label(cat) {
	if (cat === "Debiteurs-Crediteurs") return __("Déb.-Créd.");
	return __(cat);
}

const active_account_meta = computed(() => {
	if (!active_account.value) return null;
	return accounts.value.find((a) => a.account === active_account.value) || {
		account: active_account.value,
		number: String(active_account.value).split(" - ")[0],
		name: String(active_account.value).split(" - ")[0],
		solde: data_state.totals.solde,
		side: data_state.totals.solde >= 0 ? "D" : "C",
		a_lettrer: data_state.stats.lignes_a_lettrer || 0,
	};
});

const rendered_columns = computed(() =>
	ALL_COLUMNS.filter((c) => c.always || visible_cols[c.key])
);

const all_page_checked = computed(() => {
	if (!data_state.rows.length) return false;
	return data_state.rows.every((r) => Boolean(r?.name && selection[r.name]));
});

const selection_totals = computed(() => {
	const names = Object.keys(selection);
	let debit = 0;
	let credit = 0;
	let lettered = 0;
	let locked = 0;
	for (const name of names) {
		const r = selection[name];
		debit += flt(r.debit);
		credit += flt(r.credit);
		if (r.lettrage_groupe) lettered += 1;
		if (r.declaration_cloture) locked += 1;
	}
	const ecart = Math.round((debit - credit) * 1000) / 1000;
	const balanced = Math.abs(ecart) <= TOLERANCE;
	const enough = names.length >= 2;
	return { names, debit, credit, ecart, lettered, locked, balanced, enough };
});

const showing_range = computed(() => {
	if (!data_state.total_count) return { start: 0, end: 0 };
	const start = (data_state.page - 1) * data_state.page_size + 1;
	const end = Math.min(start + data_state.rows.length - 1, data_state.total_count);
	return { start, end };
});

const active_suggest_candidate = computed(() =>
	suggest_state.candidates[suggest_state.selected_idx] || null
);

function page_buttons() {
	const current = data_state.page || 1;
	const total_pages = data_state.pages || 1;
	if (total_pages <= 7) {
		return Array.from({ length: total_pages }, (_, i) => i + 1);
	}
	const out = [1];
	const lo = Math.max(2, current - 1);
	const hi = Math.min(total_pages - 1, current + 1);
	if (lo > 2) out.push("...");
	for (let p = lo; p <= hi; p += 1) out.push(p);
	if (hi < total_pages - 1) out.push("...");
	out.push(total_pages);
	return out;
}

// ── Data Fetching ────────────────────────────────────────────────────────────
let acct_seq = 0;
async function load_accounts(auto_pick = false) {
	if (!has_context.value) return;
	const seq = ++acct_seq;
	accounts_loading.value = true;
	try {
		const res =
			(await frappe.xcall(API + "get_accounts", {
				category: category.value,
				search: acct_search.value || "",
				hide_settled: hide_settled.value ? 1 : 0,
				sort_by: sort_by.value,
			})) || {};
		if (seq !== acct_seq) return;
		accounts.value = res.accounts || [];
		const totals = res.totals || {};
		acct_totals.account_count = totals.account_count || 0;
		acct_totals.hidden_settled = totals.hidden_settled || 0;
		acct_totals.total_a_lettrer = totals.total_a_lettrer || 0;

		if (auto_pick && !active_account.value && accounts.value.length) {
			active_account.value = accounts.value[0].account;
			await load_lines();
		}
	} finally {
		if (seq === acct_seq) accounts_loading.value = false;
	}
}

let lines_seq = 0;
async function load_lines() {
	if (!has_context.value) return;
	const seq = ++lines_seq;
	lines_loading.value = true;
	try {
		const res =
			(await frappe.xcall(API + "get_lettrage_data", {
				filters: JSON.stringify({
					account: active_account.value || "",
					tab: tab.value,
					from_date: filters.from_date || "",
					to_date: filters.to_date || "",
					journal: filters.journal || "",
					amount_min: filters.amount_min !== "" ? filters.amount_min : "",
					amount_max: filters.amount_max !== "" ? filters.amount_max : "",
					libelle: filters.libelle || "",
					page: page.value,
					page_size: page_size.value,
				}),
			})) || {};
		if (seq !== lines_seq) return;
		data_state.rows = res.rows || [];
		data_state.total_count = res.total_count || 0;
		data_state.page = res.page || 1;
		data_state.pages = res.pages || 1;
		data_state.page_size = res.page_size || page_size.value;
		data_state.totals = res.totals || { total_debit: 0, total_credit: 0, solde: 0 };
		data_state.stats = res.stats || { solde: 0, non_lettre: 0, lignes_a_lettrer: 0 };
		data_state.next_code = res.next_code || "";
		data_state.account_type = res.account_type || "";
		data_state.journals = res.journals || [];
	} finally {
		if (seq === lines_seq) lines_loading.value = false;
	}
}

function refresh_all() {
	load_accounts(false);
	load_lines();
}

// ── Interactions ─────────────────────────────────────────────────────────────
function clear_selection() {
	for (const k of Object.keys(selection)) delete selection[k];
	suggest_state.visible = false;
	suggest_state.candidates = [];
	suggest_state.highlighted_names = new Set();
}

function select_category(cat) {
	category.value = cat;
	active_account.value = "";
	clear_selection();
	page.value = 1;
	load_accounts(true);
	load_lines();
}

function select_account(acc) {
	active_account.value = active_account.value === acc.account ? "" : acc.account;
	clear_selection();
	page.value = 1;
	load_lines();
}

function select_tab(val) {
	tab.value = val;
	clear_selection();
	page.value = 1;
	load_lines();
}

function on_acct_search_input() {
	clearTimeout(search_timer);
	search_timer = setTimeout(() => load_accounts(false), 260);
}

function on_filter_input() {
	clearTimeout(filter_timer);
	filter_timer = setTimeout(() => {
		page.value = 1;
		load_lines();
	}, 260);
}

function reset_filters() {
	filters.from_date = "";
	filters.to_date = "";
	filters.journal = "";
	filters.amount_min = "";
	filters.amount_max = "";
	filters.libelle = "";
	page.value = 1;
	load_lines();
}

function goto_page(target) {
	const total = data_state.pages || 1;
	page.value = Math.max(1, Math.min(Math.floor(target) || 1, total));
	load_lines();
}

function change_page_size(sz) {
	page_size.value = sz;
	page.value = 1;
	load_lines();
}

function toggle_row(row) {
	if (!row?.name) return;
	const select = !selection[row.name];
	const group = row.lettrage_groupe;
	const apply_row = (r, checked) => {
		if (!r?.name) return;
		if (checked) selection[r.name] = r;
		else delete selection[r.name];
	};
	apply_row(row, select);
	if (group) {
		for (const other of data_state.rows) {
			if (other && other.lettrage_groupe === group) {
				apply_row(other, select);
			}
		}
	}
}

function toggle_all_on_page() {
	const select = !all_page_checked.value;
	for (const row of data_state.rows) {
		if (!row?.name) continue;
		if (select) selection[row.name] = row;
		else delete selection[row.name];
		if (row.lettrage_groupe) {
			for (const other of data_state.rows) {
				if (other && other.lettrage_groupe === row.lettrage_groupe) {
					if (select) selection[other.name] = other;
					else delete selection[other.name];
				}
			}
		}
	}
}

async function letter_selection(allow_partial = 0) {
	const { names, enough, ecart } = selection_totals.value;
	if (!enough || !active_account.value) return;

	const run = async () => {
		const res = await frappe.xcall(API + "letter_lines", {
			account: active_account.value,
			names: JSON.stringify(names),
			allow_partial,
		});
		const msg = res || {};
		clear_selection();
		frappe.show_alert({
			message: __("Lettre {0}: {1} ligne(s), ecart {2}.", [msg.code, msg.count, fmt(msg.ecart)]),
			indicator: msg.status === "Lettre" ? "green" : "orange",
		});
		refresh_all();
	};

	if (allow_partial) {
		frappe.confirm(
			__("Lettrage partiel ? L'ecart de {0} restera en Partiel.", [fmt(ecart)]),
			run
		);
	} else {
		await run();
	}
}

async function unletter_names(names_list) {
	const unlocked = names_list.filter((name) => {
		const row = selection[name] || data_state.rows.find((r) => r.name === name);
		return !row?.declaration_cloture;
	});
	if (!unlocked.length) {
		frappe.msgprint({
			message: __("Toutes les lignes selectionnees sont verrouillees par une declaration cloturee."),
			indicator: "orange",
		});
		return;
	}
	await frappe.xcall(API + "unletter", { names: JSON.stringify(unlocked) });
	clear_selection();
	frappe.show_alert({ message: __("Delettrage effectue."), indicator: "blue" });
	refresh_all();
}

function unletter_group_for_row(row) {
	if (!row?.lettrage_groupe) return;
	const group_names = data_state.rows
		.filter((r) => r.lettrage_groupe === row.lettrage_groupe && !r.declaration_cloture)
		.map((r) => r.name);
	if (!group_names.length) {
		frappe.msgprint({
			message: __("Groupe verrouille par une declaration cloturee."),
			indicator: "orange",
		});
		return;
	}
	unletter_names(group_names);
}

async function toggle_pointe(row) {
	if (!row?.name) return;
	await frappe.xcall(API + "toggle_pointe", {
		names: JSON.stringify([row.name]),
		value: row.pointe ? 0 : 1,
	});
	load_lines();
}

async function show_suggestions() {
	if (!active_account.value) {
		frappe.msgprint({ message: __("Choisissez un compte sur la gauche."), indicator: "orange" });
		return;
	}
	const res = (await frappe.xcall(API + "suggest", { account: active_account.value })) || {};
	const candidates = res.candidates || [];
	if (!candidates.length) {
		frappe.msgprint({ title: __("Suggerer"), message: __("Aucune correspondance equilibree trouvee."), indicator: "orange" });
		return;
	}
	suggest_state.candidates = candidates;
	suggest_state.selected_idx = 0;
	suggest_state.visible = true;
	apply_candidate_preview(candidates[0]);
	if (tab.value !== "Non lettrees") {
		tab.value = "Non lettrees";
		page.value = 1;
		await load_lines();
	}
}

function apply_candidate_preview(cand) {
	for (const k of Object.keys(selection)) delete selection[k];
	suggest_state.highlighted_names = new Set(cand?.names || []);
	for (const r of data_state.rows) {
		if (suggest_state.highlighted_names.has(r.name)) {
			selection[r.name] = r;
		}
	}
}

async function apply_suggestion() {
	const cand = active_suggest_candidate.value;
	if (!cand || !active_account.value) return;
	await frappe.xcall(API + "letter_lines", {
		account: active_account.value,
		names: JSON.stringify(cand.names),
		allow_partial: 0,
	});
	clear_selection();
	frappe.show_alert({ message: __("Lettrage effectue."), indicator: "green" });
	refresh_all();
}

function dismiss_suggestion() {
	clear_selection();
}

function run_auto(kind) {
	const exec = async () => {
		await frappe.xcall(API + (kind === "lettrage" ? "run_auto_lettrage" : "run_auto_delettrage"), {
			category: category.value,
			account: active_account.value || "ALL",
			rules: JSON.stringify(["R1", "R2"]),
		});
		progress_state.active = true;
		progress_state.pct = 10;
		progress_state.label = kind === "lettrage" ? __("Lettrage automatique en cours...") : __("Delettrage en cours...");
	};
	if (kind === "delettrage") {
		frappe.confirm(__("Delettrer tous les groupes automatiques de la selection ?"), exec);
	} else {
		exec();
	}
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
	const route = frappe.get_route?.() || [];
	if (route[0] && route[0] !== "lettrage") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;

	p.add_inner_button(__("Delettrage auto"), () => run_auto("delettrage"));
	p.add_inner_button(__("Suggerer"), () => show_suggestions());
	p.add_inner_button(filters_open.value ? __("Masquer filtres") : __("Filtres"), () => {
		filters_open.value = !filters_open.value;
		nextTick(update_island_height);
	});
	p.add_inner_button(__("Affichage"), () => {
		columns_open.value = !columns_open.value;
	});
	p.add_inner_button(__("Actualiser"), () => refresh_all());
	p.set_primary_action(__("Lettrage automatique"), () => run_auto("lettrage"));
}

watch([has_context, filters_open], () => nextTick(sync_desk_buttons));

// ── Lifecycle & Context ──────────────────────────────────────────────────────
function update_island_height() {
	const el = island_ref.value;
	if (!el) return;
	const top = el.getBoundingClientRect().top;
	const avail = Math.max(500, Math.floor(window.innerHeight - top - 10));
	island_height.value = `${avail}px`;
}

function update_title() {
	emit("title", [__("Lettrage"), context_headline.value].filter(Boolean).join(" · "));
}

function pick_route_account() {
	const ro = frappe.route_options;
	const acc = ro?.account || props.query?.account || props.route?.[0] || "";
	if (ro?.account) {
		delete ro.account;
	}
	return acc;
}

async function init_page() {
	current_context.value = context_obj();
	update_title();
	if (!has_context.value) return;
	const routed = pick_route_account();
	if (routed) {
		active_account.value = routed;
		await Promise.all([load_accounts(false), load_lines()]);
	} else {
		await load_accounts(true);
	}
	nextTick(update_island_height);
}

function on_context_changed(_event, ctx) {
	current_context.value = ctx || context_obj();
	active_account.value = "";
	clear_selection();
	page.value = 1;
	init_page();
}

function on_progress(event) {
	if (!event) return;
	if (event.phase === "done") {
		progress_state.active = false;
		progress_state.pct = 100;
		frappe.show_alert({
			message: __("Termine : {0} groupe(s), {1} ligne(s).", [event.groups || 0, event.lines || 0]),
			indicator: "green",
		});
		refresh_all();
	} else {
		progress_state.active = true;
		progress_state.pct = event.progress || 0;
		progress_state.label = `${event.current || 0} / ${event.total || 0}`;
	}
}

function on_doc_click(ev) {
	if (!ev.target.closest(".lt-col-anchor")) {
		columns_open.value = false;
	}
}

onMounted(() => {
	window.$(document).on("axeane-context-changed.lt-island", on_context_changed);
	window.$(document).on("page-change.lt-island", () => nextTick(sync_desk_buttons));
	window.addEventListener("resize", update_island_height);
	document.addEventListener("click", on_doc_click);
	frappe.realtime.on("lettrage_progress", on_progress);
	nextTick(update_island_height);
	init_page();
	setTimeout(sync_desk_buttons, 60);
});

onBeforeUnmount(() => {
	clearTimeout(search_timer);
	clearTimeout(filter_timer);
	window.$(document).off("axeane-context-changed.lt-island");
	window.$(document).off("page-change.lt-island");
	window.removeEventListener("resize", update_island_height);
	document.removeEventListener("click", on_doc_click);
	frappe.realtime.off("lettrage_progress", on_progress);
	clear_desk_buttons();
});
</script>

<template>
	<div ref="island_ref" class="lt-island" :class="{ 'is-dark': is_dark }" :style="island_height ? { height: island_height } : undefined">
		<div v-if="render_error" class="lt-banner-err">{{ render_error }}</div>

		<div v-if="!has_context" class="lt-empty-context">
			<div class="lt-empty-title">{{ __("Aucun contexte comptable selectionne") }}</div>
			<div class="lt-empty-sub">{{ __("Choisissez une entreprise et un exercice dans le contexte comptable.") }}</div>
		</div>

		<template v-else>
			<!-- Collapsible Top Filters Drawer -->
			<section v-show="filters_open" class="lt-filters-drawer">
				<div class="lt-filters-grid">
					<div class="lt-field">
						<label>{{ __("Du") }}</label>
						<input v-model="filters.from_date" type="date" class="lt-input lt-mono" @change="on_filter_input" />
					</div>
					<div class="lt-field">
						<label>{{ __("Au") }}</label>
						<input v-model="filters.to_date" type="date" class="lt-input lt-mono" @change="on_filter_input" />
					</div>
					<div class="lt-field">
						<label>{{ __("Journal") }}</label>
						<select v-model="filters.journal" class="lt-input" @change="on_filter_input">
							<option value="">{{ __("Tous") }}</option>
							<option v-for="j in data_state.journals" :key="j.value" :value="j.value">{{ j.label }}</option>
						</select>
					</div>
					<div class="lt-field">
						<label>{{ __("Montant min") }}</label>
						<input v-model="filters.amount_min" type="number" step="0.001" class="lt-input lt-mono" placeholder="0.000" @input="on_filter_input" />
					</div>
					<div class="lt-field">
						<label>{{ __("Montant max") }}</label>
						<input v-model="filters.amount_max" type="number" step="0.001" class="lt-input lt-mono" placeholder="99 999.000" @input="on_filter_input" />
					</div>
					<div class="lt-field">
						<label>{{ __("Libelle contient") }}</label>
						<div class="lt-filter-lib-row">
							<input v-model="filters.libelle" type="text" class="lt-input" :placeholder="__('Mot-cle...')" @input="on_filter_input" />
							<button type="button" class="lt-reset-btn" :title="__('Reinitialiser')" @click="reset_filters">&times;</button>
						</div>
					</div>
				</div>
			</section>

			<!-- Column Visibility Popover (triggered by Desk header 'Affichage') -->
			<div v-if="columns_open" class="lt-col-anchor lt-col-popover" @click.stop>
				<div class="lt-popover-title">{{ __("Colonnes affichees") }}</div>
				<label v-for="col in ALL_COLUMNS.filter((c) => !c.always)" :key="col.key" class="lt-check-row">
					<input v-model="visible_cols[col.key]" type="checkbox" />
					<span>{{ __(col.label) }}</span>
				</label>
			</div>

			<!-- Main Two-Column Reconciliation Workspace -->
			<div class="lt-workspace">
				<!-- LEFT: ACCOUNT PICKER -->
				<aside class="lt-sidebar" :class="{ collapsed: left_collapsed }">
					<div v-if="left_collapsed" class="lt-collapse-strip" :title="__('Afficher les comptes')" @click="left_collapsed = false">
						<span>&#9776;</span>
					</div>

					<template v-else>
						<div class="lt-sidebar-top">
							<div class="lt-cat-pills">
								<button
									v-for="cat in CATEGORIES"
									:key="cat"
									type="button"
									class="lt-cat-btn"
									:class="{ active: category === cat }"
									@click="select_category(cat)"
								>
									{{ category_label(cat) }}
								</button>
							</div>

							<div class="lt-search-box">
								<svg class="lt-search-ico" viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2">
									<circle cx="11" cy="11" r="8" />
									<path d="m21 21-4.3-4.3" />
								</svg>
								<input
									v-model="acct_search"
									type="text"
									class="lt-input lt-search-input"
									:placeholder="__('Code ou nom du compte')"
									@input="on_acct_search_input"
								/>
							</div>

							<div class="lt-sidebar-controls">
								<label class="lt-hide-label">
									<input v-model="hide_settled" type="checkbox" @change="load_accounts(false)" />
									<span>{{ __("Masquer soldes") }}</span>
								</label>

								<div class="lt-sort-seg">
									<button type="button" class="lt-sort-btn" :class="{ active: sort_by === 'numero' }" @click="sort_by = 'numero'; load_accounts(false)">
										N°
									</button>
									<button type="button" class="lt-sort-btn" :class="{ active: sort_by === 'montant' }" @click="sort_by = 'montant'; load_accounts(false)">
										{{ __("Solde") }}
									</button>
									<button type="button" class="lt-sort-btn" :class="{ active: sort_by === 'libelle' }" @click="sort_by = 'libelle'; load_accounts(false)">
										{{ __("Nom") }}
									</button>
								</div>
							</div>
						</div>

						<div class="lt-acct-list">
							<div v-if="accounts_loading && !accounts.length" class="lt-acct-empty">{{ __("Chargement...") }}</div>
							<div v-else-if="!accounts.length" class="lt-acct-empty">{{ __("Aucun compte trouve.") }}</div>
							<button
								v-for="acc in accounts"
								v-else
								:key="acc.account"
								type="button"
								class="lt-acct-card"
								:class="{ active: active_account === acc.account }"
								@click="select_account(acc)"
							>
								<div class="lt-acct-row1">
									<span class="lt-acct-num lt-mono">{{ acc.number || acc.account }}</span>
									<span class="lt-acct-solde lt-mono" :class="Math.abs(acc.solde) < 0.001 ? 'is-zero' : acc.side === 'D' ? 'is-debit' : 'is-credit'">
										{{ fmt(Math.abs(acc.solde)) }} {{ acc.side }}
									</span>
								</div>
								<div class="lt-acct-row2">
									<span class="lt-acct-name" :title="acc.name">{{ acc.name }}</span>
									<span v-if="acc.a_lettrer" class="lt-open-chip lt-mono">{{ acc.a_lettrer }} {{ __("ouv.") }}</span>
								</div>
							</button>
						</div>

						<div class="lt-sidebar-foot">
							<span>{{ __("{0} compte(s) · {1} solde(s) masque(s)", [acct_totals.account_count, acct_totals.hidden_settled]) }}</span>
							<button type="button" class="lt-collapse-btn" :title="__('Replier')" @click="left_collapsed = true">&laquo;</button>
						</div>
					</template>
				</aside>

				<!-- RIGHT: RECONCILIATION TABLE -->
				<section class="lt-main">
					<!-- Account Header & Status Tabs -->
					<div class="lt-main-head">
						<div class="lt-acct-summary">
							<template v-if="active_account_meta">
								<div class="lt-acct-title-row">
									<span class="lt-acct-pill lt-mono">{{ active_account_meta.number }}</span>
									<h1 class="lt-acct-heading">{{ active_account_meta.name }}</h1>
									<span v-if="data_state.next_code" class="lt-next-pill lt-mono">
										{{ __("Prochaine") }} : {{ data_state.next_code }}
									</span>
								</div>
								<div class="lt-acct-metrics lt-mono">
									<span>{{ __("Debit") }} : <strong>{{ fmt(data_state.totals.total_debit) }}</strong></span>
									<span>{{ __("Credit") }} : <strong>{{ fmt(data_state.totals.total_credit) }}</strong></span>
									<span>
										{{ __("Solde") }} :
										<strong class="lt-solde-val">{{ fmt(Math.abs(data_state.totals.solde)) }} {{ data_state.totals.solde >= 0 ? "D" : "C" }}</strong>
									</span>
								</div>
							</template>
							<div v-else class="lt-pick-hint">{{ __("Choisissez un compte sur la gauche pour afficher les ecritures.") }}</div>
						</div>

						<div class="lt-tabs">
							<button
								v-for="t in TABS"
								:key="t.value"
								type="button"
								class="lt-tab-btn"
								:class="{ active: tab === t.value }"
								@click="select_tab(t.value)"
							>
								{{ __(t.label) }}
							</button>
						</div>
					</div>

					<!-- Realtime Progress Bar -->
					<div v-if="progress_state.active" class="lt-progress-bar">
						<div class="lt-progress-fill" :style="{ width: `${progress_state.pct}%` }"></div>
						<span class="lt-progress-lbl">{{ progress_state.label }} ({{ progress_state.pct }}%)</span>
					</div>

					<!-- Inline Suggestion Banner -->
					<div v-if="suggest_state.visible && active_suggest_candidate" class="lt-suggest-banner">
						<div class="lt-suggest-info">
							<span class="lt-suggest-title">
								{{ __("Suggestion ({0}) : {1} lignes · {2}", [active_suggest_candidate.rule, active_suggest_candidate.count, fmt(active_suggest_candidate.total_debit)]) }}
							</span>
							<select
								v-if="suggest_state.candidates.length > 1"
								v-model="suggest_state.selected_idx"
								class="lt-suggest-select"
								@change="apply_candidate_preview(active_suggest_candidate)"
							>
								<option v-for="(c, i) in suggest_state.candidates" :key="i" :value="i">
									{{ `${c.rule} · ${c.key} (${c.count} l., ${fmt(c.total_debit)})` }}
								</option>
							</select>
						</div>
						<div class="lt-suggest-actions">
							<button type="button" class="lt-btn-amber" @click="apply_suggestion">{{ __("Appliquer (Lettrer)") }}</button>
							<button type="button" class="lt-btn-link" @click="dismiss_suggestion">{{ __("Ignorer") }}</button>
						</div>
					</div>

					<!-- Lines Table -->
					<div class="lt-table-scroll">
						<table class="lt-table">
							<thead>
								<tr>
									<th class="lt-th-chk">
										<input type="checkbox" :checked="all_page_checked" @change="toggle_all_on_page" />
									</th>
									<th v-for="col in rendered_columns" :key="col.key" :class="{ 'lt-num': col.numeric, 'lt-center': col.center }">
										{{ __(col.label) }}
									</th>
									<th class="lt-th-act"></th>
								</tr>
							</thead>
							<tbody>
								<tr v-if="!active_account">
									<td :colspan="rendered_columns.length + 2" class="lt-empty-cell">
										{{ __("Selectionnez un compte dans le panneau de gauche.") }}
									</td>
								</tr>
								<tr v-else-if="lines_loading && !data_state.rows.length">
									<td :colspan="rendered_columns.length + 2" class="lt-empty-cell">
										{{ __("Chargement des ecritures...") }}
									</td>
								</tr>
								<tr v-else-if="!data_state.rows.length">
									<td :colspan="rendered_columns.length + 2" class="lt-empty-cell">
										{{ __("Aucune ecriture dans cet onglet.") }}
									</td>
								</tr>
								<tr
									v-for="row in data_state.rows"
									v-else
									:key="row.name"
									class="lt-row"
									:class="{
										'is-selected': Boolean(selection[row.name]),
										'is-suggested': suggest_state.highlighted_names.has(row.name),
										'is-locked': Boolean(row.declaration_cloture),
									}"
									@click="toggle_row(row)"
								>
									<td class="lt-td-chk" @click.stop>
										<input type="checkbox" :checked="Boolean(selection[row.name])" @change="toggle_row(row)" />
									</td>
									<td
										v-for="col in rendered_columns"
										:key="col.key"
										:class="{ 'lt-num': col.numeric, 'lt-center': col.center }"
									>
										<template v-if="col.key === 'date'">
											<span class="lt-mono lt-date">{{ row.date }}</span>
										</template>

										<template v-else-if="col.key === 'journal'">
											<span v-if="row.journal" class="lt-jrn-badge lt-mono" :class="journal_badge_class(row.journal)">
												{{ row.journal }}
											</span>
										</template>

										<template v-else-if="col.key === 'mvt'">
											<a
												v-if="row.source_entry_doctype && row.source_entry"
												href="#"
												class="lt-mvt-link lt-mono"
												@click.stop.prevent="open_entry(row)"
											>
												{{ row.mvt || row.source_entry }}
											</a>
											<span v-else class="lt-mono">{{ row.mvt || "" }}</span>
										</template>

										<template v-else-if="col.key === 'ref_doc'">
											<span class="lt-mono lt-doc">{{ row.ref_doc || "" }}</span>
										</template>

										<template v-else-if="col.key === 'libelle'">
											<span class="lt-libelle" :title="row.libelle">{{ row.libelle }}</span>
										</template>

										<template v-else-if="col.key === 'debit'">
											<span v-if="flt(row.debit) > 0" class="lt-mono lt-debit">{{ fmt(row.debit) }}</span>
										</template>

										<template v-else-if="col.key === 'credit'">
											<span v-if="flt(row.credit) > 0" class="lt-mono lt-credit">{{ fmt(row.credit) }}</span>
										</template>

										<template v-else-if="col.key === 'solde_prog'">
											<span class="lt-mono" :class="flt(row.solde_prog) >= 0 ? 'lt-debit' : 'lt-credit'">
												{{ fmt(Math.abs(row.solde_prog)) }} {{ row.side }}
											</span>
										</template>

										<template v-else-if="col.key === 'lettrage'">
											<span
												v-if="row.lettrage"
												class="lt-letter-pill lt-mono"
												:class="row.lettrage_status === 'Partiel' ? 'is-partial' : 'is-full'"
											>
												{{ row.lettrage }}
											</span>
											<span v-else class="lt-dash">—</span>
											<span v-if="row.declaration_cloture" class="lt-lock" :title="row.declaration_cloture">&#128274;</span>
										</template>

										<template v-else-if="col.key === 'pointe'">
											<input
												v-if="TREASURY_TYPES.has(row.account_type)"
												type="checkbox"
												:checked="Boolean(row.pointe)"
												@click.stop
												@change="toggle_pointe(row)"
											/>
										</template>
									</td>

									<td class="lt-td-act" @click.stop>
										<button
											v-if="row.lettrage_groupe && !row.declaration_cloture"
											type="button"
											class="lt-unmatch-btn"
											:title="__('Delettrer le groupe {0}', [row.lettrage])"
											@click="unletter_group_for_row(row)"
										>
											<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
												<path d="m18.84 12.25 1.72-1.71h-.02a5.004 5.004 0 0 0-.12-7.07 5.006 5.006 0 0 0-6.95 0l-1.72 1.71" />
												<path d="m5.17 11.75-1.71 1.71a5.004 5.004 0 0 0 .12 7.07 5.006 5.006 0 0 0 6.95 0l1.71-1.71" />
												<line x1="8" y1="2" x2="8" y2="5" />
												<line x1="2" y1="8" x2="5" y2="8" />
												<line x1="16" y1="19" x2="16" y2="22" />
												<line x1="19" y1="16" x2="22" y2="16" />
											</svg>
										</button>
									</td>
								</tr>
							</tbody>
						</table>
					</div>

					<!-- Embedded Pagination Footer -->
					<div class="lt-pagination-bar">
						<div class="lt-pagination-left">
							<span class="lt-muted-lbl">{{ __("Lignes") }} :</span>
							<div class="lt-page-sizes">
								<button
									v-for="sz in PAGE_SIZES"
									:key="sz"
									type="button"
									class="lt-size-btn"
									:class="{ active: page_size === sz }"
									@click="change_page_size(sz)"
								>
									{{ sz }}
								</button>
							</div>
							<span class="lt-showing">
								{{ __("Showing {0} - {1} of {2} rows", [showing_range.start, showing_range.end, data_state.total_count]) }}
							</span>
						</div>

						<div v-if="data_state.total_count > 0" class="lt-page-btns">
							<button type="button" class="lt-page-btn" :disabled="data_state.page <= 1" @click="goto_page(1)">&laquo;</button>
							<button type="button" class="lt-page-btn" :disabled="data_state.page <= 1" @click="goto_page(data_state.page - 1)">&lsaquo;</button>
							<template v-for="(item, idx) in page_buttons()" :key="`${item}-${idx}`">
								<span v-if="item === '...'" class="lt-ellipsis">&hellip;</span>
								<button
									v-else
									type="button"
									class="lt-page-btn"
									:class="{ active: item === data_state.page }"
									@click="goto_page(item)"
								>
									{{ item }}
								</button>
							</template>
							<button type="button" class="lt-page-btn" :disabled="data_state.page >= data_state.pages" @click="goto_page(data_state.page + 1)">&rsaquo;</button>
							<button type="button" class="lt-page-btn" :disabled="data_state.page >= data_state.pages" @click="goto_page(data_state.pages)">&raquo;</button>
						</div>
					</div>
				</section>
			</div>

			<!-- Sticky Bottom Selection & Reconciliation Bar -->
			<footer class="lt-bottom-bar">
				<div class="lt-sel-left">
					<span class="lt-sel-count lt-mono">
						{{ __("{0} ligne(s) sel.", [selection_totals.names.length]) }}
					</span>
					<span
						class="lt-sel-pill"
						:class="!selection_totals.enough ? 'is-neutral' : selection_totals.balanced ? 'is-ok' : 'is-warn'"
					>
						<template v-if="!selection_totals.enough">{{ __("Selectionnez au moins 2 ecritures") }}</template>
						<template v-else-if="selection_totals.balanced">
							✓ {{ __("Equilibre") }} &rarr; {{ __("Lettrage complet") }}
						</template>
						<template v-else>
							&#9888; {{ __("Ecart") }} {{ fmt(Math.abs(selection_totals.ecart)) }} &rarr; {{ __("Partiel") }}
						</template>
					</span>
					<span v-if="selection_totals.locked" class="lt-sel-pill is-err">
						{{ __("{0} verrouillee(s)", [selection_totals.locked]) }}
					</span>
				</div>

				<div class="lt-sel-right">
					<div class="lt-sel-nums lt-mono">
						<span class="lt-num-item">
							<span class="lt-num-lbl">{{ __("Debit") }}</span>
							<strong class="lt-debit">{{ fmt(selection_totals.debit) }}</strong>
						</span>
						<span class="lt-num-item">
							<span class="lt-num-lbl">{{ __("Credit") }}</span>
							<strong class="lt-credit">{{ fmt(selection_totals.credit) }}</strong>
						</span>
						<span class="lt-num-item">
							<span class="lt-num-lbl">{{ __("Ecart") }}</span>
							<strong :class="selection_totals.balanced ? 'lt-debit' : 'lt-credit'">{{ fmt(Math.abs(selection_totals.ecart)) }}</strong>
						</span>
					</div>

					<div class="lt-sel-actions">
						<button
							v-if="selection_totals.lettered"
							type="button"
							class="lt-btn lt-btn-outline"
							@click="unletter_names(selection_totals.names)"
						>
							{{ __("Delettrer") }}
						</button>
						<button
							v-if="selection_totals.enough && !selection_totals.balanced"
							type="button"
							class="lt-btn lt-btn-warn"
							@click="letter_selection(1)"
						>
							{{ __("Partiel") }}
						</button>
						<button
							type="button"
							class="lt-btn lt-btn-primary"
							:disabled="!selection_totals.enough || !selection_totals.balanced"
							@click="letter_selection(0)"
						>
							{{ __("Lettrer") }}
						</button>
					</div>
				</div>
			</footer>
		</template>
	</div>
</template>

<style scoped>
/* ── Design Tokens ───────────────────────────────────────────────────────── */
.lt-island {
	--lt-surface: #ffffff;
	--lt-surface-alt: #f8fafc;
	--lt-surface-track: #f1f5f9;
	--lt-surface-hover: #f8fafc;
	--lt-surface-active: #eff6ff;
	--lt-border: #e2e8f0;
	--lt-border-input: #d1d5db;
	--lt-border-active: #93c5fd;
	--lt-divider: #f1f5f9;
	--lt-text: #0f172a;
	--lt-text-secondary: #334155;
	--lt-text-muted: #64748b;
	--lt-text-faint: #94a3b8;
	--lt-primary-bg: #2563eb;
	--lt-primary-fg: #ffffff;
	--lt-primary-dark-bg: #0f172a;
	--lt-blue-fg: #1d4ed8;
	--lt-blue-bg: #eff6ff;
	--lt-blue-bd: #bfdbfe;
	--lt-ok-bg: #ecfdf5;
	--lt-ok-fg: #047857;
	--lt-ok-bd: #a7f3d0;
	--lt-warn-bg: #fffbeb;
	--lt-warn-fg: #92400e;
	--lt-warn-bd: #fde68a;
	--lt-err-bg: #fef2f2;
	--lt-err-fg: #be123c;
	--lt-err-bd: #fecaca;

	display: flex;
	flex-direction: column;
	gap: 12px;
	height: calc(100vh - var(--page-head-height, 48px) - 18px);
	min-height: 540px;
	box-sizing: border-box;
	padding: 12px 16px;
	position: relative;
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	color: var(--lt-text);
	-webkit-font-smoothing: antialiased;
}

/* Exact Frappe Espresso Dark Mode */
.lt-island.is-dark,
:global([data-theme="dark"] .lt-island) {
	--lt-surface: #1f1f1f;
	--lt-surface-alt: #242424;
	--lt-surface-track: #292929;
	--lt-surface-hover: #292929;
	--lt-surface-active: #0f233d;
	--lt-border: #383838;
	--lt-border-input: #424242;
	--lt-border-active: #063465;
	--lt-divider: #292929;
	--lt-text: #f8f8f8;
	--lt-text-secondary: #d9d9d9;
	--lt-text-muted: #999999;
	--lt-text-faint: #7a7a7a;
	--lt-primary-bg: #2563eb;
	--lt-primary-fg: #ffffff;
	--lt-primary-dark-bg: #f8f8f8;
	--lt-blue-fg: #76bef9;
	--lt-blue-bg: #0f233d;
	--lt-blue-bd: #063465;
	--lt-ok-bg: #0a3020;
	--lt-ok-fg: #7edaa1;
	--lt-ok-bd: #173b2c;
	--lt-warn-bg: #3d2c0a;
	--lt-warn-fg: #fcd34d;
	--lt-warn-bd: #5c4312;
	--lt-err-bg: #4c0d0d;
	--lt-err-fg: #f79596;
	--lt-err-bd: #6b1515;
	color-scheme: dark;
}

.lt-mono {
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
	font-variant-numeric: tabular-nums;
}

.lt-banner-err {
	background: var(--lt-err-bg);
	border: 1px solid var(--lt-err-bd);
	color: var(--lt-err-fg);
	border-radius: 10px;
	padding: 10px 14px;
	font-size: 12.5px;
}
.lt-empty-context {
	background: var(--lt-surface);
	border: 1px solid var(--lt-border);
	border-radius: 12px;
	padding: 48px 24px;
	text-align: center;
}
.lt-empty-title { font-size: 14px; font-weight: 600; color: var(--lt-text); }
.lt-empty-sub { font-size: 12.5px; color: var(--lt-text-muted); margin-top: 4px; }

/* ── Filters Drawer ──────────────────────────────────────────────────────── */
.lt-filters-drawer {
	background: var(--lt-surface);
	border: 1px solid var(--lt-border);
	border-radius: 12px;
	padding: 12px 14px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	flex-shrink: 0;
}
.lt-filters-grid {
	display: grid;
	grid-template-columns: repeat(6, minmax(0, 1fr));
	gap: 10px;
}
@media (max-width: 1100px) {
	.lt-filters-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
	.lt-filters-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.lt-field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.lt-field label { font-size: 10.5px; font-weight: 600; color: var(--lt-text-muted); margin: 0; }
.lt-filter-lib-row { display: flex; align-items: center; gap: 4px; }
.lt-reset-btn {
	height: 32px;
	width: 30px;
	border: 1px solid var(--lt-border);
	background: var(--lt-surface-alt);
	color: var(--lt-text-muted);
	border-radius: 8px;
	cursor: pointer;
	font-size: 15px;
	flex-shrink: 0;
}
.lt-reset-btn:hover { color: var(--lt-text); background: var(--lt-surface-track); }

.lt-input {
	width: 100%;
	height: 32px;
	background: var(--lt-surface);
	border: 1px solid var(--lt-border-input);
	border-radius: 8px;
	padding: 0 9px;
	font-size: 12px;
	color: var(--lt-text);
	transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.lt-island.is-dark .lt-input,
:global([data-theme="dark"] .lt-island .lt-input) {
	background: #242424;
}
.lt-input:focus {
	outline: none;
	border-color: #2563eb;
	box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14);
}

/* Column visibility popover */
.lt-col-popover {
	position: absolute;
	top: 8px;
	right: 16px;
	z-index: 40;
	min-width: 190px;
	background: var(--lt-surface);
	border: 1px solid var(--lt-border);
	border-radius: 10px;
	padding: 8px;
	box-shadow: 0 10px 25px rgba(0, 0, 0, 0.18);
}
.lt-popover-title {
	font-size: 10.5px;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.04em;
	color: var(--lt-text-muted);
	padding: 3px 6px 6px;
}
.lt-check-row {
	display: flex;
	align-items: center;
	gap: 7px;
	padding: 4px 6px;
	border-radius: 6px;
	font-size: 12px;
	color: var(--lt-text-secondary);
	cursor: pointer;
	margin: 0;
}
.lt-check-row:hover { background: var(--lt-surface-track); }

/* ── Two-Column Workspace ────────────────────────────────────────────────── */
.lt-workspace {
	flex: 1 1 auto;
	min-height: 0;
	display: flex;
	gap: 14px;
	overflow: hidden;
}
@media (max-width: 992px) {
	.lt-workspace { flex-direction: column; overflow: visible; }
}

/* Left Sidebar */
.lt-sidebar {
	width: 310px;
	min-width: 280px;
	flex-shrink: 0;
	background: var(--lt-surface);
	border: 1px solid var(--lt-border);
	border-radius: 12px;
	display: flex;
	flex-direction: column;
	overflow: hidden;
}
.lt-sidebar.collapsed { width: 42px; min-width: 42px; }
@media (max-width: 992px) {
	.lt-sidebar { width: 100%; max-height: 360px; }
}
.lt-collapse-strip {
	flex: 1;
	display: flex;
	align-items: flex-start;
	justify-content: center;
	padding-top: 14px;
	cursor: pointer;
	color: var(--lt-text-muted);
}
.lt-sidebar-top {
	padding: 12px;
	border-bottom: 1px solid var(--lt-divider);
	display: flex;
	flex-direction: column;
	gap: 9px;
	flex-shrink: 0;
}
.lt-cat-pills { display: flex; flex-wrap: wrap; gap: 4px; }
.lt-cat-btn {
	border: 1px solid var(--lt-border);
	background: var(--lt-surface-alt);
	color: var(--lt-text-secondary);
	font-size: 11px;
	font-weight: 500;
	padding: 2px 8px;
	border-radius: 999px;
	cursor: pointer;
	transition: all 0.12s ease;
}
.lt-cat-btn.active {
	background: var(--lt-primary-dark-bg);
	border-color: var(--lt-primary-dark-bg);
	color: var(--lt-surface);
	font-weight: 600;
}
.lt-island.is-dark .lt-cat-btn.active,
:global([data-theme="dark"] .lt-island .lt-cat-btn.active) {
	color: #171717;
}

.lt-search-box { position: relative; }
.lt-search-ico {
	position: absolute;
	left: 10px;
	top: 50%;
	transform: translateY(-50%);
	color: var(--lt-text-faint);
	pointer-events: none;
}
.lt-search-input { padding-left: 30px; }

.lt-sidebar-controls {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 6px;
	font-size: 11px;
}
.lt-hide-label {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	color: var(--lt-text-secondary);
	cursor: pointer;
	margin: 0;
}
.lt-sort-seg {
	display: inline-flex;
	padding: 2px;
	gap: 2px;
	border-radius: 6px;
	background: var(--lt-surface-track);
	border: 1px solid var(--lt-border);
}
.lt-sort-btn {
	border: 0;
	background: transparent;
	color: var(--lt-text-muted);
	font-size: 10.5px;
	font-weight: 500;
	padding: 2px 6px;
	border-radius: 4px;
	cursor: pointer;
}
.lt-sort-btn.active {
	background: var(--lt-surface);
	color: var(--lt-text);
	font-weight: 600;
	box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
}

.lt-acct-list {
	flex: 1 1 auto;
	min-height: 0;
	overflow-y: auto;
	padding: 8px;
	display: flex;
	flex-direction: column;
	gap: 4px;
}
.lt-acct-empty { text-align: center; padding: 28px 12px; font-size: 12px; color: var(--lt-text-faint); }
.lt-acct-card {
	width: 100%;
	text-align: left;
	padding: 8px 10px;
	border-radius: 8px;
	border: 1px solid transparent;
	background: transparent;
	cursor: pointer;
	transition: background-color 0.12s ease, border-color 0.12s ease;
}
.lt-acct-card:hover { background: var(--lt-surface-hover); }
.lt-acct-card.active {
	background: var(--lt-surface-active);
	border-color: var(--lt-border-active);
}
.lt-acct-row1,
.lt-acct-row2 {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 6px;
}
.lt-acct-row2 { margin-top: 3px; }
.lt-acct-num { font-size: 11px; font-weight: 700; color: var(--lt-blue-fg); }
.lt-acct-solde { font-size: 11px; font-weight: 600; }
.lt-acct-solde.is-zero { color: var(--lt-ok-fg); }
.lt-acct-solde.is-debit { color: var(--lt-text); }
.lt-acct-solde.is-credit { color: var(--lt-err-fg); }
.lt-acct-name {
	font-size: 12px;
	font-weight: 500;
	color: var(--lt-text);
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}
.lt-open-chip {
	font-size: 10px;
	font-weight: 600;
	padding: 1px 6px;
	border-radius: 999px;
	background: var(--lt-warn-bg);
	color: var(--lt-warn-fg);
	border: 1px solid var(--lt-warn-bd);
	flex-shrink: 0;
}

.lt-sidebar-foot {
	padding: 8px 12px;
	background: var(--lt-surface-alt);
	border-top: 1px solid var(--lt-border);
	font-size: 11px;
	color: var(--lt-text-muted);
	display: flex;
	align-items: center;
	justify-content: space-between;
	flex-shrink: 0;
}
.lt-collapse-btn {
	border: 0;
	background: transparent;
	color: var(--lt-text-faint);
	cursor: pointer;
	padding: 2px 5px;
	border-radius: 4px;
}
.lt-collapse-btn:hover { background: var(--lt-surface-track); color: var(--lt-text); }

/* Right Main Card */
.lt-main {
	flex: 1 1 auto;
	min-width: 0;
	min-height: 0;
	background: var(--lt-surface);
	border: 1px solid var(--lt-border);
	border-radius: 12px;
	display: flex;
	flex-direction: column;
	overflow: hidden;
}
.lt-main-head {
	padding: 12px 18px;
	border-bottom: 1px solid var(--lt-border);
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	flex-shrink: 0;
}
.lt-acct-title-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.lt-acct-pill {
	font-size: 11.5px;
	font-weight: 700;
	padding: 2px 8px;
	border-radius: 6px;
	background: var(--lt-blue-bg);
	color: var(--lt-blue-fg);
	border: 1px solid var(--lt-blue-bd);
}
.lt-acct-heading { font-size: 15px; font-weight: 700; color: var(--lt-text); margin: 0; }
.lt-next-pill {
	font-size: 10.5px;
	font-weight: 600;
	padding: 2px 8px;
	border-radius: 999px;
	background: var(--lt-surface-track);
	color: var(--lt-text-secondary);
	border: 1px solid var(--lt-border);
}
.lt-acct-metrics {
	display: flex;
	flex-wrap: wrap;
	gap: 14px;
	margin-top: 4px;
	font-size: 11.5px;
	color: var(--lt-text-muted);
}
.lt-acct-metrics strong { color: var(--lt-text); }
.lt-solde-val { color: var(--lt-blue-fg) !important; }
.lt-pick-hint { font-size: 12.5px; color: var(--lt-text-muted); }

.lt-tabs {
	display: inline-flex;
	padding: 3px;
	gap: 2px;
	border-radius: 8px;
	background: var(--lt-surface-track);
	border: 1px solid var(--lt-border);
}
.lt-tab-btn {
	border: 0;
	background: transparent;
	color: var(--lt-text-muted);
	font-size: 12px;
	font-weight: 500;
	padding: 4px 10px;
	border-radius: 6px;
	cursor: pointer;
	transition: all 0.12s ease;
}
.lt-tab-btn:hover { color: var(--lt-text); }
.lt-tab-btn.active {
	background: var(--lt-surface);
	color: var(--lt-text);
	font-weight: 600;
	box-shadow: 0 1px 2px rgba(0, 0, 0, 0.08);
}

/* Progress & Suggestion Banners */
.lt-progress-bar {
	position: relative;
	height: 22px;
	background: var(--lt-surface-track);
	border-bottom: 1px solid var(--lt-border);
	display: flex;
	align-items: center;
	padding: 0 14px;
	font-size: 11px;
	flex-shrink: 0;
}
.lt-progress-fill {
	position: absolute;
	left: 0;
	top: 0;
	bottom: 0;
	background: rgba(37, 99, 235, 0.2);
	transition: width 0.2s ease;
}
.lt-progress-lbl { position: relative; font-weight: 600; color: var(--lt-blue-fg); }

.lt-suggest-banner {
	padding: 8px 16px;
	background: var(--lt-warn-bg);
	border-bottom: 1px solid var(--lt-warn-bd);
	color: var(--lt-warn-fg);
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	font-size: 12px;
	flex-shrink: 0;
}
.lt-suggest-info { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.lt-suggest-title { font-weight: 600; }
.lt-suggest-select {
	height: 26px;
	border-radius: 6px;
	border: 1px solid var(--lt-warn-bd);
	background: var(--lt-surface);
	color: var(--lt-text);
	font-size: 11.5px;
	padding: 0 6px;
}
.lt-suggest-actions { display: flex; align-items: center; gap: 8px; }
.lt-btn-amber {
	border: 0;
	background: #d97706;
	color: #fff;
	font-size: 11px;
	font-weight: 600;
	padding: 4px 10px;
	border-radius: 6px;
	cursor: pointer;
}
.lt-btn-amber:hover { background: #b45309; }
.lt-btn-link {
	border: 0;
	background: transparent;
	color: var(--lt-warn-fg);
	font-size: 11px;
	font-weight: 600;
	cursor: pointer;
}

/* Data Table */
.lt-table-scroll {
	flex: 1 1 auto;
	min-height: 0;
	overflow: auto;
}
.lt-table {
	width: 100%;
	min-width: 780px;
	border-collapse: collapse;
	text-align: left;
	font-size: 12.5px;
}
.lt-table thead th {
	position: sticky;
	top: 0;
	z-index: 10;
	background: var(--lt-surface-alt);
	border-bottom: 1px solid var(--lt-border);
	padding: 9px 10px;
	font-size: 10.5px;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.05em;
	color: var(--lt-text-muted);
	white-space: nowrap;
}
.lt-th-chk,
.lt-td-chk { width: 40px; text-align: center; }
.lt-th-act,
.lt-td-act { width: 46px; text-align: right; padding-right: 14px !important; }
.lt-num { text-align: right !important; font-variant-numeric: tabular-nums; }
.lt-center { text-align: center !important; }

.lt-table tbody td {
	border-bottom: 1px solid var(--lt-divider);
	padding: 8px 10px;
	vertical-align: middle;
	color: var(--lt-text-secondary);
}
.lt-row { cursor: pointer; transition: background-color 0.12s ease; }
.lt-row:hover { background: var(--lt-surface-hover); }
.lt-row.is-selected { background: var(--lt-surface-active) !important; }
.lt-row.is-suggested {
	background: var(--lt-warn-bg) !important;
	box-shadow: inset 3px 0 0 #f59e0b;
}
.lt-row.is-locked { background: rgba(245, 158, 11, 0.05); }
.lt-empty-cell { text-align: center; padding: 48px 16px !important; color: var(--lt-text-faint); }

.lt-date { color: var(--lt-text-muted); font-size: 12px; }
.lt-doc { color: var(--lt-text); }
.lt-libelle {
	display: block;
	max-width: 280px;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
	color: var(--lt-text-secondary);
}
.lt-mvt-link { color: var(--lt-blue-fg); font-weight: 600; text-decoration: none; }
.lt-mvt-link:hover { text-decoration: underline; }
.lt-debit { font-weight: 600; color: var(--lt-ok-fg); }
.lt-credit { font-weight: 600; color: var(--lt-err-fg); }
.lt-dash { color: var(--lt-text-faint); }
.lt-lock { font-size: 11px; margin-left: 4px; }

.lt-jrn-badge {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 32px;
	padding: 2px 6px;
	border-radius: 6px;
	font-size: 10.5px;
	font-weight: 600;
	border: 1px solid var(--lt-border);
}
.lt-jrn-OD, .lt-jrn-default { background: var(--lt-surface-track); color: var(--lt-text-secondary); border-color: var(--lt-border); }
.lt-jrn-AC { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }
.lt-jrn-BQ { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }
.lt-jrn-ATB { background: #f5f3ff; color: #6d28d9; border-color: #ddd6fe; }
.lt-jrn-VT { background: #fffbeb; color: #b45309; border-color: #fde68a; }
.lt-jrn-CA { background: #ecfeff; color: #0e7490; border-color: #a5f3fc; }
.lt-island.is-dark .lt-jrn-AC, :global([data-theme="dark"] .lt-island .lt-jrn-AC) { background: #0f233d; color: #76bef9; border-color: #063465; }
.lt-island.is-dark .lt-jrn-BQ, :global([data-theme="dark"] .lt-island .lt-jrn-BQ) { background: #0a3020; color: #7edaa1; border-color: #173b2c; }
.lt-island.is-dark .lt-jrn-ATB, :global([data-theme="dark"] .lt-island .lt-jrn-ATB) { background: #2e1f4d; color: #c4b5fd; border-color: #4c3575; }
.lt-island.is-dark .lt-jrn-VT, :global([data-theme="dark"] .lt-island .lt-jrn-VT) { background: #3d2c0a; color: #fcd34d; border-color: #5c4312; }
.lt-island.is-dark .lt-jrn-CA, :global([data-theme="dark"] .lt-island .lt-jrn-CA) { background: #0b2f38; color: #67e8f9; border-color: #164e63; }

.lt-letter-pill {
	display: inline-flex;
	align-items: center;
	padding: 2px 7px;
	border-radius: 6px;
	font-size: 11px;
	font-weight: 700;
}
.lt-letter-pill.is-full { background: var(--lt-ok-bg); color: var(--lt-ok-fg); border: 1px solid var(--lt-ok-bd); }
.lt-letter-pill.is-partial { background: var(--lt-warn-bg); color: var(--lt-warn-fg); border: 1px solid var(--lt-warn-bd); }

.lt-unmatch-btn {
	border: 0;
	background: transparent;
	color: var(--lt-text-faint);
	cursor: pointer;
	padding: 4px;
	border-radius: 6px;
}
.lt-unmatch-btn:hover { background: var(--lt-err-bg); color: var(--lt-err-fg); }

/* Pagination Bar */
.lt-pagination-bar {
	padding: 8px 16px;
	background: var(--lt-surface-alt);
	border-top: 1px solid var(--lt-border);
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	font-size: 12px;
	color: var(--lt-text-muted);
	flex-shrink: 0;
}
.lt-pagination-left { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.lt-page-sizes, .lt-page-btns { display: inline-flex; align-items: center; gap: 4px; }
.lt-size-btn {
	border: 0;
	background: transparent;
	color: var(--lt-text-muted);
	border-radius: 6px;
	padding: 2px 7px;
	font-size: 11.5px;
	cursor: pointer;
}
.lt-size-btn.active {
	background: var(--lt-primary-dark-bg);
	color: var(--lt-surface);
	font-weight: 600;
}
.lt-island.is-dark .lt-size-btn.active,
:global([data-theme="dark"] .lt-island .lt-size-btn.active) { color: #171717; }
.lt-page-btn {
	min-width: 26px;
	height: 26px;
	border: 1px solid var(--lt-border);
	background: var(--lt-surface);
	color: var(--lt-text-secondary);
	border-radius: 6px;
	font-size: 11.5px;
	cursor: pointer;
}
.lt-page-btn.active {
	background: var(--lt-primary-dark-bg);
	border-color: var(--lt-primary-dark-bg);
	color: var(--lt-surface);
	font-weight: 600;
}
.lt-island.is-dark .lt-page-btn.active,
:global([data-theme="dark"] .lt-island .lt-page-btn.active) { color: #171717; }
.lt-page-btn:disabled { opacity: 0.4; cursor: not-allowed; }
.lt-showing { font-size: 11.5px; }
.lt-ellipsis { padding: 0 3px; }

/* Sticky Bottom Reconciliation Bar */
.lt-bottom-bar {
	background: var(--lt-surface);
	border: 1px solid var(--lt-border);
	border-radius: 12px;
	padding: 9px 16px;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	flex-shrink: 0;
}
.lt-sel-left, .lt-sel-right { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.lt-sel-count {
	padding: 4px 10px;
	border-radius: 8px;
	background: var(--lt-surface-track);
	border: 1px solid var(--lt-border);
	font-size: 12px;
	font-weight: 600;
	color: var(--lt-text);
}
.lt-sel-pill {
	padding: 4px 10px;
	border-radius: 999px;
	font-size: 11.5px;
	font-weight: 600;
}
.lt-sel-pill.is-neutral { background: var(--lt-surface-track); color: var(--lt-text-muted); border: 1px solid var(--lt-border); }
.lt-sel-pill.is-ok { background: var(--lt-ok-bg); color: var(--lt-ok-fg); border: 1px solid var(--lt-ok-bd); }
.lt-sel-pill.is-warn { background: var(--lt-warn-bg); color: var(--lt-warn-fg); border: 1px solid var(--lt-warn-bd); }
.lt-sel-pill.is-err { background: var(--lt-err-bg); color: var(--lt-err-fg); border: 1px solid var(--lt-err-bd); }

.lt-sel-nums { display: inline-flex; align-items: center; gap: 14px; font-size: 12.5px; }
.lt-num-item { display: inline-flex; align-items: baseline; gap: 5px; }
.lt-num-lbl { font-family: "Inter", sans-serif; font-size: 10.5px; text-transform: uppercase; font-weight: 600; color: var(--lt-text-faint); }

.lt-sel-actions { display: inline-flex; align-items: center; gap: 6px; }
.lt-btn {
	height: 32px;
	padding: 0 13px;
	border-radius: 8px;
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
	border: 1px solid transparent;
	transition: all 0.12s ease;
}
.lt-btn:disabled { opacity: 0.4; cursor: not-allowed; }
.lt-btn-primary { background: var(--lt-primary-bg); color: var(--lt-primary-fg); }
.lt-btn-primary:hover:not(:disabled) { background: #1d4ed8; }
.lt-btn-outline { background: var(--lt-surface); border-color: var(--lt-border); color: var(--lt-text-secondary); }
.lt-btn-outline:hover:not(:disabled) { background: var(--lt-surface-track); }
.lt-btn-warn { background: var(--lt-warn-bg); border-color: var(--lt-warn-bd); color: var(--lt-warn-fg); }
</style>

<!-- Ledger Data (Grand Livre) — Frappe UI Vue 3 island page.
     Replaces the Script Report UI with a clean island backed by
     reports/grand_livre_api.py while keeping ledger_data.py + Print-Designer
     PDF/XLSX document views and Grand Livre XLSX import/materialize workflows. -->
<script setup>
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref } from "vue";

import LedgerPdfView from "./ledger_pdf_view.vue";
import LedgerSheetGrid from "./ledger_sheet_grid.vue";

const frappe = window.frappe;
const __ = window.__;
const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.reports.grand_livre_api.";
const GL_DOC_API = {
	prepare: "print_designer.api.ledger_documents.prepare_grand_livre_document",
	status: "print_designer.api.ledger_documents.get_grand_livre_document_status",
};
const GL_IMPORT_METHOD = "erpnext.custom_modules.reports.ledger_import";
const GL_MATERIALIZE_METHOD = "erpnext.custom_modules.reports.imported_entries";
const GL_MATERIALIZE_EVENT = "grand_livre_materialize_progress";
const GL_DOC_POLL_MS = 1500;
const GL_DOC_HARD_TIMEOUT_MS = 30 * 60 * 1000;

const MONTHS = [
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
const PAGE_SIZES = [15, 25, 50, 100, 250];
const SORTABLE_COLUMNS = new Set([
	"mvt",
	"journal",
	"account",
	"posting_date",
	"debit",
	"credit",
	"lettrage",
	"ref_doc",
]);
const NUMERIC_COLUMNS = new Set(["debit", "credit", "solde_progressif"]);

const COLUMN_DEFS = {
	mvt: { label: "Mvt", placeholder: "Mvt...", weight: 6.2 },
	journal: { label: "Jrn", placeholder: "Jrn...", weight: 4.5 },
	account: { label: "Compte Comptable", placeholder: "Compte...", weight: 16.5 },
	posting_date: { label: "Date", placeholder: "jj/mm/aaaa", weight: 8.2 },
	libelle: { label: "Libelle", placeholder: "Libelle...", weight: 20.5 },
	tresorerie: { label: "Tresorerie", placeholder: "Tresorerie...", weight: 7.2 },
	debit: { label: "Debit", placeholder: "Debit...", weight: 8.0 },
	credit: { label: "Credit", placeholder: "Credit...", weight: 8.0 },
	solde_progressif: { label: "Solde Prog.", placeholder: "", weight: 8.5 },
	lettrage: { label: "Lettrage", placeholder: "Lettrage...", weight: 5.2 },
	ref_doc: { label: "N° Doc", placeholder: "N° Doc...", weight: 7.2 },
	source_name: { label: "Piece", placeholder: "", weight: 6.5 },
	owner: { label: "Cree par", placeholder: "Cree par...", weight: 8.0 },
	modified_by: { label: "Modifie par", placeholder: "Modifie par...", weight: 8.0 },
};

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

function context_obj() {
	return window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
}

const current_context = ref(context_obj());

function default_month_for_context() {
	const ctx = current_context.value || context_obj() || {};
	if (!ctx.date_debut) return MONTHS[new Date().getMonth()];
	const today = frappe.datetime.str_to_obj(frappe.datetime.get_today());
	const debut = frappe.datetime.str_to_obj(ctx.date_debut);
	const fin = ctx.date_fin ? frappe.datetime.str_to_obj(ctx.date_fin) : null;
	const inside = debut <= today && (!fin || today <= fin);
	return MONTHS[inside ? today.getMonth() : debut.getMonth()];
}

const has_context = computed(() => Boolean(current_context.value?.has_context));
const context_headline = computed(() => {
	const ctx = current_context.value || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice].filter(Boolean).join(" · ");
});

const island_ref = ref(null);
const island_height = ref("");
const DARK_MODE_KEY = "gl_ledger_dark_mode";
function read_initial_dark_mode() {
	try {
		const saved = window.localStorage.getItem(DARK_MODE_KEY);
		if (saved === "1") return true;
		if (saved === "0") return false;
	} catch {
		// Ignore storage errors
	}
	return document.documentElement.getAttribute("data-theme") === "dark";
}
const dark_mode = ref(read_initial_dark_mode());
function toggle_dark_mode() {
	dark_mode.value = !dark_mode.value;
	try {
		window.localStorage.setItem(DARK_MODE_KEY, dark_mode.value ? "1" : "0");
	} catch {
		// Ignore storage errors
	}
}
const active_view = ref("list"); // "list" | "pdf" | "xlsx"
const doc_reload_token = ref(0);
const filters_open = ref(true);
const loading = ref(false);
const options_loaded = ref(false);

const filters = reactive({
	ledger_type: "General",
	journal: [],
	period_type: "Mensuelle",
	month: default_month_for_context(),
	quarter: "T1",
	from_date: frappe.datetime.year_start(),
	to_date: frappe.datetime.get_today(),
	devise: "",
	lettrage: "Tous",
	has_piece: "Tous",
	extract_type: "Tous les comptes",
	account: "",
	from_account: "",
	to_account: "",
	saisie_libre: "",
});

const column_query = reactive({
	mvt: "",
	journal: "",
	account: "",
	posting_date: "",
	libelle: "",
	tresorerie: "",
	debit: "",
	credit: "",
	lettrage: "",
	ref_doc: "",
	owner: "",
	modified_by: "",
});

const sort_by = ref("posting_date");
const sort_dir = ref("asc");
const page = ref(1);
const page_size = ref(25);

const options = reactive({
	journals: [],
	currencies: [],
	accounts: [],
	all_columns: [],
	visible_columns: [],
	default_columns: [],
	can_see_audit: false,
	exercice_closed: false,
});

const data_state = reactive({
	rows: [],
	opening_row: null,
	show_running_balance: false,
	total_count: 0,
	page: 1,
	pages: 1,
	page_size: 25,
	totals: { total_debit: 0, total_credit: 0, solde: 0, balanced: true },
	totals_by_currency: [],
	period: { from_date: "", to_date: "" },
});

const selected_currency_idx = ref(0);

// Popover states
const journal_menu_open = ref(false);
const journal_search = ref("");
const columns_menu_open = ref(false);
const active_account_picker = ref(""); // "account" | "from_account" | "to_account" | ""

const can_manage_import = computed(() => {
	const roles = frappe.user_roles || [];
	return roles.includes("Accounts Manager") || roles.includes("System Manager");
});

const rendered_columns = computed(() => {
	const base = options.visible_columns.length
		? [...options.visible_columns]
		: ["mvt", "journal", "account", "posting_date", "libelle", "tresorerie", "debit", "credit", "lettrage", "ref_doc", "source_name"];
	if (data_state.show_running_balance && !base.includes("solde_progressif")) {
		const idx = base.indexOf("credit");
		if (idx >= 0) base.splice(idx + 1, 0, "solde_progressif");
		else base.push("solde_progressif");
	}
	return base;
});

const column_widths = computed(() => {
	const cols = rendered_columns.value;
	const total = cols.reduce((sum, col) => sum + (COLUMN_DEFS[col]?.weight || 8), 0) || 100;
	const out = {};
	for (const col of cols) {
		const fraction = (COLUMN_DEFS[col]?.weight || 8) / total;
		out[col] = `calc((100% - 124px) * ${fraction.toFixed(6)})`;
	}
	return out;
});

const active_currency_kpi = computed(() => {
	const list = data_state.totals_by_currency || [];
	if (!list.length) {
		return {
			devise: filters.devise || "TND",
			total_debit: data_state.totals.total_debit,
			total_credit: data_state.totals.total_credit,
			solde: data_state.totals.solde,
			balanced: data_state.totals.balanced,
		};
	}
	const idx = Math.min(selected_currency_idx.value, list.length - 1);
	const cur = list[idx];
	return {
		devise: cur.devise,
		total_debit: cur.total_debit,
		total_credit: cur.total_credit,
		solde: cur.solde,
		balanced: Math.abs(flt(cur.solde)) <= 0.0005,
	};
});

const filtered_journals = computed(() => {
	const q = journal_search.value.trim().toLowerCase();
	if (!q) return options.journals;
	return options.journals.filter(
		(j) => (j.label || "").toLowerCase().includes(q) || (j.value || "").toLowerCase().includes(q)
	);
});

function account_suggestions(query_text) {
	const q = String(query_text || "").trim().toLowerCase();
	const list = options.accounts || [];
	if (!q) return list.slice(0, 40);
	return list
		.filter(
			(a) =>
				(a.account_number || "").toLowerCase().startsWith(q) ||
				(a.label || "").toLowerCase().includes(q)
		)
		.slice(0, 40);
}

const active_filter_count = computed(() => {
	let n = 0;
	if (filters.ledger_type !== "General") n += 1;
	if (filters.journal.length) n += 1;
	if (filters.period_type !== "Mensuelle") n += 1;
	if (filters.devise) n += 1;
	if (filters.lettrage !== "Tous") n += 1;
	if (filters.has_piece !== "Tous") n += 1;
	if (filters.extract_type !== "Tous les comptes") n += 1;
	for (const val of Object.values(column_query)) {
		if (String(val || "").trim()) n += 1;
	}
	return n;
});

const NUMBER_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});

function fmt(val) {
	return NUMBER_FMT.format(flt(val));
}

function fmt_date(val) {
	if (!val) return "";
	const parts = String(val).split("-");
	if (parts.length === 3) return `${parts[2]}/${parts[1]}/${parts[0]}`;
	return String(val);
}

function journal_badge_class(code) {
	const j = String(code || "").trim().toUpperCase();
	if (["OD", "AC", "BQ", "ATB", "VT", "CA"].includes(j)) return `gl-jrn-${j}`;
	return "gl-jrn-default";
}

const period_context_label = computed(() => {
	if (filters.period_type === "Mensuelle" && filters.month) {
		const yr = (data_state.period.from_date || "").slice(0, 4) || (current_context.value?.date_debut || "").slice(0, 4);
		return [__(filters.month), yr].filter(Boolean).join(" ");
	}
	if (filters.period_type === "Trimestrielle") {
		const yr = (data_state.period.from_date || "").slice(0, 4) || (current_context.value?.date_debut || "").slice(0, 4);
		return [filters.quarter, yr].filter(Boolean).join(" ");
	}
	if (filters.period_type === "Annuelle") {
		const yr = (data_state.period.from_date || "").slice(0, 4) || (current_context.value?.date_debut || "").slice(0, 4);
		return [__("Exercice"), yr].filter(Boolean).join(" ");
	}
	if (data_state.period.from_date && data_state.period.to_date) {
		return `${fmt_date(data_state.period.from_date)} → ${fmt_date(data_state.period.to_date)}`;
	}
	return "";
});

function page_buttons() {
	const current = data_state.page || 1;
	const total_pages = data_state.pages || 1;
	const start = Math.max(1, Math.min(current - 2, total_pages - 4));
	const end = Math.min(total_pages, start + 4);
	const out = [];
	if (start > 1) out.push(1, "...");
	for (let p = start; p <= end; p += 1) out.push(p);
	if (end < total_pages) out.push("...", total_pages);
	return out;
}

const showing_range = computed(() => {
	if (!data_state.total_count) return { start: 0, end: 0 };
	const start = (data_state.page - 1) * data_state.page_size + 1;
	const end = Math.min(start + data_state.rows.length - 1, data_state.total_count);
	return { start, end };
});

async function load_options() {
	if (!has_context.value) return;
	const res = (await frappe.xcall(API + "get_filter_options")) || {};
	options.journals = res.journals || [];
	options.currencies = res.currencies || [];
	options.accounts = res.accounts || [];
	options.all_columns = res.all_columns || [];
	options.visible_columns = res.visible_columns || [];
	options.default_columns = res.default_columns || [];
	options.can_see_audit = Boolean(res.can_see_audit);
	options.exercice_closed = Boolean(res.exercice_closed);
	options_loaded.value = true;
}

let fetch_seq = 0;
async function load_rows() {
	if (!has_context.value) return;
	const seq = ++fetch_seq;
	loading.value = true;
	try {
		const res =
			(await frappe.xcall(API + "get_ledger_data", {
				filters: JSON.stringify({ ...filters }),
				column_query: JSON.stringify({ ...column_query }),
				sort_by: sort_by.value,
				sort_dir: sort_dir.value,
				page: page.value,
				page_size: page_size.value,
			})) || {};
		if (seq !== fetch_seq) return;
		data_state.rows = res.rows || [];
		data_state.opening_row = res.opening_row || null;
		data_state.show_running_balance = Boolean(res.show_running_balance);
		data_state.total_count = res.total_count || 0;
		data_state.page = res.page || 1;
		data_state.pages = res.pages || 1;
		data_state.page_size = res.page_size || page_size.value;
		data_state.totals = res.totals || { total_debit: 0, total_credit: 0, solde: 0, balanced: true };
		data_state.totals_by_currency = res.totals_by_currency || [];
		data_state.period = res.period || { from_date: "", to_date: "" };
		selected_currency_idx.value = 0;
	} finally {
		if (seq === fetch_seq) loading.value = false;
	}
}

function refresh_active_view(reset_page_num = false) {
	if (reset_page_num) page.value = 1;
	if (active_view.value === "list") {
		load_rows();
	} else {
		doc_reload_token.value += 1;
	}
}

let debounce_timer = null;
function on_quick_filter_input() {
	if (debounce_timer) clearTimeout(debounce_timer);
	debounce_timer = setTimeout(() => {
		refresh_active_view(true);
	}, 450);
}

function clear_quick_filter(col) {
	column_query[col] = "";
	refresh_active_view(true);
}

function toggle_sort(col) {
	if (!SORTABLE_COLUMNS.has(col)) return;
	if (sort_by.value === col) {
		sort_dir.value = sort_dir.value === "asc" ? "desc" : "asc";
	} else {
		sort_by.value = col;
		sort_dir.value = "asc";
	}
	refresh_active_view(true);
}

function reset_sort() {
	sort_by.value = "posting_date";
	sort_dir.value = "asc";
	refresh_active_view(true);
}

function reset_filters() {
	filters.ledger_type = "General";
	filters.journal = [];
	filters.period_type = "Mensuelle";
	filters.month = default_month_for_context();
	filters.quarter = "T1";
	filters.from_date = frappe.datetime.year_start();
	filters.to_date = frappe.datetime.get_today();
	filters.devise = "";
	filters.lettrage = "Tous";
	filters.has_piece = "Tous";
	filters.extract_type = "Tous les comptes";
	filters.account = "";
	filters.from_account = "";
	filters.to_account = "";
	filters.saisie_libre = "";
	for (const key of Object.keys(column_query)) column_query[key] = "";
	refresh_active_view(true);
}

function toggle_journal(val) {
	const idx = filters.journal.indexOf(val);
	if (idx >= 0) filters.journal.splice(idx, 1);
	else filters.journal.push(val);
	refresh_active_view(true);
}

function pick_account(field, acc) {
	if (field === "account") {
		filters.account = acc.label;
	} else {
		filters[field] = acc.account_number || acc.value;
	}
	active_account_picker.value = "";
	refresh_active_view(true);
}

async function toggle_column(col) {
	const current = [...options.visible_columns];
	const idx = current.indexOf(col);
	if (idx >= 0) {
		if (current.length <= 1) {
			frappe.show_alert({ message: __("Il faut au moins une colonne visible."), indicator: "orange" });
			return;
		}
		current.splice(idx, 1);
	} else {
		current.push(col);
	}
	const res = await frappe.xcall(API + "save_column_preferences", {
		visible_columns: JSON.stringify(current),
	});
	options.visible_columns = res?.visible_columns || current;
}

async function restore_default_columns() {
	const res = await frappe.xcall(API + "reset_column_preferences");
	options.visible_columns = res?.visible_columns || options.default_columns;
}

function goto_page(target) {
	const p = Math.max(1, Math.min(Math.floor(target) || 1, data_state.pages || 1));
	if (p === page.value) return;
	page.value = p;
	load_rows();
}

function change_page_size(size) {
	if (size === page_size.value) return;
	page_size.value = size;
	page.value = 1;
	load_rows();
}

// ── Row actions ──────────────────────────────────────────────────────────────
function open_entry(row, mode) {
	if (!row?.source_entry_doctype || !row?.source_entry) return;
	if (window.erpnext?.entries?.open_entry) {
		window.erpnext.entries.open_entry({
			entry_doctype: row.source_entry_doctype,
			name: row.source_entry,
			mode,
		});
	}
}

function open_document(row) {
	if (row.document_file_name) {
		window.open(`/app/pdf-editor?file=${encodeURIComponent(row.document_file_name)}`, "_blank");
	} else if (row.document_file) {
		window.open(row.document_file, "_blank");
	}
}

function open_lettrage(row) {
	if (row?.account) {
		frappe.route_options = { account: row.account };
	}
	frappe.set_route("query-report", "Lettrage");
}

function lock_tooltip(row) {
	const reason = row?.lock?.lock_reason || "";
	if (reason === "closed_exercice") return __("Exercice cloture");
	if (reason === "declaration_cloture") {
		return __("Verrouillee par la declaration {0}", [row.declaration_cloture || ""]);
	}
	if (reason === "rapprochement_manuel") return __("Rapprochement bancaire effectue");
	if (reason === "lettrage") return __("Ecriture lettree ({0})", [row.lettrage || ""]);
	if (reason === "no_source_entry") return __("Aucune ecriture source liee");
	return __("Modifier l'ecriture");
}

// ── Async Downloads (.xlsx / .pdf) ───────────────────────────────────────────
function serialized_doc_filters() {
	return JSON.stringify({
		ledger_type: filters.ledger_type || "General",
		journal: filters.journal,
		period_type: filters.period_type || "Mensuelle",
		month: filters.month || "Janvier",
		quarter: filters.quarter || "T1",
		from_date: filters.from_date || "",
		to_date: filters.to_date || "",
		devise: filters.devise || "",
		lettrage: filters.lettrage || "Tous",
		extract_type: filters.extract_type || "Tous les comptes",
		account: filters.account || "",
		from_account: filters.from_account || "",
		to_account: filters.to_account || "",
		saisie_libre: filters.saisie_libre || "",
		mvt: column_query.mvt || "",
		libelle: column_query.libelle || "",
		ref_doc: column_query.ref_doc || "",
	});
}

function trigger_download(res, kind) {
	if (!res || !res.file_url) return;
	const a = document.createElement("a");
	a.href = res.file_url + (res.file_url.includes("?") ? "&" : "?") + "v=" + Date.now();
	a.download = res.name || `grand-livre.${kind}`;
	document.body.appendChild(a);
	a.click();
	a.remove();
}

function download_document(kind) {
	frappe
		.call({
			method: GL_DOC_API.prepare,
			args: { filters: serialized_doc_filters(), kind, force: 1 },
			type: "POST",
		})
		.then((r) => {
			const res = r.message || {};
			if (res.status === "done" && res.file_url) {
				trigger_download(res, kind);
				return;
			}
			if (res.status === "error") {
				frappe.msgprint({ message: res.error, indicator: "red" });
				return;
			}
			if (res.status === "too_large") {
				frappe.msgprint({
					message: __("{0} lignes (~{1} pages): choisissez un mois ou un compte.", [res.rows, res.pages]),
					indicator: "orange",
				});
				return;
			}
			const started = Date.now();
			frappe.show_progress(__("Grand Livre"), 20, 300, __("Generation en tache de fond..."));
			const tick = () => {
				frappe
					.call({
						method: GL_DOC_API.status,
						args: { cache_key: res.cache_key, kind },
						type: "POST",
					})
					.then((sr) => {
						const state = sr.message || {};
						if (state.status === "done" && state.file_url) {
							frappe.hide_progress();
							trigger_download(state, kind);
							return;
						}
						if (["failed", "unknown", "cancelled"].includes(state.status)) {
							frappe.hide_progress();
							frappe.msgprint({
								message: state.error || __("La generation a ete annulee ou perdue: reessayez."),
								indicator: "red",
							});
							return;
						}
						if (Date.now() - started > GL_DOC_HARD_TIMEOUT_MS) {
							frappe.hide_progress();
							frappe.msgprint({ message: __("La generation a depasse le delai imparti."), indicator: "red" });
							return;
						}
						if (state.progress) frappe.show_progress(__("Grand Livre"), 20, 300, state.progress);
						setTimeout(tick, GL_DOC_POLL_MS);
					})
					.catch(() => {
						if (Date.now() - started > GL_DOC_HARD_TIMEOUT_MS) {
							frappe.hide_progress();
							return;
						}
						setTimeout(tick, GL_DOC_POLL_MS);
					});
			};
			setTimeout(tick, GL_DOC_POLL_MS);
		})
		.catch(() => frappe.msgprint({ message: __("La generation a echoue. Reessayez."), indicator: "red" }));
}

// ── Grand Livre XLSX Import & Materialization ────────────────────────────────
function open_import_dialog() {
	const ctx = context_obj() || {};
	const dialog = new frappe.ui.Dialog({
		title: [__("Importer Grand Livre"), ctx.entreprise_label, ctx.exercice_label].filter(Boolean).join(" · "),
		fields: [
			{
				fieldname: "file",
				fieldtype: "Attach",
				label: __("Fichier Excel (.xlsx)"),
				reqd: 1,
				description: __("Feuille unique: Date | Mvt | Compte | Libellé | Journal | Pièce | Débit | Crédit"),
			},
			{
				fieldname: "verify_html",
				fieldtype: "HTML",
				options: `<button class="btn btn-default btn-sm gl-import-verify">${__("Verifier")}</button>`,
			},
			{ fieldname: "summary", fieldtype: "HTML", options: "" },
			{
				fieldname: "create_journals",
				fieldtype: "Check",
				label: __("Creer les journaux manquants"),
				default: 1,
			},
			{
				fieldname: "replace",
				fieldtype: "Check",
				label: __("Remplacer l'import precedent"),
				default: 0,
				hidden: 1,
			},
		],
		primary_action_label: __("Importer"),
		primary_action: () => {
			const file_url = dialog.get_value("file");
			if (!file_url) return;
			frappe.call({
				method: `${GL_IMPORT_METHOD}.import_grand_livre`,
				args: {
					file_url,
					replace: dialog.get_value("replace") ? 1 : 0,
					create_journals: dialog.get_value("create_journals") ? 1 : 0,
				},
				freeze: true,
				callback(r) {
					const result = r.message || {};
					dialog.hide();
					frappe.show_alert({
						message: __("Import termine: {0} ligne(s), {1} ecriture(s), lot {2}.", [
							result.inserted || 0,
							result.entries || 0,
							result.batch || "",
						]),
						indicator: "green",
					});
					filters.period_type = "Annuelle";
					refresh_active_view(true);
				},
			});
		},
	});
	dialog.show();
	dialog.disable_primary_action();
	dialog.$wrapper.find(".gl-import-verify").on("click", () => {
		const file_url = dialog.get_value("file");
		if (!file_url || !file_url.toLowerCase().endsWith(".xlsx")) {
			frappe.msgprint({ message: __("Choisissez un fichier Excel .xlsx."), indicator: "red" });
			return;
		}
		dialog.disable_primary_action();
		frappe.call({
			method: `${GL_IMPORT_METHOD}.validate_grand_livre`,
			args: { file_url },
			freeze: true,
			callback(r) {
				const v = r.message || {};
				const esc = frappe.utils.escape_html;
				const blockers = v.blockers || [];
				const warnings = v.warnings || [];
				let html = `<div style="display:flex;flex-wrap:wrap;gap:12px;margin:8px 0;font-size:12px;">
					<span><b>${__("Lignes")}:</b> ${v.rows || 0}</span>
					<span><b>${__("Ecritures")}:</b> ${v.entries || 0}</span>
					<span><b>${__("Comptes")}:</b> ${v.accounts || 0}</span>
					<span><b>${__("Debit")}:</b> ${fmt(v.total_debit)}</span>
					<span><b>${__("Credit")}:</b> ${fmt(v.total_credit)}</span>
				</div>`;
				if (blockers.length) {
					html += `<div class="alert alert-danger"><b>${__("Bloquants")}</b><ul>${blockers
						.map((b) => `<li>${esc(b)}</li>`)
						.join("")}</ul></div>`;
				} else {
					html += `<div class="alert alert-success">${__("Validation reussie: aucune anomalie bloquante.")}</div>`;
					dialog.enable_primary_action();
				}
				if (warnings.length) {
					html += `<div class="alert alert-warning"><b>${__("Avertissements")}</b><ul>${warnings
						.map((w) => `<li>${esc(w)}</li>`)
						.join("")}</ul></div>`;
				}
				dialog.fields_dict.summary.$wrapper.html(html);
				const rf = dialog.get_field("replace");
				rf.df.hidden = (v.existing_import_rows || 0) === 0;
				rf.refresh();
			},
		});
	});
}

function open_materialize_dialog() {
	frappe
		.call({
			method: `${GL_MATERIALIZE_METHOD}.materialize_imported_entries`,
			args: { dry_run: 1 },
			freeze: true,
			freeze_message: __("Analyse des mouvements importes..."),
		})
		.then((r) => {
			const res = r.message || {};
			const msg = __(
				"{0} mouvement(s) a traiter ({1} Payable, {2} Receivable, {3} Treasury, {4} non classe(s)). Lancer la generation ?",
				[
					res.groups_total || 0,
					res.created?.["Payable Transaction"] || 0,
					res.created?.["Receivable Transaction"] || 0,
					res.created?.["Treasury Transaction"] || 0,
					res.unclassified_groups || 0,
				]
			);
			frappe.confirm(msg, () => {
				frappe.call({
					method: `${GL_MATERIALIZE_METHOD}.enqueue_materialize_imported_entries`,
					type: "POST",
					callback(er) {
						const out = er.message || {};
						if (out.error) frappe.msgprint({ message: out.error, indicator: "red" });
						else {
							frappe.show_alert({
								message: __("Generation des ecritures lancee en tache de fond."),
								indicator: "blue",
							});
						}
					},
				});
			});
		});
}

function delete_import_rows() {
	const ctx = context_obj() || {};
	frappe.confirm(
		__("Supprimer les lignes importees du contexte {0} · {1} ?", [
			ctx.entreprise_label || "—",
			ctx.exercice_label || "—",
		]),
		() => {
			frappe.call({
				method: `${GL_IMPORT_METHOD}.delete_import`,
				freeze: true,
				callback(r) {
					const res = r.message || {};
					frappe.show_alert({
						message: __("Import supprime: {0} ligne(s), {1} ecriture(s).", [
							res.deleted || 0,
							res.entries_deleted || 0,
						]),
						indicator: "green",
					});
					refresh_active_view(true);
				},
			});
		}
	);
}

// ── Lifecycle & Global Listeners ─────────────────────────────────────────────
function update_island_height() {
	const el = island_ref.value;
	if (!el) return;
	const top = el.getBoundingClientRect().top;
	const avail = Math.max(480, Math.floor(window.innerHeight - top - 10));
	island_height.value = `${avail}px`;
}

function update_title() {
	emit("title", [__("Ledger Data"), context_headline.value].filter(Boolean).join(" · "));
}

async function init_page() {
	current_context.value = context_obj();
	update_title();
	if (!has_context.value) return;
	filters.month = default_month_for_context();
	await load_options();
	await load_rows();
	nextTick(update_island_height);
}

function on_context_changed(_event, ctx) {
	current_context.value = ctx || context_obj();
	filters.account = "";
	filters.from_account = "";
	filters.to_account = "";
	page.value = 1;
	init_page();
	if (active_view.value !== "list") doc_reload_token.value += 1;
}

function on_document_click(ev) {
	const target = ev.target;
	if (!target.closest(".gl-popover-anchor")) {
		journal_menu_open.value = false;
		columns_menu_open.value = false;
		active_account_picker.value = "";
	}
}

function on_materialize_event(event) {
	if (event && event.progress) {
		frappe.show_alert({ message: event.progress, indicator: "blue" });
	}
}

onMounted(() => {
	window.$(document).on("axeane-context-changed.gl-island", on_context_changed);
	document.addEventListener("click", on_document_click);
	window.addEventListener("resize", update_island_height);
	frappe.realtime.on(GL_MATERIALIZE_EVENT, on_materialize_event);
	nextTick(update_island_height);
	init_page();
});

onBeforeUnmount(() => {
	if (debounce_timer) clearTimeout(debounce_timer);
	window.$(document).off("axeane-context-changed.gl-island");
	document.removeEventListener("click", on_document_click);
	window.removeEventListener("resize", update_island_height);
	frappe.realtime.off(GL_MATERIALIZE_EVENT, on_materialize_event);
});
</script>

<template>
	<div ref="island_ref" class="gl-island" :class="{ 'gl-dark': dark_mode }" :style="island_height ? { height: island_height } : undefined">
		<div v-if="render_error" class="gl-banner-err">{{ render_error }}</div>

		<div v-if="!has_context" class="gl-empty-context">
			<div class="gl-empty-icon">
				<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
					<rect x="3" y="4" width="18" height="16" rx="2" />
					<line x1="3" y1="10" x2="21" y2="10" />
					<line x1="9" y1="10" x2="9" y2="20" />
				</svg>
			</div>
			<div class="gl-empty-title">{{ __("Aucun contexte comptable selectionne") }}</div>
			<div class="gl-empty-sub">{{ __("Choisissez une entreprise et un exercice dans le contexte comptable.") }}</div>
		</div>

		<template v-else>
			<!-- ── Top Toolbar ─────────────────────────────────────────────────── -->
			<div class="gl-toolbar">
				<div class="gl-toolbar-left">
					<div class="gl-segmented" role="tablist">
						<button
							type="button"
							class="gl-seg-btn"
							:class="{ active: active_view === 'list' }"
							@click="active_view = 'list'; load_rows()"
						>
							<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<path d="M9 3H5a2 2 0 0 0-2 2v4m6-6h10a2 2 0 0 1 2 2v4M9 3v18m0 0h10a2 2 0 0 0 2-2V9M9 21H5a2 2 0 0 1-2-2V9m0 0h18" />
							</svg>
							<span>{{ __("Liste") }}</span>
						</button>
						<button
							type="button"
							class="gl-seg-btn"
							:class="{ active: active_view === 'pdf' }"
							@click="active_view = 'pdf'"
						>
							<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
								<polyline points="14 2 14 8 20 8" />
								<line x1="8" y1="13" x2="16" y2="13" />
								<line x1="8" y1="17" x2="14" y2="17" />
							</svg>
							<span>{{ __("PDF") }}</span>
						</button>
						<button
							type="button"
							class="gl-seg-btn"
							:class="{ active: active_view === 'xlsx' }"
							@click="active_view = 'xlsx'"
						>
							<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<rect x="3" y="3" width="18" height="18" rx="2" />
								<line x1="3" y1="9" x2="21" y2="9" />
								<line x1="3" y1="15" x2="21" y2="15" />
								<line x1="9" y1="3" x2="9" y2="21" />
							</svg>
							<span>{{ __("XLSX") }}</span>
						</button>
					</div>

					<span v-if="context_headline" class="gl-ctx-badge">
						<span class="gl-ctx-dot"></span>
						<span>{{ context_headline }}</span>
					</span>
				</div>

				<div class="gl-toolbar-right">
					<button
						type="button"
						class="gl-btn gl-btn-outline gl-btn-icon-only"
						:title="dark_mode ? __('Mode clair') : __('Mode sombre')"
						:aria-label="dark_mode ? __('Mode clair') : __('Mode sombre')"
						@click="toggle_dark_mode"
					>
						<svg v-if="dark_mode" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
							<circle cx="12" cy="12" r="4" />
							<path d="M12 2v2" />
							<path d="M12 20v2" />
							<path d="m4.93 4.93 1.41 1.41" />
							<path d="m17.66 17.66 1.41 1.41" />
							<path d="M2 12h2" />
							<path d="M20 12h2" />
							<path d="m6.34 17.66-1.41 1.41" />
							<path d="m19.07 4.93-1.41 1.41" />
						</svg>
						<svg v-else viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
							<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
						</svg>
					</button>

					<button
						v-if="active_view === 'list'"
						type="button"
						class="gl-btn gl-btn-outline"
						@click="filters_open = !filters_open"
					>
						<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="gl-btn-icon-muted">
							<line x1="21" y1="4" x2="14" y2="4" />
							<line x1="10" y1="4" x2="3" y2="4" />
							<line x1="21" y1="12" x2="12" y2="12" />
							<line x1="8" y1="12" x2="3" y2="12" />
							<line x1="21" y1="20" x2="16" y2="20" />
							<line x1="12" y1="20" x2="3" y2="20" />
							<line x1="14" y1="2" x2="14" y2="6" />
							<line x1="8" y1="10" x2="8" y2="14" />
							<line x1="16" y1="18" x2="16" y2="22" />
						</svg>
						<span>{{ filters_open ? __("Cacher filtres") : __("Afficher filtres") }}</span>
						<span v-if="active_filter_count" class="gl-filter-badge">{{ active_filter_count }}</span>
					</button>

					<button
						type="button"
						class="gl-btn gl-btn-primary"
						:disabled="loading"
						@click="refresh_active_view(false)"
					>
						<svg
							viewBox="0 0 24 24"
							width="13.5"
							height="13.5"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
							stroke-linecap="round"
							stroke-linejoin="round"
							:class="{ 'gl-spin': loading }"
						>
							<path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
							<path d="M3 3v5h5" />
							<path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16" />
							<path d="M16 16h5v5" />
						</svg>
						<span>{{ __("Afficher") }}</span>
					</button>

					<button
						v-if="can_manage_import"
						type="button"
						class="gl-btn gl-btn-outline"
						@click="open_import_dialog"
					>
						<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="gl-btn-icon-muted">
							<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
							<polyline points="17 8 12 3 7 8" />
							<line x1="12" y1="3" x2="12" y2="15" />
						</svg>
						<span>{{ __("Importer Grand Livre") }}</span>
					</button>
				</div>
			</div>

			<!-- ── Collapsible Filter Panel ─────────────────────────────────────── -->
			<section v-show="filters_open && active_view === 'list'" class="gl-filters-card">
				<div class="gl-filters-grid">
					<div class="gl-field">
						<label>{{ __("Type grand livre") }}</label>
						<select v-model="filters.ledger_type" class="gl-input gl-input-medium" @change="refresh_active_view(true)">
							<option value="General">{{ __("General") }}</option>
							<option value="Auxiliaire Tous">{{ __("Auxiliaire (Tous)") }}</option>
							<option value="Auxiliaire Client">{{ __("Auxiliaire Client") }}</option>
							<option value="Auxiliaire Fournisseur">{{ __("Auxiliaire Fournisseur") }}</option>
						</select>
					</div>

					<div class="gl-field gl-popover-anchor gl-rel">
						<label>{{ __("Code Journal") }}</label>
						<button
							type="button"
							class="gl-input gl-select-trigger"
							@click.stop="journal_menu_open = !journal_menu_open"
						>
							<span class="gl-truncate">
								{{ filters.journal.length ? filters.journal.join(", ") : __("Tous les journaux") }}
							</span>
							<span v-if="filters.journal.length" class="gl-chip">{{ filters.journal.length }}</span>
							<svg v-else viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" class="gl-chevron">
								<polyline points="6 9 12 15 18 9" />
							</svg>
						</button>
						<div v-if="journal_menu_open" class="gl-popover gl-popover-wide" @click.stop>
							<div class="gl-popover-head">
								<input
									v-model="journal_search"
									type="text"
									class="gl-input gl-input-sm"
									:placeholder="__('Rechercher un journal...')"
								/>
								<button
									v-if="filters.journal.length"
									type="button"
									class="gl-link-btn"
									@click="filters.journal = []; refresh_active_view(true)"
								>
									{{ __("Effacer") }}
								</button>
							</div>
							<div class="gl-popover-scroll">
								<label
									v-for="j in filtered_journals"
									:key="j.value"
									class="gl-check-row"
								>
									<input
										type="checkbox"
										:checked="filters.journal.includes(j.value)"
										@change="toggle_journal(j.value)"
									/>
									<span>{{ j.label }}</span>
								</label>
							</div>
						</div>
					</div>

					<div class="gl-field">
						<label>{{ __("Periode") }}</label>
						<select v-model="filters.period_type" class="gl-input" @change="refresh_active_view(true)">
							<option value="Mensuelle">{{ __("Mensuelle") }}</option>
							<option value="Trimestrielle">{{ __("Trimestrielle") }}</option>
							<option value="Annuelle">{{ __("Annuelle") }}</option>
							<option value="Personnalisee">{{ __("Personnalisee") }}</option>
						</select>
					</div>

					<div v-if="filters.period_type === 'Mensuelle'" class="gl-field">
						<label>{{ __("Mois") }}</label>
						<select v-model="filters.month" class="gl-input" @change="refresh_active_view(true)">
							<option v-for="m in MONTHS" :key="m" :value="m">{{ __(m) }}</option>
						</select>
					</div>

					<div v-if="filters.period_type === 'Trimestrielle'" class="gl-field">
						<label>{{ __("Trimestre") }}</label>
						<select v-model="filters.quarter" class="gl-input" @change="refresh_active_view(true)">
							<option value="T1">T1</option>
							<option value="T2">T2</option>
							<option value="T3">T3</option>
							<option value="T4">T4</option>
						</select>
					</div>

					<template v-if="filters.period_type === 'Personnalisee'">
						<div class="gl-field">
							<label>{{ __("Du") }}</label>
							<input v-model="filters.from_date" type="date" class="gl-input" @change="refresh_active_view(true)" />
						</div>
						<div class="gl-field">
							<label>{{ __("Au") }}</label>
							<input v-model="filters.to_date" type="date" class="gl-input" @change="refresh_active_view(true)" />
						</div>
					</template>

					<div class="gl-field">
						<label>{{ __("Devise") }}</label>
						<select v-model="filters.devise" class="gl-input" @change="refresh_active_view(true)">
							<option value="">{{ __("Toutes") }}</option>
							<option v-for="c in options.currencies" :key="c" :value="c">{{ c }}</option>
						</select>
					</div>

					<div class="gl-field">
						<label>{{ __("Lettrage") }}</label>
						<select v-model="filters.lettrage" class="gl-input" @change="refresh_active_view(true)">
							<option value="Tous">{{ __("Tous") }}</option>
							<option value="Lettre">{{ __("Lettre") }}</option>
							<option value="Partiel">{{ __("Partiel") }}</option>
							<option value="Non lettre">{{ __("Non lettre") }}</option>
						</select>
					</div>

					<div class="gl-field">
						<label>{{ __("Piece comptable") }}</label>
						<select v-model="filters.has_piece" class="gl-input" @change="refresh_active_view(true)">
							<option value="Tous">{{ __("Toutes") }}</option>
							<option value="Avec">{{ __("Avec piece") }}</option>
							<option value="Sans">{{ __("Sans piece") }}</option>
						</select>
					</div>

					<div class="gl-field">
						<label>{{ __("Type Extrait") }}</label>
						<select v-model="filters.extract_type" class="gl-input" @change="refresh_active_view(true)">
							<option value="Tous les comptes">{{ __("Tous les comptes") }}</option>
							<option value="Compte">{{ __("Compte") }}</option>
							<option value="Intervalle des comptes">{{ __("Intervalle des comptes") }}</option>
							<option value="Saisie libre">{{ __("Saisie libre") }}</option>
							<option value="Comptes non soldes">{{ __("Comptes non soldes") }}</option>
						</select>
					</div>

					<div v-if="filters.extract_type === 'Compte'" class="gl-field gl-popover-anchor gl-rel">
						<label>{{ __("Compte") }}</label>
						<input
							v-model="filters.account"
							type="text"
							class="gl-input"
							:placeholder="__('N° ou nom du compte...')"
							@focus="active_account_picker = 'account'"
							@input="active_account_picker = 'account'; on_quick_filter_input()"
						/>
						<div v-if="active_account_picker === 'account'" class="gl-popover gl-popover-wide">
							<div class="gl-popover-scroll">
								<button
									v-for="acc in account_suggestions(filters.account)"
									:key="acc.value"
									type="button"
									class="gl-menu-item"
									@click="pick_account('account', acc)"
								>
									{{ acc.label }}
								</button>
							</div>
						</div>
					</div>

					<template v-if="filters.extract_type === 'Intervalle des comptes'">
						<div class="gl-field gl-popover-anchor gl-rel">
							<label>{{ __("Du compte") }}</label>
							<input
								v-model="filters.from_account"
								type="text"
								class="gl-input"
								:placeholder="__('Ex: 411')"
								@focus="active_account_picker = 'from_account'"
								@input="active_account_picker = 'from_account'; on_quick_filter_input()"
							/>
							<div v-if="active_account_picker === 'from_account'" class="gl-popover gl-popover-wide">
								<div class="gl-popover-scroll">
									<button
										v-for="acc in account_suggestions(filters.from_account)"
										:key="acc.value"
										type="button"
										class="gl-menu-item"
										@click="pick_account('from_account', acc)"
									>
										{{ acc.label }}
									</button>
								</div>
							</div>
						</div>
						<div class="gl-field gl-popover-anchor gl-rel">
							<label>{{ __("Au compte") }}</label>
							<input
								v-model="filters.to_account"
								type="text"
								class="gl-input"
								:placeholder="__('Ex: 434')"
								@focus="active_account_picker = 'to_account'"
								@input="active_account_picker = 'to_account'; on_quick_filter_input()"
							/>
							<div v-if="active_account_picker === 'to_account'" class="gl-popover gl-popover-wide">
								<div class="gl-popover-scroll">
									<button
										v-for="acc in account_suggestions(filters.to_account)"
										:key="acc.value"
										type="button"
										class="gl-menu-item"
										@click="pick_account('to_account', acc)"
									>
										{{ acc.label }}
									</button>
								</div>
							</div>
						</div>
					</template>

					<div v-if="filters.extract_type === 'Saisie libre'" class="gl-field">
						<label>{{ __("Saisie libre") }}</label>
						<input
							v-model="filters.saisie_libre"
							type="text"
							class="gl-input"
							:placeholder="__('Ex: 401, 411000, 512-531')"
							@input="on_quick_filter_input()"
						/>
					</div>
				</div>

				<!-- Active Context Strip -->
				<div class="gl-context-strip">
					<div class="gl-context-pills">
						<span v-if="data_state.period.from_date && data_state.period.to_date" class="gl-date-pill gl-mono">
							{{ fmt_date(data_state.period.from_date) }} → {{ fmt_date(data_state.period.to_date) }}
						</span>
						<span class="gl-summary-pill">
							<template v-if="options.accounts.length">
								<span class="gl-mono">{{ options.accounts.length }}</span> {{ __("comptes") }} ·
							</template>
							<span class="gl-mono">{{ data_state.total_count }}</span> {{ __("ecritures") }}
						</span>
					</div>
					<button type="button" class="gl-reset-link" @click="reset_filters">
						{{ __("Reinitialiser les filtres") }}
					</button>
				</div>
			</section>

			<!-- ── Main List View ──────────────────────────────────────────────── -->
			<template v-if="active_view === 'list'">
				<section class="gl-table-card">
					<!-- Table Top Bar -->
					<div class="gl-table-topbar">
						<div class="gl-table-title">
							<span>{{ __("Mouvements du Grand Livre") }}</span>
							<span class="gl-count-pill gl-mono">{{ data_state.total_count }}</span>
						</div>

						<div class="gl-popover-anchor gl-rel">
							<button
								type="button"
								class="gl-col-btn"
								@click.stop="columns_menu_open = !columns_menu_open"
							>
								<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="gl-btn-icon-muted">
									<rect x="3" y="3" width="18" height="18" rx="2" />
									<line x1="9" y1="3" x2="9" y2="21" />
									<line x1="15" y1="3" x2="15" y2="21" />
								</svg>
								<span>{{ __("Colonnes") }}</span>
							</button>
							<div v-if="columns_menu_open" class="gl-popover gl-popover-right" @click.stop>
								<div class="gl-popover-title">{{ __("Afficher / Masquer") }}</div>
								<label v-for="col in options.all_columns" :key="col" class="gl-check-row">
									<input
										type="checkbox"
										:checked="options.visible_columns.includes(col)"
										@change="toggle_column(col)"
									/>
									<span>{{ __(COLUMN_DEFS[col]?.label || col) }}</span>
								</label>
								<div class="gl-menu-divider"></div>
								<button type="button" class="gl-menu-item" @click="restore_default_columns">
									{{ __("Colonnes par defaut") }}
								</button>
							</div>
						</div>
					</div>

					<div class="gl-table-scroll">
						<table class="gl-table">
							<colgroup>
								<col
									v-for="col in rendered_columns"
									:key="col"
									:style="{ width: column_widths[col] }"
								/>
								<col class="gl-col-actions" />
							</colgroup>
							<thead>
								<tr class="gl-thead-labels">
									<th
										v-for="col in rendered_columns"
										:key="col"
										:class="{ 'gl-num': NUMERIC_COLUMNS.has(col), 'gl-center': col === 'lettrage' }"
									>
										<button
											v-if="SORTABLE_COLUMNS.has(col)"
											type="button"
											class="gl-sort-btn"
											:class="{ active: sort_by === col }"
											@click="toggle_sort(col)"
										>
											<span>{{ __(COLUMN_DEFS[col]?.label || col) }}</span>
											<span class="gl-sort-arrow">
												{{ sort_by === col ? (sort_dir === "asc" ? "↑" : "↓") : "↕" }}
											</span>
										</button>
										<span v-else class="gl-th-label">{{ __(COLUMN_DEFS[col]?.label || col) }}</span>
									</th>
									<th class="gl-th-actions gl-num">{{ __("Actions") }}</th>
								</tr>

								<tr class="gl-thead-filters">
									<th v-for="col in rendered_columns" :key="col">
										<div v-if="COLUMN_DEFS[col]?.placeholder" class="gl-th-filter">
											<input
												v-model="column_query[col]"
												type="text"
												class="gl-filter-input"
												:class="{ 'gl-num': NUMERIC_COLUMNS.has(col), 'gl-center': col === 'lettrage' }"
												:placeholder="__(COLUMN_DEFS[col].placeholder)"
												@input="on_quick_filter_input"
											/>
											<button
												v-if="column_query[col]"
												type="button"
												class="gl-clear-x"
												:title="__('Effacer')"
												@click="clear_quick_filter(col)"
											>
												&times;
											</button>
										</div>
									</th>
									<th class="gl-th-actions"></th>
								</tr>
							</thead>

							<tbody>
								<tr v-if="loading && !data_state.rows.length">
									<td :colspan="rendered_columns.length + 1" class="gl-empty-cell">
										{{ __("Chargement des ecritures...") }}
									</td>
								</tr>
								<tr v-else-if="!data_state.rows.length">
									<td :colspan="rendered_columns.length + 1" class="gl-empty-cell">
										{{ __("Aucune ecriture trouvee pour ces criteres.") }}
									</td>
								</tr>
								<template v-else>
									<tr v-if="data_state.opening_row" class="gl-row-opening">
										<td
											v-for="col in rendered_columns"
											:key="col"
											:class="{ 'gl-num gl-mono': NUMERIC_COLUMNS.has(col), 'gl-mono': col === 'account' }"
										>
											<template v-if="col === 'account'">{{ data_state.opening_row.account_display }}</template>
											<template v-else-if="col === 'libelle'">{{ data_state.opening_row.libelle }}</template>
											<template v-else-if="col === 'debit'">
												{{ data_state.opening_row.debit ? fmt(data_state.opening_row.debit) : "" }}
											</template>
											<template v-else-if="col === 'credit'">
												{{ data_state.opening_row.credit ? fmt(data_state.opening_row.credit) : "" }}
											</template>
											<template v-else-if="col === 'solde_progressif'">
												{{ fmt(data_state.opening_row.solde_progressif) }}
											</template>
										</td>
										<td></td>
									</tr>

									<tr
										v-for="row in data_state.rows"
										:key="row.name"
										class="gl-row"
										:class="{ 'gl-row-locked': row.declaration_cloture }"
										@dblclick="row.lock?.can_inspect && open_entry(row, 'inspect')"
									>
										<td
											v-for="col in rendered_columns"
											:key="col"
											:class="{ 'gl-num': NUMERIC_COLUMNS.has(col), 'gl-center': col === 'lettrage' }"
										>
											<template v-if="col === 'mvt'">
												<a
													v-if="row.source_entry_doctype && row.source_entry"
													href="#"
													class="gl-mvt-link gl-mono"
													@click.prevent="open_entry(row, 'inspect')"
												>
													{{ row.mvt || row.source_entry }}
												</a>
												<span v-else class="gl-mono gl-mvt-text">{{ row.mvt || "" }}</span>
											</template>

											<template v-else-if="col === 'journal'">
												<span v-if="row.journal" class="gl-jrn-pill gl-mono" :class="journal_badge_class(row.journal)">
													{{ row.journal }}
												</span>
											</template>

											<template v-else-if="col === 'account'">
												<span class="gl-cell-text gl-mono gl-account" :title="row.account_display">{{ row.account_display }}</span>
											</template>

											<template v-else-if="col === 'posting_date'">
												<span class="gl-mono gl-date">{{ fmt_date(row.posting_date) }}</span>
											</template>

											<template v-else-if="col === 'libelle'">
												<span class="gl-cell-wrap gl-libelle" :title="row.libelle">{{ row.libelle }}</span>
											</template>

											<template v-else-if="col === 'tresorerie'">
												<span v-if="row.tresorerie_libelle || row.tresorerie" class="gl-cell-text">
													{{ row.tresorerie_libelle || row.tresorerie }}
												</span>
												<span v-else class="gl-dash">—</span>
											</template>

											<template v-else-if="col === 'debit'">
												<span v-if="row.debit" class="gl-mono gl-debit">{{ fmt(row.debit) }}</span>
											</template>

											<template v-else-if="col === 'credit'">
												<span v-if="row.credit" class="gl-mono gl-credit">{{ fmt(row.credit) }}</span>
											</template>

											<template v-else-if="col === 'solde_progressif'">
												<span class="gl-mono" :class="row.solde_progressif < 0 ? 'gl-credit' : 'gl-debit'">
													{{ fmt(row.solde_progressif) }}
												</span>
											</template>

											<template v-else-if="col === 'lettrage'">
												<span
													v-if="row.lettrage"
													class="gl-lettrage-pill gl-mono"
													:class="row.lettrage_status === 'Partiel' ? 'gl-lettrage-partial' : 'gl-lettrage-full'"
												>
													{{ row.lettrage }}
												</span>
												<span v-else class="gl-dash">—</span>
											</template>

											<template v-else-if="col === 'ref_doc'">
												<span class="gl-mono gl-doc">{{ row.ref_doc || "" }}</span>
											</template>

											<template v-else-if="col === 'source_name'">
												<span class="gl-mono gl-doc">{{ row.source_name || "" }}</span>
											</template>

											<template v-else-if="col === 'owner'">
												{{ row.owner || "" }}
											</template>

											<template v-else-if="col === 'modified_by'">
												{{ row.modified_by || "" }}
											</template>
										</td>

										<td class="gl-actions-cell">
											<div class="gl-row-actions">
												<button
													type="button"
													class="gl-icon-btn gl-icon-lettrage"
													:title="__('Ouvrir Lettrage')"
													@click="open_lettrage(row)"
												>
													L
												</button>
												<button
													type="button"
													class="gl-icon-btn gl-icon-ghost"
													:disabled="!row.lock?.can_inspect"
													:title="__('Inspecter l\'ecriture')"
													@click="open_entry(row, 'inspect')"
												>
													<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
														<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
														<circle cx="12" cy="12" r="3" />
													</svg>
												</button>
												<button
													type="button"
													class="gl-icon-btn gl-icon-ghost"
													:disabled="!row.lock?.can_modify"
													:title="lock_tooltip(row)"
													@click="open_entry(row, 'modify')"
												>
													<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
														<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" />
													</svg>
												</button>
												<button
													type="button"
													class="gl-icon-btn gl-icon-ghost"
													:disabled="!row.has_document"
													:title="__('Voir le document')"
													@click="open_document(row)"
												>
													<svg viewBox="0 0 24 24" width="13.5" height="13.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
														<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
														<polyline points="14 2 14 8 20 8" />
													</svg>
												</button>
											</div>
										</td>
									</tr>
								</template>
							</tbody>
						</table>
					</div>

					<!-- Embedded Pagination Footer -->
					<div class="gl-pagination-bar">
						<div class="gl-pagination-left">
							<span class="gl-muted-lbl">{{ __("Lignes") }} :</span>
							<div class="gl-page-sizes">
								<button
									v-for="sz in PAGE_SIZES"
									:key="sz"
									type="button"
									class="gl-size-btn"
									:class="{ active: page_size === sz }"
									@click="change_page_size(sz)"
								>
									{{ sz }}
								</button>
							</div>
							<span class="gl-showing">
								{{ __("Showing {0} - {1} of {2} rows", [showing_range.start, showing_range.end, data_state.total_count]) }}
							</span>
						</div>

						<div v-if="data_state.total_count > 0" class="gl-page-btns">
							<button type="button" class="gl-page-btn" :disabled="data_state.page <= 1" @click="goto_page(1)">
								&laquo;
							</button>
							<button
								type="button"
								class="gl-page-btn"
								:disabled="data_state.page <= 1"
								@click="goto_page(data_state.page - 1)"
							>
								&lsaquo;
							</button>
							<template v-for="(item, idx) in page_buttons()" :key="`${item}-${idx}`">
								<span v-if="item === '...'" class="gl-page-ellipsis">&hellip;</span>
								<button
									v-else
									type="button"
									class="gl-page-btn"
									:class="{ active: item === data_state.page }"
									@click="goto_page(item)"
								>
									{{ item }}
								</button>
							</template>
							<button
								type="button"
								class="gl-page-btn"
								:disabled="data_state.page >= data_state.pages"
								@click="goto_page(data_state.page + 1)"
							>
								&rsaquo;
							</button>
							<button
								type="button"
								class="gl-page-btn"
								:disabled="data_state.page >= data_state.pages"
								@click="goto_page(data_state.pages)"
							>
								&raquo;
							</button>
						</div>
					</div>
				</section>

				<!-- ── Sticky Totals Footer ────────────────────────────────────────── -->
				<footer class="gl-bottom-bar">
					<div class="gl-status-group">
						<span class="gl-status-pill" :class="active_currency_kpi.balanced ? 'gl-status-ok' : 'gl-status-warn'">
							<span class="gl-status-dot"></span>
							<span>{{ active_currency_kpi.balanced ? __("Equilibre") : __("Non equilibre") }}</span>
						</span>
						<span class="gl-status-meta">
							{{ __("Grand Livre") }}<template v-if="period_context_label"> · {{ period_context_label }}</template>
						</span>
					</div>

					<div class="gl-kpi-group">
						<button
							v-if="data_state.totals_by_currency.length > 1"
							type="button"
							class="gl-page-btn"
							@click="
								selected_currency_idx =
									(selected_currency_idx - 1 + data_state.totals_by_currency.length) %
									data_state.totals_by_currency.length
							"
						>
							&lsaquo;
						</button>

						<div class="gl-kpi-pill gl-kpi-debit">
							<span class="gl-kpi-lbl">{{ __("Total Debit") }}</span>
							<span class="gl-kpi-val gl-mono">{{ fmt(active_currency_kpi.total_debit) }} {{ active_currency_kpi.devise }}</span>
						</div>
						<div class="gl-kpi-pill gl-kpi-credit">
							<span class="gl-kpi-lbl">{{ __("Total Credit") }}</span>
							<span class="gl-kpi-val gl-mono">{{ fmt(active_currency_kpi.total_credit) }} {{ active_currency_kpi.devise }}</span>
						</div>
						<div class="gl-kpi-pill" :class="active_currency_kpi.balanced ? 'gl-kpi-ok' : 'gl-kpi-warn'">
							<span class="gl-kpi-lbl">{{ __("Solde") }}</span>
							<span class="gl-kpi-val gl-mono">{{ fmt(active_currency_kpi.solde) }} {{ active_currency_kpi.devise }}</span>
						</div>

						<button
							v-if="data_state.totals_by_currency.length > 1"
							type="button"
							class="gl-page-btn"
							@click="selected_currency_idx = (selected_currency_idx + 1) % data_state.totals_by_currency.length"
						>
							&rsaquo;
						</button>
						<span v-if="data_state.totals_by_currency.length > 1" class="gl-cur-count gl-mono">
							{{ selected_currency_idx + 1 }}/{{ data_state.totals_by_currency.length }}
						</span>
					</div>
				</footer>
			</template>

			<!-- ── Embedded PDF / XLSX Document Views ─────────────────────────── -->
			<LedgerSheetGrid
				v-else-if="active_view === 'xlsx'"
				:filters="filters"
				:column-query="column_query"
				:reload-token="doc_reload_token"
				@download-xlsx="download_document('xlsx')"
				@open-entry="open_entry"
			/>

			<LedgerPdfView
				v-else
				:filters="filters"
				:column-query="column_query"
				:reload-token="doc_reload_token"
				@open-entry="open_entry"
				@download-pdf-fallback="download_document('pdf')"
			/>
		</template>
	</div>
</template>

<style scoped>
.gl-island {
	display: flex;
	flex-direction: column;
	gap: 12px;
	height: calc(100vh - var(--page-head-height, 48px) - 18px);
	min-height: 540px;
	padding: 2px 0 0;
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	color: #0f172a;
	-webkit-font-smoothing: antialiased;
}
.gl-mono {
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
	font-variant-numeric: tabular-nums;
}
.gl-spin {
	animation: gl-spin 0.8s linear infinite;
}
@keyframes gl-spin {
	from { transform: rotate(0deg); }
	to { transform: rotate(360deg); }
}

.gl-banner-err {
	background: #fef2f2;
	border: 1px solid #fecaca;
	color: #b91c1c;
	border-radius: 10px;
	padding: 9px 14px;
	font-size: 12.5px;
	font-weight: 500;
}
.gl-empty-context {
	background: #ffffff;
	border: 1px solid #e2e8f0;
	border-radius: 12px;
	padding: 48px 24px;
	text-align: center;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.gl-empty-icon {
	width: 44px;
	height: 44px;
	margin: 0 auto 12px;
	border-radius: 12px;
	background: #eff6ff;
	color: #1d4ed8;
	display: inline-flex;
	align-items: center;
	justify-content: center;
}
.gl-empty-title {
	font-size: 14px;
	font-weight: 600;
	color: #0f172a;
	margin-bottom: 4px;
}
.gl-empty-sub {
	font-size: 12.5px;
	color: #64748b;
}

/* ── Top Toolbar ─────────────────────────────────────────────────────────── */
.gl-toolbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
	background: #ffffff;
	border: 1px solid rgba(226, 232, 240, 0.95);
	border-radius: 12px;
	padding: 8px 14px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.gl-toolbar-left,
.gl-toolbar-right {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}

.gl-segmented {
	display: inline-flex;
	align-items: center;
	background: #f1f5f9;
	border: 1px solid #e2e8f0;
	border-radius: 8px;
	padding: 2px;
	gap: 2px;
}
.gl-seg-btn {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	border: 0;
	background: transparent;
	color: #64748b;
	font-size: 12px;
	font-weight: 500;
	padding: 5px 11px;
	border-radius: 6px;
	cursor: pointer;
	transition: background-color 0.15s ease, color 0.15s ease, box-shadow 0.15s ease;
}
.gl-seg-btn:hover {
	color: #0f172a;
}
.gl-seg-btn.active {
	background: #ffffff;
	color: #0f172a;
	font-weight: 600;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}

.gl-ctx-badge {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 3px 10px;
	border-radius: 999px;
	background: #f1f5f9;
	border: 1px solid #e2e8f0;
	font-size: 11px;
	font-weight: 500;
	color: #475569;
}
.gl-ctx-dot {
	width: 6px;
	height: 6px;
	border-radius: 999px;
	background: #10b981;
	flex-shrink: 0;
}

.gl-btn {
	height: 32px;
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 0 12px;
	border-radius: 8px;
	font-size: 12px;
	font-weight: 500;
	cursor: pointer;
	transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.gl-btn:disabled {
	opacity: 0.6;
	cursor: not-allowed;
}
.gl-btn-icon-muted {
	color: #64748b;
}
.gl-btn-outline {
	background: #ffffff;
	border: 1px solid #e2e8f0;
	color: #334155;
}
.gl-btn-outline:hover:not(:disabled) {
	background: #f8fafc;
	border-color: #cbd5e1;
}
.gl-btn-primary {
	background: #0f172a;
	border: 1px solid #0f172a;
	color: #ffffff;
	font-weight: 600;
	padding: 0 14px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.12);
}
.gl-btn-primary:hover:not(:disabled) {
	background: #1e293b;
	border-color: #1e293b;
}
.gl-filter-badge {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 18px;
	height: 18px;
	padding: 0 5px;
	border-radius: 999px;
	background: #eff6ff;
	color: #1d4ed8;
	border: 1px solid #bfdbfe;
	font-size: 10.5px;
	font-weight: 600;
}

/* ── Collapsible Filters Card ────────────────────────────────────────────── */
.gl-filters-card {
	background: #ffffff;
	border: 1px solid #e2e8f0;
	border-radius: 12px;
	padding: 14px 16px 12px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
.gl-filters-grid {
	display: grid;
	grid-template-columns: repeat(8, minmax(0, 1fr));
	gap: 10px 12px;
}
@media (max-width: 1320px) {
	.gl-filters-grid {
		grid-template-columns: repeat(4, minmax(0, 1fr));
	}
}
@media (max-width: 680px) {
	.gl-filters-grid {
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}
}
.gl-field {
	display: flex;
	flex-direction: column;
	gap: 4px;
	min-width: 0;
}
.gl-field label {
	font-size: 11px;
	font-weight: 600;
	color: #64748b;
	margin: 0;
	white-space: nowrap;
	overflow: hidden;
	text-overflow: ellipsis;
}
.gl-input {
	width: 100%;
	height: 34px;
	background: #ffffff;
	border: 1px solid #d1d5db;
	border-radius: 8px;
	padding: 0 10px;
	font-size: 12.5px;
	color: #0f172a;
	transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.gl-input:hover {
	border-color: #9ca3af;
}
.gl-input:focus {
	outline: none;
	border-color: #2563eb;
	box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12);
}
.gl-input-medium {
	font-weight: 500;
}
.gl-input-sm {
	height: 28px;
	font-size: 11.5px;
}
.gl-select-trigger {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 6px;
	text-align: left;
	cursor: pointer;
}
.gl-chevron {
	color: #64748b;
	flex-shrink: 0;
}
.gl-truncate {
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}
.gl-chip {
	background: #2563eb;
	color: #fff;
	font-size: 10px;
	font-weight: 600;
	border-radius: 999px;
	padding: 0 6px;
	line-height: 16px;
	flex-shrink: 0;
}

.gl-context-strip {
	margin-top: 12px;
	padding-top: 10px;
	border-top: 1px solid #f1f5f9;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	font-size: 11.5px;
	color: #64748b;
}
.gl-context-pills {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}
.gl-date-pill {
	display: inline-flex;
	align-items: center;
	padding: 2px 8px;
	border-radius: 6px;
	background: #eff6ff;
	color: #1d4ed8;
	border: 1px solid rgba(191, 219, 254, 0.85);
	font-weight: 500;
}
.gl-summary-pill {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	padding: 2px 9px;
	border-radius: 6px;
	background: #f1f5f9;
	color: #334155;
	font-weight: 500;
}
.gl-reset-link {
	border: 0;
	background: transparent;
	padding: 0;
	font-size: 11.5px;
	font-weight: 500;
	color: #64748b;
	cursor: pointer;
	transition: color 0.15s ease;
}
.gl-reset-link:hover {
	color: #2563eb;
}

/* ── Popovers ────────────────────────────────────────────────────────────── */
.gl-rel {
	position: relative;
}
.gl-popover {
	position: absolute;
	top: calc(100% + 6px);
	left: 0;
	z-index: 40;
	min-width: 210px;
	background: #ffffff;
	border: 1px solid #e2e8f0;
	border-radius: 10px;
	box-shadow: 0 10px 25px -5px rgba(15, 23, 42, 0.12), 0 4px 10px -6px rgba(15, 23, 42, 0.08);
	padding: 6px;
	display: flex;
	flex-direction: column;
	gap: 4px;
}
.gl-popover-right {
	left: auto;
	right: 0;
}
.gl-popover-wide {
	min-width: 268px;
}
.gl-popover-title {
	font-size: 10.5px;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.04em;
	color: #64748b;
	padding: 3px 8px;
}
.gl-popover-head {
	display: flex;
	align-items: center;
	gap: 6px;
}
.gl-popover-scroll {
	max-height: 220px;
	overflow-y: auto;
	display: flex;
	flex-direction: column;
	gap: 2px;
}
.gl-check-row {
	display: flex;
	align-items: center;
	gap: 7px;
	padding: 4px 8px;
	border-radius: 6px;
	font-size: 12px;
	color: #334155;
	cursor: pointer;
	margin: 0;
}
.gl-check-row:hover {
	background: #f1f5f9;
}
.gl-menu-item {
	border: 0;
	background: transparent;
	text-align: left;
	font-size: 12px;
	padding: 6px 8px;
	border-radius: 6px;
	color: #334155;
	cursor: pointer;
	width: 100%;
}
.gl-menu-item:hover {
	background: #f1f5f9;
	color: #0f172a;
}
.gl-menu-divider {
	height: 1px;
	background: #e2e8f0;
	margin: 2px 0;
}
.gl-link-btn {
	border: 0;
	background: transparent;
	color: #2563eb;
	font-size: 11px;
	font-weight: 500;
	cursor: pointer;
	flex-shrink: 0;
}

/* ── Main Table Card ─────────────────────────────────────────────────────── */
.gl-table-card {
	flex: 1 1 auto;
	min-height: 0;
	background: #ffffff;
	border: 1px solid #e2e8f0;
	border-radius: 12px;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	display: flex;
	flex-direction: column;
	overflow: hidden;
}
.gl-table-topbar {
	padding: 9px 14px;
	border-bottom: 1px solid #e2e8f0;
	background: rgba(248, 250, 252, 0.65);
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	flex-shrink: 0;
}
.gl-table-title {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	font-size: 12px;
	font-weight: 600;
	color: #334155;
}
.gl-count-pill {
	padding: 2px 8px;
	border-radius: 999px;
	background: #e2e8f0;
	color: #334155;
	font-size: 10.5px;
	font-weight: 600;
}
.gl-col-btn {
	height: 28px;
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 0 10px;
	border: 1px solid #e2e8f0;
	border-radius: 8px;
	background: #ffffff;
	color: #334155;
	font-size: 11.5px;
	font-weight: 500;
	cursor: pointer;
	transition: background-color 0.15s ease, border-color 0.15s ease;
}
.gl-col-btn:hover {
	background: #f8fafc;
	border-color: #cbd5e1;
}

.gl-table-scroll {
	flex: 1 1 auto;
	min-height: 0;
	overflow-y: auto;
	overflow-x: auto;
}
.gl-table-scroll::-webkit-scrollbar {
	width: 6px;
	height: 6px;
}
.gl-table-scroll::-webkit-scrollbar-track {
	background: transparent;
}
.gl-table-scroll::-webkit-scrollbar-thumb {
	background: #cbd5e1;
	border-radius: 99px;
}
.gl-table-scroll::-webkit-scrollbar-thumb:hover {
	background: #94a3b8;
}

.gl-table {
	width: 100%;
	min-width: 960px;
	table-layout: fixed;
	border-collapse: collapse;
	font-size: 12.5px;
}
.gl-col-actions {
	width: 124px;
}

.gl-thead-labels th {
	position: sticky;
	top: 0;
	z-index: 11;
	height: 34px;
	box-sizing: border-box;
	background: #f8fafc;
	border-bottom: 1px solid #e2e8f0;
	padding: 8px;
	text-align: left;
	font-size: 10.5px;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.05em;
	color: #64748b;
	white-space: nowrap;
	overflow: hidden;
	text-overflow: ellipsis;
}
.gl-thead-filters th {
	position: sticky;
	top: 34px;
	z-index: 10;
	background: #ffffff;
	border-bottom: 1px solid #e2e8f0;
	padding: 6px;
	overflow: hidden;
}

.gl-sort-btn {
	border: 0;
	background: transparent;
	padding: 0;
	font: inherit;
	letter-spacing: inherit;
	text-transform: inherit;
	color: #64748b;
	display: inline-flex;
	align-items: center;
	gap: 4px;
	cursor: pointer;
	max-width: 100%;
	overflow: hidden;
	text-overflow: ellipsis;
}
.gl-sort-btn:hover {
	color: #0f172a;
}
.gl-sort-btn.active {
	color: #2563eb;
}
.gl-sort-arrow {
	font-size: 10.5px;
	color: #cbd5e1;
}
.gl-sort-btn.active .gl-sort-arrow {
	color: #2563eb;
}
.gl-th-label {
	max-width: 100%;
	overflow: hidden;
	text-overflow: ellipsis;
}
.gl-th-filter {
	position: relative;
	display: flex;
	align-items: center;
}
.gl-filter-input {
	width: 100%;
	height: 28px;
	padding: 0 20px 0 7px;
	font-size: 11px;
	font-weight: 400;
	border: 1px solid #e2e8f0;
	border-radius: 6px;
	background: #f8fafc;
	color: #0f172a;
	transition: border-color 0.15s ease, background-color 0.15s ease;
}
.gl-filter-input:focus {
	outline: none;
	background: #ffffff;
	border-color: #2563eb;
}
.gl-filter-input::placeholder {
	color: #94a3b8;
}
.gl-clear-x {
	position: absolute;
	right: 4px;
	border: 0;
	background: transparent;
	color: #94a3b8;
	cursor: pointer;
	font-size: 13px;
	line-height: 1;
	padding: 0 2px;
}
.gl-clear-x:hover {
	color: #475569;
}
.gl-th-actions {
	width: 124px;
	padding-right: 10px !important;
}

.gl-table tbody td {
	border-bottom: 1px solid #f1f5f9;
	padding: 9px 8px;
	vertical-align: middle;
	white-space: nowrap;
	overflow: hidden;
	text-overflow: ellipsis;
}
.gl-row {
	transition: background-color 0.12s ease;
}
.gl-row:hover {
	background: rgba(239, 246, 255, 0.45);
}
.gl-row-opening td {
	background: #f8fafc;
	color: #64748b;
	font-style: italic;
}
.gl-row-locked {
	background: rgba(245, 158, 11, 0.05);
}
.gl-empty-cell {
	text-align: center;
	padding: 44px 16px !important;
	color: #94a3b8;
	font-size: 12.5px;
}
.gl-num {
	text-align: right !important;
	font-variant-numeric: tabular-nums;
}
.gl-center {
	text-align: center !important;
}
.gl-cell-text {
	display: block;
	max-width: 100%;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}
.gl-cell-wrap {
	display: block;
	max-width: 100%;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}
.gl-account {
	font-size: 12px;
	font-weight: 500;
	color: #1e293b;
}
.gl-date {
	color: #475569;
}
.gl-libelle {
	color: #334155;
}
.gl-doc {
	color: #334155;
}
.gl-dash {
	color: #cbd5e1;
}

.gl-mvt-link {
	color: #2563eb;
	font-weight: 600;
	text-decoration: none;
}
.gl-mvt-link:hover {
	text-decoration: underline;
}
.gl-mvt-text {
	color: #334155;
	font-weight: 600;
}

/* Journal Badges */
.gl-jrn-pill {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 32px;
	padding: 2px 7px;
	border-radius: 6px;
	font-size: 10.5px;
	font-weight: 600;
	border: 1px solid #e2e8f0;
}
.gl-jrn-OD,
.gl-jrn-default {
	background: #f8fafc;
	color: #475569;
	border-color: #e2e8f0;
}
.gl-jrn-AC {
	background: #eff6ff;
	color: #1d4ed8;
	border-color: #bfdbfe;
}
.gl-jrn-BQ {
	background: #ecfdf5;
	color: #047857;
	border-color: #a7f3d0;
}
.gl-jrn-ATB {
	background: #f5f3ff;
	color: #6d28d9;
	border-color: #ddd6fe;
}
.gl-jrn-VT {
	background: #fffbeb;
	color: #b45309;
	border-color: #fde68a;
}
.gl-jrn-CA {
	background: #ecfeff;
	color: #0e7490;
	border-color: #a5f3fc;
}

.gl-debit {
	font-weight: 600;
	color: #047857;
}
.gl-credit {
	font-weight: 600;
	color: #be123c;
}

.gl-lettrage-pill {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	padding: 2px 7px;
	border-radius: 6px;
	font-size: 10.5px;
	font-weight: 600;
}
.gl-lettrage-full {
	background: #f5f3ff;
	color: #6d28d9;
	border: 1px solid #ddd6fe;
}
.gl-lettrage-partial {
	background: #fffbeb;
	color: #b45309;
	border: 1px solid #fde68a;
}

/* Row Actions */
.gl-actions-cell {
	text-align: right;
	overflow: visible !important;
	text-overflow: clip !important;
	padding: 6px 10px 6px 4px !important;
}
.gl-row-actions {
	display: inline-flex;
	align-items: center;
	gap: 3px;
}
.gl-icon-btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	width: 24px;
	height: 24px;
	border-radius: 6px;
	border: 1px solid #e2e8f0;
	background: #ffffff;
	color: #334155;
	cursor: pointer;
	padding: 0;
	transition: background-color 0.12s ease, border-color 0.12s ease, color 0.12s ease;
}
.gl-icon-ghost {
	border-color: transparent;
	background: transparent;
	color: #64748b;
}
.gl-icon-ghost:hover:not(:disabled) {
	background: #f1f5f9;
	color: #0f172a;
}
.gl-icon-lettrage {
	font-weight: 700;
	font-size: 10.5px;
}
.gl-icon-lettrage:hover:not(:disabled) {
	background: #f5f3ff;
	border-color: #c4b5fd;
	color: #6d28d9;
}
.gl-icon-btn:disabled {
	opacity: 0.3;
	cursor: not-allowed;
}

/* ── Embedded Pagination Footer ──────────────────────────────────────────── */
.gl-pagination-bar {
	padding: 9px 14px;
	background: rgba(248, 250, 252, 0.75);
	border-top: 1px solid #e2e8f0;
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
	font-size: 12px;
	color: #475569;
	flex-shrink: 0;
}
.gl-pagination-left {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 8px;
}
.gl-muted-lbl {
	color: #94a3b8;
}
.gl-page-sizes,
.gl-page-btns {
	display: inline-flex;
	align-items: center;
	gap: 4px;
}
.gl-size-btn {
	border: 0;
	background: transparent;
	color: #475569;
	border-radius: 6px;
	padding: 3px 8px;
	font-size: 12px;
	cursor: pointer;
	transition: background-color 0.12s ease, color 0.12s ease;
}
.gl-size-btn:hover {
	background: #e2e8f0;
	color: #0f172a;
}
.gl-size-btn.active {
	background: #0f172a;
	color: #ffffff;
	font-weight: 600;
}
.gl-page-btn {
	min-width: 28px;
	height: 28px;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	border: 1px solid #e2e8f0;
	background: #ffffff;
	color: #475569;
	border-radius: 6px;
	padding: 0 6px;
	font-size: 12px;
	cursor: pointer;
	transition: background-color 0.12s ease, border-color 0.12s ease;
}
.gl-page-btn:hover:not(:disabled) {
	background: #f1f5f9;
	border-color: #cbd5e1;
}
.gl-page-btn.active {
	background: #0f172a;
	border-color: #0f172a;
	color: #ffffff;
	font-weight: 600;
}
.gl-page-btn:disabled {
	opacity: 0.4;
	cursor: not-allowed;
}
.gl-showing {
	color: #94a3b8;
	font-size: 11.5px;
	margin-left: 4px;
}
.gl-cur-count {
	color: #64748b;
	font-size: 11px;
}
.gl-page-ellipsis {
	padding: 0 4px;
	color: #94a3b8;
}

/* ── Sticky Totals Footer ────────────────────────────────────────────────── */
.gl-bottom-bar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	background: rgba(255, 255, 255, 0.96);
	backdrop-filter: blur(8px);
	border: 1px solid #e2e8f0;
	border-radius: 12px;
	padding: 10px 16px;
	box-shadow: 0 -2px 12px rgba(15, 23, 42, 0.04);
	flex-shrink: 0;
}
.gl-status-group {
	display: flex;
	align-items: center;
	gap: 10px;
	font-size: 12px;
}
.gl-status-pill {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	padding: 4px 10px;
	border-radius: 999px;
	font-size: 11.5px;
	font-weight: 600;
	border: 1px solid transparent;
}
.gl-status-dot {
	width: 6px;
	height: 6px;
	border-radius: 999px;
}
.gl-status-ok {
	background: #ecfdf5;
	color: #047857;
	border-color: #a7f3d0;
}
.gl-status-ok .gl-status-dot {
	background: #10b981;
}
.gl-status-warn {
	background: #fffbeb;
	color: #b45309;
	border-color: #fde68a;
}
.gl-status-warn .gl-status-dot {
	background: #f59e0b;
}
.gl-status-meta {
	color: #94a3b8;
	font-size: 12px;
}

.gl-kpi-group {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 10px;
}
.gl-kpi-pill {
	display: inline-flex;
	align-items: center;
	gap: 8px;
	padding: 6px 12px;
	border-radius: 8px;
	border: 1px solid transparent;
}
.gl-kpi-lbl {
	font-size: 10px;
	font-weight: 600;
	text-transform: uppercase;
	letter-spacing: 0.05em;
}
.gl-kpi-val {
	font-size: 13px;
	font-weight: 700;
	line-height: 1.2;
}
.gl-kpi-debit {
	background: rgba(236, 253, 245, 0.8);
	border-color: rgba(167, 243, 208, 0.85);
}
.gl-kpi-debit .gl-kpi-lbl {
	color: #047857;
}
.gl-kpi-debit .gl-kpi-val {
	color: #065f46;
}
.gl-kpi-credit {
	background: rgba(255, 241, 242, 0.8);
	border-color: rgba(254, 205, 211, 0.85);
}
.gl-kpi-credit .gl-kpi-lbl {
	color: #be123c;
}
.gl-kpi-credit .gl-kpi-val {
	color: #9f1239;
}
.gl-kpi-ok {
	background: rgba(239, 246, 255, 0.8);
	border-color: rgba(191, 219, 254, 0.85);
}
.gl-kpi-ok .gl-kpi-lbl {
	color: #1d4ed8;
}
.gl-kpi-ok .gl-kpi-val {
	color: #1e40af;
}
.gl-kpi-warn {
	background: rgba(255, 247, 237, 0.9);
	border-color: rgba(254, 215, 170, 0.9);
}
.gl-kpi-warn .gl-kpi-lbl {
	color: #c2410c;
}
.gl-kpi-warn .gl-kpi-val {
	color: #9a3412;
}

.gl-btn-icon-only {
	width: 32px;
	padding: 0;
	justify-content: center;
	color: #475569;
}

/* ── Theme Tokens (inherited by PDF & XLSX views) ────────────────────────── */
.gl-island {
	--gl-canvas-bg: transparent;
	--gl-surface: #ffffff;
	--gl-surface-alt: rgba(248, 250, 252, 0.75);
	--gl-surface-head: #f8fafc;
	--gl-surface-track: #f1f5f9;
	--gl-surface-hover: rgba(239, 246, 255, 0.45);
	--gl-border: #e2e8f0;
	--gl-border-input: #d1d5db;
	--gl-divider: #f1f5f9;
	--gl-text: #0f172a;
	--gl-text-secondary: #334155;
	--gl-text-muted: #64748b;
	--gl-text-faint: #94a3b8;
	--gl-dash: #cbd5e1;
	--gl-stage-bg: #e2e8f0;
	--gl-sheet-stage-bg: #f1f5f9;
	--gl-badge-pdf-bg: #fef2f2;
	--gl-badge-pdf-fg: #b91c1c;
	--gl-badge-pdf-bd: #fecaca;
	--gl-badge-xls-bg: #ecfdf5;
	--gl-badge-xls-fg: #047857;
	--gl-badge-xls-bd: #bbf7d0;
}

.gl-island.gl-dark,
:global([data-theme="dark"]) .gl-island {
	--gl-canvas-bg: #020617;
	--gl-surface: #0f172a;
	--gl-surface-alt: rgba(15, 23, 42, 0.92);
	--gl-surface-head: #111c30;
	--gl-surface-track: #1e293b;
	--gl-surface-hover: rgba(59, 130, 246, 0.11);
	--gl-border: #243044;
	--gl-border-input: #334155;
	--gl-divider: #1e293b;
	--gl-text: #f1f5f9;
	--gl-text-secondary: #cbd5e1;
	--gl-text-muted: #94a3b8;
	--gl-text-faint: #64748b;
	--gl-dash: #475569;
	--gl-stage-bg: #0b1220;
	--gl-sheet-stage-bg: #0b1220;
	--gl-badge-pdf-bg: rgba(239, 68, 68, 0.14);
	--gl-badge-pdf-fg: #fca5a5;
	--gl-badge-pdf-bd: rgba(248, 113, 113, 0.35);
	--gl-badge-xls-bg: rgba(16, 185, 129, 0.14);
	--gl-badge-xls-fg: #6ee7b7;
	--gl-badge-xls-bd: rgba(52, 211, 153, 0.35);

	background: var(--gl-canvas-bg);
	color: var(--gl-text);
	padding: 10px;
	border-radius: 14px;
	color-scheme: dark;
}

.gl-island.gl-dark .gl-toolbar,
.gl-island.gl-dark .gl-filters-card,
.gl-island.gl-dark .gl-table-card,
.gl-island.gl-dark .gl-empty-context,
.gl-island.gl-dark .gl-popover,
:global([data-theme="dark"]) .gl-island .gl-toolbar,
:global([data-theme="dark"]) .gl-island .gl-filters-card,
:global([data-theme="dark"]) .gl-island .gl-table-card,
:global([data-theme="dark"]) .gl-island .gl-empty-context,
:global([data-theme="dark"]) .gl-island .gl-popover {
	background: var(--gl-surface);
	border-color: var(--gl-border);
	color: var(--gl-text);
	box-shadow: 0 2px 10px rgba(0, 0, 0, 0.32);
}

.gl-island.gl-dark .gl-bottom-bar,
:global([data-theme="dark"]) .gl-island .gl-bottom-bar {
	background: rgba(15, 23, 42, 0.96);
	border-color: var(--gl-border);
	box-shadow: 0 -2px 14px rgba(0, 0, 0, 0.35);
}

.gl-island.gl-dark .gl-segmented,
.gl-island.gl-dark .gl-ctx-badge,
.gl-island.gl-dark .gl-summary-pill,
.gl-island.gl-dark .gl-count-pill,
:global([data-theme="dark"]) .gl-island .gl-segmented,
:global([data-theme="dark"]) .gl-island .gl-ctx-badge,
:global([data-theme="dark"]) .gl-island .gl-summary-pill,
:global([data-theme="dark"]) .gl-island .gl-count-pill {
	background: var(--gl-surface-track);
	border-color: var(--gl-border-input);
	color: var(--gl-text-secondary);
}
.gl-island.gl-dark .gl-seg-btn,
:global([data-theme="dark"]) .gl-island .gl-seg-btn {
	color: var(--gl-text-muted);
}
.gl-island.gl-dark .gl-seg-btn:hover,
:global([data-theme="dark"]) .gl-island .gl-seg-btn:hover {
	color: var(--gl-text);
}
.gl-island.gl-dark .gl-seg-btn.active,
:global([data-theme="dark"]) .gl-island .gl-seg-btn.active {
	background: #334155;
	color: #f8fafc;
	box-shadow: 0 1px 2px rgba(0, 0, 0, 0.4);
}

.gl-island.gl-dark .gl-btn-outline,
.gl-island.gl-dark .gl-col-btn,
.gl-island.gl-dark .gl-page-btn,
.gl-island.gl-dark .gl-icon-btn:not(.gl-icon-ghost),
:global([data-theme="dark"]) .gl-island .gl-btn-outline,
:global([data-theme="dark"]) .gl-island .gl-col-btn,
:global([data-theme="dark"]) .gl-island .gl-page-btn,
:global([data-theme="dark"]) .gl-island .gl-icon-btn:not(.gl-icon-ghost) {
	background: var(--gl-surface-track);
	border-color: var(--gl-border-input);
	color: var(--gl-text-secondary);
}
.gl-island.gl-dark .gl-btn-outline:hover:not(:disabled),
.gl-island.gl-dark .gl-col-btn:hover,
.gl-island.gl-dark .gl-page-btn:hover:not(:disabled),
.gl-island.gl-dark .gl-size-btn:hover,
:global([data-theme="dark"]) .gl-island .gl-btn-outline:hover:not(:disabled),
:global([data-theme="dark"]) .gl-island .gl-col-btn:hover,
:global([data-theme="dark"]) .gl-island .gl-page-btn:hover:not(:disabled),
:global([data-theme="dark"]) .gl-island .gl-size-btn:hover {
	background: #334155;
	border-color: #475569;
	color: #f8fafc;
}
.gl-island.gl-dark .gl-btn-icon-only,
.gl-island.gl-dark .gl-btn-icon-muted,
:global([data-theme="dark"]) .gl-island .gl-btn-icon-only,
:global([data-theme="dark"]) .gl-island .gl-btn-icon-muted {
	color: #cbd5e1;
}
.gl-island.gl-dark .gl-btn-primary,
.gl-island.gl-dark .gl-size-btn.active,
.gl-island.gl-dark .gl-page-btn.active,
:global([data-theme="dark"]) .gl-island .gl-btn-primary,
:global([data-theme="dark"]) .gl-island .gl-size-btn.active,
:global([data-theme="dark"]) .gl-island .gl-page-btn.active {
	background: #2563eb;
	border-color: #2563eb;
	color: #ffffff;
}
.gl-island.gl-dark .gl-btn-primary:hover:not(:disabled),
:global([data-theme="dark"]) .gl-island .gl-btn-primary:hover:not(:disabled) {
	background: #3b82f6;
	border-color: #3b82f6;
}
.gl-island.gl-dark .gl-filter-badge,
.gl-island.gl-dark .gl-date-pill,
:global([data-theme="dark"]) .gl-island .gl-filter-badge,
:global([data-theme="dark"]) .gl-island .gl-date-pill {
	background: rgba(59, 130, 246, 0.16);
	border-color: rgba(96, 165, 250, 0.35);
	color: #93c5fd;
}

.gl-island.gl-dark .gl-field label,
.gl-island.gl-dark .gl-reset-link,
.gl-island.gl-dark .gl-popover-title,
.gl-island.gl-dark .gl-empty-sub,
.gl-island.gl-dark .gl-status-meta,
.gl-island.gl-dark .gl-showing,
.gl-island.gl-dark .gl-muted-lbl,
.gl-island.gl-dark .gl-cur-count,
:global([data-theme="dark"]) .gl-island .gl-field label,
:global([data-theme="dark"]) .gl-island .gl-reset-link,
:global([data-theme="dark"]) .gl-island .gl-popover-title,
:global([data-theme="dark"]) .gl-island .gl-empty-sub,
:global([data-theme="dark"]) .gl-island .gl-status-meta,
:global([data-theme="dark"]) .gl-island .gl-showing,
:global([data-theme="dark"]) .gl-island .gl-muted-lbl,
:global([data-theme="dark"]) .gl-island .gl-cur-count {
	color: var(--gl-text-muted);
}
.gl-island.gl-dark .gl-reset-link:hover,
:global([data-theme="dark"]) .gl-island .gl-reset-link:hover {
	color: #60a5fa;
}
.gl-island.gl-dark .gl-input,
.gl-island.gl-dark .gl-filter-input,
:global([data-theme="dark"]) .gl-island .gl-input,
:global([data-theme="dark"]) .gl-island .gl-filter-input {
	background: #1e293b;
	border-color: #334155;
	color: #f1f5f9;
	color-scheme: dark;
}
.gl-island.gl-dark .gl-input:hover,
:global([data-theme="dark"]) .gl-island .gl-input:hover {
	border-color: #475569;
}
.gl-island.gl-dark .gl-input:focus,
.gl-island.gl-dark .gl-filter-input:focus,
:global([data-theme="dark"]) .gl-island .gl-input:focus,
:global([data-theme="dark"]) .gl-island .gl-filter-input:focus {
	background: #0f172a;
	border-color: #3b82f6;
	box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.22);
}
.gl-island.gl-dark .gl-filter-input::placeholder,
:global([data-theme="dark"]) .gl-island .gl-filter-input::placeholder {
	color: #64748b;
}
.gl-island.gl-dark .gl-context-strip,
.gl-island.gl-dark .gl-menu-divider,
:global([data-theme="dark"]) .gl-island .gl-context-strip,
:global([data-theme="dark"]) .gl-island .gl-menu-divider {
	border-color: var(--gl-divider);
}
.gl-island.gl-dark .gl-check-row,
.gl-island.gl-dark .gl-menu-item,
:global([data-theme="dark"]) .gl-island .gl-check-row,
:global([data-theme="dark"]) .gl-island .gl-menu-item {
	color: var(--gl-text-secondary);
}
.gl-island.gl-dark .gl-check-row:hover,
.gl-island.gl-dark .gl-menu-item:hover,
:global([data-theme="dark"]) .gl-island .gl-check-row:hover,
:global([data-theme="dark"]) .gl-island .gl-menu-item:hover {
	background: #1e293b;
	color: #f8fafc;
}

.gl-island.gl-dark .gl-table-topbar,
.gl-island.gl-dark .gl-pagination-bar,
:global([data-theme="dark"]) .gl-island .gl-table-topbar,
:global([data-theme="dark"]) .gl-island .gl-pagination-bar {
	background: #111c30;
	border-color: var(--gl-border);
	color: var(--gl-text-secondary);
}
.gl-island.gl-dark .gl-table-title,
.gl-island.gl-dark .gl-empty-title,
:global([data-theme="dark"]) .gl-island .gl-table-title,
:global([data-theme="dark"]) .gl-island .gl-empty-title {
	color: var(--gl-text);
}
.gl-island.gl-dark .gl-thead-labels th,
:global([data-theme="dark"]) .gl-island .gl-thead-labels th {
	background: #111c30;
	border-bottom-color: var(--gl-border);
	color: #94a3b8;
}
.gl-island.gl-dark .gl-thead-filters th,
:global([data-theme="dark"]) .gl-island .gl-thead-filters th {
	background: #0f172a;
	border-bottom-color: var(--gl-border);
}
.gl-island.gl-dark .gl-sort-btn,
:global([data-theme="dark"]) .gl-island .gl-sort-btn {
	color: #94a3b8;
}
.gl-island.gl-dark .gl-sort-btn:hover,
:global([data-theme="dark"]) .gl-island .gl-sort-btn:hover {
	color: #f1f5f9;
}
.gl-island.gl-dark .gl-sort-btn.active,
.gl-island.gl-dark .gl-sort-btn.active .gl-sort-arrow,
:global([data-theme="dark"]) .gl-island .gl-sort-btn.active,
:global([data-theme="dark"]) .gl-island .gl-sort-btn.active .gl-sort-arrow {
	color: #60a5fa;
}
.gl-island.gl-dark .gl-sort-arrow,
:global([data-theme="dark"]) .gl-island .gl-sort-arrow {
	color: #475569;
}

.gl-island.gl-dark .gl-table tbody td,
:global([data-theme="dark"]) .gl-island .gl-table tbody td {
	border-bottom-color: #1e293b;
	color: #cbd5e1;
}
.gl-island.gl-dark .gl-row:hover,
:global([data-theme="dark"]) .gl-island .gl-row:hover {
	background: var(--gl-surface-hover);
}
.gl-island.gl-dark .gl-row-opening td,
:global([data-theme="dark"]) .gl-island .gl-row-opening td {
	background: #111c30;
	color: #94a3b8;
}
.gl-island.gl-dark .gl-row-locked,
:global([data-theme="dark"]) .gl-island .gl-row-locked {
	background: rgba(245, 158, 11, 0.08);
}
.gl-island.gl-dark .gl-account,
.gl-island.gl-dark .gl-mvt-text,
:global([data-theme="dark"]) .gl-island .gl-account,
:global([data-theme="dark"]) .gl-island .gl-mvt-text {
	color: #e2e8f0;
}
.gl-island.gl-dark .gl-date,
.gl-island.gl-dark .gl-libelle,
.gl-island.gl-dark .gl-doc,
:global([data-theme="dark"]) .gl-island .gl-date,
:global([data-theme="dark"]) .gl-island .gl-libelle,
:global([data-theme="dark"]) .gl-island .gl-doc {
	color: #cbd5e1;
}
.gl-island.gl-dark .gl-dash,
:global([data-theme="dark"]) .gl-island .gl-dash {
	color: #475569;
}
.gl-island.gl-dark .gl-mvt-link,
:global([data-theme="dark"]) .gl-island .gl-mvt-link {
	color: #60a5fa;
}
.gl-island.gl-dark .gl-debit,
:global([data-theme="dark"]) .gl-island .gl-debit {
	color: #34d399;
}
.gl-island.gl-dark .gl-credit,
:global([data-theme="dark"]) .gl-island .gl-credit {
	color: #fb7185;
}
.gl-island.gl-dark .gl-size-btn,
:global([data-theme="dark"]) .gl-island .gl-size-btn {
	color: #94a3b8;
}
.gl-island.gl-dark .gl-icon-ghost,
:global([data-theme="dark"]) .gl-island .gl-icon-ghost {
	color: #94a3b8;
}
.gl-island.gl-dark .gl-icon-ghost:hover:not(:disabled),
:global([data-theme="dark"]) .gl-island .gl-icon-ghost:hover:not(:disabled) {
	background: #1e293b;
	color: #f1f5f9;
}
.gl-island.gl-dark .gl-icon-lettrage:hover:not(:disabled),
:global([data-theme="dark"]) .gl-island .gl-icon-lettrage:hover:not(:disabled) {
	background: rgba(139, 92, 246, 0.2);
	border-color: rgba(167, 139, 250, 0.5);
	color: #c4b5fd;
}

.gl-island.gl-dark .gl-jrn-OD,
.gl-island.gl-dark .gl-jrn-default,
:global([data-theme="dark"]) .gl-island .gl-jrn-OD,
:global([data-theme="dark"]) .gl-island .gl-jrn-default {
	background: #1e293b;
	color: #cbd5e1;
	border-color: #334155;
}
.gl-island.gl-dark .gl-jrn-AC,
:global([data-theme="dark"]) .gl-island .gl-jrn-AC {
	background: rgba(59, 130, 246, 0.16);
	color: #93c5fd;
	border-color: rgba(96, 165, 250, 0.35);
}
.gl-island.gl-dark .gl-jrn-BQ,
:global([data-theme="dark"]) .gl-island .gl-jrn-BQ {
	background: rgba(16, 185, 129, 0.15);
	color: #6ee7b7;
	border-color: rgba(52, 211, 153, 0.35);
}
.gl-island.gl-dark .gl-jrn-ATB,
.gl-island.gl-dark .gl-lettrage-full,
:global([data-theme="dark"]) .gl-island .gl-jrn-ATB,
:global([data-theme="dark"]) .gl-island .gl-lettrage-full {
	background: rgba(139, 92, 246, 0.16);
	color: #c4b5fd;
	border-color: rgba(167, 139, 250, 0.35);
}
.gl-island.gl-dark .gl-jrn-VT,
.gl-island.gl-dark .gl-lettrage-partial,
:global([data-theme="dark"]) .gl-island .gl-jrn-VT,
:global([data-theme="dark"]) .gl-island .gl-lettrage-partial {
	background: rgba(245, 158, 11, 0.15);
	color: #fcd34d;
	border-color: rgba(251, 191, 36, 0.35);
}
.gl-island.gl-dark .gl-jrn-CA,
:global([data-theme="dark"]) .gl-island .gl-jrn-CA {
	background: rgba(6, 182, 212, 0.15);
	color: #67e8f9;
	border-color: rgba(34, 211, 238, 0.35);
}

.gl-island.gl-dark .gl-status-ok,
:global([data-theme="dark"]) .gl-island .gl-status-ok {
	background: rgba(16, 185, 129, 0.14);
	color: #6ee7b7;
	border-color: rgba(52, 211, 153, 0.32);
}
.gl-island.gl-dark .gl-status-warn,
:global([data-theme="dark"]) .gl-island .gl-status-warn {
	background: rgba(245, 158, 11, 0.14);
	color: #fcd34d;
	border-color: rgba(251, 191, 36, 0.32);
}
.gl-island.gl-dark .gl-kpi-debit,
:global([data-theme="dark"]) .gl-island .gl-kpi-debit {
	background: rgba(16, 185, 129, 0.12);
	border-color: rgba(52, 211, 153, 0.3);
}
.gl-island.gl-dark .gl-kpi-debit .gl-kpi-lbl,
.gl-island.gl-dark .gl-kpi-debit .gl-kpi-val,
:global([data-theme="dark"]) .gl-island .gl-kpi-debit .gl-kpi-lbl,
:global([data-theme="dark"]) .gl-island .gl-kpi-debit .gl-kpi-val {
	color: #6ee7b7;
}
.gl-island.gl-dark .gl-kpi-credit,
:global([data-theme="dark"]) .gl-island .gl-kpi-credit {
	background: rgba(244, 63, 94, 0.12);
	border-color: rgba(251, 113, 133, 0.3);
}
.gl-island.gl-dark .gl-kpi-credit .gl-kpi-lbl,
.gl-island.gl-dark .gl-kpi-credit .gl-kpi-val,
:global([data-theme="dark"]) .gl-island .gl-kpi-credit .gl-kpi-lbl,
:global([data-theme="dark"]) .gl-island .gl-kpi-credit .gl-kpi-val {
	color: #fda4af;
}
.gl-island.gl-dark .gl-kpi-ok,
:global([data-theme="dark"]) .gl-island .gl-kpi-ok {
	background: rgba(59, 130, 246, 0.14);
	border-color: rgba(96, 165, 250, 0.32);
}
.gl-island.gl-dark .gl-kpi-ok .gl-kpi-lbl,
.gl-island.gl-dark .gl-kpi-ok .gl-kpi-val,
:global([data-theme="dark"]) .gl-island .gl-kpi-ok .gl-kpi-lbl,
:global([data-theme="dark"]) .gl-island .gl-kpi-ok .gl-kpi-val {
	color: #93c5fd;
}
.gl-island.gl-dark .gl-kpi-warn,
:global([data-theme="dark"]) .gl-island .gl-kpi-warn {
	background: rgba(249, 115, 22, 0.14);
	border-color: rgba(251, 146, 60, 0.32);
}
.gl-island.gl-dark .gl-kpi-warn .gl-kpi-lbl,
.gl-island.gl-dark .gl-kpi-warn .gl-kpi-val,
:global([data-theme="dark"]) .gl-island .gl-kpi-warn .gl-kpi-lbl,
:global([data-theme="dark"]) .gl-island .gl-kpi-warn .gl-kpi-val {
	color: #fdba74;
}
.gl-island.gl-dark .gl-table-scroll::-webkit-scrollbar-thumb,
:global([data-theme="dark"]) .gl-island .gl-table-scroll::-webkit-scrollbar-thumb {
	background: #334155;
}
.gl-island.gl-dark .gl-table-scroll::-webkit-scrollbar-thumb:hover,
:global([data-theme="dark"]) .gl-island .gl-table-scroll::-webkit-scrollbar-thumb:hover {
	background: #475569;
}
.gl-island.gl-dark .gl-banner-err,
:global([data-theme="dark"]) .gl-island .gl-banner-err {
	background: rgba(239, 68, 68, 0.14);
	border-color: rgba(248, 113, 113, 0.35);
	color: #fca5a5;
}
.gl-island.gl-dark .gl-empty-icon,
:global([data-theme="dark"]) .gl-island .gl-empty-icon {
	background: rgba(59, 130, 246, 0.16);
	color: #60a5fa;
}
</style>

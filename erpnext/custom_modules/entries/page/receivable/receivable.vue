<!-- Receivable Transaction — Frappe UI island page for the Entries doctypes.

     Routes (props.route / props.query):
       - /app/receivable                     → list of this doctype's entries
       - /app/receivable/creation            → new entry (optional query params
         source_doctype, source_name, date_operation, ref_doc, journal)
       - /app/receivable/modify/<MVT>        → edit a saved entry
       - /app/receivable/inspect/<MVT>       → read-only view
       - /app/receivable/<MVT>               → redirected to inspect
     Three modes share one screen: creation and modify are editable, inspect
     is fully read-only (no model buttons, no save, no delete). The
     Entreprise/Exercice never come from the client: the controller takes them
     from the accounting context on before_insert, get_list is scoped
     server-side (SCOPED_DOCTYPES), and the third-party rule + the
     can_modify / existence / context checks come from entries.api.open_entry.

     The payable island is the same code with different constants — shared
     components (entry_lines_grid, totals_footer, model_dialogs) exist as
     identical copies in both page folders (toolchain rule, bd3ffc3cab). -->
<script setup>
import { computed, onErrorCaptured, onMounted, onUnmounted, ref, watch } from "vue";
import { Badge, Button, FormControl } from "frappe-ui";

import DocumentViewer from "./document_viewer.vue";
import EntryLinesGrid from "./entry_lines_grid.vue";
import ModelDialogs from "./model_dialogs.vue";
import TotalsFooter from "./totals_footer.vue";

// ── page constants (the only difference between the two islands) ─────────────
const DOCTYPE = "Receivable Transaction";
const PAGE = "receivable";
const TITLE = "Receivable Transaction";
const DEFAULT_JOURNAL = "VT";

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

const METHOD = "erpnext.custom_modules.entries.api";
const PAGE_SIZE = 50;

// ── helpers ──────────────────────────────────────────────────────────────────
function context_obj() {
	return window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
}
function context_entreprise() {
	return context_obj()?.entreprise || "";
}
function context_exercice() {
	return context_obj()?.exercice || "";
}
function context_headline() {
	const ctx = context_obj() || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
}

// frappe.xcall rejects with r?.message, which is undefined for server-thrown
// errors (those are already surfaced by the standard error dialog).
function extract_error(error) {
	if (typeof error === "string" && error) return error;
	if (error && typeof error === "object") {
		if (error.message) return String(error.message);
		if (error._server_messages) {
			try {
				const messages =
					typeof error._server_messages === "string"
						? JSON.parse(error._server_messages)
						: error._server_messages;
				const text = (messages || [])
					.map((m) => (typeof m === "string" ? JSON.parse(m)?.message : m?.message))
					.filter(Boolean)
					.join(" · ");
				if (text) return text;
			} catch {
				// fall through
			}
		}
		if (error.exc) return String(error.exc).split("\n").pop();
	}
	return __("Une erreur est survenue — voir le message d'erreur affiché.");
}

// A render error inside the island blanks it silently otherwise; captured here
// the message shows on the page itself (same pattern as plan_comptable).
const render_error = ref(null);
onErrorCaptured((error, instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── routing: list / creation / modify / inspect ──────────────────────────────
const mode = computed(() => {
	if (!props.route?.length) return "list";
	const head = props.route[0];
	if (head === "creation" || head === "modify" || head === "inspect") return head;
	return "redirect";
});
const record_name = computed(() =>
	mode.value === "modify" || mode.value === "inspect" ? props.route?.[1] || "" : ""
);

// ── list mode ────────────────────────────────────────────────────────────────
const entries = ref([]);
const entries_loading = ref(false);
const total_rows = ref(0);
const page = ref(1);
const list_search = ref("");
const list_journal = ref("all");
const date_from = ref("");
const date_to = ref("");

const journal_options = ref([]);

function list_filters() {
	const filters = { entreprise: context_entreprise(), exercice: context_exercice() };
	if (list_journal.value !== "all") filters.journal = list_journal.value;
	if (date_from.value && date_to.value) {
		filters.date_operation = ["between", [date_from.value, date_to.value]];
	} else if (date_from.value) {
		filters.date_operation = [">=", date_from.value];
	} else if (date_to.value) {
		filters.date_operation = ["<=", date_to.value];
	}
	return filters;
}

async function load_entries() {
	if (!context_entreprise() || !context_exercice()) return;
	entries_loading.value = true;
	try {
		const filters = list_filters();
		const args = {
			doctype: DOCTYPE,
			fields: ["name", "date_operation", "journal", "ref_doc", "libelle", "total_debit", "total_credit", "status"],
			filters,
			order_by: "creation desc",
			limit_start: (page.value - 1) * PAGE_SIZE,
			limit_page_length: PAGE_SIZE,
		};
		const term = list_search.value.trim();
		if (term) {
			args.or_filters = [
				["name", "like", `%${term}%`],
				["ref_doc", "like", `%${term}%`],
				["libelle", "like", `%${term}%`],
			];
		}
		entries.value = await frappe.xcall("frappe.client.get_list", args);
		// this frappe rejects SQL functions as strings in SELECT: counts go
		// through the dict syntax ({'COUNT': '*', 'as': ...})
		const count_args = { doctype: DOCTYPE, fields: [{ COUNT: "name", as: "n" }], filters };
		if (term) count_args.or_filters = args.or_filters;
		const counted = await frappe.xcall("frappe.client.get_list", count_args);
		total_rows.value = (counted && counted[0] && counted[0].n) || 0;
		if (total_rows.value && page.value > total_pages.value) {
			page.value = total_pages.value;
			entries.value = await frappe.xcall("frappe.client.get_list", args);
		}
	} finally {
		entries_loading.value = false;
	}
}

const total_pages = computed(() => Math.max(1, Math.ceil(total_rows.value / PAGE_SIZE)));
const range_label = computed(() => {
	if (!total_rows.value) return "";
	const start = (page.value - 1) * PAGE_SIZE + 1;
	const end = Math.min(page.value * PAGE_SIZE, total_rows.value);
	return `${start}–${end} sur ${total_rows.value}`;
});

function go_to_page(target) {
	if (target < 1 || target > total_pages.value || target === page.value) return;
	page.value = target;
	load_entries();
}

function open_entry(row) {
	frappe.set_route(PAGE, "inspect", row.name);
}
function new_entry() {
	frappe.set_route(PAGE, "creation");
}

let search_timer = null;
function on_search_input() {
	if (search_timer) clearTimeout(search_timer);
	search_timer = setTimeout(() => {
		page.value = 1;
		load_entries();
	}, 300);
}

function on_list_filter_change() {
	page.value = 1;
	load_entries();
}

const has_active_filters = computed(() =>
	Boolean(list_search.value.trim() || list_journal.value !== "all" || date_from.value || date_to.value)
);

function clear_list_filters() {
	list_search.value = "";
	list_journal.value = "all";
	date_from.value = "";
	date_to.value = "";
	page.value = 1;
	load_entries();
}

// ── form mode ────────────────────────────────────────────────────────────────
const empty_row = () => ({ account: "", libelle: "", fact: "", tresorerie: "", debit: "", credit: "" });

const doc = ref(null);
const loading_doc = ref(false);
const status = ref("Brouillon");
const party_rule = ref({ prefix: "", side: "", label: "" });
const source_attachment = ref("");
const saving = ref(false);
const deleting = ref(false);
const form_error = ref(null);
const page_error = ref(null);
const can_modify = ref(false);
const model_dialogs_ref = ref(null);

const is_inspect = computed(() => mode.value === "inspect");
const editable = computed(() => mode.value !== "inspect");
const is_new = computed(() => mode.value === "creation");
const has_source = computed(() => Boolean(doc.value?.source_doctype && doc.value?.source_name));
const show_tresorerie = computed(() => Boolean(Number(frappe.boot?.axeane_context?.flux_tresorerie_autorise)));

// ── split-view scanned document viewer state ─────────────────────────────────
const SPLIT_STORAGE_KEY = "axeane_entries_split_pct";
function load_saved_split_pct() {
	try {
		const raw = parseFloat(window.localStorage?.getItem(SPLIT_STORAGE_KEY));
		if (Number.isFinite(raw)) return Math.max(28, Math.min(65, raw));
	} catch (_e) {}
	return 46;
}
const viewer_collapsed = ref(false);
const split_pct = ref(load_saved_split_pct());
const is_resizing = ref(false);
const split_container_ref = ref(null);
const is_desktop = ref(typeof window !== "undefined" ? window.innerWidth >= 1024 : true);
const show_split_viewer = computed(() =>
	Boolean(has_source.value && source_attachment.value && !viewer_collapsed.value)
);

function update_viewport_mode() {
	is_desktop.value = typeof window !== "undefined" ? window.innerWidth >= 1024 : true;
}

function on_resize_move(event) {
	if (!is_resizing.value || !split_container_ref.value) return;
	const rect = split_container_ref.value.getBoundingClientRect();
	if (!rect.width) return;
	const pct = ((event.clientX - rect.left) / rect.width) * 100;
	split_pct.value = Math.max(28, Math.min(65, Math.round(pct * 10) / 10));
}

function stop_resize() {
	if (!is_resizing.value) return;
	is_resizing.value = false;
	window.removeEventListener("mousemove", on_resize_move);
	window.removeEventListener("mouseup", stop_resize);
	try {
		window.localStorage?.setItem(SPLIT_STORAGE_KEY, String(split_pct.value));
	} catch (_e) {}
}

function start_resize(event) {
	if (event.button !== 0) return;
	event.preventDefault();
	is_resizing.value = true;
	window.addEventListener("mousemove", on_resize_move);
	window.addEventListener("mouseup", stop_resize);
}

const status_theme_for = (s) => (s === "Comptabilise" ? "green" : "orange");
const status_label_for = (s) => (s === "Comptabilise" ? "Comptabilise" : "Brouillon");
const status_theme = computed(() => status_theme_for(status.value));
const status_label = computed(() => status_label_for(status.value));

const panel_title = computed(() => {
	if (is_inspect.value) return doc.value?.mvt || record_name.value;
	if (mode.value === "modify") return doc.value?.mvt || record_name.value;
	return doc.value?.mvt || __("Nouvelle écriture");
});

const currency_options = ref([]);

async function load_journal_and_devise_options() {
	const journals = await frappe.xcall("frappe.client.get_list", {
		doctype: "Journal",
		fields: ["name"],
		limit_page_length: 0,
	});
	journal_options.value = (journals || []).map((j) => ({ label: j.name, value: j.name }));
	const currencies = await frappe.xcall("frappe.client.get_list", {
		doctype: "Currency",
		fields: ["name"],
		limit_page_length: 0,
	});
	currency_options.value = (currencies || []).map((c) => ({ label: c.name, value: c.name }));
}

async function load_attachment() {
	source_attachment.value = "";
	if (!has_source.value) return;
	const r = await frappe.xcall("frappe.client.get_value", {
		doctype: doc.value.source_doctype,
		filters: { name: doc.value.source_name },
		fieldname: "attachment",
	});
	source_attachment.value = (r && r.attachment) || "";
}

// ── init (creation / modify / inspect) ───────────────────────────────────────
async function init_new() {
	form_error.value = null;
	page_error.value = null;
	can_modify.value = true;
	status.value = "Brouillon";
	source_attachment.value = "";
	viewer_collapsed.value = false;
	const q = props.query || {};
	const source_doctype = q.source_doctype || "";
	const source_name = q.source_name || "";
	if (source_doctype && source_name) {
		// a source that already has an entry redirects to its modify/inspect
		// view instead of opening a second form (one entry per document)
		const target = await frappe
			.xcall(`${METHOD}.open_entry`, {
				entry_doctype: DOCTYPE,
				mode: "auto",
				source_doctype,
				source_name,
			})
			.catch((error) => {
				page_error.value = [extract_error(error)];
				return null;
			});
		if (!target) return;
		if (target.mode !== "creation") {
			frappe.show_alert({
				message: __("This document already has an entry; opening it."),
				indicator: "orange",
			});
			frappe.set_route(...target.route);
			return;
		}
	}
	doc.value = {
		doctype: DOCTYPE,
		date_operation: q.date_operation || frappe.datetime.get_today(),
		journal: q.journal || DEFAULT_JOURNAL,
		devise: "TND",
		mvt: "",
		ref_doc: q.ref_doc || "",
		libelle: "",
		apply_libelle_to_lines: 0,
		source_doctype,
		source_name,
		lines: [empty_row(), empty_row()],
	};
	await load_defaults();
}

async function init_record(name, head) {
	form_error.value = null;
	page_error.value = null;
	viewer_collapsed.value = false;
	loading_doc.value = true;
	try {
		// the resolver enforces existence, permissions and the context match,
		// and reports whether the exercice still allows modification
		const target = await frappe.xcall(`${METHOD}.open_entry`, {
			entry_doctype: DOCTYPE,
			mode: head,
			name,
		});
		can_modify.value = Boolean(target?.can_modify);
		const loaded = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
		doc.value = {
			doctype: DOCTYPE,
			name: loaded.name,
			date_operation: loaded.date_operation || frappe.datetime.get_today(),
			journal: loaded.journal || DEFAULT_JOURNAL,
			devise: loaded.devise || "TND",
			mvt: loaded.mvt || "",
			ref_doc: loaded.ref_doc || "",
			libelle: loaded.libelle || "",
			apply_libelle_to_lines: loaded.apply_libelle_to_lines ? 1 : 0,
			source_doctype: loaded.source_doctype || "",
			source_name: loaded.source_name || "",
			lines: (loaded.lines || []).map((line) => ({
				account: line.account || "",
				libelle: line.libelle || "",
				fact: line.fact || "",
				tresorerie: line.tresorerie || "",
				debit: line.debit,
				credit: line.credit,
			})),
		};
		status.value = loaded.status || "Brouillon";
		await load_defaults();
	} catch (error) {
		doc.value = null;
		can_modify.value = false;
		page_error.value = [extract_error(error)];
	} finally {
		loading_doc.value = false;
	}
}

/** New-form prefill and modify/inspect rule + attachment loads — the same
 * data the classic bundle's load_entry_defaults fetches, through the same
 * api.py. Model lines only ever land on a creation form. */
async function load_defaults() {
	const source_doctype = doc.value.source_doctype || "";
	const source_name = doc.value.source_name || "";
	const defaults = await frappe.xcall(`${METHOD}.get_entry_defaults`, {
		entry_doctype: DOCTYPE,
		source_doctype,
		source_name,
	});
	party_rule.value = {
		prefix: defaults.tiers_prefix || "",
		side: defaults.tiers_side || "",
		label: defaults.tiers_label || "",
	};
	if (defaults.mvt && !doc.value.mvt) doc.value.mvt = defaults.mvt;
	if (!doc.value.ref_doc && defaults.ref_doc) doc.value.ref_doc = defaults.ref_doc;
	if (defaults.attachment) source_attachment.value = defaults.attachment;
	else await load_attachment();

	const is_releve_vente = source_doctype === "Releve Vente" && source_name;
	if (is_releve_vente && mode.value === "creation") {
		const result = await frappe.xcall(`${METHOD}.get_model_lines`, {
			source_doctype,
			source_name,
			journal: doc.value.journal || "",
		});
		if ((result.lines || []).length) apply_model_lines(result.lines);
		if ((result.warnings || []).length) {
			frappe.msgprint({
				title: __("Operations without a model"),
				message:
					__("No Journal Model matched these operations; enter their lines manually:") +
					"<br>" +
					frappe.utils.escape_html(result.warnings.join(", ")),
				indicator: "orange",
			});
		}
	} else if (mode.value === "creation" && (defaults.lines || []).length && !doc.value.lines.some((l) => l.account)) {
		apply_model_lines(defaults.lines);
	}
}

function apply_model_lines(lines) {
	doc.value.lines = (lines || []).map((line) => ({
		account: line.account || "",
		libelle: line.libelle || "",
		fact: line.fact || "",
		tresorerie: "",
		debit: flt(line.debit),
		credit: flt(line.credit),
	}));
}

// ── apply libelle to all lines (live, while checked) ─────────────────────────
watch(
	() => [doc.value?.libelle, doc.value?.apply_libelle_to_lines],
	([libelle, apply]) => {
		if (apply && libelle) {
			(doc.value?.lines || []).forEach((line) => {
				line.libelle = libelle;
			});
		}
	}
);

// ── save / delete ────────────────────────────────────────────────────────────
function build_payload() {
	return {
		doctype: DOCTYPE,
		date_operation: doc.value.date_operation,
		journal: doc.value.journal,
		devise: doc.value.devise || "TND",
		ref_doc: doc.value.ref_doc || "",
		libelle: doc.value.libelle || "",
		apply_libelle_to_lines: doc.value.apply_libelle_to_lines ? 1 : 0,
		source_doctype: doc.value.source_doctype || "",
		source_name: doc.value.source_name || "",
		// never entreprise / exercice / mvt / status: the controller owns them
		lines: (doc.value.lines || [])
			.filter((line) => line.account || flt(line.debit) || flt(line.credit))
			.map((line) => ({
				account: line.account,
				libelle: line.libelle || "",
				fact: line.fact || "",
				tresorerie: line.tresorerie || "",
				debit: flt(line.debit),
				credit: flt(line.credit),
			})),
	};
}

async function save_entry() {
	if (!doc.value) return;
	form_error.value = null;
	saving.value = true;
	try {
		let saved;
		if (is_new.value) {
			saved = await frappe.xcall("frappe.client.insert", { doc: build_payload() });
		} else {
			saved = await frappe.xcall("frappe.client.save", { doc: { ...build_payload(), name: doc.value.name } });
		}
		frappe.show_alert({ message: __("Entry posted to the ledger."), indicator: "green" });
		if (is_new.value && saved?.name) {
			// a fresh creation continues in modify mode
			frappe.set_route(PAGE, "modify", saved.name);
		} else {
			status.value = saved?.status || "Comptabilise";
		}
	} catch (error) {
		form_error.value = [extract_error(error)];
	} finally {
		saving.value = false;
	}
}

function delete_entry() {
	if (!doc.value?.name) return;
	frappe.confirm(__("Supprimer l'ecriture {0} ?", [doc.value.name]), async () => {
		deleting.value = true;
		try {
			await frappe.xcall("frappe.client.delete", { doctype: DOCTYPE, name: doc.value.name });
			frappe.show_alert({ message: __("Ecriture supprimee."), indicator: "green" });
			frappe.set_route(PAGE, {});
		} catch (error) {
			form_error.value = [extract_error(error)];
		} finally {
			deleting.value = false;
		}
	});
}

function open_source() {
	if (has_source.value) {
		frappe.set_route("Form", doc.value.source_doctype, doc.value.source_name);
	}
}

function go_back() {
	frappe.set_route(PAGE, {});
}

// ── boot & route reactions ───────────────────────────────────────────────────
onMounted(async () => {
	update_viewport_mode();
	window.addEventListener("resize", update_viewport_mode);
	await load_journal_and_devise_options();
});

onUnmounted(() => {
	window.removeEventListener("resize", update_viewport_mode);
	stop_resize();
});

// Navigating between list and form keeps the list state
watch(
	() => props.route,
	(route) => {
		if (!route?.length) {
			emit("title", __(TITLE));
			load_entries();
			return;
		}
		const head = route[0];
		if (head === "creation") {
			emit("title", `${__(TITLE)} · ${__("Création")}`);
			init_new();
			return;
		}
		if (head === "modify" || head === "inspect") {
			if (!route[1]) {
				page_error.value = [__("Cette route demande le numéro d'une ecriture.")];
				emit("title", __(TITLE));
				return;
			}
			const word = head === "modify" ? "Modification" : "Consultation";
			emit("title", `${__(TITLE)} · ${__(word)} ${route[1]}`);
			init_record(route[1], head);
			return;
		}
		// /app/receivable/<MVT> without a mode: the inspect view
		frappe.set_route(PAGE, "inspect", head);
	},
	{ immediate: true }
);

const DARK_MODE_KEY = "gl_entries_dark_mode";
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

function journal_badge_class(code) {
	const j = String(code || "").trim().toUpperCase();
	if (["AC", "BQ", "ATB", "OD", "VT", "CA"].includes(j)) return `et-jrn-${j}`;
	return "et-jrn-default";
}

const TN_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});
function fmt_tn(val) {
	return TN_FMT.format(flt(val));
}

const list_kpi_debit = computed(() =>
	entries.value.reduce((sum, r) => sum + flt(r.total_debit), 0)
);
const list_kpi_credit = computed(() =>
	entries.value.reduce((sum, r) => sum + flt(r.total_credit), 0)
);
const list_all_balanced = computed(() =>
	entries.value.every((r) => Math.abs(flt(r.total_debit) - flt(r.total_credit)) < 0.001)
);
</script>

<template>
	<div
		class="entries-island h-full"
		:class="[
			dark_mode ? 'entries-dark' : '',
			mode !== 'list' && show_split_viewer && is_desktop ? 'overflow-hidden' : 'overflow-y-auto',
			is_resizing ? 'select-none' : '',
		]"
	>
		<!-- Render error captured within the island -->
		<div v-if="render_error" class="mx-auto w-full max-w-[1440px] px-5 pt-4">
			<pre class="et-err-box whitespace-pre-wrap rounded-xl p-3.5 text-[13px]">{{ render_error }}</pre>
		</div>

		<!-- List mode -->
		<div v-if="mode === 'list'" class="min-h-full">
			<!-- Sticky top control bar -->
			<header class="et-header sticky top-0 z-20">
				<div class="mx-auto flex h-14 w-full max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6">
					<div class="flex min-w-0 items-center gap-3">
						<div class="et-brand-icon flex size-8 shrink-0 items-center justify-center rounded-lg">
							<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
								<polyline points="14 2 14 8 20 8" />
								<line x1="8" y1="13" x2="16" y2="13" />
								<line x1="8" y1="17" x2="14" y2="17" />
							</svg>
						</div>
						<div class="flex min-w-0 items-center gap-2 text-sm">
							<h1 class="et-strong truncate text-[15px] font-semibold tracking-tight">{{ __(TITLE) }}</h1>
							<span
								v-if="!entries_loading && total_rows > 0"
								class="et-pill-neutral rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold"
							>
								{{ total_rows }}
							</span>
							<span
								v-if="context_headline()"
								class="et-ctx-pill hidden shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium md:inline-flex"
							>
								<span class="size-1.5 rounded-full bg-emerald-500"></span>
								{{ context_headline() }}
							</span>
						</div>
					</div>

					<div class="flex shrink-0 items-center gap-2">
						<button
							type="button"
							class="et-btn et-btn-outline et-btn-icon"
							:title="dark_mode ? __('Mode clair') : __('Mode sombre')"
							:aria-label="dark_mode ? __('Mode clair') : __('Mode sombre')"
							@click="toggle_dark_mode"
						>
							<svg v-if="dark_mode" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<circle cx="12" cy="12" r="4" />
								<path d="M12 2v2" /><path d="M12 20v2" />
								<path d="m4.93 4.93 1.41 1.41" /><path d="m17.66 17.66 1.41 1.41" />
								<path d="M2 12h2" /><path d="M20 12h2" />
								<path d="m6.34 17.66-1.41 1.41" /><path d="m19.07 4.93-1.41 1.41" />
							</svg>
							<svg v-else viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
							</svg>
						</button>

						<button type="button" class="et-btn et-btn-primary" @click="new_entry">
							<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2">
								<line x1="12" y1="5" x2="12" y2="19" />
								<line x1="5" y1="12" x2="19" y2="12" />
							</svg>
							<span>{{ __("Nouvelle écriture") }}</span>
						</button>
					</div>
				</div>
			</header>

			<!-- Content area -->
			<main class="mx-auto max-w-[1440px] space-y-4 px-4 py-5 pb-16 sm:px-6">
				<!-- No context entreprise/exercice -->
				<div v-if="!context_entreprise() || !context_exercice()" class="et-card rounded-xl p-10 text-center">
					<h3 class="et-strong text-[15px] font-semibold">
						{{ __("Choisissez une entreprise et un exercice dans le contexte comptable") }}
					</h3>
					<p class="et-lbl mx-auto mt-1.5 max-w-sm text-[13px]">
						{{ __("Les ecritures suivent l'entreprise et l'exercice du contexte comptable.") }}
					</p>
				</div>

				<template v-else>
					<!-- KPI Strip -->
					<div class="grid grid-cols-2 gap-3.5 lg:grid-cols-4">
						<div class="et-card rounded-xl p-4">
							<div class="et-lbl text-[11px] font-medium">{{ __("Écritures affichées") }}</div>
							<div class="et-strong mt-1 font-mono text-[20px] font-bold tabular-nums">{{ entries.length }}</div>
							<div class="et-faint mt-0.5 text-[10.5px]">{{ __("sur") }} {{ total_rows }} {{ __("au total") }}</div>
						</div>
						<div class="et-card rounded-xl p-4">
							<div class="et-lbl text-[11px] font-medium">{{ __("Total Débit (page)") }}</div>
							<div class="et-debit mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(list_kpi_debit) }}</div>
							<div class="et-faint mt-0.5 text-[10.5px]">TND</div>
						</div>
						<div class="et-card rounded-xl p-4">
							<div class="et-lbl text-[11px] font-medium">{{ __("Total Crédit (page)") }}</div>
							<div class="et-credit mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(list_kpi_credit) }}</div>
							<div class="et-faint mt-0.5 text-[10.5px]">TND</div>
						</div>
						<div class="et-card rounded-xl p-4">
							<div class="et-lbl text-[11px] font-medium">{{ __("Statut global") }}</div>
							<div class="mt-1.5 flex items-center gap-1.5">
								<span
									class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[12px] font-semibold"
									:class="list_all_balanced ? 'et-badge-ok' : 'et-badge-warn'"
								>
									<span class="size-1.5 rounded-full" :class="list_all_balanced ? 'bg-emerald-500' : 'bg-amber-500'"></span>
									{{ list_all_balanced ? __("100% Équilibré") : __("À vérifier") }}
								</span>
							</div>
							<div class="et-faint mt-1 text-[10.5px]">{{ list_all_balanced ? __("Aucun écart détecté") : __("Écart détecté sur la page") }}</div>
						</div>
					</div>

					<!-- Filter Bar + Table Card -->
					<div class="et-card overflow-hidden rounded-xl">
						<div class="et-card-bar flex flex-wrap items-center gap-2.5 p-3.5">
							<div class="relative min-w-[210px] flex-1">
								<svg class="et-faint pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
									<circle cx="11" cy="11" r="8" />
									<path d="m21 21-4.3-4.3" />
								</svg>
								<input
									v-model="list_search"
									type="search"
									:placeholder="__('Rechercher MVT, réf ou libellé...')"
									class="et-input w-full pl-9"
									@input="on_search_input"
								/>
							</div>

							<select
								v-model="list_journal"
								class="et-input w-auto min-w-[155px]"
								@change="on_list_filter_change"
							>
								<option value="all">{{ __("Journal : tous") }}</option>
								<option v-for="j in journal_options" :key="j.value" :value="j.value">{{ j.label }}</option>
							</select>

							<div class="flex items-center gap-1.5">
								<input
									v-model="date_from"
									type="date"
									class="et-input w-[144px] font-mono text-[12px]"
									@change="on_list_filter_change"
								/>
								<span class="et-faint">→</span>
								<input
									v-model="date_to"
									type="date"
									class="et-input w-[144px] font-mono text-[12px]"
									@change="on_list_filter_change"
								/>
							</div>

							<button
								v-if="has_active_filters"
								type="button"
								class="et-btn-ghost h-9 rounded-lg px-3 text-[12px] font-medium transition-colors"
								@click="clear_list_filters"
							>
								{{ __("Réinitialiser") }}
							</button>
						</div>

						<div class="overflow-x-auto">
							<table class="w-full min-w-[780px] border-collapse text-left">
								<thead>
									<tr class="et-grid-head">
										<th class="px-4 py-2.5 text-[10.5px] font-semibold uppercase tracking-wider">{{ __("MVT") }}</th>
										<th class="px-3 py-2.5 text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Date Opération") }}</th>
										<th class="px-3 py-2.5 text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Journal") }}</th>
										<th class="px-3 py-2.5 text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Ref / N°doc") }}</th>
										<th class="px-3 py-2.5 text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Libellé") }}</th>
										<th class="px-3 py-2.5 text-end text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Tot Débit") }}</th>
										<th class="px-3 py-2.5 text-end text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Tot Crédit") }}</th>
										<th class="px-4 py-2.5 text-end text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Status") }}</th>
									</tr>
								</thead>
								<tbody class="et-grid-body text-[12.5px]">
									<template v-if="entries_loading">
										<tr v-for="i in 6" :key="i">
											<td v-for="j in 8" :key="j" class="px-3.5 py-3">
												<div class="et-skeleton h-4 w-3/4 animate-pulse rounded" />
											</td>
										</tr>
									</template>
									<template v-else-if="entries.length">
										<tr
											v-for="row in entries"
											:key="row.name"
											class="et-grid-row cursor-pointer transition-colors"
											@click="open_entry(row)"
										>
											<td class="et-link whitespace-nowrap px-4 py-2.5 font-mono font-semibold">
												{{ row.name }}
											</td>
											<td class="et-lbl whitespace-nowrap px-3 py-2.5 font-mono text-[12px]">
												{{ row.date_operation || "—" }}
											</td>
											<td class="px-3 py-2.5">
												<span v-if="row.journal" class="et-jrn-badge" :class="journal_badge_class(row.journal)">
													{{ row.journal }}
												</span>
												<span v-else class="et-faint">—</span>
											</td>
											<td class="et-strong px-3 py-2.5 font-mono font-medium">
												{{ row.ref_doc || "—" }}
											</td>
											<td class="et-lbl max-w-[300px] truncate px-3 py-2.5" :title="row.libelle || ''">
												{{ row.libelle || "—" }}
											</td>
											<td class="et-strong px-3 py-2.5 text-end font-mono font-medium tabular-nums">
												{{ fmt_tn(row.total_debit) }}
											</td>
											<td class="et-strong px-3 py-2.5 text-end font-mono font-medium tabular-nums">
												{{ fmt_tn(row.total_credit) }}
											</td>
											<td class="px-4 py-2.5 text-end">
												<span
													class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
													:class="row.status === 'Comptabilise' ? 'et-badge-ok' : 'et-badge-warn'"
												>
													<span class="size-1.5 rounded-full" :class="row.status === 'Comptabilise' ? 'bg-emerald-500' : 'bg-amber-500'"></span>
													{{ status_label_for(row.status) }}
												</span>
											</td>
										</tr>
									</template>
									<template v-else>
										<tr>
											<td colspan="8" class="px-6 py-12 text-center">
												<p class="et-strong text-[13.5px] font-semibold">{{ __("Aucun résultat") }}</p>
												<p class="et-lbl mt-1 text-[12px]">{{ __("Aucune écriture ne correspond aux filtres actifs.") }}</p>
											</td>
										</tr>
									</template>
								</tbody>
							</table>
						</div>

						<div v-if="!entries_loading && total_rows > 0" class="et-card-foot flex items-center justify-between px-4 py-2.5">
							<span class="et-lbl text-[12px]">{{ range_label }}</span>
							<div class="flex items-center gap-1.5">
								<button type="button" class="et-btn et-btn-outline h-7 px-2.5 text-[11.5px]" :disabled="page <= 1" @click="go_to_page(page - 1)">
									{{ __("Précédent") }}
								</button>
								<button type="button" class="et-btn et-btn-outline h-7 px-2.5 text-[11.5px]" :disabled="page >= total_pages" @click="go_to_page(page + 1)">
									{{ __("Suivant") }}
								</button>
							</div>
						</div>
					</div>
				</template>
			</main>
		</div>

		<!-- Form modes (creation / modify / inspect) -->
		<div v-else class="flex flex-col" :class="show_split_viewer && is_desktop ? 'h-full overflow-hidden' : 'min-h-full'">
			<!-- Sticky top control bar -->
			<header class="et-header sticky top-0 z-20 shrink-0">
				<div
					class="mx-auto flex h-14 w-full flex-wrap items-center justify-between gap-3 px-4 sm:px-6"
					:class="show_split_viewer ? 'max-w-full' : 'max-w-[1440px]'"
				>
					<!-- Breadcrumb -->
					<div class="flex min-w-0 items-center gap-2 text-sm">
						<div class="et-brand-icon flex size-8 shrink-0 items-center justify-center rounded-lg">
							<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
								<polyline points="14 2 14 8 20 8" />
							</svg>
						</div>
						<button
							type="button"
							class="et-lbl hover:et-strong truncate font-medium transition-colors"
							@click="go_back"
						>
							{{ __(TITLE) }}
						</button>
						<span class="et-faint">/</span>
						<h1 class="et-strong truncate font-mono text-[13.5px] font-semibold">{{ panel_title }}</h1>
						<span
							v-if="context_headline()"
							class="et-ctx-pill ml-1 hidden shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium xl:inline-flex"
						>
							<span class="size-1.5 rounded-full bg-emerald-500"></span>
							{{ context_headline() }}
						</span>
					</div>

					<!-- Action Buttons -->
					<div class="flex shrink-0 flex-wrap items-center gap-2">
						<button
							type="button"
							class="et-btn et-btn-outline et-btn-icon"
							:title="dark_mode ? __('Mode clair') : __('Mode sombre')"
							:aria-label="dark_mode ? __('Mode clair') : __('Mode sombre')"
							@click="toggle_dark_mode"
						>
							<svg v-if="dark_mode" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<circle cx="12" cy="12" r="4" />
								<path d="M12 2v2" /><path d="M12 20v2" />
								<path d="m4.93 4.93 1.41 1.41" /><path d="m17.66 17.66 1.41 1.41" />
								<path d="M2 12h2" /><path d="M20 12h2" />
								<path d="m6.34 17.66-1.41 1.41" /><path d="m19.07 4.93-1.41 1.41" />
							</svg>
							<svg v-else viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
							</svg>
						</button>

						<button
							v-if="has_source && source_attachment && viewer_collapsed"
							type="button"
							class="et-btn et-btn-outline"
							@click="viewer_collapsed = false"
						>
							{{ __("Afficher la pièce") }}
						</button>

						<template v-if="mode !== 'inspect'">
							<button type="button" class="et-btn et-btn-outline" @click="model_dialogs_ref?.open_appel()">
								<svg class="size-3.5 opacity-70" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
									<polygon points="12 2 2 7 12 12 22 7 12 2" />
									<polyline points="2 17 12 22 22 17" />
									<polyline points="2 12 12 17 22 12" />
								</svg>
								<span class="hidden md:inline">{{ __("Appel Modèle") }}</span>
							</button>
							<button type="button" class="et-btn et-btn-outline" @click="model_dialogs_ref?.open_enreg()">
								<svg class="size-3.5 opacity-70" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
									<path d="m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z" />
									<line x1="12" y1="7" x2="12" y2="13" />
									<line x1="9" y1="10" x2="15" y2="10" />
								</svg>
								<span class="hidden md:inline">{{ __("Enreg. Modèle") }}</span>
							</button>
							<button v-if="has_source" type="button" class="et-btn et-btn-ghost" @click="open_source">
								{{ __("Modifier la ligne source") }}
							</button>
						</template>

						<template v-if="mode === 'modify'">
							<div class="et-divider mx-0.5 h-4 w-px" />
							<button type="button" class="et-btn et-btn-outline" @click="frappe.set_route(PAGE, 'inspect', doc.name)">
								{{ __("Consulter") }}
							</button>
							<button type="button" class="et-btn et-btn-danger" :disabled="deleting" @click="delete_entry">
								{{ deleting ? __("Suppression...") : __("Supprimer") }}
							</button>
						</template>

						<button v-if="mode === 'inspect' && has_source" type="button" class="et-btn et-btn-outline" @click="open_source">
							{{ __("Voir la source") }}
						</button>
						<button
							v-if="mode === 'inspect' && can_modify"
							type="button"
							class="et-btn et-btn-primary"
							@click="frappe.set_route(PAGE, 'modify', doc.name)"
						>
							{{ __("Modifier") }}
						</button>
						<button v-if="mode !== 'inspect'" type="button" class="et-btn et-btn-primary" :disabled="saving" @click="save_entry">
							<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4">
								<polyline points="20 6 9 17 4 12" />
							</svg>
							<span>{{ saving ? __("Enregistrement...") : __("Enregistrer") }}</span>
						</button>
					</div>
				</div>
			</header>

			<!-- Split Workspace -->
			<div
				ref="split_container_ref"
				class="flex-1"
				:class="show_split_viewer ? 'flex min-h-0 flex-col lg:flex-row overflow-hidden' : ''"
			>
				<!-- Left Pane: Document Viewer -->
				<aside
					v-if="show_split_viewer"
					class="et-split-aside h-[440px] shrink-0 lg:h-full"
					:style="is_desktop ? { width: `${split_pct}%` } : undefined"
				>
					<DocumentViewer
						:url="source_attachment"
						:source-doctype="doc?.source_doctype || ''"
						:source-name="doc?.source_name || ''"
						@open-source="open_source"
						@close="viewer_collapsed = true"
					/>
				</aside>

				<!-- Draggable Split Divider -->
				<div
					v-if="show_split_viewer && is_desktop"
					class="et-resizer group relative z-10 flex w-1.5 shrink-0 cursor-col-resize items-center justify-center transition-colors"
					:class="is_resizing ? 'is-resizing' : ''"
					:title="__('Redimensionner les volets')"
					@mousedown="start_resize"
				>
					<div class="flex flex-col gap-1">
						<span class="size-1 rounded-full bg-current opacity-50" />
						<span class="size-1 rounded-full bg-current opacity-50" />
						<span class="size-1 rounded-full bg-current opacity-50" />
					</div>
				</div>

				<!-- Right Pane: Redesigned Form Cards -->
				<div
					class="min-w-0 flex-1"
					:class="show_split_viewer && is_desktop ? 'h-full overflow-y-auto' : ''"
				>
					<div
						class="mx-auto w-full space-y-4"
						:class="show_split_viewer ? 'max-w-full px-4 py-4 pb-10' : 'max-w-[1440px] px-4 py-5 pb-12 sm:px-6'"
					>
						<!-- Page-level error -->
						<div v-if="page_error?.length" class="et-err-box rounded-xl p-4">
							<div class="flex items-center gap-2 text-[13px] font-semibold">
								<svg class="size-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
									<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
									<line x1="12" y1="9" x2="12" y2="13" />
									<line x1="12" y1="17" x2="12.01" y2="17" />
								</svg>
								<span>{{ __("Vérifiez les points suivants") }}</span>
							</div>
							<ul class="mt-2 list-disc space-y-1 pl-5 text-[13px]">
								<li v-for="(message, index) in page_error" :key="index">{{ message }}</li>
							</ul>
						</div>

						<template v-else>
							<!-- Loading skeleton -->
							<div v-if="loading_doc" class="et-card rounded-xl p-6">
								<div class="et-skeleton h-10 w-64 animate-pulse rounded-lg" />
								<div class="mt-6 grid grid-cols-1 gap-4 md:grid-cols-3">
									<div v-for="i in 6" :key="i" class="et-skeleton h-9 animate-pulse rounded-lg" />
								</div>
								<div class="et-skeleton mt-6 h-36 animate-pulse rounded-lg" />
							</div>

							<template v-else-if="doc">
								<!-- Document Card Header & Form Fields -->
								<section class="et-card overflow-hidden rounded-xl">
									<div class="et-doc-head flex flex-col justify-between gap-3 px-5 py-4 sm:flex-row sm:items-center">
										<div class="flex min-w-0 items-start gap-3 sm:items-center">
											<div class="et-doc-icon flex size-10 shrink-0 items-center justify-center rounded-xl">
												<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
													<rect x="3" y="3" width="18" height="18" rx="2" />
													<line x1="3" y1="9" x2="21" y2="9" />
													<line x1="9" y1="21" x2="9" y2="9" />
												</svg>
											</div>
											<div class="min-w-0">
												<div class="flex flex-wrap items-center gap-2">
													<span class="et-faint text-[11px] font-semibold uppercase tracking-wider">{{ __("Écriture Client") }}</span>
													<span class="et-faint">·</span>
													<span class="et-jrn-badge" :class="journal_badge_class(doc.journal || DEFAULT_JOURNAL)">
														{{ __("Journal") }} {{ doc.journal || DEFAULT_JOURNAL }}
													</span>
													<span v-if="!doc.mvt" class="et-mvt-auto rounded-md px-2 py-0.5 font-mono text-[11px]">
														{{ __("N° MVT attribué à l'enregistrement") }}
													</span>
													<button
														v-if="has_source"
														type="button"
														class="et-source-chip inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium"
														@click="open_source"
													>
														<span>{{ mode === 'inspect' ? __('Voir la source') : `${__(doc.source_doctype)} ${doc.source_name}` }}</span>
													</button>
												</div>
												<h2 class="et-strong mt-0.5 font-mono text-[18px] font-bold tracking-tight">
													{{ doc.mvt || __("Nouvelle écriture") }}
												</h2>
											</div>
										</div>

										<!-- Segmented Status Indicator -->
										<div class="et-segmented inline-flex shrink-0 items-center self-start rounded-lg p-1 text-[12px] font-medium sm:self-center" role="status" :aria-label="status_label">
											<span
												class="inline-flex items-center gap-1.5 rounded-md px-3 py-1 transition-colors"
												:class="status !== 'Comptabilise' ? 'et-badge-warn font-semibold shadow-sm' : 'et-faint'"
											>
												<span class="size-1.5 rounded-full" :class="status !== 'Comptabilise' ? 'bg-amber-500' : 'bg-current opacity-40'"></span>
												{{ __("Brouillon") }}
											</span>
											<span
												class="inline-flex items-center gap-1.5 rounded-md px-3 py-1 transition-colors"
												:class="status === 'Comptabilise' ? 'et-badge-ok font-semibold shadow-sm' : 'et-faint'"
											>
												<span class="size-1.5 rounded-full" :class="status === 'Comptabilise' ? 'bg-emerald-500' : 'bg-current opacity-40'"></span>
												{{ __("Comptabilisé") }}
											</span>
										</div>
									</div>

									<!-- Inline save / delete error banner -->
									<div v-if="form_error?.length" class="et-err-box mx-5 mt-4 rounded-xl px-4 py-3 text-[13px]">
										<div class="font-semibold">{{ __("Impossible d'enregistrer l'écriture") }}</div>
										<ul class="mt-1 list-disc space-y-0.5 pl-5">
											<li v-for="(message, index) in form_error" :key="index">{{ message }}</li>
										</ul>
									</div>

									<!-- Form Fields Grid -->
									<div class="frappe-form-grid grid grid-cols-1 gap-4 p-5 md:grid-cols-12">
										<div class="md:col-span-3">
											<FormControl
												v-model="doc.date_operation"
												type="date"
												:label="__('Date Opération')"
												:required="true"
												:disabled="is_inspect"
											/>
										</div>
										<div class="md:col-span-2">
											<FormControl
												v-model="doc.journal"
												type="select"
												:label="__('Journal')"
												:required="true"
												:options="journal_options"
												:disabled="is_inspect"
											/>
										</div>
										<div class="md:col-span-3">
											<FormControl
												v-model="doc.ref_doc"
												:label="__('Ref / N°doc')"
												:required="true"
												:disabled="is_inspect"
											/>
										</div>
										<div class="md:col-span-2">
											<FormControl
												v-model="doc.devise"
												type="select"
												:label="__('Devise')"
												:options="currency_options"
												:disabled="is_inspect"
											/>
										</div>
										<div class="md:col-span-2">
											<FormControl
												v-model="doc.mvt"
												:label="__('MVT')"
												:placeholder="__('Auto')"
												:disabled="true"
											/>
										</div>

										<div class="md:col-span-8">
											<FormControl
												v-model="doc.libelle"
												:label="__('Libellé général')"
												:disabled="is_inspect"
											/>
										</div>
										<div class="flex items-end pb-2 md:col-span-4">
											<FormControl
												v-model="doc.apply_libelle_to_lines"
												type="checkbox"
												:label="__('Appliquer ce libellé à toutes les lignes')"
												:disabled="is_inspect"
											/>
										</div>
									</div>
								</section>

								<!-- Journal Entry Lines Card -->
								<section class="et-card overflow-visible rounded-xl">
									<div class="et-card-bar flex flex-wrap items-center justify-between gap-2 rounded-t-xl px-5 py-3">
										<div class="flex items-center gap-2.5">
											<h2 class="et-strong text-[13.5px] font-semibold">{{ __("Lignes d'écriture") }}</h2>
											<span class="et-pill-neutral rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold">
												{{ doc.lines.length }}
											</span>
										</div>

										<span
											v-if="party_rule?.prefix"
											class="et-badge-warn inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium"
										>
											<span class="size-1.5 rounded-full bg-amber-500"></span>
											<span>
												{{ __("Compte") }} {{ party_rule.prefix }}* ({{ party_rule.label }}) →
												{{ party_rule.side === 'Credit' ? __('Crédit') : __('Débit') }}
											</span>
										</span>
									</div>

									<div class="p-4">
										<EntryLinesGrid
											:lines="doc.lines"
											:party-rule="party_rule"
											:show-tresorerie="show_tresorerie"
											:devise="doc.devise || 'TND'"
											:read-only="is_inspect"
											@add-row="doc.lines.push(empty_row())"
											@remove-row="(index) => doc.lines.splice(index, 1)"
										/>
									</div>
								</section>
							</template>
						</template>
					</div>
				</div>
			</div>

			<!-- Sticky Totals Bar -->
			<TotalsFooter
				v-if="doc && !loading_doc && !page_error?.length"
				:lines="doc.lines"
				:devise="doc.devise || ''"
				:full-width="show_split_viewer"
			/>
		</div>

		<!-- Model dialogs (Appel Modele / Enreg. Modele) -->
		<ModelDialogs
			v-if="doc && mode !== 'inspect'"
			ref="model_dialogs_ref"
			:journal="doc.journal || ''"
			:lines="doc.lines"
			@apply-lines="apply_model_lines"
		/>
	</div>
</template>

<style scoped>
/* ── Light Design Tokens ─────────────────────────────────────────────────── */
.entries-island {
	--et-canvas: #f5f6f8;
	--et-surface: #ffffff;
	--et-surface-alt: rgba(248, 250, 252, 0.72);
	--et-surface-head: #f8fafc;
	--et-surface-track: #f1f5f9;
	--et-surface-hover: rgba(239, 246, 255, 0.45);
	--et-border: #e2e8f0;
	--et-border-input: #d1d5db;
	--et-divider: #f1f5f9;
	--et-text: #0f172a;
	--et-text-secondary: #334155;
	--et-text-muted: #64748b;
	--et-text-faint: #94a3b8;
	--et-primary-bg: #0f172a;
	--et-primary-fg: #ffffff;
	--et-primary-hover: #1e293b;
	--et-link: #2563eb;
	--et-debit: #047857;
	--et-credit: #be123c;
	--et-ok-bg: #ecfdf5;
	--et-ok-fg: #047857;
	--et-ok-bd: #a7f3d0;
	--et-warn-bg: #fffbeb;
	--et-warn-fg: #92400e;
	--et-warn-bd: #fde68a;
	--et-err-bg: #fef2f2;
	--et-err-fg: #b91c1c;
	--et-err-bd: #fecaca;
	--et-brand-bg: #eff6ff;
	--et-brand-fg: #1d4ed8;
	--et-brand-bd: #bfdbfe;
	--et-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	--et-viewer-bg: #eef0f3;
	--et-skeleton: #e2e8f0;

	background: var(--et-canvas);
	color: var(--et-text);
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	-webkit-font-smoothing: antialiased;
}

/* ── Exact Frappe Espresso Dark Mode Tokens (colors.css) ─────────────────── */
.entries-island.entries-dark,
:global([data-theme="dark"]) .entries-island {
	--et-canvas: #171717;
	--et-surface: #1f1f1f;
	--et-surface-alt: #242424;
	--et-surface-head: #242424;
	--et-surface-track: #292929;
	--et-surface-hover: #292929;
	--et-border: #383838;
	--et-border-input: #424242;
	--et-divider: #292929;
	--et-text: #f8f8f8;
	--et-text-secondary: #d9d9d9;
	--et-text-muted: #999999;
	--et-text-faint: #7a7a7a;
	--et-primary-bg: #f8f8f8;
	--et-primary-fg: #171717;
	--et-primary-hover: #d9d9d9;
	--et-link: #76bef9;
	--et-debit: #7edaa1;
	--et-credit: #f79596;
	--et-ok-bg: #0a3020;
	--et-ok-fg: #7edaa1;
	--et-ok-bd: #173b2c;
	--et-warn-bg: #3d2c0a;
	--et-warn-fg: #fcd34d;
	--et-warn-bd: #5c4312;
	--et-err-bg: #4c0d0d;
	--et-err-fg: #f79596;
	--et-err-bd: #6b1515;
	--et-brand-bg: #0f233d;
	--et-brand-fg: #76bef9;
	--et-brand-bd: #063465;
	--et-shadow: none;
	--et-viewer-bg: #171717;
	--et-skeleton: #292929;

	color-scheme: dark;
}

/* Base Surface / Text Helpers */
.et-header {
	background: var(--et-surface);
	border-bottom: 1px solid var(--et-border);
}
.et-card {
	background: var(--et-surface);
	border: 1px solid var(--et-border);
	box-shadow: var(--et-shadow);
}
.et-card-bar {
	background: var(--et-surface-alt);
	border-bottom: 1px solid var(--et-border);
}
.et-card-foot {
	background: var(--et-surface-alt);
	border-top: 1px solid var(--et-border);
}
.et-doc-head {
	border-bottom: 1px solid var(--et-divider);
}
.et-brand-icon,
.et-doc-icon {
	background: var(--et-brand-bg);
	color: var(--et-brand-fg);
	border: 1px solid var(--et-brand-bd);
}
.et-strong,
.entries-island :deep(.et-strong) { color: var(--et-text); }
.et-lbl,
.entries-island :deep(.et-lbl) { color: var(--et-text-muted); }
.et-faint { color: var(--et-text-faint); }
.et-link { color: var(--et-link); }
.et-debit { color: var(--et-debit); }
.et-credit { color: var(--et-credit); }
.et-divider,
.entries-island :deep(.et-divider) { background: var(--et-border); }
.et-skeleton { background: var(--et-skeleton); }

/* Pills & Badges */
.et-pill-neutral,
.entries-island :deep(.et-pill-neutral) {
	background: var(--et-surface-track);
	border: 1px solid var(--et-border);
	color: var(--et-text-secondary);
}
.et-ctx-pill {
	background: var(--et-surface-track);
	border: 1px solid var(--et-border);
	color: var(--et-text-muted);
}
.et-segmented {
	background: var(--et-surface-track);
	border: 1px solid var(--et-border);
}
.et-badge-ok,
.entries-island :deep(.et-badge-ok) {
	background: var(--et-ok-bg);
	color: var(--et-ok-fg);
	border: 1px solid var(--et-ok-bd);
}
.et-badge-warn {
	background: var(--et-warn-bg);
	color: var(--et-warn-fg);
	border: 1px solid var(--et-warn-bd);
}
.et-badge-err,
.entries-island :deep(.et-badge-err) {
	background: var(--et-err-bg);
	color: var(--et-err-fg);
	border: 1px solid var(--et-err-bd);
}
.et-mvt-auto {
	background: var(--et-surface-alt);
	border: 1px dashed var(--et-border-input);
	color: var(--et-text-muted);
}
.et-source-chip {
	background: var(--et-brand-bg);
	border: 1px solid var(--et-brand-bd);
	color: var(--et-brand-fg);
}
.et-err-box {
	background: var(--et-err-bg);
	border: 1px solid var(--et-err-bd);
	color: var(--et-err-fg);
}

/* Journal Badges */
.et-jrn-badge {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	min-width: 34px;
	padding: 2px 7px;
	border-radius: 6px;
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
	font-size: 10.5px;
	font-weight: 600;
	border: 1px solid var(--et-border);
}
.et-jrn-OD, .et-jrn-default { background: var(--et-surface-track); color: var(--et-text-secondary); border-color: var(--et-border); }
.et-jrn-AC { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }
.et-jrn-BQ { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }
.et-jrn-ATB { background: #f5f3ff; color: #6d28d9; border-color: #ddd6fe; }
.et-jrn-VT { background: #fffbeb; color: #b45309; border-color: #fde68a; }
.et-jrn-CA { background: #ecfeff; color: #0e7490; border-color: #a5f3fc; }

.entries-dark .et-jrn-AC, :global([data-theme="dark"]) .entries-island .et-jrn-AC { background: #0f233d; color: #76bef9; border-color: #063465; }
.entries-dark .et-jrn-BQ, :global([data-theme="dark"]) .entries-island .et-jrn-BQ { background: #0a3020; color: #7edaa1; border-color: #173b2c; }
.entries-dark .et-jrn-ATB, :global([data-theme="dark"]) .entries-island .et-jrn-ATB { background: #2e1f4d; color: #c4b5fd; border-color: #4c3575; }
.entries-dark .et-jrn-VT, :global([data-theme="dark"]) .entries-island .et-jrn-VT { background: #3d2c0a; color: #fcd34d; border-color: #5c4312; }
.entries-dark .et-jrn-CA, :global([data-theme="dark"]) .entries-island .et-jrn-CA { background: #0b2f38; color: #67e8f9; border-color: #164e63; }

/* Buttons */
.et-btn {
	height: 32px;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	gap: 6px;
	padding: 0 12px;
	border-radius: 8px;
	font-size: 12px;
	font-weight: 500;
	cursor: pointer;
	transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.et-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.et-btn-icon { width: 32px; padding: 0; }
.et-btn-outline {
	background: var(--et-surface);
	border: 1px solid var(--et-border);
	color: var(--et-text-secondary);
}
.et-btn-outline:hover:not(:disabled) {
	background: var(--et-surface-track);
	border-color: var(--et-border-input);
	color: var(--et-text);
}
.et-btn-ghost {
	background: transparent;
	border: 1px solid transparent;
	color: var(--et-text-muted);
}
.et-btn-ghost:hover:not(:disabled) {
	background: var(--et-surface-track);
	color: var(--et-text);
}
.et-btn-primary {
	background: var(--et-primary-bg);
	border: 1px solid var(--et-primary-bg);
	color: var(--et-primary-fg);
	font-weight: 600;
	padding: 0 14px;
}
.et-btn-primary:hover:not(:disabled) {
	background: var(--et-primary-hover);
	border-color: var(--et-primary-hover);
}
.et-btn-danger {
	background: var(--et-err-bg);
	border: 1px solid var(--et-err-bd);
	color: var(--et-err-fg);
	font-weight: 600;
}

/* Inputs & Frappe FormControl styling */
.et-input {
	height: 36px;
	background: var(--et-surface);
	border: 1px solid var(--et-border-input);
	border-radius: 8px;
	padding: 0 11px;
	font-size: 13px;
	color: var(--et-text);
	transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.et-input::placeholder { color: var(--et-text-faint); }
.et-input:focus {
	outline: none;
	border-color: var(--et-link);
	box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14);
}
.entries-dark .et-input:focus,
:global([data-theme="dark"]) .entries-island .et-input:focus {
	border-color: #575757;
	box-shadow: var(--focus-default, 0 0 0 3px #464646cc);
}

.frappe-form-grid :deep(label),
.frappe-form-grid :deep([data-slot="label"]) {
	font-size: 11.5px !important;
	font-weight: 600 !important;
	color: var(--et-text-secondary) !important;
	margin-bottom: 5px !important;
}
.frappe-form-grid :deep(input:not([type="checkbox"])),
.frappe-form-grid :deep(select),
.frappe-form-grid :deep(button[role="combobox"]) {
	height: 36px !important;
	min-height: 36px !important;
	border-radius: 8px !important;
	border: 1px solid var(--et-border-input) !important;
	background-color: var(--et-surface) !important;
	font-size: 13px !important;
	color: var(--et-text) !important;
	transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.entries-dark .frappe-form-grid :deep(input:not([type="checkbox"])),
.entries-dark .frappe-form-grid :deep(select),
:global([data-theme="dark"]) .entries-island .frappe-form-grid :deep(input:not([type="checkbox"])),
:global([data-theme="dark"]) .entries-island .frappe-form-grid :deep(select) {
	background-color: #242424 !important;
}
.frappe-form-grid :deep(input:not([type="checkbox"]):focus),
.frappe-form-grid :deep(select:focus),
.frappe-form-grid :deep(button[role="combobox"]:focus) {
	border-color: #2563eb !important;
	box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12) !important;
	outline: none !important;
}
.entries-dark .frappe-form-grid :deep(input:not([type="checkbox"]):focus),
.entries-dark .frappe-form-grid :deep(select:focus),
:global([data-theme="dark"]) .entries-island .frappe-form-grid :deep(input:not([type="checkbox"]):focus),
:global([data-theme="dark"]) .entries-island .frappe-form-grid :deep(select:focus) {
	background-color: #171717 !important;
	border-color: #575757 !important;
	box-shadow: var(--focus-default, 0 0 0 3px #464646cc) !important;
}
.frappe-form-grid :deep(input:disabled),
.frappe-form-grid :deep(select:disabled) {
	background-color: var(--et-surface-head) !important;
	color: var(--et-text-muted) !important;
	border-color: var(--et-border) !important;
	opacity: 1 !important;
}

/* Split Pane */
.et-split-aside {
	border-bottom: 1px solid var(--et-border);
}
@media (min-width: 1024px) {
	.et-split-aside {
		border-bottom: 0;
		border-right: 1px solid var(--et-border);
	}
}
.et-resizer {
	background: var(--et-surface-track);
	color: var(--et-text-faint);
}
.et-resizer:hover,
.et-resizer.is-resizing {
	background: var(--et-link);
	color: #ffffff;
}

/* Deep Styles for Shared Sub-components (EntryLinesGrid, TotalsFooter, DocumentViewer, Autocomplete) */
.entries-island :deep(.et-grid-card) {
	background: var(--et-surface);
	border: 1px solid var(--et-border);
}
.entries-island :deep(.et-grid-head) {
	background: var(--et-surface-head);
	border-bottom: 1px solid var(--et-border);
	color: var(--et-text-muted);
}
.entries-island :deep(.et-th-hint) { color: var(--et-text-faint); }
.entries-island :deep(.et-grid-body) > tr + tr {
	border-top: 1px solid var(--et-divider);
}
.entries-island :deep(.et-grid-row:hover) {
	background: var(--et-surface-hover);
}
.entries-island :deep(.et-row-no) { color: var(--et-text-faint); }
.entries-island :deep(.et-grid-foot) {
	background: var(--et-surface-alt);
	border-top: 1px solid var(--et-border);
}
.entries-island :deep(.et-cell-input) {
	background: transparent;
	border: 1px solid transparent;
	color: var(--et-text);
	transition: all 0.12s ease;
}
.entries-island :deep(.et-cell-input::placeholder) { color: var(--et-text-faint); }
.entries-island :deep(.et-cell-input:hover:not(:disabled)) {
	background: var(--et-surface-head);
	border-color: var(--et-border);
}
.entries-island :deep(.et-cell-input:focus) {
	outline: none;
	background: var(--et-surface);
	border-color: var(--et-link);
	box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14);
}
.entries-island :deep(.et-expected-input) {
	background: var(--et-warn-bg);
	border-color: var(--et-warn-bd);
}
.entries-island :deep(.et-num-active) { color: var(--et-text); }
.entries-island :deep(.et-note-warn) { color: var(--et-warn-fg); }
.entries-island :deep(.et-row-btn) { color: var(--et-text-faint); }
.entries-island :deep(.et-row-btn-swap:hover) { background: var(--et-brand-bg); color: var(--et-brand-fg); }
.entries-island :deep(.et-row-btn-del:hover) { background: var(--et-err-bg); color: var(--et-err-fg); }
.entries-island :deep(.et-add-row-btn) {
	background: var(--et-surface);
	border: 1px solid var(--et-border);
	color: var(--et-text-secondary);
}
.entries-island :deep(.et-add-row-btn:hover) {
	background: var(--et-brand-bg);
	border-color: var(--et-brand-bd);
	color: var(--et-brand-fg);
}
.entries-island :deep(.et-totals-bar) {
	background: var(--et-surface);
	border-top: 1px solid var(--et-border);
	box-shadow: 0 -2px 12px rgba(15, 23, 42, 0.04);
}
.entries-island :deep(.et-solde-ok) { color: var(--et-debit); }
.entries-island :deep(.et-solde-err) { color: var(--et-credit); }
.entries-island :deep(.et-viewer-root) { background: var(--et-viewer-bg); }
.entries-island :deep(.et-viewer-bar) {
	background: var(--et-surface);
	border-bottom: 1px solid var(--et-border);
}
.entries-island :deep(.et-viewer-icon),
.entries-island :deep(.et-viewer-group) {
	background: var(--et-surface-track);
	border: 1px solid var(--et-border);
	color: var(--et-text-secondary);
}
.entries-island :deep(.et-viewer-sep) {
	border-left: 1px solid var(--et-border);
	border-right: 1px solid var(--et-border);
}
</style>

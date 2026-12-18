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
</script>

<template>
	<div
		class="entries-island h-full bg-[#f4f5f7] text-[#1f272e]"
		:class="[mode !== 'list' && show_split_viewer && is_desktop ? 'overflow-hidden' : 'overflow-y-auto', is_resizing ? 'select-none' : '']"
	>
		<!-- Render error captured within the island -->
		<div v-if="render_error" class="mx-auto w-full max-w-[1280px] px-6 pt-4">
			<pre class="whitespace-pre-wrap rounded border border-red-300 bg-red-50 p-3 text-[13px] text-red-700">{{ render_error }}</pre>
		</div>

		<!-- ══ List mode ══ -->
		<div v-if="mode === 'list'" class="min-h-full">
			<!-- Sticky Frappe-style control bar -->
			<div class="sticky top-0 z-20 border-b border-[#d1d8dd] bg-white">
				<div class="mx-auto flex w-full max-w-[1360px] items-center justify-between gap-4 px-6 py-2.5">
					<div class="flex min-w-0 items-center gap-3">
						<div class="flex size-8 shrink-0 items-center justify-center rounded border border-[#d1d8dd] bg-[#f4f5f7] text-[#36414c]">
							<svg class="size-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
								<path d="M12 5v14" />
								<path d="m19 12-7 7-7-7" />
							</svg>
						</div>
						<div class="min-w-0">
							<div class="flex items-center gap-2">
								<h1 class="truncate text-[16px] font-bold tracking-tight text-[#1f272e]">{{ __(TITLE) }}</h1>
								<span
									v-if="!entries_loading && total_rows > 0"
									class="rounded-full border border-[#e2e6ea] bg-[#f4f5f7] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#525c68]"
								>
									{{ total_rows }}
								</span>
							</div>
							<p v-if="context_headline()" class="truncate text-[11px] text-[#68717a]">
								{{ context_headline() }}
							</p>
						</div>
					</div>
					<Button variant="solid" :label="__('Nouvelle écriture')" @click="new_entry" />
				</div>
			</div>

			<!-- Content area -->
			<div class="mx-auto max-w-[1360px] space-y-3 px-6 py-4 pb-16">
				<!-- No context entreprise/exercice -->
				<div v-if="!context_entreprise() || !context_exercice()" class="rounded-md border border-[#d1d8dd] bg-white p-6 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
					<div class="flex flex-col items-center justify-center px-6 py-12 text-center">
						<h3 class="text-[15px] font-semibold text-[#1f272e]">
							{{ __("Choisissez une entreprise et un exercice dans le contexte comptable") }}
						</h3>
						<p class="mt-1 max-w-sm text-[13px] text-[#68717a]">
							{{ __("Les ecritures suivent l'entreprise et l'exercice du contexte comptable.") }}
						</p>
					</div>
				</div>

				<template v-else>
					<!-- Frappe standard filter bar -->
					<div class="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[#d1d8dd] bg-white px-3.5 py-2.5 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
						<div class="flex flex-wrap items-center gap-2.5">
							<div class="relative">
								<svg class="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[#8d99a6]" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
									<circle cx="11" cy="11" r="8" />
									<path d="m21 21-4.3-4.3" />
								</svg>
								<input
									v-model="list_search"
									type="search"
									:placeholder="__('MVT, réf ou libellé...')"
									class="h-8 w-60 rounded border border-[#d1d8dd] bg-[#f8f9fa] pl-8 pr-2.5 text-[13px] text-[#1f272e] placeholder:text-[#8d99a6] focus:border-[#2490ef] focus:bg-white focus:outline-none focus:ring-1 focus:ring-[#2490ef]/30"
									@input="on_search_input"
								/>
							</div>
							<div class="w-44">
								<FormControl
									v-model="list_journal"
									type="select"
									:options="[{ label: __('Journal: tous'), value: 'all' }, ...journal_options]"
									@update:model-value="on_list_filter_change"
								/>
							</div>
							<div class="flex items-center gap-1.5">
								<input
									v-model="date_from"
									type="date"
									class="h-8 rounded border border-[#d1d8dd] bg-[#f8f9fa] px-2 text-[13px] text-[#1f272e] focus:border-[#2490ef] focus:bg-white focus:outline-none focus:ring-1 focus:ring-[#2490ef]/30"
									@change="on_list_filter_change"
								/>
								<span class="text-xs text-[#8d99a6]">→</span>
								<input
									v-model="date_to"
									type="date"
									class="h-8 rounded border border-[#d1d8dd] bg-[#f8f9fa] px-2 text-[13px] text-[#1f272e] focus:border-[#2490ef] focus:bg-white focus:outline-none focus:ring-1 focus:ring-[#2490ef]/30"
									@change="on_list_filter_change"
								/>
							</div>
						</div>

						<button
							v-if="has_active_filters"
							type="button"
							class="text-[12px] font-medium text-[#2490ef] hover:underline"
							@click="clear_list_filters"
						>
							{{ __("Réinitialiser") }}
						</button>
					</div>

					<!-- List sheet table -->
					<div class="overflow-hidden rounded-md border border-[#d1d8dd] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
						<div class="overflow-x-auto">
							<table class="w-full border-collapse text-left">
								<thead>
									<tr class="border-b border-[#d1d8dd] bg-[#f4f5f7]">
										<th class="border-r border-[#e2e6ea] px-3.5 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("MVT") }}</th>
										<th class="border-r border-[#e2e6ea] px-3.5 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("Date Operation") }}</th>
										<th class="border-r border-[#e2e6ea] px-3.5 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("Journal") }}</th>
										<th class="border-r border-[#e2e6ea] px-3.5 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("Ref/N°doc") }}</th>
										<th class="border-r border-[#e2e6ea] px-3.5 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("Libelle") }}</th>
										<th class="border-r border-[#e2e6ea] px-3.5 py-2 text-end text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("Tot Debit") }}</th>
										<th class="border-r border-[#e2e6ea] px-3.5 py-2 text-end text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("Tot Credit") }}</th>
										<th class="px-3.5 py-2 text-center text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">{{ __("Status") }}</th>
									</tr>
								</thead>
								<tbody class="divide-y divide-[#eef0f2]">
									<template v-if="entries_loading">
										<tr v-for="i in 6" :key="i">
											<td v-for="j in 8" :key="j" class="px-3.5 py-2.5">
												<div class="h-4 w-3/4 animate-pulse rounded bg-[#eef0f2]" />
											</td>
										</tr>
									</template>
									<template v-else-if="entries.length">
										<tr
											v-for="row in entries"
											:key="row.name"
											class="cursor-pointer transition-colors hover:bg-[#f5f9ff]"
											@click="open_entry(row)"
										>
											<td class="whitespace-nowrap border-r border-[#f3f5f7] px-3.5 py-2 font-mono text-[13px] font-semibold text-[#2490ef]">
												{{ row.name }}
											</td>
											<td class="whitespace-nowrap border-r border-[#f3f5f7] px-3.5 py-2 font-mono text-[12px] text-[#36414c]">
												{{ row.date_operation || "—" }}
											</td>
											<td class="border-r border-[#f3f5f7] px-3.5 py-2 text-[12px]">
												<span v-if="row.journal" class="inline-block rounded border border-[#e2e6ea] bg-[#f4f5f7] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-[#36414c]">
													{{ row.journal }}
												</span>
												<span v-else class="text-[#98a1ab]">—</span>
											</td>
											<td class="border-r border-[#f3f5f7] px-3.5 py-2 text-[13px] font-medium text-[#1f272e]">
												{{ row.ref_doc || "—" }}
											</td>
											<td class="max-w-[320px] truncate border-r border-[#f3f5f7] px-3.5 py-2 text-[13px] text-[#525c68]">
												{{ row.libelle || "—" }}
											</td>
											<td class="border-r border-[#f3f5f7] px-3.5 py-2 text-end font-mono text-[13px] tabular-nums text-[#1f272e]">
												{{ flt(row.total_debit).toFixed(3) }}
											</td>
											<td class="border-r border-[#f3f5f7] px-3.5 py-2 text-end font-mono text-[13px] tabular-nums text-[#1f272e]">
												{{ flt(row.total_credit).toFixed(3) }}
											</td>
											<td class="px-3.5 py-2 text-center">
												<Badge variant="subtle" size="sm" :theme="status_theme_for(row.status)" :label="status_label_for(row.status)" />
											</td>
										</tr>
									</template>
									<template v-else>
										<tr>
											<td colspan="8">
												<div class="flex flex-col items-center justify-center px-6 py-12 text-center">
													<p class="text-[14px] font-semibold text-[#36414c]">{{ __("Aucun résultat") }}</p>
													<p class="mt-1 text-[12px] text-[#68717a]">{{ __("Aucune ecriture ne correspond aux filtres actifs.") }}</p>
												</div>
											</td>
										</tr>
									</template>
								</tbody>
							</table>
						</div>
						<div v-if="!entries_loading && total_rows > 0" class="flex items-center justify-between border-t border-[#d1d8dd] bg-[#f8f9fa] px-4 py-2">
							<span class="text-[12px] text-[#525c68]">{{ range_label }}</span>
							<div class="flex items-center gap-1.5">
								<Button variant="outline" size="sm" :label="__('Précédent')" :disabled="page <= 1" @click="go_to_page(page - 1)" />
								<Button variant="outline" size="sm" :label="__('Suivant')" :disabled="page >= total_pages" @click="go_to_page(page + 1)" />
							</div>
						</div>
					</div>
				</template>
			</div>
		</div>

		<!-- ══ Form modes (creation / modify / inspect) ══ -->
		<div v-else class="flex flex-col" :class="show_split_viewer && is_desktop ? 'h-full overflow-hidden' : 'min-h-full'">
			<!-- Sticky Frappe/Odoo Control Panel -->
			<div class="sticky top-0 z-20 shrink-0 border-b border-[#d1d8dd] bg-white">
				<div
					class="mx-auto flex w-full flex-wrap items-center justify-between gap-3 px-6 py-2.5"
					:class="show_split_viewer ? 'max-w-full' : 'max-w-[1280px]'"
				>
					<!-- Breadcrumb -->
					<div class="flex min-w-0 items-center gap-2 text-[14px]">
						<button
							type="button"
							class="inline-flex items-center gap-1 font-medium text-[#2490ef] transition-colors hover:text-[#1474cc] hover:underline"
							@click="go_back"
						>
							<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
								<path d="m15 18-6-6 6-6" />
							</svg>
							<span>{{ __(TITLE) }}</span>
						</button>
						<span class="text-[#b0b8c1]">/</span>
						<h1 class="truncate font-mono text-[14px] font-bold text-[#1f272e]">{{ panel_title }}</h1>
						<Badge v-if="mode !== 'creation'" variant="subtle" size="sm" :theme="status_theme" :label="status_label" />
					</div>

					<!-- Action Buttons -->
					<div class="flex flex-wrap items-center gap-2">
						<Button
							v-if="has_source && source_attachment && viewer_collapsed"
							variant="outline"
							:label="__('Afficher la pièce')"
							@click="viewer_collapsed = false"
						/>
						<template v-if="mode !== 'inspect'">
							<Button variant="outline" :label="__('Appel Modele')" @click="model_dialogs_ref?.open_appel()" />
							<Button variant="outline" :label="__('Enreg. Modele')" @click="model_dialogs_ref?.open_enreg()" />
							<Button v-if="has_source" variant="ghost" :label="__('Modifier la ligne source')" @click="open_source" />
						</template>
						<template v-if="mode === 'modify'">
							<div class="mx-0.5 h-4 w-px bg-[#d1d8dd]" />
							<Button variant="subtle" :label="__('Consulter')" @click="frappe.set_route(PAGE, 'inspect', doc.name)" />
							<Button variant="outline" theme="red" :label="__('Supprimer')" :loading="deleting" @click="delete_entry" />
						</template>
						<Button v-if="mode === 'inspect' && has_source" variant="outline" :label="__('Voir la source')" @click="open_source" />
						<Button
							v-if="mode === 'inspect' && can_modify"
							variant="solid"
							:label="__('Modifier')"
							@click="frappe.set_route(PAGE, 'modify', doc.name)"
						/>
						<Button v-if="mode !== 'inspect'" variant="solid" :label="__('Enregistrer')" :loading="saving" @click="save_entry" />
					</div>
				</div>
			</div>

			<!-- Split Workspace (Left: Scanned Document Viewer, Right: Odoo Form Sheet) -->
			<div
				ref="split_container_ref"
				class="flex-1"
				:class="show_split_viewer ? 'flex min-h-0 flex-col lg:flex-row overflow-hidden' : ''"
			>
				<!-- Left Pane: Embedded PDF / Image Viewer -->
				<aside
					v-if="show_split_viewer"
					class="h-[440px] shrink-0 border-b border-[#d1d8dd] lg:h-full lg:border-b-0 lg:border-r lg:border-[#d1d8dd]"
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
					class="group relative z-10 flex w-1.5 shrink-0 cursor-col-resize items-center justify-center bg-[#e5e8ec] transition-colors hover:bg-[#2490ef]"
					:class="is_resizing ? 'bg-[#2490ef]' : ''"
					:title="__('Redimensionner les volets')"
					@mousedown="start_resize"
				>
					<div class="flex flex-col gap-1">
						<span class="size-1 rounded-full bg-[#98a1ab] group-hover:bg-white" />
						<span class="size-1 rounded-full bg-[#98a1ab] group-hover:bg-white" />
						<span class="size-1 rounded-full bg-[#98a1ab] group-hover:bg-white" />
					</div>
				</div>

				<!-- Right Pane: Paper Sheet Canvas (expands full width when no attachment) -->
				<div
					class="min-w-0 flex-1"
					:class="show_split_viewer && is_desktop ? 'h-full overflow-y-auto' : ''"
				>
					<div
						class="mx-auto w-full"
						:class="show_split_viewer ? 'max-w-full px-4 py-4 pb-8' : 'max-w-[1280px] px-6 py-5 pb-10'"
					>
				<!-- Page-level error -->
				<div v-if="page_error?.length" class="rounded-md border border-red-300 bg-red-50 p-4 shadow-xs">
					<div class="flex items-center gap-2 text-[13px] font-semibold text-red-800">
						<svg class="size-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
							<line x1="12" y1="9" x2="12" y2="13" />
							<line x1="12" y1="17" x2="12.01" y2="17" />
						</svg>
						<span>{{ __("Vérifiez les points suivants") }}</span>
					</div>
					<ul class="mt-2 list-disc space-y-1 pl-5 text-[13px] text-red-700">
						<li v-for="(message, index) in page_error" :key="index">{{ message }}</li>
					</ul>
				</div>

				<template v-else>
					<!-- Loading skeleton -->
					<div v-if="loading_doc" class="rounded-md border border-[#d1d8dd] bg-white p-6 shadow-[0_1px_3px_rgba(0,0,0,0.06)]">
						<div class="h-10 w-64 animate-pulse rounded bg-[#eef0f2]" />
						<div class="mt-6 grid grid-cols-1 gap-4 md:grid-cols-2">
							<div v-for="i in 6" :key="i" class="h-9 animate-pulse rounded bg-[#eef0f2]" />
						</div>
						<div class="mt-6 h-36 animate-pulse rounded bg-[#eef0f2]" />
					</div>

					<!-- Odoo Form Sheet + Classic Frappe Sections -->
					<div v-else-if="doc" class="overflow-hidden rounded-md border border-[#d1d8dd] bg-white shadow-[0_1px_3px_rgba(0,0,0,0.06)]">
						<!-- Odoo-style Statusbar -->
						<div class="flex flex-wrap items-center justify-between gap-3 border-b border-[#e2e6ea] bg-[#f8f9fa] px-6 py-2">
							<div class="flex flex-wrap items-center gap-2 text-[12px]">
								<span
									v-if="context_headline()"
									class="inline-flex items-center gap-1.5 rounded border border-[#d1d8dd] bg-white px-2.5 py-0.5 font-medium text-[#36414c]"
								>
									<span class="size-1.5 rounded-full bg-[#2490ef]" />
									{{ context_headline() }}
								</span>
								<button
									v-if="has_source"
									type="button"
									class="inline-flex items-center gap-1 rounded border border-[#c7dff7] bg-[#eef6fe] px-2.5 py-0.5 font-medium text-[#1474cc] transition-colors hover:bg-[#dcecfc]"
									@click="open_source"
								>
									<svg class="size-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
										<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
										<polyline points="15 3 21 3 21 9" />
										<line x1="10" y1="14" x2="21" y2="3" />
									</svg>
									<span>{{ mode === 'inspect' ? __('Voir la source') : `${__(doc.source_doctype)} ${doc.source_name}` }}</span>
								</button>
								<button
									v-if="has_source && source_attachment && viewer_collapsed"
									type="button"
									class="inline-flex items-center gap-1 rounded border border-[#d1d8dd] bg-white px-2.5 py-0.5 font-medium text-[#36414c] transition-colors hover:border-[#2490ef] hover:text-[#2490ef]"
									@click="viewer_collapsed = false"
								>
									{{ __("Afficher la pièce") }}
								</button>
								<span
									v-else-if="has_source && !source_attachment"
									class="inline-flex items-center rounded border border-dashed border-[#d1d8dd] bg-white px-2 py-0.5 text-[11px] text-[#68717a]"
								>
									{{ __("Aucune pièce jointe") }}
								</span>
							</div>

							<!-- Status Chevron Pipeline -->
							<div class="odoo-statusbar" role="status" :aria-label="status_label">
								<span
									class="odoo-stage"
									:class="status !== 'Comptabilise' ? 'is-active is-draft' : 'is-done'"
								>
									{{ __("Brouillon") }}
								</span>
								<span
									class="odoo-stage"
									:class="status === 'Comptabilise' ? 'is-active is-posted' : ''"
								>
									{{ __("Comptabilisé") }}
								</span>
							</div>
						</div>

						<!-- Inline save / delete error banner -->
						<div v-if="form_error?.length" class="mx-6 mt-4 rounded border border-red-300 bg-red-50 px-4 py-3 text-[13px] text-red-800">
							<div class="font-semibold">{{ __("Impossible d'enregistrer l'écriture") }}</div>
							<ul class="mt-1 list-disc space-y-0.5 pl-5 text-red-700">
								<li v-for="(message, index) in form_error" :key="index">{{ message }}</li>
							</ul>
						</div>

						<!-- Sheet Body -->
						<div class="px-6 py-5">
							<!-- Odoo oe_title block -->
							<div class="mb-5 border-b border-[#eef0f2] pb-4">
								<div class="text-[11px] font-semibold uppercase tracking-wider text-[#68717a]">
									{{ __("Écriture Client") }} · {{ __("Journal") }} {{ doc.journal || DEFAULT_JOURNAL }}
								</div>
								<div class="mt-1 flex flex-wrap items-baseline gap-3">
									<h2 class="font-mono text-[22px] font-bold tracking-tight text-[#1f272e]">
										{{ doc.mvt || __("Nouvelle écriture") }}
									</h2>
									<span
										v-if="!doc.mvt"
										class="rounded border border-dashed border-[#d1d8dd] bg-[#f8f9fa] px-2 py-0.5 text-[11px] text-[#68717a]"
									>
										{{ __("N° MVT attribué à l'enregistrement") }}
									</span>
								</div>
							</div>

							<!-- Classic 2-Column Metadata Section -->
							<div class="frappe-form-grid grid grid-cols-1 gap-x-10 gap-y-4 md:grid-cols-2">
								<!-- Left Group -->
								<div class="space-y-3.5">
									<FormControl
										v-model="doc.date_operation"
										type="date"
										:label="__('Date Operation')"
										:required="true"
										:disabled="is_inspect"
									/>
									<FormControl
										v-model="doc.journal"
										type="select"
										:label="__('Journal')"
										:required="true"
										:options="journal_options"
										:disabled="is_inspect"
									/>
									<FormControl
										v-model="doc.ref_doc"
										:label="__('Ref/N°doc')"
										:required="true"
										:disabled="is_inspect"
									/>
								</div>

								<!-- Right Group -->
								<div class="space-y-3.5">
									<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
										<FormControl
											v-model="doc.devise"
											type="select"
											:label="__('Devise')"
											:options="currency_options"
											:disabled="is_inspect"
										/>
										<FormControl
											v-model="doc.mvt"
											:label="__('MVT')"
											:placeholder="__('Auto')"
											:disabled="true"
										/>
									</div>

									<div class="space-y-2">
										<FormControl
											v-model="doc.libelle"
											:label="__('Libelle')"
											:disabled="is_inspect"
										/>
										<div class="pt-0.5">
											<FormControl
												v-model="doc.apply_libelle_to_lines"
												type="checkbox"
												:label="__('Apply libelle to all lines')"
												:disabled="is_inspect"
											/>
										</div>
									</div>
								</div>
							</div>

							<!-- Odoo Notebook Tab Header + Lines Section -->
							<div class="mt-6">
								<div class="flex flex-wrap items-end justify-between gap-2 border-b border-[#d1d8dd]">
									<div class="-mb-px inline-flex items-center gap-2 rounded-t border border-b-white border-[#d1d8dd] bg-white px-4 py-2 text-[13px] font-semibold text-[#1f272e]">
										<span>{{ __("Lignes d'écriture") }}</span>
										<span class="rounded-full bg-[#f4f5f7] px-1.5 py-0.5 font-mono text-[11px] font-semibold text-[#525c68]">
											{{ doc.lines.length }}
										</span>
									</div>

									<div
										v-if="party_rule?.prefix"
										class="mb-1.5 inline-flex items-center gap-1.5 rounded border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-800"
									>
										<span class="size-1.5 rounded-full bg-amber-500" />
										<span>
											{{ __("Compte") }} {{ party_rule.prefix }}* ({{ party_rule.label }}) →
											{{ party_rule.side === 'Credit' ? __('Crédit') : __('Débit') }}
										</span>
									</div>
								</div>

								<div class="pt-3">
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
							</div>

						</div>
					</div>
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
/* Classic Frappe FormControl polish inside the sheet */
.frappe-form-grid :deep(label),
.frappe-form-grid :deep([data-slot="label"]) {
	font-size: 12px !important;
	font-weight: 500 !important;
	color: #525c68 !important;
	margin-bottom: 4px !important;
}

.frappe-form-grid :deep(input:not([type="checkbox"])),
.frappe-form-grid :deep(select),
.frappe-form-grid :deep(button[role="combobox"]) {
	height: 32px !important;
	min-height: 32px !important;
	border-radius: 4px !important;
	border-color: #d1d8dd !important;
	background-color: #f8f9fa !important;
	font-size: 13px !important;
	color: #1f272e !important;
	transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease;
}

.frappe-form-grid :deep(input:not([type="checkbox"]):focus),
.frappe-form-grid :deep(select:focus),
.frappe-form-grid :deep(button[role="combobox"]:focus) {
	background-color: #ffffff !important;
	border-color: #2490ef !important;
	box-shadow: 0 0 0 2px rgba(36, 144, 239, 0.15) !important;
	outline: none !important;
}

.frappe-form-grid :deep(input:disabled),
.frappe-form-grid :deep(select:disabled) {
	background-color: #f4f5f7 !important;
	color: #525c68 !important;
	opacity: 1 !important;
}

/* Odoo-style chevron status pipeline */
.odoo-statusbar {
	display: inline-flex;
	align-items: stretch;
	border: 1px solid #d1d8dd;
	border-radius: 4px;
	overflow: hidden;
	background: #ffffff;
}

.odoo-stage {
	position: relative;
	padding: 4px 14px 4px 18px;
	font-size: 12px;
	font-weight: 600;
	color: #8d99a6;
	background: #ffffff;
	line-height: 1.4;
	user-select: none;
}

.odoo-stage:first-child {
	padding-left: 12px;
}

.odoo-stage + .odoo-stage {
	border-left: 1px solid #d1d8dd;
}

.odoo-stage.is-done {
	color: #36414c;
	background: #f4f5f7;
}

.odoo-stage.is-active.is-draft {
	color: #92400e;
	background: #fef3c7;
}

.odoo-stage.is-active.is-posted {
	color: #065f46;
	background: #d1fae5;
}
</style>

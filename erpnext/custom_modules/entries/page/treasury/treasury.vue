<!-- Treasury Transaction — Frappe UI island page for Entries (Banque / Caisse / OD).

     Routes (props.route / props.query):
       - /app/treasury                     → list with KPI strip, journal pills & CSV export
       - /app/treasury/creation            → new entry (optional query params
         source_doctype, source_name, date_operation, ref_doc, journal)
       - /app/treasury/modify/<MVT>        → edit a saved entry
       - /app/treasury/inspect/<MVT>       → read-only view
       - /app/treasury/<MVT>               → redirected to inspect
     Three modes share one screen: creation and modify are editable, inspect
     is fully read-only. Entreprise/Exercice never come from the client: the
     controller takes them from the accounting context on before_insert,
     get_list is scoped server-side, and entries.api.open_entry enforces
     existence, permissions, context match, and can_modify. -->
<script setup>
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref, watch } from "vue";
import { useHost } from "@framework/ui/island";
import { FormControl } from "frappe-ui";

import DocumentViewer from "./document_viewer.vue";
import EntryLinesGrid from "./entry_lines_grid.vue";
import ModelDialogs from "./model_dialogs.vue";
import DocumentSlideOver from "./DocumentSlideOver.vue";
import AttachFacturationModal from "./AttachFacturationModal.vue";

// ── page constants ───────────────────────────────────────────────────────────
const DOCTYPE = "Treasury Transaction";
const PAGE = "treasury";
const TITLE = "Treasury Transaction";
const DEFAULT_JOURNAL = "BQ";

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

const METHOD = "erpnext.custom_modules.entries.api";
const COMPTE_SEARCH = "erpnext.custom_modules.organization.tiers_accounts.compte_search";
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

const TN_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});
function fmt_tn(val) {
	return TN_FMT.format(flt(val));
}
function fmt_date_fr(iso) {
	if (!iso || typeof iso !== "string" || !iso.includes("-")) return iso || "—";
	const [y, m, d] = iso.split("-");
	if (!y || !m || !d) return iso;
	return `${d}-${m}-${y}`;
}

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
const row_attachments = ref({});
const slide_doc = ref({ open: false, url: "", source_doctype: "", source_name: "", filename: "" });
const attach_open = ref(false);

function open_slide_doc(info) {
	if (!info?.attachment) return;
	slide_doc.value = {
		open: true,
		url: info.attachment,
		source_doctype: info.source_doctype || "",
		source_name: info.source_name || "",
		filename: info.file_name || "",
	};
}
function close_slide_doc() {
	slide_doc.value = { ...slide_doc.value, open: false };
}
async function load_row_attachments() {
	const names = (entries.value || []).map((r) => r.name).filter(Boolean);
	if (!names.length) {
		row_attachments.value = {};
		return;
	}
	try {
		row_attachments.value = (await frappe.xcall(`${METHOD}.get_entries_source_attachments`, {
			entry_doctype: DOCTYPE,
			names: JSON.stringify(names),
		})) || {};
	} catch (_e) {
		row_attachments.value = {};
	}
}
function on_source_attached(res) {
	if (!doc.value || !res) return;
	doc.value.source_doctype = res.source_doctype || "";
	doc.value.source_name = res.source_name || "";
	if (mode.value === "creation") {
		if (res.mvt && !doc.value.mvt) doc.value.mvt = res.mvt;
		if (res.reference_number && !doc.value.ref_doc) doc.value.ref_doc = res.reference_number;
		if (res.journal) doc.value.journal = res.journal;
	}
	source_attachment.value = res.attachment || "";
	viewer_collapsed.value = true;
	frappe.show_alert({ message: __("Document rattaché : {0}", [res.source_name]), indicator: "green" });
	nextTick(sync_desk_buttons);
}
const exporting_csv = ref(false);
const total_rows = ref(0);
const page = ref(1);
const list_search = ref("");
const list_journal = ref("all");
const date_from = ref("");
const date_to = ref("");

const journal_records = ref([]);
const journal_options = computed(() =>
	journal_records.value.map((j) => ({
		label: j.journal_name ? `${j.name} — ${j.journal_name}` : j.name,
		value: j.name,
	}))
);

const list_stats = ref({
	total_count: 0,
	total_debit: 0,
	total_credit: 0,
	posted_count: 0,
	by_journal: [],
});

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

async function load_list_stats() {
	if (!context_entreprise() || !context_exercice()) return;
	try {
		const res = await frappe.xcall(`${METHOD}.get_treasury_list_stats`, {
			date_from: date_from.value || "",
			date_to: date_to.value || "",
		});
		if (res) list_stats.value = res;
	} catch {
		// stats are informational; leave previous values
	}
}

async function load_entries() {
	if (!context_entreprise() || !context_exercice()) return;
	entries_loading.value = true;
	try {
		const filters = list_filters();
		const args = {
			doctype: DOCTYPE,
			fields: ["name", "mvt", "date_operation", "journal", "ref_doc", "libelle", "total_debit", "total_credit", "status"],
			filters,
			order_by: "date_operation desc, creation desc",
			limit_start: (page.value - 1) * PAGE_SIZE,
			limit_page_length: PAGE_SIZE,
		};
		const term = list_search.value.trim();
		if (term) {
			args.or_filters = [
				["name", "like", `%${term}%`],
				["mvt", "like", `%${term}%`],
				["ref_doc", "like", `%${term}%`],
				["journal", "like", `%${term}%`],
				["libelle", "like", `%${term}%`],
			];
		}
		entries.value = await frappe.xcall("frappe.client.get_list", args);
		const count_args = { doctype: DOCTYPE, fields: [{ COUNT: "name", as: "n" }], filters };
		if (term) count_args.or_filters = args.or_filters;
		const counted = await frappe.xcall("frappe.client.get_list", count_args);
		total_rows.value = (counted && counted[0] && counted[0].n) || 0;
		if (total_rows.value && page.value > total_pages.value) {
			page.value = total_pages.value;
			args.limit_start = (page.value - 1) * PAGE_SIZE;
			entries.value = await frappe.xcall("frappe.client.get_list", args);
		}
		await load_row_attachments();
	} finally {
		entries_loading.value = false;
	}
}

async function refresh_list() {
	await Promise.all([load_entries(), load_list_stats()]);
}

const total_pages = computed(() => Math.max(1, Math.ceil(total_rows.value / PAGE_SIZE)));
const range_label = computed(() => {
	if (!total_rows.value) return "";
	const start = (page.value - 1) * PAGE_SIZE + 1;
	const end = Math.min(page.value * PAGE_SIZE, total_rows.value);
	return `${start}–${end} sur ${total_rows.value}`;
});

const journal_pills = computed(() => {
	const pills = [{ code: "all", label: __("Tous"), count: list_stats.value.total_count || 0 }];
	for (const row of list_stats.value.by_journal || []) {
		if (row.journal && row.journal !== "—") {
			pills.push({ code: row.journal, label: row.journal, count: row.count });
		}
	}
	return pills;
});

const top_journals = computed(() => (list_stats.value.by_journal || []).slice(0, 3));
const kpi_journal_labels = computed(() => {
	if (!top_journals.value.length) return "—";
	return top_journals.value.map((r) => r.journal).join(" / ");
});
const kpi_journal_counts = computed(() => {
	if (!top_journals.value.length) return "0";
	return top_journals.value.map((r) => r.count).join(" / ");
});
const kpi_all_journals_text = computed(() => {
	const codes = (list_stats.value.by_journal || []).map((r) => r.journal).filter((c) => c && c !== "—");
	return codes.length ? `${__("Journaux")} ${codes.slice(0, 5).join(" · ")}` : __("Tous journaux");
});
const kpi_volume = computed(() => {
	if (list_journal.value === "all" && !list_search.value.trim()) {
		return flt(list_stats.value.total_debit);
	}
	return entries.value.reduce((s, r) => s + flt(r.total_debit), 0);
});
const kpi_balance_diff = computed(() => {
	if (list_journal.value === "all" && !list_search.value.trim()) {
		return flt(list_stats.value.total_debit) - flt(list_stats.value.total_credit);
	}
	return (
		entries.value.reduce((s, r) => s + flt(r.total_debit), 0) -
		entries.value.reduce((s, r) => s + flt(r.total_credit), 0)
	);
});
const kpi_balanced = computed(() => Math.abs(kpi_balance_diff.value) < 0.001);
const kpi_posted_pct = computed(() => {
	const total = list_stats.value.total_count || 0;
	if (!total) return 0;
	return Math.round(((list_stats.value.posted_count || 0) / total) * 100);
});

function select_journal_pill(code) {
	if (list_journal.value === code) return;
	list_journal.value = code;
	page.value = 1;
	load_entries();
}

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
	refresh_list();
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
	refresh_list();
}

async function export_csv() {
	if (!context_entreprise() || !context_exercice()) return;
	exporting_csv.value = true;
	try {
		const filters = list_filters();
		const args = {
			doctype: DOCTYPE,
			fields: ["ref_doc", "status", "date_operation", "journal", "mvt", "libelle", "total_debit", "total_credit"],
			filters,
			order_by: "date_operation desc, creation desc",
			limit_page_length: 5000,
		};
		const term = list_search.value.trim();
		if (term) {
			args.or_filters = [
				["name", "like", `%${term}%`],
				["mvt", "like", `%${term}%`],
				["ref_doc", "like", `%${term}%`],
				["journal", "like", `%${term}%`],
				["libelle", "like", `%${term}%`],
			];
		}
		const rows = (await frappe.xcall("frappe.client.get_list", args)) || [];
		const esc = (v) => {
			const s = String(v ?? "").replace(/"/g, '""');
			return /[;"\n\r,]/.test(s) ? `"${s}"` : s;
		};
		const header = ["Ref", "Status", "Date Operation", "Journal", "MVT", "Libelle", "Tot Debit", "Tot Credit"].join(";");
		const body = rows.map((d) =>
			[
				d.ref_doc || d.name,
				d.status || "",
				d.date_operation || "",
				d.journal || "",
				d.mvt || d.name,
				d.libelle || "",
				flt(d.total_debit).toFixed(3),
				flt(d.total_credit).toFixed(3),
			]
				.map(esc)
				.join(";")
		);
		const csv = "\uFEFF" + [header, ...body].join("\n");
		const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
		const url = URL.createObjectURL(blob);
		const a = document.createElement("a");
		a.href = url;
		const slug = (context_entreprise() || "treasury").replace(/[^a-zA-Z0-9_-]+/g, "_");
		a.download = `treasury_transactions_${slug}.csv`;
		a.click();
		URL.revokeObjectURL(url);
		frappe.show_alert({ message: __("Export CSV téléchargé ({0} lignes)", [rows.length]), indicator: "green" });
	} catch (error) {
		frappe.show_alert({ message: extract_error(error), indicator: "red" });
	} finally {
		exporting_csv.value = false;
	}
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
const is_new = computed(() => mode.value === "creation");
const has_source = computed(() => Boolean(doc.value?.source_doctype && doc.value?.source_name));
const show_tresorerie = computed(() => Boolean(Number(frappe.boot?.axeane_context?.flux_tresorerie_autorise)));

const derived_mois = computed(() => {
	const d = doc.value?.date_operation || "";
	return d.includes("-") ? d.split("-")[1] || "" : "";
});
const derived_jour = computed(() => {
	const d = doc.value?.date_operation || "";
	return d.includes("-") ? d.split("-")[2] || "" : "";
});

// Live totals for the 4 KPI cards matching the HTML design
const form_active_rows = computed(() =>
	(doc.value?.lines || []).filter((line) => line.account || flt(line.debit) || flt(line.credit)).length
);
const form_total_debit = computed(() =>
	flt((doc.value?.lines || []).reduce((sum, line) => sum + flt(line.debit), 0))
);
const form_total_credit = computed(() =>
	flt((doc.value?.lines || []).reduce((sum, line) => sum + flt(line.credit), 0))
);
const form_solde = computed(() => Number((form_total_debit.value - form_total_credit.value).toFixed(3)));
const form_balanced = computed(() => Math.abs(form_solde.value) < 0.001);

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

const status_label_for = (s) => (s === "Comptabilise" ? "Comptabilise" : "Brouillon");
const status_label = computed(() => status_label_for(status.value));

const currency_options = ref([]);

async function load_journal_and_devise_options() {
	const journals = await frappe.xcall("frappe.client.get_list", {
		doctype: "Journal",
		fields: ["name", "journal_name", "journal_type"],
		filters: { disabled: 0 },
		order_by: "journal_code asc",
		limit_page_length: 0,
	});
	journal_records.value = journals || [];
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

// ── dynamic Chart of Account lookup for quick templates & 532* auto-balance ──
async function search_account_prefix(prefix) {
	const rows = await frappe.xcall(COMPTE_SEARCH, {
		doctype: "Chart of Account",
		txt: prefix,
		searchfield: "name",
		start: 0,
		page_len: 50,
	});
	return (rows || []).filter((r) => String(r.account_number || "").startsWith(prefix));
}

async function find_bank_account_for_journal(journal_code) {
	const rows532 = await search_account_prefix("532");
	const code = String(journal_code || "").trim().toUpperCase();
	if (rows532.length) {
		if (code && code !== "BQ") {
			const match = rows532.find((r) =>
				String(r.account_name || "").toUpperCase().includes(code)
			);
			if (match) return match;
		}
		return rows532[0];
	}
	const rows53 = await search_account_prefix("53");
	return rows53[0] || null;
}

function make_row_from_account(acct, libelle, debit, credit) {
	return {
		account: acct?.name || "",
		account_number: acct?.account_number || "",
		account_name: acct?.account_name || "",
		libelle: libelle || "",
		fact: "",
		tresorerie: "",
		debit: debit ? flt(debit) : "",
		credit: credit ? flt(credit) : "",
	};
}

async function apply_preset(kind) {
	if (!doc.value || is_inspect.value) return;
	try {
		const bank = await find_bank_account_for_journal(doc.value.journal);
		if (!bank) {
			frappe.show_alert({
				message: __("Aucun compte bancaire 532*/53* trouvé dans le plan comptable."),
				indicator: "orange",
			});
			return;
		}
		if (kind === "entree_client") {
			const clients = await search_account_prefix("411");
			const lib = doc.value.libelle || __("Encaissement client");
			doc.value.libelle = lib;
			doc.value.lines = [
				make_row_from_account(bank, lib, "", ""),
				make_row_from_account(clients[0] || null, lib, "", ""),
			];
		} else if (kind === "sortie_fourn") {
			const suppliers = await search_account_prefix("401");
			const lib = doc.value.libelle || __("Règlement fournisseur");
			doc.value.libelle = lib;
			doc.value.lines = [
				make_row_from_account(suppliers[0] || null, lib, "", ""),
				make_row_from_account(bank, lib, "", ""),
			];
		} else if (kind === "comm_tva") {
			const comm = await search_account_prefix("627");
			const tva = await search_account_prefix("43666");
			const lib = doc.value.libelle || __("Commissions bancaires + TVA 19%");
			doc.value.libelle = lib;
			doc.value.lines = [
				make_row_from_account(comm[0] || null, lib, "", ""),
				make_row_from_account(tva[0] || null, lib, "", ""),
				make_row_from_account(bank, lib, "", ""),
			];
		}
		frappe.show_alert({ message: __("Modèle appliqué — saisissez les montants."), indicator: "blue" });
	} catch (error) {
		frappe.show_alert({ message: extract_error(error), indicator: "red" });
	}
}

async function auto_balance_on_bank() {
	if (!doc.value || is_inspect.value) return;
	const diff = form_solde.value;
	if (Math.abs(diff) < 0.001) {
		frappe.show_alert({
			message: __("L'écriture est déjà équilibrée (Solde 0,000)."),
			indicator: "green",
		});
		return;
	}
	try {
		const bank = await find_bank_account_for_journal(doc.value.journal);
		if (!bank) {
			frappe.show_alert({
				message: __("Aucun compte 532*/53* trouvé pour équilibrer."),
				indicator: "orange",
			});
			return;
		}
		const amount = Math.abs(diff);
		const debit = diff < 0 ? amount : "";
		const credit = diff > 0 ? amount : "";
		const lib = doc.value.apply_libelle_to_lines ? doc.value.libelle || "" : doc.value.libelle || "";
		doc.value.lines.push(make_row_from_account(bank, lib, debit, credit));
		frappe.show_alert({
			message: __("Équilibré sur {0} · {1}", [bank.account_number, bank.account_name]),
			indicator: "green",
		});
	} catch (error) {
		frappe.show_alert({ message: extract_error(error), indicator: "red" });
	}
}

// ── init (creation / modify / inspect) ───────────────────────────────────────
async function init_new() {
	form_error.value = null;
	page_error.value = null;
	can_modify.value = true;
	status.value = "Brouillon";
	source_attachment.value = "";
	viewer_collapsed.value = true;
	const q = props.query || {};
	const source_doctype = q.source_doctype || "";
	const source_name = q.source_name || "";
	if (source_doctype && source_name) {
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
	viewer_collapsed.value = true;
	loading_doc.value = true;
	try {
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

	if (mode.value === "creation" && (defaults.lines || []).length && !doc.value.lines.some((l) => l.account)) {
		apply_model_lines(defaults.lines);
	}
}

function apply_model_lines(lines) {
	doc.value.lines = (lines || []).map((line) => ({
		account: line.account || "",
		libelle: line.libelle || "",
		fact: line.fact || "",
		tresorerie: "",
		debit: flt(line.debit) || "",
		credit: flt(line.credit) || "",
	}));
}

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
	if (window.frappe?.get_route?.()?.[0] !== PAGE) return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();

	if (mode.value === "list") {
		if (context_entreprise() && context_exercice()) {
			p.add_inner_button(__("Exporter CSV"), () => export_csv());
			p.set_primary_action(__("Add Treasury Transaction"), () => new_entry());
		}
		return;
	}

	p.add_inner_button(__("← Liste"), () => go_back());

	if (source_attachment.value) {
		p.add_inner_button(__("Voir document"), () => {
			open_slide_doc({
				attachment: source_attachment.value,
				source_doctype: doc.value?.source_doctype || "",
				source_name: doc.value?.source_name || "",
				file_name: "",
			});
		});
	}
	if (mode.value !== "inspect" || can_modify.value) {
		p.add_inner_button(
			has_source.value ? __("Changer document") : __("Joindre document"),
			() => { attach_open.value = true; }
		);
	}

	if (mode.value !== "inspect") {
		if (has_source.value) {
			p.add_inner_button(__("Modifier la ligne source"), () => open_source());
		}
		p.add_inner_button(__("Appel Modèle"), () => model_dialogs_ref.value?.open_appel());
		p.add_inner_button(__("Enreg. Modèle"), () => model_dialogs_ref.value?.open_enreg());
	}

	if (mode.value === "modify") {
		p.add_inner_button(__("Consulter"), () => frappe.set_route(PAGE, "inspect", doc.value.name));
		p.add_inner_button(__("Supprimer"), () => delete_entry());
	}

	if (mode.value === "inspect" && has_source.value) {
		p.add_inner_button(__("Voir la source"), () => open_source());
	}

	if (mode.value === "inspect" && can_modify.value) {
		p.set_primary_action(__("Modifier"), () => frappe.set_route(PAGE, "modify", doc.value.name));
	} else if (mode.value !== "inspect") {
		p.set_primary_action(__("Save"), () => save_entry());
	}
}

watch(
	[mode, has_source, source_attachment, viewer_collapsed, can_modify, () => doc.value?.name, () => doc.value?.mvt],
	() => {
		nextTick(sync_desk_buttons);
	}
);

onMounted(async () => {
	update_viewport_mode();
	window.addEventListener("resize", update_viewport_mode);
	window.$(document).on("page-change.treasury-island", () => nextTick(sync_desk_buttons));
	setTimeout(sync_desk_buttons, 60);
	await load_journal_and_devise_options();
});

onUnmounted(() => {
	window.removeEventListener("resize", update_viewport_mode);
	window.$(document).off("page-change.treasury-island");
	stop_resize();
	clear_desk_buttons();
});

watch(
	() => props.route,
	(route) => {
		if (!route?.length) {
			emit("title", __(TITLE));
			refresh_list();
			return;
		}
		const head = route[0];
		if (head === "creation") {
			emit("title", `${__(TITLE)} · ${__("New Treasury Transaction")}`);
			init_new();
			return;
		}
		if (head === "modify" || head === "inspect") {
			if (!route[1]) {
				page_error.value = [__("Cette route demande le numéro d'une écriture.")];
				emit("title", __(TITLE));
				return;
			}
			const word = head === "modify" ? "Modification" : "Consultation";
			emit("title", `${__(TITLE)} · ${__(word)} ${route[1]}`);
			init_record(route[1], head);
			return;
		}
		frappe.set_route(PAGE, "inspect", head);
	},
	{ immediate: true }
);

function journal_badge_class(code) {
	const j = String(code || "").trim().toUpperCase();
	if (j === "ATB") return "tr-jrn-ATB";
	if (j === "BTK") return "tr-jrn-BTK";
	if (j === "BQ") return "tr-jrn-BQ";
	if (j === "CA") return "tr-jrn-CA";
	if (j === "AC") return "tr-jrn-AC";
	if (j === "VT") return "tr-jrn-VT";
	return "tr-jrn-default";
}
</script>

<template>
	<div
		class="entries-island h-full"
		:class="[
			is_dark ? 'is-dark' : '',
			mode !== 'list' && show_split_viewer && is_desktop ? 'overflow-hidden' : 'overflow-y-auto',
			is_resizing ? 'select-none' : '',
		]"
	>
		<!-- Render error captured within the island -->
		<div v-if="render_error" class="mx-auto w-full max-w-[1440px] px-4 pt-4">
			<pre class="et-err-box whitespace-pre-wrap rounded-xl p-3.5 text-[13px]">{{ render_error }}</pre>
		</div>

		<!-- ══ VIEW 1: FULL-PAGE LIST ══════════════════════════════════════════ -->
		<div v-if="mode === 'list'" class="min-h-full">
			<main class="mx-auto max-w-[1440px] space-y-4 p-4 pb-16">
				<!-- No context entreprise/exercice -->
				<div v-if="!context_entreprise() || !context_exercice()" class="et-card rounded-xl p-10 text-center">
					<h3 class="et-strong text-[15px] font-semibold">
						{{ __("Choisissez une entreprise et un exercice dans le contexte comptable") }}
					</h3>
					<p class="et-lbl mx-auto mt-1.5 max-w-sm text-[13px]">
						{{ __("Les écritures de trésorerie suivent l'entreprise et l'exercice du contexte comptable.") }}
					</p>
				</div>

				<template v-else>
					<!-- Context Sub-bar -->
					<div class="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
						<div class="et-lbl flex items-center gap-2">
							<span class="font-semibold et-strong">{{ context_headline() }}</span>
							<span class="et-faint">·</span>
							<span>{{ kpi_all_journals_text }}</span>
						</div>
						<span class="et-badge-ok inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-mono text-[11px] font-medium">
							{{ list_stats.total_count }} {{ __("écritures") }}
						</span>
					</div>

					<!-- KPI Strip (4 cards matching HTML design) -->
					<div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
						<div class="et-card rounded-xl p-3.5">
							<div class="et-lbl text-[11px] font-semibold uppercase tracking-wider">{{ __("Mouvements (vue)") }}</div>
							<div class="et-strong mt-1 font-mono text-[20px] font-bold tabular-nums">{{ total_rows }}</div>
							<div class="et-lbl mt-0.5 truncate text-[12px]">{{ kpi_all_journals_text }}</div>
						</div>
						<div class="et-card rounded-xl p-3.5">
							<div class="et-debit text-[11px] font-semibold uppercase tracking-wider">{{ __("Volume total (TND)") }}</div>
							<div class="et-debit mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(kpi_volume) }}</div>
							<div class="et-lbl mt-0.5 text-[12px]">{{ __("Tot Débit = Tot Crédit") }}</div>
						</div>
						<div class="et-card rounded-xl p-3.5">
							<div class="et-link text-[11px] font-semibold uppercase tracking-wider">{{ kpi_journal_labels }}</div>
							<div class="et-link mt-1 font-mono text-[20px] font-bold tabular-nums">{{ kpi_journal_counts }}</div>
							<div class="et-lbl mt-0.5 text-[12px]">{{ __("Répartition par journal") }}</div>
						</div>
						<div class="et-card rounded-xl p-3.5">
							<div class="et-lbl text-[11px] font-semibold uppercase tracking-wider">{{ __("Équilibre D / C") }}</div>
							<div
								class="mt-1 font-mono text-[20px] font-bold tabular-nums"
								:class="kpi_balanced ? 'et-debit' : 'et-credit'"
							>
								{{ fmt_tn(kpi_balance_diff) }} TND
							</div>
							<div class="et-lbl mt-0.5 text-[12px]">{{ kpi_posted_pct }}% {{ __("comptabilisées") }}</div>
						</div>
					</div>

					<!-- List Table Card -->
					<div class="et-card overflow-hidden rounded-xl">
						<!-- Filter bar: Journal Pills + Search + Date Range -->
						<div class="et-card-bar flex flex-wrap items-center justify-between gap-2.5 p-3">
							<div class="flex flex-wrap items-center gap-1.5">
								<button
									v-for="pill in journal_pills"
									:key="pill.code"
									type="button"
									class="inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-[11.5px] font-medium transition-colors"
									:class="list_journal === pill.code ? 'tr-pill-active' : 'tr-pill-idle'"
									@click="select_journal_pill(pill.code)"
								>
									<span>{{ pill.label }}</span>
									<span
										class="font-mono text-[11px]"
										:class="list_journal === pill.code ? 'opacity-80' : 'et-faint'"
									>
										{{ pill.count }}
									</span>
								</button>
							</div>

							<div class="flex flex-wrap items-center gap-2">
								<div class="relative w-56 sm:w-64">
									<svg class="et-faint pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
										<circle cx="11" cy="11" r="8" />
										<path d="m21 21-4.3-4.3" />
									</svg>
									<input
										v-model="list_search"
										type="search"
										:placeholder="__('Réf, MVT, journal...')"
										class="et-input h-8 w-full pl-8 text-[12.5px]"
										@input="on_search_input"
									/>
								</div>

								<div class="hidden items-center gap-1 sm:flex">
									<input
										v-model="date_from"
										type="date"
										class="et-input h-8 w-[132px] font-mono text-[11.5px]"
										@change="on_list_filter_change"
									/>
									<span class="et-faint text-[11px]">→</span>
									<input
										v-model="date_to"
										type="date"
										class="et-input h-8 w-[132px] font-mono text-[11.5px]"
										@change="on_list_filter_change"
									/>
								</div>

								<button
									v-if="has_active_filters"
									type="button"
									class="et-btn-ghost h-8 rounded-lg px-2.5 text-[11.5px] font-medium"
									@click="clear_list_filters"
								>
									{{ __("Réinitialiser") }}
								</button>
							</div>
						</div>

						<div class="overflow-x-auto">
							<table class="w-full min-w-[780px] border-collapse text-left text-[12px]">
								<thead>
									<tr class="et-grid-head text-[10.5px] uppercase tracking-wider">
										<th class="px-3 py-2.5 font-semibold">{{ __("Ref / N° doc") }}</th>
										<th class="px-3 py-2.5 font-semibold">{{ __("Status") }}</th>
										<th class="px-3 py-2.5 font-semibold">{{ __("Date Operation") }}</th>
										<th class="px-3 py-2.5 font-semibold">{{ __("Journal") }}</th>
										<th class="px-3 py-2.5 font-semibold">{{ __("MVT / ID") }}</th>
										<th class="px-3 py-2.5 text-right font-semibold">{{ __("Tot Debit") }}</th>
										<th class="px-3 py-2.5 text-right font-semibold">{{ __("Tot Credit") }}</th>
										<th class="px-3 py-2.5 text-center font-semibold">{{ __("Document") }}</th>
										<th class="px-3 py-2.5 text-right font-semibold">{{ __("Action") }}</th>
									</tr>
								</thead>
								<tbody class="et-grid-body">
									<template v-if="entries_loading">
										<tr v-for="i in 6" :key="i">
											<td v-for="j in 9" :key="j" class="px-3 py-3">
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
											<td class="et-link whitespace-nowrap px-3 py-2.5 font-mono font-semibold">
								<span class="block max-w-[180px] truncate" :title="row.ref_doc || row.name">{{ row.ref_doc || row.name }}</span>
							</td>
											<td class="px-3 py-2.5">
												<span
													class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap"
													:class="row.status === 'Comptabilise' ? 'et-badge-ok' : 'et-badge-warn'"
												>
													{{ status_label_for(row.status) }}
												</span>
											</td>
											<td class="et-lbl whitespace-nowrap px-3 py-2.5 font-mono">
												{{ fmt_date_fr(row.date_operation) }}
											</td>
											<td class="px-3 py-2.5">
												<span v-if="row.journal" class="tr-jrn-pill font-mono" :class="journal_badge_class(row.journal)">
													{{ row.journal }}
												</span>
												<span v-else class="et-faint">—</span>
											</td>
											<td class="et-lbl whitespace-nowrap px-3 py-2.5 font-mono">
												{{ row.mvt || row.name }}
											</td>
											<td class="et-strong px-3 py-2.5 text-right font-mono font-semibold tabular-nums">
												{{ fmt_tn(row.total_debit) }}
											</td>
											<td class="et-strong px-3 py-2.5 text-right font-mono font-semibold tabular-nums">
												{{ fmt_tn(row.total_credit) }}
											</td>
											<td class="px-3 py-2.5 text-center">
												<button v-if="row_attachments[row.name]?.attachment" type="button" class="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700 transition hover:bg-blue-100" :title="row_attachments[row.name]?.file_name || row_attachments[row.name]?.source_name" @click.stop="open_slide_doc(row_attachments[row.name])">{{ __("Voir") }}</button>
												<span v-else class="et-faint">—</span>
											</td>
											<td class="px-3 py-2.5 text-right">
												<button
													type="button"
													class="et-btn et-btn-outline h-7 px-2.5 text-[11.5px]"
													@click.stop="open_entry(row)"
												>
													{{ __("Ouvrir") }}
												</button>
											</td>
										</tr>
									</template>
									<template v-else>
										<tr>
											<td colspan="9" class="px-6 py-12 text-center">
												<p class="et-strong text-[13.5px] font-semibold">{{ __("Aucun résultat") }}</p>
												<p class="et-lbl mt-1 text-[12px]">
													{{ __("Aucune écriture de trésorerie ne correspond aux filtres actifs.") }}
												</p>
											</td>
										</tr>
									</template>
								</tbody>
							</table>
						</div>

						<div v-if="!entries_loading && total_rows > 0" class="et-card-foot flex items-center justify-between px-4 py-2.5">
							<span class="et-lbl text-[12px]">{{ range_label }}</span>
							<div class="flex items-center gap-1.5">
								<button
									type="button"
									class="et-btn et-btn-outline h-7 px-2.5 text-[11.5px]"
									:disabled="page <= 1"
									@click="go_to_page(page - 1)"
								>
									{{ __("Précédent") }}
								</button>
								<button
									type="button"
									class="et-btn et-btn-outline h-7 px-2.5 text-[11.5px]"
									:disabled="page >= total_pages"
									@click="go_to_page(page + 1)"
								>
									{{ __("Suivant") }}
								</button>
							</div>
						</div>
					</div>
				</template>
			</main>
		</div>

		<!-- ══ VIEW 2: FULL-PAGE NEW / EDIT / INSPECT FORM ═════════════════════ -->
		<div v-else class="flex flex-col" :class="show_split_viewer && is_desktop ? 'h-full overflow-hidden' : 'min-h-full'">
			<div
				ref="split_container_ref"
				class="flex-1"
				:class="show_split_viewer ? 'flex min-h-0 flex-col overflow-hidden lg:flex-row' : ''"
			>
				<!-- Left Pane: Document Viewer (when linked to source attachment) -->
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
						:class="show_split_viewer ? 'max-w-full p-4 pb-10' : 'max-w-[1320px] p-4 pb-12'"
					>
						<!-- Page-level error -->
						<div v-if="page_error?.length" class="et-err-box rounded-xl p-4">
							<div class="text-[13px] font-semibold">{{ __("Vérifiez les points suivants") }}</div>
							<ul class="mt-2 list-disc space-y-1 pl-5 text-[13px]">
								<li v-for="(message, index) in page_error" :key="index">{{ message }}</li>
							</ul>
						</div>

						<template v-else>
							<!-- Loading skeleton -->
							<div v-if="loading_doc" class="et-card rounded-xl p-6">
								<div class="et-skeleton h-10 w-64 animate-pulse rounded-lg" />
								<div class="mt-6 grid grid-cols-1 gap-4 md:grid-cols-3">
									<div v-for="i in 9" :key="i" class="et-skeleton h-9 animate-pulse rounded-lg" />
								</div>
								<div class="et-skeleton mt-6 h-36 animate-pulse rounded-lg" />
							</div>

							<template v-else-if="doc">
								<!-- Company Banner + Quick Templates -->
								<div class="tr-banner flex flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-2.5 text-[12px]">
									<div class="flex flex-wrap items-center gap-2 font-semibold">
										<svg class="size-4 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
											<path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z" />
											<path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2" />
											<path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2" />
											<path d="M10 6h4M10 10h4M10 14h4M10 18h4" />
										</svg>
										<span>{{ context_headline() || __("Contexte comptable") }}</span>
										<span class="opacity-50">·</span>
										<span class="tr-jrn-pill font-mono" :class="journal_badge_class(doc.journal || DEFAULT_JOURNAL)">
											{{ doc.journal || DEFAULT_JOURNAL }}
										</span>
										<span v-if="doc.mvt" class="font-mono text-[11.5px] opacity-85">{{ doc.mvt }}</span>
										<span
											class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold"
											:class="status === 'Comptabilise' ? 'et-badge-ok' : 'et-badge-warn'"
										>
											{{ is_new ? __("Not Saved") : status_label }}
										</span>
										<button
											v-if="has_source"
											type="button"
											class="et-source-chip inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium"
											@click="open_source"
										>
											{{ `${__(doc.source_doctype)} ${doc.source_name}` }}
										</button>
									</div>

									<div v-if="!is_inspect" class="flex flex-wrap items-center gap-1.5">
										<span class="mr-1 font-medium opacity-85">{{ __("Modèles rapides :") }}</span>
										<button type="button" class="tr-preset-btn" @click="apply_preset('entree_client')">
											{{ __("Entrée client") }}
										</button>
										<button type="button" class="tr-preset-btn" @click="apply_preset('sortie_fourn')">
											{{ __("Sortie fournisseur") }}
										</button>
										<button type="button" class="tr-preset-btn" @click="apply_preset('comm_tva')">
											{{ __("Comm + TVA 19%") }}
										</button>
										<button type="button" class="tr-balance-btn" @click="auto_balance_on_bank">
											{{ __("Équilibrer sur 532*") }}
										</button>
									</div>
								</div>

								<!-- Inline save / delete error banner -->
								<div v-if="form_error?.length" class="et-err-box rounded-xl px-4 py-3 text-[13px]">
									<div class="font-semibold">{{ __("Impossible d'enregistrer l'écriture") }}</div>
									<ul class="mt-1 list-disc space-y-0.5 pl-5">
										<li v-for="(message, index) in form_error" :key="index">{{ message }}</li>
									</ul>
								</div>

								<!-- Header Fields Card (3-column layout matching HTML design) -->
								<section class="et-card rounded-xl p-4">
									<div class="frappe-form-grid grid grid-cols-1 gap-x-5 gap-y-3.5 md:grid-cols-3">
										<div class="space-y-3.5">
											<div>
												<FormControl
													v-model="doc.date_operation"
													type="date"
													:label="__('Date Operation')"
													:disabled="true"
												/>
											</div>
											<div>
												<FormControl
													v-model="doc.journal"
													type="select"
													:label="__('Journal')"
													:required="true"
													:options="journal_options"
													:disabled="is_inspect"
												/>
											</div>
											<div>
												<FormControl
													:model-value="derived_mois"
													:label="__('Mois')"
													:disabled="true"
												/>
											</div>
										</div>

										<div class="space-y-3.5">
											<div>
												<FormControl
													v-model="doc.devise"
													type="select"
													:label="__('Devise')"
													:options="currency_options"
													:disabled="is_inspect"
												/>
											</div>
											<div>
												<FormControl
													:model-value="derived_jour"
													:label="__('Jour')"
													:disabled="true"
												/>
											</div>
											<div class="tr-ref-field">
												<FormControl
													v-model="doc.ref_doc"
													:label="__('Ref / N° doc')"
													:placeholder="`${doc.journal || 'BQ'}-... (auto si vide)`"
													:disabled="is_inspect"
												/>
											</div>
										</div>

										<div class="space-y-3.5">
											<div>
												<FormControl
													v-model="doc.libelle"
													:label="__('Libelle')"
													:placeholder="__('Libellé général du mouvement...')"
													:disabled="is_inspect"
												/>
											</div>
											<div class="pt-1">
												<FormControl
													v-model="doc.apply_libelle_to_lines"
													type="checkbox"
													:label="__('Apply libelle to all lines')"
													:disabled="is_inspect"
												/>
											</div>
											<div class="tr-tip-box rounded-lg px-3 py-2 text-[11px] leading-relaxed">
												{{ __("Saisissez la contrepartie (ex.") }}
												<code class="tr-code rounded px-1">627100</code>{{ __(") puis cliquez sur") }}
												<strong>{{ __("Équilibrer sur 532*") }}</strong>.
											</div>
										</div>
									</div>
								</section>

								<!-- Lignes Child Table Card -->
								<section class="et-card overflow-visible rounded-xl">
									<div class="et-card-bar flex flex-wrap items-center justify-between gap-2 rounded-t-xl px-4 py-3">
										<div class="flex items-center gap-2">
											<h2 class="et-strong text-[13.5px] font-semibold">{{ __("Lignes") }}</h2>
											<span class="et-pill-neutral rounded-full px-2 py-0.5 font-mono text-[11px]">
												{{ doc.lines.length }} {{ doc.lines.length > 1 ? __("lignes") : __("ligne") }}
											</span>
										</div>
										<button
											v-if="!is_inspect"
											type="button"
											class="et-btn et-btn-outline h-8 px-3 text-[12px]"
											@click="doc.lines.push(empty_row())"
										>
											<span>+ {{ __("Add row") }}</span>
										</button>
									</div>

									<div class="p-3">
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

								<!-- Totaux Card (Exact 4 KPIs matching HTML design) -->
								<section class="et-card rounded-xl p-4">
									<div class="mb-3 flex flex-wrap items-center justify-between gap-2">
										<h2 class="et-strong text-[13.5px] font-semibold">{{ __("Totaux") }}</h2>
										<span
											class="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium"
											:class="form_balanced ? 'et-badge-ok' : 'et-badge-warn'"
										>
											<span class="size-1.5 rounded-full" :class="form_balanced ? 'bg-emerald-500' : 'bg-amber-500'" />
											<template v-if="form_balanced">{{ __("Équilibré (Débit = Crédit)") }}</template>
											<template v-else>{{ __("Écart de") }} {{ fmt_tn(Math.abs(form_solde)) }} {{ doc.devise || "TND" }}</template>
										</span>
									</div>
									<div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
										<div class="tr-kpi-slate rounded-xl p-3.5">
											<div class="et-lbl text-[11px] font-medium">{{ __("Mvt Compte") }}</div>
											<div class="et-strong mt-1 font-mono text-[20px] font-bold tabular-nums">{{ form_active_rows }}</div>
										</div>
										<div class="tr-kpi-debit rounded-xl p-3.5">
											<div class="et-debit text-[11px] font-medium">{{ __("Tot Debit") }}</div>
											<div class="et-debit mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(form_total_debit) }}</div>
										</div>
										<div class="tr-kpi-credit rounded-xl p-3.5">
											<div class="et-credit text-[11px] font-medium">{{ __("Tot Credit") }}</div>
											<div class="et-credit mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(form_total_credit) }}</div>
										</div>
										<div class="tr-kpi-solde rounded-xl p-3.5">
											<div class="tr-solde-fg text-[11px] font-medium">{{ __("Solde") }}</div>
											<div class="tr-solde-fg mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(form_solde) }}</div>
										</div>
									</div>
								</section>
							</template>
						</template>
					</div>
				</div>
			</div>
		</div>

		<!-- Model dialogs (Appel Modele / Enreg. Modele) -->
		<ModelDialogs
			v-if="doc && mode !== 'inspect'"
			ref="model_dialogs_ref"
			:journal="doc.journal || ''"
			:lines="doc.lines"
			@apply-lines="apply_model_lines"
		/>
		<DocumentSlideOver
			:open="slide_doc.open"
			:url="slide_doc.url"
			:source-doctype="slide_doc.source_doctype"
			:source-name="slide_doc.source_name"
			:filename="slide_doc.filename"
			@close="close_slide_doc"
			@open-source="() => { if (slide_doc.source_doctype && slide_doc.source_name) { close_slide_doc(); frappe.set_route('Form', slide_doc.source_doctype, slide_doc.source_name); } }"
		/>
		<AttachFacturationModal
			:open="attach_open"
			:entry-doctype="DOCTYPE"
			:entry-name="doc?.name || ''"
			:current-source-doctype="doc?.source_doctype || ''"
			:current-source-name="doc?.source_name || ''"
			@close="attach_open = false"
			@attached="on_source_attached"
			@preview="open_slide_doc"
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
	--et-surface-hover: rgba(239, 246, 255, 0.55);
	--et-border: #e2e8f0;
	--et-border-input: #d1d5db;
	--et-divider: #f1f5f9;
	--et-text: #0f172a;
	--et-text-secondary: #334155;
	--et-text-muted: #64748b;
	--et-text-faint: #94a3b8;
	--et-link: #1d4ed8;
	--et-accent-bg: #2563eb;
	--et-accent-hover: #1d4ed8;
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
	--et-brand-bg: rgba(37, 99, 235, 0.08);
	--et-brand-fg: #1e3a8a;
	--et-brand-bd: #bfdbfe;
	--et-solde-bg: rgba(238, 242, 255, 0.65);
	--et-solde-fg: #4338ca;
	--et-solde-bd: #c7d2fe;
	--et-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	--et-viewer-bg: #eef0f3;
	--et-skeleton: #e2e8f0;

	background: var(--et-canvas);
	color: var(--et-text);
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	-webkit-font-smoothing: antialiased;
}

/* ── Exact Frappe Espresso Dark Mode Tokens ──────────────────────────────── */
.entries-island.is-dark,
:global([data-theme="dark"] .entries-island) {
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
	--et-link: #76bef9;
	--et-accent-bg: #2563eb;
	--et-accent-hover: #3b82f6;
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
	--et-brand-bd: #1e3a5f;
	--et-solde-bg: #1f1e3a;
	--et-solde-fg: #a5b4fc;
	--et-solde-bd: #312e81;
	--et-shadow: none;
	--et-viewer-bg: #171717;
	--et-skeleton: #292929;

	color-scheme: dark;
}

/* Base Surface / Text Helpers */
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

/* Badges & Pills */
.et-pill-neutral,
.entries-island :deep(.et-pill-neutral) {
	background: var(--et-surface-track);
	border: 1px solid var(--et-border);
	color: var(--et-text-secondary);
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
.et-source-chip {
	background: var(--et-surface);
	border: 1px solid var(--et-brand-bd);
	color: var(--et-link);
}
.et-err-box {
	background: var(--et-err-bg);
	border: 1px solid var(--et-err-bd);
	color: var(--et-err-fg);
}

/* Filter Pills */
.tr-pill-active {
	background: var(--et-accent-bg);
	border-color: var(--et-accent-bg);
	color: #ffffff;
}
.tr-pill-idle {
	background: var(--et-surface);
	border-color: var(--et-border);
	color: var(--et-text-secondary);
}
.tr-pill-idle:hover {
	background: var(--et-surface-track);
}

/* Journal Pills (matching HTML design: ATB red, BTK blue, BQ slate) */
.tr-jrn-pill {
	display: inline-flex;
	align-items: center;
	padding: 2px 8px;
	border-radius: 9999px;
	font-size: 11px;
	font-weight: 500;
	border: 1px solid var(--et-border);
	white-space: nowrap;
}
.tr-jrn-ATB { background: #fef2f2; color: #b91c1c; border-color: #fecaca; }
.tr-jrn-BTK { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }
.tr-jrn-BQ, .tr-jrn-default { background: var(--et-surface-track); color: var(--et-text-secondary); border-color: var(--et-border); }
.tr-jrn-CA { background: #ecfeff; color: #0e7490; border-color: #a5f3fc; }
.tr-jrn-AC { background: #fffbeb; color: #b45309; border-color: #fde68a; }
.tr-jrn-VT { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }

.entries-island.is-dark .tr-jrn-ATB,
:global([data-theme="dark"] .entries-island .tr-jrn-ATB) { background: #4c0d0d; color: #fca5a5; border-color: #6b1515; }
.entries-island.is-dark .tr-jrn-BTK,
:global([data-theme="dark"] .entries-island .tr-jrn-BTK) { background: #0f233d; color: #76bef9; border-color: #063465; }
.entries-island.is-dark .tr-jrn-CA,
:global([data-theme="dark"] .entries-island .tr-jrn-CA) { background: #0b2f38; color: #67e8f9; border-color: #164e63; }
.entries-island.is-dark .tr-jrn-AC,
:global([data-theme="dark"] .entries-island .tr-jrn-AC) { background: #3d2c0a; color: #fcd34d; border-color: #5c4312; }
.entries-island.is-dark .tr-jrn-VT,
:global([data-theme="dark"] .entries-island .tr-jrn-VT) { background: #0a3020; color: #7edaa1; border-color: #173b2c; }

/* Banner & Quick Templates */
.tr-banner {
	background: var(--et-brand-bg);
	border: 1px solid var(--et-brand-bd);
	color: var(--et-brand-fg);
}
.tr-preset-btn {
	height: 24px;
	padding: 0 10px;
	border-radius: 6px;
	background: var(--et-surface);
	border: 1px solid var(--et-brand-bd);
	color: var(--et-link);
	font-size: 11.5px;
	font-weight: 500;
	cursor: pointer;
	transition: background-color 0.15s ease;
}
.tr-preset-btn:hover {
	background: var(--et-surface-hover);
}
.tr-balance-btn {
	height: 24px;
	padding: 0 10px;
	border-radius: 6px;
	background: var(--et-accent-bg);
	border: 1px solid var(--et-accent-bg);
	color: #ffffff;
	font-size: 11.5px;
	font-weight: 600;
	cursor: pointer;
	transition: background-color 0.15s ease;
}
.tr-balance-btn:hover {
	background: var(--et-accent-hover);
}

/* Tip Box & 4-KPI Totals */
.tr-tip-box {
	background: var(--et-surface-head);
	border: 1px solid var(--et-border);
	color: var(--et-text-muted);
}
.tr-code {
	background: var(--et-surface);
	border: 1px solid var(--et-border);
	color: var(--et-text-secondary);
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
}
.tr-kpi-slate {
	background: var(--et-surface-head);
	border: 1px solid var(--et-border);
}
.tr-kpi-debit {
	background: var(--et-ok-bg);
	border: 1px solid var(--et-ok-bd);
}
.tr-kpi-credit {
	background: var(--et-err-bg);
	border: 1px solid var(--et-err-bd);
}
.tr-kpi-solde {
	background: var(--et-solde-bg);
	border: 1px solid var(--et-solde-bd);
}
.tr-solde-fg {
	color: var(--et-solde-fg);
}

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

/* Inputs & Frappe FormControl styling */
.et-input {
	height: 34px;
	background: var(--et-surface);
	border: 1px solid var(--et-border-input);
	border-radius: 8px;
	padding: 0 10px;
	font-size: 12.5px;
	color: var(--et-text);
	transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.et-input::placeholder { color: var(--et-text-faint); }
.et-input:focus {
	outline: none;
	border-color: var(--et-link);
	box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14);
}
.entries-island.is-dark .et-input:focus,
:global([data-theme="dark"] .entries-island .et-input:focus) {
	border-color: #575757;
	box-shadow: var(--focus-default, 0 0 0 3px #464646cc);
}

.frappe-form-grid :deep(label),
.frappe-form-grid :deep([data-slot="label"]) {
	font-size: 11px !important;
	font-weight: 600 !important;
	color: var(--et-text-muted) !important;
	margin-bottom: 4px !important;
}
.frappe-form-grid :deep(input:not([type="checkbox"])),
.frappe-form-grid :deep(select),
.frappe-form-grid :deep(button[role="combobox"]) {
	height: 34px !important;
	min-height: 34px !important;
	border-radius: 8px !important;
	border: 1px solid var(--et-border-input) !important;
	background-color: var(--et-surface) !important;
	font-size: 12.5px !important;
	color: var(--et-text) !important;
	transition: border-color 0.15s ease, box-shadow 0.15s ease;
}
.tr-ref-field :deep(input) {
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace !important;
	font-weight: 600 !important;
	color: var(--et-link) !important;
}
.entries-island.is-dark .frappe-form-grid :deep(input:not([type="checkbox"])),
:global([data-theme="dark"] .entries-island .frappe-form-grid input:not([type="checkbox"])),
:global([data-theme="dark"] .entries-island .frappe-form-grid select) {
	background-color: #242424 !important;
}
.frappe-form-grid :deep(input:not([type="checkbox"]):focus),
.frappe-form-grid :deep(select:focus),
.frappe-form-grid :deep(button[role="combobox"]:focus) {
	border-color: #2563eb !important;
	box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14) !important;
	outline: none !important;
}
.entries-island.is-dark .frappe-form-grid :deep(input:not([type="checkbox"]):focus),
:global([data-theme="dark"] .entries-island .frappe-form-grid input:not([type="checkbox"]):focus),
:global([data-theme="dark"] .entries-island .frappe-form-grid select:focus) {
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

/* Deep Styles for Shared Sub-components (EntryLinesGrid, DocumentViewer, Autocomplete) */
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
	color: var(--et-link);
}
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

<!-- Déclaration Mensuelle (DM) — Frappe UI split-view island page for Facturation.
     Upload/control workspace (official declaration PDF/XLSX builder lives in Entries). -->
<script setup>
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";
import { Badge, Button } from "frappe-ui";

import MensuelleUploadViewer from "./mensuelle_upload_viewer.vue";
import DmPreviewDrawer from "../components/dm_preview_drawer.vue";

const DOCTYPE = "Mensuelle";
const PAGE = "mensuelle-view";
const TITLE = "Déclaration Mensuelle";
const FACT_API = "erpnext.custom_modules.facturation.api";
const PAGE_SIZE = 50;

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);
const host = useHost();
const is_dark = computed(() => host?.theme === "dark" || document.documentElement.getAttribute("data-theme") === "dark");

const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};
const r3 = (x) => Math.round((flt(x) + Number.EPSILON) * 1000) / 1000;
function fmt0(x) {
	const n = Number(x);
	const val = Number.isFinite(n) ? r3(n) : 0;
	const [i, d] = val.toFixed(3).split(".");
	const s = i.startsWith("-") ? "-" : "";
	return `${s}${i.replace("-", "").replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
}

function context_obj() { return window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null; }
function context_entreprise() { return context_obj()?.entreprise || ""; }
function context_exercice() { return context_obj()?.exercice || ""; }
const has_context = computed(() => Boolean(context_entreprise() && context_exercice()));
const context_headline = computed(() => {
	const ctx = context_obj() || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice].filter(Boolean).join(" · ");
});

function extract_error(error) {
	if (typeof error === "string" && error) return error;
	if (error && typeof error === "object") {
		if (error.message) return String(error.message);
		if (error._server_messages) {
			try {
				const arr = typeof error._server_messages === "string" ? JSON.parse(error._server_messages) : error._server_messages;
				const text = (arr || []).map((m) => (typeof m === "string" ? JSON.parse(m)?.message : m?.message)).filter(Boolean).join(" · ");
				if (text) return text;
			} catch { /* ignore */ }
		}
		if (error.exc) return String(error.exc).split("\n").pop();
	}
	return __("Une erreur est survenue.");
}
function toast(message, indicator = "green") {
	frappe.show_alert({ message, indicator }, 3);
}

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

const island_ref = ref(null);
const island_height = ref("");
function update_island_height() {
	const el = island_ref.value;
	if (!el) return;
	island_height.value = `${Math.max(520, Math.floor(window.innerHeight - el.getBoundingClientRect().top - 8))}px`;
}

// ── routing ─────────────────────────────────────────────────────────────────
const mode = computed(() => {
	if (!props.route?.length) return "list";
	const head = props.route[0];
	if (head === "creation" || head === "modify" || head === "inspect") return head;
	return "redirect";
});
const is_readonly = computed(() => mode.value === "inspect");
const is_creation = computed(() => mode.value === "creation");

// ── list mode ───────────────────────────────────────────────────────────────
const rows = ref([]);
const list_loading = ref(false);
const total_rows = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");
const list_check = ref("all");
const list_ocr = ref("all");
const list_entry_status = ref("all");

function list_filters() {
	const f = { entreprise: context_entreprise(), exercice: context_exercice() };
	if (list_status.value !== "all") f.status = list_status.value;
	if (list_check.value !== "all") f.check_status = list_check.value;
	if (list_ocr.value !== "all") f.ocr_status = list_ocr.value;
	if (list_entry_status.value !== "all") f.entry_status = list_entry_status.value;
	return f;
}

async function load_list() {
	if (!has_context.value) { rows.value = []; total_rows.value = 0; return; }
	list_loading.value = true;
	try {
		const filters = list_filters();
		const term = list_search.value.trim();
		const args = {
			doctype: DOCTYPE,
			fields: ["name", "mvt", "posting_date", "period_month", "period_year", "reference_number", "source_file", "declared_total", "status", "check_status", "ocr_status", "entry_status"],
			filters,
			order_by: "period_year desc, period_month desc, creation desc",
			limit_start: (page.value - 1) * PAGE_SIZE,
			limit_page_length: PAGE_SIZE,
		};
		if (term) {
			args.or_filters = [
				["name", "like", `%${term}%`],
				["mvt", "like", `%${term}%`],
				["reference_number", "like", `%${term}%`],
				["source_file", "like", `%${term}%`],
				["description", "like", `%${term}%`],
			];
		}
		rows.value = (await frappe.xcall("frappe.client.get_list", args)) || [];
		const count_args = { doctype: DOCTYPE, fields: [{ COUNT: "name", as: "n" }], filters };
		if (term) count_args.or_filters = args.or_filters;
		const counted = await frappe.xcall("frappe.client.get_list", count_args);
		total_rows.value = (counted && counted[0] && counted[0].n) || 0;
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		list_loading.value = false;
	}
}

const total_pages = computed(() => Math.max(1, Math.ceil(total_rows.value / PAGE_SIZE)));

function open_new() { frappe.set_route(PAGE, "creation"); }
function open_row(row) { frappe.set_route(PAGE, "modify", row.name); }
function back_to_list() { frappe.set_route(PAGE, {}); }
const entry_drawer_open = ref(false);
const entry_drawer_name = ref("");
function open_entry_action(name) {
	const target = name || doc.name || "";
	if (!target) {
		const msg = __("Enregistrez d'abord le document pour saisir son écriture.");
		if (typeof toast === "function") toast(msg, "orange");
		else frappe.show_alert({ message: msg, indicator: "orange" });
		return;
	}
	entry_drawer_name.value = target;
	entry_drawer_open.value = true;
}
function on_entry_saved(res) {
	if (!res) return;
	if (entry_drawer_name.value === doc.name) {
		doc.entry = res.entry || doc.entry;
		doc.entry_doctype = res.entry_doctype || doc.entry_doctype;
		doc.entry_status = res.entry_status || "Comptabilisee";
	}
	if (mode.value === "list" && typeof load_list === "function") load_list();
	if (typeof sync_desk_buttons === "function") nextTick(sync_desk_buttons);
}
function view_entry_action() {
	if (doc.entry && doc.entry_doctype) window.erpnext?.facturation?.view_entry?.(doc.entry_doctype, doc.entry);
}

// ── editor state ────────────────────────────────────────────────────────────
const active_tab = ref("piece");
const show_viewer = ref(true);
const doc_loading = ref(false);
const saving = ref(false);
const deleting = ref(false);
const verifying = ref(false);
const uploading = ref(false);
const page_error = ref("");

const CHK_ORDER = ["DHOT", "TCL", "DT", "FODEC", "TVA", "DCON", "FOPR", "TFP", "RS"];
const MONTHS = [
	{ v: "01", l: "01 - Janvier" }, { v: "02", l: "02 - Février" }, { v: "03", l: "03 - Mars" },
	{ v: "04", l: "04 - Avril" }, { v: "05", l: "05 - Mai" }, { v: "06", l: "06 - Juin" },
	{ v: "07", l: "07 - Juillet" }, { v: "08", l: "08 - Août" }, { v: "09", l: "09 - Septembre" },
	{ v: "10", l: "10 - Octobre" }, { v: "11", l: "11 - Novembre" }, { v: "12", l: "12 - Décembre" },
];

function empty_dm_values() {
	return {
		rs_salaries_base: null, rs_salaries_tax: null, rs_css_tax: null,
		rs_fees_10_base: null, rs_fees_10_rate: 0.10,
		rs_fees_5_base: null, rs_fees_5_rate: 0.05,
		rs_1000_base: null, rs_1000_rate: 0.01,
		tfp_ind_base: null, tfp_ind_rate: 0.01,
		tfp_other_base: null, tfp_other_rate: 0.02,
		foprolos_rate: 0.01,
		tva_sales_7_base: null, tva_sales_7_rate: 0.07,
		tva_sales_13_base: null, tva_sales_13_rate: 0.13,
		tva_sales_19_base: null, tva_sales_19_rate: 0.19,
		tva_equip_local_vat: 0, tva_equip_import_vat: 0,
		tva_other_local_vat: 0, tva_other_import_vat: 0,
		tva_prev_credit: 0,
		other_fodec_base: null, other_fodec_rate: 0.01,
		other_comp_base: null, other_comp_rate: 0.01,
		other_sante_base: null, other_sante_rate: 0.01,
		stamp_count: 0,
		tcl_local_rate: 0.002,
		tcl_export_base: null, tcl_export_rate: 0.001,
		licence_fee: null,
	};
}

function empty_meta() {
	const ctx = context_obj() || {};
	return {
		cat: "M", tva_code: "A", mf: "", rc: "",
		company: ctx.entreprise_label || ctx.entreprise || "",
		city: "تونس",
		recette: "القباضة المالية بـ ...............",
		chk: { DHOT: false, TCL: true, DT: true, FODEC: false, TVA: true, DCON: false, FOPR: true, TFP: true, RS: true },
	};
}

function empty_doc() {
	const today = frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10);
	return {
		name: "", mvt: "", journal: "DC",
		posting_date: today,
		period_month: today.slice(5, 7),
		period_year: Number(today.slice(0, 4)),
		reference_number: "",
		status: "Pending",
		ocr_status: "Non traite",
		entry_status: "Non saisie",
		declaration_code: "0",
		attachment: "",
		description: "",
		entry_doctype: "", entry: "",
		source_file: "", source_sheet: "", layout_profile: "", sheet_file: "",
		declared_total: 0, check_status: "Non verifie", checked_at: "",
		dm_values_json: "",
		lignes: [], controles: [],
	};
}

const doc = reactive(empty_doc());
const V = reactive(empty_dm_values());
const M = reactive(empty_meta());

function populate_doc(d) {
	const base = empty_doc();
	Object.keys(base).forEach((k) => {
		if (k === "lignes" || k === "controles") doc[k] = Array.isArray(d[k]) ? d[k] : [];
		else if (d[k] !== undefined && d[k] !== null) doc[k] = d[k];
		else doc[k] = base[k];
	});
	Object.assign(V, empty_dm_values());
	Object.assign(M, empty_meta());
	if (doc.dm_values_json) {
		try {
			const parsed = JSON.parse(doc.dm_values_json);
			if (parsed.inputs && typeof parsed.inputs === "object") Object.assign(V, parsed.inputs);
			if (parsed.metadata && typeof parsed.metadata === "object") {
				const { chk, ...rest } = parsed.metadata;
				Object.assign(M, rest);
				if (chk && typeof chk === "object") M.chk = { ...M.chk, ...chk };
			}
		} catch { /* ignore */ }
	}
}

async function init_record(name) {
	page_error.value = "";
	if (!name) { populate_doc(empty_doc()); return; }
	doc_loading.value = true;
	try {
		const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
		populate_doc(d);
	} catch (err) {
		page_error.value = extract_error(err);
	} finally {
		doc_loading.value = false;
	}
}

// ── exact DM_Calcu.py formulas ──────────────────────────────────────────────
const c = computed(() => {
	const A17 = r3(V.rs_salaries_tax), A18 = r3(V.rs_css_tax);
	const A19 = V.rs_fees_10_base ? r3(V.rs_fees_10_base * V.rs_fees_10_rate) : 0;
	const A21 = V.rs_fees_5_base ? r3(V.rs_fees_5_base * V.rs_fees_5_rate) : 0;
	const A23 = V.rs_1000_base ? r3(V.rs_1000_base * V.rs_1000_rate) : 0;
	const A24 = r3(A17 + A18 + A19 + A21 + A23);

	const A27 = V.tfp_ind_base ? r3(V.tfp_ind_base * V.tfp_ind_rate) : 0;
	const A28 = V.tfp_other_base ? r3(V.tfp_other_base * V.tfp_other_rate) : 0;
	const A29 = r3(A27 + A28);
	const J31 = r3(V.tfp_other_base);
	const A31 = J31 ? r3(J31 * V.foprolos_rate) : 0;

	const E34 = V.tva_sales_7_base ? r3(V.tva_sales_7_base * V.tva_sales_7_rate) : 0;
	const E35 = V.tva_sales_13_base ? r3(V.tva_sales_13_base * V.tva_sales_13_rate) : 0;
	const E36 = V.tva_sales_19_base ? r3(V.tva_sales_19_base * V.tva_sales_19_rate) : 0;
	const E48 = r3(E34 + E35 + E36);
	const A48 = r3((V.tva_equip_local_vat || 0) + (V.tva_equip_import_vat || 0) + (V.tva_other_local_vat || 0) + (V.tva_other_import_vat || 0));

	const raw52 = r3(E48 - A48 - (V.tva_prev_credit || 0));
	const G52 = Math.abs(raw52);
	const O52 = raw52 >= 0 ? "ب" : "R";

	const A64 = V.other_fodec_base ? r3(V.other_fodec_base * V.other_fodec_rate) : 0;
	const A65 = V.other_comp_base ? r3(V.other_comp_base * V.other_comp_rate) : 0;
	const A66 = V.other_sante_base ? r3(V.other_sante_base * V.other_sante_rate) : 0;
	const P84 = r3(A64 + A65 + A66);

	const A70 = V.stamp_count ? r3(V.stamp_count * 1) : 0;
	const H73 = r3((V.tva_sales_7_base || 0) + E34 + (V.tva_sales_19_base || 0) + E36);
	const A73 = r3(H73 * V.tcl_local_rate);
	const A74 = V.tcl_export_base ? r3(V.tcl_export_base * V.tcl_export_rate) : 0;
	const A75 = r3(A73 + A74);

	const P79 = A24, P80 = A29, P81 = A31;
	const P83 = O52 === "R" ? 0 : G52;
	const P85 = A70, P86 = A75, P88 = r3(V.licence_fee);
	const P89 = r3(P79 + P80 + P81 + P83 + P84 + P85 + P86 + P88);

	return { A17, A18, A19, A21, A23, A24, A27, A28, A29, J31, A31, E34, E35, E36, E48, A48, G52, O52, A64, A65, A66, P84, A70, H73, A73, A74, A75, P79, P80, P81, P83, P85, P86, P88, P89 };
});

const live_checks = computed(() => [
	{ label: "FOPROLOS Base linked to TFP active base (J31 = J28)", val: fmt0(c.value.J31) },
	{ label: "TCL Local Base = CA HT + TVA (7% & 19%) (H73)", val: fmt0(c.value.H73) },
	{ label: `TVA Net Flag = "${c.value.O52}" (${c.value.O52 === "R" ? "Credit carried forward, excluded from P89" : "Payable in P89"})`, val: fmt0(c.value.G52) },
	{ label: "Summary Total P89 = SUM(P79:P88)", val: `${fmt0(c.value.P89)} TND` },
]);

const summary_cards = computed(() => [
	["P79 · RS", fmt0(c.value.P79)],
	["P80 · TFP", fmt0(c.value.P80)],
	["P81 · FOPROLOS", fmt0(c.value.P81)],
	["P83 · TVA", c.value.O52 === "R" ? `R (${fmt0(c.value.G52)})` : fmt0(c.value.P83)],
	["P84 · Autres CA", fmt0(c.value.P84)],
	["P85 · Timbre", fmt0(c.value.P85)],
	["P86 · TCL", fmt0(c.value.P86)],
	["P89 · TOTAL", `${fmt0(c.value.P89)} TND`],
]);

// ── schema & VLM rules ──────────────────────────────────────────────────────
const DEFAULT_DM_SCHEMA = [
	{ field: "year_month", cell: "A5:D5, G5:H5", type: "Int", anchor: "Top-left digit boxes (السنة / الشهر)", rule: "YYYY & 01..12" },
	{ field: "declaration_code", cell: "L5", type: "Int", anchor: 'Box beside "رمز التصريح"', rule: "0 = Initiale, 1 = Rectificative" },
	{ field: "matricule_fiscal", cell: "H8:O8", type: "Data", anchor: 'Row under "المعرف الجبائي"', rule: "8 chars" },
	{ field: "taxes_checked", cell: "A15:Z15", type: "Check", anchor: "Row below DHOT..R S headers", rule: '"V" or "X" = True' },
	{ field: "rs_salaries_tax", cell: "A17", type: "Currency", anchor: 'Row 1 "المرتبات و الأجور"', rule: "3 decimals TND" },
	{ field: "rs_fees_10_base", cell: "J19 → A19", type: "Currency", anchor: 'Row 3 "الأتعاب و العمولات" (10%)', rule: "ROUND(J19*H19, 3)" },
	{ field: "rs_1000_base", cell: "J23 → A23", type: "Currency", anchor: 'Row 15 "المبالغ ≥ 1000د" (1%)', rule: "ROUND(J23*H23, 3)" },
	{ field: "rs_total", cell: "A24", type: "Currency", anchor: 'Bottom of RS table "المجموع"', rule: "ROUND(SUM(A17:A23), 3)" },
	{ field: "tfp_other_base", cell: "J28 → A28", type: "Currency", anchor: 'TFP "الأنشطة الأخرى" (2%)', rule: "ROUND(J28*H28, 3)" },
	{ field: "foprolos_tax", cell: "J31 → A31", type: "Currency", anchor: 'FOPROLOS "اساس المساهمة" (1%)', rule: "J31 = J28; ROUND(J31*0.01, 3)" },
	{ field: "tva_sales_totals", cell: "K34:K36 → E48", type: "Currency", anchor: "TVA Collectée (7%, 13%, 19%)", rule: "ROUND(SUM(E34:E47), 3)" },
	{ field: "tva_deductible", cell: "A38:A42 → A48", type: "Currency", anchor: "TVA Déductible (Équip. & Autres)", rule: "ROUND(SUM(A34:A47), 3)" },
	{ field: "tva_balance_flag", cell: "G52 / O52", type: "Data", anchor: "Carryforward box (Rows 50-52)", rule: 'E48-A48-G51 >= 0 → "ب" else "R"' },
	{ field: "stamp_count", cell: "H69 → A70", type: "Int", anchor: 'Stamp duty "العدد" × 1,000', rule: "ROUND(H69*1, 3)" },
	{ field: "tcl_local_base", cell: "H73 → A73", type: "Currency", anchor: 'TCL "رقم المعاملات المحلي الخام"', rule: "(K34+E34+K36+E36) × 0.2%" },
	{ field: "grand_total", cell: "P89", type: "Currency", anchor: 'Summary "خلاصة الأداءات" total', rule: "SUM(P79:P88), R excluded" },
];
const schema_rows = ref(JSON.parse(JSON.stringify(DEFAULT_DM_SCHEMA)));
const add_schema_open = ref(false);
const ns = reactive({ field: "", cell: "", type: "Currency", anchor: "" });
function save_schema_rule() {
	const fn = ns.field.trim().toLowerCase().replace(/\s+/g, "_");
	const cell = ns.cell.trim().toUpperCase();
	if (!fn || !cell) { toast(__("Saisissez fieldname et cellule Excel."), "orange"); return; }
	schema_rows.value.push({ field: fn, cell, type: ns.type, anchor: ns.anchor.trim() || "Custom VLM hint", rule: "User-defined" });
	ns.field = ""; ns.cell = ""; ns.anchor = ""; add_schema_open.value = false;
	toast(__('Règle ajoutée : "{0}"', [fn]));
}

// ── upload attachment ───────────────────────────────────────────────────────
async function handle_file_upload(file) {
	uploading.value = true;
	try {
		const fd = new FormData();
		fd.append("file", file, file.name);
		fd.append("is_private", "1");
		if (doc.name) { fd.append("doctype", DOCTYPE); fd.append("docname", doc.name); }
		const headers = frappe.csrf_token ? { "X-Frappe-CSRF-Token": frappe.csrf_token } : {};
		const resp = await fetch("/api/method/upload_file", { method: "POST", headers, body: fd, credentials: "include" });
		const data = await resp.json();
		if (!resp.ok || !data?.message?.file_url) throw new Error(data?.exception || __("Échec du téléversement."));
		doc.attachment = data.message.file_url;
		toast(__("Fichier joint avec succès."));
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		uploading.value = false;
	}
}

// ── save / verify / delete ──────────────────────────────────────────────────
async function save_doc() {
	if (is_readonly.value) return;
	if (!has_context.value) { toast(__("Choisissez une entreprise et un exercice."), "orange"); return; }
	saving.value = true;
	try {
		const dm_blob = JSON.stringify({ metadata: M, inputs: V });
		const payload = {
			doctype: DOCTYPE,
			posting_date: doc.posting_date,
			period_month: doc.period_month,
			period_year: Number(doc.period_year) || new Date().getFullYear(),
			reference_number: doc.reference_number || "",
			declaration_code: String(doc.declaration_code || "0"),
			status: doc.status || "Pending",
			ocr_status: doc.ocr_status || "Non traite",
			entry_status: doc.entry_status || "Non saisie",
			attachment: doc.attachment || "",
			description: doc.description || "",
			declared_total: c.value.P89 || doc.declared_total || 0,
			dm_values_json: dm_blob,
		};
		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		populate_doc(saved);
		toast(__("Déclaration Mensuelle enregistrée : {0}", [saved.name]));
		if (is_creation.value && saved.name) frappe.set_route(PAGE, "modify", saved.name);
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		saving.value = false;
	}
}

async function run_verify(targetName = "") {
	const name = targetName || doc.name;
	if (!name) {
		active_tab.value = "controles";
		toast(__("Contrôles live affichés (enregistrez pour lancer verify_mensuelle serveur)."), "blue");
		return;
	}
	verifying.value = true;
	try {
		const res = await frappe.xcall(`${FACT_API}.verify_mensuelle`, { name });
		toast(__("Contrôle terminé : {0}", [res?.check_status || "OK"]));
		if (doc.name === name) await init_record(name);
		if (mode.value === "list") await load_list();
		else active_tab.value = "controles";
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		verifying.value = false;
	}
}

async function delete_doc() {
	if (!doc.name || is_readonly.value) return;
	frappe.confirm(__("Supprimer définitivement {0} ?", [doc.name]), async () => {
		deleting.value = true;
		try {
			await frappe.xcall("frappe.client.delete", { doctype: DOCTYPE, name: doc.name });
			toast(__("Mensuelle supprimée."));
			back_to_list();
		} catch (err) {
			toast(extract_error(err), "red");
		} finally {
			deleting.value = false;
		}
	});
}

// ── JSON & VLM prompt ───────────────────────────────────────────────────────
const json_text = computed(() =>
	JSON.stringify({
		doctype: DOCTYPE,
		metadata: {
			year: Number(doc.period_year), month: Number(doc.period_month), declaration_code: Number(doc.declaration_code),
			category: M.cat, tva_code: M.tva_code, matricule_fiscal: M.mf, rc: M.rc, company_name: M.company, taxes_checked: M.chk,
		},
		computed: {
			rs_total_A24: c.value.A24, tfp_total_A29: c.value.A29, foprolos_A31: c.value.A31,
			tva_collectee_E48: c.value.E48, tva_deductible_A48: c.value.A48,
			tva_balance_G52: c.value.G52, tva_flag_O52: c.value.O52,
			stamp_A70: c.value.A70, tcl_base_H73: c.value.H73, tcl_total_A75: c.value.A75,
			total_to_pay_P89: c.value.P89,
		},
		inputs: V,
	}, null, 2)
);

const prompt_text = computed(() => `You are a Tunisian fiscal VLM/OCR extractor for ERPNext (Doctype: Mensuelle).
1. Confirm the 2-page PDF is a "التصريح الشهري بالأداءات" (Déclaration Mensuelle):
   - Must contain headers: وزارة المالية, المعرف الجبائي, checkbox row (TCL/DT/TVA/FOPR/TFP/RS), and summary table خلاصة الأداءات.
   - Do NOT confuse with RS Achat (TEJ QR certificate), Facture Achat, Lettre de Change, or Relevé Bancaire.
2. Extract Metadata: year (${doc.period_year}), month (${String(doc.period_month).padStart(2, "0")}), declaration_code (0=Initiale, 1=Rectificative), category, tva_code, matricule_fiscal, company_name, and taxes_checked.
3. Extract ALL numeric bases & amounts with 3-decimal precision (TND millimes), mapped to Excel cells:
   - RS: A17, A18, J19 (10%), J21 (5%), J23 (1%) -> total A24
   - TFP: J27 (1%), J28 (2%) -> total A29; FOPROLOS: J31 = J28 (1%) -> A31
   - TVA: K34 (7%), K35 (13%), K36 (19%), A38..A42, G51 (prev credit) -> G52 + flag O52 ("ب" payable or "R" report)
   - Stamp: H69 count × 1.000 -> A70; TCL: H73 (TTC 7%+19%) × 0.2% -> A75; Licence: P88
4. Cross-check P89 = SUM(P79:P88) (excluding P83 when O52 == "R"). Return strict JSON.`);

async function copy_text(text, label) {
	try { await navigator.clipboard.writeText(text); toast(__("{0} copié.", [label])); }
	catch {
		const ta = document.createElement("textarea");
		ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
		document.body.appendChild(ta); ta.select();
		try { document.execCommand("copy"); toast(__("{0} copié.", [label])); } finally { document.body.removeChild(ta); }
	}
}

// ── lifecycle ───────────────────────────────────────────────────────────────
function sync_route() {
	const r = props.route || [];
	if (!r.length) { emit("title", [__(TITLE), context_headline.value].filter(Boolean).join(" · ")); load_list(); return; }
	const head = r[0];
	if (head === "creation") { emit("title", `${__(TITLE)} · ${__("Nouvelle")}`); init_record(""); return; }
	if (head === "modify" || head === "inspect") {
		if (!r[1]) { page_error.value = __("Numéro de pièce manquant."); return; }
		emit("title", `${__(TITLE)} · ${r[1]}`);
		init_record(r[1]);
		return;
	}
	frappe.set_route(PAGE, "inspect", head);
}
function on_context_changed() {
	if (mode.value === "list") { page.value = 1; load_list(); }
	emit("title", [__(TITLE), context_headline.value].filter(Boolean).join(" · "));
}
// Native Frappe Desk page-head buttons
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
	if (window.frappe?.get_route?.()?.[0] !== "mensuelle-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;

	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouvelle Mensuelle"), () => open_new());
		return;
	}

	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer Document") : __("Afficher Document"), () => {
		show_viewer.value = !show_viewer.value;
	});
	p.add_inner_button(__("Vérifier"), () => run_verify());
	p.add_inner_button(__("Saisie écriture"), () => open_entry_action(doc.name));
	if (doc.entry && doc.entry_doctype) {
		p.add_inner_button(__("Voir l'écriture"), () => view_entry_action());
	}
	if (!is_readonly.value && doc.name) {
		p.add_inner_button(__("Supprimer"), () => delete_doc());
	}
	if (is_readonly.value && doc.name) {
		p.set_primary_action(__("Modifier"), () => frappe.set_route(PAGE, "modify", doc.name));
	} else if (!is_readonly.value) {
		p.set_primary_action(__("Save"), () => save_doc());
	}
}
watch(
	[mode, has_context, show_viewer, () => doc.name, () => doc.entry, is_readonly],
	() => { nextTick(sync_desk_buttons); }
);

watch(() => props.route, sync_route, { deep: true });
onMounted(() => {
	window.$(document).on("axeane-context-changed.dm-island", on_context_changed);
	window.addEventListener("resize", update_island_height);
	window.$(document).on("page-change.dm-head-sync", () => nextTick(sync_desk_buttons));
	sync_route();
	nextTick(update_island_height);
	setTimeout(sync_desk_buttons, 60);
});
onBeforeUnmount(() => {
	window.$(document).off("axeane-context-changed.dm-island");
	clear_desk_buttons();
	window.removeEventListener("resize", update_island_height);
	window.$(document).off("page-change.dm-head-sync");
});

function status_theme(st) {
	if (st === "Processed" || st === "Conforme" || st === "Comptabilisee" || st === "Termine") return "green";
	if (st === "Rejected" || st === "Ecarts" || st === "Echec") return "red";
	if (st === "Avertissements" || st === "Brouillon" || st === "En cours") return "orange";
	return "gray";
}

// ── Official Déclaration Mensuelle Jinja HTML/PDF & XLSX preview ────────────
const DM_API = "erpnext.custom_modules.facturation.dm_api";
const dm_preview_open = ref(false);
const dm_preview_loading = ref(false);
const dm_preview_exporting = ref(false);
const dm_preview_error = ref("");
const dm_preview_warning = ref("");
const dm_preview_view = ref("html");
const dm_preview_engine = ref("");
const dm_preview_filename = ref("declaration.pdf");
const dm_preview_html = ref("");
const dm_preview_pdf_url = ref("");
const dm_preview_target = ref("");

function _dm_revoke_url() {
	if (dm_preview_pdf_url.value) {
		URL.revokeObjectURL(dm_preview_pdf_url.value);
		dm_preview_pdf_url.value = "";
	}
}

function _dm_download_b64(b64, filename, mime) {
	const bin = atob(b64);
	const bytes = new Uint8Array(bin.length);
	for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
	const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
	const a = document.createElement("a");
	a.href = url;
	a.download = filename;
	document.body.appendChild(a);
	a.click();
	a.remove();
	setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function _current_dm_json() {
	return JSON.stringify({
		name: doc.name,
		period_month: doc.period_month,
		period_year: doc.period_year,
		declaration_code: doc.declaration_code || 0,
		dm_values_json: JSON.stringify(V),
		lignes: doc.lignes || [],
	});
}

async function refresh_dm_preview() {
	dm_preview_loading.value = true;
	dm_preview_error.value = "";
	dm_preview_warning.value = "";
	try {
		const args = dm_preview_target.value
			? { name: dm_preview_target.value }
			: { doc_json: _current_dm_json() };
		const res = await frappe.xcall(`${DM_API}.render_mensuelle_html`, args);
		dm_preview_html.value = res.html || "";
		dm_preview_engine.value = res.engine || "";
		dm_preview_filename.value = res.filename || "declaration.pdf";
		_dm_revoke_url();
		if (res.pdf_base64) {
			const bin = atob(res.pdf_base64);
			const bytes = new Uint8Array(bin.length);
			for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
			dm_preview_pdf_url.value = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
			dm_preview_view.value = "pdf";
		} else {
			dm_preview_warning.value = res.pdf_error || __("Rendu Chromium indisponible — affichage HTML.");
			dm_preview_view.value = "html";
		}
	} catch (err) {
		dm_preview_error.value = err?.message || String(err);
	} finally {
		dm_preview_loading.value = false;
	}
}

function open_dm_preview(rowName = "") {
	dm_preview_target.value = rowName || "";
	dm_preview_open.value = true;
	refresh_dm_preview();
}

async function export_dm_xlsx(rowName = "") {
	dm_preview_exporting.value = true;
	try {
		const args = (rowName || dm_preview_target.value)
			? { name: rowName || dm_preview_target.value }
			: { doc_json: _current_dm_json() };
		const res = await frappe.xcall(`${DM_API}.export_mensuelle_xlsx`, args);
		if (res?.xlsx_base64) {
			_dm_download_b64(
				res.xlsx_base64,
				res.filename || "DM.xlsx",
				"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
			);
		}
	} catch (err) {
		dm_preview_error.value = err?.message || String(err);
	} finally {
		dm_preview_exporting.value = false;
	}
}
</script>

<template>
	<div ref="island_ref" :class="{ 'is-dark': is_dark }" class="dm-island flex flex-col bg-[#f5f6f8] text-[#0f172a] overflow-hidden" :style="island_height ? { height: island_height } : undefined">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">{{ render_error }}</div>

		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}</div>
		</div>

		<!-- ═══ LIST MODE ═══ -->
		<template v-else-if="mode === 'list'">
			<div class="bg-white border-b border-gray-200 px-4 py-2.5 flex items-center gap-2 flex-wrap shrink-0 text-xs">
				<input v-model="list_search" type="text" class="dm-input !w-60 !py-1.5" :placeholder="__('Rechercher MVT, réf, fichier...')" @keyup.enter="page = 1; load_list()" />
				<select v-model="list_status" class="dm-input !w-36 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Statut: Tous") }}</option>
					<option value="Pending">Pending</option>
					<option value="Processed">Processed</option>
					<option value="Rejected">Rejected</option>
				</select>
				<select v-model="list_check" class="dm-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Contrôle: Tous") }}</option>
					<option value="Non verifie">Non verifie</option>
					<option value="Conforme">Conforme</option>
					<option value="Avertissements">Avertissements</option>
					<option value="Ecarts">Ecarts</option>
				</select>
				<select v-model="list_ocr" class="dm-input !w-36 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("S. OCR: Tous") }}</option>
					<option value="Non traite">Non traite</option>
					<option value="En cours">En cours</option>
					<option value="Termine">Termine</option>
					<option value="Echec">Echec</option>
				</select>
				<select v-model="list_entry_status" class="dm-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("S. Écrit.: Tous") }}</option>
					<option value="Non saisie">Non saisie</option>
					<option value="Brouillon">Brouillon</option>
					<option value="Comptabilisee">Comptabilisee</option>
				</select>
				<Button variant="subtle" :label="__('Filtrer')" @click="page = 1; load_list()" />
				<span class="ml-auto text-[11px] text-gray-500">{{ total_rows }} {{ __("déclaration(s)") }}</span>
			</div>

			<div class="flex-1 min-h-0 overflow-auto p-4">
				<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
					<table class="w-full text-left border-collapse text-xs">
						<thead>
							<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
								<th class="py-2.5 px-3">{{ __("MVT") }}</th>
								<th class="py-2.5 px-3">{{ __("Période") }}</th>
								<th class="py-2.5 px-3">{{ __("Date pièce") }}</th>
								<th class="py-2.5 px-3">{{ __("Référence") }}</th>
								<th class="py-2.5 px-3">{{ __("Fichier source") }}</th>
								<th class="py-2.5 px-3 text-right">{{ __("Total déclaré") }}</th>
								<th class="py-2.5 px-3">{{ __("Statut") }}</th>
								<th class="py-2.5 px-3">{{ __("Contrôle") }}</th>
								<th class="py-2.5 px-3">{{ __("S. Écrit.") }}</th>
								<th class="py-2.5 px-3 text-right">{{ __("Actions") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-gray-100">
							<tr v-if="list_loading"><td colspan="10" class="py-10 text-center text-gray-400">{{ __("Chargement...") }}</td></tr>
							<tr v-else-if="!rows.length"><td colspan="10" class="py-12 text-center text-gray-400">{{ __("Aucune Déclaration Mensuelle pour ce contexte.") }}</td></tr>
							<tr v-for="row in rows" :key="row.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_row(row)">
								<td class="py-2.5 px-3 font-mono font-semibold text-blue-700">{{ row.mvt || row.name }}</td>
								<td class="py-2.5 px-3 font-mono font-semibold text-gray-800">{{ row.period_month }}/{{ row.period_year }}</td>
								<td class="py-2.5 px-3 text-gray-700">{{ row.posting_date || "—" }}</td>
								<td class="py-2.5 px-3 font-mono text-gray-800">{{ row.reference_number || "—" }}</td>
								<td class="py-2.5 px-3 text-gray-500 max-w-[180px] truncate">{{ row.source_file || "—" }}</td>
								<td class="py-2.5 px-3 text-right font-mono font-semibold text-gray-900">{{ fmt0(row.declared_total) }}</td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.status)" :label="row.status || 'Pending'" /></td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.check_status)" :label="row.check_status || 'Non verifie'" /></td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.entry_status)" :label="row.entry_status || 'Non saisie'" /></td>
								<td class="py-2.5 px-3 text-right whitespace-nowrap" @click.stop>
									<button type="button" class="px-2 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-[11px] font-medium text-gray-700 mr-1" @click="open_row(row)">{{ __("Ouvrir") }}</button>
									<button type="button" class="px-2 py-1 rounded border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-[11px] font-medium text-emerald-700 mr-1" @click="run_verify(row.name)">{{ __("Vérifier") }}</button>
									<button type="button" class="px-2 py-1 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[11px] font-medium text-blue-700" @click="open_entry_action(row.name)">{{ __("Saisie écriture") }}</button>
									<button type="button" class="ml-1 px-2 py-1 rounded border border-purple-200 bg-purple-50 hover:bg-purple-100 text-[11px] font-medium text-purple-700" @click="open_dm_preview(row.name)">{{ __("Preview") }}</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
				<div v-if="total_pages > 1" class="mt-3 flex items-center justify-between text-xs text-gray-600">
					<span>{{ __("Page {0} / {1}", [page, total_pages]) }}</span>
					<div class="flex gap-1.5">
						<Button variant="subtle" :disabled="page <= 1" :label="__('Précédent')" @click="page--; load_list()" />
						<Button variant="subtle" :disabled="page >= total_pages" :label="__('Suivant')" @click="page++; load_list()" />
					</div>
				</div>
			</div>
		</template>

		<!-- ═══ STUDIO EDITOR MODE ═══ -->
		<template v-else>
			<div v-if="page_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">{{ page_error }}</div>
			<div v-else-if="doc_loading" class="flex-1 flex items-center justify-center text-sm text-gray-500">{{ __("Chargement de la Déclaration Mensuelle...") }}</div>

			<main v-else class="flex-1 min-h-0 grid grid-cols-1 overflow-hidden" :class="show_viewer ? 'lg:grid-cols-12' : 'lg:grid-cols-1'">
				<!-- LEFT: DOCUMENT UPLOAD & PREVIEW -->
				<section v-if="show_viewer" class="lg:col-span-5 min-h-[380px] lg:min-h-0 overflow-hidden flex flex-col">
					<MensuelleUploadViewer
						:file-url="doc.attachment"
						:readonly="is_readonly"
						:uploading="uploading"
						@upload-file="handle_file_upload"
						@remove-file="doc.attachment = ''"
					/>
				</section>

				<!-- RIGHT: 5 TABS -->
				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<div class="bg-white border-b border-gray-200 px-4 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button v-for="t in [
								{ id: 'piece', label: 'Pièce' },
								{ id: 'declare', label: 'Déclaré' },
								{ id: 'controles', label: 'Contrôles' },
								{ id: 'schema', label: 'Structure & VLM' },
								{ id: 'json', label: 'JSON & Prompt' },
							]" :key="t.id" type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === t.id ? 'font-semibold border-[#2563eb] text-[#2563eb]' : 'font-medium border-transparent text-gray-500 hover:text-gray-900'" @click="active_tab = t.id">
								{{ t.label }}
							</button>
						</div>
						<div class="flex items-center gap-1.5 shrink-0">
							<button type="button" class="px-2 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-[11px] font-medium text-gray-700" @click="open_dm_preview('')">{{ __("Aperçu DM") }}</button>
							<button type="button" class="px-2 py-1 rounded border border-emerald-600 bg-emerald-600 hover:bg-emerald-700 text-[11px] font-medium text-white" :disabled="dm_preview_exporting" @click="export_dm_xlsx('')">{{ __("XLSX") }}</button>
						</div>
						<div class="flex items-center gap-1.5 text-[10.5px] shrink-0">
							<span class="font-mono font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full">
								À payer : {{ fmt0(c.P89) }} TND
							</span>
							<span v-if="doc.mvt" class="font-mono text-gray-400 hidden md:inline">{{ doc.mvt }}</span>
						</div>
					</div>

					<div class="flex-1 min-h-0 overflow-y-auto p-4 sm:p-5 space-y-4">
						<!-- TAB 1: PIÈCE -->
						<div v-show="active_tab === 'piece'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Champs ERPNext — Mensuelle</h2>
									<span class="text-[10.5px] font-mono text-gray-400">{{ doc.name || "New Mensuelle" }}</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
									<div><label class="dm-label">Date pièce</label><input v-model="doc.posting_date" :disabled="is_readonly" type="date" class="dm-input font-mono" /></div>
									<div><label class="dm-label">Reference Number</label><input v-model="doc.reference_number" :disabled="is_readonly" type="text" class="dm-input font-mono" placeholder="DM-2026-07" /></div>
									<div>
										<label class="dm-label">Période (Mois)</label>
										<select v-model="doc.period_month" :disabled="is_readonly" class="dm-input font-mono">
											<option v-for="m in MONTHS" :key="m.v" :value="m.v">{{ m.l }}</option>
										</select>
									</div>
									<div>
										<label class="dm-label">Status</label>
										<select v-model="doc.status" :disabled="is_readonly" class="dm-input">
											<option value="Pending">Pending</option><option value="Processed">Processed</option><option value="Rejected">Rejected</option>
										</select>
									</div>
									<div>
										<label class="dm-label">S. OCR</label>
										<select v-model="doc.ocr_status" :disabled="is_readonly" class="dm-input">
											<option value="Non traite">Non traite</option><option value="En cours">En cours</option><option value="Termine">Termine</option><option value="Echec">Echec</option>
										</select>
									</div>
									<div>
										<label class="dm-label">Entry Status</label>
										<select v-model="doc.entry_status" :disabled="is_readonly" class="dm-input">
											<option value="Non saisie">Non saisie</option><option value="Brouillon">Brouillon</option><option value="Comptabilisee">Comptabilisee</option>
										</select>
									</div>
									<div>
										<label class="dm-label"><span>Code Décl.</span><span class="dm-tag">L5</span></label>
										<select v-model="doc.declaration_code" :disabled="is_readonly" class="dm-input font-mono">
											<option value="0">0 — Initiale</option><option value="1">1 — Rectificative</option>
										</select>
									</div>
									<div class="sm:col-span-2 lg:col-span-4">
										<label class="dm-label">Description</label>
										<textarea v-model="doc.description" :disabled="is_readonly" rows="2" class="dm-input !h-auto py-2"></textarea>
									</div>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Identification Contribuable</h2>
									<span class="dm-tag">DM_Metadata.py</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
									<div><label class="dm-label"><span>Catégorie</span><span class="dm-tag">A8</span></label><input v-model="M.cat" :disabled="is_readonly" class="dm-input font-mono uppercase text-center font-bold" /></div>
									<div><label class="dm-label"><span>Code TVA</span><span class="dm-tag">E8</span></label><input v-model="M.tva_code" :disabled="is_readonly" class="dm-input font-mono uppercase text-center font-bold" /></div>
									<div><label class="dm-label"><span>Matricule Fiscal</span><span class="dm-tag">H8:O8</span></label><input v-model="M.mf" :disabled="is_readonly" class="dm-input font-mono font-semibold" /></div>
									<div><label class="dm-label"><span>Registre Commerce</span><span class="dm-tag">P8</span></label><input v-model="M.rc" :disabled="is_readonly" class="dm-input font-mono" /></div>
									<div class="sm:col-span-2"><label class="dm-label"><span>Raison sociale</span><span class="dm-tag">J9</span></label><input v-model="M.company" :disabled="is_readonly" class="dm-input font-medium" /></div>
									<div><label class="dm-label"><span>Ville</span><span class="dm-tag">G92</span></label><input v-model="M.city" :disabled="is_readonly" class="dm-input" /></div>
									<div><label class="dm-label"><span>Recette</span><span class="dm-tag">W92</span></label><input v-model="M.recette" :disabled="is_readonly" class="dm-input text-xs" /></div>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4">
								<div class="flex items-center justify-between mb-3">
									<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Taxes Cochées (Row 15)</h2>
									<span class="dm-tag">A15:Z15</span>
								</div>
								<div class="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-9 gap-2">
									<button v-for="k in CHK_ORDER" :key="k" type="button" :disabled="is_readonly" class="py-2 rounded-lg border text-xs font-mono font-bold transition" :class="M.chk[k] ? 'bg-blue-600 text-white border-blue-600' : 'bg-gray-50 text-gray-400 border-gray-200'" @click="M.chk[k] = !M.chk[k]">
										{{ k }}
									</button>
								</div>
							</div>
						</div>

						<!-- TAB 2: DÉCLARÉ -->
						<div v-show="active_tab === 'declare'" class="space-y-4">
							<div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
								<div class="bg-white border border-gray-200 rounded-xl p-3"><div class="text-[10.5px] font-medium text-gray-500">Retenue Source (A24)</div><div class="font-mono text-sm font-bold text-gray-900 mt-0.5">{{ fmt0(c.A24) }}</div></div>
								<div class="bg-white border border-gray-200 rounded-xl p-3"><div class="text-[10.5px] font-medium text-gray-500">TFP + FOPROLOS</div><div class="font-mono text-sm font-bold text-gray-900 mt-0.5">{{ fmt0(c.A29 + c.A31) }}</div></div>
								<div class="bg-white border border-gray-200 rounded-xl p-3"><div class="text-[10.5px] font-medium text-gray-500">Solde TVA (G52)</div><div class="font-mono text-sm font-bold text-blue-700 mt-0.5">{{ c.O52 }} · {{ fmt0(c.G52) }}</div></div>
								<div class="bg-gray-900 border border-gray-900 rounded-xl p-3 text-white"><div class="text-[10.5px] font-medium text-gray-300">Total À Payer (P89)</div><div class="font-mono text-sm font-bold mt-0.5">{{ fmt0(c.P89) }}</div></div>
							</div>

							<div id="sec_rs" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700">1. Retenue à la Source (RS)</h3>
									<span class="font-mono text-xs font-bold text-blue-700 bg-blue-50 border border-blue-200 px-2 py-0.5 rounded">A24 = {{ fmt0(c.A24) }}</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200 space-y-1.5">
										<div class="font-semibold text-gray-700">Salaires &amp; CSS <span class="dm-tag">A17, A18</span></div>
										<div class="grid grid-cols-2 gap-2">
											<div><label class="text-[10.5px] text-gray-500">Base Sal. (J17)</label><input v-model.number="V.rs_salaries_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
											<div><label class="text-[10.5px] text-gray-500">RS Sal. (A17)</label><input v-model.number="V.rs_salaries_tax" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
										</div>
										<div><label class="text-[10.5px] text-gray-500">CSS (A18)</label><input v-model.number="V.rs_css_tax" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									</div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200 space-y-1.5">
										<div class="font-semibold text-gray-700">Honoraires &amp; ≥ 1000 D <span class="dm-tag">A19, A21, A23</span></div>
										<div class="grid grid-cols-2 gap-2">
											<div><label class="text-[10.5px] text-gray-500">Base 10% (J19)</label><input v-model.number="V.rs_fees_10_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
											<div><label class="text-[10.5px] text-gray-500">Base 5% (J21)</label><input v-model.number="V.rs_fees_5_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
										</div>
										<div><label class="text-[10.5px] text-gray-500">Base ≥1000 D à 1% (J23)</label><input v-model.number="V.rs_1000_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									</div>
								</div>
							</div>

							<div id="sec_tfp" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700">2. TFP &amp; 3. FOPROLOS</h3>
									<span class="dm-tag">J31 = J28</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
									<div><label class="text-[10.5px] text-gray-500">TFP Ind. 1% Base (J27)</label><input v-model.number="V.tfp_ind_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									<div><label class="text-[10.5px] text-gray-500">TFP Autres 2% Base (J28)</label><input v-model.number="V.tfp_other_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									<div><label class="text-[10.5px] text-gray-500">FOPROLOS 1% (=J28)</label><input :value="fmt0(c.A31)" class="dm-input !h-8 font-mono text-xs font-semibold" readonly /></div>
								</div>
							</div>

							<div id="sec_tva" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700">4. TVA Collectée, Déductible &amp; Report</h3>
									<span class="font-mono text-xs font-bold text-blue-700 bg-blue-50 border border-blue-200 px-2 py-0.5 rounded">{{ c.O52 }} · {{ fmt0(c.G52) }}</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200 space-y-2">
										<div class="font-semibold text-gray-700">Ventes (TVA Collectée — E48)</div>
										<div class="grid grid-cols-3 gap-2">
											<div><label class="text-[10.5px] text-gray-500">CA 7% (K34)</label><input v-model.number="V.tva_sales_7_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
											<div><label class="text-[10.5px] text-gray-500">CA 13% (K35)</label><input v-model.number="V.tva_sales_13_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
											<div><label class="text-[10.5px] text-gray-500">CA 19% (K36)</label><input v-model.number="V.tva_sales_19_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
										</div>
										<div class="text-[11px] font-mono text-gray-600 flex justify-between pt-1 border-t border-gray-200">
											<span>Total TVA Collectée (E48)</span><span class="font-bold text-gray-900">{{ fmt0(c.E48) }}</span>
										</div>
									</div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200 space-y-2">
										<div class="font-semibold text-gray-700">Achats (TVA Déductible — A48)</div>
										<div class="grid grid-cols-2 gap-2">
											<div><label class="text-[10.5px] text-gray-500">Équip. Local (A38)</label><input v-model.number="V.tva_equip_local_vat" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
											<div><label class="text-[10.5px] text-gray-500">Autres Loc. (A41)</label><input v-model.number="V.tva_other_local_vat" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
										</div>
										<div><label class="text-[10.5px] text-gray-500">Crédit / Report mois précédent (G51)</label><input v-model.number="V.tva_prev_credit" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									</div>
								</div>
							</div>

							<div id="sec_tcl" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700">5. Timbre Fiscal (DT) &amp; TCL &amp; Licence</h3>
									<span class="dm-tag">H73 = K34+E34+K36+E36</span>
								</div>
								<div class="p-4 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
									<div><label class="text-[10.5px] text-gray-500">Nb Timbres (H69)</label><input v-model.number="V.stamp_count" :disabled="is_readonly" type="number" step="1" class="dm-input !h-8 font-mono text-xs" /></div>
									<div><label class="text-[10.5px] text-gray-500">TCL Base TTC (H73)</label><input :value="fmt0(c.H73)" class="dm-input !h-8 font-mono text-xs font-semibold" readonly /></div>
									<div><label class="text-[10.5px] text-gray-500">TCL Export (H74)</label><input v-model.number="V.tcl_export_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									<div><label class="text-[10.5px] text-gray-500">Licence (P88)</label><input v-model.number="V.licence_fee" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
								</div>
							</div>

							<div id="sec_other" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700">6. Autres Taxes sur CA (1%)</h3>
									<span class="dm-tag">A64:A66</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
									<div><label class="text-[10.5px] text-gray-500">FODEC Base (H64)</label><input v-model.number="V.other_fodec_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									<div><label class="text-[10.5px] text-gray-500">Soutien Comp. (H65)</label><input v-model.number="V.other_comp_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
									<div><label class="text-[10.5px] text-gray-500">Santé Publique (H66)</label><input v-model.number="V.other_sante_base" :disabled="is_readonly" type="number" step="0.001" class="dm-input !h-8 font-mono text-xs" /></div>
								</div>
							</div>

							<div v-if="doc.lignes && doc.lignes.length" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Figures importées ({{ doc.source_sheet || doc.source_file }})</h3>
									<span class="text-[10.5px] font-mono text-gray-500">{{ doc.lignes.length }} lignes</span>
								</div>
								<div class="overflow-x-auto max-h-64">
									<table class="w-full text-left border-collapse text-xs">
										<thead class="bg-gray-50 text-[10px] uppercase text-gray-500 border-b border-gray-200">
											<tr><th class="py-1.5 px-3">Rubrique</th><th class="py-1.5 px-2">Libellé</th><th class="py-1.5 px-2 text-right">Base</th><th class="py-1.5 px-2 text-right">Montant</th><th class="py-1.5 px-2">Cellule</th></tr>
										</thead>
										<tbody class="divide-y divide-gray-100 font-mono">
											<tr v-for="(l, idx) in doc.lignes" :key="l.name || idx">
												<td class="py-1.5 px-3 text-blue-700">{{ l.code_rubrique }}</td>
												<td class="py-1.5 px-2 font-sans text-gray-700">{{ l.libelle }}</td>
												<td class="py-1.5 px-2 text-right">{{ fmt0(l.base_declaree) }}</td>
												<td class="py-1.5 px-2 text-right font-semibold">{{ fmt0(l.montant_declare) }}</td>
												<td class="py-1.5 px-2 text-gray-400">{{ l.source_cell }}</td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>
						</div>

						<!-- TAB 3: CONTRÔLES -->
						<div v-show="active_tab === 'controles'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-3 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<div>
										<h2 class="text-sm font-semibold text-gray-900">Contrôles Automatiques (DM_Calcu.py)</h2>
										<p class="text-[11.5px] text-gray-500">Statut serveur : <Badge :theme="status_theme(doc.check_status)" :label="doc.check_status || 'Non verifie'" /></p>
									</div>
									<span class="text-[10.5px] font-mono bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 rounded-full">Live Audit</span>
								</div>
								<div class="p-4 space-y-2">
									<div v-for="ch in live_checks" :key="ch.label" class="flex items-center justify-between px-3 py-2 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
										<span class="font-medium">✓ {{ ch.label }}</span>
										<span class="font-mono font-bold">{{ ch.val }}</span>
									</div>
								</div>
							</div>

							<div v-if="doc.controles && doc.controles.length" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200"><h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Contrôles Serveur (verify_mensuelle)</h3></div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs">
										<thead class="bg-gray-50 text-[10px] uppercase text-gray-500 border-b border-gray-200">
											<tr><th class="py-2 px-3">Code</th><th class="py-2 px-2">Gravité</th><th class="py-2 px-2">Message</th><th class="py-2 px-2 text-right">Déclaré</th><th class="py-2 px-2 text-right">Attendu</th><th class="py-2 px-3 text-right">Écart</th></tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-for="(ct, idx) in doc.controles" :key="ct.name || idx">
												<td class="py-2 px-3 font-mono font-medium">{{ ct.check_code }}</td>
												<td class="py-2 px-2"><Badge :theme="ct.severity === 'Erreur' ? 'red' : ct.severity === 'Avertissement' ? 'orange' : 'blue'" :label="ct.severity" /></td>
												<td class="py-2 px-2 text-gray-700">{{ ct.message }}</td>
												<td class="py-2 px-2 text-right font-mono">{{ fmt0(ct.declare) }}</td>
												<td class="py-2 px-2 text-right font-mono">{{ fmt0(ct.attendu) }}</td>
												<td class="py-2 px-3 text-right font-mono">{{ fmt0(ct.ecart) }}</td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4">
								<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700 mb-3">Récapitulatif à Comptabiliser (P79:P89)</h3>
								<div class="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
									<div v-for="([k, v], i) in summary_cards" :key="k" class="flex items-center justify-between px-3 py-2 rounded-lg border" :class="i === 7 ? 'bg-gray-900 text-white border-gray-900 font-bold' : 'bg-gray-50 border-gray-200 text-gray-800'">
										<span>{{ k }}</span><span class="font-mono">{{ v }}</span>
									</div>
								</div>
							</div>
						</div>

						<!-- TAB 4: STRUCTURE & VLM -->
						<div v-show="active_tab === 'schema'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-3 bg-gray-50 border-b border-gray-200 flex items-center justify-between flex-wrap gap-2">
									<div><h2 class="text-sm font-semibold text-gray-900">How VLM / OCR Identifies Déclaration Mensuelle</h2><p class="text-[11.5px] text-gray-500">Rules separating التصريح الشهري بالأداءات from other uploads.</p></div>
									<span class="text-[10.5px] font-mono bg-blue-50 text-blue-700 border border-blue-200 px-2 py-0.5 rounded-full">Classification Engine</span>
								</div>
								<div class="p-4 grid grid-cols-1 md:grid-cols-2 gap-3">
									<div class="p-3 rounded-lg bg-emerald-50 border border-emerald-200">
										<div class="text-[11px] font-semibold uppercase tracking-wide text-emerald-800 mb-1.5">Positive Signals</div>
										<ul class="text-xs text-emerald-950 space-y-1 list-disc pl-4">
											<li>Header: <strong>الجمهورية التونسية / وزارة المالية / التصريح الشهري بالأداءات</strong></li>
											<li>Digit grid: <strong>السنة (A5:D5)</strong>, <strong>الشهر (G5:H5)</strong>, <strong>رمز (L5)</strong></li>
											<li>Checkbox row: <strong>DHOT, TCL, D.T, FODEC, TVA, D.CON, FOPR, TFP, R S</strong></li>
											<li>RTL sections: <strong>RS → TFP → FOPROLOS → TVA → DT → TCL → P79:P89</strong></li>
										</ul>
									</div>
									<div class="p-3 rounded-lg bg-amber-50 border border-amber-200">
										<div class="text-[11px] font-semibold uppercase tracking-wide text-amber-800 mb-1.5">Reject / Route Elsewhere</div>
										<ul class="text-xs text-amber-950 space-y-1 list-disc pl-4">
											<li><strong>RS Achat (TEJ)</strong>: single-page certificate with UUID + QR</li>
											<li><strong>Facture Achat</strong>: item lines (Qté × PU), Remise, DC, Timbre</li>
											<li><strong>Relevé Bancaire</strong>: Débit / Crédit / Solde ledger with RIB</li>
											<li><strong>Lettre de Change</strong>: bill of exchange with Échéance &amp; Tiré</li>
										</ul>
									</div>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-3 bg-gray-50 border-b border-gray-200 flex items-center justify-between flex-wrap gap-2">
									<div><h2 class="text-sm font-semibold text-gray-900">Excel Cell Mapping &amp; VLM Anchors</h2><p class="text-[11.5px] text-gray-500">Mapped to DM_Template.py &amp; DM_Calcu.py.</p></div>
									<button type="button" class="text-xs font-medium px-2.5 py-1.5 rounded-md bg-[#2563eb] hover:bg-blue-700 text-white" @click="add_schema_open = !add_schema_open">+ Add Rule</button>
								</div>
								<div v-if="add_schema_open" class="p-4 bg-blue-50/60 border-b border-blue-100 grid grid-cols-1 sm:grid-cols-5 gap-2">
									<input v-model="ns.field" class="dm-input !h-8 bg-white font-mono text-xs" placeholder="fieldname" />
									<input v-model="ns.cell" class="dm-input !h-8 bg-white font-mono text-xs" placeholder="Excel cell" />
									<select v-model="ns.type" class="dm-input !h-8 bg-white text-xs"><option>Currency</option><option>Percent</option><option>Int</option><option>Data</option><option>Check</option></select>
									<input v-model="ns.anchor" class="dm-input !h-8 bg-white text-xs" placeholder="VLM Anchor" />
									<button type="button" class="h-8 bg-gray-900 hover:bg-gray-800 text-white text-xs font-medium rounded-md px-3" @click="save_schema_rule">Save</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[640px]">
										<thead><tr class="bg-gray-50 text-[10.5px] uppercase tracking-wider text-gray-500 border-b border-gray-200"><th class="py-2 px-3">Fieldname</th><th class="py-2 px-2">Excel Cell</th><th class="py-2 px-2">Type</th><th class="py-2 px-2">VLM / OCR Anchor</th><th class="py-2 px-3">Formula / Validation</th></tr></thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-for="r in schema_rows" :key="r.field" class="hover:bg-blue-50/40">
												<td class="py-2 px-3 font-mono font-medium text-blue-700">{{ r.field }}</td>
												<td class="py-2 px-2"><span class="dm-tag">{{ r.cell }}</span></td>
												<td class="py-2 px-2"><span class="text-[10px] font-mono bg-gray-100 text-gray-700 px-1.5 py-0.5 rounded">{{ r.type }}</span></td>
												<td class="py-2 px-2 text-gray-600">{{ r.anchor }}</td>
												<td class="py-2 px-3 font-mono text-[10.5px] text-emerald-700">{{ r.rule }}</td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>
						</div>

						<!-- TAB 5: JSON & PROMPT -->
						<div v-show="active_tab === 'json'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
								<div class="px-4 py-2.5 bg-gray-900 text-gray-100 flex items-center justify-between text-xs font-mono">
									<span class="flex items-center gap-2"><span class="w-2 h-2 rounded-full bg-emerald-400"></span>declaration_mensuelle_payload.json</span>
									<button type="button" class="px-2.5 py-1 rounded bg-white/10 hover:bg-white/20 text-white text-[11px] font-sans font-medium" @click="copy_text(json_text, 'JSON')">Copy JSON</button>
								</div>
								<pre class="p-4 bg-[#0f172a] text-gray-100 text-[11.5px] font-mono overflow-x-auto max-h-[360px] leading-relaxed m-0">{{ json_text }}</pre>
							</div>
							<div class="bg-white border border-gray-200 rounded-xl overflow-hidden shadow-sm">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">Ready-to-Use VLM / OCR Extraction Prompt (DM 2-Page)</span>
									<button type="button" class="px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-gray-700 text-[11px] font-medium" @click="copy_text(prompt_text, 'Prompt')">Copy Prompt</button>
								</div>
								<pre class="p-4 bg-gray-50 text-gray-700 text-[11.5px] font-mono whitespace-pre-wrap leading-relaxed m-0">{{ prompt_text }}</pre>
							</div>
						</div>
					</div>
				</section>
			</main>
		</template>
		<DmPreviewDrawer
			:open="dm_preview_open"
			:title="__('Déclaration Mensuelle — Officielle (Jinja / XLSX)')"
			:engine="dm_preview_engine"
			:filename="dm_preview_filename"
			:loading="dm_preview_loading"
			:exporting="dm_preview_exporting"
			:error="dm_preview_error"
			:pdf-warning="dm_preview_warning"
			:html="dm_preview_html"
			:pdf-url="dm_preview_pdf_url"
			v-model:view="dm_preview_view"
			@close="dm_preview_open = false"
			@refresh="refresh_dm_preview"
			@export-xlsx="export_dm_xlsx('')"
		/>
		<SaisieEcritureDrawer
			:open="entry_drawer_open"
			:source-doctype="DOCTYPE"
			:source-name="entry_drawer_name || doc.name || ''"
			:suggested-lines="entry_drawer_name === doc.name ? [] : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.dm-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.dm-input { width: 100%; height: 34px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 7px; padding: 0 9px; font-size: 12.5px; color: #0f172a; transition: all 0.15s ease; }
.dm-input:hover:not(:disabled):not([readonly]) { border-color: #cbd5e1; background: #fff; }
.dm-input:focus { outline: none; background: #fff; border-color: #2563eb; box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12); }
.dm-input[readonly], .dm-input:disabled { background: #f1f5f9; color: #475569; border-color: #e2e8f0; cursor: default; }
.dm-label { display: flex; align-items: center; justify-content: space-between; font-size: 11.5px; font-weight: 500; color: #475569; margin-bottom: 4px; }
.dm-tag { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 9px; color: #2563eb; background: #eff6ff; border: 1px solid #bfdbfe; padding: 0 4px; border-radius: 3px; }

.dm-island.is-dark,
:global([data-theme="dark"] .dm-island) {
	background: #171717 !important;
	color: #f8f8f8 !important;
	color-scheme: dark;
}
.dm-island.is-dark :deep(.bg-white),
:global([data-theme="dark"] .dm-island .bg-white) {
	background-color: #1f1f1f !important;
}
.dm-island.is-dark :deep(.bg-white\/80),
:global([data-theme="dark"] .dm-island .bg-white\/80) {
	background-color: rgba(31, 31, 31, 0.9) !important;
}
.dm-island.is-dark :deep(.bg-gray-50),
.dm-island.is-dark :deep(.bg-\[\#f8f9fb\]),
.dm-island.is-dark :deep(.bg-\[\#f4f5f7\]),
.dm-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .dm-island .bg-gray-50),
:global([data-theme="dark"] .dm-island .bg-\[\#f8f9fb\]),
:global([data-theme="dark"] .dm-island .bg-\[\#f4f5f7\]),
:global([data-theme="dark"] .dm-island .bg-\[\#f5f6f8\]) {
	background-color: #242424 !important;
}
.dm-island.is-dark :deep(.bg-\[\#e9edf2\]),
.dm-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .dm-island .bg-\[\#e9edf2\]),
:global([data-theme="dark"] .dm-island .bg-gray-100) {
	background-color: #171717 !important;
}
.dm-island.is-dark :deep(.border-gray-300),
.dm-island.is-dark :deep(.border-gray-200),
.dm-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .dm-island .border-gray-300),
:global([data-theme="dark"] .dm-island .border-gray-200),
:global([data-theme="dark"] .dm-island .border-gray-100) {
	border-color: #383838 !important;
}
.dm-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.dm-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .dm-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .dm-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) {
	border-color: #292929 !important;
}
.dm-island.is-dark :deep(.text-gray-900),
.dm-island.is-dark :deep(.text-gray-800),
:global([data-theme="dark"] .dm-island .text-gray-900),
:global([data-theme="dark"] .dm-island .text-gray-800) {
	color: #f8f8f8 !important;
}
.dm-island.is-dark :deep(.text-gray-700),
.dm-island.is-dark :deep(.text-gray-600),
:global([data-theme="dark"] .dm-island .text-gray-700),
:global([data-theme="dark"] .dm-island .text-gray-600) {
	color: #d9d9d9 !important;
}
.dm-island.is-dark :deep(.text-gray-500),
.dm-island.is-dark :deep(.text-gray-400),
:global([data-theme="dark"] .dm-island .text-gray-500),
:global([data-theme="dark"] .dm-island .text-gray-400) {
	color: #999999 !important;
}
.dm-island.is-dark :deep(input),
.dm-island.is-dark :deep(select),
.dm-island.is-dark :deep(textarea),
:global([data-theme="dark"] .dm-island input),
:global([data-theme="dark"] .dm-island select),
:global([data-theme="dark"] .dm-island textarea) {
	background-color: #242424 !important;
	border-color: #424242 !important;
	color: #f8f8f8 !important;
	color-scheme: dark;
}
.dm-island.is-dark :deep(tr:hover),
:global([data-theme="dark"] .dm-island tr:hover) {
	background-color: #292929 !important;
}
.dm-island.is-dark :deep(.hover\:bg-gray-50:hover),
.dm-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .dm-island .hover\:bg-gray-50:hover),
:global([data-theme="dark"] .dm-island .hover\:bg-gray-100:hover) {
	background-color: #292929 !important;
}
</style>

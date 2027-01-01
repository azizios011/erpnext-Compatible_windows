<!-- Facture Achat — Frappe UI split-view island page for the Facturation module.

     Routes (props.route / props.query):
       - /app/facture-achat                  → list of Facture Achat documents
       - /app/facture-achat/creation         → new Facture Achat studio
       - /app/facture-achat/modify/<MVT>     → edit saved Facture Achat studio
       - /app/facture-achat/inspect/<MVT>    → read-only inspect view
       - /app/facture-achat/<MVT>            → redirected to inspect

     Uses the existing Facture Achat DocType + child tables (Facture Achat Item,
     Facture Achat Tax), respects Axeane Entreprise/Exercice context scoping,
     and wires directly into erpnext.facturation.open_entry / view_entry. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";
import { Badge, Button } from "frappe-ui";

import FacturePdfViewer from "./facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "Facture Achat";
const PAGE = "facture-achat-view";
const TITLE = "Facture Achat";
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

// ── helpers ──────────────────────────────────────────────────────────────────
const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};
const round3 = (n) => Math.round((flt(n) + Number.EPSILON) * 1000) / 1000;

function fmtTN(n) {
	if (!Number.isFinite(Number(n))) return "0,000";
	const fixed = round3(n).toFixed(3);
	const [intPart, decPart] = fixed.split(".");
	const spaced = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
	return `${spaced},${decPart}`;
}

function context_obj() {
	return window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
}
function context_entreprise() {
	return context_obj()?.entreprise || "";
}
function context_exercice() {
	return context_obj()?.exercice || "";
}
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
				const text = (arr || [])
					.map((m) => (typeof m === "string" ? JSON.parse(m)?.message : m?.message))
					.filter(Boolean)
					.join(" · ");
				if (text) return text;
			} catch {
				// ignore
			}
		}
		if (error.exc) return String(error.exc).split("\n").pop();
	}
	return __("Une erreur est survenue.");
}

function toast(message, indicator = "green") {
	frappe.show_alert({ message, indicator }, 3);
}

// ── render error guard & viewport sizing ────────────────────────────────────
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
	const top = el.getBoundingClientRect().top;
	const avail = Math.max(520, Math.floor(window.innerHeight - top - 8));
	island_height.value = `${avail}px`;
}

// ── routing ─────────────────────────────────────────────────────────────────
const mode = computed(() => {
	if (!props.route?.length) return "list";
	const head = props.route[0];
	if (head === "creation" || head === "modify" || head === "inspect") return head;
	return "redirect";
});
const record_name = computed(() =>
	mode.value === "modify" || mode.value === "inspect" ? props.route?.[1] || "" : ""
);
const is_readonly = computed(() => mode.value === "inspect");
const is_creation = computed(() => mode.value === "creation");

// ── static Facture Achat schema & VLM metadata ──────────────────────────────
const DEFAULT_SCHEMA_FIELDS = [
	{ field: "reference_number", label: "Reference Number", type: "Data", required: true, group: "doc", anchor: 'Below "FACTURE N°" (regex: FT\\+?\\d+/\\d+)', rule: "Unique per supplier" },
	{ field: "posting_date", label: "Date Facture", type: "Date", required: true, group: "doc", anchor: 'Top-left "Date :" or exit stamp', rule: "ISO YYYY-MM-DD" },
	{ field: "doc_subtype", label: "Sous-type Document", type: "Data", required: false, group: "doc", anchor: "Centered bold header title", rule: "BL+Facture vs Facture" },
	{ field: "order_ref", label: "Réf. Commande", type: "Data", required: false, group: "doc", anchor: 'Right of "Réf. Commande :"', rule: "Link to Purchase Order" },
	{ field: "internal_stamp", label: "N° Chronologique", type: "Data", required: false, group: "doc", anchor: "Chronological stamp number", rule: "Optional tracking" },
	{ field: "supplier_name_ocr", label: "Fournisseur", type: "Link", required: true, group: "supplier", anchor: "Top-left logo / header brand", rule: "Match ERPNext Supplier" },
	{ field: "supplier_mf", label: "MF Fournisseur", type: "Data", required: true, group: "supplier", anchor: '"M. Fiscal" or footer "Code TVA"', rule: "TN regex: \\d{7}[A-Z]/[A-Z]/[A-Z]/\\d{3}" },
	{ field: "supplier_ets", label: "Éts. Secondaire", type: "Data", required: false, group: "supplier", anchor: '"Éts. Secondaire"', rule: "Optional branch code" },
	{ field: "supplier_address", label: "Adresse Fournisseur", type: "Small Text", required: false, group: "supplier", anchor: "Supplier header / footer block", rule: "Free text" },
	{ field: "client_name", label: "Client (Destinataire)", type: "Data", required: true, group: "client", anchor: 'Block under "Adressé à :"', rule: "Verify matches own company" },
	{ field: "client_mf", label: "MF/CIN Client", type: "Data", required: false, group: "client", anchor: 'Right of "MF/CIN :"', rule: "13-char TN fiscal ID" },
	{ field: "client_code", label: "N° Client", type: "Data", required: false, group: "client", anchor: 'Right of "N° Client :"', rule: "Supplier customer code" },
	{ field: "client_address", label: "Adresse Livraison", type: "Small Text", required: false, group: "client", anchor: "Below client name", rule: "Delivery address" },
	{ field: "items_table", label: "Lignes Articles", type: "Table", required: true, group: "items", anchor: "Réf | Désignation | Qté | PU | Rem | Net HT | DC | TVA | TTC", rule: "Sum(Net HT) == TOTAL NET HT" },
	{ field: "payment_mode", label: "Mode de règlement", type: "Select", required: false, group: "tax", anchor: 'Right of "Mode de règlement"', rule: "CHEQUE | ESPECE | VIREMENT | TRAITE" },
	{ field: "tva_table", label: "Ventilation TVA", type: "Table", required: true, group: "tax", anchor: "Columns: Taux | Base | Montant", rule: "Base = Net HT + DC (TN Rule)" },
	{ field: "totals_box", label: "Totaux Fiscaux", type: "Float", required: true, group: "totals", anchor: 'Bottom-right table ending in "TOTAL TTC"', rule: "Net HT + DC + TVA + Timbre = TTC" },
	{ field: "amount_words", label: "Montant en Lettres", type: "Small Text", required: false, group: "tax", anchor: 'After "Arrêtée la présente facture à..."', rule: "Cross-check vs TOTAL TTC" },
];

const CLASSIFICATION_PROFILE = {
	mustHave: [
		"Matricule Fiscal (Fournisseur)",
		"TOTAL BRUT HT / NET HT",
		"TVA + Base TVA",
		"DROIT DE TIMBRE (1,000 TND)",
		"Adressé à : (Our Company)",
	],
	neverConfuseWith: [
		'RS Achat (shows "Retenue à la Source" & taux 1%/1.5%/15%)',
		"Relevé Bancaire (columns Débit / Crédit / Solde)",
		"Facture Vente (Our Company is the Émetteur in top-left)",
	],
	discriminators: "Contains line-item table with unit prices + tax breakdown (DC/TVA/Timbre) + supplier MF ≠ own company MF.",
};

const schema_fields = ref(JSON.parse(JSON.stringify(DEFAULT_SCHEMA_FIELDS)));
const canonical_validator = ref(null);
const add_field_open = ref(false);
const new_field = reactive({ field: "", label: "", type: "Data", anchor: "", rule: "" });

async function load_validator_schema() {
	try {
		const res = await frappe.xcall(`${FACT_API}.get_facture_achat_schema`);
		if (res?.canonical) canonical_validator.value = res.canonical;
	} catch {
		// keep default schema rules
	}
}

// ── list mode ───────────────────────────────────────────────────────────────
const rows = ref([]);
const list_loading = ref(false);
const total_rows = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");
const list_ocr = ref("all");
const list_entry_status = ref("all");
const selected_names = ref([]);
const creating_releve = ref(false);
const all_selected = computed(
	() => rows.value.length > 0 && rows.value.every((r) => selected_names.value.includes(r.name))
);
function open_ai_ocr_selected() {
	if (!window.erpnext?.facturation?.open_ai_ocr_panel) return;
	window.erpnext.facturation.open_ai_ocr_panel({
		mode: "extract",
		doctype: DOCTYPE,
		names: [...selected_names.value],
		onMoved: () => load_list(),
	});
}
watch(selected_names, (vals) => {
	window.__facturation_selected = { doctype: DOCTYPE, names: [...(vals || [])] };
}, { deep: true });

function toggle_all(e) {
	selected_names.value = e.target.checked ? rows.value.map((r) => r.name) : [];
}
function toggle_row(name) {
	selected_names.value = selected_names.value.includes(name)
		? selected_names.value.filter((n) => n !== name)
		: [...selected_names.value, name];
}
async function create_releve_achat() {
	if (!selected_names.value.length) return;
	creating_releve.value = true;
	try {
		const res = await frappe.xcall(
			"erpnext.custom_modules.facturation.releve_from_invoices.create_releve_achat_from_invoices",
			{ invoice_names: selected_names.value }
		);
		selected_names.value = [];
		frappe.show_alert({
			message: __("Relevé Achat {0} créé ({1} facture(s)).", [res.mvt || res.name, res.row_count]),
			indicator: "green",
		});
		frappe.set_route("releve-achat-view", "modify", res.name);
	} catch (e) {
		frappe.msgprint({ title: __("Erreur"), message: e?.message || String(e), indicator: "red" });
	} finally {
		creating_releve.value = false;
	}
}
const date_from = ref("");
const date_to = ref("");

function list_filters() {
	const f = { entreprise: context_entreprise(), exercice: context_exercice() };
	if (list_status.value !== "all") f.status = list_status.value;
	if (list_ocr.value !== "all") f.ocr_status = list_ocr.value;
	if (list_entry_status.value !== "all") f.entry_status = list_entry_status.value;
	if (date_from.value && date_to.value) f.posting_date = ["between", [date_from.value, date_to.value]];
	else if (date_from.value) f.posting_date = [">=", date_from.value];
	else if (date_to.value) f.posting_date = ["<=", date_to.value];
	return f;
}

async function load_list() {
	if (!has_context.value) {
		rows.value = [];
		total_rows.value = 0;
		return;
	}
	list_loading.value = true;
	try {
		const filters = list_filters();
		const term = list_search.value.trim();
		const args = {
			doctype: DOCTYPE,
			fields: [
				"name",
				"mvt",
				"posting_date",
				"reference_number",
				"supplier",
				"file_name",
				"total_ttc",
				"status",
				"ocr_status",
				"entry_status",
				"entry",
				"entry_doctype",
			],
			filters,
			order_by: "posting_date desc, creation desc",
			limit_start: (page.value - 1) * PAGE_SIZE,
			limit_page_length: PAGE_SIZE,
		};
		if (term) {
			args.or_filters = [
				["name", "like", `%${term}%`],
				["mvt", "like", `%${term}%`],
				["reference_number", "like", `%${term}%`],
				["supplier", "like", `%${term}%`],
				["file_name", "like", `%${term}%`],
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

function open_new() {
	frappe.set_route(PAGE, "creation");
}
function open_row(row) {
	frappe.set_route(PAGE, "modify", row.name);
}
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
	if (doc.entry && doc.entry_doctype && window.erpnext?.facturation?.view_entry) {
		window.erpnext.facturation.view_entry(doc.entry_doctype, doc.entry);
	}
}
function back_to_list() {
	frappe.set_route(PAGE, {});
}

// ── editor state ────────────────────────────────────────────────────────────
const active_tab = ref("form"); // "form" | "schema" | "json" | "od"
const fa_preview_lines = computed(() => {
	const ht = Math.round((parseFloat(doc.total_net_ht) || 0) * 1000) / 1000;
	const dc = Math.round((parseFloat(doc.total_dc) || 0) * 1000) / 1000;
	const tva = Math.round((parseFloat(doc.total_tva) || 0) * 1000) / 1000;
	const timbre = Math.round((parseFloat(doc.timbre_fiscal) || 0) * 1000) / 1000;
	const ttc = Math.round((parseFloat(doc.total_ttc) || (ht + dc + tva + timbre)) * 1000) / 1000;
	if (ttc <= 0 && ht <= 0) return [];
	const ref_no = doc.reference_number || doc.name || "";
	const sup = doc.supplier_name_ocr || doc.supplier || "Fournisseur";
	const lines_out = [{ account: "607000 · Achats / Charges", libelle: `Fact. Achat ${ref_no}`, debit: ht + dc, credit: 0 }];
	if (tva) lines_out.push({ account: "436660 · TVA déductible", libelle: `TVA Fact. ${ref_no}`, debit: tva, credit: 0 });
	if (timbre) lines_out.push({ account: "665400 · Timbre fiscal", libelle: `Timbre ${ref_no}`, debit: timbre, credit: 0 });
	lines_out.push({ account: `401* · ${sup}`, libelle: `Fact. Achat ${ref_no}`, debit: 0, credit: ttc, tone: "accent" });
	return lines_out;
});
const fa_prechecks = computed(() => {
	const ttc = parseFloat(doc.total_ttc) || 0;
	return [
		{ label: __("Éligibilité Retenue à la Source (≥ 1 000,000 TND)"), value: ttc >= 1000 ? __("RS 1% applicable") : __("Non applicable"), tone: ttc >= 1000 ? "warn" : "ok" },
		{ label: __("Fournisseur lié"), value: doc.supplier || __("À sélectionner"), tone: doc.supplier ? "accent" : "warn" },
	];
});
const active_field = ref("");
const doc_loading = ref(false);
const saving = ref(false);
const deleting = ref(false);
const uploading = ref(false);
const page_error = ref("");
const show_viewer = ref(true);
const viewer_ref = ref(null);

function empty_doc() {
	return {
		name: "",
		mvt: "",
		journal: "AC",
		posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
		due_date: "",
		reference_number: "",
		doc_subtype: "",
		order_ref: "",
		internal_stamp: "",
		truck_code: "",
		attachment: "",
		file_name: "",
		status: "Pending",
		supplier: "",
		supplier_name_ocr: "",
		supplier_mf: "",
		supplier_ets: "",
		supplier_address: "",
		client_name: "",
		client_mf: "",
		client_code: "",
		client_address: "",
		payment_mode: "CHEQUE",
		amount_words: "",
		total_brut_ht: 0,
		total_remise: 0,
		total_net_ht: 0,
		total_dc: 0,
		total_tva_base: 0,
		total_tva: 0,
		timbre_fiscal: 1.0,
		total_ttc: 0,
		description: "",
		entry_doctype: "",
		entry: "",
		ocr_status: "Non traite",
		ocr_confidence: 0,
		entry_status: "Non saisie",
		ocr_boxes_json: "",
		ocr_raw_json: "",
		items: [],
		taxes: [],
	};
}

const doc = reactive(empty_doc());
const ocr_boxes = ref([]);
const saved_snapshot_ttc = ref(null);

// Supplier Link autocomplete
const supplier_query = ref("");
const supplier_options = ref([]);
const supplier_dropdown_open = ref(false);
let supplier_timer = null;

function search_suppliers(term) {
	clearTimeout(supplier_timer);
	supplier_timer = setTimeout(async () => {
		try {
			const filters = term ? [["name", "like", `%${term}%`]] : [];
			const res = await frappe.xcall("frappe.client.get_list", {
				doctype: "Supplier",
				fields: ["name", "supplier_name"],
				or_filters: term
					? [
							["name", "like", `%${term}%`],
							["supplier_name", "like", `%${term}%`],
					  ]
					: undefined,
				filters: term ? undefined : filters,
				limit_page_length: 15,
			});
			supplier_options.value = res || [];
		} catch {
			supplier_options.value = [];
		}
	}, 180);
}

function on_supplier_focus() {
	if (is_readonly.value) return;
	supplier_dropdown_open.value = true;
	search_suppliers(supplier_query.value);
}

function on_supplier_input() {
	doc.supplier = supplier_query.value;
	supplier_dropdown_open.value = true;
	search_suppliers(supplier_query.value);
}

function pick_supplier(opt) {
	doc.supplier = opt.name;
	supplier_query.value = opt.name;
	if (!doc.supplier_name_ocr) doc.supplier_name_ocr = opt.supplier_name || opt.name;
	supplier_dropdown_open.value = false;
}

function on_supplier_blur() {
	setTimeout(() => {
		supplier_dropdown_open.value = false;
	}, 150);
}

function parse_boxes(raw) {
	if (!raw) return [];
	if (Array.isArray(raw)) return raw;
	try {
		const parsed = JSON.parse(raw);
		return Array.isArray(parsed) ? parsed : [];
	} catch {
		return [];
	}
}

function populate_doc(d) {
	const base = empty_doc();
	Object.keys(base).forEach((k) => {
		if (k === "items") {
			doc.items = (d.items || []).map((r) => ({
				name: r.name,
				ref: r.ref || "",
				designation: r.designation || "",
				unit: r.unit || "C",
				qty: flt(r.qty),
				pu_brut: flt(r.pu_brut),
				rem_pct: flt(r.rem_pct),
				dc_pct: flt(r.dc_pct),
				tva_pct: r.tva_pct === undefined || r.tva_pct === null ? 19 : flt(r.tva_pct),
			}));
		} else if (k === "taxes") {
			doc.taxes = (d.taxes || []).map((t) => ({
				name: t.name,
				rate: flt(t.rate),
				base_amount: flt(t.base_amount),
				tax_amount: flt(t.tax_amount),
			}));
		} else if (d[k] !== undefined && d[k] !== null) {
			doc[k] = d[k];
		} else {
			doc[k] = base[k];
		}
	});
	supplier_query.value = doc.supplier || "";
	ocr_boxes.value = parse_boxes(doc.ocr_boxes_json);
	saved_snapshot_ttc.value = d.total_ttc !== undefined ? round3(d.total_ttc) : null;
}

async function init_record(name) {
	page_error.value = "";
	if (!name) {
		populate_doc(empty_doc());
		return;
	}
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

// ── live Tunisian fiscal calculations ───────────────────────────────────────
const calc = computed(() => {
	const items = doc.items || [];
	const timbre = flt(doc.timbre_fiscal);

	if (items.length) {
		let brut = 0;
		let remise = 0;
		let netHt = 0;
		let dc = 0;
		let tvaBase = 0;
		let tva = 0;
		const byRate = new Map();

		const computedRows = items.map((r) => {
			const rBrut = flt(r.qty) * flt(r.pu_brut);
			const rRem = rBrut * (flt(r.rem_pct) / 100);
			const rNet = rBrut - rRem;
			const rDc = rNet * (flt(r.dc_pct) / 100);
			const rBase = rNet + rDc;
			const rTva = rBase * (flt(r.tva_pct) / 100);
			const rTtc = rBase + rTva;

			brut += rBrut;
			remise += rRem;
			netHt += rNet;
			dc += rDc;
			tvaBase += rBase;
			tva += rTva;

			const rateKey = Math.round(flt(r.tva_pct) * 100) / 100;
			const b = byRate.get(rateKey) || { rate: rateKey, base_amount: 0, tax_amount: 0 };
			b.base_amount += rBase;
			b.tax_amount += rTva;
			byRate.set(rateKey, b);

			return { ...r, rBrut, rRem, rNet, rDc, rBase, rTva, rTtc };
		});

		const tvaRows = Array.from(byRate.values())
			.sort((a, b) => a.rate - b.rate)
			.map((b) => ({ rate: b.rate, base_amount: round3(b.base_amount), tax_amount: round3(b.tax_amount) }));

		return {
			source: "items",
			computedRows,
			tvaRows,
			brut: round3(brut),
			remise: round3(remise),
			netHt: round3(netHt),
			dc: round3(dc),
			tvaBase: round3(tvaBase),
			tva: round3(tva),
			timbre: round3(timbre),
			ttc: round3(tvaBase + tva + timbre),
		};
	}

	const brut = round3(doc.total_brut_ht);
	const remise = round3(doc.total_remise);
	const netHt = round3(doc.total_net_ht || brut - remise);
	const dc = round3(doc.total_dc);
	const tvaBase = round3(netHt + dc);
	const tva = round3(doc.total_tva);
	const ttc = round3(tvaBase + tva + timbre);
	const tvaRows = doc.taxes?.length
		? doc.taxes.map((t) => ({ rate: flt(t.rate), base_amount: round3(t.base_amount), tax_amount: round3(t.tax_amount) }))
		: tvaBase || tva
		? [{ rate: 19, base_amount: tvaBase, tax_amount: tva }]
		: [];

	return {
		source: "manual",
		computedRows: [],
		tvaRows,
		brut,
		remise,
		netHt,
		dc,
		tvaBase,
		tva,
		timbre: round3(timbre),
		ttc,
	};
});

const validation_checks = computed(() => {
	const c = calc.value;
	const netOk = !c.brut || Math.abs(c.brut - c.remise - c.netHt) < 0.005;
	const baseOk = Math.abs(c.netHt + c.dc - c.tvaBase) < 0.005;
	const hasSaved = saved_snapshot_ttc.value !== null && saved_snapshot_ttc.value > 0;
	const ttcDiff = hasSaved ? Math.abs(c.ttc - saved_snapshot_ttc.value) : 0;
	const ttcOk = !hasSaved || ttcDiff < 0.005;
	return [
		{ label: "Net HT = Brut HT − Remise", ok: netOk, detail: fmtTN(c.netHt) },
		{ label: "Base TVA = Net HT + DC", ok: baseOk, detail: fmtTN(c.tvaBase) },
		{
			label: hasSaved ? `Total TTC vs enregistré (${fmtTN(saved_snapshot_ttc.value)})` : "Total TTC = Base TVA + TVA + Timbre",
			ok: ttcOk,
			detail: hasSaved ? `Δ ${fmtTN(ttcDiff)} TND` : fmtTN(c.ttc),
		},
	];
});

const logic_ok = computed(() => validation_checks.value.every((r) => r.ok));

function add_item_row() {
	doc.items.push({
		ref: "",
		designation: "",
		unit: "C",
		qty: 1,
		pu_brut: 0,
		rem_pct: 0,
		dc_pct: 0,
		tva_pct: 19,
	});
}

function remove_item_row(idx) {
	doc.items.splice(idx, 1);
}

// ── two-way PDF <-> field highlighting ──────────────────────────────────────
const active_hint = computed(() => {
	if (!active_field.value) return "";
	const meta = schema_fields.value.find((s) => s.field === active_field.value);
	if (!meta) return "";
	return `${meta.label} (${meta.field}) — ${meta.anchor}`;
});

function select_field(fieldName, scrollRight = false) {
	active_field.value = fieldName;
	if (scrollRight) {
		active_tab.value = "form";
		nextTick(() => {
			const el = document.querySelector(`.fa-field-card[data-field="${fieldName}"]`);
			el?.scrollIntoView({ behavior: "smooth", block: "center" });
		});
	}
}

function on_schema_row_click(fieldName) {
	active_field.value = fieldName;
	show_viewer.value = true;
	nextTick(() => viewer_ref.value?.show_all_zones_and_boxes?.());
}

// ── file upload ─────────────────────────────────────────────────────────────
async function handle_file_upload(file) {
	uploading.value = true;
	try {
		const formData = new FormData();
		formData.append("file", file, file.name);
		formData.append("is_private", "1");
		if (doc.name) {
			formData.append("doctype", DOCTYPE);
			formData.append("docname", doc.name);
		}
		const headers = {};
		if (frappe.csrf_token) headers["X-Frappe-CSRF-Token"] = frappe.csrf_token;
		const resp = await fetch("/api/method/upload_file", {
			method: "POST",
			headers,
			body: formData,
			credentials: "include",
		});
		const data = await resp.json();
		if (!resp.ok || !data?.message?.file_url) {
			throw new Error(data?.exception || __("Échec du téléversement."));
		}
		doc.attachment = data.message.file_url;
		doc.file_name = data.message.file_name || file.name;
		toast(__("Fichier joint avec succès."));
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		uploading.value = false;
	}
}

// ── save / delete ───────────────────────────────────────────────────────────
async function save_doc() {
	if (is_readonly.value) return;
	if (!has_context.value) {
		toast(__("Choisissez une entreprise et un exercice dans le contexte comptable."), "orange");
		return;
	}
	if (!doc.supplier?.trim()) {
		toast(__("Le champ Fournisseur est obligatoire."), "orange");
		select_field("supplier_name_ocr", true);
		return;
	}
	if (!doc.posting_date) {
		toast(__("La date pièce est obligatoire."), "orange");
		select_field("posting_date", true);
		return;
	}

	saving.value = true;
	try {
		const c = calc.value;
		const payload = {
			doctype: DOCTYPE,
			posting_date: doc.posting_date,
			due_date: doc.due_date || null,
			reference_number: doc.reference_number || "",
			doc_subtype: doc.doc_subtype || "",
			order_ref: doc.order_ref || "",
			internal_stamp: doc.internal_stamp || "",
			truck_code: doc.truck_code || "",
			attachment: doc.attachment || "",
			status: doc.status || "Pending",
			supplier: doc.supplier.trim(),
			supplier_name_ocr: doc.supplier_name_ocr || "",
			supplier_mf: doc.supplier_mf || "",
			supplier_ets: doc.supplier_ets || "",
			supplier_address: doc.supplier_address || "",
			client_name: doc.client_name || "",
			client_mf: doc.client_mf || "",
			client_code: doc.client_code || "",
			client_address: doc.client_address || "",
			payment_mode: doc.payment_mode || "",
			amount_words: doc.amount_words || "",
			total_brut_ht: c.brut,
			total_remise: c.remise,
			total_net_ht: c.netHt,
			total_dc: c.dc,
			total_tva_base: c.tvaBase,
			total_tva: c.tva,
			timbre_fiscal: c.timbre,
			total_ttc: c.ttc,
			description: doc.description || "",
			ocr_boxes_json: ocr_boxes.value.length ? JSON.stringify(ocr_boxes.value) : doc.ocr_boxes_json || "",
			items: doc.items
				.filter((r) => (r.designation || r.ref || flt(r.pu_brut) || flt(r.qty)))
				.map((r) => ({
					ref: r.ref || "",
					designation: r.designation || r.ref || "Article",
					unit: r.unit || "",
					qty: flt(r.qty),
					pu_brut: round3(r.pu_brut),
					rem_pct: flt(r.rem_pct),
					dc_pct: flt(r.dc_pct),
					tva_pct: flt(r.tva_pct),
				})),
			taxes: c.tvaRows.map((t) => ({
				rate: flt(t.rate),
				base_amount: round3(t.base_amount),
				tax_amount: round3(t.tax_amount),
			})),
		};

		let saved;
		if (doc.name) {
			payload.name = doc.name;
			saved = await frappe.xcall("frappe.client.save", { doc: payload });
		} else {
			saved = await frappe.xcall("frappe.client.insert", { doc: payload });
		}

		populate_doc(saved);
		toast(__("Facture Achat enregistrée : {0}", [saved.name]));
		if (is_creation.value && saved.name) {
			frappe.set_route(PAGE, "modify", saved.name);
		}
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		saving.value = false;
	}
}

async function delete_doc() {
	if (!doc.name || is_readonly.value) return;
	frappe.confirm(__("Supprimer définitivement {0} ?", [doc.name]), async () => {
		deleting.value = true;
		try {
			await frappe.xcall("frappe.client.delete", { doctype: DOCTYPE, name: doc.name });
			toast(__("Facture Achat supprimée."));
			back_to_list();
		} catch (err) {
			toast(extract_error(err), "red");
		} finally {
			deleting.value = false;
		}
	});
}

// ── right-side Print Designer PDF Preview drawer ────────────────────────────
const preview_open = ref(false);
const preview_loading = ref(false);
const preview_error = ref("");
const preview_pdf_warning = ref("");
const preview_view = ref("pdf"); // "pdf" | "html"
const preview_target_name = ref("");
const preview_template = ref("");
const preview_templates = ref([]);
const preview_engine = ref("");
const preview_filename = ref("facture-achat.pdf");
const preview_html = ref("");
const preview_pdf_url = ref("");
const preview_iframe_ref = ref(null);

function revoke_preview_url() {
	if (preview_pdf_url.value) {
		URL.revokeObjectURL(preview_pdf_url.value);
		preview_pdf_url.value = "";
	}
}

async function refresh_preview(tpl = "") {
	const name = preview_target_name.value;
	if (!name) return;
	preview_loading.value = true;
	preview_error.value = "";
	preview_pdf_warning.value = "";
	try {
		const res = await frappe.xcall(`${FACT_API}.render_facture_achat_pdf`, {
			name,
			template: tpl || preview_template.value || "",
		});
		preview_html.value = res.html || "";
		preview_engine.value = res.engine || "";
		preview_filename.value = res.filename || "facture-achat.pdf";
		preview_templates.value = res.available_templates || [];
		if (res.template_name && !preview_template.value) {
			preview_template.value = res.template_name;
		}
		revoke_preview_url();
		if (res.pdf_base64) {
			const bin = atob(res.pdf_base64);
			const bytes = new Uint8Array(bin.length);
			for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
			const blob = new Blob([bytes], { type: "application/pdf" });
			preview_pdf_url.value = URL.createObjectURL(blob);
			preview_view.value = "pdf";
		} else {
			preview_pdf_warning.value = res.pdf_error || __("Rendu Chromium indisponible — affichage HTML.");
			preview_view.value = "html";
		}
	} catch (err) {
		preview_error.value = extract_error(err);
	} finally {
		preview_loading.value = false;
	}
}

function open_row_preview(row) {
	preview_target_name.value = row.name;
	preview_template.value = "";
	preview_open.value = true;
	refresh_preview();
}

function print_preview_html() {
	preview_iframe_ref.value?.contentWindow?.print?.();
}

function download_preview_pdf() {
	if (!preview_pdf_url.value) return;
	const a = document.createElement("a");
	a.href = preview_pdf_url.value;
	a.download = preview_filename.value;
	document.body.appendChild(a);
	a.click();
	a.remove();
}

// ── JSON & VLM prompt ───────────────────────────────────────────────────────
const json_payload = computed(() => {
	const c = calc.value;
	return {
		doctype: DOCTYPE,
		jurisdiction: "TN",
		currency: "TND",
		decimals: 3,
		classification_rule: CLASSIFICATION_PROFILE.discriminators,
		extracted_document: {
			mvt: doc.mvt || undefined,
			reference_number: doc.reference_number,
			posting_date: doc.posting_date,
			due_date: doc.due_date || undefined,
			doc_subtype: doc.doc_subtype,
			order_ref: doc.order_ref,
			internal_stamp: doc.internal_stamp,
			supplier: {
				erpnext_link: doc.supplier,
				name: doc.supplier_name_ocr,
				matricule_fiscal: doc.supplier_mf,
				ets_secondaire: doc.supplier_ets,
				address: doc.supplier_address,
			},
			client: {
				name: doc.client_name,
				mf_cin: doc.client_mf,
				code: doc.client_code,
				address: doc.client_address,
			},
			payment_mode: doc.payment_mode,
			items: c.computedRows.map((r) => ({
				ref: r.ref,
				designation: r.designation,
				unit: r.unit,
				qty: r.qty,
				pu_brut_ht: round3(r.pu_brut),
				rem_pct: r.rem_pct,
				net_ht: round3(r.rNet),
				dc_pct: r.dc_pct,
				tva_pct: r.tva_pct,
				total_ttc: round3(r.rTtc),
			})),
			totals: {
				total_brut_ht: c.brut,
				total_remise: c.remise,
				total_net_ht: c.netHt,
				droit_consommation: c.dc,
				base_tva: c.tvaBase,
				total_tva: c.tva,
				droit_timbre: c.timbre,
				total_ttc: c.ttc,
			},
		},
		canonical_validator: canonical_validator.value || undefined,
		schema_fields: schema_fields.value.map((s) => ({
			fieldname: s.field,
			fieldtype: s.type,
			required: s.required,
			anchor_hint: s.anchor,
			validation: s.rule,
		})),
	};
});

const json_text = computed(() => JSON.stringify(json_payload.value, null, 2));

const prompt_text = computed(() => {
	const req = schema_fields.value.filter((s) => s.required).map((s) => s.field).join(", ");
	return `You are a Tunisian accounting VLM/OCR extractor for ERPNext.
1. Classify the document as one of: Facture Achat, Facture Vente, RS Achat, Releve Bancaire.
   - Rule for Facture Achat: ${CLASSIFICATION_PROFILE.discriminators}
2. Extract ONLY values visible on the document using 3 decimal precision (TND millimes).
3. Enforce Tunisian fiscal math before returning JSON:
   - net_ht = brut_ht - remise
   - base_tva = net_ht + droit_consommation (DC)
   - tva = base_tva * (tva_rate / 100)
   - total_ttc = base_tva + tva + droit_timbre (default 1.000 TND)
4. Return strict JSON matching these required fields:
   ${req}.`;
});

async function copy_text(text, label) {
	try {
		await navigator.clipboard.writeText(text);
		toast(__("{0} copié.", [label]));
	} catch {
		const ta = document.createElement("textarea");
		ta.value = text;
		ta.style.position = "fixed";
		ta.style.opacity = "0";
		document.body.appendChild(ta);
		ta.select();
		try {
			document.execCommand("copy");
			toast(__("{0} copié.", [label]));
		} finally {
			document.body.removeChild(ta);
		}
	}
}

function export_json() {
	copy_text(json_text.value, "JSON");
	active_tab.value = "json";
}

function verify_math() {
	const c = calc.value;
	toast(
		logic_ok.value
			? __("Calcul fiscal vérifié : {0} TND", [fmtTN(c.ttc)])
			: __("Écart détecté — TTC recalculé : {0} TND", [fmtTN(c.ttc)]),
		logic_ok.value ? "green" : "orange"
	);
}

function save_new_field_rule() {
	const fn = new_field.field.trim().toLowerCase().replace(/\s+/g, "_");
	const lbl = new_field.label.trim();
	if (!fn || !lbl) {
		toast(__("Saisissez le fieldname et le label."), "orange");
		return;
	}
	schema_fields.value.push({
		field: fn,
		label: lbl,
		type: new_field.type,
		required: false,
		group: "doc",
		anchor: new_field.anchor.trim() || "Custom VLM hint",
		rule: new_field.rule.trim() || "User-defined rule",
	});
	new_field.field = "";
	new_field.label = "";
	new_field.anchor = "";
	new_field.rule = "";
	add_field_open.value = false;
	toast(__('Règle ajoutée : "{0}"', [fn]));
}

// ── lifecycle & route watchers ──────────────────────────────────────────────
function sync_route() {
	const r = props.route || [];
	if (!r.length) {
		emit("title", [__(TITLE), context_headline.value].filter(Boolean).join(" · "));
		load_list();
		return;
	}
	const head = r[0];
	if (head === "creation") {
		emit("title", `${__(TITLE)} · ${__("Nouvelle")}`);
		init_record("");
		return;
	}
	if (head === "modify" || head === "inspect") {
		const name = r[1] || "";
		if (!name) {
			page_error.value = __("Numéro de pièce manquant dans l'URL.");
			return;
		}
		emit("title", `${__(TITLE)} · ${name}`);
		init_record(name);
		return;
	}
	frappe.set_route(PAGE, "inspect", head);
}

function on_context_changed() {
	if (mode.value === "list") {
		page.value = 1;
		load_list();
	}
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
	if (window.frappe?.get_route?.()?.[0] !== "facture-achat-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;

	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouvelle Facture"), () => open_new());
		return;
	}

	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => {
		show_viewer.value = !show_viewer.value;
	});
	p.add_inner_button(__("Verify Math"), () => verify_math());
	p.add_inner_button(__("Saisie écriture"), () => open_entry_action(doc.name));
	if (doc.entry && doc.entry_doctype) {
		p.add_inner_button(__("Voir l'écriture"), () => view_entry_action());
	}
	p.add_inner_button(__("Export JSON"), () => export_json());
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
	window.$(document).on("axeane-context-changed.fa-island", on_context_changed);
	window.addEventListener("resize", update_island_height);
	window.$(document).on("page-change.fa-head-sync", () => nextTick(sync_desk_buttons));
	load_validator_schema();
	sync_route();
	nextTick(update_island_height);
	setTimeout(sync_desk_buttons, 60);
});

onBeforeUnmount(() => {
	clearTimeout(supplier_timer);
	window.$(document).off("axeane-context-changed.fa-island");
	clear_desk_buttons();
	window.removeEventListener("resize", update_island_height);
	window.$(document).off("page-change.fa-head-sync");
	revoke_preview_url();
});

function status_theme(st) {
	if (st === "Processed" || st === "Comptabilisee" || st === "Termine") return "green";
	if (st === "Rejected" || st === "Echec") return "red";
	if (st === "Brouillon" || st === "En cours") return "orange";
	return "gray";
}
</script>

<template>
	<div
		ref="island_ref"
		:class="{ 'is-dark': is_dark }" class="fa-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden"
		:style="island_height ? { height: island_height } : undefined"
	>
		<!-- Captured render error -->
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">
			{{ render_error }}
		</div>

		<!-- Missing Entreprise / Exercice context banner -->
		<div
			v-if="!has_context"
			class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm flex items-center justify-between gap-3"
		>
			<div>
				<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
				<div class="text-xs text-amber-800 mt-0.5">
					{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}
				</div>
			</div>
		</div>

		<!-- ═══ LIST MODE ═══ -->
		<template v-else-if="mode === 'list'">
			<!-- Filters bar -->
			<div class="bg-white border-b border-gray-200 px-4 py-2.5 flex items-center gap-2 flex-wrap shrink-0 text-xs">
				<input
					v-model="list_search"
					type="text"
					class="fa-input !w-60 !py-1.5"
					:placeholder="__('Rechercher MVT, réf, fournisseur, fichier...')"
					@keyup.enter="page = 1; load_list()"
				/>
				<select v-model="list_status" class="fa-input !w-36 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Statut: Tous") }}</option>
					<option value="Pending">Pending</option>
					<option value="Processed">Processed</option>
					<option value="Rejected">Rejected</option>
				</select>
				<select v-model="list_ocr" class="fa-input !w-36 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("S. OCR: Tous") }}</option>
					<option value="Non traite">Non traite</option>
					<option value="En cours">En cours</option>
					<option value="Termine">Termine</option>
					<option value="Echec">Echec</option>
				</select>
				<select v-model="list_entry_status" class="fa-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("S. Écrit.: Tous") }}</option>
					<option value="Non saisie">Non saisie</option>
					<option value="Brouillon">Brouillon</option>
					<option value="Comptabilisee">Comptabilisee</option>
				</select>
				<input v-model="date_from" type="date" class="fa-input !w-36 !py-1.5" @change="page = 1; load_list()" />
				<span class="text-gray-400">→</span>
				<input v-model="date_to" type="date" class="fa-input !w-36 !py-1.5" @change="page = 1; load_list()" />
				<Button variant="subtle" :label="__('Filtrer')" @click="page = 1; load_list()" />
			<Button
				v-if="selected_names.length"
				variant="solid"
				:loading="creating_releve"
				:label="__('Créer Relevé Achat ({0})', [selected_names.length])"
				@click="create_releve_achat"
			/>
			<Button
				v-if="selected_names.length"
				variant="outline"
				:label="__('AI & OCR ({0})', [selected_names.length])"
				@click="open_ai_ocr_selected"
			/>
			</div>

			<!-- Table -->
			<div class="flex-1 min-h-0 overflow-auto p-4">
				<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
					<table class="w-full text-left border-collapse text-xs">
						<thead>
							<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
								<th class="py-2.5 px-3 w-9" @click.stop>
								<input type="checkbox" :checked="all_selected" @change="toggle_all" />
							</th>
							<th class="py-2.5 px-3">{{ __("MVT") }}</th>
								<th class="py-2.5 px-3">{{ __("Date pièce") }}</th>
								<th class="py-2.5 px-3">{{ __("Réf. Facture") }}</th>
								<th class="py-2.5 px-3">{{ __("Fournisseur") }}</th>
								<th class="py-2.5 px-3">{{ __("Nom fichier") }}</th>
								<th class="py-2.5 px-3 text-right">{{ __("Total TTC") }}</th>
								<th class="py-2.5 px-3">{{ __("Statut") }}</th>
								<th class="py-2.5 px-3">{{ __("S. OCR") }}</th>
								<th class="py-2.5 px-3">{{ __("S. Écrit.") }}</th>
								<th class="py-2.5 px-3 text-right">{{ __("Actions") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-gray-100">
							<tr v-if="list_loading">
								<td colspan="11" class="py-10 text-center text-gray-400">{{ __("Chargement...") }}</td>
							</tr>
							<tr v-else-if="!rows.length">
								<td colspan="11" class="py-12 text-center text-gray-400">
									{{ __("Aucune Facture Achat pour ce contexte.") }}
								</td>
							</tr>
							<tr
								v-for="row in rows"
								:key="row.name"
								class="hover:bg-blue-50/40 cursor-pointer transition"
								@click="open_row(row)"
							>
								<td class="py-2.5 px-3 w-9" @click.stop>
								<input type="checkbox" :checked="selected_names.includes(row.name)" @change="toggle_row(row.name)" />
							</td>
							<td class="py-2.5 px-3 font-mono font-semibold text-blue-700">{{ row.mvt || row.name }}</td>
								<td class="py-2.5 px-3 text-gray-700">{{ row.posting_date }}</td>
								<td class="py-2.5 px-3 font-mono text-gray-800">{{ row.reference_number || "—" }}</td>
								<td class="py-2.5 px-3 text-gray-800 font-medium">{{ row.supplier || "—" }}</td>
								<td class="py-2.5 px-3 text-gray-500 max-w-[180px] truncate" :title="row.file_name">{{ row.file_name || "—" }}</td>
								<td class="py-2.5 px-3 text-right font-mono font-semibold text-gray-900">{{ fmtTN(row.total_ttc) }}</td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.status)" :label="row.status || 'Pending'" /></td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.ocr_status)" :label="row.ocr_status || 'Non traite'" /></td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.entry_status)" :label="row.entry_status || 'Non saisie'" /></td>
								<td class="py-2.5 px-3 text-right whitespace-nowrap" @click.stop>
									<button
										type="button"
										class="px-2 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-[11px] font-medium text-gray-700 mr-1"
										@click="open_row(row)"
									>{{ __("Ouvrir") }}</button>
									<button
										type="button"
										class="px-2 py-1 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[11px] font-medium text-blue-700"
										@click="open_entry_action(row.name)"
									>{{ __("Saisie écriture") }}</button>
									<button
										type="button"
										class="ml-1 px-2 py-1 rounded border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-[11px] font-medium text-emerald-700"
										@click="open_row_preview(row)"
									>{{ __("Preview") }}</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<!-- Pagination -->
				<div v-if="total_pages > 1" class="mt-3 flex items-center justify-between text-xs text-gray-600">
					<span>{{ __("Page {0} / {1}", [page, total_pages]) }}</span>
					<div class="flex gap-1.5">
						<Button variant="subtle" :disabled="page <= 1" :label="__('Précédent')" @click="page--; load_list()" />
						<Button variant="subtle" :disabled="page >= total_pages" :label="__('Suivant')" @click="page++; load_list()" />
					</div>
				</div>
			</div>
		</template>

		<!-- ═══ STUDIO EDITOR MODE (creation / modify / inspect) ═══ -->
		<template v-else>
			<!-- Error banner -->
			<div v-if="page_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
				{{ page_error }}
			</div>

			<div v-else-if="doc_loading" class="flex-1 flex items-center justify-center text-sm text-gray-500">
				{{ __("Chargement de la Facture Achat...") }}
			</div>

			<!-- Main Two-Side Split Workspace -->
			<main v-else class="flex-1 min-h-0 grid grid-cols-1 overflow-hidden" :class="show_viewer ? 'lg:grid-cols-12' : 'lg:grid-cols-1'">
				<!-- LEFT: PDF Preview & Interactive OCR Bounding Boxes -->
				<section v-if="show_viewer" class="lg:col-span-5 min-h-[380px] lg:min-h-0 overflow-hidden flex flex-col">
					<FacturePdfViewer
						ref="viewer_ref"
						:file-url="doc.attachment"
						:docname="doc.name"
						:boxes="ocr_boxes"
						:active-field="active_field"
						:active-hint="active_hint"
						:readonly="is_readonly"
						:uploading="uploading"
						@select-field="(f) => select_field(f, true)"
						@upload-file="handle_file_upload"
					/>
				</section>

				<!-- RIGHT: ERPNext Fields, Structure & VLM Rules, JSON & Prompt -->
				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<!-- Tabs -->
					<div class="bg-white border-b border-gray-200 px-3 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'"
								@click="active_tab = 'form'"
							>
								{{ __("Facture Fields") }}
							</button>
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'"
								@click="active_tab = 'schema'"
							>
								{{ __("Structure & VLM Rules") }}
							</button>
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'"
								@click="active_tab = 'json'"
							>
								{{ __("JSON & Prompt") }}
							</button>
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'"
								@click="active_tab = 'od'"
							>
								{{ __("Écriture & Lettrage") }}
							</button>
						</div>
						<div class="flex items-center gap-1.5 text-[10.5px] shrink-0">
							<span class="hidden sm:inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full border font-medium" :class="doc.ocr_status === 'Termine' ? 'text-emerald-700 bg-emerald-50 border-emerald-200' : 'text-gray-600 bg-gray-50 border-gray-200'">
								OCR: {{ doc.ocr_status || "Non traite" }}
							</span>
							<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full border font-medium" :class="logic_ok ? 'text-emerald-700 bg-emerald-50 border-emerald-200' : 'text-amber-700 bg-amber-50 border-amber-200'">
								{{ logic_ok ? "✓ Logic OK" : "⚠ Recalculated" }}
							</span>
							<span v-if="doc.mvt" class="font-mono text-gray-400 hidden md:inline">{{ doc.mvt }}</span>
						</div>
					</div>

					<!-- Scrollable Right Content -->
					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-5 space-y-4">
						<!-- ── TAB 1: FORM FIELDS ── -->
						<div v-show="active_tab === 'form'" class="space-y-4">
							<!-- Document Control -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between">
									<div class="flex items-center gap-2">
										<span class="w-2 h-2 rounded-full bg-blue-600"></span>
										<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">ERPNext Document Control</h2>
									</div>
									<span class="text-[10.5px] font-mono text-gray-400">Journal: {{ doc.journal || "AC" }}</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
									<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'reference_number' }" data-field="reference_number" @click="select_field('reference_number')">
										<label class="fa-label"><span>Reference Number</span><span class="fa-chip-blue">bbox</span></label>
										<input v-model="doc.reference_number" :disabled="is_readonly" class="fa-input font-mono font-medium" type="text" placeholder="FT+24/04505" />
									</div>
									<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'posting_date' }" data-field="posting_date" @click="select_field('posting_date')">
										<label class="fa-label"><span>Date Facture <span class="text-red-500">*</span></span><span class="fa-chip-blue">stamp</span></label>
										<input v-model="doc.posting_date" :disabled="is_readonly" class="fa-input" type="date" />
									</div>
									<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" data-field="status">
										<label class="fa-label"><span>Statut</span></label>
										<select v-model="doc.status" :disabled="is_readonly" class="fa-input">
											<option value="Pending">Pending</option>
											<option value="Processed">Processed</option>
											<option value="Rejected">Rejected</option>
										</select>
									</div>
									<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'doc_subtype' }" data-field="doc_subtype" @click="select_field('doc_subtype')">
										<label class="fa-label"><span>Sous-type Document</span><span class="fa-chip-blue">VLM</span></label>
										<input v-model="doc.doc_subtype" :disabled="is_readonly" class="fa-input" type="text" placeholder="Bon de Livraison / Facture" />
									</div>
									<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'order_ref' }" data-field="order_ref" @click="select_field('order_ref')">
										<label class="fa-label"><span>Réf. Commande</span><span class="fa-chip-blue">bbox</span></label>
										<input v-model="doc.order_ref" :disabled="is_readonly" class="fa-input font-mono" type="text" />
									</div>
									<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'internal_stamp' }" data-field="internal_stamp" @click="select_field('internal_stamp')">
										<label class="fa-label"><span>N° Chronologique</span><span class="fa-chip-blue">bbox</span></label>
										<input v-model="doc.internal_stamp" :disabled="is_readonly" class="fa-input font-mono" type="text" />
									</div>
								</div>
							</div>

							<!-- Supplier & Client -->
							<div class="grid grid-cols-1 xl:grid-cols-2 gap-4">
								<!-- Fournisseur -->
								<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-visible">
									<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 rounded-t-xl flex items-center justify-between">
										<div class="flex items-center gap-2">
											<span class="w-2 h-2 rounded-full bg-violet-600"></span>
											<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Fournisseur (Émetteur)</h2>
										</div>
										<span class="text-[10px] font-medium text-violet-700 bg-violet-50 border border-violet-200 px-1.5 py-0.5 rounded">Top-Left</span>
									</div>
									<div class="p-4 space-y-3">
										<div class="fa-field-card relative rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'supplier_name_ocr' }" data-field="supplier_name_ocr" @click="select_field('supplier_name_ocr')">
											<label class="fa-label"><span>Fournisseur (ERPNext Link) <span class="text-red-500">*</span></span></label>
											<input
												v-model="supplier_query"
												:disabled="is_readonly"
												type="text"
												class="fa-input font-medium"
												:placeholder="__('Rechercher un fournisseur...')"
												@focus="on_supplier_focus"
												@input="on_supplier_input"
												@blur="on_supplier_blur"
											/>
											<div
												v-if="supplier_dropdown_open && supplier_options.length"
												class="absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto"
											>
												<button
													v-for="opt in supplier_options"
													:key="opt.name"
													type="button"
													class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex items-center justify-between gap-2"
													@mousedown.prevent="pick_supplier(opt)"
												>
													<span class="font-medium text-gray-900 truncate">{{ opt.supplier_name || opt.name }}</span>
													<span class="font-mono text-[10px] text-gray-400 shrink-0">{{ opt.name }}</span>
												</button>
											</div>
										</div>
										<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1">
											<label class="fa-label"><span>Raison Sociale (OCR)</span></label>
											<input v-model="doc.supplier_name_ocr" :disabled="is_readonly" class="fa-input text-xs" type="text" />
										</div>
										<div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
											<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'supplier_mf' }" data-field="supplier_mf" @click="select_field('supplier_mf')">
												<label class="fa-label"><span>Matricule Fiscal</span></label>
												<input v-model="doc.supplier_mf" :disabled="is_readonly" class="fa-input font-mono text-xs" type="text" placeholder="004310 E/A/M/000" />
											</div>
											<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'supplier_ets' }" data-field="supplier_ets" @click="select_field('supplier_ets')">
												<label class="fa-label"><span>Éts. Secondaire</span></label>
												<input v-model="doc.supplier_ets" :disabled="is_readonly" class="fa-input font-mono text-xs" type="text" />
											</div>
										</div>
										<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'supplier_address' }" data-field="supplier_address" @click="select_field('supplier_address')">
											<label class="fa-label"><span>Adresse Siège / Magasin</span></label>
											<input v-model="doc.supplier_address" :disabled="is_readonly" class="fa-input text-xs" type="text" />
										</div>
									</div>
								</div>

								<!-- Client -->
								<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
									<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between">
										<div class="flex items-center gap-2">
											<span class="w-2 h-2 rounded-full bg-cyan-600"></span>
											<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Client (Adressé à)</h2>
										</div>
										<span class="text-[10px] font-medium text-cyan-700 bg-cyan-50 border border-cyan-200 px-1.5 py-0.5 rounded">Top-Right</span>
									</div>
									<div class="p-4 space-y-3">
										<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'client_name' }" data-field="client_name" @click="select_field('client_name')">
											<label class="fa-label"><span>Nom / Raison Sociale</span></label>
											<input v-model="doc.client_name" :disabled="is_readonly" class="fa-input font-medium" type="text" />
										</div>
										<div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
											<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'client_mf' }" data-field="client_mf" @click="select_field('client_mf')">
												<label class="fa-label"><span>MF / CIN</span></label>
												<input v-model="doc.client_mf" :disabled="is_readonly" class="fa-input font-mono text-xs" type="text" />
											</div>
											<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'client_code' }" data-field="client_code" @click="select_field('client_code')">
												<label class="fa-label"><span>N° Client</span></label>
												<input v-model="doc.client_code" :disabled="is_readonly" class="fa-input font-mono text-xs" type="text" />
											</div>
										</div>
										<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'client_address' }" data-field="client_address" @click="select_field('client_address')">
											<label class="fa-label"><span>Adresse Livraison</span></label>
											<input v-model="doc.client_address" :disabled="is_readonly" class="fa-input text-xs" type="text" />
										</div>
									</div>
								</div>
							</div>

							<!-- Line Items Table -->
							<div
								class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden fa-field-card"
								:class="{ 'is-active': active_field === 'items_table' }"
								data-field="items_table"
								@click="select_field('items_table')"
							>
								<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between gap-2">
									<div class="flex items-center gap-2">
										<span class="w-2 h-2 rounded-full bg-amber-600"></span>
										<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Lignes Articles (Child Table)</h2>
										<span class="text-[10px] font-mono bg-amber-50 text-amber-700 border border-amber-200 px-1.5 py-0.5 rounded">
											{{ doc.items.length }} {{ __("ligne(s)") }}
										</span>
									</div>
									<button
										v-if="!is_readonly"
										type="button"
										class="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-1 rounded bg-white border border-gray-200 hover:bg-gray-50 text-gray-700"
										@click.stop="add_item_row"
									>+ Add Row</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[680px]">
										<thead>
											<tr class="bg-gray-50 text-[10.5px] uppercase tracking-wider text-gray-500 border-b border-gray-200">
												<th class="py-2 px-3">Réf.</th>
												<th class="py-2 px-2">Désignation</th>
												<th class="py-2 px-2 text-center w-12">Un.</th>
												<th class="py-2 px-2 text-right w-16">Qté</th>
												<th class="py-2 px-2 text-right w-24">PU Brut HT</th>
												<th class="py-2 px-2 text-right w-16">Rem%</th>
												<th class="py-2 px-2 text-right w-24">Net HT</th>
												<th class="py-2 px-2 text-right w-14">DC%</th>
												<th class="py-2 px-2 text-right w-14">TVA%</th>
												<th class="py-2 px-2 text-right w-24">Total TTC</th>
												<th v-if="!is_readonly" class="py-2 px-2 w-8"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!doc.items.length">
												<td :colspan="is_readonly ? 10 : 11" class="py-6 text-center text-gray-400 text-xs">
													{{ __("Aucune ligne article. Cliquez sur « + Add Row » ou saisissez les totaux manuellement.") }}
												</td>
											</tr>
											<tr v-for="(r, idx) in doc.items" :key="r.name || idx" class="hover:bg-blue-50/30">
												<td class="py-1.5 px-3"><input v-model="r.ref" :disabled="is_readonly" class="fa-cell-inp font-mono" /></td>
												<td class="py-1.5 px-2"><input v-model="r.designation" :disabled="is_readonly" class="fa-cell-inp" /></td>
												<td class="py-1.5 px-2"><input v-model="r.unit" :disabled="is_readonly" class="fa-cell-inp text-center bg-gray-100" /></td>
												<td class="py-1.5 px-2"><input v-model.number="r.qty" :disabled="is_readonly" type="number" step="0.01" class="fa-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-1.5 px-2"><input v-model.number="r.pu_brut" :disabled="is_readonly" type="number" step="0.001" class="fa-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-1.5 px-2"><input v-model.number="r.rem_pct" :disabled="is_readonly" type="number" step="0.1" class="fa-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-1.5 px-2 text-right font-mono text-[11px] font-medium text-gray-800">{{ fmtTN(calc.computedRows[idx]?.rNet || 0) }}</td>
												<td class="py-1.5 px-2"><input v-model.number="r.dc_pct" :disabled="is_readonly" type="number" step="0.1" class="fa-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-1.5 px-2"><input v-model.number="r.tva_pct" :disabled="is_readonly" type="number" step="1" class="fa-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-1.5 px-2 text-right font-mono text-[11px] font-semibold text-gray-900">{{ fmtTN(calc.computedRows[idx]?.rTtc || 0) }}</td>
												<td v-if="!is_readonly" class="py-1.5 px-2 text-center">
													<button type="button" class="text-gray-300 hover:text-red-500" @click.stop="remove_item_row(idx)">✕</button>
												</td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>

							<!-- Payment, TVA & Totals -->
							<div class="grid grid-cols-1 xl:grid-cols-12 gap-4">
								<!-- Payment & TVA -->
								<div class="xl:col-span-6">
									<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden h-full">
										<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 flex items-center gap-2">
											<span class="w-2 h-2 rounded-full bg-emerald-600"></span>
											<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Règlement & Ventilation TVA</h2>
										</div>
										<div class="p-4 space-y-3">
											<div class="grid grid-cols-2 gap-3">
												<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'payment_mode' }" data-field="payment_mode" @click="select_field('payment_mode')">
													<label class="fa-label"><span>Mode de règlement</span></label>
													<select v-model="doc.payment_mode" :disabled="is_readonly" class="fa-input font-medium">
														<option value="">—</option>
														<option value="CHEQUE">CHEQUE</option>
														<option value="ESPECE">ESPECE</option>
														<option value="VIREMENT">VIREMENT</option>
														<option value="TRAITE">TRAITE</option>
													</select>
												</div>
												<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" data-field="truck_code">
													<label class="fa-label"><span>Camion / Livraison</span></label>
													<input v-model="doc.truck_code" :disabled="is_readonly" class="fa-input font-mono" type="text" />
												</div>
											</div>

											<div class="fa-field-card rounded-lg border border-gray-200 bg-gray-50/70 p-2.5" :class="{ 'is-active': active_field === 'tva_table' }" data-field="tva_table" @click="select_field('tva_table')">
												<div class="text-[10.5px] font-semibold text-gray-500 uppercase tracking-wide mb-2">Tableau TVA (Extrait)</div>
												<div v-if="!calc.tvaRows.length" class="text-[11px] text-gray-400">{{ __("Aucune ventilation TVA.") }}</div>
												<div v-for="t in calc.tvaRows" :key="t.rate" class="grid grid-cols-3 gap-2 text-xs font-mono mb-1.5 last:mb-0">
													<div class="bg-white border border-gray-200 rounded px-2 py-1.5">
														<div class="text-[9.5px] text-gray-400 font-sans">Taux</div>
														<div class="font-semibold text-gray-800">{{ t.rate }}%</div>
													</div>
													<div class="bg-white border border-gray-200 rounded px-2 py-1.5">
														<div class="text-[9.5px] text-gray-400 font-sans">Base (Net+DC)</div>
														<div class="font-semibold text-gray-800">{{ fmtTN(t.base_amount) }}</div>
													</div>
													<div class="bg-white border border-gray-200 rounded px-2 py-1.5">
														<div class="text-[9.5px] text-gray-400 font-sans">Montant TVA</div>
														<div class="font-semibold text-emerald-700">{{ fmtTN(t.tax_amount) }}</div>
													</div>
												</div>
											</div>

											<div class="fa-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'amount_words' }" data-field="amount_words" @click="select_field('amount_words')">
												<label class="fa-label"><span>Arrêtée la présente facture à</span></label>
												<textarea v-model="doc.amount_words" :disabled="is_readonly" rows="2" class="fa-input text-xs leading-relaxed"></textarea>
											</div>
										</div>
									</div>
								</div>

								<!-- Totals & Fiscal Validation -->
								<div class="xl:col-span-6">
									<div
										class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden h-full fa-field-card"
										:class="{ 'is-active': active_field === 'totals_box' }"
										data-field="totals_box"
										@click="select_field('totals_box')"
									>
										<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between">
											<div class="flex items-center gap-2">
												<span class="w-2 h-2 rounded-full bg-red-600"></span>
												<h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Totaux & Logique Fiscale (TN)</h2>
											</div>
											<span
												class="text-[10px] font-medium px-1.5 py-0.5 rounded border"
												:class="logic_ok ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-700 border-amber-200'"
											>{{ logic_ok ? "Exact Match" : "Modified" }}</span>
										</div>
										<div class="p-4 space-y-2 text-xs">
											<div class="flex justify-between items-center py-1 border-b border-gray-100">
												<span class="text-gray-600">TOTAL BRUT HT</span>
												<span v-if="calc.source === 'items' || is_readonly" class="font-mono font-medium text-gray-900">{{ fmtTN(calc.brut) }}</span>
												<input v-else v-model.number="doc.total_brut_ht" type="number" step="0.001" class="fa-tot-inp" />
											</div>
											<div class="flex justify-between items-center py-1 border-b border-gray-100">
												<span class="text-gray-600">TOTAL REMISE</span>
												<span v-if="calc.source === 'items' || is_readonly" class="font-mono font-medium text-gray-900">{{ fmtTN(calc.remise) }}</span>
												<input v-else v-model.number="doc.total_remise" type="number" step="0.001" class="fa-tot-inp" />
											</div>
											<div class="flex justify-between items-center py-1 border-b border-gray-100">
												<span class="text-gray-700 font-medium">NET HT</span>
												<span v-if="calc.source === 'items' || is_readonly" class="font-mono font-semibold text-gray-900">{{ fmtTN(calc.netHt) }}</span>
												<input v-else v-model.number="doc.total_net_ht" type="number" step="0.001" class="fa-tot-inp" />
											</div>
											<div class="flex justify-between items-center py-1 border-b border-gray-100">
												<span class="text-gray-600">DROIT DE CONSOMMATION (DC)</span>
												<span v-if="calc.source === 'items' || is_readonly" class="font-mono font-medium text-amber-700">{{ fmtTN(calc.dc) }}</span>
												<input v-else v-model.number="doc.total_dc" type="number" step="0.001" class="fa-tot-inp text-amber-700" />
											</div>
											<div class="flex justify-between items-center py-1 border-b border-gray-100">
												<span class="text-gray-600">TVA (sur Net HT + DC)</span>
												<span v-if="calc.source === 'items' || is_readonly" class="font-mono font-medium text-emerald-700">{{ fmtTN(calc.tva) }}</span>
												<input v-else v-model.number="doc.total_tva" type="number" step="0.001" class="fa-tot-inp text-emerald-700" />
											</div>
											<div class="flex justify-between items-center py-1 border-b border-gray-200">
												<span class="text-gray-600">DROIT DE TIMBRE (Loi 93-53)</span>
												<input v-model.number="doc.timbre_fiscal" :disabled="is_readonly" type="number" step="0.001" class="fa-tot-inp" />
											</div>
											<div class="flex justify-between items-center pt-2">
												<span class="text-sm font-bold text-gray-900">TOTAL TTC (TND)</span>
												<span class="font-mono text-base font-bold text-[#2490ef]">{{ fmtTN(calc.ttc) }}</span>
											</div>

											<div class="mt-3 pt-3 border-t border-gray-100 space-y-1.5">
												<div
													v-for="rule in validation_checks"
													:key="rule.label"
													class="flex items-center justify-between text-[11px] px-2 py-1 rounded"
													:class="rule.ok ? 'bg-emerald-50 text-emerald-800' : 'bg-amber-50 text-amber-800'"
												>
													<span class="font-medium">{{ rule.ok ? "✓" : "⚠" }} {{ rule.label }}</span>
													<span class="font-mono text-[10.5px]">{{ rule.detail }}</span>
												</div>
											</div>
										</div>
									</div>
								</div>
							</div>

							<!-- Audit Footer -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4 grid grid-cols-1 sm:grid-cols-3 gap-3">
								<div>
									<label class="fa-label"><span>S. OCR</span></label>
									<div class="fa-input bg-gray-50 text-xs text-gray-700">
										{{ doc.ocr_status || "Non traite" }}
										<span v-if="doc.ocr_confidence" class="font-mono text-gray-400"> ({{ doc.ocr_confidence }}%)</span>
									</div>
								</div>
								<div>
									<label class="fa-label"><span>S. Écrit.</span></label>
									<div class="fa-input bg-gray-50 text-xs text-gray-700">{{ doc.entry_status || "Non saisie" }}</div>
								</div>
								<div>
									<label class="fa-label"><span>Description / Notes OCR</span></label>
									<input v-model="doc.description" :disabled="is_readonly" class="fa-input text-xs" type="text" />
								</div>
							</div>
						</div>

						<!-- ── TAB 2: STRUCTURE & VLM RULES ── -->
						<div v-show="active_tab === 'schema'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-3 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between flex-wrap gap-2">
									<div>
										<h2 class="text-sm font-semibold text-gray-900">How VLM / OCR Identifies Facture Achat</h2>
										<p class="text-[11.5px] text-gray-500">Rules distinguishing Facture Achat from other ERPNext Facturation doctypes.</p>
									</div>
									<span class="text-[10.5px] font-mono bg-blue-50 text-blue-700 border border-blue-200 px-2 py-0.5 rounded-full">Classification Engine</span>
								</div>
								<div class="p-4 grid grid-cols-1 md:grid-cols-2 gap-3">
									<div class="p-3 rounded-lg bg-emerald-50/70 border border-emerald-200">
										<div class="text-[11px] font-semibold uppercase tracking-wide text-emerald-800 mb-1.5">Positive Signals (Must Match)</div>
										<ul class="text-xs text-emerald-950 space-y-1 list-disc pl-4">
											<li v-for="x in CLASSIFICATION_PROFILE.mustHave" :key="x">{{ x }}</li>
										</ul>
									</div>
									<div class="p-3 rounded-lg bg-amber-50/70 border border-amber-200">
										<div class="text-[11px] font-semibold uppercase tracking-wide text-amber-800 mb-1.5">Anti-Confusion Rules</div>
										<ul class="text-xs text-amber-950 space-y-1 list-disc pl-4">
											<li v-for="x in CLASSIFICATION_PROFILE.neverConfuseWith" :key="x">{{ x }}</li>
										</ul>
										<p class="mt-2 pt-2 border-t border-amber-200/80 text-[11px] text-amber-900 font-medium">
											{{ CLASSIFICATION_PROFILE.discriminators }}
										</p>
									</div>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-3 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between flex-wrap gap-2">
									<div>
										<h2 class="text-sm font-semibold text-gray-900">Field Structure & Extraction Logic</h2>
										<p class="text-[11.5px] text-gray-500">Click a row to highlight its anchor zone on the PDF preview.</p>
									</div>
									<button
										type="button"
										class="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1.5 rounded-md bg-[#2490ef] hover:bg-blue-600 text-white"
										@click="add_field_open = !add_field_open"
									>+ Add Field Rule</button>
								</div>

								<div v-if="add_field_open" class="p-4 bg-blue-50/60 border-b border-blue-100 grid grid-cols-1 sm:grid-cols-5 gap-2">
									<input v-model="new_field.field" class="fa-input bg-white border-gray-300 font-mono text-xs" placeholder="fieldname" />
									<input v-model="new_field.label" class="fa-input bg-white border-gray-300 text-xs" placeholder="Label" />
									<select v-model="new_field.type" class="fa-input bg-white border-gray-300 text-xs">
										<option value="Data">Data</option>
										<option value="Date">Date</option>
										<option value="Float">Float</option>
										<option value="Percent">Percent</option>
										<option value="Table">Table</option>
										<option value="Select">Select</option>
									</select>
									<input v-model="new_field.anchor" class="fa-input bg-white border-gray-300 text-xs" placeholder="VLM Anchor / Hint" />
									<button type="button" class="bg-gray-900 hover:bg-gray-800 text-white text-xs font-medium rounded-md px-3 py-1.5" @click="save_new_field_rule">Save Rule</button>
								</div>

								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[640px]">
										<thead>
											<tr class="bg-gray-50 text-[10.5px] uppercase tracking-wider text-gray-500 border-b border-gray-200">
												<th class="py-2 px-3">Fieldname</th>
												<th class="py-2 px-2">Label</th>
												<th class="py-2 px-2">Type</th>
												<th class="py-2 px-2 text-center">Req.</th>
												<th class="py-2 px-2">VLM / OCR Anchor Hint</th>
												<th class="py-2 px-3">Validation / Logic Rule</th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr
												v-for="s in schema_fields"
												:key="s.field"
												class="cursor-pointer hover:bg-gray-50 transition"
												:class="{ 'bg-blue-50': active_field === s.field }"
												@click="on_schema_row_click(s.field)"
											>
												<td class="py-2 px-3 font-mono font-medium text-blue-700">{{ s.field }}</td>
												<td class="py-2 px-2 font-medium text-gray-800">{{ s.label }}</td>
												<td class="py-2 px-2"><span class="text-[10px] font-mono bg-gray-100 text-gray-700 px-1.5 py-0.5 rounded">{{ s.type }}</span></td>
												<td class="py-2 px-2 text-center">
													<span :class="s.required ? 'text-red-600 font-bold' : 'text-gray-300'">{{ s.required ? "●" : "○" }}</span>
												</td>
												<td class="py-2 px-2 text-gray-600">{{ s.anchor }}</td>
												<td class="py-2 px-3 font-mono text-[10.5px] text-emerald-700">{{ s.rule }}</td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4">
								<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700 mb-3">Tunisian Fiscal Validation Pipeline (Post-OCR)</h3>
								<div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs font-mono">
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">01.</span> net_ht_row = qty * pu_brut * (1 - rem/100)</div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">02.</span> dc_amount = net_ht * (dc_rate / 100)</div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">03.</span> tva_base = net_ht + dc_amount <span class="text-emerald-600">// TN Rule</span></div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">04.</span> total_ttc = tva_base + tva_amt + timbre_fiscal</div>
								</div>
							</div>
						</div>

						<!-- ── TAB 3: JSON & PROMPT ── -->
						<div v-show="active_tab === 'json'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-900 text-gray-100 flex items-center justify-between gap-2">
									<div class="flex items-center gap-2 text-xs font-mono">
										<span class="w-2 h-2 rounded-full bg-emerald-400"></span>
										<span>facture_achat_schema.json</span>
									</div>
									<button
										type="button"
										class="text-[11px] font-medium px-2.5 py-1 rounded bg-white/10 hover:bg-white/20 text-white"
										@click="copy_text(json_text, 'JSON')"
									>Copy JSON</button>
								</div>
								<pre class="p-4 bg-[#0f172a] text-slate-200 text-[11.5px] font-mono overflow-x-auto max-h-[380px] leading-relaxed m-0">{{ json_text }}</pre>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between gap-2">
									<span class="text-xs font-semibold text-gray-800">Ready-to-Use VLM / OCR Extraction Prompt</span>
									<button
										type="button"
										class="text-[11px] font-medium px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-gray-700"
										@click="copy_text(prompt_text, 'Prompt')"
									>Copy Prompt</button>
								</div>
								<pre class="p-4 bg-gray-50/60 text-gray-700 text-[11.5px] font-mono whitespace-pre-wrap leading-relaxed m-0">{{ prompt_text }}</pre>
							</div>
						</div>

						<!-- TAB 4: ÉCRITURE & LETTRAGE -->
						<div v-show="active_tab === 'od'">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="AC"
								tiers-title="Fournisseurs (401*)"
								:preview-lines="fa_preview_lines"
								:prechecks="fa_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '')"
								@open-entry="open_entry_action"
								@view-entry="view_entry_action"
							/>
						</div>
					</div>
				</section>
			</main>
		</template>

		<!-- ═══ RIGHT-SIDE PDF ENGINE PREVIEW PANE (Print Designer) ═══ -->
		<div v-if="preview_open" class="fixed inset-0 z-[1050] flex justify-end">
			<div class="fixed inset-0 bg-slate-900/35 backdrop-blur-[1px]" @click="preview_open = false"></div>
			<aside class="relative z-10 w-full max-w-[760px] h-full bg-white shadow-2xl border-l border-gray-300 flex flex-col">
				<div class="px-4 py-3 bg-white border-b border-gray-200 flex items-center justify-between gap-2 shrink-0">
					<div class="min-w-0">
						<div class="text-sm font-semibold text-gray-900 truncate">{{ __("Aperçu PDF — Print Designer") }}</div>
						<div class="text-[11px] text-gray-500 truncate">{{ preview_engine || preview_filename }}</div>
					</div>
					<div class="flex items-center gap-1.5 shrink-0">
						<select
							v-if="preview_templates.length"
							v-model="preview_template"
							class="text-xs bg-gray-100 border border-gray-200 rounded-md px-2 py-1 max-w-[180px]"
							@change="refresh_preview(preview_template)"
						>
							<option v-for="t in preview_templates" :key="t.name" :value="t.name">{{ t.label }}</option>
						</select>
						<button
							type="button"
							class="text-[11px] font-medium px-2 py-1 rounded border transition"
							:class="preview_view === 'pdf' ? 'bg-gray-900 text-white border-gray-900' : 'bg-white text-gray-700 border-gray-200'"
							@click="preview_view = 'pdf'"
						>PDF</button>
						<button
							type="button"
							class="text-[11px] font-medium px-2 py-1 rounded border transition"
							:class="preview_view === 'html' ? 'bg-gray-900 text-white border-gray-900' : 'bg-white text-gray-700 border-gray-200'"
							@click="preview_view = 'html'"
						>HTML</button>
						<button
							type="button"
							class="text-xs font-medium px-2 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-gray-700"
							:disabled="preview_loading"
							@click="refresh_preview()"
						>{{ __("Actualiser") }}</button>
						<button
							v-if="preview_pdf_url"
							type="button"
							class="text-xs font-medium px-2.5 py-1 rounded bg-[#2490ef] hover:bg-blue-600 text-white"
							@click="download_preview_pdf"
						>{{ __("Télécharger") }}</button>
						<button
							v-else-if="preview_html"
							type="button"
							class="text-xs font-medium px-2.5 py-1 rounded bg-[#2490ef] hover:bg-blue-600 text-white"
							@click="print_preview_html"
						>{{ __("Imprimer / PDF") }}</button>
						<button
							type="button"
							class="p-1.5 rounded hover:bg-gray-100 text-gray-500 text-sm leading-none"
							:title="__('Fermer')"
							@click="preview_open = false"
						>✕</button>
					</div>
				</div>

				<div class="flex-1 min-h-0 bg-[#e5e7eb] p-3 flex flex-col gap-2">
					<div v-if="preview_pdf_warning && !preview_loading && !preview_error" class="px-3 py-1.5 rounded-md bg-amber-50 border border-amber-200 text-[11px] text-amber-800 shrink-0">
						{{ __("Mode HTML actif (moteur PDF Chromium indisponible sur ce serveur) : ") }}{{ preview_pdf_warning }}
					</div>
					<div v-if="preview_loading" class="m-auto bg-white border border-gray-200 rounded-lg px-5 py-3 text-xs text-gray-600 shadow-sm">
						{{ __("Génération du PDF via Print Designer...") }}
					</div>
					<div v-else-if="preview_error" class="m-auto max-w-md bg-red-50 border border-red-200 rounded-lg p-4 text-xs text-red-700">
						{{ preview_error }}
					</div>
					<iframe
						v-else-if="preview_view === 'pdf' && preview_pdf_url"
						:src="preview_pdf_url"
						class="w-full h-full bg-white rounded-md shadow border border-gray-300"
						title="PDF Preview"
					></iframe>
					<iframe
						v-else-if="preview_html"
						ref="preview_iframe_ref"
						:srcdoc="preview_html"
						class="w-full h-full bg-white rounded-md shadow border border-gray-300"
						title="HTML Preview"
					></iframe>
				</div>
			</aside>
		</div>
		<SaisieEcritureDrawer
			:open="entry_drawer_open"
			:source-doctype="DOCTYPE"
			:source-name="entry_drawer_name || doc.name || ''"
			:suggested-lines="entry_drawer_name === doc.name ? fa_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.fa-island {
	height: calc(100vh - var(--page-head-height, 48px) - 12px);
	min-height: 520px;
}

.fa-input {
	width: 100%;
	background: #f3f4f6;
	border: 1px solid transparent;
	border-radius: 6px;
	padding: 6px 10px;
	font-size: 13px;
	color: #111827;
	transition: background-color 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease;
}

.fa-input:hover:not(:disabled) {
	background: #eceef1;
	border-color: #d1d5db;
}

.fa-input:focus {
	outline: none;
	background: #ffffff;
	border-color: #2490ef;
	box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14);
}

.fa-input:disabled {
	opacity: 0.78;
	cursor: default;
}

.fa-label {
	display: flex;
	align-items: center;
	justify-content: space-between;
	font-size: 11.5px;
	font-weight: 500;
	color: #4b5563;
	margin-bottom: 4px;
}

.fa-chip-blue {
	font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
	font-size: 9.5px;
	color: #2563eb;
	background: #eff6ff;
	padding: 1px 4px;
	border-radius: 4px;
}

.fa-field-card {
	transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease;
}

.fa-field-card.is-active {
	border-color: #2490ef !important;
	background: #f0f7ff !important;
	box-shadow: 0 0 0 2px rgba(36, 144, 239, 0.15);
}

.fa-cell-inp {
	width: 100%;
	background: transparent;
	border-radius: 4px;
	padding: 3px 5px;
	font-size: 11.5px;
	color: #111827;
	border: 1px solid transparent;
}

.fa-cell-inp:focus {
	outline: none;
	background: #ffffff;
	border-color: #2490ef;
}

.fa-tot-inp {
	width: 104px;
	text-align: right;
	font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
	font-size: 12px;
	background: #f3f4f6;
	border: 1px solid #d1d5db;
	border-radius: 6px;
	padding: 3px 8px;
}

.fa-tot-inp:focus {
	outline: none;
	background: #ffffff;
	border-color: #2490ef;
}

.fa-island.is-dark,
:global([data-theme="dark"] .fa-island) {
	background: #171717 !important;
	color: #f8f8f8 !important;
	color-scheme: dark;
}
.fa-island.is-dark :deep(.bg-white),
:global([data-theme="dark"] .fa-island .bg-white) {
	background-color: #1f1f1f !important;
}
.fa-island.is-dark :deep(.bg-white\/80),
:global([data-theme="dark"] .fa-island .bg-white\/80) {
	background-color: rgba(31, 31, 31, 0.92) !important;
}
.fa-island.is-dark :deep(.bg-gray-50),
.fa-island.is-dark :deep(.bg-gray-50\/80),
.fa-island.is-dark :deep(.bg-gray-50\/70),
.fa-island.is-dark :deep(.bg-gray-50\/60),
.fa-island.is-dark :deep(.bg-gray-50\/50),
.fa-island.is-dark :deep(.bg-\[\#f8f9fb\]),
.fa-island.is-dark :deep(.bg-\[\#f4f5f7\]),
.fa-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .fa-island .bg-gray-50),
:global([data-theme="dark"] .fa-island .bg-gray-50\/80),
:global([data-theme="dark"] .fa-island .bg-gray-50\/70),
:global([data-theme="dark"] .fa-island .bg-gray-50\/60),
:global([data-theme="dark"] .fa-island .bg-gray-50\/50),
:global([data-theme="dark"] .fa-island .bg-\[\#f8f9fb\]),
:global([data-theme="dark"] .fa-island .bg-\[\#f4f5f7\]),
:global([data-theme="dark"] .fa-island .bg-\[\#f5f6f8\]) {
	background-color: #1a1a1a !important;
}
.fa-island.is-dark :deep(.bg-\[\#e9edf2\]),
.fa-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .fa-island .bg-\[\#e9edf2\]),
:global([data-theme="dark"] .fa-island .bg-gray-100) {
	background-color: #242424 !important;
}
.fa-island.is-dark :deep(.bg-gray-200),
:global([data-theme="dark"] .fa-island .bg-gray-200) {
	background-color: #2e2e2e !important;
}
.fa-island.is-dark :deep(.bg-blue-50),
.fa-island.is-dark :deep(.bg-blue-50\/40),
.fa-island.is-dark :deep(.bg-blue-50\/30),
.fa-island.is-dark :deep(.bg-blue-50\/25),
.fa-island.is-dark :deep(.bg-blue-100),
.fa-island.is-dark :deep(.fa-chip-blue),
:global([data-theme="dark"] .fa-island .bg-blue-50),
:global([data-theme="dark"] .fa-island .bg-blue-50\/40),
:global([data-theme="dark"] .fa-island .bg-blue-50\/30),
:global([data-theme="dark"] .fa-island .bg-blue-50\/25),
:global([data-theme="dark"] .fa-island .bg-blue-100),
:global([data-theme="dark"] .fa-island .fa-chip-blue) {
	background-color: rgba(37, 99, 235, 0.18) !important;
}
.fa-island.is-dark :deep(.bg-emerald-50),
.fa-island.is-dark :deep(.bg-emerald-50\/40),
.fa-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .fa-island .bg-emerald-50),
:global([data-theme="dark"] .fa-island .bg-emerald-50\/40),
:global([data-theme="dark"] .fa-island .bg-emerald-100) {
	background-color: rgba(5, 150, 105, 0.18) !important;
}
.fa-island.is-dark :deep(.bg-amber-50),
.fa-island.is-dark :deep(.bg-amber-50\/70),
.fa-island.is-dark :deep(.bg-amber-50\/40),
.fa-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .fa-island .bg-amber-50),
:global([data-theme="dark"] .fa-island .bg-amber-50\/70),
:global([data-theme="dark"] .fa-island .bg-amber-50\/40),
:global([data-theme="dark"] .fa-island .bg-amber-100) {
	background-color: rgba(217, 119, 6, 0.18) !important;
}
.fa-island.is-dark :deep(.bg-violet-50),
:global([data-theme="dark"] .fa-island .bg-violet-50) {
	background-color: rgba(139, 92, 246, 0.18) !important;
}
.fa-island.is-dark :deep(.bg-cyan-50),
:global([data-theme="dark"] .fa-island .bg-cyan-50) {
	background-color: rgba(6, 182, 212, 0.18) !important;
}
.fa-island.is-dark :deep(.bg-rose-50),
.fa-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .fa-island .bg-rose-50),
:global([data-theme="dark"] .fa-island .bg-red-50) {
	background-color: rgba(225, 29, 72, 0.18) !important;
}
.fa-island.is-dark :deep(.fa-field-card.is-active),
:global([data-theme="dark"] .fa-island .fa-field-card.is-active) {
	background-color: rgba(36, 144, 239, 0.12) !important;
	border-color: #2490ef !important;
}
.fa-island.is-dark :deep(.border-gray-300),
.fa-island.is-dark :deep(.border-gray-200),
.fa-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .fa-island .border-gray-300),
:global([data-theme="dark"] .fa-island .border-gray-200),
:global([data-theme="dark"] .fa-island .border-gray-100) {
	border-color: #383838 !important;
}
.fa-island.is-dark :deep(.border-blue-200),
:global([data-theme="dark"] .fa-island .border-blue-200) {
	border-color: rgba(59, 130, 246, 0.35) !important;
}
.fa-island.is-dark :deep(.border-emerald-200),
.fa-island.is-dark :deep(.border-emerald-200\/70),
:global([data-theme="dark"] .fa-island .border-emerald-200),
:global([data-theme="dark"] .fa-island .border-emerald-200\/70) {
	border-color: rgba(16, 185, 129, 0.35) !important;
}
.fa-island.is-dark :deep(.border-amber-200),
:global([data-theme="dark"] .fa-island .border-amber-200) {
	border-color: rgba(245, 158, 11, 0.35) !important;
}
.fa-island.is-dark :deep(.border-violet-200),
:global([data-theme="dark"] .fa-island .border-violet-200) {
	border-color: rgba(139, 92, 246, 0.35) !important;
}
.fa-island.is-dark :deep(.border-cyan-200),
:global([data-theme="dark"] .fa-island .border-cyan-200) {
	border-color: rgba(6, 182, 212, 0.35) !important;
}
.fa-island.is-dark :deep(.border-rose-200),
.fa-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .fa-island .border-rose-200),
:global([data-theme="dark"] .fa-island .border-red-200) {
	border-color: rgba(244, 63, 94, 0.35) !important;
}
.fa-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.fa-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .fa-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .fa-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) {
	border-color: #2c2c2c !important;
}
.fa-island.is-dark :deep(.text-gray-900),
.fa-island.is-dark :deep(.text-gray-800),
.fa-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .fa-island .text-gray-900),
:global([data-theme="dark"] .fa-island .text-gray-800),
:global([data-theme="dark"] .fa-island .text-gray-700) {
	color: #f3f3f3 !important;
}
.fa-island.is-dark :deep(.text-gray-600),
.fa-island.is-dark :deep(.text-gray-500),
.fa-island.is-dark :deep(.text-gray-400),
.fa-island.is-dark :deep(.fa-label),
:global([data-theme="dark"] .fa-island .text-gray-600),
:global([data-theme="dark"] .fa-island .text-gray-500),
:global([data-theme="dark"] .fa-island .text-gray-400),
:global([data-theme="dark"] .fa-island .fa-label) {
	color: #a3a3a3 !important;
}
.fa-island.is-dark :deep(.text-blue-900),
.fa-island.is-dark :deep(.text-blue-800),
.fa-island.is-dark :deep(.text-blue-700),
.fa-island.is-dark :deep(.text-blue-600),
.fa-island.is-dark :deep(.fa-chip-blue),
:global([data-theme="dark"] .fa-island .text-blue-900),
:global([data-theme="dark"] .fa-island .text-blue-800),
:global([data-theme="dark"] .fa-island .text-blue-700),
:global([data-theme="dark"] .fa-island .text-blue-600),
:global([data-theme="dark"] .fa-island .fa-chip-blue) {
	color: #93c5fd !important;
}
.fa-island.is-dark :deep(.text-amber-900),
.fa-island.is-dark :deep(.text-amber-800),
.fa-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .fa-island .text-amber-900),
:global([data-theme="dark"] .fa-island .text-amber-800),
:global([data-theme="dark"] .fa-island .text-amber-700) {
	color: #fcd34d !important;
}
.fa-island.is-dark :deep(.text-emerald-900),
.fa-island.is-dark :deep(.text-emerald-800),
.fa-island.is-dark :deep(.text-emerald-700),
.fa-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .fa-island .text-emerald-900),
:global([data-theme="dark"] .fa-island .text-emerald-800),
:global([data-theme="dark"] .fa-island .text-emerald-700),
:global([data-theme="dark"] .fa-island .text-emerald-600) {
	color: #6ee7b7 !important;
}
.fa-island.is-dark :deep(.text-violet-700),
:global([data-theme="dark"] .fa-island .text-violet-700) {
	color: #c4b5fd !important;
}
.fa-island.is-dark :deep(.text-cyan-700),
:global([data-theme="dark"] .fa-island .text-cyan-700) {
	color: #67e8f9 !important;
}
.fa-island.is-dark :deep(.text-rose-700),
.fa-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .fa-island .text-rose-700),
:global([data-theme="dark"] .fa-island .text-red-700) {
	color: #fda4af !important;
}
.fa-island.is-dark :deep(input),
.fa-island.is-dark :deep(select),
.fa-island.is-dark :deep(textarea),
:global([data-theme="dark"] .fa-island input),
:global([data-theme="dark"] .fa-island select),
:global([data-theme="dark"] .fa-island textarea) {
	background-color: #242424 !important;
	border-color: #3e3e3e !important;
	color: #f8f8f8 !important;
	color-scheme: dark;
}
.fa-island.is-dark :deep(.fa-tot-inp),
:global([data-theme="dark"] .fa-island .fa-tot-inp) {
	background-color: #242424 !important;
	border-color: #424242 !important;
	color: #f8f8f8 !important;
}
.fa-island.is-dark :deep(.fa-cell-inp),
:global([data-theme="dark"] .fa-island .fa-cell-inp) {
	background-color: transparent !important;
	border-color: transparent !important;
	color: #f3f3f3 !important;
}
.fa-island.is-dark :deep(.fa-cell-inp:focus),
:global([data-theme="dark"] .fa-island .fa-cell-inp:focus) {
	background-color: #262626 !important;
	border-color: #2490ef !important;
}
.fa-island.is-dark :deep(tr:hover),
:global([data-theme="dark"] .fa-island tr:hover) {
	background-color: #262626 !important;
}
.fa-island.is-dark :deep(.hover\:bg-gray-50:hover),
.fa-island.is-dark :deep(.hover\:bg-gray-100:hover),
.fa-island.is-dark :deep(.hover\:bg-blue-50:hover),
.fa-island.is-dark :deep(.hover\:bg-blue-50\/40:hover),
.fa-island.is-dark :deep(.hover\:bg-blue-50\/30:hover),
:global([data-theme="dark"] .fa-island .hover\:bg-gray-50:hover),
:global([data-theme="dark"] .fa-island .hover\:bg-gray-100:hover),
:global([data-theme="dark"] .fa-island .hover\:bg-blue-50:hover),
:global([data-theme="dark"] .fa-island .hover\:bg-blue-50\/40:hover),
:global([data-theme="dark"] .fa-island .hover\:bg-blue-50\/30:hover) {
	background-color: #292929 !important;
}
</style>

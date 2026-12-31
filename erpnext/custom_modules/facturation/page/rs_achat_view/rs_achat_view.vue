<!-- RS Achat — Frappe UI split-view island page for Tunisian TEJ withholding certificates.
     Routes:
       - /app/rs-achat-view                  → list view (with Preview drawer button per row)
       - /app/rs-achat-view/creation         → new RS Achat studio
       - /app/rs-achat-view/modify/<MVT>     → edit saved RS Achat studio
       - /app/rs-achat-view/inspect/<MVT>    → read-only inspect view -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";
import { Badge, Button } from "frappe-ui";

import RsPdfViewer from "./rs_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "RS Achat";
const PAGE = "rs-achat-view";
const TITLE = "RS Achat";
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
const round3 = (n) => Math.round((flt(n) + Number.EPSILON) * 1000) / 1000;
const trunc3 = (n) => Math.floor((flt(n) + 1e-9) * 1000) / 1000;

function fmtTN(n) {
	if (!Number.isFinite(Number(n))) return "0,000";
	const fixed = round3(n).toFixed(3);
	const [i, d] = fixed.split(".");
	return `${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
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
	island_height.value = `${Math.max(520, Math.floor(window.innerHeight - top - 8))}px`;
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

// ── schema & classifier metadata ────────────────────────────────────────────
const DEFAULT_SCHEMA_FIELDS = [
	{ field: "tej_uuid", label: "Référence UUID", type: "Data", required: true, anchor: 'Row labeled "Référence" (UUID v4)', rule: "Prevent duplicate RS import" },
	{ field: "date_piece", label: "Date pièce", type: "Date", required: true, anchor: 'Under "Créé sur la plateforme le"', rule: "ISO YYYY-MM-DD" },
	{ field: "numero_declarant", label: "Reference Number", type: "Data", required: true, anchor: 'Under "Numéro chez le déclarant"', rule: "Maps to ERPNext Reference Number" },
	{ field: "exercice", label: "Exercice", type: "Data", required: true, anchor: 'Under "Exercice de facturation"', rule: "4-digit year" },
	{ field: "date_paiement", label: "Date de paiement", type: "Date", required: true, anchor: 'Under "Date de paiement"', rule: "Match payment entry date" },
	{ field: "payeur_block", label: "Payeur (MF)", type: "Link", required: true, anchor: 'Section "Personne ou organisme Payeur"', rule: "If MF == our company → RS Achat" },
	{ field: "benef_block", label: "Fournisseur (MF)", type: "Link", required: true, anchor: 'Section "Bénéficiaire"', rule: "Link ERPNext Supplier by MF" },
	{ field: "rs_table", label: "Détail Retenue", type: "Table", required: true, anchor: "Cols: HT | TVA | TTC | Taux | Retenue | Servi", rule: "rs = trunc(TTC * taux/100, 3)" },
	{ field: "qr_code", label: "QR Authentification", type: "Select", required: false, anchor: "Bottom-left QR matrix", rule: "Confirms genuine TEJ certificate" },
	{ field: "related_invoice", label: "Related Invoice", type: "Link", required: false, anchor: "Matched internally (not printed on RS)", rule: "Find Facture Achat by Supplier MF & TTC" },
];

const schema_fields = ref(JSON.parse(JSON.stringify(DEFAULT_SCHEMA_FIELDS)));
const canonical_validator = ref(null);
const add_field_open = ref(false);
const new_field = reactive({ field: "", label: "", type: "Data", anchor: "", rule: "" });

async function load_validator_schema() {
	try {
		const res = await frappe.xcall(`${FACT_API}.get_rs_achat_schema`);
		if (res?.canonical) canonical_validator.value = res.canonical;
	} catch {
		// keep defaults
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
				"related_invoice",
				"total_ttc",
				"total_retenue",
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
				["tej_uuid", "like", `%${term}%`],
				["supplier", "like", `%${term}%`],
				["related_invoice", "like", `%${term}%`],
				["file_name", "like", `%${term}%`],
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
const active_tab = ref("form");
const rs_preview_lines = computed(() => {
	const rs_amt = Math.round((parseFloat(doc.total_retenue) || 0) * 1000) / 1000;
	if (rs_amt <= 0) return [];
	const sup = doc.beneficiary_name || doc.supplier || "Fournisseur";
	const ref_no = doc.reference_number || doc.name || "";
	return [
		{ account: `401* · ${sup}`, libelle: `RS/${sup} (${ref_no})`, debit: rs_amt, credit: 0, tone: "accent" },
		{ account: "432000 · Retenue à la source à payer", libelle: `RS/${sup} (${ref_no})`, debit: 0, credit: rs_amt },
	];
});
const rs_prechecks = computed(() => [
	{ label: __("Bénéficiaire (Fournisseur 401*)"), value: doc.supplier || doc.beneficiary_name || __("À sélectionner"), tone: doc.supplier ? "accent" : "warn" },
	{ label: __("Montant net servi au fournisseur"), value: `${(parseFloat(doc.total_servi) || 0).toFixed(3)} TND`, tone: "ok" },
]);
const active_field = ref("");
const doc_loading = ref(false);
const saving = ref(false);
const deleting = ref(false);
const uploading = ref(false);
const page_error = ref("");
const show_viewer = ref(true);
const viewer_ref = ref(null);

function empty_doc() {
	const today = frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10);
	return {
		name: "",
		mvt: "",
		journal: "RS",
		posting_date: today,
		reference_number: "",
		tej_uuid: "",
		fiscal_year: today.slice(0, 4),
		payment_date: today,
		related_invoice: "",
		attachment: "",
		file_name: "",
		status: "Pending",
		payer_name: "",
		payer_id_type: "Matricule fiscal",
		payer_tax_id: "",
		payer_address: "",
		payer_activity: "",
		supplier: "",
		beneficiary_name: "",
		beneficiary_id_type: "Matricule fiscal",
		beneficiary_tax_id: "",
		beneficiary_address: "",
		beneficiary_activity: "",
		qr_present: "Present (Bottom-Left)",
		qr_payload: "",
		description: "",
		entry_doctype: "",
		entry: "",
		ocr_status: "Non traite",
		ocr_confidence: 0,
		entry_status: "Non saisie",
		ocr_boxes_json: "",
		lines: [],
	};
}

const doc = reactive(empty_doc());
const ocr_boxes = ref([]);

// Supplier & Related Invoice Link autocompletes
const supplier_query = ref("");
const supplier_options = ref([]);
const supplier_dropdown_open = ref(false);
let supplier_timer = null;

function search_suppliers(term) {
	clearTimeout(supplier_timer);
	supplier_timer = setTimeout(async () => {
		try {
			const res = await frappe.xcall("frappe.client.get_list", {
				doctype: "Supplier",
				fields: ["name", "supplier_name"],
				or_filters: term ? [["name", "like", `%${term}%`], ["supplier_name", "like", `%${term}%`]] : undefined,
				limit_page_length: 15,
			});
			supplier_options.value = res || [];
		} catch {
			supplier_options.value = [];
		}
	}, 180);
}
function on_supplier_focus() { if (!is_readonly.value) { supplier_dropdown_open.value = true; search_suppliers(supplier_query.value); } }
function on_supplier_input() { doc.supplier = supplier_query.value; supplier_dropdown_open.value = true; search_suppliers(supplier_query.value); }
function pick_supplier(opt) {
	doc.supplier = opt.name;
	supplier_query.value = opt.name;
	if (!doc.beneficiary_name) doc.beneficiary_name = opt.supplier_name || opt.name;
	supplier_dropdown_open.value = false;
}
function on_supplier_blur() { setTimeout(() => { supplier_dropdown_open.value = false; }, 150); }

const inv_query = ref("");
const inv_options = ref([]);
const inv_dropdown_open = ref(false);
let inv_timer = null;

function search_invoices(term) {
	clearTimeout(inv_timer);
	inv_timer = setTimeout(async () => {
		try {
			const filters = {};
			if (context_entreprise()) filters.entreprise = context_entreprise();
			if (context_exercice()) filters.exercice = context_exercice();
			if (doc.supplier) filters.supplier = doc.supplier;
			const res = await frappe.xcall("frappe.client.get_list", {
				doctype: "Facture Achat",
				fields: ["name", "reference_number", "supplier", "total_ttc"],
				filters,
				or_filters: term
					? [["name", "like", `%${term}%`], ["reference_number", "like", `%${term}%`]]
					: undefined,
				limit_page_length: 15,
			});
			inv_options.value = res || [];
		} catch {
			inv_options.value = [];
		}
	}, 180);
}
function on_inv_focus() { if (!is_readonly.value) { inv_dropdown_open.value = true; search_invoices(inv_query.value); } }
function on_inv_input() { doc.related_invoice = inv_query.value; inv_dropdown_open.value = true; search_invoices(inv_query.value); }
function pick_inv(opt) { doc.related_invoice = opt.name; inv_query.value = opt.name; inv_dropdown_open.value = false; }
function on_inv_blur() { setTimeout(() => { inv_dropdown_open.value = false; }, 150); }

function parse_boxes(raw) {
	if (!raw) return [];
	if (Array.isArray(raw)) return raw;
	try { const p = JSON.parse(raw); return Array.isArray(p) ? p : []; } catch { return []; }
}

function populate_doc(d) {
	const base = empty_doc();
	Object.keys(base).forEach((k) => {
		if (k === "lines") {
			doc.lines = (d.lines || []).map((r) => ({
				name: r.name,
				operation_nature: r.operation_nature || "",
				amount_ht: flt(r.amount_ht),
				tva_due: flt(r.tva_due),
				amount_ttc: flt(r.amount_ttc),
				tva_rs: flt(r.tva_rs),
				rs_rate: r.rs_rate === undefined || r.rs_rate === null ? 1 : flt(r.rs_rate),
				rs_amount: flt(r.rs_amount),
				amount_served: flt(r.amount_served),
			}));
		} else if (d[k] !== undefined && d[k] !== null) {
			doc[k] = d[k];
		} else {
			doc[k] = base[k];
		}
	});
	supplier_query.value = doc.supplier || "";
	inv_query.value = doc.related_invoice || "";
	ocr_boxes.value = parse_boxes(doc.ocr_boxes_json);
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

// ── live TEJ RS calculations ────────────────────────────────────────────────
const calc = computed(() => {
	let sumHt = 0, sumTva = 0, sumTtc = 0, sumTvaRs = 0, sumRs = 0, sumServi = 0;
	doc.lines.forEach((r) => {
		sumHt += flt(r.amount_ht);
		sumTva += flt(r.tva_due);
		sumTtc += flt(r.amount_ttc);
		sumTvaRs += flt(r.tva_rs);
		sumRs += flt(r.rs_amount);
		sumServi += flt(r.amount_served);
	});
	const calcTtc = round3(sumHt + sumTva);
	const expectedRs = doc.lines.reduce((acc, r) => acc + trunc3(flt(r.amount_ttc) * (flt(r.rs_rate) / 100)), 0);
	const calcServi = round3(sumTtc - sumRs - sumTvaRs);
	return {
		sumHt: round3(sumHt),
		sumTva: round3(sumTva),
		sumTtc: round3(sumTtc),
		sumTvaRs: round3(sumTvaRs),
		sumRs: round3(sumRs),
		sumServi: round3(sumServi),
		calcTtc,
		expectedRs: round3(expectedRs),
		calcServi,
	};
});

const validation_checks = computed(() => {
	const t = calc.value;
	const okTtc = !doc.lines.length || Math.abs(t.calcTtc - t.sumTtc) < 0.002;
	const okRs = !doc.lines.length || Math.abs(t.sumRs - t.expectedRs) < 0.002 * Math.max(1, doc.lines.length);
	const okServi = !doc.lines.length || Math.abs(t.calcServi - t.sumServi) < 0.002;
	return [
		{ label: "Total TTC = HT + TVA due", ok: okTtc, detail: `${fmtTN(t.sumHt)} + ${fmtTN(t.sumTva)} = ${fmtTN(t.calcTtc)}` },
		{ label: "Retenue = trunc(TTC × Taux%, 3) — TEJ platform rule", ok: okRs, detail: `Expected ${fmtTN(t.expectedRs)} vs ${fmtTN(t.sumRs)}` },
		{ label: "Montant Servi = Total TTC − Retenue − TVA RS", ok: okServi, detail: fmtTN(t.calcServi) },
	];
});
const logic_ok = computed(() => validation_checks.value.every((r) => r.ok));

function add_rs_line() {
	doc.lines.push({
		operation_nature: "",
		amount_ht: 0,
		tva_due: 0,
		amount_ttc: 0,
		tva_rs: 0,
		rs_rate: 1,
		rs_amount: 0,
		amount_served: 0,
	});
}
function auto_compute_row(r) {
	const ttc = round3(flt(r.amount_ht) + flt(r.tva_due));
	if (ttc > 0) r.amount_ttc = ttc;
	const rs = trunc3(flt(r.amount_ttc) * (flt(r.rs_rate) / 100));
	r.rs_amount = rs;
	r.amount_served = round3(flt(r.amount_ttc) - rs - flt(r.tva_rs));
}
function remove_rs_line(idx) { doc.lines.splice(idx, 1); }

// ── two-way PDF <-> field highlighting ──────────────────────────────────────
const active_hint = computed(() => {
	if (!active_field.value) return "";
	const meta = schema_fields.value.find((s) => s.field === active_field.value);
	return meta ? `${meta.label} (${meta.field}) — ${meta.anchor}` : "";
});
function select_field(fieldName, scrollRight = false) {
	active_field.value = fieldName;
	if (scrollRight) {
		active_tab.value = "form";
		nextTick(() => {
			document.querySelector(`.rs-field-card[data-field="${fieldName}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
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
		const fd = new FormData();
		fd.append("file", file, file.name);
		fd.append("is_private", "1");
		if (doc.name) {
			fd.append("doctype", DOCTYPE);
			fd.append("docname", doc.name);
		}
		const headers = frappe.csrf_token ? { "X-Frappe-CSRF-Token": frappe.csrf_token } : {};
		const resp = await fetch("/api/method/upload_file", { method: "POST", headers, body: fd, credentials: "include" });
		const data = await resp.json();
		if (!resp.ok || !data?.message?.file_url) throw new Error(data?.exception || __("Échec du téléversement."));
		doc.attachment = data.message.file_url;
		doc.file_name = data.message.file_name || file.name;
		toast(__("Certificat joint avec succès."));
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		uploading.value = false;
	}
}

// ── save / delete ───────────────────────────────────────────────────────────
async function save_doc() {
	if (is_readonly.value) return;
	if (!has_context.value) { toast(__("Choisissez une entreprise et un exercice."), "orange"); return; }
	if (!doc.supplier?.trim()) { toast(__("Le champ Fournisseur est obligatoire."), "orange"); select_field("benef_block", true); return; }
	if (!doc.posting_date) { toast(__("La date pièce est obligatoire."), "orange"); select_field("date_piece", true); return; }

	saving.value = true;
	try {
		const t = calc.value;
		const payload = {
			doctype: DOCTYPE,
			posting_date: doc.posting_date,
			reference_number: doc.reference_number || "",
			tej_uuid: doc.tej_uuid || "",
			fiscal_year: doc.fiscal_year || "",
			payment_date: doc.payment_date || null,
			related_invoice: doc.related_invoice || "",
			attachment: doc.attachment || "",
			status: doc.status || "Pending",
			payer_name: doc.payer_name || "",
			payer_id_type: doc.payer_id_type || "Matricule fiscal",
			payer_tax_id: doc.payer_tax_id || "",
			payer_address: doc.payer_address || "",
			payer_activity: doc.payer_activity || "",
			supplier: doc.supplier.trim(),
			beneficiary_name: doc.beneficiary_name || "",
			beneficiary_id_type: doc.beneficiary_id_type || "Matricule fiscal",
			beneficiary_tax_id: doc.beneficiary_tax_id || "",
			beneficiary_address: doc.beneficiary_address || "",
			beneficiary_activity: doc.beneficiary_activity || "",
			qr_present: doc.qr_present || "",
			qr_payload: doc.qr_payload || "",
			description: doc.description || "",
			total_ht: t.sumHt,
			total_tva: t.sumTva,
			total_ttc: t.sumTtc,
			total_tva_rs: t.sumTvaRs,
			total_retenue: t.sumRs,
			total_servi: t.sumServi,
			ocr_boxes_json: ocr_boxes.value.length ? JSON.stringify(ocr_boxes.value) : doc.ocr_boxes_json || "",
			lines: doc.lines
				.filter((r) => r.operation_nature || flt(r.amount_ht) || flt(r.amount_ttc))
				.map((r) => ({
					operation_nature: r.operation_nature || "Opération soumise à RS",
					amount_ht: round3(r.amount_ht),
					tva_due: round3(r.tva_due),
					amount_ttc: round3(r.amount_ttc),
					tva_rs: round3(r.tva_rs),
					rs_rate: flt(r.rs_rate),
					rs_amount: round3(r.rs_amount),
					amount_served: round3(r.amount_served),
				})),
		};

		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });

		populate_doc(saved);
		toast(__("RS Achat enregistré : {0}", [saved.name]));
		if (is_creation.value && saved.name) frappe.set_route(PAGE, "modify", saved.name);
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
			toast(__("RS Achat supprimé."));
			back_to_list();
		} catch (err) {
			toast(extract_error(err), "red");
		} finally {
			deleting.value = false;
		}
	});
}

// ── right-side Print Designer PDF Preview drawer (opened from List View) ────
const preview_open = ref(false);
const preview_loading = ref(false);
const preview_error = ref("");
const preview_pdf_warning = ref("");
const preview_view = ref("pdf");
const preview_target_name = ref("");
const preview_template = ref("");
const preview_templates = ref([]);
const preview_engine = ref("");
const preview_filename = ref("rs-achat.pdf");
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
		const res = await frappe.xcall(`${FACT_API}.render_rs_achat_pdf`, {
			name,
			template: tpl || preview_template.value || "",
		});
		preview_html.value = res.html || "";
		preview_engine.value = res.engine || "";
		preview_filename.value = res.filename || "rs-achat.pdf";
		preview_templates.value = res.available_templates || [];
		if (res.template_name && !preview_template.value) preview_template.value = res.template_name;
		revoke_preview_url();
		if (res.pdf_base64) {
			const bin = atob(res.pdf_base64);
			const bytes = new Uint8Array(bin.length);
			for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
			preview_pdf_url.value = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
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
function download_preview_pdf() {
	if (!preview_pdf_url.value) return;
	const a = document.createElement("a");
	a.href = preview_pdf_url.value;
	a.download = preview_filename.value;
	document.body.appendChild(a);
	a.click();
	a.remove();
}
function print_preview_html() { preview_iframe_ref.value?.contentWindow?.print?.(); }

// ── JSON & VLM prompt ───────────────────────────────────────────────────────
const json_payload = computed(() => {
	const t = calc.value;
	return {
		doctype: DOCTYPE,
		source_platform: "TEJ (Ministère des Finances - Tunisie)",
		currency: "TND",
		decimals: 3,
		extracted_document: {
			reference_uuid: doc.tej_uuid,
			date_piece: doc.posting_date,
			numero_chez_declarant: doc.reference_number,
			exercice: doc.fiscal_year,
			date_paiement: doc.payment_date,
			related_invoice: doc.related_invoice || undefined,
			payeur: {
				type_id: doc.payer_id_type,
				identifiant: doc.payer_tax_id,
				nom: doc.payer_name,
				adresse: doc.payer_address,
				activite: doc.payer_activity,
			},
			beneficiaire: {
				erpnext_link: doc.supplier,
				type_id: doc.beneficiary_id_type,
				identifiant: doc.beneficiary_tax_id,
				nom: doc.beneficiary_name,
				adresse: doc.beneficiary_address,
				activite: doc.beneficiary_activity,
			},
			lines: doc.lines,
			totals: {
				total_ht: t.sumHt,
				total_tva: t.sumTva,
				total_ttc: t.sumTtc,
				total_tva_rs: t.sumTvaRs,
				total_retenue: t.sumRs,
				total_montant_servi: t.sumServi,
			},
			qr_code_present: String(doc.qr_present || "").startsWith("Present"),
		},
		canonical_validator: canonical_validator.value || undefined,
		schema_fields: schema_fields.value,
	};
});
const json_text = computed(() => JSON.stringify(json_payload.value, null, 2));

const prompt_text = computed(() => {
	const mf = doc.payer_tax_id || "<OUR_COMPANY_MF>";
	return `You are a Tunisian accounting VLM/OCR extractor for ERPNext.
1. Classify EACH page independently (PDFs may bundle RS + Lettre de Change + Avoir):
   - Return "RS Achat" ONLY if the page contains "CERTIFICAT DE RETENUE A LA SOURCE", "Personne ou organisme Payeur", "Bénéficiaire", "Taux de la retenue", and Payeur MF == our company MF ("${mf}").
   - Ignore pages that are "Lettre de Change / كمبيالة", "Avoir", or "Facture".
2. Extract Payeur, Bénéficiaire (maps to ERPNext Fournisseur), UUID Référence, Numéro chez le déclarant, dates, and every RS table row with 3 decimal precision.
3. Validate TEJ math (allow ±0.001 TND truncation tolerance):
   - total_ttc = montant_ht + tva_due
   - rs_amount ≈ trunc(total_ttc * taux_rs / 100, 3)
   - montant_servi = total_ttc - rs_amount - tva_rs`;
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
		try { document.execCommand("copy"); toast(__("{0} copié.", [label])); } finally { document.body.removeChild(ta); }
	}
}
function export_json() { copy_text(json_text.value, "RS Achat JSON"); active_tab.value = "json"; }
function verify_math() {
	const t = calc.value;
	toast(logic_ok.value ? __("RS vérifié : {0} retenu → {1} servi", [fmtTN(t.sumRs), fmtTN(t.sumServi)]) : __("Écart détecté dans le calcul RS."), logic_ok.value ? "green" : "orange");
}
function save_new_field_rule() {
	const fn = new_field.field.trim().toLowerCase().replace(/\s+/g, "_");
	const lbl = new_field.label.trim();
	if (!fn || !lbl) { toast(__("Saisissez le fieldname et le label."), "orange"); return; }
	schema_fields.value.push({ field: fn, label: lbl, type: new_field.type, required: false, anchor: new_field.anchor.trim() || "Custom VLM hint", rule: "User-defined rule" });
	new_field.field = ""; new_field.label = ""; new_field.anchor = ""; add_field_open.value = false;
	toast(__('Règle ajoutée : "{0}"', [fn]));
}

// ── lifecycle ───────────────────────────────────────────────────────────────
function sync_route() {
	const r = props.route || [];
	if (!r.length) { emit("title", [__(TITLE), context_headline.value].filter(Boolean).join(" · ")); load_list(); return; }
	const head = r[0];
	if (head === "creation") { emit("title", `${__(TITLE)} · ${__("Nouveau")}`); init_record(""); return; }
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
	if (window.frappe?.get_route?.()?.[0] !== "rs-achat-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;

	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouveau RS Achat"), () => open_new());
		return;
	}

	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => {
		show_viewer.value = !show_viewer.value;
	});
	p.add_inner_button(__("Verify RS Math"), () => verify_math());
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
	window.$(document).on("axeane-context-changed.rs-island", on_context_changed);
	window.addEventListener("resize", update_island_height);
	window.$(document).on("page-change.rs-head-sync", () => nextTick(sync_desk_buttons));
	load_validator_schema();
	sync_route();
	nextTick(update_island_height);
	setTimeout(sync_desk_buttons, 60);
});
onBeforeUnmount(() => {
	clearTimeout(supplier_timer);
	clearTimeout(inv_timer);
	window.$(document).off("axeane-context-changed.rs-island");
	clear_desk_buttons();
	window.removeEventListener("resize", update_island_height);
	window.$(document).off("page-change.rs-head-sync");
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
	<div ref="island_ref" :class="{ 'is-dark': is_dark }" class="rs-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :style="island_height ? { height: island_height } : undefined">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">{{ render_error }}</div>

		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}</div>
		</div>

		<!-- ═══ LIST MODE ═══ -->
		<template v-else-if="mode === 'list'">
			<div class="bg-white border-b border-gray-200 px-4 py-2.5 flex items-center gap-2 flex-wrap shrink-0 text-xs">
				<input v-model="list_search" type="text" class="rs-input !w-60 !py-1.5" :placeholder="__('Rechercher MVT, N° décl., UUID, fournisseur...')" @keyup.enter="page = 1; load_list()" />
				<select v-model="list_status" class="rs-input !w-36 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Statut: Tous") }}</option>
					<option value="Pending">Pending</option>
					<option value="Processed">Processed</option>
					<option value="Rejected">Rejected</option>
				</select>
				<select v-model="list_ocr" class="rs-input !w-36 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("S. OCR: Tous") }}</option>
					<option value="Non traite">Non traite</option>
					<option value="En cours">En cours</option>
					<option value="Termine">Termine</option>
					<option value="Echec">Echec</option>
				</select>
				<select v-model="list_entry_status" class="rs-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("S. Écrit.: Tous") }}</option>
					<option value="Non saisie">Non saisie</option>
					<option value="Brouillon">Brouillon</option>
					<option value="Comptabilisee">Comptabilisee</option>
				</select>
				<input v-model="date_from" type="date" class="rs-input !w-36 !py-1.5" @change="page = 1; load_list()" />
				<span class="text-gray-400">→</span>
				<input v-model="date_to" type="date" class="rs-input !w-36 !py-1.5" @change="page = 1; load_list()" />
				<Button variant="subtle" :label="__('Filtrer')" @click="page = 1; load_list()" />
			</div>

			<div class="flex-1 min-h-0 overflow-auto p-4">
				<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
					<table class="w-full text-left border-collapse text-xs">
						<thead>
							<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
								<th class="py-2.5 px-3">{{ __("MVT") }}</th>
								<th class="py-2.5 px-3">{{ __("Date pièce") }}</th>
								<th class="py-2.5 px-3">{{ __("N° Déclarant") }}</th>
								<th class="py-2.5 px-3">{{ __("Fournisseur") }}</th>
								<th class="py-2.5 px-3">{{ __("Facture liée") }}</th>
								<th class="py-2.5 px-3 text-right">{{ __("TTC") }}</th>
								<th class="py-2.5 px-3 text-right">{{ __("Retenue") }}</th>
								<th class="py-2.5 px-3">{{ __("Statut") }}</th>
								<th class="py-2.5 px-3">{{ __("S. OCR") }}</th>
								<th class="py-2.5 px-3">{{ __("S. Écrit.") }}</th>
								<th class="py-2.5 px-3 text-right">{{ __("Actions") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-gray-100">
							<tr v-if="list_loading"><td colspan="11" class="py-10 text-center text-gray-400">{{ __("Chargement...") }}</td></tr>
							<tr v-else-if="!rows.length"><td colspan="11" class="py-12 text-center text-gray-400">{{ __("Aucun certificat RS Achat pour ce contexte.") }}</td></tr>
							<tr v-for="row in rows" :key="row.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_row(row)">
								<td class="py-2.5 px-3 font-mono font-semibold text-blue-700">{{ row.mvt || row.name }}</td>
								<td class="py-2.5 px-3 text-gray-700">{{ row.posting_date }}</td>
								<td class="py-2.5 px-3 font-mono text-gray-800">{{ row.reference_number || "—" }}</td>
								<td class="py-2.5 px-3 text-gray-800 font-medium">{{ row.supplier || "—" }}</td>
								<td class="py-2.5 px-3 font-mono text-gray-500">{{ row.related_invoice || "—" }}</td>
								<td class="py-2.5 px-3 text-right font-mono text-gray-800">{{ fmtTN(row.total_ttc) }}</td>
								<td class="py-2.5 px-3 text-right font-mono font-semibold text-amber-700">{{ fmtTN(row.total_retenue) }}</td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.status)" :label="row.status || 'Pending'" /></td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.ocr_status)" :label="row.ocr_status || 'Non traite'" /></td>
								<td class="py-2.5 px-3"><Badge :theme="status_theme(row.entry_status)" :label="row.entry_status || 'Non saisie'" /></td>
								<td class="py-2.5 px-3 text-right whitespace-nowrap" @click.stop>
									<button type="button" class="px-2 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-[11px] font-medium text-gray-700 mr-1" @click="open_row(row)">{{ __("Ouvrir") }}</button>
									<button type="button" class="px-2 py-1 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-[11px] font-medium text-blue-700" @click="open_entry_action(row.name)">{{ __("Saisie écriture") }}</button>
									<button type="button" class="ml-1 px-2 py-1 rounded border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-[11px] font-medium text-emerald-700" @click="open_row_preview(row)">{{ __("Preview") }}</button>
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
			<div v-else-if="doc_loading" class="flex-1 flex items-center justify-center text-sm text-gray-500">{{ __("Chargement du certificat RS Achat...") }}</div>

			<main v-else class="flex-1 min-h-0 grid grid-cols-1 overflow-hidden" :class="show_viewer ? 'lg:grid-cols-12' : 'lg:grid-cols-1'">
				<section v-if="show_viewer" class="lg:col-span-5 min-h-[380px] lg:min-h-0 overflow-hidden flex flex-col">
					<RsPdfViewer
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

				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<div class="bg-white border-b border-gray-200 px-3 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'form'">RS Achat Fields</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'schema'">Structure & VLM Rules</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'json'">JSON & Prompt</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'od'">{{ __("Écriture & Lettrage") }}</button>
						</div>
						<div class="flex items-center gap-1.5 text-[10.5px] shrink-0">
							<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full border font-medium" :class="logic_ok ? 'text-emerald-700 bg-emerald-50 border-emerald-200' : 'text-amber-700 bg-amber-50 border-amber-200'">
								{{ logic_ok ? "✓ RS Math Valid" : "⚠ Check RS Values" }}
							</span>
							<span class="hidden sm:inline text-gray-500">OCR: {{ doc.ocr_status || "Non traite" }}</span>
							<span v-if="doc.mvt" class="font-mono text-gray-400 hidden md:inline">{{ doc.mvt }}</span>
						</div>
					</div>

					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-5 space-y-4">
						<!-- TAB 1: FIELDS -->
						<div v-show="active_tab === 'form'" class="space-y-4">
							<!-- Control Card -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-visible">
								<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 rounded-t-xl flex items-center justify-between">
									<div class="flex items-center gap-2"><span class="w-2 h-2 rounded-full bg-blue-600"></span><h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">ERPNext RS Achat Control</h2></div>
									<span class="text-[10.5px] font-mono text-gray-400">Journal: {{ doc.journal || "RS" }}</span>
								</div>
								<div class="p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
									<div class="rs-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'date_piece' }" data-field="date_piece" @click="select_field('date_piece')">
										<label class="rs-label"><span>Date pièce <span class="text-red-500">*</span></span><span class="rs-chip-blue">bbox</span></label>
										<input v-model="doc.posting_date" :disabled="is_readonly" class="rs-input" type="date" />
									</div>
									<div class="rs-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'numero_declarant' }" data-field="numero_declarant" @click="select_field('numero_declarant')">
										<label class="rs-label"><span>Reference Number</span><span class="rs-chip-blue">déclarant</span></label>
										<input v-model="doc.reference_number" :disabled="is_readonly" class="rs-input font-mono font-medium" type="text" placeholder="26000458" />
									</div>
									<div class="rs-field-card rounded-lg border border-transparent p-1 -m-1">
										<label class="rs-label"><span>Statut</span></label>
										<select v-model="doc.status" :disabled="is_readonly" class="rs-input">
											<option value="Pending">Pending</option>
											<option value="Processed">Processed</option>
											<option value="Rejected">Rejected</option>
										</select>
									</div>
									<div class="rs-field-card sm:col-span-2 rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'tej_uuid' }" data-field="tej_uuid" @click="select_field('tej_uuid')">
										<label class="rs-label"><span>Référence Plateforme TEJ (UUID)</span><span class="rs-chip-blue">unique key</span></label>
										<input v-model="doc.tej_uuid" :disabled="is_readonly" class="rs-input font-mono text-xs" type="text" placeholder="c2313379-b03c-4598-8f6a-a6710c49c726" />
									</div>
									<div class="rs-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'date_paiement' }" data-field="date_paiement" @click="select_field('date_paiement')">
										<label class="rs-label"><span>Date de paiement</span></label>
										<input v-model="doc.payment_date" :disabled="is_readonly" class="rs-input" type="date" />
									</div>
									<div class="rs-field-card sm:col-span-2 relative rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'related_invoice' }" data-field="related_invoice" @click="select_field('related_invoice')">
										<label class="rs-label"><span>Related Invoice (Link Facture Achat)</span><span class="text-[9.5px] text-amber-700 bg-amber-50 px-1 rounded">auto-match by MF & TTC</span></label>
										<input v-model="inv_query" :disabled="is_readonly" type="text" class="rs-input text-xs font-mono" :placeholder="__('Rechercher Facture Achat...')" @focus="on_inv_focus" @input="on_inv_input" @blur="on_inv_blur" />
										<div v-if="inv_dropdown_open && inv_options.length" class="absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
											<button v-for="opt in inv_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex items-center justify-between gap-2" @mousedown.prevent="pick_inv(opt)">
												<span class="font-mono font-medium text-blue-700">{{ opt.name }} · {{ opt.reference_number || "—" }}</span>
												<span class="font-mono text-[10px] text-gray-500">{{ fmtTN(opt.total_ttc) }} TND</span>
											</button>
										</div>
									</div>
								</div>
							</div>

							<!-- Payeur & Bénéficiaire -->
							<div class="grid grid-cols-1 xl:grid-cols-2 gap-4">
								<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden rs-field-card" :class="{ 'is-active': active_field === 'payeur_block' }" data-field="payeur_block" @click="select_field('payeur_block')">
									<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between">
										<div class="flex items-center gap-2"><span class="w-2 h-2 rounded-full bg-violet-600"></span><h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Payeur (Notre Société)</h2></div>
										<span class="text-[10px] font-medium text-violet-700 bg-violet-50 border border-violet-200 px-1.5 py-0.5 rounded">Company Match</span>
									</div>
									<div class="p-4 space-y-3">
										<div><label class="rs-label"><span>Nom / Raison sociale</span></label><input v-model="doc.payer_name" :disabled="is_readonly" class="rs-input font-medium text-xs" type="text" /></div>
										<div class="grid grid-cols-2 gap-3">
											<div><label class="rs-label"><span>Type identifiant</span></label><input v-model="doc.payer_id_type" :disabled="is_readonly" class="rs-input text-xs" type="text" /></div>
											<div><label class="rs-label"><span>Identifiant (MF)</span></label><input v-model="doc.payer_tax_id" :disabled="is_readonly" class="rs-input font-mono text-xs font-semibold" type="text" /></div>
										</div>
										<div><label class="rs-label"><span>Adresse</span></label><input v-model="doc.payer_address" :disabled="is_readonly" class="rs-input text-xs" type="text" /></div>
										<div><label class="rs-label"><span>Activité / Profession</span></label><input v-model="doc.payer_activity" :disabled="is_readonly" class="rs-input text-xs" type="text" /></div>
									</div>
								</div>

								<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-visible rs-field-card" :class="{ 'is-active': active_field === 'benef_block' }" data-field="benef_block" @click="select_field('benef_block')">
									<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 rounded-t-xl flex items-center justify-between">
										<div class="flex items-center gap-2"><span class="w-2 h-2 rounded-full bg-cyan-600"></span><h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Bénéficiaire (Fournisseur <span class="text-red-500">*</span>)</h2></div>
										<span class="text-[10px] font-medium text-cyan-700 bg-cyan-50 border border-cyan-200 px-1.5 py-0.5 rounded">Link Supplier</span>
									</div>
									<div class="p-4 space-y-3">
										<div class="relative">
											<label class="rs-label"><span>Fournisseur (ERPNext Link) <span class="text-red-500">*</span></span></label>
											<input v-model="supplier_query" :disabled="is_readonly" type="text" class="rs-input font-medium text-xs" :placeholder="__('Rechercher un fournisseur...')" @focus="on_supplier_focus" @input="on_supplier_input" @blur="on_supplier_blur" />
											<div v-if="supplier_dropdown_open && supplier_options.length" class="absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
												<button v-for="opt in supplier_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex items-center justify-between gap-2" @mousedown.prevent="pick_supplier(opt)">
													<span class="font-medium text-gray-900 truncate">{{ opt.supplier_name || opt.name }}</span>
													<span class="font-mono text-[10px] text-gray-400 shrink-0">{{ opt.name }}</span>
												</button>
											</div>
										</div>
										<div><label class="rs-label"><span>Nom / Raison sociale (Certificat)</span></label><input v-model="doc.beneficiary_name" :disabled="is_readonly" class="rs-input text-xs" type="text" /></div>
										<div class="grid grid-cols-2 gap-3">
											<div><label class="rs-label"><span>Type identifiant</span></label><input v-model="doc.beneficiary_id_type" :disabled="is_readonly" class="rs-input text-xs" type="text" /></div>
											<div><label class="rs-label"><span>Identifiant (MF)</span></label><input v-model="doc.beneficiary_tax_id" :disabled="is_readonly" class="rs-input font-mono text-xs font-semibold" type="text" /></div>
										</div>
										<div><label class="rs-label"><span>Adresse</span></label><input v-model="doc.beneficiary_address" :disabled="is_readonly" class="rs-input text-xs" type="text" /></div>
										<div><label class="rs-label"><span>Activité / Profession</span></label><input v-model="doc.beneficiary_activity" :disabled="is_readonly" class="rs-input text-xs" type="text" /></div>
									</div>
								</div>
							</div>

							<!-- RS Table -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden rs-field-card" :class="{ 'is-active': active_field === 'rs_table' }" data-field="rs_table" @click="select_field('rs_table')">
								<div class="px-4 py-2.5 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between gap-2">
									<div class="flex items-center gap-2"><span class="w-2 h-2 rounded-full bg-amber-600"></span><h2 class="text-xs font-semibold uppercase tracking-wide text-gray-700">Détail de la Retenue à la Source</h2></div>
									<button v-if="!is_readonly" type="button" class="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-1 rounded bg-white border border-gray-200 hover:bg-gray-50 text-gray-700" @click.stop="add_rs_line">+ Add Line</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[720px]">
										<thead>
											<tr class="bg-gray-50 text-[10px] uppercase tracking-wider text-gray-500 border-b border-gray-200">
												<th class="py-2 px-3">Nature de l'opération</th>
												<th class="py-2 px-2 text-right w-24">HT</th>
												<th class="py-2 px-2 text-right w-24">TVA due</th>
												<th class="py-2 px-2 text-right w-24">Total TTC</th>
												<th class="py-2 px-2 text-right w-20">TVA RS</th>
												<th class="py-2 px-2 text-right w-16">Taux %</th>
												<th class="py-2 px-2 text-right w-24">Retenue</th>
												<th class="py-2 px-2 text-right w-24">Net Servi</th>
												<th v-if="!is_readonly" class="py-2 px-1 w-12"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!doc.lines.length">
												<td :colspan="is_readonly ? 8 : 9" class="py-6 text-center text-gray-400 text-xs">{{ __("Aucune ligne de retenue. Cliquez sur « + Add Line ».") }}</td>
											</tr>
											<tr v-for="(r, idx) in doc.lines" :key="r.name || idx" class="hover:bg-blue-50/30">
												<td class="py-2 px-3"><textarea v-model="r.operation_nature" :disabled="is_readonly" rows="2" class="rs-cell-inp resize-none"></textarea></td>
												<td class="py-2 px-2"><input v-model.number="r.amount_ht" :disabled="is_readonly" type="number" step="0.001" class="rs-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-2 px-2"><input v-model.number="r.tva_due" :disabled="is_readonly" type="number" step="0.001" class="rs-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-2 px-2"><input v-model.number="r.amount_ttc" :disabled="is_readonly" type="number" step="0.001" class="rs-cell-inp text-right font-mono font-medium bg-gray-100" /></td>
												<td class="py-2 px-2"><input v-model.number="r.tva_rs" :disabled="is_readonly" type="number" step="0.001" class="rs-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-2 px-2"><input v-model.number="r.rs_rate" :disabled="is_readonly" type="number" step="0.1" class="rs-cell-inp text-right font-mono bg-gray-100" /></td>
												<td class="py-2 px-2"><input v-model.number="r.rs_amount" :disabled="is_readonly" type="number" step="0.001" class="rs-cell-inp text-right font-mono font-semibold text-amber-700 bg-amber-50 border border-amber-200" /></td>
												<td class="py-2 px-2"><input v-model.number="r.amount_served" :disabled="is_readonly" type="number" step="0.001" class="rs-cell-inp text-right font-mono font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200" /></td>
												<td v-if="!is_readonly" class="py-2 px-1 text-center whitespace-nowrap">
													<button type="button" class="text-[10px] text-blue-600 hover:underline mr-1" title="Recalculer" @click.stop="auto_compute_row(r)">=</button>
													<button type="button" class="text-gray-300 hover:text-red-500" @click.stop="remove_rs_line(idx)">✕</button>
												</td>
											</tr>
										</tbody>
									</table>
								</div>

								<div class="p-4 bg-gray-50/70 border-t border-gray-200 grid grid-cols-1 sm:grid-cols-3 gap-3">
									<div class="bg-white border border-gray-200 rounded-lg p-3">
										<div class="text-[10.5px] text-gray-500 uppercase font-medium">Total TTC (Base RS)</div>
										<div class="font-mono text-base font-bold text-gray-900 mt-0.5">{{ fmtTN(calc.sumTtc) }}</div>
									</div>
									<div class="bg-white border border-amber-200 rounded-lg p-3">
										<div class="text-[10.5px] text-amber-700 uppercase font-medium">Montant de la Retenue</div>
										<div class="font-mono text-base font-bold text-amber-700 mt-0.5">{{ fmtTN(calc.sumRs) }}</div>
									</div>
									<div class="bg-white border border-emerald-200 rounded-lg p-3">
										<div class="text-[10.5px] text-emerald-700 uppercase font-medium">Montant Servi (Net)</div>
										<div class="font-mono text-base font-bold text-emerald-700 mt-0.5">{{ fmtTN(calc.sumServi) }}</div>
									</div>
								</div>

								<div class="px-4 pb-4 bg-gray-50/70 space-y-1.5">
									<div v-for="rule in validation_checks" :key="rule.label" class="flex items-center justify-between text-[11px] px-2.5 py-1.5 rounded border" :class="rule.ok ? 'bg-emerald-50 text-emerald-800 border-emerald-200/70' : 'bg-amber-50 text-amber-800 border-amber-200'">
										<span class="font-medium">{{ rule.ok ? "✓" : "⚠" }} {{ rule.label }}</span>
										<span class="font-mono text-[10.5px]">{{ rule.detail }}</span>
									</div>
								</div>
							</div>

							<!-- QR & Description -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4 grid grid-cols-1 sm:grid-cols-3 gap-3.5">
								<div class="rs-field-card rounded-lg border border-transparent p-1 -m-1" :class="{ 'is-active': active_field === 'qr_code' }" data-field="qr_code" @click="select_field('qr_code')">
									<label class="rs-label"><span>QR Authentification TEJ</span><span class="text-[9.5px] text-emerald-700 bg-emerald-50 px-1 rounded">verified</span></label>
									<select v-model="doc.qr_present" :disabled="is_readonly" class="rs-input text-xs">
										<option value="Present (Bottom-Left)">Présent (Bas-gauche)</option>
										<option value="Missing">Absent / Illisible</option>
									</select>
								</div>
								<div class="sm:col-span-2">
									<label class="rs-label"><span>Description (ERPNext)</span></label>
									<input v-model="doc.description" :disabled="is_readonly" class="rs-input text-xs" type="text" />
								</div>
							</div>
						</div>

						<!-- TAB 2: STRUCTURE & VLM RULES -->
						<div v-show="active_tab === 'schema'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-3 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between flex-wrap gap-2">
									<div>
										<h2 class="text-sm font-semibold text-gray-900">How VLM / OCR Distinguishes RS Achat</h2>
										<p class="text-[11.5px] text-gray-500">Critical when a single PDF bundles RS + Lettre de Change + Avoir.</p>
									</div>
									<span class="text-[10.5px] font-mono bg-blue-50 text-blue-700 border border-blue-200 px-2 py-0.5 rounded-full">Classifier Rules</span>
								</div>
								<div class="p-4 grid grid-cols-1 md:grid-cols-2 gap-3">
									<div class="p-3 rounded-lg bg-emerald-50/70 border border-emerald-200">
										<div class="text-[11px] font-semibold uppercase tracking-wide text-emerald-800 mb-1.5">Positive Signals (Page = RS Achat)</div>
										<ul class="text-xs text-emerald-950 space-y-1 list-disc pl-4">
											<li>Header: <strong>MINISTERE DES FINANCES / CERTIFICAT DE RETENUE A LA SOURCE</strong></li>
											<li>UUID field labeled <strong>Référence</strong> + <strong>Numéro chez le déclarant</strong></li>
											<li>Exact two-party sections: <strong>Payeur</strong> &amp; <strong>Bénéficiaire</strong></li>
											<li>Columns: <strong>Taux de la retenue</strong>, <strong>Montant de la retenue</strong>, <strong>Montant servi</strong></li>
											<li>Bottom-left <strong>QR code</strong> from TEJ platform</li>
										</ul>
									</div>
									<div class="p-3 rounded-lg bg-amber-50/70 border border-amber-200">
										<div class="text-[11px] font-semibold uppercase tracking-wide text-amber-800 mb-1.5">Reject / Route Elsewhere</div>
										<ul class="text-xs text-amber-950 space-y-1 list-disc pl-4">
											<li><strong>Facture Achat</strong>: has item rows (Qté × PU), Remise, DC, and Droit de Timbre (1,000)</li>
											<li><strong>Lettre de Change (Traite)</strong>: contains "Lettre de Change / كمبيالة", RIB, Échéance</li>
											<li><strong>Avoir (Credit Note)</strong>: title "Avoir No ...", credit refund wording</li>
											<li><strong>RS Vente</strong>: same TEJ layout, but <strong>Bénéficiaire MF == Our Company MF</strong></li>
										</ul>
									</div>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-3 bg-gray-50/80 border-b border-gray-200 flex items-center justify-between flex-wrap gap-2">
									<div>
										<h2 class="text-sm font-semibold text-gray-900">RS Achat Field Schema &amp; Anchors</h2>
										<p class="text-[11.5px] text-gray-500">Click any row to highlight its exact zone on the PDF preview.</p>
									</div>
									<button type="button" class="text-xs font-medium px-2.5 py-1.5 rounded-md bg-[#2490ef] hover:bg-blue-600 text-white" @click="add_field_open = !add_field_open">+ Add Field Rule</button>
								</div>
								<div v-if="add_field_open" class="p-4 bg-blue-50/60 border-b border-blue-100 grid grid-cols-1 sm:grid-cols-5 gap-2">
									<input v-model="new_field.field" class="rs-input bg-white border-gray-300 font-mono text-xs" placeholder="fieldname" />
									<input v-model="new_field.label" class="rs-input bg-white border-gray-300 text-xs" placeholder="Label" />
									<select v-model="new_field.type" class="rs-input bg-white border-gray-300 text-xs">
										<option value="Data">Data</option><option value="Date">Date</option><option value="Float">Float</option><option value="Percent">Percent</option><option value="Link">Link</option>
									</select>
									<input v-model="new_field.anchor" class="rs-input bg-white border-gray-300 text-xs" placeholder="VLM Anchor / Hint" />
									<button type="button" class="bg-gray-900 hover:bg-gray-800 text-white text-xs font-medium rounded-md px-3 py-1.5" @click="save_new_field_rule">Save Rule</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[640px]">
										<thead>
											<tr class="bg-gray-50 text-[10.5px] uppercase tracking-wider text-gray-500 border-b border-gray-200">
												<th class="py-2 px-3">Fieldname</th><th class="py-2 px-2">Label</th><th class="py-2 px-2">Type</th><th class="py-2 px-2 text-center">Req.</th><th class="py-2 px-2">VLM / OCR Anchor</th><th class="py-2 px-3">Validation / Logic</th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-for="s in schema_fields" :key="s.field" class="cursor-pointer hover:bg-gray-50 transition" :class="{ 'bg-blue-50': active_field === s.field }" @click="on_schema_row_click(s.field)">
												<td class="py-2 px-3 font-mono font-medium text-blue-700">{{ s.field }}</td>
												<td class="py-2 px-2 font-medium text-gray-800">{{ s.label }}</td>
												<td class="py-2 px-2"><span class="text-[10px] font-mono bg-gray-100 text-gray-700 px-1.5 py-0.5 rounded">{{ s.type }}</span></td>
												<td class="py-2 px-2 text-center"><span :class="s.required ? 'text-red-600 font-bold' : 'text-gray-300'">{{ s.required ? "●" : "○" }}</span></td>
												<td class="py-2 px-2 text-gray-600">{{ s.anchor }}</td>
												<td class="py-2 px-3 font-mono text-[10.5px] text-emerald-700">{{ s.rule }}</td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4">
								<h3 class="text-xs font-semibold uppercase tracking-wide text-gray-700 mb-3">RS Math &amp; Direction Logic (Post-OCR)</h3>
								<div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs font-mono">
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">01.</span> total_ttc = montant_ht + tva_due</div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">02.</span> rs_expected = trunc(total_ttc * taux_rs/100, 3)</div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">03.</span> montant_servi = total_ttc - rs_amount - tva_rs</div>
									<div class="p-2.5 rounded-lg bg-gray-50 border border-gray-200"><span class="text-gray-400">04.</span> if payeur.mf == company.mf → <span class="text-emerald-600">RS Achat</span></div>
								</div>
							</div>
						</div>

						<!-- TAB 3: JSON & PROMPT -->
						<div v-show="active_tab === 'json'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-900 text-gray-100 flex items-center justify-between gap-2">
									<div class="flex items-center gap-2 text-xs font-mono"><span class="w-2 h-2 rounded-full bg-emerald-400"></span><span>rs_achat_schema.json</span></div>
									<button type="button" class="text-[11px] font-medium px-2.5 py-1 rounded bg-white/10 hover:bg-white/20 text-white" @click="copy_text(json_text, 'JSON')">Copy JSON</button>
								</div>
								<pre class="p-4 bg-[#0f172a] text-slate-200 text-[11.5px] font-mono overflow-x-auto max-h-[380px] leading-relaxed m-0">{{ json_text }}</pre>
							</div>
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between gap-2">
									<span class="text-xs font-semibold text-gray-800">VLM / OCR Extraction Prompt (Multi-page Safe)</span>
									<button type="button" class="text-[11px] font-medium px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-gray-700" @click="copy_text(prompt_text, 'Prompt')">Copy Prompt</button>
								</div>
								<pre class="p-4 bg-gray-50/60 text-gray-700 text-[11.5px] font-mono whitespace-pre-wrap leading-relaxed m-0">{{ prompt_text }}</pre>
							</div>
						</div>

						<!-- TAB 4: ÉCRITURE & LETTRAGE -->
						<div v-show="active_tab === 'od'">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="RS"
								tiers-title="Fournisseurs (401*)"
								:preview-lines="rs_preview_lines"
								:prechecks="rs_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '')"
								@open-entry="open_entry_action"
								@view-entry="view_entry_action"
							/>
						</div>
					</div>
				</section>
			</main>
		</template>

		<!-- ═══ RIGHT-SIDE PDF ENGINE PREVIEW PANE (opened from List View) ═══ -->
		<div v-if="preview_open" class="fixed inset-0 z-[1050] flex justify-end">
			<div class="fixed inset-0 bg-slate-900/35 backdrop-blur-[1px]" @click="preview_open = false"></div>
			<aside class="relative z-10 w-full max-w-[760px] h-full bg-white shadow-2xl border-l border-gray-300 flex flex-col">
				<div class="px-4 py-3 bg-white border-b border-gray-200 flex items-center justify-between gap-2 shrink-0">
					<div class="min-w-0">
						<div class="text-sm font-semibold text-gray-900 truncate">{{ __("Aperçu RS Achat — Print Designer") }}</div>
						<div class="text-[11px] text-gray-500 truncate">{{ preview_engine || preview_filename }}</div>
					</div>
					<div class="flex items-center gap-1.5 shrink-0">
						<select v-if="preview_templates.length" v-model="preview_template" class="text-xs bg-gray-100 border border-gray-200 rounded-md px-2 py-1 max-w-[180px]" @change="refresh_preview(preview_template)">
							<option v-for="t in preview_templates" :key="t.name" :value="t.name">{{ t.label }}</option>
						</select>
						<button type="button" class="text-[11px] font-medium px-2 py-1 rounded border" :class="preview_view === 'pdf' ? 'bg-gray-900 text-white border-gray-900' : 'bg-white text-gray-700 border-gray-200'" @click="preview_view = 'pdf'">PDF</button>
						<button type="button" class="text-[11px] font-medium px-2 py-1 rounded border" :class="preview_view === 'html' ? 'bg-gray-900 text-white border-gray-900' : 'bg-white text-gray-700 border-gray-200'" @click="preview_view = 'html'">HTML</button>
						<button type="button" class="text-xs font-medium px-2 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-gray-700" :disabled="preview_loading" @click="refresh_preview()">{{ __("Actualiser") }}</button>
						<button v-if="preview_pdf_url" type="button" class="text-xs font-medium px-2.5 py-1 rounded bg-[#2490ef] hover:bg-blue-600 text-white" @click="download_preview_pdf">{{ __("Télécharger") }}</button>
						<button v-else-if="preview_html" type="button" class="text-xs font-medium px-2.5 py-1 rounded bg-[#2490ef] hover:bg-blue-600 text-white" @click="print_preview_html">{{ __("Imprimer / PDF") }}</button>
						<button type="button" class="p-1.5 rounded hover:bg-gray-100 text-gray-500 text-sm leading-none" @click="preview_open = false">✕</button>
					</div>
				</div>
				<div class="flex-1 min-h-0 bg-[#e5e7eb] p-3 flex flex-col gap-2">
					<div v-if="preview_pdf_warning && !preview_loading && !preview_error" class="px-3 py-1.5 rounded-md bg-amber-50 border border-amber-200 text-[11px] text-amber-800 shrink-0">
						{{ __("Mode HTML actif (moteur PDF Chromium indisponible) : ") }}{{ preview_pdf_warning }}
					</div>
					<div v-if="preview_loading" class="m-auto bg-white border border-gray-200 rounded-lg px-5 py-3 text-xs text-gray-600 shadow-sm">{{ __("Génération de l'aperçu RS Achat...") }}</div>
					<div v-else-if="preview_error" class="m-auto max-w-md bg-red-50 border border-red-200 rounded-lg p-4 text-xs text-red-700">{{ preview_error }}</div>
					<iframe v-else-if="preview_view === 'pdf' && preview_pdf_url" :src="preview_pdf_url" class="w-full h-full bg-white rounded-md shadow border border-gray-300" title="RS PDF Preview"></iframe>
					<iframe v-else-if="preview_html" ref="preview_iframe_ref" :srcdoc="preview_html" class="w-full h-full bg-white rounded-md shadow border border-gray-300" title="RS HTML Preview"></iframe>
				</div>
			</aside>
		</div>
		<SaisieEcritureDrawer
			:open="entry_drawer_open"
			:source-doctype="DOCTYPE"
			:source-name="entry_drawer_name || doc.name || ''"
			:suggested-lines="entry_drawer_name === doc.name ? rs_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.rs-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.rs-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 10px; font-size: 13px; color: #111827; transition: background-color 0.15s ease, border-color 0.15s ease, box-shadow 0.15s ease; }
.rs-input:hover:not(:disabled) { background: #eceef1; border-color: #d1d5db; }
.rs-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.rs-input:disabled { opacity: 0.78; cursor: default; }
.rs-label { display: flex; align-items: center; justify-content: space-between; font-size: 11.5px; font-weight: 500; color: #4b5563; margin-bottom: 4px; }
.rs-chip-blue { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 9.5px; color: #2563eb; background: #eff6ff; padding: 1px 4px; border-radius: 4px; }
.rs-field-card { transition: border-color 0.15s ease, background-color 0.15s ease, box-shadow 0.15s ease; }
.rs-field-card.is-active { border-color: #2490ef !important; background: #f0f7ff !important; box-shadow: 0 0 0 2px rgba(36, 144, 239, 0.15); }
.rs-cell-inp { width: 100%; background: transparent; border-radius: 4px; padding: 3px 5px; font-size: 11px; color: #111827; border: 1px solid transparent; }
.rs-cell-inp:focus { outline: none; background: #fff; border-color: #2490ef; }

.rs-island.is-dark,
:global([data-theme="dark"] .rs-island) {
	background: #171717 !important;
	color: #f8f8f8 !important;
	color-scheme: dark;
}
.rs-island.is-dark :deep(.bg-white),
:global([data-theme="dark"] .rs-island .bg-white) {
	background-color: #1f1f1f !important;
}
.rs-island.is-dark :deep(.bg-white\/80),
:global([data-theme="dark"] .rs-island .bg-white\/80) {
	background-color: rgba(31, 31, 31, 0.92) !important;
}
.rs-island.is-dark :deep(.bg-gray-50),
.rs-island.is-dark :deep(.bg-gray-50\/80),
.rs-island.is-dark :deep(.bg-gray-50\/70),
.rs-island.is-dark :deep(.bg-gray-50\/60),
.rs-island.is-dark :deep(.bg-gray-50\/50),
.rs-island.is-dark :deep(.bg-\[\#f8f9fb\]),
.rs-island.is-dark :deep(.bg-\[\#f4f5f7\]),
.rs-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .rs-island .bg-gray-50),
:global([data-theme="dark"] .rs-island .bg-gray-50\/80),
:global([data-theme="dark"] .rs-island .bg-gray-50\/70),
:global([data-theme="dark"] .rs-island .bg-gray-50\/60),
:global([data-theme="dark"] .rs-island .bg-gray-50\/50),
:global([data-theme="dark"] .rs-island .bg-\[\#f8f9fb\]),
:global([data-theme="dark"] .rs-island .bg-\[\#f4f5f7\]),
:global([data-theme="dark"] .rs-island .bg-\[\#f5f6f8\]) {
	background-color: #1a1a1a !important;
}
.rs-island.is-dark :deep(.bg-\[\#e9edf2\]),
.rs-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .rs-island .bg-\[\#e9edf2\]),
:global([data-theme="dark"] .rs-island .bg-gray-100) {
	background-color: #242424 !important;
}
.rs-island.is-dark :deep(.bg-gray-200),
:global([data-theme="dark"] .rs-island .bg-gray-200) {
	background-color: #2e2e2e !important;
}
.rs-island.is-dark :deep(.bg-blue-50),
.rs-island.is-dark :deep(.bg-blue-50\/40),
.rs-island.is-dark :deep(.bg-blue-50\/30),
.rs-island.is-dark :deep(.bg-blue-50\/25),
.rs-island.is-dark :deep(.bg-blue-100),
.rs-island.is-dark :deep(.rs-chip-blue),
:global([data-theme="dark"] .rs-island .bg-blue-50),
:global([data-theme="dark"] .rs-island .bg-blue-50\/40),
:global([data-theme="dark"] .rs-island .bg-blue-50\/30),
:global([data-theme="dark"] .rs-island .bg-blue-50\/25),
:global([data-theme="dark"] .rs-island .bg-blue-100),
:global([data-theme="dark"] .rs-island .rs-chip-blue) {
	background-color: rgba(37, 99, 235, 0.18) !important;
}
.rs-island.is-dark :deep(.bg-emerald-50),
.rs-island.is-dark :deep(.bg-emerald-50\/40),
.rs-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .rs-island .bg-emerald-50),
:global([data-theme="dark"] .rs-island .bg-emerald-50\/40),
:global([data-theme="dark"] .rs-island .bg-emerald-100) {
	background-color: rgba(5, 150, 105, 0.18) !important;
}
.rs-island.is-dark :deep(.bg-amber-50),
.rs-island.is-dark :deep(.bg-amber-50\/70),
.rs-island.is-dark :deep(.bg-amber-50\/40),
.rs-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .rs-island .bg-amber-50),
:global([data-theme="dark"] .rs-island .bg-amber-50\/70),
:global([data-theme="dark"] .rs-island .bg-amber-50\/40),
:global([data-theme="dark"] .rs-island .bg-amber-100) {
	background-color: rgba(217, 119, 6, 0.18) !important;
}
.rs-island.is-dark :deep(.bg-violet-50),
:global([data-theme="dark"] .rs-island .bg-violet-50) {
	background-color: rgba(139, 92, 246, 0.18) !important;
}
.rs-island.is-dark :deep(.bg-cyan-50),
:global([data-theme="dark"] .rs-island .bg-cyan-50) {
	background-color: rgba(6, 182, 212, 0.18) !important;
}
.rs-island.is-dark :deep(.bg-rose-50),
.rs-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .rs-island .bg-rose-50),
:global([data-theme="dark"] .rs-island .bg-red-50) {
	background-color: rgba(225, 29, 72, 0.18) !important;
}
.rs-island.is-dark :deep(.rs-field-card.is-active),
:global([data-theme="dark"] .rs-island .rs-field-card.is-active) {
	background-color: rgba(36, 144, 239, 0.12) !important;
	border-color: #2490ef !important;
}
.rs-island.is-dark :deep(.border-gray-300),
.rs-island.is-dark :deep(.border-gray-200),
.rs-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .rs-island .border-gray-300),
:global([data-theme="dark"] .rs-island .border-gray-200),
:global([data-theme="dark"] .rs-island .border-gray-100) {
	border-color: #383838 !important;
}
.rs-island.is-dark :deep(.border-blue-200),
:global([data-theme="dark"] .rs-island .border-blue-200) {
	border-color: rgba(59, 130, 246, 0.35) !important;
}
.rs-island.is-dark :deep(.border-emerald-200),
.rs-island.is-dark :deep(.border-emerald-200\/70),
:global([data-theme="dark"] .rs-island .border-emerald-200),
:global([data-theme="dark"] .rs-island .border-emerald-200\/70) {
	border-color: rgba(16, 185, 129, 0.35) !important;
}
.rs-island.is-dark :deep(.border-amber-200),
:global([data-theme="dark"] .rs-island .border-amber-200) {
	border-color: rgba(245, 158, 11, 0.35) !important;
}
.rs-island.is-dark :deep(.border-violet-200),
:global([data-theme="dark"] .rs-island .border-violet-200) {
	border-color: rgba(139, 92, 246, 0.35) !important;
}
.rs-island.is-dark :deep(.border-cyan-200),
:global([data-theme="dark"] .rs-island .border-cyan-200) {
	border-color: rgba(6, 182, 212, 0.35) !important;
}
.rs-island.is-dark :deep(.border-rose-200),
.rs-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .rs-island .border-rose-200),
:global([data-theme="dark"] .rs-island .border-red-200) {
	border-color: rgba(244, 63, 94, 0.35) !important;
}
.rs-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.rs-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rs-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rs-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) {
	border-color: #2c2c2c !important;
}
.rs-island.is-dark :deep(.text-gray-900),
.rs-island.is-dark :deep(.text-gray-800),
.rs-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .rs-island .text-gray-900),
:global([data-theme="dark"] .rs-island .text-gray-800),
:global([data-theme="dark"] .rs-island .text-gray-700) {
	color: #f3f3f3 !important;
}
.rs-island.is-dark :deep(.text-gray-600),
.rs-island.is-dark :deep(.text-gray-500),
.rs-island.is-dark :deep(.text-gray-400),
.rs-island.is-dark :deep(.rs-label),
:global([data-theme="dark"] .rs-island .text-gray-600),
:global([data-theme="dark"] .rs-island .text-gray-500),
:global([data-theme="dark"] .rs-island .text-gray-400),
:global([data-theme="dark"] .rs-island .rs-label) {
	color: #a3a3a3 !important;
}
.rs-island.is-dark :deep(.text-blue-900),
.rs-island.is-dark :deep(.text-blue-800),
.rs-island.is-dark :deep(.text-blue-700),
.rs-island.is-dark :deep(.text-blue-600),
.rs-island.is-dark :deep(.rs-chip-blue),
:global([data-theme="dark"] .rs-island .text-blue-900),
:global([data-theme="dark"] .rs-island .text-blue-800),
:global([data-theme="dark"] .rs-island .text-blue-700),
:global([data-theme="dark"] .rs-island .text-blue-600),
:global([data-theme="dark"] .rs-island .rs-chip-blue) {
	color: #93c5fd !important;
}
.rs-island.is-dark :deep(.text-amber-900),
.rs-island.is-dark :deep(.text-amber-800),
.rs-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .rs-island .text-amber-900),
:global([data-theme="dark"] .rs-island .text-amber-800),
:global([data-theme="dark"] .rs-island .text-amber-700) {
	color: #fcd34d !important;
}
.rs-island.is-dark :deep(.text-emerald-900),
.rs-island.is-dark :deep(.text-emerald-800),
.rs-island.is-dark :deep(.text-emerald-700),
.rs-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .rs-island .text-emerald-900),
:global([data-theme="dark"] .rs-island .text-emerald-800),
:global([data-theme="dark"] .rs-island .text-emerald-700),
:global([data-theme="dark"] .rs-island .text-emerald-600) {
	color: #6ee7b7 !important;
}
.rs-island.is-dark :deep(.text-violet-700),
:global([data-theme="dark"] .rs-island .text-violet-700) {
	color: #c4b5fd !important;
}
.rs-island.is-dark :deep(.text-cyan-700),
:global([data-theme="dark"] .rs-island .text-cyan-700) {
	color: #67e8f9 !important;
}
.rs-island.is-dark :deep(.text-rose-700),
.rs-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .rs-island .text-rose-700),
:global([data-theme="dark"] .rs-island .text-red-700) {
	color: #fda4af !important;
}
.rs-island.is-dark :deep(input),
.rs-island.is-dark :deep(select),
.rs-island.is-dark :deep(textarea),
:global([data-theme="dark"] .rs-island input),
:global([data-theme="dark"] .rs-island select),
:global([data-theme="dark"] .rs-island textarea) {
	background-color: #242424 !important;
	border-color: #3e3e3e !important;
	color: #f8f8f8 !important;
	color-scheme: dark;
}
.rs-island.is-dark :deep(.rs-cell-inp),
:global([data-theme="dark"] .rs-island .rs-cell-inp) {
	background-color: transparent !important;
	border-color: transparent !important;
	color: #f3f3f3 !important;
}
.rs-island.is-dark :deep(.rs-cell-inp:focus),
:global([data-theme="dark"] .rs-island .rs-cell-inp:focus) {
	background-color: #262626 !important;
	border-color: #2490ef !important;
}
.rs-island.is-dark :deep(tr:hover),
:global([data-theme="dark"] .rs-island tr:hover) {
	background-color: #262626 !important;
}
.rs-island.is-dark :deep(.hover\:bg-gray-50:hover),
.rs-island.is-dark :deep(.hover\:bg-gray-100:hover),
.rs-island.is-dark :deep(.hover\:bg-blue-50:hover),
.rs-island.is-dark :deep(.hover\:bg-blue-50\/40:hover),
.rs-island.is-dark :deep(.hover\:bg-blue-50\/30:hover),
:global([data-theme="dark"] .rs-island .hover\:bg-gray-50:hover),
:global([data-theme="dark"] .rs-island .hover\:bg-gray-100:hover),
:global([data-theme="dark"] .rs-island .hover\:bg-blue-50:hover),
:global([data-theme="dark"] .rs-island .hover\:bg-blue-50\/40:hover),
:global([data-theme="dark"] .rs-island .hover\:bg-blue-50\/30:hover) {
	background-color: #292929 !important;
}
</style>

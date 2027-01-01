<!-- Facture Vente — Frappe UI split-view OCR/VLM Studio island page.
     Customer 411*, Journal VT, Entreprise émettrice, dynamic TVA ventilation,
     Timbre fiscal, native Frappe Desk header only, Espresso light/dark theme,
     and shared Écriture & Lettrage tab. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "Facture Vente";
const TITLE = "Facture Vente";
const PAGE_SIZE = 50;
const EXTRACT_API = "erpnext.custom_modules.facturation.doctype.facture_vente.facture_vente.extract_invoice_data";

const frappe = window.frappe;
const __ = window.__;
const host = useHost();
const is_dark = computed(
	() => host?.theme === "dark" || document.documentElement.getAttribute("data-theme") === "dark"
);

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const render_error = ref(null);
onErrorCaptured((err, _inst, info) => {
	render_error.value = `${err?.message || String(err)} (${info})`;
	return false;
});

function flt(v) {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
}
function round3(v) {
	return Math.round(flt(v) * 1000) / 1000;
}
function fmt3(v) {
	const n = round3(v);
	const [i, d] = Math.abs(n).toFixed(3).split(".");
	return `${n < -0.0004 ? "−" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
}
function extract_error(err) {
	if (!err) return __("Erreur inconnue.");
	if (typeof err === "string") return err;
	if (err._server_messages) {
		try {
			const arr = JSON.parse(err._server_messages);
			return arr.map((m) => { try { return JSON.parse(m).message; } catch { return m; } }).join(" ");
		} catch { /* fall through */ }
	}
	return err.message || err.exception || String(err);
}
function toast(msg, indicator = "green") {
	frappe.show_alert({ message: msg, indicator });
}
async function copy_text(txt, label) {
	try {
		await navigator.clipboard.writeText(txt);
		toast(__("{0} copié.", [label]), "blue");
	} catch {
		const ta = document.createElement("textarea");
		ta.value = txt;
		ta.style.position = "fixed";
		ta.style.opacity = "0";
		document.body.appendChild(ta);
		ta.select();
		try { document.execCommand("copy"); toast(__("{0} copié.", [label]), "blue"); }
		finally { document.body.removeChild(ta); }
	}
}

const context_obj = () => window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
const has_context = computed(() => {
	const ctx = context_obj() || {};
	return Boolean(ctx.entreprise && ctx.exercice);
});
const context_headline = computed(() => {
	const ctx = context_obj() || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice].filter(Boolean).join(" · ");
});

// Active Entreprise info for emitter prefill
const company_info = reactive({ name: "", raison_sociale: "", matricule_fiscal: "", numero_rne: "" });
async function load_company_info() {
	const ctx = context_obj() || {};
	if (!ctx.entreprise) return;
	if (company_info.name === ctx.entreprise && company_info.raison_sociale) return;
	try {
		const e = await frappe.xcall("frappe.client.get", { doctype: "Entreprise", name: ctx.entreprise });
		Object.assign(company_info, {
			name: e.name || ctx.entreprise,
			raison_sociale: e.raison_sociale || ctx.entreprise_label || ctx.entreprise,
			matricule_fiscal: e.matricule_fiscal || "",
			numero_rne: e.numero_rne || "",
		});
	} catch {
		Object.assign(company_info, {
			name: ctx.entreprise,
			raison_sociale: ctx.entreprise_label || ctx.entreprise,
			matricule_fiscal: "",
			numero_rne: "",
		});
	}
}

const mode = ref("list");
const is_readonly = computed(() => mode.value === "inspect");
const show_viewer = ref(true);
const active_tab = ref("form"); // form | schema | json | od
const active_field = ref("");
const active_hint = ref("");
const uploading = ref(false);
const scanning = ref(false);
const saving = ref(false);

// ── List state & KPIs ────────────────────────────────────────────────────────
const list_loading = ref(false);
const rows = ref([]);
const total_count = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");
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
async function create_releve_vente() {
	if (!selected_names.value.length) return;
	creating_releve.value = true;
	try {
		const res = await frappe.xcall(
			"erpnext.custom_modules.facturation.releve_from_invoices.create_releve_vente_from_invoices",
			{ invoice_names: selected_names.value }
		);
		selected_names.value = [];
		frappe.show_alert({
			message: __("Relevé Vente {0} créé ({1} facture(s)).", [res.mvt || res.name, res.row_count]),
			indicator: "green",
		});
		frappe.set_route("releve-vente-view", "modify", res.name);
	} catch (e) {
		frappe.msgprint({ title: __("Erreur"), message: e?.message || String(e), indicator: "red" });
	} finally {
		creating_releve.value = false;
	}
}

const list_kpis = computed(() => {
	let ht = 0;
	let tva = 0;
	let ttc = 0;
	for (const r of rows.value) {
		ht += flt(r.total_net_ht);
		tva += flt(r.total_tva);
		ttc += flt(r.total_ttc);
	}
	return { ht: round3(ht), tva: round3(tva), ttc: round3(ttc) };
});

async function load_list() {
	if (!has_context.value) return;
	const ctx = context_obj();
	list_loading.value = true;
	try {
		const filters = [
			["entreprise", "=", ctx.entreprise],
			["exercice", "=", ctx.exercice],
		];
		if (list_status.value !== "all") filters.push(["status", "=", list_status.value]);
		const q = list_search.value.trim();
		const or_filters = q
			? [
					["name", "like", `%${q}%`],
					["customer", "like", `%${q}%`],
					["client_code", "like", `%${q}%`],
					["client_name", "like", `%${q}%`],
					["client_mf", "like", `%${q}%`],
					["reference_number", "like", `%${q}%`],
					["mvt", "like", `%${q}%`],
					["file_name", "like", `%${q}%`],
			  ]
			: undefined;
		rows.value =
			(await frappe.xcall("frappe.client.get_list", {
				doctype: DOCTYPE,
				filters,
				or_filters,
				fields: [
					"name",
					"mvt",
					"customer",
					"client_code",
					"client_name",
					"client_mf",
					"posting_date",
					"reference_number",
					"file_name",
					"total_net_ht",
					"total_tva",
					"total_ttc",
					"status",
					"ocr_status",
					"entry_status",
					"entry_doctype",
					"entry",
				],
				order_by: "modified desc",
				limit_start: (page.value - 1) * PAGE_SIZE,
				limit_page_length: PAGE_SIZE,
			})) || [];
		const counted = await frappe.xcall("frappe.client.get_list", {
			doctype: DOCTYPE,
			filters,
			or_filters,
			fields: ["name"],
			limit_page_length: 0,
		});
		total_count.value = (counted || []).length;
	} finally {
		list_loading.value = false;
	}
}

// ── Document state ───────────────────────────────────────────────────────────
function make_empty_item() {
	return { ref: "", designation: "", unit: "", qty: 1, pu_brut: 0, rem_pct: 0, net_ht: 0, tva_pct: 19, total_ttc: 0 };
}

function empty_doc() {
	const today = frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10);
	const ctx = context_obj() || {};
	return {
		name: "",
		mvt: "",
		journal: "VT",
		entreprise: ctx.entreprise || "",
		exercice: ctx.exercice || "",
		file_name: "",
		posting_date: today,
		due_date: "",
		transfer_date: "",
		reference_number: "",
		nbc_numero: "",
		attachment: "",
		status: "Pending",
		enterprise_name: company_info.raison_sociale || ctx.entreprise_label || "",
		enterprise_mf: company_info.matricule_fiscal || "",
		enterprise_rc: company_info.numero_rne || "",
		enterprise_tel: "",
		enterprise_email: "",
		customer: "",
		client_code: "",
		client_name: "",
		client_mf: "",
		client_address: "",
		items: [],
		payment_mode: "",
		taxes: [],
		amount_words: "",
		total_brut_ht: 0,
		total_remise: 0,
		total_net_ht: 0,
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
	};
}

const doc = reactive(empty_doc());
const ocr_boxes = ref([]);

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

function recompute_item(row) {
	const brut = flt(row.qty) * flt(row.pu_brut);
	const net = brut * (1 - flt(row.rem_pct) / 100);
	const ttc = net * (1 + flt(row.tva_pct) / 100);
	row.net_ht = round3(net);
	row.total_ttc = round3(ttc);
}

function add_item() {
	doc.items.push(make_empty_item());
}
function remove_item(idx) {
	doc.items.splice(idx, 1);
}

const calc = computed(() => {
	const timbre = round3(doc.timbre_fiscal);
	if (doc.items.length) {
		let brut = 0;
		let remise = 0;
		let ht = 0;
		let tva = 0;
		const byRate = {};
		for (const l of doc.items) {
			const b = flt(l.qty) * flt(l.pu_brut);
			const r = b * (flt(l.rem_pct) / 100);
			const n = b - r;
			const tv = n * (flt(l.tva_pct) / 100);
			brut += b;
			remise += r;
			ht += n;
			tva += tv;
			const rk = flt(l.tva_pct).toFixed(0);
			if (!byRate[rk]) byRate[rk] = { rate: flt(l.tva_pct), base: 0, tax: 0 };
			byRate[rk].base += n;
			byRate[rk].tax += tv;
		}
		brut = round3(brut);
		remise = round3(remise);
		ht = round3(ht);
		tva = round3(tva);
		const ttc = round3(ht + tva + timbre);
		const tva_buckets = Object.values(byRate)
			.sort((a, b) => a.rate - b.rate)
			.map((b) => ({ rate: b.rate, base: round3(b.base), tax: round3(b.tax) }));
		const math_ok = Math.abs(brut - remise - ht) <= 0.002 && Math.abs(ht + tva + timbre - ttc) <= 0.002;
		return { brut, remise, ht, tva, timbre, ttc, tva_buckets, math_ok };
	}

	const brut = round3(doc.total_brut_ht);
	const remise = round3(doc.total_remise);
	const ht = round3(doc.total_net_ht);
	const tva = round3(doc.total_tva);
	const ttc = round3(doc.total_ttc || (ht + tva + (ht || tva ? timbre : 0)));
	const tva_buckets = (doc.taxes || []).map((t) => ({
		rate: flt(t.rate),
		base: round3(t.base_amount),
		tax: round3(t.tax_amount),
	}));
	const math_ok = !ttc || Math.abs(ht + tva + (ht || tva ? timbre : 0) - ttc) <= 0.002;
	return { brut, remise, ht, tva, timbre, ttc, tva_buckets, math_ok };
});

const status_badge = computed(() => {
	if (doc.entry_status === "Comptabilisee") {
		return { label: __("VT Validée"), tone: "ok" };
	}
	if (doc.ocr_status === "Termine") {
		const conf = Math.round(flt(doc.ocr_confidence));
		const mathLabel = calc.value.math_ok ? "Math OK" : "Écart";
		return {
			label: conf ? `OCR Traité · ${conf}% · ${mathLabel}` : `OCR Traité · ${mathLabel}`,
			tone: calc.value.math_ok ? "ok" : "warn",
		};
	}
	if (doc.ocr_status === "En cours" || scanning.value) return { label: "OCR En cours…", tone: "info" };
	if (doc.ocr_status === "Echec") return { label: "OCR Échec", tone: "err" };
	return { label: calc.value.ttc > 0 ? (calc.value.math_ok ? "Math OK" : "Écart Math") : "OCR Non traité", tone: calc.value.ttc > 0 ? (calc.value.math_ok ? "ok" : "warn") : "neutral" };
});

// ── Customer autocomplete ────────────────────────────────────────────────────
const customer_options = ref([]);
const customer_dropdown = ref(false);
let customer_timer = null;

async function search_customers(q = "") {
	const res = await frappe.xcall("frappe.client.get_list", {
		doctype: "Customer",
		filters: q ? [["customer_name", "like", `%${q}%`]] : undefined,
		fields: ["name", "customer_name", "tax_id"],
		order_by: "customer_name asc",
		limit_page_length: 25,
	});
	customer_options.value = res || [];
}
function on_customer_focus() {
	if (is_readonly.value) return;
	customer_dropdown.value = true;
	search_customers(doc.customer || "");
}
function on_customer_input() {
	clearTimeout(customer_timer);
	customer_timer = setTimeout(() => search_customers(doc.customer || ""), 160);
}
function on_customer_blur() {
	setTimeout(() => { customer_dropdown.value = false; }, 160);
}
function pick_customer(opt) {
	doc.customer = opt.name;
	if (!doc.client_name) doc.client_name = opt.customer_name || opt.name;
	if (!doc.client_mf && opt.tax_id) doc.client_mf = opt.tax_id;
	customer_dropdown.value = false;
}

// ── File Upload & AI Re-scan (wired to FacturePdfViewer) ─────────────────────
async function handle_file_upload(file) {
	if (!file) return;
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
		toast(__("Facture jointe avec succès."), "green");
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		uploading.value = false;
	}
}

function handle_remove_file() {
	doc.attachment = "";
	doc.file_name = "";
}

async function rescan_ocr() {
	if (!doc.attachment) {
		toast(__("Joignez d'abord un PDF ou une image."), "orange");
		return;
	}
	scanning.value = true;
	try {
		const res = await frappe.xcall(EXTRACT_API, { attachment: doc.attachment });
		if (!res || !res.success) {
			doc.ocr_status = "Echec";
			toast(res?.error || __("Échec de l'extraction OCR/VLM."), "red");
			return;
		}
		const d = res.data || {};
		if (d.posting_date) doc.posting_date = d.posting_date;
		if (d.due_date) doc.due_date = d.due_date;
		if (d.reference_number) doc.reference_number = d.reference_number;
		if (d.enterprise) {
			const e = d.enterprise;
			if (e.name && !doc.enterprise_name) doc.enterprise_name = e.name;
			if (e.mf && !doc.enterprise_mf) doc.enterprise_mf = e.mf;
			if (e.rc && !doc.enterprise_rc) doc.enterprise_rc = e.rc;
			if (e.tel && !doc.enterprise_tel) doc.enterprise_tel = e.tel;
			if (e.email && !doc.enterprise_email) doc.enterprise_email = e.email;
		}
		if (d.client) {
			const c = d.client;
			if (c.code) doc.client_code = c.code;
			if (c.name) doc.client_name = c.name;
			if (c.mf) doc.client_mf = c.mf;
			if (c.address) doc.client_address = c.address;
			if (c.nbc) doc.nbc_numero = c.nbc;
		}
		if (Array.isArray(d.lines) && d.lines.length) {
			doc.items = d.lines.map((l) => {
				const row = {
					ref: l.code_art || l.ref || "",
					designation: l.designation || l.desc || __("Article"),
					unit: l.unit || "",
					qty: flt(l.qty) || 1,
					pu_brut: flt(l.pu_ht ?? l.pu_brut ?? l.pu),
					rem_pct: flt(l.remise_pct ?? l.rem_pct ?? l.rem),
					net_ht: 0,
					tva_pct: l.tva_pct !== undefined ? flt(l.tva_pct) : 19,
					total_ttc: 0,
				};
				recompute_item(row);
				return row;
			});
		}
		if (d.totals && d.totals.timbre_fiscal !== undefined) {
			doc.timbre_fiscal = flt(d.totals.timbre_fiscal);
		}
		doc.ocr_raw_json = JSON.stringify(d.raw || d, null, 2);
		doc.ocr_status = "Termine";
		toast(__("Extraction VLM terminée — vérifiez les données avant d'enregistrer."), "green");
	} catch (err) {
		doc.ocr_status = "Echec";
		toast(extract_error(err), "red");
	} finally {
		scanning.value = false;
	}
}

// ── Schema & VLM tab (all 15 fields + add-field builder) ─────────────────────
const schema_fields = ref([
	{ key: "enterprise_name", type: "Data", rule: "En-tête émetteur (ex: SOMEB)", req: true },
	{ key: "enterprise_mf", type: "Data", rule: "MF de l’entreprise émettrice", req: true },
	{ key: "invoice_number", type: "Data", rule: 'Après "B.L FACTURE N°"', req: true },
	{ key: "invoice_date", type: "Date", rule: 'Après "DATE" (JJ/MM/AAAA)', req: true },
	{ key: "client_code", type: "Data", rule: 'Code numérique après "Client :" (ex: 4112766)', req: true },
	{ key: "client_name", type: "Data", rule: "Raison sociale client après code", req: true },
	{ key: "client_mf", type: "Data", rule: 'Après "Mat.Fiscal"', req: true },
	{ key: "client_address", type: "Data", rule: 'Après "Adresse :"', req: false },
	{ key: "lines", type: "Table", rule: "code, designation, qty, pu_ht, rem_pct, tva_pct, total_ht", req: true },
	{ key: "total_brut", type: "Currency (TND)", rule: "TOTAL avant remise", req: true },
	{ key: "total_remise", type: "Currency (TND)", rule: "REMISE totale", req: false },
	{ key: "total_ht", type: "Currency (TND)", rule: "Total HT net après remise", req: true },
	{ key: "tva_amount", type: "Currency (TND)", rule: "TVA collectée (ventilation 7/13/19%)", req: true },
	{ key: "timbre_fiscal", type: "Currency (TND)", rule: "Timbre fiscal (défaut 1,000 TND)", req: true },
	{ key: "net_a_payer", type: "Currency (TND)", rule: "HT + TVA + Timbre", req: true },
]);

const add_field_open = ref(false);
const new_field = reactive({ key: "", type: "Data", rule: "" });
function save_new_field() {
	const k = new_field.key.trim().toLowerCase().replace(/\s+/g, "_");
	if (!k) { toast(__("Saisissez une clé JSON."), "orange"); return; }
	schema_fields.value.push({ key: k, type: new_field.type, rule: new_field.rule.trim() || __("Personnalisé"), req: false });
	new_field.key = "";
	new_field.rule = "";
	add_field_open.value = false;
	toast(__('Champ "{0}" ajouté.', [k]), "green");
}
function select_field(fieldName) {
	active_field.value = fieldName || "";
	const m = schema_fields.value.find((f) => f.key === fieldName);
	active_hint.value = m ? `${m.key} (${m.type}) — ${m.rule}` : "";
}

// ── Prompt & Live JSON ───────────────────────────────────────────────────────
const prompt_text = `Tu es un extracteur comptable tunisien expert des Factures de Vente (B.L FACTURE).
Extrais uniquement un JSON strict lié à l'entreprise émettrice :
- enterprise: { name, mf, rc, address, tel, email }
- invoice: { number, date (YYYY-MM-DD), page }
- client: { code, name, mf, address, nbc }
- lines: [{ code_art, designation, qty, pu_ht, tva_pct, remise_pct, total_ht }]
- totals: { total_brut, remise, total_ht, base_tva_19, tva_19, timbre_fiscal, net_a_payer }
Vérifie : total_ht = sum(qty * pu_ht * (1 - remise_pct/100)) et net_a_payer = total_ht + tva + timbre_fiscal.`;

const json_text = computed(() => {
	const c = calc.value;
	return JSON.stringify(
		{
			doctype: DOCTYPE,
			name: doc.name || null,
			enterprise: {
				name: doc.enterprise_name,
				mf: doc.enterprise_mf,
				rc: doc.enterprise_rc,
				tel: doc.enterprise_tel,
				email: doc.enterprise_email,
			},
			invoice: {
				number: doc.reference_number,
				date: doc.posting_date,
				due_date: doc.due_date || null,
			},
			client: {
				customer: doc.customer || null,
				code: doc.client_code,
				name: doc.client_name,
				mf: doc.client_mf,
				address: doc.client_address,
				nbc: doc.nbc_numero || null,
			},
			lines: doc.items.map((l) => ({
				code: l.ref,
				desc: l.designation,
				unit: l.unit,
				qty: flt(l.qty),
				pu: round3(l.pu_brut),
				rem: flt(l.rem_pct),
				tva: flt(l.tva_pct),
				net_ht: round3(flt(l.qty) * flt(l.pu_brut) * (1 - flt(l.rem_pct) / 100)),
			})),
			totals: {
				total_brut: c.brut,
				remise: c.remise,
				total_ht: c.ht,
				tva_buckets: c.tva_buckets,
				tva: c.tva,
				timbre_fiscal: c.timbre,
				net_a_payer: c.ttc,
			},
		},
		null,
		2
	);
});

// ── Écriture VT preview ──────────────────────────────────────────────────────
const fv_preview_lines = computed(() => {
	const c = calc.value;
	if (c.ttc <= 0 && c.ht <= 0) return [];
	const ref_no = doc.reference_number || doc.name || "";
	const cli_code = doc.client_code || "411*";
	const cli = doc.client_name || doc.customer || "Client";
	const out = [{ account: `${cli_code} · ${cli}`, libelle: `Fact. Vente ${ref_no}`, debit: c.ttc, credit: 0, tone: "accent" }];
	if (c.ht) out.push({ account: "707000 · Ventes de marchandises", libelle: `Fact. Vente ${ref_no}`, debit: 0, credit: c.ht });
	if (c.tva_buckets.length) {
		for (const b of c.tva_buckets) {
			if (b.tax > 0) out.push({ account: `436710 · TVA collectée ${b.rate}%`, libelle: `TVA sur Fact. ${ref_no}`, debit: 0, credit: b.tax });
		}
	} else if (c.tva) {
		out.push({ account: "436710 · TVA collectée", libelle: `TVA sur Fact. ${ref_no}`, debit: 0, credit: c.tva });
	}
	if (c.timbre) out.push({ account: "437100 · Timbre fiscal", libelle: `Timbre Fact. ${ref_no}`, debit: 0, credit: c.timbre });
	return out;
});

const fv_prechecks = computed(() => [
	{ label: __("Client (411*)"), value: doc.client_name || doc.customer || __("À sélectionner"), tone: doc.customer ? "accent" : "warn" },
	{ label: __("Matricule Fiscal"), value: doc.client_mf || __("Non renseigné"), tone: doc.client_mf ? "ok" : "warn" },
	{ label: __("Net à payer TTC"), value: `${fmt3(calc.value.ttc)} TND`, tone: "ok" },
]);

// ── CRUD ─────────────────────────────────────────────────────────────────────
function populate_doc(d) {
	const base = empty_doc();
	Object.assign(doc, base, {
		name: d.name || "",
		mvt: d.mvt || "",
		journal: d.journal || "VT",
		entreprise: d.entreprise || base.entreprise,
		exercice: d.exercice || base.exercice,
		file_name: d.file_name || "",
		posting_date: d.posting_date || base.posting_date,
		due_date: d.due_date || "",
		transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "",
		nbc_numero: d.nbc_numero || "",
		attachment: d.attachment || "",
		status: d.status || "Pending",
		enterprise_name: d.enterprise_name || base.enterprise_name,
		enterprise_mf: d.enterprise_mf || base.enterprise_mf,
		enterprise_rc: d.enterprise_rc || base.enterprise_rc,
		enterprise_tel: d.enterprise_tel || "",
		enterprise_email: d.enterprise_email || "",
		customer: d.customer || "",
		client_code: d.client_code || "",
		client_name: d.client_name || "",
		client_mf: d.client_mf || "",
		client_address: d.client_address || "",
		payment_mode: d.payment_mode || "",
		amount_words: d.amount_words || "",
		total_brut_ht: flt(d.total_brut_ht),
		total_remise: flt(d.total_remise),
		total_net_ht: flt(d.total_net_ht),
		total_tva_base: flt(d.total_tva_base),
		total_tva: flt(d.total_tva),
		timbre_fiscal: d.timbre_fiscal !== undefined && d.timbre_fiscal !== null ? flt(d.timbre_fiscal) : 1.0,
		total_ttc: flt(d.total_ttc),
		description: d.description || "",
		entry_doctype: d.entry_doctype || "",
		entry: d.entry || "",
		ocr_status: d.ocr_status || "Non traite",
		ocr_confidence: flt(d.ocr_confidence),
		entry_status: d.entry_status || "Non saisie",
		ocr_boxes_json: d.ocr_boxes_json || "",
		ocr_raw_json: d.ocr_raw_json || "",
	});
	doc.items = Array.isArray(d.items)
		? d.items.map((r) => ({
				ref: r.ref || "",
				designation: r.designation || "",
				unit: r.unit || "",
				qty: flt(r.qty) || 1,
				pu_brut: flt(r.pu_brut),
				rem_pct: flt(r.rem_pct),
				net_ht: flt(r.net_ht),
				tva_pct: r.tva_pct !== undefined && r.tva_pct !== null ? flt(r.tva_pct) : 19,
				total_ttc: flt(r.total_ttc),
		  }))
		: [];
	doc.taxes = Array.isArray(d.taxes) ? d.taxes : [];
	ocr_boxes.value = parse_boxes(d.ocr_boxes_json);
}

async function open_doc(name, view_mode = "inspect") {
	await load_company_info();
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	populate_doc(d);
	mode.value = view_mode;
	active_tab.value = "form";
	update_title();
	nextTick(sync_desk_buttons);
}

async function open_new() {
	await load_company_info();
	Object.assign(doc, empty_doc());
	ocr_boxes.value = [];
	mode.value = "creation";
	active_tab.value = "form";
	update_title();
	nextTick(sync_desk_buttons);
}

function back_to_list() {
	mode.value = "list";
	update_title();
	nextTick(sync_desk_buttons);
	load_list();
}

async function save_doc() {
	if (saving.value) return;
	if (!doc.customer?.trim()) {
		toast(__("Sélectionnez un client."), "orange");
		active_tab.value = "form";
		return;
	}
	if (!doc.posting_date) {
		toast(__("La date pièce est obligatoire."), "orange");
		active_tab.value = "form";
		return;
	}
	saving.value = true;
	try {
		const ctx = context_obj() || {};
		const clean_items = doc.items
			.filter((l) => (l.designation || "").trim() || (l.ref || "").trim() || flt(l.pu_brut) > 0)
			.map((l) => {
				recompute_item(l);
				return {
					ref: l.ref || "",
					designation: (l.designation || "").trim() || l.ref || __("Article"),
					unit: l.unit || "",
					qty: flt(l.qty) || 1,
					pu_brut: round3(l.pu_brut),
					rem_pct: flt(l.rem_pct),
					net_ht: round3(l.net_ht),
					tva_pct: flt(l.tva_pct),
					total_ttc: round3(l.total_ttc),
				};
			});

		const c = calc.value;
		const payload = {
			doctype: DOCTYPE,
			entreprise: doc.entreprise || ctx.entreprise,
			exercice: doc.exercice || ctx.exercice,
			file_name: doc.file_name,
			posting_date: doc.posting_date,
			due_date: doc.due_date || null,
			transfer_date: doc.transfer_date || null,
			reference_number: doc.reference_number,
			nbc_numero: doc.nbc_numero,
			attachment: doc.attachment,
			status: doc.status,
			enterprise_name: doc.enterprise_name,
			enterprise_mf: doc.enterprise_mf,
			enterprise_rc: doc.enterprise_rc,
			enterprise_tel: doc.enterprise_tel,
			enterprise_email: doc.enterprise_email,
			customer: doc.customer,
			client_code: doc.client_code,
			client_name: doc.client_name,
			client_mf: doc.client_mf,
			client_address: doc.client_address,
			items: clean_items,
			payment_mode: doc.payment_mode,
			amount_words: doc.amount_words,
			total_brut_ht: c.brut,
			total_remise: c.remise,
			total_net_ht: c.ht,
			total_tva_base: c.ht,
			total_tva: c.tva,
			timbre_fiscal: c.timbre,
			total_ttc: c.ttc,
			description: doc.description,
			ocr_boxes_json: doc.ocr_boxes_json,
			ocr_raw_json: doc.ocr_raw_json,
		};
		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		toast(__("Facture Vente enregistrée."), "green");
		await open_doc(saved.name, "modify");
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		saving.value = false;
	}
}

function delete_doc() {
	if (!doc.name) return;
	frappe.confirm(__("Supprimer {0} ?", [doc.name]), async () => {
		await frappe.xcall("frappe.client.delete", { doctype: DOCTYPE, name: doc.name });
		toast(__("Document supprimé."), "blue");
		back_to_list();
	});
}

function verify_math() {
	const c = calc.value;
	toast(
		c.math_ok
			? __("Calcul vérifié : Brut {0} − Remise {1} = HT {2} · TTC {3} TND", [fmt3(c.brut), fmt3(c.remise), fmt3(c.ht), fmt3(c.ttc)])
			: __("Écart détecté : HT {0} + TVA {1} + Timbre {2} ≠ TTC {3} TND", [fmt3(c.ht), fmt3(c.tva), fmt3(c.timbre), fmt3(c.ttc)]),
		c.math_ok ? "green" : "orange"
	);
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
function view_entry_action() { window.erpnext?.facturation?.view_entry?.({ entry_doctype: doc.entry_doctype, entry: doc.entry }); }

// ── Native Frappe Desk Header Buttons ────────────────────────────────────────
function get_desk_page() { return window.frappe?.get_current_page?.() || window.cur_page?.page?.page || null; }
function clear_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}
function sync_desk_buttons() {
	if (window.frappe?.get_route?.()?.[0] !== "facture-vente-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;

	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouvelle Facture Vente"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => {
		show_viewer.value = !show_viewer.value;
		nextTick(sync_desk_buttons);
	});
	if (doc.attachment && !is_readonly.value) {
		p.add_inner_button(__("Re-scanner OCR"), () => rescan_ocr());
	}
	p.add_inner_button(__("Verify Math"), () => verify_math());
	p.add_inner_button(__("Saisie écriture"), () => open_entry_action(doc.name));
	if (doc.entry) p.add_inner_button(__("Voir l'écriture"), () => view_entry_action());
	p.add_inner_button(__("Export JSON"), () => { copy_text(json_text.value, "JSON"); active_tab.value = "json"; });
	if (doc.name && mode.value !== "inspect") p.add_inner_button(__("Supprimer"), () => delete_doc());
	if (mode.value === "inspect") p.set_primary_action(__("Modifier"), () => { mode.value = "modify"; nextTick(sync_desk_buttons); });
	else p.set_primary_action(__("Enregistrer"), () => save_doc());
}

function update_title() {
	const base = mode.value === "list" ? __(TITLE) : `${__(TITLE)} / ${doc.name || __("Nouveau")}`;
	emit("title", [base, context_headline.value].filter(Boolean).join(" · "));
}

watch([has_context, mode, show_viewer, () => doc.attachment], () => nextTick(sync_desk_buttons));

function handle_route() {
	const r = props.route || [];
	if (r[0] === "creation") open_new();
	else if (r[0] === "modify" && r[1]) open_doc(r[1], "modify");
	else if (r[0] === "inspect" && r[1]) open_doc(r[1], "inspect");
	else if (r[0]) open_doc(r[0], "inspect");
	else back_to_list();
}

onMounted(() => {
	load_company_info();
	update_title();
	handle_route();
	sync_desk_buttons();
	window.$(document).on("axeane-context-changed.fv-island", () => {
		company_info.name = "";
		load_company_info();
		update_title();
		load_list();
	});
	window.$(document).on("page-change.fv-island", () => nextTick(sync_desk_buttons));
});

onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.fv-island");
	window.$(document).off("page-change.fv-island");
});
</script>

<template>
	<div class="fv-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">{{ render_error }}</div>

		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}</div>
		</div>

		<!-- ==================== LIST MODE ==================== -->
		<template v-else-if="mode === 'list'">
			<div class="flex-1 min-h-0 overflow-auto p-4 space-y-4">
				<!-- 4 KPI Cards matching design -->
				<div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
					<div class="fv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Factures Vente") }}</div>
						<div class="font-mono text-lg font-bold text-gray-900 mt-1">{{ total_count }}</div>
					</div>
					<div class="fv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Total HT") }}</div>
						<div class="font-mono text-lg font-bold text-gray-900 mt-1">{{ fmt3(list_kpis.ht) }}</div>
					</div>
					<div class="fv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("TVA collectée") }}</div>
						<div class="font-mono text-lg font-bold text-blue-700 mt-1">{{ fmt3(list_kpis.tva) }}</div>
					</div>
					<div class="fv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Net à payer (TTC)") }}</div>
						<div class="font-mono text-lg font-bold text-emerald-700 mt-1">{{ fmt3(list_kpis.ttc) }}</div>
					</div>
				</div>

				<div class="fv-card overflow-hidden">
					<div class="px-4 py-2.5 border-b border-gray-200 bg-gray-50/70 flex items-center gap-2 flex-wrap text-xs">
						<span class="font-semibold text-gray-800 mr-2">{{ __("Factures de vente") }}</span>
						<input v-model="list_search" type="text" class="fv-input !w-64 !py-1.5" :placeholder="__('Rechercher N°, code, client, MF, fichier…')" @keyup.enter="page = 1; load_list()" />
						<select v-model="list_status" class="fv-input !w-36 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Statut : Tous") }}</option>
							<option value="Pending">Pending</option>
							<option value="Processed">Processed</option>
							<option value="Rejected">Rejected</option>
						</select>
						<Button
						v-if="selected_names.length"
						variant="solid"
						:loading="creating_releve"
						:label="__('Créer Relevé Vente ({0})', [selected_names.length])"
						@click="create_releve_vente"
					/>
					<Button
						v-if="selected_names.length"
						variant="outline"
						:label="__('AI & OCR ({0})', [selected_names.length])"
						@click="open_ai_ocr_selected"
					/>
					<span class="ml-auto text-gray-500 font-mono text-[11px]">{{ total_count }} {{ __("facture(s)") }}</span>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="bg-white border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
									<th class="px-3 py-2.5 w-9" @click.stop>
										<input type="checkbox" :checked="all_selected" @change="toggle_all" />
									</th>
									<th class="px-4 py-2.5">{{ __("N° Facture") }}</th>
									<th class="px-4 py-2.5">{{ __("Code Client") }}</th>
									<th class="px-4 py-2.5">{{ __("Client") }}</th>
									<th class="px-4 py-2.5">{{ __("MF Client") }}</th>
									<th class="px-4 py-2.5">{{ __("Date") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("HT") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("TVA") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("Net TTC") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Statut") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-gray-100">
								<tr v-if="list_loading"><td colspan="11" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td></tr>
								<tr v-else-if="!rows.length"><td colspan="11" class="px-4 py-10 text-center text-gray-400">{{ __("Aucune Facture Vente pour ce contexte.") }}</td></tr>
								<tr v-for="r in rows" :key="r.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_doc(r.name, 'inspect')">
									<td class="px-3 py-2.5 w-9" @click.stop>
										<input type="checkbox" :checked="selected_names.includes(r.name)" @change="toggle_row(r.name)" />
									</td>
									<td class="px-4 py-2.5 font-mono font-semibold text-[#2490ef]">{{ r.reference_number || r.name }}</td>
									<td class="px-4 py-2.5 font-mono font-semibold text-gray-700">{{ r.client_code || "—" }}</td>
									<td class="px-4 py-2.5 font-semibold text-gray-900">{{ r.client_name || r.customer || "—" }}</td>
									<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.client_mf || "—" }}</td>
									<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.posting_date || "—" }}</td>
									<td class="px-4 py-2.5 text-right font-mono">{{ fmt3(r.total_net_ht) }}</td>
									<td class="px-4 py-2.5 text-right font-mono">{{ fmt3(r.total_tva) }}</td>
									<td class="px-4 py-2.5 text-right font-mono font-bold text-emerald-700">{{ fmt3(r.total_ttc) }}</td>
									<td class="px-4 py-2.5 text-center">
										<span
											class="px-2 py-0.5 rounded-full text-[10.5px] font-semibold border"
											:class="r.entry_status === 'Comptabilisee'
												? 'bg-emerald-50 text-emerald-700 border-emerald-200'
												: r.status === 'Rejected'
													? 'bg-red-50 text-red-700 border-red-200'
													: 'bg-amber-50 text-amber-800 border-amber-200'"
										>{{ r.entry_status === 'Comptabilisee' ? __("VT Générée") : (r.status || "Pending") }}</span>
									</td>
									<td class="px-4 py-2.5 text-right" @click.stop>
										<button type="button" class="px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-xs font-medium" @click="open_doc(r.name, 'modify')">{{ __("Modifier") }}</button>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</template>

		<!-- ==================== SPLIT-VIEW STUDIO ==================== -->
		<template v-else>
			<main class="flex-1 min-h-0 grid" :class="show_viewer ? 'grid-cols-1 lg:grid-cols-12' : 'grid-cols-1'">
				<!-- LEFT: PDF PREVIEW (fixed props/events matching facture_pdf_viewer.vue) -->
				<section v-show="show_viewer" class="lg:col-span-5 min-h-0 border-r border-gray-200 bg-white overflow-hidden flex flex-col">
					<FacturePdfViewer
						:file-url="doc.attachment"
						:docname="doc.name"
						:boxes="ocr_boxes"
						:active-field="active_field"
						:active-hint="active_hint"
						:readonly="is_readonly"
						:uploading="uploading"
						@select-field="select_field"
						@upload-file="handle_file_upload"
						@remove-file="handle_remove_file"
					/>
				</section>

				<!-- RIGHT: FORM & OCR STUDIO -->
				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<!-- Tabs Bar -->
					<div class="bg-white border-b border-gray-200 px-3 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'form'">{{ __("Données extraites") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'schema'">{{ __("Structure & VLM") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'json'">{{ __("JSON & Prompt") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'od'">{{ __("Écriture VT") }}</button>
						</div>
						<div class="flex items-center gap-2 shrink-0">
							<span v-if="doc.mvt" class="hidden xl:inline font-mono text-[10.5px] text-gray-400">{{ doc.mvt }}</span>
							<span
								class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap"
								:class="status_badge.tone === 'ok'
									? 'bg-emerald-50 text-emerald-700 border-emerald-200'
									: status_badge.tone === 'warn'
										? 'bg-amber-50 text-amber-800 border-amber-200'
										: status_badge.tone === 'err'
											? 'bg-red-50 text-red-700 border-red-200'
											: status_badge.tone === 'info'
												? 'bg-blue-50 text-blue-700 border-blue-200'
												: 'bg-gray-50 text-gray-600 border-gray-200'"
							>
								<span class="w-1.5 h-1.5 rounded-full" :class="status_badge.tone === 'ok' ? 'bg-emerald-500' : status_badge.tone === 'warn' ? 'bg-amber-500' : status_badge.tone === 'err' ? 'bg-red-500' : status_badge.tone === 'info' ? 'bg-blue-500' : 'bg-gray-400'"></span>
								{{ status_badge.label }}
							</span>
						</div>
					</div>

					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-4 space-y-3.5">
						<!-- ========== TAB 1: DONNÉES EXTRAITES ========== -->
						<div v-show="active_tab === 'form'" class="space-y-3.5">
							<!-- 2-Column Entreprise (Émetteur) & Client (Facturé à) -->
							<div class="grid grid-cols-1 md:grid-cols-2 gap-3">
								<!-- Enterprise Card -->
								<div class="fv-party-ent rounded-xl border border-gray-200 bg-gray-50/50 p-3 space-y-2">
									<div class="flex items-center justify-between">
										<h3 class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Entreprise (Émetteur)") }}</h3>
										<span class="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-gray-200 text-gray-700">{{ __("Liée") }}</span>
									</div>
									<div>
										<label class="fv-label">{{ __("Raison sociale") }}</label>
										<input v-model="doc.enterprise_name" type="text" class="fv-input font-semibold" :disabled="is_readonly" @focus="select_field('enterprise_name')" />
									</div>
									<div class="grid grid-cols-2 gap-2">
										<div>
											<label class="fv-label">{{ __("Matricule Fiscal") }}</label>
											<input v-model="doc.enterprise_mf" type="text" class="fv-input font-mono text-[11px]" :disabled="is_readonly" @focus="select_field('enterprise_mf')" />
										</div>
										<div>
											<label class="fv-label">{{ __("R.C.") }}</label>
											<input v-model="doc.enterprise_rc" type="text" class="fv-input font-mono text-[11px]" :disabled="is_readonly" />
										</div>
									</div>
									<div class="grid grid-cols-2 gap-2">
										<div>
											<label class="fv-label">{{ __("Tél") }}</label>
											<input v-model="doc.enterprise_tel" type="text" class="fv-input font-mono text-[11px]" :disabled="is_readonly" />
										</div>
										<div>
											<label class="fv-label">{{ __("Email") }}</label>
											<input v-model="doc.enterprise_email" type="text" class="fv-input text-[11px]" :disabled="is_readonly" />
										</div>
									</div>
									<div class="grid grid-cols-2 gap-2">
										<div>
											<label class="fv-label">{{ __("Statut") }}</label>
											<select v-model="doc.status" class="fv-input text-[11.5px]" :disabled="is_readonly">
												<option value="Pending">Pending</option>
												<option value="Processed">Processed</option>
												<option value="Rejected">Rejected</option>
											</select>
										</div>
										<div>
											<label class="fv-label">{{ __("Description") }}</label>
											<input v-model="doc.description" type="text" class="fv-input text-[11px]" :disabled="is_readonly" />
										</div>
									</div>
								</div>

								<!-- Client Card -->
								<div class="fv-party-cli rounded-xl border border-blue-200 bg-blue-50/25 p-3 space-y-2">
									<div class="flex items-center justify-between">
										<h3 class="text-[11px] font-bold uppercase tracking-wide text-blue-800">{{ __("Client (Facturé à)") }}</h3>
										<span class="text-[10px] font-mono font-semibold px-1.5 py-0.5 rounded bg-blue-100 text-blue-800">411*</span>
									</div>
									<div class="relative">
										<label class="fv-label">{{ __("Client ERPNext") }} *</label>
										<input v-model="doc.customer" type="text" class="fv-input font-semibold" :disabled="is_readonly" :placeholder="__('Rechercher un client…')" @focus="on_customer_focus" @input="on_customer_input" @blur="on_customer_blur" />
										<div v-if="customer_dropdown && customer_options.length" class="fv-dropdown absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
											<button v-for="opt in customer_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex items-center justify-between gap-2" @mousedown.prevent="pick_customer(opt)">
												<span class="font-medium text-gray-900 truncate">{{ opt.customer_name || opt.name }}</span>
												<span class="font-mono text-[10px] text-gray-400 shrink-0">{{ opt.tax_id || opt.name }}</span>
											</button>
										</div>
									</div>
									<div class="grid grid-cols-3 gap-2">
										<div>
											<label class="fv-label">{{ __("Code Client") }}</label>
											<input v-model="doc.client_code" type="text" class="fv-input font-mono font-bold text-blue-700" :disabled="is_readonly" placeholder="4112766" @focus="select_field('client_code')" />
										</div>
										<div class="col-span-2">
											<label class="fv-label">{{ __("Nom Client") }}</label>
											<input v-model="doc.client_name" type="text" class="fv-input font-semibold" :disabled="is_readonly" @focus="select_field('client_name')" />
										</div>
									</div>
									<div class="grid grid-cols-2 gap-2">
										<div>
											<label class="fv-label">{{ __("Matricule Fiscal") }}</label>
											<input v-model="doc.client_mf" type="text" class="fv-input font-mono text-[11px]" :disabled="is_readonly" @focus="select_field('client_mf')" />
										</div>
										<div>
											<label class="fv-label">{{ __("Adresse") }}</label>
											<input v-model="doc.client_address" type="text" class="fv-input text-[11px]" :disabled="is_readonly" @focus="select_field('client_address')" />
										</div>
									</div>
									<div class="grid grid-cols-3 gap-2">
										<div>
											<label class="fv-label">{{ __("N° B.L Facture") }}</label>
											<input v-model="doc.reference_number" type="text" class="fv-input font-mono font-semibold" :disabled="is_readonly" @focus="select_field('invoice_number')" />
										</div>
										<div>
											<label class="fv-label">{{ __("Date") }} *</label>
											<input v-model="doc.posting_date" type="date" class="fv-input font-mono text-[11px]" :disabled="is_readonly" @focus="select_field('invoice_date')" />
										</div>
										<div>
											<label class="fv-label">{{ __("N° B.C.") }}</label>
											<input v-model="doc.nbc_numero" type="text" class="fv-input font-mono text-[11px]" :disabled="is_readonly" />
										</div>
									</div>
								</div>
							</div>

							<!-- Lines Table Card -->
							<div class="fv-card overflow-hidden">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Lignes articles") }}</span>
									<button v-if="!is_readonly" type="button" class="px-2.5 py-1 rounded-md bg-gray-900 hover:bg-gray-800 text-white text-[11px] font-semibold" @click="add_item">+ {{ __("Ligne") }}</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[660px]">
										<thead>
											<tr class="bg-white border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
												<th class="px-2.5 py-2 w-[90px]">{{ __("Code Art") }}</th>
												<th class="px-2.5 py-2 min-w-[165px]">{{ __("Désignation") }}</th>
												<th class="px-2.5 py-2 w-[68px] text-right">{{ __("Qté") }}</th>
												<th class="px-2.5 py-2 w-[84px] text-right">{{ __("P.U.") }}</th>
												<th class="px-2.5 py-2 w-[62px] text-right">REM%</th>
												<th class="px-2.5 py-2 w-[62px] text-right">TVA%</th>
												<th class="px-2.5 py-2 w-[92px] text-right">{{ __("Net HT") }}</th>
												<th v-if="!is_readonly" class="px-2 py-2 w-[32px]"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!doc.items.length"><td :colspan="is_readonly ? 7 : 8" class="px-3 py-5 text-center text-gray-400">{{ __("Ajoutez une ligne ou lancez Re-scanner OCR pour extraire les articles.") }}</td></tr>
											<tr v-for="(l, idx) in doc.items" :key="idx" class="hover:bg-blue-50/30">
												<td class="px-2 py-1.5"><input v-model="l.ref" type="text" class="fv-cell-inp font-mono" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model="l.designation" type="text" class="fv-cell-inp" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.qty" type="number" step="0.01" class="fv-cell-inp font-mono text-right" :disabled="is_readonly" @input="recompute_item(l)" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.pu_brut" type="number" step="0.001" class="fv-cell-inp font-mono text-right" :disabled="is_readonly" @input="recompute_item(l)" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.rem_pct" type="number" step="0.5" class="fv-cell-inp font-mono text-right" :disabled="is_readonly" @input="recompute_item(l)" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.tva_pct" type="number" step="1" class="fv-cell-inp font-mono text-right" :disabled="is_readonly" @input="recompute_item(l)" /></td>
												<td class="px-2.5 py-1.5 text-right font-mono font-semibold text-gray-900">{{ fmt3(flt(l.qty) * flt(l.pu_brut) * (1 - flt(l.rem_pct) / 100)) }}</td>
												<td v-if="!is_readonly" class="px-1.5 py-1.5 text-center">
													<button type="button" class="text-gray-400 hover:text-rose-600 font-bold" @click="remove_item(idx)">×</button>
												</td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>

							<!-- Totals & Ventilation TVA (2-Column) -->
							<div class="grid grid-cols-1 md:grid-cols-2 gap-3">
								<!-- Ventilation TVA & Timbre -->
								<div class="fv-party-ent rounded-xl border border-gray-200 bg-gray-50/50 p-3 space-y-2 text-xs">
									<div class="text-[11px] font-bold uppercase tracking-wide text-gray-600">{{ __("Ventilation TVA") }}</div>
									<template v-if="calc.tva_buckets.length">
										<div v-for="b in calc.tva_buckets" :key="b.rate" class="space-y-1">
											<div class="flex justify-between font-mono">
												<span class="text-gray-600 font-sans">Base TVA {{ b.rate }}%</span>
												<span class="font-semibold">{{ fmt3(b.base) }}</span>
											</div>
											<div class="flex justify-between font-mono">
												<span class="text-gray-600 font-sans">Montant TVA {{ b.rate }}%</span>
												<span class="font-semibold">{{ fmt3(b.tax) }}</span>
											</div>
										</div>
									</template>
									<div v-else class="text-gray-400 text-[11px]">{{ __("Aucune ligne TVA") }}</div>
									<div class="pt-2 border-t border-gray-200 flex items-center justify-between gap-2">
										<label class="text-[11px] text-gray-600 font-medium">{{ __("Timbre fiscal (TND)") }}</label>
										<input v-model.number="doc.timbre_fiscal" type="number" step="0.001" class="fv-input !w-24 !py-1 font-mono font-semibold text-right" :disabled="is_readonly" />
									</div>
									<div class="flex items-center justify-between gap-2">
										<label class="text-[11px] text-gray-600 font-medium">{{ __("Mode de règlement") }}</label>
										<select v-model="doc.payment_mode" class="fv-input !w-32 !py-1 text-[11px]" :disabled="is_readonly">
											<option value="">—</option>
											<option value="CHEQUE">CHEQUE</option>
											<option value="ESPECE">ESPECE</option>
											<option value="VIREMENT">VIREMENT</option>
											<option value="TRAITE">TRAITE</option>
										</select>
									</div>
								</div>

								<!-- Totals Card -->
								<div class="fv-card p-3 space-y-1.5 text-xs">
									<div class="flex justify-between font-mono"><span class="text-gray-500 font-sans">TOTAL Brut</span><span class="font-semibold">{{ fmt3(calc.brut) }}</span></div>
									<div class="flex justify-between font-mono"><span class="text-gray-500 font-sans">REMISE</span><span class="font-semibold text-rose-700">−{{ fmt3(calc.remise) }}</span></div>
									<div class="flex justify-between font-mono"><span class="text-gray-600 font-sans font-medium">Total HT</span><span class="font-bold">{{ fmt3(calc.ht) }}</span></div>
									<div class="flex justify-between font-mono"><span class="text-gray-500 font-sans">TVA</span><span class="font-semibold">{{ fmt3(calc.tva) }}</span></div>
									<div class="flex justify-between font-mono"><span class="text-gray-500 font-sans">Timbre fiscal</span><span class="font-semibold">{{ fmt3(calc.timbre) }}</span></div>
									<div class="pt-2 border-t border-gray-200 flex justify-between font-mono text-sm">
										<span class="font-bold text-gray-900 font-sans">{{ __("Net à payer") }}</span>
										<span class="font-bold text-emerald-700">{{ fmt3(calc.ttc) }} TND</span>
									</div>
								</div>
							</div>
						</div>

						<!-- ========== TAB 2: STRUCTURE & VLM ========== -->
						<div v-show="active_tab === 'schema'" class="space-y-3">
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div>
									<h3 class="text-xs font-bold text-gray-900">{{ __("Schéma d'extraction VLM") }} — <span class="font-mono text-blue-700">Facture Vente</span></h3>
									<p class="text-[11px] text-gray-500">{{ __("Champs liés à l'entreprise émettrice et aux informations client.") }}</p>
								</div>
								<button type="button" class="px-2.5 py-1.5 rounded-lg bg-gray-900 hover:bg-gray-800 text-white text-[11px] font-semibold" @click="add_field_open = !add_field_open">+ {{ __("Champ") }}</button>
							</div>
							<div v-if="add_field_open" class="fv-party-cli rounded-xl border border-blue-200 bg-blue-50/40 p-3 grid grid-cols-1 sm:grid-cols-4 gap-2 items-end">
								<input v-model="new_field.key" type="text" class="fv-input font-mono text-xs" placeholder="nbc_numero" />
								<select v-model="new_field.type" class="fv-input text-xs">
									<option>Data</option>
									<option>Currency (TND)</option>
									<option>Date</option>
									<option>Table</option>
								</select>
								<input v-model="new_field.rule" type="text" class="fv-input text-xs" :placeholder="__('Règle VLM…')" />
								<button type="button" class="h-[34px] rounded-lg bg-[#2490ef] hover:bg-blue-600 text-white text-xs font-semibold" @click="save_new_field">{{ __("Ajouter") }}</button>
							</div>
							<div class="fv-card overflow-hidden">
								<table class="w-full text-left border-collapse text-xs">
									<thead>
										<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
											<th class="px-3 py-2">{{ __("Champ DocType") }}</th>
											<th class="px-3 py-2">{{ __("Type") }}</th>
											<th class="px-3 py-2">{{ __("Source PDF") }}</th>
											<th class="px-3 py-2 text-center w-[70px]">{{ __("Requis") }}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-gray-100">
										<tr v-for="f in schema_fields" :key="f.key" class="hover:bg-blue-50/40 cursor-pointer" :class="active_field === f.key ? 'bg-blue-50/60' : ''" @click="select_field(f.key)">
											<td class="px-3 py-2 font-mono font-semibold text-blue-700">{{ f.key }}</td>
											<td class="px-3 py-2 text-gray-600">{{ f.type }}</td>
											<td class="px-3 py-2 text-gray-700">{{ f.rule }}</td>
											<td class="px-3 py-2 text-center"><span :class="f.req ? 'text-emerald-600 font-bold' : 'text-gray-400'">{{ f.req ? __("Oui") : __("Non") }}</span></td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>

						<!-- ========== TAB 3: JSON & PROMPT ========== -->
						<div v-show="active_tab === 'json'" class="space-y-3.5">
							<div class="fv-card overflow-hidden">
								<div class="px-3.5 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Prompt Système VLM / OCR (Facture Vente)") }}</span>
									<button type="button" class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold" @click="copy_text(prompt_text, 'Prompt VLM')">{{ __("Copier Prompt") }}</button>
								</div>
								<pre class="p-3.5 text-[11px] font-mono whitespace-pre-wrap leading-relaxed m-0 overflow-x-auto">{{ prompt_text }}</pre>
							</div>
							<div class="fv-card overflow-hidden">
								<div class="px-3.5 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Sortie JSON live") }}</span>
									<button type="button" class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold" @click="copy_text(json_text, 'JSON')">{{ __("Copier JSON") }}</button>
								</div>
								<pre class="p-3.5 text-[11px] font-mono overflow-x-auto m-0 leading-relaxed">{{ json_text }}</pre>
							</div>
						</div>

						<!-- ========== TAB 4: ÉCRITURE VT ========== -->
						<div v-show="active_tab === 'od'">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="VT"
								tiers-title="Clients (411*)"
								:preview-lines="fv_preview_lines"
								:prechecks="fv_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '') + '-' + calc.ttc"
								@open-entry="open_entry_action"
								@view-entry="view_entry_action"
							/>
						</div>
					</div>
				</section>
			</main>
		</template>
		<SaisieEcritureDrawer
			:open="entry_drawer_open"
			:source-doctype="DOCTYPE"
			:source-name="entry_drawer_name || doc.name || ''"
			:suggested-lines="entry_drawer_name === doc.name ? fv_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.fv-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.fv-card { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.fv-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 9px; font-size: 12.5px; color: #111827; transition: border-color .15s ease, box-shadow .15s ease; }
.fv-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.fv-input:disabled { opacity: 0.72; cursor: not-allowed; }
.fv-label { display: flex; font-size: 10.5px; font-weight: 500; color: #4b5563; margin-bottom: 2px; }
.fv-cell-inp { width: 100%; background: transparent; border-radius: 4px; padding: 3px 5px; font-size: 11.5px; border: 1px solid transparent; }
.fv-cell-inp:focus { outline: none; background: #fff; border-color: #2490ef; }

/* Espresso dark mode (deep + global so PDF viewer and child panels inherit) */
.fv-island.is-dark, :global([data-theme="dark"] .fv-island) { background: #171717 !important; color: #f8f8f8 !important; color-scheme: dark; }
.fv-island.is-dark :deep(.fv-card), :global([data-theme="dark"] .fv-island .fv-card) { background: #1f1f1f !important; border-color: #343434 !important; }
.fv-island.is-dark :deep(.bg-white), :global([data-theme="dark"] .fv-island .bg-white) { background-color: #1f1f1f !important; }
.fv-island.is-dark :deep(.bg-white\/80), :global([data-theme="dark"] .fv-island .bg-white\/80) { background-color: rgba(31, 31, 31, 0.92) !important; }
.fv-island.is-dark :deep(.bg-gray-50), .fv-island.is-dark :deep(.bg-gray-50\/70), .fv-island.is-dark :deep(.bg-gray-50\/50),
.fv-island.is-dark :deep(.bg-\[\#f8f9fb\]), .fv-island.is-dark :deep(.bg-\[\#f4f5f7\]), .fv-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .fv-island .bg-gray-50), :global([data-theme="dark"] .fv-island .bg-gray-50\/70), :global([data-theme="dark"] .fv-island .bg-gray-50\/50),
:global([data-theme="dark"] .fv-island .bg-\[\#f8f9fb\]), :global([data-theme="dark"] .fv-island .bg-\[\#f4f5f7\]), :global([data-theme="dark"] .fv-island .bg-\[\#f5f6f8\]) { background-color: #1a1a1a !important; }
.fv-island.is-dark :deep(.bg-\[\#e9edf2\]), .fv-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .fv-island .bg-\[\#e9edf2\]), :global([data-theme="dark"] .fv-island .bg-gray-100) { background-color: #171717 !important; }
.fv-island.is-dark :deep(.bg-gray-200), :global([data-theme="dark"] .fv-island .bg-gray-200) { background-color: #2e2e2e !important; }
.fv-island.is-dark :deep(.bg-blue-50), .fv-island.is-dark :deep(.bg-blue-50\/25), .fv-island.is-dark :deep(.bg-blue-50\/40), .fv-island.is-dark :deep(.bg-blue-100),
:global([data-theme="dark"] .fv-island .bg-blue-50), :global([data-theme="dark"] .fv-island .bg-blue-50\/25), :global([data-theme="dark"] .fv-island .bg-blue-50\/40), :global([data-theme="dark"] .fv-island .bg-blue-100) { background-color: rgba(37, 99, 235, 0.16) !important; }
.fv-island.is-dark :deep(.bg-emerald-50), .fv-island.is-dark :deep(.bg-emerald-50\/40), .fv-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .fv-island .bg-emerald-50), :global([data-theme="dark"] .fv-island .bg-emerald-50\/40), :global([data-theme="dark"] .fv-island .bg-emerald-100) { background-color: rgba(5, 150, 105, 0.16) !important; }
.fv-island.is-dark :deep(.bg-amber-50), .fv-island.is-dark :deep(.bg-amber-50\/40), .fv-island.is-dark :deep(.bg-amber-50\/70), .fv-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .fv-island .bg-amber-50), :global([data-theme="dark"] .fv-island .bg-amber-50\/40), :global([data-theme="dark"] .fv-island .bg-amber-50\/70), :global([data-theme="dark"] .fv-island .bg-amber-100) { background-color: rgba(217, 119, 6, 0.18) !important; }
.fv-island.is-dark :deep(.bg-rose-50), .fv-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .fv-island .bg-rose-50), :global([data-theme="dark"] .fv-island .bg-red-50) { background-color: rgba(225, 29, 72, 0.16) !important; }
.fv-island.is-dark :deep(.fv-info-banner), :global([data-theme="dark"] .fv-island .fv-info-banner) { background: rgba(37, 99, 235, 0.12) !important; border-color: rgba(59, 130, 246, 0.35) !important; color: #bfdbfe !important; }
.fv-island.is-dark :deep(.fv-warn-banner), :global([data-theme="dark"] .fv-island .fv-warn-banner) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; color: #fde68a !important; }
.fv-island.is-dark :deep(.fv-party-payer), .fv-island.is-dark :deep(.fv-party-cli), .fv-island.is-dark :deep(.fv-kpi-blue),
:global([data-theme="dark"] .fv-island .fv-party-payer), :global([data-theme="dark"] .fv-island .fv-party-cli), :global([data-theme="dark"] .fv-island .fv-kpi-blue) { background: rgba(37, 99, 235, 0.09) !important; border-color: rgba(59, 130, 246, 0.3) !important; }
.fv-island.is-dark :deep(.fv-party-benef), .fv-island.is-dark :deep(.fv-party-ent), .fv-island.is-dark :deep(.fv-kpi-neutral),
:global([data-theme="dark"] .fv-island .fv-party-benef), :global([data-theme="dark"] .fv-island .fv-party-ent), :global([data-theme="dark"] .fv-island .fv-kpi-neutral) { background: #1c1c1c !important; border-color: #343434 !important; }
.fv-island.is-dark :deep(.fv-kpi-amber), :global([data-theme="dark"] .fv-island .fv-kpi-amber) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; }
.fv-island.is-dark :deep(.fv-kpi-green), :global([data-theme="dark"] .fv-island .fv-kpi-green) { background: rgba(5, 150, 105, 0.14) !important; border-color: rgba(16, 185, 129, 0.35) !important; }
.fv-island.is-dark :deep(.fv-dropdown), :global([data-theme="dark"] .fv-island .fv-dropdown) { background: #262626 !important; border-color: #3f3f3f !important; }
.fv-island.is-dark :deep(.border-gray-300), .fv-island.is-dark :deep(.border-gray-200), .fv-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .fv-island .border-gray-300), :global([data-theme="dark"] .fv-island .border-gray-200), :global([data-theme="dark"] .fv-island .border-gray-100) { border-color: #383838 !important; }
.fv-island.is-dark :deep(.border-blue-200), :global([data-theme="dark"] .fv-island .border-blue-200) { border-color: rgba(59, 130, 246, 0.35) !important; }
.fv-island.is-dark :deep(.border-emerald-200), :global([data-theme="dark"] .fv-island .border-emerald-200) { border-color: rgba(16, 185, 129, 0.35) !important; }
.fv-island.is-dark :deep(.border-amber-200), :global([data-theme="dark"] .fv-island .border-amber-200) { border-color: rgba(245, 158, 11, 0.35) !important; }
.fv-island.is-dark :deep(.border-rose-200), .fv-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .fv-island .border-rose-200), :global([data-theme="dark"] .fv-island .border-red-200) { border-color: rgba(244, 63, 94, 0.35) !important; }
.fv-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.fv-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .fv-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .fv-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) { border-color: #2c2c2c !important; }
.fv-island.is-dark :deep(.text-gray-900), .fv-island.is-dark :deep(.text-gray-800), .fv-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .fv-island .text-gray-900), :global([data-theme="dark"] .fv-island .text-gray-800), :global([data-theme="dark"] .fv-island .text-gray-700) { color: #f3f3f3 !important; }
.fv-island.is-dark :deep(.text-gray-600), .fv-island.is-dark :deep(.text-gray-500), .fv-island.is-dark :deep(.text-gray-400), .fv-island.is-dark :deep(.fv-label),
:global([data-theme="dark"] .fv-island .text-gray-600), :global([data-theme="dark"] .fv-island .text-gray-500), :global([data-theme="dark"] .fv-island .text-gray-400), :global([data-theme="dark"] .fv-island .fv-label) { color: #a3a3a3 !important; }
.fv-island.is-dark :deep(.text-amber-800), .fv-island.is-dark :deep(.text-amber-900), .fv-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .fv-island .text-amber-800), :global([data-theme="dark"] .fv-island .text-amber-900), :global([data-theme="dark"] .fv-island .text-amber-700) { color: #fcd34d !important; }
.fv-island.is-dark :deep(.text-emerald-700), .fv-island.is-dark :deep(.text-emerald-800), .fv-island.is-dark :deep(.text-emerald-900), .fv-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .fv-island .text-emerald-700), :global([data-theme="dark"] .fv-island .text-emerald-800), :global([data-theme="dark"] .fv-island .text-emerald-900), :global([data-theme="dark"] .fv-island .text-emerald-600) { color: #6ee7b7 !important; }
.fv-island.is-dark :deep(.text-blue-900), .fv-island.is-dark :deep(.text-blue-800), .fv-island.is-dark :deep(.text-blue-700), .fv-island.is-dark :deep(.text-blue-600),
:global([data-theme="dark"] .fv-island .text-blue-900), :global([data-theme="dark"] .fv-island .text-blue-800), :global([data-theme="dark"] .fv-island .text-blue-700), :global([data-theme="dark"] .fv-island .text-blue-600) { color: #93c5fd !important; }
.fv-island.is-dark :deep(.text-rose-700), .fv-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .fv-island .text-rose-700), :global([data-theme="dark"] .fv-island .text-red-700) { color: #fda4af !important; }
.fv-island.is-dark :deep(input), .fv-island.is-dark :deep(select), .fv-island.is-dark :deep(textarea),
:global([data-theme="dark"] .fv-island input), :global([data-theme="dark"] .fv-island select), :global([data-theme="dark"] .fv-island textarea) { background-color: #242424 !important; border-color: #3e3e3e !important; color: #f8f8f8 !important; color-scheme: dark; }
.fv-island.is-dark :deep(.fv-cell), .fv-island.is-dark :deep(.fv-cell-inp),
:global([data-theme="dark"] .fv-island .fv-cell), :global([data-theme="dark"] .fv-island .fv-cell-inp) { background-color: transparent !important; border-color: transparent !important; color: #f3f3f3 !important; }
.fv-island.is-dark :deep(.fv-cell:focus), .fv-island.is-dark :deep(.fv-cell-inp:focus),
:global([data-theme="dark"] .fv-island .fv-cell:focus), :global([data-theme="dark"] .fv-island .fv-cell-inp:focus) { background-color: #262626 !important; border-color: #2490ef !important; }
.fv-island.is-dark :deep(tr:hover), :global([data-theme="dark"] .fv-island tr:hover) { background-color: #262626 !important; }
.fv-island.is-dark :deep(.hover\:bg-gray-50:hover), .fv-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .fv-island .hover\:bg-gray-50:hover), :global([data-theme="dark"] .fv-island .hover\:bg-gray-100:hover) { background-color: #292929 !important; }
</style>

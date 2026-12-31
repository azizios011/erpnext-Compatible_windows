<!-- RS Vente — Frappe UI split-view OCR/VLM Studio island page for Tunisian TEJ
     withholding certificates received from clients (Payeur = Client 411*,
     Bénéficiaire = Notre Entreprise → Débit 434204 / Crédit 411000).
     Native Frappe Desk header only, Espresso light/dark theme, Écriture & Lettrage tab included. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import RsPdfViewer from "../rs_achat_view/rs_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "RS Vente";
const TITLE = "RS Vente";
const PAGE_SIZE = 50;

const RATE_PRESETS = [1.0, 1.5, 3.0, 10.0, 15.0];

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
function trunc3(v) {
	return Math.floor((flt(v) + 1e-9) * 1000) / 1000;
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

// Active company info for Bénéficiaire prefill & MF verification
const company_info = reactive({ name: "", raison_sociale: "", matricule_fiscal: "", adresse: "", activite: "" });
async function load_company_info() {
	const ctx = context_obj() || {};
	if (!ctx.entreprise) return;
	if (company_info.name === ctx.entreprise && company_info.raison_sociale) return;
	try {
		const e = await frappe.xcall("frappe.client.get", { doctype: "Entreprise", name: ctx.entreprise });
		const addr = [
			[e.numero, e.rue].filter(Boolean).join(" "),
			[e.code_postal, e.ville].filter(Boolean).join(" "),
		].filter(Boolean).join(" ");
		Object.assign(company_info, {
			name: e.name || ctx.entreprise,
			raison_sociale: e.raison_sociale || ctx.entreprise_label || ctx.entreprise,
			matricule_fiscal: e.matricule_fiscal || "",
			adresse: addr,
			activite: e.activite || "",
		});
	} catch {
		Object.assign(company_info, {
			name: ctx.entreprise,
			raison_sociale: ctx.entreprise_label || ctx.entreprise,
			matricule_fiscal: "",
			adresse: "",
			activite: "",
		});
	}
}

const mode = ref("list");
const is_readonly = computed(() => mode.value === "inspect");
const show_viewer = ref(true);
const active_tab = ref("form");
const active_field = ref("");
const active_hint = ref("");
const uploading = ref(false);
const saving = ref(false);
const show_lines_table = ref(false);

// ── List state & KPI totals ──────────────────────────────────────────────────
const list_loading = ref(false);
const rows = ref([]);
const total_count = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");

const list_kpis = computed(() => {
	let ttc = 0;
	let rs = 0;
	let servi = 0;
	for (const r of rows.value) {
		ttc += flt(r.total_ttc);
		rs += flt(r.total_retenue);
		servi += flt(r.total_servi);
	}
	return { ttc: round3(ttc), rs: round3(rs), servi: round3(servi) };
});

function row_rate_pct(r) {
	const ttc = flt(r.total_ttc);
	const rs = flt(r.total_retenue);
	if (!ttc || !rs) return "—";
	return `${((rs / ttc) * 100).toFixed(1)}%`;
}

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
					["payer_name", "like", `%${q}%`],
					["payer_tax_id", "like", `%${q}%`],
					["reference_number", "like", `%${q}%`],
					["tej_uuid", "like", `%${q}%`],
					["related_invoice", "like", `%${q}%`],
					["mvt", "like", `%${q}%`],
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
					"payer_name",
					"payer_tax_id",
					"posting_date",
					"payment_date",
					"reference_number",
					"related_invoice",
					"file_name",
					"total_ttc",
					"total_retenue",
					"total_servi",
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
function make_empty_line() {
	return {
		operation_nature: "",
		amount_ht: 0,
		tva_due: 0,
		amount_ttc: 0,
		tva_rs: 0,
		rs_rate: 1.0,
		rs_amount: 0,
		amount_served: 0,
	};
}

function empty_doc() {
	const today = frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10);
	const ctx = context_obj() || {};
	return {
		name: "",
		mvt: "",
		journal: "RS",
		entreprise: ctx.entreprise || "",
		exercice: ctx.exercice || "",
		file_name: "",
		posting_date: today,
		transfer_date: "",
		reference_number: "",
		tej_uuid: "",
		fiscal_year: today.slice(0, 4),
		payment_date: today,
		related_invoice: "",
		attachment: "",
		status: "Pending",
		customer: "",
		payer_name: "",
		payer_id_type: "Matricule fiscal",
		payer_tax_id: "",
		payer_address: "",
		payer_activity: "",
		beneficiary_name: company_info.raison_sociale || ctx.entreprise_label || "",
		beneficiary_id_type: "Matricule fiscal",
		beneficiary_tax_id: company_info.matricule_fiscal || "",
		beneficiary_address: company_info.adresse || "",
		beneficiary_activity: company_info.activite || "",
		lines: [make_empty_line()],
		total_ht: 0,
		total_tva: 0,
		total_ttc: 0,
		total_tva_rs: 0,
		total_retenue: 0,
		total_servi: 0,
		qr_present: "Present (Bottom-Left)",
		qr_payload: "",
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

// Primary line shortcut (single-line UI matching the HTML design, synced with doc.lines)
const primary_line = computed(() => {
	if (!doc.lines.length) doc.lines.push(make_empty_line());
	return doc.lines[0];
});

const is_custom_rate = computed(() => {
	const r = flt(primary_line.value.rs_rate);
	return r > 0 && !RATE_PRESETS.some((p) => Math.abs(p - r) < 0.001);
});

function recompute_line(row) {
	const ht = round3(row.amount_ht);
	const tva = round3(row.tva_due);
	const ttc = round3(ht + tva);
	const rate = flt(row.rs_rate);
	const tva_rs = round3(row.tva_rs);
	const rs = trunc3(ttc * (rate / 100));
	const served = round3(ttc - rs - tva_rs);
	row.amount_ttc = ttc;
	row.rs_amount = rs;
	row.amount_served = served;
}

function add_line() {
	doc.lines.push(make_empty_line());
	show_lines_table.value = true;
}
function remove_line(idx) {
	if (doc.lines.length <= 1) {
		Object.assign(doc.lines[0], make_empty_line());
		return;
	}
	doc.lines.splice(idx, 1);
}

const calc = computed(() => {
	let sumHt = 0;
	let sumTva = 0;
	let sumTtc = 0;
	let sumTvaRs = 0;
	let sumRs = 0;
	let sumServi = 0;
	let exact = true;

	for (const row of doc.lines) {
		const ht = round3(row.amount_ht);
		const tva = round3(row.tva_due);
		const ttc = round3(ht + tva);
		const rate = flt(row.rs_rate);
		const tva_rs = round3(row.tva_rs);
		const expectedRs = trunc3(ttc * (rate / 100));
		const rs = flt(row.rs_amount) > 0 ? round3(row.rs_amount) : expectedRs;
		const expectedServi = round3(ttc - rs - tva_rs);
		const servi = flt(row.amount_served) > 0 ? round3(row.amount_served) : expectedServi;

		if (ttc > 0 && (Math.abs(rs - expectedRs) > 0.001 || Math.abs(servi - expectedServi) > 0.001)) {
			exact = false;
		}
		sumHt += ht;
		sumTva += tva;
		sumTtc += ttc;
		sumTvaRs += tva_rs;
		sumRs += rs;
		sumServi += servi;
	}

	const hasAmounts = sumTtc > 0 || flt(doc.total_ttc) > 0;
	if (!hasAmounts && (flt(doc.total_retenue) > 0 || flt(doc.total_ht) > 0)) {
		return {
			sumHt: round3(doc.total_ht),
			sumTva: round3(doc.total_tva),
			sumTtc: round3(doc.total_ttc),
			sumTvaRs: round3(doc.total_tva_rs),
			sumRs: round3(doc.total_retenue),
			sumServi: round3(doc.total_servi),
			rate: flt(primary_line.value.rs_rate),
			exact: true,
		};
	}

	return {
		sumHt: round3(sumHt),
		sumTva: round3(sumTva),
		sumTtc: round3(sumTtc),
		sumTvaRs: round3(sumTvaRs),
		sumRs: round3(sumRs),
		sumServi: round3(sumServi),
		rate: sumTtc > 0 ? flt(((sumRs / sumTtc) * 100).toFixed(2)) : flt(primary_line.value.rs_rate),
		exact,
	};
});

// Beneficiary MF match check against active company
const beneficiary_check = computed(() => {
	const exp = (company_info.matricule_fiscal || "").replace(/\s+/g, "").toUpperCase();
	const got = (doc.beneficiary_tax_id || "").replace(/\s+/g, "").toUpperCase();
	if (!exp || !got) return { label: __("À vérifier"), tone: "neutral" };
	if (got.includes(exp) || exp.includes(got)) return { label: __("Vérifié"), tone: "ok" };
	return { label: __("MF différent"), tone: "warn" };
});

// OCR status pill in tabs bar
const ocr_badge = computed(() => {
	const st = doc.ocr_status || "Non traite";
	const conf = Math.round(flt(doc.ocr_confidence));
	if (st === "Termine") {
		return { label: conf ? `OCR Traité · ${conf}%` : "OCR Traité", tone: "ok" };
	}
	if (st === "En cours") return { label: "OCR En cours…", tone: "info" };
	if (st === "Echec") return { label: "OCR Échec", tone: "err" };
	return { label: "OCR Non traité", tone: "neutral" };
});

// ── Customer & Related Invoice Autocomplete ──────────────────────────────────
const customer_options = ref([]);
const customer_dropdown = ref(false);
const invoice_options = ref([]);
const invoice_dropdown = ref(false);

async function search_customers(q = "") {
	customer_options.value =
		(await frappe.xcall("frappe.client.get_list", {
			doctype: "Customer",
			filters: q ? [["customer_name", "like", `%${q}%`]] : undefined,
			fields: ["name", "customer_name", "tax_id"],
			order_by: "customer_name asc",
			limit_page_length: 25,
		})) || [];
}
function pick_customer(opt) {
	doc.customer = opt.name;
	if (!doc.payer_name) doc.payer_name = opt.customer_name || opt.name;
	if (!doc.payer_tax_id && opt.tax_id) doc.payer_tax_id = opt.tax_id;
	customer_dropdown.value = false;
}
async function search_invoices(q = "") {
	const ctx = context_obj() || {};
	const filters = [["entreprise", "=", ctx.entreprise], ["exercice", "=", ctx.exercice]];
	if (doc.customer) filters.push(["customer", "=", doc.customer]);
	if (q) filters.push(["reference_number", "like", `%${q}%`]);
	invoice_options.value =
		(await frappe.xcall("frappe.client.get_list", {
			doctype: "Facture Vente",
			filters,
			fields: ["name", "reference_number", "customer"],
			limit_page_length: 20,
		})) || [];
}

// ── File Upload (wired to RsPdfViewer @upload-file) ──────────────────────────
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
		const resp = await fetch("/api/method/upload_file", {
			method: "POST",
			headers,
			body: fd,
			credentials: "include",
		});
		const data = await resp.json();
		if (!resp.ok || !data?.message?.file_url) {
			throw new Error(data?.exception || __("Échec du téléversement."));
		}
		doc.attachment = data.message.file_url;
		doc.file_name = data.message.file_name || file.name;
		toast(__("Certificat joint avec succès."), "green");
	} catch (err) {
		toast(extract_error(err), "red");
	} finally {
		uploading.value = false;
	}
}

// ── Schema & VLM tab (all 13 TEJ fields + add-field builder) ─────────────────
const schema_fields = ref([
	{ key: "reference_tej", type: "Data", rule: 'UUID après "Référence"', req: true },
	{ key: "numero_declarant", type: "Data", rule: 'Colonne "Numéro chez le déclarant"', req: true },
	{ key: "date_creation_tej", type: "Date", rule: 'Colonne "Créé sur la plateforme le" (JJ-MM-AAAA)', req: true },
	{ key: "date_paiement", type: "Date", rule: 'Colonne "Date de paiement"', req: true },
	{ key: "client_mf", type: "Data", rule: "Section Payeur → Identifiant (Client)", req: true },
	{ key: "client_nom", type: "Data", rule: "Section Payeur → Nom ou raison sociale", req: true },
	{ key: "beneficiaire_mf", type: "Data", rule: "Section Bénéficiaire → doit égaler le MF de notre entreprise active", req: true },
	{ key: "montant_ht", type: "Currency (TND)", rule: 'Colonne "Montants Hors TVA"', req: true },
	{ key: "tva_due", type: "Currency (TND)", rule: 'Colonne "TVA due"', req: true },
	{ key: "montant_ttc", type: "Currency (TND)", rule: 'Colonne "Montant total TVA comprise"', req: true },
	{ key: "taux_rs", type: "Percent", rule: 'Colonne "Taux de la retenue"', req: true },
	{ key: "montant_rs", type: "Currency (TND)", rule: "Troncature 3 déc. : floor(TTC × Taux / 100 × 1000) / 1000", req: true },
	{ key: "montant_servi", type: "Currency (TND)", rule: "TTC − Montant retenu − TVA RS (net encaissé)", req: true },
]);

const add_field_open = ref(false);
const new_field = reactive({ key: "", type: "Data", rule: "", req: false });
function save_new_field() {
	const k = new_field.key.trim().toLowerCase().replace(/\s+/g, "_");
	if (!k) { toast(__("Saisissez une clé JSON."), "orange"); return; }
	schema_fields.value.push({
		key: k,
		type: new_field.type,
		rule: new_field.rule.trim() || __("Champ personnalisé"),
		req: Boolean(new_field.req),
	});
	new_field.key = "";
	new_field.rule = "";
	new_field.req = false;
	add_field_open.value = false;
	toast(__('Champ "{0}" ajouté au schéma.', [k]), "green");
}

function select_field(fieldName) {
	active_field.value = fieldName || "";
	const match = schema_fields.value.find((f) => f.key === fieldName);
	active_hint.value = match ? `${match.key} (${match.type}) — ${match.rule}` : "";
}

// ── Prompt & Live JSON ───────────────────────────────────────────────────────
const prompt_text = computed(() => {
	const compName = company_info.raison_sociale || doc.beneficiary_name || "Notre Société";
	const compMF = company_info.matricule_fiscal || doc.beneficiary_tax_id || "MF_ENTREPRISE";
	return `Tu es un extracteur comptable tunisien expert des certificats TEJ (Retenue à la Source — VENTE).
IMPORTANT : Il s'agit d'une RS VENTE.
- "Personne ou organisme Payeur" = NOTRE CLIENT (déclarant qui retient l'impôt, compte 411*).
- "Bénéficiaire" = NOTRE SOCIÉTÉ (doit correspondre à ${compName} / MF ${compMF}).

Extrais uniquement un JSON strict avec :
- reference_tej, numero_declarant, exercice, date_creation_tej (YYYY-MM-DD), date_paiement (YYYY-MM-DD)
- client: { mf, nom, adresse, activite }
- beneficiaire: { mf, nom, adresse, activite }
- ligne: { nature, montant_ht, tva_due, montant_ttc, tva_rs, taux_rs, montant_rs, montant_servi }
Règle TEJ : tronquer montant_rs à 3 décimales (millimes) sans arrondi supérieur.`;
});

const json_text = computed(() => {
	const t = calc.value;
	const p = primary_line.value;
	return JSON.stringify(
		{
			doctype: DOCTYPE,
			sens: "VENTE_CLIENT_PAYEUR",
			name: doc.name || null,
			reference_tej: doc.tej_uuid,
			numero_declarant: doc.reference_number,
			exercice: doc.fiscal_year,
			date_creation_tej: doc.posting_date,
			date_paiement: doc.payment_date || doc.posting_date,
			related_invoice: doc.related_invoice || null,
			client: {
				code: doc.customer || null,
				mf: doc.payer_tax_id,
				nom: doc.payer_name,
				adresse: doc.payer_address,
				activite: doc.payer_activity,
			},
			beneficiaire: {
				mf: doc.beneficiary_tax_id,
				nom: doc.beneficiary_name,
				adresse: doc.beneficiary_address,
				activite: doc.beneficiary_activity,
			},
			montants: {
				montant_ht: t.sumHt,
				tva_due: t.sumTva,
				montant_ttc: t.sumTtc,
				tva_rs: t.sumTvaRs,
				taux_rs: flt(p.rs_rate),
				montant_rs: t.sumRs,
				montant_servi: t.sumServi,
			},
			lignes: doc.lines
				.filter((l) => l.operation_nature || flt(l.amount_ht) || flt(l.tva_due) || flt(l.rs_amount))
				.map((l) => ({
					nature: l.operation_nature,
					montant_ht: round3(l.amount_ht),
					tva_due: round3(l.tva_due),
					montant_ttc: round3(l.amount_ttc),
					tva_rs: round3(l.tva_rs),
					taux_rs: flt(l.rs_rate),
					montant_rs: round3(l.rs_amount),
					montant_servi: round3(l.amount_served),
				})),
			qr_present: doc.qr_present,
			ecriture_od: {
				debit_compte: "434204",
				credit_compte: "411000",
				montant: t.sumRs,
			},
		},
		null,
		2
	);
});

// ── Écriture & Lettrage preview ──────────────────────────────────────────────
const rsv_preview_lines = computed(() => {
	const rs = calc.value.sumRs;
	if (rs <= 0) return [];
	const cli = doc.payer_name || doc.customer || "Client";
	const ref_no = doc.reference_number || doc.name || "";
	return [
		{ account: "434204 · RS / Clients (État)", libelle: `RS/${cli}${ref_no ? ` (N° ${ref_no})` : ""}`, debit: rs, credit: 0, tone: "accent" },
		{ account: `411000 · ${cli}`, libelle: `RS/${cli}${ref_no ? ` (N° ${ref_no})` : ""}`, debit: 0, credit: rs },
	];
});

const rsv_prechecks = computed(() => [
	{ label: __("Client Payeur (411*)"), value: doc.customer || doc.payer_name || __("À sélectionner"), tone: doc.customer ? "accent" : "warn" },
	{ label: __("Facture Vente liée"), value: doc.related_invoice || __("Non liée"), tone: doc.related_invoice ? "ok" : "warn" },
	{ label: __("Bénéficiaire MF"), value: `${doc.beneficiary_tax_id || "—"} (${beneficiary_check.value.label})`, tone: beneficiary_check.value.tone === "ok" ? "ok" : "warn" },
	{ label: __("Encaissement net attendu (532*)"), value: `${fmt3(calc.value.sumServi)} TND`, tone: "ok" },
]);

// ── CRUD ─────────────────────────────────────────────────────────────────────
function populate_doc(d) {
	const base = empty_doc();
	Object.assign(doc, base, {
		name: d.name || "",
		mvt: d.mvt || "",
		journal: d.journal || "RS",
		entreprise: d.entreprise || base.entreprise,
		exercice: d.exercice || base.exercice,
		file_name: d.file_name || "",
		posting_date: d.posting_date || base.posting_date,
		transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "",
		tej_uuid: d.tej_uuid || "",
		fiscal_year: d.fiscal_year || (d.posting_date || base.posting_date).slice(0, 4),
		payment_date: d.payment_date || d.posting_date || base.payment_date,
		related_invoice: d.related_invoice || "",
		attachment: d.attachment || "",
		status: d.status || "Pending",
		customer: d.customer || "",
		payer_name: d.payer_name || "",
		payer_id_type: d.payer_id_type || "Matricule fiscal",
		payer_tax_id: d.payer_tax_id || "",
		payer_address: d.payer_address || "",
		payer_activity: d.payer_activity || "",
		beneficiary_name: d.beneficiary_name || base.beneficiary_name,
		beneficiary_id_type: d.beneficiary_id_type || "Matricule fiscal",
		beneficiary_tax_id: d.beneficiary_tax_id || base.beneficiary_tax_id,
		beneficiary_address: d.beneficiary_address || base.beneficiary_address,
		beneficiary_activity: d.beneficiary_activity || base.beneficiary_activity,
		total_ht: flt(d.total_ht),
		total_tva: flt(d.total_tva),
		total_ttc: flt(d.total_ttc),
		total_tva_rs: flt(d.total_tva_rs),
		total_retenue: flt(d.total_retenue),
		total_servi: flt(d.total_servi),
		qr_present: d.qr_present || "Present (Bottom-Left)",
		qr_payload: d.qr_payload || "",
		description: d.description || "",
		entry_doctype: d.entry_doctype || "",
		entry: d.entry || "",
		ocr_status: d.ocr_status || "Non traite",
		ocr_confidence: flt(d.ocr_confidence),
		entry_status: d.entry_status || "Non saisie",
		ocr_boxes_json: d.ocr_boxes_json || "",
		ocr_raw_json: d.ocr_raw_json || "",
	});
	const incoming_lines = Array.isArray(d.lines) && d.lines.length
		? d.lines.map((r) => ({
				operation_nature: r.operation_nature || "",
				amount_ht: flt(r.amount_ht),
				tva_due: flt(r.tva_due),
				amount_ttc: flt(r.amount_ttc),
				tva_rs: flt(r.tva_rs),
				rs_rate: flt(r.rs_rate) || 1.0,
				rs_amount: flt(r.rs_amount),
				amount_served: flt(r.amount_served),
		  }))
		: [make_empty_line()];
	doc.lines = incoming_lines;
	show_lines_table.value = incoming_lines.length > 1;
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
	show_lines_table.value = false;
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
		toast(__("Sélectionnez le client (Payeur)."), "orange");
		active_tab.value = "form";
		return;
	}
	if (!doc.posting_date) {
		toast(__("La date de création / pièce est obligatoire."), "orange");
		active_tab.value = "form";
		return;
	}
	saving.value = true;
	try {
		const ctx = context_obj() || {};
		const clean_lines = doc.lines
			.filter((l) =>
				(l.operation_nature || "").trim() ||
				flt(l.amount_ht) ||
				flt(l.tva_due) ||
				flt(l.rs_amount) ||
				flt(l.amount_ttc)
			)
			.map((l) => {
				recompute_line(l);
				return {
					operation_nature: (l.operation_nature || "").trim() || "Retenue à la source (TEJ)",
					amount_ht: round3(l.amount_ht),
					tva_due: round3(l.tva_due),
					amount_ttc: round3(l.amount_ttc),
					tva_rs: round3(l.tva_rs),
					rs_rate: flt(l.rs_rate),
					rs_amount: round3(l.rs_amount),
					amount_served: round3(l.amount_served),
				};
			});

		const t = calc.value;
		const payload = {
			doctype: DOCTYPE,
			entreprise: doc.entreprise || ctx.entreprise,
			exercice: doc.exercice || ctx.exercice,
			file_name: doc.file_name,
			posting_date: doc.posting_date,
			transfer_date: doc.transfer_date || null,
			reference_number: doc.reference_number,
			tej_uuid: doc.tej_uuid,
			fiscal_year: doc.fiscal_year,
			payment_date: doc.payment_date || null,
			related_invoice: doc.related_invoice || null,
			attachment: doc.attachment,
			status: doc.status,
			customer: doc.customer,
			payer_name: doc.payer_name,
			payer_id_type: doc.payer_id_type,
			payer_tax_id: doc.payer_tax_id,
			payer_address: doc.payer_address,
			payer_activity: doc.payer_activity,
			beneficiary_name: doc.beneficiary_name,
			beneficiary_id_type: doc.beneficiary_id_type,
			beneficiary_tax_id: doc.beneficiary_tax_id,
			beneficiary_address: doc.beneficiary_address,
			beneficiary_activity: doc.beneficiary_activity,
			lines: clean_lines,
			total_ht: t.sumHt,
			total_tva: t.sumTva,
			total_ttc: t.sumTtc,
			total_tva_rs: t.sumTvaRs,
			total_retenue: t.sumRs,
			total_servi: t.sumServi,
			qr_present: doc.qr_present,
			qr_payload: doc.qr_payload,
			description: doc.description,
			ocr_boxes_json: doc.ocr_boxes_json,
			ocr_raw_json: doc.ocr_raw_json,
		};
		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		toast(__("RS Vente enregistrée."), "green");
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
		c.exact
			? __("Contrôle TEJ exact : TTC {0} · Retenue {1} · Net servi {2} TND", [fmt3(c.sumTtc), fmt3(c.sumRs), fmt3(c.sumServi)])
			: __("Écart détecté : TTC {0} · Retenue {1} · Net servi {2} TND", [fmt3(c.sumTtc), fmt3(c.sumRs), fmt3(c.sumServi)]),
		c.exact ? "green" : "orange"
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

function get_desk_page() { return window.frappe?.get_current_page?.() || window.cur_page?.page?.page || null; }
function clear_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}
function sync_desk_buttons() {
	if (window.frappe?.get_route?.()?.[0] !== "rs-vente-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;
	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouveau RS Vente"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => { show_viewer.value = !show_viewer.value; nextTick(sync_desk_buttons); });
	p.add_inner_button(__("Verify RS Math"), () => verify_math());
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
watch([has_context, mode, show_viewer], () => nextTick(sync_desk_buttons));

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
	window.$(document).on("axeane-context-changed.rsv-island", () => { company_info.name = ""; load_company_info(); update_title(); load_list(); });
	window.$(document).on("page-change.rsv-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.rsv-island");
	window.$(document).off("page-change.rsv-island");
});

// ── right-side Print Designer PDF/HTML Preview drawer (opened from List View) ──
const FACT_API = "erpnext.custom_modules.facturation.api";
const preview_open = ref(false);
const preview_loading = ref(false);
const preview_error = ref("");
const preview_pdf_warning = ref("");
const preview_view = ref("pdf");
const preview_target_name = ref("");
const preview_template = ref("");
const preview_templates = ref([]);
const preview_engine = ref("");
const preview_filename = ref("rs-vente.pdf");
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
		const res = await frappe.xcall(`${FACT_API}.render_rs_vente_pdf`, {
			name,
			template: tpl || preview_template.value || "",
		});
		preview_html.value = res.html || "";
		preview_engine.value = res.engine || "";
		preview_filename.value = res.filename || "rs-vente.pdf";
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

function print_preview_html() {
	preview_iframe_ref.value?.contentWindow?.print?.();
}

onBeforeUnmount(() => {
	revoke_preview_url();
});
</script>

<template>
	<div class="rsv-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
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
					<div class="rsv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Certificats RS Vente") }}</div>
						<div class="font-mono text-lg font-bold text-gray-900 mt-1">{{ total_count }}</div>
					</div>
					<div class="rsv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Total TTC facturé") }}</div>
						<div class="font-mono text-lg font-bold text-gray-900 mt-1">{{ fmt3(list_kpis.ttc) }}</div>
					</div>
					<div class="rsv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Total RS subie (434204)") }}</div>
						<div class="font-mono text-lg font-bold text-amber-700 mt-1">{{ fmt3(list_kpis.rs) }}</div>
					</div>
					<div class="rsv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Net servi / encaissé") }}</div>
						<div class="font-mono text-lg font-bold text-emerald-700 mt-1">{{ fmt3(list_kpis.servi) }}</div>
					</div>
				</div>

				<!-- Filter bar + table card -->
				<div class="rsv-card overflow-hidden">
					<div class="px-4 py-2.5 border-b border-gray-200 bg-gray-50/70 flex items-center gap-2 flex-wrap text-xs">
						<span class="font-semibold text-gray-800 mr-2">{{ __("Certificats de retenue reçus des clients") }}</span>
						<input
							v-model="list_search"
							type="text"
							class="rsv-input !w-60 !py-1.5"
							:placeholder="__('Rechercher N°, client, MF, facture…')"
							@keyup.enter="page = 1; load_list()"
						/>
						<select v-model="list_status" class="rsv-input !w-36 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Statut : Tous") }}</option>
							<option value="Pending">Pending</option>
							<option value="Processed">Processed</option>
							<option value="Rejected">Rejected</option>
						</select>
						<span class="ml-auto text-gray-500 font-mono text-[11px]">{{ total_count }} {{ __("certificat(s)") }}</span>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="bg-white border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
									<th class="px-4 py-2.5">{{ __("N° Décl.") }}</th>
									<th class="px-4 py-2.5">{{ __("Client (Payeur)") }}</th>
									<th class="px-4 py-2.5">{{ __("MF Client") }}</th>
									<th class="px-4 py-2.5">{{ __("Date paiement") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("TTC (TND)") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Taux") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("RS subie") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("Net servi") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Statut") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-gray-100">
								<tr v-if="list_loading"><td colspan="10" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td></tr>
								<tr v-else-if="!rows.length"><td colspan="10" class="px-4 py-10 text-center text-gray-400">{{ __("Aucun certificat RS Vente pour ce contexte.") }}</td></tr>
								<tr v-for="r in rows" :key="r.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_doc(r.name, 'inspect')">
									<td class="px-4 py-2.5 font-mono font-semibold text-[#2490ef]">{{ r.reference_number || r.name }}</td>
									<td class="px-4 py-2.5 font-medium text-gray-900">{{ r.payer_name || r.customer || "—" }}</td>
									<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.payer_tax_id || "—" }}</td>
									<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.payment_date || r.posting_date || "—" }}</td>
									<td class="px-4 py-2.5 text-right font-mono font-medium">{{ fmt3(r.total_ttc) }}</td>
									<td class="px-4 py-2.5 text-center font-mono text-gray-600">{{ row_rate_pct(r) }}</td>
									<td class="px-4 py-2.5 text-right font-mono font-bold text-amber-800">{{ fmt3(r.total_retenue) }}</td>
									<td class="px-4 py-2.5 text-right font-mono font-bold text-emerald-700">{{ fmt3(r.total_servi) }}</td>
									<td class="px-4 py-2.5 text-center">
										<span
											class="inline-flex items-center px-2 py-0.5 rounded-full text-[10.5px] font-semibold border"
											:class="r.entry_status === 'Comptabilisee'
												? 'bg-emerald-50 text-emerald-700 border-emerald-200'
												: r.status === 'Rejected'
													? 'bg-red-50 text-red-700 border-red-200'
													: 'bg-amber-50 text-amber-800 border-amber-200'"
										>{{ r.entry_status === 'Comptabilisee' ? __("OD Générée") : (r.status || "Pending") }}</span>
									</td>
									<td class="px-4 py-2.5 text-right" @click.stop>
										<button type="button" class="px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-xs font-medium" @click="open_doc(r.name, 'modify')">{{ __("Modifier") }}</button>
											<button type="button" class="ml-1 px-2 py-1 rounded border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-[11px] font-medium text-emerald-700" @click="open_row_preview(r)">{{ __("Preview") }}</button>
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
				<!-- LEFT: PDF PREVIEW (fixed props/events matching rs_pdf_viewer.vue) -->
				<section v-show="show_viewer" class="lg:col-span-5 min-h-0 border-r border-gray-200 bg-white overflow-hidden flex flex-col">
					<RsPdfViewer
						:file-url="doc.attachment"
						:docname="doc.name"
						:boxes="ocr_boxes"
						:active-field="active_field"
						:active-hint="active_hint"
						:readonly="is_readonly"
						:uploading="uploading"
						@select-field="select_field"
						@upload-file="handle_file_upload"
					/>
				</section>

				<!-- RIGHT: STUDIO TABS & FORM -->
				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<!-- Tabs Bar + OCR Status Badge -->
					<div class="bg-white border-b border-gray-200 px-3 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'form'">{{ __("Données extraites") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'schema'">{{ __("Structure & VLM") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'json'">{{ __("JSON & Prompt") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'od'">{{ __("Écriture & Lettrage") }}</button>
						</div>
						<div class="flex items-center gap-2 shrink-0">
							<span v-if="doc.mvt" class="hidden xl:inline font-mono text-[10.5px] text-gray-400">{{ doc.mvt }}</span>
							<span
								class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap"
								:class="ocr_badge.tone === 'ok'
									? 'bg-emerald-50 text-emerald-700 border-emerald-200'
									: ocr_badge.tone === 'err'
										? 'bg-red-50 text-red-700 border-red-200'
										: ocr_badge.tone === 'info'
											? 'bg-blue-50 text-blue-700 border-blue-200'
											: 'bg-gray-50 text-gray-600 border-gray-200'"
							>
								<span class="w-1.5 h-1.5 rounded-full" :class="ocr_badge.tone === 'ok' ? 'bg-emerald-500' : ocr_badge.tone === 'err' ? 'bg-red-500' : ocr_badge.tone === 'info' ? 'bg-blue-500' : 'bg-gray-400'"></span>
								{{ ocr_badge.label }}
							</span>
						</div>
					</div>

					<!-- Scrollable Body -->
					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-4 space-y-3.5">
						<!-- Direction Logic Banner -->
						<div class="rsv-info-banner rounded-xl bg-blue-50/70 border border-blue-200 px-3.5 py-2.5 text-xs text-blue-900">
							<strong>{{ __("Logique Vente (inversée vs RS Achat)") }} :</strong>
							{{ __("le client") }}
							(<span class="font-semibold">{{ doc.payer_name || doc.customer || __("Tiers") }}<template v-if="doc.payer_tax_id"> · {{ doc.payer_tax_id }}</template></span>)
							{{ __("est le") }} <em>{{ __("Payeur / Déclarant") }}</em> {{ __("qui retient à la source sur notre facture.") }}
							<span class="font-semibold">{{ doc.beneficiary_name || company_info.raison_sociale || __("Notre entreprise") }}<template v-if="doc.beneficiary_tax_id"> ({{ doc.beneficiary_tax_id }})</template></span>
							{{ __("est le") }} <em>{{ __("Bénéficiaire") }}</em> →
							<strong>{{ __("Débit 434204") }}</strong> (RS / Clients) · <strong>{{ __("Crédit 411000") }}</strong> (Client).
						</div>

						<!-- ========== TAB 1: DONNÉES EXTRAITES ========== -->
						<div v-show="active_tab === 'form'" class="space-y-3.5">
							<!-- TEJ Metadata Card -->
							<div class="rsv-card p-3.5 space-y-3">
								<div class="flex flex-wrap items-center justify-between gap-2">
									<h3 class="text-[11px] font-bold uppercase tracking-wide text-gray-600">{{ __("Métadonnées Certificat TEJ") }}</h3>
									<span class="text-[10.5px] font-mono text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full">{{ __("Troncature TEJ : 3 décimales") }}</span>
								</div>
								<div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
									<div class="sm:col-span-2">
										<label class="rsv-label">{{ __("Référence plateforme TEJ (UUID)") }}</label>
										<input v-model="doc.tej_uuid" type="text" class="rsv-input font-mono text-[11.5px]" :disabled="is_readonly" placeholder="84996f6f-79ee-4923-b35f-…" @focus="select_field('reference_tej')" />
									</div>
									<div>
										<label class="rsv-label">{{ __("N° chez le déclarant") }}</label>
										<input v-model="doc.reference_number" type="text" class="rsv-input font-mono font-semibold" :disabled="is_readonly" placeholder="706" @focus="select_field('numero_declarant')" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Créé sur plateforme le") }} *</label>
										<input v-model="doc.posting_date" type="date" class="rsv-input font-mono" :disabled="is_readonly" @focus="select_field('date_creation_tej')" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Date de paiement") }}</label>
										<input v-model="doc.payment_date" type="date" class="rsv-input font-mono" :disabled="is_readonly" @focus="select_field('date_paiement')" />
									</div>
									<div class="relative">
										<label class="rsv-label">{{ __("Facture Vente liée") }}</label>
										<input v-model="doc.related_invoice" type="text" class="rsv-input font-mono" :disabled="is_readonly" :placeholder="__('Lier une facture…')" @focus="invoice_dropdown = true; search_invoices(doc.related_invoice || '')" @input="search_invoices(doc.related_invoice || '')" @blur="setTimeout(() => invoice_dropdown = false, 160)" />
										<div v-if="invoice_dropdown && invoice_options.length" class="rsv-dropdown absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
											<button v-for="opt in invoice_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex justify-between" @mousedown.prevent="doc.related_invoice = opt.name; invoice_dropdown = false">
												<span class="font-mono">{{ opt.name }}</span>
												<span class="text-gray-500">{{ opt.reference_number || opt.customer }}</span>
											</button>
										</div>
									</div>
									<div>
										<label class="rsv-label">{{ __("Statut") }}</label>
										<select v-model="doc.status" class="rsv-input" :disabled="is_readonly">
											<option value="Pending">Pending</option>
											<option value="Processed">Processed</option>
											<option value="Rejected">Rejected</option>
										</select>
									</div>
									<div>
										<label class="rsv-label">{{ __("Description") }}</label>
										<input v-model="doc.description" type="text" class="rsv-input" :disabled="is_readonly" />
									</div>
								</div>
							</div>

							<!-- 2-Column Parties: Payeur (Client) vs Bénéficiaire (Notre société) -->
							<div class="grid grid-cols-1 md:grid-cols-2 gap-3">
								<!-- PAYEUR = CLIENT -->
								<div class="rsv-party-payer rounded-xl border border-blue-200 bg-blue-50/25 p-3.5 space-y-2.5">
									<div class="flex items-center justify-between">
										<h3 class="text-[11px] font-bold uppercase tracking-wide text-blue-800">{{ __("Payeur · Client (Tiers)") }}</h3>
										<span class="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-blue-100 text-blue-800 font-mono">411000</span>
									</div>
									<div class="relative">
										<label class="rsv-label">{{ __("Client ERPNext") }} *</label>
										<input v-model="doc.customer" type="text" class="rsv-input font-semibold" :disabled="is_readonly" :placeholder="__('Rechercher un client…')" @focus="customer_dropdown = true; search_customers(doc.customer || ''); select_field('client_nom')" @input="search_customers(doc.customer || '')" @blur="setTimeout(() => customer_dropdown = false, 160)" />
										<div v-if="customer_dropdown && customer_options.length" class="rsv-dropdown absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
											<button v-for="opt in customer_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex justify-between gap-2" @mousedown.prevent="pick_customer(opt)">
												<span class="truncate font-medium">{{ opt.customer_name || opt.name }}</span>
												<span class="font-mono text-[10px] text-gray-400 shrink-0">{{ opt.tax_id || opt.name }}</span>
											</button>
										</div>
									</div>
									<div>
										<label class="rsv-label">{{ __("Raison sociale") }}</label>
										<input v-model="doc.payer_name" type="text" class="rsv-input font-semibold" :disabled="is_readonly" @focus="select_field('client_nom')" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Matricule fiscal") }}</label>
										<input v-model="doc.payer_tax_id" type="text" class="rsv-input font-mono font-semibold" :disabled="is_readonly" placeholder="1382401T" @focus="select_field('client_mf')" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Adresse") }}</label>
										<input v-model="doc.payer_address" type="text" class="rsv-input text-[11.5px]" :disabled="is_readonly" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Activité / Profession") }}</label>
										<input v-model="doc.payer_activity" type="text" class="rsv-input text-[11.5px]" :disabled="is_readonly" />
									</div>
								</div>

								<!-- BÉNÉFICIAIRE = NOTRE SOCIÉTÉ -->
								<div class="rsv-party-benef rounded-xl border border-gray-200 bg-gray-50/50 p-3.5 space-y-2.5">
									<div class="flex items-center justify-between">
										<h3 class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Bénéficiaire · Notre société") }}</h3>
										<span
											class="text-[10px] font-semibold px-1.5 py-0.5 rounded"
											:class="beneficiary_check.tone === 'ok'
												? 'bg-emerald-100 text-emerald-800'
												: beneficiary_check.tone === 'warn'
													? 'bg-amber-100 text-amber-800'
													: 'bg-gray-200 text-gray-700'"
										>{{ beneficiary_check.label }}</span>
									</div>
									<div>
										<label class="rsv-label">{{ __("Raison sociale") }}</label>
										<input v-model="doc.beneficiary_name" type="text" class="rsv-input font-semibold" :disabled="is_readonly" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Matricule fiscal") }}</label>
										<input v-model="doc.beneficiary_tax_id" type="text" class="rsv-input font-mono font-semibold" :disabled="is_readonly" @focus="select_field('beneficiaire_mf')" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Adresse") }}</label>
										<input v-model="doc.beneficiary_address" type="text" class="rsv-input text-[11.5px]" :disabled="is_readonly" />
									</div>
									<div>
										<label class="rsv-label">{{ __("Activité / Profession") }}</label>
										<input v-model="doc.beneficiary_activity" type="text" class="rsv-input text-[11.5px]" :disabled="is_readonly" />
									</div>
								</div>
							</div>

							<!-- Amounts & Live TEJ Calculation Card -->
							<div class="rsv-card p-3.5 space-y-3">
								<div class="flex flex-wrap items-center justify-between gap-2">
									<h3 class="text-[11px] font-bold uppercase tracking-wide text-gray-600">{{ __("Calcul de la retenue à la source") }}</h3>
									<div class="flex items-center gap-2">
										<button
											v-if="!is_readonly"
											type="button"
											class="text-[11px] px-2 py-0.5 rounded border border-gray-200 bg-white hover:bg-gray-50 font-medium text-gray-700"
											@click="show_lines_table = !show_lines_table"
										>{{ show_lines_table ? __("Vue simple") : __("Multi-lignes") }} ({{ doc.lines.length }})</button>
										<span
											class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-semibold border"
											:class="calc.exact ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-800 border-amber-200'"
										>{{ calc.exact ? __("Contrôle TEJ exact") : __("Écart détecté") }}</span>
									</div>
								</div>

								<!-- Single-line clean layout matching HTML design -->
								<template v-if="!show_lines_table">
									<div>
										<label class="rsv-label">{{ __("Nature de l'opération") }}</label>
										<textarea v-model="primary_line.operation_nature" rows="2" class="rsv-input text-[11.5px] leading-snug resize-none" :disabled="is_readonly" :placeholder="__('Ex : Montants égaux ou supérieurs à 1.000 D y compris la TVA…')"></textarea>
									</div>
									<div class="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
										<div>
											<label class="rsv-label">{{ __("Montant HT (TND)") }}</label>
											<input v-model.number="primary_line.amount_ht" type="number" step="0.001" class="rsv-input font-mono font-semibold text-right" :disabled="is_readonly" @input="recompute_line(primary_line)" @focus="select_field('montant_ht')" />
										</div>
										<div>
											<label class="rsv-label">{{ __("TVA due (TND)") }}</label>
											<input v-model.number="primary_line.tva_due" type="number" step="0.001" class="rsv-input font-mono font-semibold text-right" :disabled="is_readonly" @input="recompute_line(primary_line)" @focus="select_field('tva_due')" />
										</div>
										<div>
											<label class="rsv-label">{{ __("Total TTC (TND)") }}</label>
											<input :value="fmt3(primary_line.amount_ttc || (flt(primary_line.amount_ht) + flt(primary_line.tva_due)))" type="text" class="rsv-input font-mono font-bold text-right opacity-80" readonly />
										</div>
										<div>
											<label class="rsv-label">{{ __("Taux RS (%)") }}</label>
											<select v-if="!is_custom_rate" v-model.number="primary_line.rs_rate" class="rsv-input font-mono font-semibold text-right" :disabled="is_readonly" @change="recompute_line(primary_line)" @focus="select_field('taux_rs')">
												<option :value="1">1.0 %</option>
												<option :value="1.5">1.5 %</option>
												<option :value="3">3.0 %</option>
												<option :value="10">10.0 %</option>
												<option :value="15">15.0 %</option>
											</select>
											<input v-else v-model.number="primary_line.rs_rate" type="number" step="0.1" class="rsv-input font-mono font-semibold text-right" :disabled="is_readonly" @input="recompute_line(primary_line)" @focus="select_field('taux_rs')" />
										</div>
										<div>
											<label class="rsv-label">{{ __("TVA RS (TND)") }}</label>
											<input v-model.number="primary_line.tva_rs" type="number" step="0.001" class="rsv-input font-mono font-semibold text-right" :disabled="is_readonly" @input="recompute_line(primary_line)" />
										</div>
									</div>
								</template>

								<!-- Multi-line table mode -->
								<template v-else>
									<div class="border border-gray-200 rounded-lg overflow-x-auto">
										<table class="w-full text-left border-collapse text-xs">
											<thead>
												<tr class="bg-gray-50 border-b border-gray-200 text-[10px] uppercase text-gray-500">
													<th class="px-2 py-1.5">{{ __("Nature") }}</th>
													<th class="px-2 py-1.5 text-right">HT</th>
													<th class="px-2 py-1.5 text-right">TVA</th>
													<th class="px-2 py-1.5 text-right">TTC</th>
													<th class="px-2 py-1.5 text-right">Taux %</th>
													<th class="px-2 py-1.5 text-right">TVA RS</th>
													<th class="px-2 py-1.5 text-right">Retenue</th>
													<th class="px-2 py-1.5 text-right">Net Servi</th>
													<th v-if="!is_readonly" class="px-2 py-1.5 w-8"></th>
												</tr>
											</thead>
											<tbody class="divide-y divide-gray-100">
												<tr v-for="(row, idx) in doc.lines" :key="idx">
													<td class="p-1.5 min-w-[160px]"><input v-model="row.operation_nature" type="text" class="rsv-input !py-1 !text-[11px]" :disabled="is_readonly" /></td>
													<td class="p-1.5 w-24"><input v-model.number="row.amount_ht" type="number" step="0.001" class="rsv-input !py-1 !text-[11px] font-mono text-right" :disabled="is_readonly" @input="recompute_line(row)" /></td>
													<td class="p-1.5 w-20"><input v-model.number="row.tva_due" type="number" step="0.001" class="rsv-input !py-1 !text-[11px] font-mono text-right" :disabled="is_readonly" @input="recompute_line(row)" /></td>
													<td class="p-1.5 text-right font-mono font-semibold whitespace-nowrap">{{ fmt3(row.amount_ttc) }}</td>
													<td class="p-1.5 w-16"><input v-model.number="row.rs_rate" type="number" step="0.5" class="rsv-input !py-1 !text-[11px] font-mono text-right" :disabled="is_readonly" @input="recompute_line(row)" /></td>
													<td class="p-1.5 w-20"><input v-model.number="row.tva_rs" type="number" step="0.001" class="rsv-input !py-1 !text-[11px] font-mono text-right" :disabled="is_readonly" @input="recompute_line(row)" /></td>
													<td class="p-1.5 text-right font-mono font-bold text-amber-800 whitespace-nowrap">{{ fmt3(row.rs_amount) }}</td>
													<td class="p-1.5 text-right font-mono font-bold text-emerald-700 whitespace-nowrap">{{ fmt3(row.amount_served) }}</td>
													<td v-if="!is_readonly" class="p-1.5 text-center"><button type="button" class="text-gray-400 hover:text-red-600 font-bold" @click="remove_line(idx)">×</button></td>
												</tr>
											</tbody>
										</table>
									</div>
									<button v-if="!is_readonly" type="button" class="text-xs px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 font-medium text-[#2490ef]" @click="add_line">+ {{ __("Ajouter ligne") }}</button>
								</template>

								<!-- 3 Summary KPI Cards -->
								<div class="grid grid-cols-1 sm:grid-cols-3 gap-2.5 pt-1">
									<div class="rsv-kpi-neutral rounded-lg bg-gray-50 border border-gray-200 p-2.5">
										<div class="text-[10.5px] text-gray-500 font-medium">{{ __("TVA retenue à la source") }}</div>
										<div class="font-mono text-sm font-bold text-gray-800 mt-0.5">{{ fmt3(calc.sumTvaRs) }} TND</div>
									</div>
									<div class="rsv-kpi-amber rounded-lg bg-amber-50 border border-amber-200 p-2.5">
										<div class="text-[10.5px] text-amber-800 font-medium">{{ __("Montant retenu (Débit 434204)") }}</div>
										<div class="font-mono text-sm font-bold text-amber-900 mt-0.5">{{ fmt3(calc.sumRs) }} TND</div>
									</div>
									<div class="rsv-kpi-green rounded-lg bg-emerald-50 border border-emerald-200 p-2.5">
										<div class="text-[10.5px] text-emerald-800 font-medium">{{ __("Montant servi (Net reçu)") }}</div>
										<div class="font-mono text-sm font-bold text-emerald-900 mt-0.5">{{ fmt3(calc.sumServi) }} TND</div>
									</div>
								</div>
							</div>

							<!-- Compact QR Authentification Strip -->
							<div class="rsv-card p-3 grid grid-cols-1 sm:grid-cols-3 gap-2.5 items-end">
								<div>
									<label class="rsv-label">{{ __("QR Authentification TEJ") }}</label>
									<select v-model="doc.qr_present" class="rsv-input" :disabled="is_readonly">
										<option value="Present (Bottom-Left)">Present (Bottom-Left)</option>
										<option value="Missing">Missing</option>
									</select>
								</div>
								<div class="sm:col-span-2">
									<label class="rsv-label">{{ __("QR Payload") }}</label>
									<input v-model="doc.qr_payload" type="text" class="rsv-input font-mono text-[11px]" :disabled="is_readonly" :placeholder="__('Donnée QR extraite (optionnel)…')" />
								</div>
							</div>
						</div>

						<!-- ========== TAB 2: STRUCTURE & VLM ========== -->
						<div v-show="active_tab === 'schema'" class="space-y-3">
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div>
									<h3 class="text-xs font-bold text-gray-900">{{ __("Schéma d'extraction VLM / DocType") }} <span class="font-mono text-blue-700">RS Vente</span></h3>
									<p class="text-[11px] text-gray-500">{{ __("Définit comment le modèle lit un certificat TEJ côté client (Payeur = Tiers).") }}</p>
								</div>
								<button type="button" class="px-2.5 py-1.5 rounded-lg bg-gray-900 hover:bg-gray-800 text-white text-[11px] font-semibold" @click="add_field_open = !add_field_open">
									+ {{ __("Ajouter champ") }}
								</button>
							</div>

							<div v-if="add_field_open" class="rsv-info-banner rounded-xl border border-blue-200 bg-blue-50/40 p-3 grid grid-cols-1 sm:grid-cols-4 gap-2 items-end">
								<div>
									<label class="rsv-label">{{ __("Clé JSON") }}</label>
									<input v-model="new_field.key" type="text" class="rsv-input font-mono text-xs" placeholder="code_banque" />
								</div>
								<div>
									<label class="rsv-label">{{ __("Type") }}</label>
									<select v-model="new_field.type" class="rsv-input text-xs">
										<option>Data</option>
										<option>Currency (TND)</option>
										<option>Date</option>
										<option>Percent</option>
									</select>
								</div>
								<div>
									<label class="rsv-label">{{ __("Règle VLM") }}</label>
									<input v-model="new_field.rule" type="text" class="rsv-input text-xs" :placeholder="__('Extraire depuis…')" />
								</div>
								<button type="button" class="h-[34px] rounded-lg bg-[#2490ef] hover:bg-blue-600 text-white text-xs font-semibold" @click="save_new_field">{{ __("Ajouter") }}</button>
							</div>

							<div class="rsv-card overflow-hidden">
								<table class="w-full text-left border-collapse text-xs">
									<thead>
										<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
											<th class="px-3 py-2">{{ __("Champ DocType") }}</th>
											<th class="px-3 py-2">{{ __("Type") }}</th>
											<th class="px-3 py-2">{{ __("Mapping PDF TEJ") }}</th>
											<th class="px-3 py-2 text-center w-[70px]">{{ __("Requis") }}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-gray-100">
										<tr v-for="f in schema_fields" :key="f.key" class="hover:bg-blue-50/40 cursor-pointer" :class="active_field === f.key ? 'bg-blue-50/60' : ''" @click="select_field(f.key)">
											<td class="px-3 py-2 font-mono font-semibold text-blue-700">{{ f.key }}</td>
											<td class="px-3 py-2 text-gray-600">{{ f.type }}</td>
											<td class="px-3 py-2 text-gray-700">{{ f.rule }}</td>
											<td class="px-3 py-2 text-center">
												<span :class="f.req ? 'text-emerald-600 font-bold' : 'text-gray-400'">{{ f.req ? __("Oui") : __("Non") }}</span>
											</td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>

						<!-- ========== TAB 3: JSON & PROMPT ========== -->
						<div v-show="active_tab === 'json'" class="space-y-3.5">
							<div class="rsv-card overflow-hidden">
								<div class="px-3.5 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Prompt Système VLM / OCR (RS Vente)") }}</span>
									<button type="button" class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold" @click="copy_text(prompt_text, 'Prompt VLM')">{{ __("Copier Prompt") }}</button>
								</div>
								<pre class="p-3.5 text-[11px] font-mono whitespace-pre-wrap leading-relaxed m-0 overflow-x-auto">{{ prompt_text }}</pre>
							</div>
							<div class="rsv-card overflow-hidden">
								<div class="px-3.5 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Sortie JSON live (extraite)") }}</span>
									<button type="button" class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold" @click="copy_text(json_text, 'JSON')">{{ __("Copier JSON") }}</button>
								</div>
								<pre class="p-3.5 text-[11px] font-mono overflow-x-auto m-0 leading-relaxed">{{ json_text }}</pre>
							</div>
						</div>

						<!-- ========== TAB 4: ÉCRITURE & LETTRAGE ========== -->
						<div v-show="active_tab === 'od'" class="space-y-3.5">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="OD"
								tiers-title="Clients (411*)"
								:preview-lines="rsv_preview_lines"
								:prechecks="rsv_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '') + '-' + calc.sumRs"
								@open-entry="open_entry_action"
								@view-entry="view_entry_action"
							/>

							<!-- Client payment reconciliation summary card -->
							<div class="rsv-card p-3.5 space-y-2 text-xs">
								<div class="font-bold text-gray-800">{{ __("Réconciliation du règlement client") }}</div>
								<div class="space-y-1 font-mono text-[11.5px] text-gray-700">
									<div class="flex justify-between">
										<span class="font-sans">{{ __("Facture client TTC (411000)") }}</span>
										<strong>{{ fmt3(calc.sumTtc) }} TND</strong>
									</div>
									<div class="flex justify-between text-amber-800">
										<span class="font-sans">(−) {{ __("Retenue à la source subie (434204") }} · {{ calc.rate.toFixed(1) }}%)</span>
										<strong>−{{ fmt3(calc.sumRs) }} TND</strong>
									</div>
									<div v-if="calc.sumTvaRs > 0" class="flex justify-between text-amber-800">
										<span class="font-sans">(−) {{ __("TVA retenue à la source") }}</span>
										<strong>−{{ fmt3(calc.sumTvaRs) }} TND</strong>
									</div>
									<div class="flex justify-between text-emerald-700 pt-1.5 border-t border-gray-200">
										<span class="font-sans font-semibold">(=) {{ __("Encaissement banque net attendu (532*)") }}</span>
										<strong>{{ fmt3(calc.sumServi) }} TND</strong>
									</div>
								</div>
							</div>
						</div>
					</div>
				</section>
			</main>
		</template>

		<!-- ═══ RIGHT-SIDE PDF/HTML ENGINE PREVIEW PANE (opened from List View) ═══ -->
		<div v-if="preview_open" class="fixed inset-0 z-[1050] flex justify-end">
			<div class="fixed inset-0 bg-slate-900/35 backdrop-blur-[1px]" @click="preview_open = false"></div>
			<aside class="relative z-10 w-full max-w-[760px] h-full bg-white shadow-2xl border-l border-gray-300 flex flex-col">
				<div class="px-4 py-3 bg-white border-b border-gray-200 flex items-center justify-between gap-2 shrink-0">
					<div class="min-w-0">
						<div class="text-sm font-semibold text-gray-900 truncate">{{ __("Aperçu RS Vente — Print Designer") }}</div>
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
					<div v-if="preview_loading" class="m-auto bg-white border border-gray-200 rounded-lg px-5 py-3 text-xs text-gray-600 shadow-sm">{{ __("Génération de l'aperçu RS Vente...") }}</div>
					<div v-else-if="preview_error" class="m-auto max-w-md bg-red-50 border border-red-200 rounded-lg p-4 text-xs text-red-700">{{ preview_error }}</div>
					<iframe v-else-if="preview_view === 'pdf' && preview_pdf_url" :src="preview_pdf_url" class="w-full h-full bg-white rounded-md shadow border border-gray-300" title="RS Vente PDF Preview"></iframe>
					<iframe v-else-if="preview_html" ref="preview_iframe_ref" :srcdoc="preview_html" class="w-full h-full bg-white rounded-md shadow border border-gray-300" title="RS Vente HTML Preview"></iframe>
				</div>
			</aside>
		</div>
		<SaisieEcritureDrawer
			:open="entry_drawer_open"
			:source-doctype="DOCTYPE"
			:source-name="entry_drawer_name || doc.name || ''"
			:suggested-lines="entry_drawer_name === doc.name ? rsv_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.rsv-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.rsv-card { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.rsv-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 10px; font-size: 12.5px; color: #111827; transition: border-color .15s ease, box-shadow .15s ease; }
.rsv-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.rsv-input:disabled { opacity: 0.72; cursor: not-allowed; }
.rsv-label { display: flex; font-size: 11px; font-weight: 500; color: #4b5563; margin-bottom: 3px; }

/* Espresso dark mode (deep + global so PDF viewer and child panels inherit) */
.rsv-island.is-dark, :global([data-theme="dark"] .rsv-island) { background: #171717 !important; color: #f8f8f8 !important; color-scheme: dark; }
.rsv-island.is-dark :deep(.rsv-card), :global([data-theme="dark"] .rsv-island .rsv-card) { background: #1f1f1f !important; border-color: #343434 !important; }
.rsv-island.is-dark :deep(.bg-white), :global([data-theme="dark"] .rsv-island .bg-white) { background-color: #1f1f1f !important; }
.rsv-island.is-dark :deep(.bg-white\/80), :global([data-theme="dark"] .rsv-island .bg-white\/80) { background-color: rgba(31, 31, 31, 0.92) !important; }
.rsv-island.is-dark :deep(.bg-gray-50), .rsv-island.is-dark :deep(.bg-gray-50\/70), .rsv-island.is-dark :deep(.bg-gray-50\/50),
.rsv-island.is-dark :deep(.bg-\[\#f8f9fb\]), .rsv-island.is-dark :deep(.bg-\[\#f4f5f7\]), .rsv-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .rsv-island .bg-gray-50), :global([data-theme="dark"] .rsv-island .bg-gray-50\/70), :global([data-theme="dark"] .rsv-island .bg-gray-50\/50),
:global([data-theme="dark"] .rsv-island .bg-\[\#f8f9fb\]), :global([data-theme="dark"] .rsv-island .bg-\[\#f4f5f7\]), :global([data-theme="dark"] .rsv-island .bg-\[\#f5f6f8\]) { background-color: #1a1a1a !important; }
.rsv-island.is-dark :deep(.bg-\[\#e9edf2\]), .rsv-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .rsv-island .bg-\[\#e9edf2\]), :global([data-theme="dark"] .rsv-island .bg-gray-100) { background-color: #171717 !important; }
.rsv-island.is-dark :deep(.bg-gray-200), :global([data-theme="dark"] .rsv-island .bg-gray-200) { background-color: #2e2e2e !important; }
.rsv-island.is-dark :deep(.bg-blue-50), .rsv-island.is-dark :deep(.bg-blue-50\/25), .rsv-island.is-dark :deep(.bg-blue-50\/40), .rsv-island.is-dark :deep(.bg-blue-100),
:global([data-theme="dark"] .rsv-island .bg-blue-50), :global([data-theme="dark"] .rsv-island .bg-blue-50\/25), :global([data-theme="dark"] .rsv-island .bg-blue-50\/40), :global([data-theme="dark"] .rsv-island .bg-blue-100) { background-color: rgba(37, 99, 235, 0.16) !important; }
.rsv-island.is-dark :deep(.bg-emerald-50), .rsv-island.is-dark :deep(.bg-emerald-50\/40), .rsv-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .rsv-island .bg-emerald-50), :global([data-theme="dark"] .rsv-island .bg-emerald-50\/40), :global([data-theme="dark"] .rsv-island .bg-emerald-100) { background-color: rgba(5, 150, 105, 0.16) !important; }
.rsv-island.is-dark :deep(.bg-amber-50), .rsv-island.is-dark :deep(.bg-amber-50\/40), .rsv-island.is-dark :deep(.bg-amber-50\/70), .rsv-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .rsv-island .bg-amber-50), :global([data-theme="dark"] .rsv-island .bg-amber-50\/40), :global([data-theme="dark"] .rsv-island .bg-amber-50\/70), :global([data-theme="dark"] .rsv-island .bg-amber-100) { background-color: rgba(217, 119, 6, 0.18) !important; }
.rsv-island.is-dark :deep(.bg-rose-50), .rsv-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .rsv-island .bg-rose-50), :global([data-theme="dark"] .rsv-island .bg-red-50) { background-color: rgba(225, 29, 72, 0.16) !important; }
.rsv-island.is-dark :deep(.rsv-info-banner), :global([data-theme="dark"] .rsv-island .rsv-info-banner) { background: rgba(37, 99, 235, 0.12) !important; border-color: rgba(59, 130, 246, 0.35) !important; color: #bfdbfe !important; }
.rsv-island.is-dark :deep(.rsv-warn-banner), :global([data-theme="dark"] .rsv-island .rsv-warn-banner) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; color: #fde68a !important; }
.rsv-island.is-dark :deep(.rsv-party-payer), .rsv-island.is-dark :deep(.rsv-party-cli), .rsv-island.is-dark :deep(.rsv-kpi-blue),
:global([data-theme="dark"] .rsv-island .rsv-party-payer), :global([data-theme="dark"] .rsv-island .rsv-party-cli), :global([data-theme="dark"] .rsv-island .rsv-kpi-blue) { background: rgba(37, 99, 235, 0.09) !important; border-color: rgba(59, 130, 246, 0.3) !important; }
.rsv-island.is-dark :deep(.rsv-party-benef), .rsv-island.is-dark :deep(.rsv-party-ent), .rsv-island.is-dark :deep(.rsv-kpi-neutral),
:global([data-theme="dark"] .rsv-island .rsv-party-benef), :global([data-theme="dark"] .rsv-island .rsv-party-ent), :global([data-theme="dark"] .rsv-island .rsv-kpi-neutral) { background: #1c1c1c !important; border-color: #343434 !important; }
.rsv-island.is-dark :deep(.rsv-kpi-amber), :global([data-theme="dark"] .rsv-island .rsv-kpi-amber) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; }
.rsv-island.is-dark :deep(.rsv-kpi-green), :global([data-theme="dark"] .rsv-island .rsv-kpi-green) { background: rgba(5, 150, 105, 0.14) !important; border-color: rgba(16, 185, 129, 0.35) !important; }
.rsv-island.is-dark :deep(.rsv-dropdown), :global([data-theme="dark"] .rsv-island .rsv-dropdown) { background: #262626 !important; border-color: #3f3f3f !important; }
.rsv-island.is-dark :deep(.border-gray-300), .rsv-island.is-dark :deep(.border-gray-200), .rsv-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .rsv-island .border-gray-300), :global([data-theme="dark"] .rsv-island .border-gray-200), :global([data-theme="dark"] .rsv-island .border-gray-100) { border-color: #383838 !important; }
.rsv-island.is-dark :deep(.border-blue-200), :global([data-theme="dark"] .rsv-island .border-blue-200) { border-color: rgba(59, 130, 246, 0.35) !important; }
.rsv-island.is-dark :deep(.border-emerald-200), :global([data-theme="dark"] .rsv-island .border-emerald-200) { border-color: rgba(16, 185, 129, 0.35) !important; }
.rsv-island.is-dark :deep(.border-amber-200), :global([data-theme="dark"] .rsv-island .border-amber-200) { border-color: rgba(245, 158, 11, 0.35) !important; }
.rsv-island.is-dark :deep(.border-rose-200), .rsv-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .rsv-island .border-rose-200), :global([data-theme="dark"] .rsv-island .border-red-200) { border-color: rgba(244, 63, 94, 0.35) !important; }
.rsv-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.rsv-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rsv-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rsv-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) { border-color: #2c2c2c !important; }
.rsv-island.is-dark :deep(.text-gray-900), .rsv-island.is-dark :deep(.text-gray-800), .rsv-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .rsv-island .text-gray-900), :global([data-theme="dark"] .rsv-island .text-gray-800), :global([data-theme="dark"] .rsv-island .text-gray-700) { color: #f3f3f3 !important; }
.rsv-island.is-dark :deep(.text-gray-600), .rsv-island.is-dark :deep(.text-gray-500), .rsv-island.is-dark :deep(.text-gray-400), .rsv-island.is-dark :deep(.rsv-label),
:global([data-theme="dark"] .rsv-island .text-gray-600), :global([data-theme="dark"] .rsv-island .text-gray-500), :global([data-theme="dark"] .rsv-island .text-gray-400), :global([data-theme="dark"] .rsv-island .rsv-label) { color: #a3a3a3 !important; }
.rsv-island.is-dark :deep(.text-amber-800), .rsv-island.is-dark :deep(.text-amber-900), .rsv-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .rsv-island .text-amber-800), :global([data-theme="dark"] .rsv-island .text-amber-900), :global([data-theme="dark"] .rsv-island .text-amber-700) { color: #fcd34d !important; }
.rsv-island.is-dark :deep(.text-emerald-700), .rsv-island.is-dark :deep(.text-emerald-800), .rsv-island.is-dark :deep(.text-emerald-900), .rsv-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .rsv-island .text-emerald-700), :global([data-theme="dark"] .rsv-island .text-emerald-800), :global([data-theme="dark"] .rsv-island .text-emerald-900), :global([data-theme="dark"] .rsv-island .text-emerald-600) { color: #6ee7b7 !important; }
.rsv-island.is-dark :deep(.text-blue-900), .rsv-island.is-dark :deep(.text-blue-800), .rsv-island.is-dark :deep(.text-blue-700), .rsv-island.is-dark :deep(.text-blue-600),
:global([data-theme="dark"] .rsv-island .text-blue-900), :global([data-theme="dark"] .rsv-island .text-blue-800), :global([data-theme="dark"] .rsv-island .text-blue-700), :global([data-theme="dark"] .rsv-island .text-blue-600) { color: #93c5fd !important; }
.rsv-island.is-dark :deep(.text-rose-700), .rsv-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .rsv-island .text-rose-700), :global([data-theme="dark"] .rsv-island .text-red-700) { color: #fda4af !important; }
.rsv-island.is-dark :deep(input), .rsv-island.is-dark :deep(select), .rsv-island.is-dark :deep(textarea),
:global([data-theme="dark"] .rsv-island input), :global([data-theme="dark"] .rsv-island select), :global([data-theme="dark"] .rsv-island textarea) { background-color: #242424 !important; border-color: #3e3e3e !important; color: #f8f8f8 !important; color-scheme: dark; }
.rsv-island.is-dark :deep(.rsv-cell), .rsv-island.is-dark :deep(.rsv-cell-inp),
:global([data-theme="dark"] .rsv-island .rsv-cell), :global([data-theme="dark"] .rsv-island .rsv-cell-inp) { background-color: transparent !important; border-color: transparent !important; color: #f3f3f3 !important; }
.rsv-island.is-dark :deep(.rsv-cell:focus), .rsv-island.is-dark :deep(.rsv-cell-inp:focus),
:global([data-theme="dark"] .rsv-island .rsv-cell:focus), :global([data-theme="dark"] .rsv-island .rsv-cell-inp:focus) { background-color: #262626 !important; border-color: #2490ef !important; }
.rsv-island.is-dark :deep(tr:hover), :global([data-theme="dark"] .rsv-island tr:hover) { background-color: #262626 !important; }
.rsv-island.is-dark :deep(.hover\:bg-gray-50:hover), .rsv-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .rsv-island .hover\:bg-gray-50:hover), :global([data-theme="dark"] .rsv-island .hover\:bg-gray-100:hover) { background-color: #292929 !important; }
</style>

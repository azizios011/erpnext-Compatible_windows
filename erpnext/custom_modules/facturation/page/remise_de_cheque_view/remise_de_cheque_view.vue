<!-- Remise de Cheque — Frappe UI split-view OCR/VLM Studio island page for Tunisian
     cheque deposit slips (Journal BQ), backed by Remise de Cheque + Remise de Cheque Detail
     child table + FacturePdfViewer + EcritureLettragePanel. Native Frappe Desk header only,
     Espresso dark mode, 20-digit RIB check, handwritten-total discrepancy detection,
     stamp/signature verification, and 511200 transit accounting preview. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "Remise de Cheque";
const TITLE = "Remise de Cheque";
const PAGE_SIZE = 50;

const TN_BANK_CODES = {
	"01": "ATB",
	"02": "BFT",
	"03": "BNA",
	"04": "ATTIJARI",
	"05": "BT",
	"07": "AMEN",
	"08": "BIAT",
	"10": "STB",
	"11": "UBCI",
	"12": "UIB",
	"14": "BH",
	"17": "POSTE",
	"20": "BTK",
	"21": "TSB",
	"23": "QNB",
	"24": "BTE",
	"25": "ZITOUNA",
	"26": "BTL",
	"28": "ABC",
	"29": "AL BARAKA",
	"32": "WIFAK",
};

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
	if (v === null || v === undefined || v === "") return 0;
	const cleaned = String(v).replace(/\s/g, "").replace(",", ".");
	const n = parseFloat(cleaned);
	return Number.isFinite(n) ? n : 0;
}
function round3(v) {
	return Math.round(flt(v) * 1000) / 1000;
}
function fmt3(v) {
	const n = round3(v);
	if (Math.abs(n) < 0.0004) return "0,000";
	const [i, d] = Math.abs(n).toFixed(3).split(".");
	return `${n < 0 ? "−" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
}
function extract_error(err) {
	if (!err) return __("Erreur inconnue.");
	if (typeof err === "string") return err;
	if (err._server_messages) {
		try {
			const arr = JSON.parse(err._server_messages);
			return arr
				.map((m) => {
					try {
						return JSON.parse(m).message;
					} catch {
						return m;
					}
				})
				.join(" ");
		} catch {
			/* fall through */
		}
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
		try {
			document.execCommand("copy");
			toast(__("{0} copié.", [label]), "blue");
		} finally {
			document.body.removeChild(ta);
		}
	}
}
function download_json_file(filename, content) {
	const blob = new Blob([content], { type: "application/json" });
	const url = URL.createObjectURL(blob);
	const a = document.createElement("a");
	a.href = url;
	a.download = filename;
	a.click();
	URL.revokeObjectURL(url);
	toast(__("Export JSON téléchargé."), "blue");
}
function go_page(page_name) {
	if (!page_name) return;
	frappe.set_route(page_name);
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

const mode = ref("list");
const is_readonly = computed(() => mode.value === "inspect");
const show_viewer = ref(true);
const active_tab = ref("bordereau");
const active_field = ref("");
const active_hint = ref("");
const uploading = ref(false);
const saving = ref(false);

// ── List state & KPIs ────────────────────────────────────────────────────────
const list_loading = ref(false);
const rows = ref([]);
const total_count = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");
const list_control = ref("all");

const list_kpis = computed(() => {
	let total_tnd = 0;
	let pending_tnd = 0;
	let ecart_count = 0;
	let cheque_count = 0;
	for (const r of rows.value) {
		const amt = flt(r.total_amount) || flt(r.sum_amount);
		total_tnd += amt;
		cheque_count += parseInt(r.check_count, 10) || 0;
		if (r.entry_status !== "Comptabilisee") pending_tnd += amt;
		if (r.control_status === "Écart") ecart_count++;
	}
	return {
		total_tnd: round3(total_tnd),
		pending_tnd: round3(pending_tnd),
		ecart_count,
		cheque_count,
	};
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
		if (list_control.value !== "all") filters.push(["control_status", "=", list_control.value]);
		const q = list_search.value.trim();
		const or_filters = q
			? [
					["name", "like", `%${q}%`],
					["reference_number", "like", `%${q}%`],
					["bank_account", "like", `%${q}%`],
					["bank_name", "like", `%${q}%`],
					["rib", "like", `%${q}%`],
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
					"reference_number",
					"bank_account",
					"bank_name",
					"branch",
					"rib",
					"posting_date",
					"file_name",
					"check_count",
					"sum_amount",
					"total_amount",
					"diff_amount",
					"control_status",
					"stamp_label",
					"status",
					"ocr_status",
					"entry_status",
					"entry_doctype",
					"entry",
				],
				order_by: "posting_date desc, modified desc",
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
function empty_doc() {
	const today = frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10);
	const ctx = context_obj() || {};
	return {
		name: "",
		mvt: "",
		journal: "BQ",
		entreprise: ctx.entreprise || "",
		exercice: ctx.exercice || "",
		bank_account: "",
		bank_name: "",
		branch: "",
		opened_at: "",
		rib: "",
		beneficiary_name: ctx.entreprise_label || "",
		depositor_name: "",
		currency: "TND",
		stamp_label: "",
		signature_present: 0,
		posting_date: today,
		transfer_date: "",
		reference_number: "",
		file_name: "",
		attachment: "",
		cheques: [],
		check_count: 0,
		sum_amount: 0,
		total_amount: 0,
		diff_amount: 0,
		control_status: "Non vérifié",
		amount_in_words: "",
		status: "Pending",
		ocr_status: "Non traite",
		ocr_confidence: 0,
		entry_status: "Non saisie",
		entry_doctype: "",
		entry: "",
		description: "",
		ocr_boxes_json: "",
		ocr_raw_json: "",
	};
}

const doc = reactive(empty_doc());
const ocr_boxes = ref([]);
let local_key_seq = 1;

function parse_boxes(raw) {
	if (!raw) return [];
	if (Array.isArray(raw)) return raw;
	try {
		const p = JSON.parse(raw);
		return Array.isArray(p) ? p : [];
	} catch {
		return [];
	}
}

// ── Bank autocomplete (real Banque DocType) ──────────────────────────────────
const bank_options = ref([]);
const bank_dropdown = ref(false);
const selected_banque_meta = ref(null);

async function search_banks(q = "") {
	bank_options.value =
		(await frappe.xcall("frappe.client.get_list", {
			doctype: "Banque",
			filters: { disabled: 0 },
			or_filters: q
				? [
						["name", "like", `%${q}%`],
						["bank_name", "like", `%${q}%`],
						["agency", "like", `%${q}%`],
						["rib", "like", `%${q}%`],
				  ]
				: undefined,
			fields: ["name", "bank_name", "agency", "account", "currency", "rib", "iban"],
			order_by: "bank_name asc",
			limit_page_length: 25,
		})) || [];
}

function select_bank(b) {
	doc.bank_account = b.name;
	selected_banque_meta.value = b;
	if (!doc.bank_name) doc.bank_name = b.bank_name || b.name;
	if (!doc.branch && b.agency) doc.branch = b.agency;
	if (b.currency) doc.currency = b.currency;
	if (!doc.rib && b.rib) doc.rib = b.rib;
	bank_dropdown.value = false;
}

async function load_bank_meta(name) {
	if (!name) {
		selected_banque_meta.value = null;
		return;
	}
	try {
		selected_banque_meta.value = await frappe.xcall("frappe.client.get_value", {
			doctype: "Banque",
			filters: { name },
			fieldname: ["name", "bank_name", "agency", "account", "currency", "rib", "iban"],
		});
	} catch {
		selected_banque_meta.value = null;
	}
}

// ── RIB validation (20-digit Tunisian RIB + modulo 97) ───────────────────────
const rib_info = computed(() => {
	const digits = String(doc.rib || "").replace(/\D/g, "");
	if (!digits) return { valid: null, length: 0, bank: "", message: "" };
	const code = digits.slice(0, 2);
	const bank = TN_BANK_CODES[code] || "";
	if (digits.length !== 20) {
		return { valid: false, length: digits.length, bank, message: __("{0}/20 chiffres", [digits.length]) };
	}
	// Mod-97 check using BigInt for exact 20-digit arithmetic
	let modOk = true;
	try {
		const base = BigInt(digits.slice(0, 18)) * 100n;
		const key = Number(97n - (base % 97n));
		const given = parseInt(digits.slice(18, 20), 10);
		modOk = key === given;
	} catch {
		modOk = true;
	}
	return {
		valid: modOk,
		length: 20,
		bank,
		message: modOk ? __("RIB valide{0}", [bank ? ` · ${bank}` : ""]) : __("Clé RIB invalide (mod 97)"),
	};
});

// ── Math Check (Sum of Cheques vs Handwritten Total) ─────────────────────────
const sum_cheques = computed(() =>
	round3(doc.cheques.reduce((s, c) => s + flt(c.amount), 0))
);

const math_check = computed(() => {
	const sum = sum_cheques.value;
	const manu = round3(doc.total_amount);
	if (!manu) {
		return { sum, manu, diff: 0, status: "Non vérifié" };
	}
	const diff = round3(manu - sum);
	return { sum, manu, diff, status: Math.abs(diff) <= 0.001 ? "Vérifié" : "Écart" };
});

const low_conf_rows = computed(() =>
	doc.cheques.filter((c) => flt(c.ocr_confidence) > 0 && flt(c.ocr_confidence) < 85)
);

const suggested_fix = computed(() => {
	if (math_check.value.status !== "Écart" || low_conf_rows.value.length !== 1) return null;
	const target = low_conf_rows.value[0];
	const nextAmt = round3(flt(target.amount) + math_check.value.diff);
	if (nextAmt <= 0) return null;
	return { key: target._key, drawer: target.drawer || target.check_number || "#", oldAmt: round3(target.amount), newAmt: nextAmt };
});

function apply_suggested_fix() {
	if (!suggested_fix.value) return;
	const row = doc.cheques.find((c) => c._key === suggested_fix.value.key);
	if (!row) return;
	row.amount = suggested_fix.value.newAmt;
	row.ocr_confidence = 99;
	toast(__("Montant ajusté à {0} TND · Écart 0,000.", [fmt3(row.amount)]), "green");
}

function set_total_from_sum() {
	doc.total_amount = sum_cheques.value;
	toast(__("Total manuscrit aligné sur la somme des lignes ({0} TND).", [fmt3(doc.total_amount)]), "blue");
}

const status_badge = computed(() => {
	if (math_check.value.status === "Vérifié") {
		return { label: `Écart ${fmt3(0)}`, tone: "ok" };
	}
	if (math_check.value.status === "Écart") {
		return { label: `Écart ${fmt3(Math.abs(math_check.value.diff))}`, tone: "warn" };
	}
	if (doc.ocr_status === "Termine") {
		const conf = Math.round(flt(doc.ocr_confidence));
		return { label: conf ? `OCR Traité · ${conf}%` : "OCR Traité", tone: "ok" };
	}
	if (doc.ocr_status === "En cours") return { label: "OCR En cours…", tone: "info" };
	if (doc.ocr_status === "Echec") return { label: "OCR Échec", tone: "err" };
	return {
		label: doc.attachment ? __("Fichier prêt pour OCR") : __("Aucun bordereau chargé"),
		tone: doc.attachment ? "info" : "neutral",
	};
});

// ── File Upload (wired to FacturePdfViewer) ──────────────────────────────────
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
		toast(__("Bordereau de remise joint avec succès."), "green");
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
function select_field(fieldName) {
	active_field.value = fieldName || "";
	active_hint.value = fieldName ? __("Champ sélectionné : {0}", [fieldName]) : "";
}

// ── Prompt & Live JSON ───────────────────────────────────────────────────────
const prompt_text = `Tu es un extracteur OCR/VLM pour bordereaux tunisiens de Remise de chèques (BTK, ATB, BIAT, STB, etc.).

1. Extraire l'en-tête : banque_depositaire, numero_bordereau, agence, ouvert_a, rib_beneficiaire (20 chiffres), nom_beneficiaire, date_operation (YYYY-MM-DD), cachet_banque_date, signature_presente.
2. Pour chaque ligne manuscrite remplie du tableau :
   - tireur (nom de la société/client émetteur)
   - banque_tiree (ex: BIAT, Al Baraka)
   - numero_cheque (chiffres exacts)
   - montant_tnd (float, 3 décimales exactes)
   - confiance_ocr (0..100)
3. Extraire indépendamment nombre_cheques_ecrit et montant_total_ecrit.
4. Signaler tout écart entre sum(montant_tnd) et montant_total_ecrit sans inventer de correction silencieuse.`;

const json_text = computed(() =>
	JSON.stringify(
		{
			doctype: DOCTYPE,
			name: doc.name || null,
			bank_account: doc.bank_account || null,
			banque_depositaire: doc.bank_name || null,
			numero_bordereau: doc.reference_number || null,
			agence: doc.branch || null,
			ouvert_a: doc.opened_at || null,
			rib_beneficiaire: doc.rib || null,
			beneficiaire: doc.beneficiary_name || null,
			date_operation: doc.posting_date || null,
			cachet_banque: doc.stamp_label || null,
			signature_presente: Boolean(doc.signature_present),
			nombre_cheques: doc.cheques.length,
			somme_lignes_tnd: math_check.value.sum,
			total_manuscrit_tnd: math_check.value.manu,
			ecart_tnd: math_check.value.diff,
			cheques: doc.cheques.map((c) => ({
				tireur: c.drawer || "",
				customer: c.customer || null,
				banque_tiree: c.drawee_bank || "",
				numero_cheque: c.check_number || "",
				check_date: c.check_date || null,
				montant_tnd: round3(c.amount),
				confiance_ocr: Math.round(flt(c.ocr_confidence)),
			})),
		},
		null,
		2
	)
);

// ── 511200 Accounting Schema & EcritureLettragePanel preview ─────────────────
const bank_acct_label = computed(
	() => selected_banque_meta.value?.account || `532200 · ${doc.bank_name || doc.bank_account || "Banque"}`
);
const compta_rows = computed(() => {
	const total = math_check.value.sum;
	const slip = doc.reference_number || doc.name || "—";
	return [
		{ step: "1. Dépôt bordereau", acct: "511200 · Chèques à encaisser", lib: `Remise chèques ${slip}`, d: total, c: 0 },
		...doc.cheques.map((ch) => ({
			step: "1. Soldes clients",
			acct: `411000 · ${ch.drawer || ch.customer || "Client"}`,
			lib: `CHQ ${ch.drawee_bank || ""} n°${ch.check_number || ""}`.trim(),
			d: 0,
			c: round3(ch.amount),
		})),
		{ step: "2. À l'encaissement relevé", acct: bank_acct_label.value, lib: `Encaissement ${slip}`, d: total, c: 0 },
		{ step: "2. Apurement transit", acct: "511200 · Chèques à encaisser", lib: `Clôture remise ${slip}`, d: 0, c: total },
	];
});

const rc_preview_lines = computed(() => {
	const total = math_check.value.sum;
	if (!total) return [];
	const slip = doc.reference_number || doc.name || "—";
	return [
		{ account: "511200 · Chèques à encaisser", libelle: `Remise ${slip}`, debit: total, credit: 0, tone: "accent" },
		...doc.cheques.map((ch) => ({
			account: `411000 · ${ch.drawer || ch.customer || "Client"}`,
			libelle: `CHQ ${ch.check_number || ""}`,
			debit: 0,
			credit: round3(ch.amount),
		})),
	];
});

const rc_prechecks = computed(() => [
	{
		label: __("Écart Somme chèques vs Total manuscrit"),
		value: math_check.value.status === "Vérifié" ? "0,000 TND ✓" : `${fmt3(Math.abs(math_check.value.diff))} TND`,
		tone: math_check.value.status === "Vérifié" ? "ok" : math_check.value.status === "Écart" ? "warn" : "ok",
	},
	{
		label: __("RIB bénéficiaire (20 chiffres mod 97)"),
		value: rib_info.value.message || __("Non renseigné"),
		tone: rib_info.value.valid === true ? "ok" : rib_info.value.valid === false ? "warn" : "ok",
	},
	{
		label: __("Cachet banque / Signature"),
		value: doc.stamp_label ? doc.stamp_label : doc.signature_present ? __("Signature présente") : __("À vérifier"),
		tone: doc.stamp_label && doc.signature_present ? "ok" : "warn",
	},
]);

// ── CRUD ─────────────────────────────────────────────────────────────────────
function normalize_cheque(r = {}) {
	return {
		_key: local_key_seq++,
		drawer: r.drawer || r.customer || "",
		customer: r.customer || "",
		drawee_bank: r.drawee_bank || "",
		check_number: r.check_number || "",
		check_date: r.check_date || "",
		amount: flt(r.amount),
		ocr_confidence: r.ocr_confidence !== undefined && r.ocr_confidence !== null ? flt(r.ocr_confidence) : 100,
	};
}

function populate_doc(d) {
	const base = empty_doc();
	Object.assign(doc, base, {
		name: d.name || "",
		mvt: d.mvt || "",
		journal: d.journal || "BQ",
		entreprise: d.entreprise || base.entreprise,
		exercice: d.exercice || base.exercice,
		bank_account: d.bank_account || "",
		bank_name: d.bank_name || "",
		branch: d.branch || "",
		opened_at: d.opened_at || "",
		rib: d.rib || "",
		beneficiary_name: d.beneficiary_name || base.beneficiary_name,
		depositor_name: d.depositor_name || "",
		currency: d.currency || "TND",
		stamp_label: d.stamp_label || "",
		signature_present: d.signature_present ? 1 : 0,
		posting_date: d.posting_date || base.posting_date,
		transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "",
		file_name: d.file_name || "",
		attachment: d.attachment || "",
		check_count: parseInt(d.check_count, 10) || 0,
		sum_amount: flt(d.sum_amount),
		total_amount: flt(d.total_amount),
		diff_amount: flt(d.diff_amount),
		control_status: d.control_status || "Non vérifié",
		amount_in_words: d.amount_in_words || "",
		status: d.status || "Pending",
		ocr_status: d.ocr_status || "Non traite",
		ocr_confidence: flt(d.ocr_confidence),
		entry_status: d.entry_status || "Non saisie",
		entry_doctype: d.entry_doctype || "",
		entry: d.entry || "",
		description: d.description || "",
		ocr_boxes_json: d.ocr_boxes_json || "",
		ocr_raw_json: d.ocr_raw_json || "",
	});
	doc.cheques = Array.isArray(d.cheques) ? d.cheques.map(normalize_cheque) : [];
	ocr_boxes.value = parse_boxes(d.ocr_boxes_json);
	load_bank_meta(doc.bank_account);
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	populate_doc(d);
	mode.value = view_mode;
	active_tab.value = "bordereau";
	update_title();
	nextTick(sync_desk_buttons);
}

function open_new() {
	Object.assign(doc, empty_doc());
	selected_banque_meta.value = null;
	ocr_boxes.value = [];
	mode.value = "creation";
	active_tab.value = "bordereau";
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
	if (!doc.bank_account?.trim()) {
		toast(__("Sélectionnez une banque."), "orange");
		active_tab.value = "bordereau";
		return;
	}
	saving.value = true;
	try {
		const ctx = context_obj() || {};
		const clean_cheques = doc.cheques
			.filter((c) => (c.drawer || "").trim() || (c.check_number || "").trim() || flt(c.amount))
			.map((c) => ({
				drawer: c.drawer || "",
				customer: c.customer || null,
				drawee_bank: c.drawee_bank || "",
				check_number: c.check_number || "",
				check_date: c.check_date || null,
				amount: round3(c.amount),
				ocr_confidence: Math.round(flt(c.ocr_confidence)),
			}));

		const payload = {
			doctype: DOCTYPE,
			entreprise: doc.entreprise || ctx.entreprise,
			exercice: doc.exercice || ctx.exercice,
			bank_account: doc.bank_account,
			bank_name: doc.bank_name,
			branch: doc.branch,
			opened_at: doc.opened_at,
			rib: doc.rib,
			beneficiary_name: doc.beneficiary_name,
			depositor_name: doc.depositor_name,
			currency: doc.currency || "TND",
			stamp_label: doc.stamp_label,
			signature_present: doc.signature_present ? 1 : 0,
			posting_date: doc.posting_date,
			reference_number: doc.reference_number,
			attachment: doc.attachment,
			cheques: clean_cheques,
			total_amount: round3(doc.total_amount),
			amount_in_words: doc.amount_in_words,
			status: doc.status,
			description: doc.description,
			ocr_boxes_json: doc.ocr_boxes_json,
			ocr_raw_json: doc.ocr_raw_json,
		};

		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		toast(__("Remise de Cheque enregistrée."), "green");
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
		toast(__("Supprimé."), "blue");
		back_to_list();
	});
}

function add_cheque() {
	doc.cheques.push(
		normalize_cheque({
			drawer: "",
			drawee_bank: "",
			check_number: "",
			amount: 0,
			ocr_confidence: 100,
		})
	);
}
function remove_cheque(key) {
	doc.cheques = doc.cheques.filter((c) => c._key !== key);
}

function verify_math() {
	const m = math_check.value;
	if (!m.manu) {
		toast(__("Renseignez le Total manuscrit lu pour contrôler l'écart."), "orange");
		return;
	}
	if (m.status === "Vérifié") {
		toast(__("Totaux exacts : {0} TND (écart 0,000).", [fmt3(m.sum)]), "green");
	} else {
		toast(
			__("Écart détecté : {0} TND (lignes {1} vs manuscrit {2}).", [
				fmt3(Math.abs(m.diff)),
				fmt3(m.sum),
				fmt3(m.manu),
			]),
			"orange"
		);
	}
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
	window.erpnext?.facturation?.view_entry?.({ entry_doctype: doc.entry_doctype, entry: doc.entry });
}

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
	if (window.frappe?.get_route?.()?.[0] !== "remise-de-cheque-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;
	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouvelle Remise de Chèque"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => {
		show_viewer.value = !show_viewer.value;
		nextTick(sync_desk_buttons);
	});
	p.add_inner_button(__("Verify Math"), () => verify_math());
	p.add_inner_button(__("Export JSON"), () => {
		download_json_file(`remise_cheque_${doc.reference_number || doc.name || "brouillon"}.json`, json_text.value);
		active_tab.value = "json";
	});
	p.add_inner_button(__("Saisie écriture"), () => open_entry_action(doc.name));
	if (doc.entry) p.add_inner_button(__("Voir l'écriture"), () => view_entry_action());
	if (doc.name && mode.value !== "inspect") p.add_inner_button(__("Supprimer"), () => delete_doc());
	if (mode.value === "inspect")
		p.set_primary_action(__("Modifier"), () => {
			mode.value = "modify";
			nextTick(sync_desk_buttons);
		});
	else p.set_primary_action(__("Enregistrer"), () => save_doc());
}

function update_title() {
	const base = mode.value === "list" ? __(TITLE) : `${__(TITLE)} / ${doc.reference_number || doc.name || __("Nouveau")}`;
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
	update_title();
	handle_route();
	sync_desk_buttons();
	window.$(document).on("axeane-context-changed.rc-island", () => {
		update_title();
		load_list();
	});
	window.$(document).on("page-change.rc-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.rc-island");
	window.$(document).off("page-change.rc-island");
});
</script>

<template>
	<div class="rc-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">
			{{ render_error }}
		</div>
		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">
				{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}
			</div>
		</div>

		<!-- ==================== LIST MODE ==================== -->
		<template v-else-if="mode === 'list'">
			<div class="flex-1 min-h-0 overflow-auto p-4 space-y-4">
				<!-- 4 KPI Cards matching design -->
				<div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
					<div class="rc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Remises enregistrées") }}</div>
						<div class="font-mono text-xl font-bold text-gray-900 mt-1">{{ total_count }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ list_kpis.cheque_count }} {{ __("chèque(s)") }} · {{ context_headline }}</div>
					</div>
					<div class="rc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Montant total bordereaux") }}</div>
						<div class="font-mono text-xl font-bold text-blue-700 mt-1">{{ fmt3(list_kpis.total_tnd) }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("TND · Page affichée") }}</div>
					</div>
					<div class="rc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("En attente d'encaissement") }}</div>
						<div class="font-mono text-xl font-bold text-amber-700 mt-1">{{ fmt3(list_kpis.pending_tnd) }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("Compte 511200") }}</div>
					</div>
					<div class="rc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Écarts OCR à vérifier") }}</div>
						<div
							class="font-mono text-xl font-bold mt-1"
							:class="list_kpis.ecart_count ? 'text-amber-700' : 'text-emerald-700'"
						>
							{{ list_kpis.ecart_count }} {{ __("bordereau(x)") }}
						</div>
						<div class="text-[11px] text-gray-500 mt-0.5">
							{{ list_kpis.ecart_count ? __("Vérifier les montants manuscrits") : __("Tous bordereaux équilibrés") }}
						</div>
					</div>
				</div>

				<div class="rc-card overflow-hidden">
					<div class="px-4 py-2.5 border-b border-gray-200 bg-gray-50/70 flex items-center gap-2 flex-wrap text-xs">
						<span class="font-semibold text-gray-800 mr-1">{{ __("Bordereaux de remise de chèques") }}</span>
						<input
							v-model="list_search"
							type="text"
							class="rc-input !w-64 !py-1.5"
							:placeholder="__('Rechercher N° bordereau, banque, RIB…')"
							@keyup.enter="page = 1; load_list()"
						/>
						<select v-model="list_status" class="rc-input !w-36 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Statut : Tous") }}</option>
							<option value="Pending">Pending</option>
							<option value="Processed">Processed</option>
							<option value="Rejected">Rejected</option>
						</select>
						<select v-model="list_control" class="rc-input !w-40 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Contrôle : Tous") }}</option>
							<option value="Vérifié">{{ __("Vérifié") }}</option>
							<option value="Écart">{{ __("Écart") }}</option>
							<option value="Non vérifié">{{ __("Non vérifié") }}</option>
						</select>
						<button
							type="button"
							class="ml-auto px-3 py-1.5 rounded-lg bg-[#1d4ed8] hover:bg-blue-800 text-white text-xs font-semibold"
							@click="open_new()"
						>
							+ {{ __("Scanner un bordereau") }}
						</button>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
									<th class="px-3.5 py-2.5">{{ __("N° Bordereau") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Banque / Agence") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Date dépôt") }}</th>
									<th class="px-3.5 py-2.5 text-center">{{ __("Chèques") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Montant total (TND)") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Statut") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Action") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-gray-100">
								<tr v-if="list_loading">
									<td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td>
								</tr>
								<tr v-else-if="!rows.length">
									<td colspan="7" class="px-4 py-12 text-center text-gray-400">
										<div class="font-medium text-gray-600">{{ __("Aucune Remise de Cheque pour ce contexte.") }}</div>
										<button
											type="button"
											class="mt-3 px-3 py-1.5 rounded-lg bg-[#1d4ed8] hover:bg-blue-800 text-white text-xs font-semibold"
											@click="open_new()"
										>
											+ {{ __("Créer votre première Remise de Cheque") }}
										</button>
									</td>
								</tr>
								<tr
									v-for="r in rows"
									:key="r.name"
									class="hover:bg-blue-50/40 cursor-pointer transition"
									@click="open_doc(r.name, 'inspect')"
								>
									<td class="px-3.5 py-2.5 font-mono font-semibold text-blue-700">
										{{ r.reference_number || r.mvt || r.name }}
									</td>
									<td class="px-3.5 py-2.5">
										<div class="font-semibold text-gray-900">
											{{ r.bank_name || r.bank_account || "—" }}
											<span v-if="r.branch" class="font-normal text-gray-500">· {{ r.branch }}</span>
										</div>
										<div class="text-[11px] font-mono text-gray-500">{{ r.rib || r.file_name || "—" }}</div>
									</td>
									<td class="px-3.5 py-2.5 font-mono text-gray-700">{{ r.posting_date || "—" }}</td>
									<td class="px-3.5 py-2.5 text-center font-mono font-semibold text-gray-900">{{ r.check_count || 0 }}</td>
									<td class="px-3.5 py-2.5 text-right font-mono font-semibold text-gray-900">
										{{ fmt3(flt(r.total_amount) || flt(r.sum_amount)) }}
									</td>
									<td class="px-3.5 py-2.5">
										<span
											class="inline-flex items-center px-2 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap"
											:class="
												r.control_status === 'Vérifié'
													? 'bg-emerald-50 text-emerald-700 border-emerald-200'
													: r.control_status === 'Écart'
														? 'bg-amber-50 text-amber-800 border-amber-200'
														: r.entry_status === 'Comptabilisee'
															? 'bg-emerald-50 text-emerald-700 border-emerald-200'
															: 'bg-gray-100 text-gray-700 border-gray-200'
											"
										>
											{{
												r.control_status === "Écart"
													? `À vérifier (${fmt3(Math.abs(flt(r.diff_amount)))})`
													: r.control_status === "Vérifié"
														? __("Vérifié · 0,000")
														: r.entry_status === "Comptabilisee"
															? __("Encaissé")
															: r.status || "Pending"
											}}
										</span>
									</td>
									<td class="px-3.5 py-2.5 text-right" @click.stop>
										<button
											type="button"
											class="px-2.5 py-1 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-medium"
											@click="open_doc(r.name, 'modify')"
										>
											{{ __("Ouvrir Studio") }}
										</button>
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
				<!-- LEFT: PDF PREVIEW / DROPZONE -->
				<section
					v-show="show_viewer"
					class="lg:col-span-5 min-h-0 border-r border-gray-200 bg-white overflow-hidden flex flex-col"
				>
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

				<!-- RIGHT: OCR/VLM CHEQUE DEPOSIT STUDIO -->
				<section
					:class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'"
					class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden"
				>
					<!-- Tab Bar + Status Pill -->
					<div class="bg-white border-b border-gray-200 px-3 sm:px-4 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 overflow-x-auto">
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[12.5px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'bordereau' ? 'font-semibold border-[#1d4ed8] text-[#1d4ed8]' : 'font-medium border-transparent text-gray-500'"
								@click="active_tab = 'bordereau'"
							>
								{{ __("Bordereau & Chèques") }}
							</button>
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[12.5px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'schema' ? 'font-semibold border-[#1d4ed8] text-[#1d4ed8]' : 'font-medium border-transparent text-gray-500'"
								@click="active_tab = 'schema'"
							>
								{{ __("Structure & VLM") }}
							</button>
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[12.5px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'json' ? 'font-semibold border-[#1d4ed8] text-[#1d4ed8]' : 'font-medium border-transparent text-gray-500'"
								@click="active_tab = 'json'"
							>
								{{ __("JSON & Prompt") }}
							</button>
							<button
								type="button"
								class="py-3 px-2.5 text-xs sm:text-[12.5px] border-b-2 transition whitespace-nowrap"
								:class="active_tab === 'compta' ? 'font-semibold border-[#1d4ed8] text-[#1d4ed8]' : 'font-medium border-transparent text-gray-500'"
								@click="active_tab = 'compta'"
							>
								{{ __("Écriture 511200") }}
							</button>
						</div>
						<div class="flex items-center gap-2 shrink-0">
							<span v-if="doc.mvt" class="hidden xl:inline font-mono text-[10.5px] text-gray-400">{{ doc.mvt }}</span>
							<span
								class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap font-mono"
								:class="
									status_badge.tone === 'ok'
										? 'bg-emerald-50 text-emerald-700 border-emerald-200'
										: status_badge.tone === 'warn'
											? 'bg-amber-50 text-amber-800 border-amber-200'
											: status_badge.tone === 'err'
												? 'bg-rose-50 text-rose-700 border-rose-200'
												: status_badge.tone === 'info'
													? 'bg-blue-50 text-blue-700 border-blue-200'
													: 'bg-gray-100 text-gray-600 border-gray-200'
								"
							>
								{{ status_badge.label }}
							</span>
						</div>
					</div>

					<div class="flex-1 min-h-0 overflow-auto p-3.5 space-y-3">
						<!-- ========== TAB 1: BORDEREAU & CHÈQUES ========== -->
						<div v-show="active_tab === 'bordereau'" class="space-y-3">
							<!-- Bordereau Header Form -->
							<div class="rc-card p-3 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
								<!-- Banque Link Autocomplete -->
								<div class="relative">
									<label class="rc-label">{{ __("Banque (Lien)") }} <span class="text-rose-500 ml-0.5">*</span></label>
									<input
										v-model="doc.bank_account"
										type="text"
										class="rc-input font-semibold"
										:disabled="is_readonly"
										:placeholder="__('BTK, ATB, BIAT…')"
										@focus="if (!is_readonly) { bank_dropdown = true; search_banks(doc.bank_account); }"
										@input="bank_dropdown = true; search_banks(doc.bank_account)"
										@blur="setTimeout(() => (bank_dropdown = false), 180)"
									/>
									<div
										v-if="bank_dropdown && bank_options.length && !is_readonly"
										class="rc-dropdown absolute z-30 left-0 right-0 mt-1 rounded-lg border border-gray-200 bg-white shadow-lg max-h-52 overflow-auto"
									>
										<button
											v-for="b in bank_options"
											:key="b.name"
											type="button"
											class="w-full text-left px-3 py-2 hover:bg-blue-50 border-b border-gray-100 last:border-0 text-xs"
											@mousedown.prevent="select_bank(b)"
										>
											<div class="font-semibold text-gray-900">{{ b.bank_name || b.name }}</div>
											<div class="text-[10.5px] font-mono text-gray-500">{{ b.agency || "—" }} · {{ b.rib || b.account || "—" }}</div>
										</button>
									</div>
								</div>

								<div>
									<label class="rc-label">{{ __("N° Bordereau") }}</label>
									<input v-model="doc.reference_number" type="text" class="rc-input font-mono font-semibold" :disabled="is_readonly" :placeholder="__('1021732')" />
								</div>
								<div>
									<label class="rc-label">{{ __("Agence dépôt") }}</label>
									<input v-model="doc.branch" type="text" class="rc-input" :disabled="is_readonly" :placeholder="__('Soukra')" />
								</div>
								<div>
									<label class="rc-label">{{ __("Ouvert à") }}</label>
									<input v-model="doc.opened_at" type="text" class="rc-input" :disabled="is_readonly" :placeholder="__('El Mourouj')" />
								</div>

								<div class="sm:col-span-2">
									<label class="rc-label justify-between">
										<span>{{ __("RIB bénéficiaire (20 chiffres)") }}</span>
										<span
											v-if="rib_info.message"
											class="font-mono text-[10px]"
											:class="rib_info.valid ? 'text-emerald-700' : 'text-amber-700'"
										>
											{{ rib_info.message }}
										</span>
									</label>
									<input
										v-model="doc.rib"
										type="text"
										class="rc-input font-mono font-semibold"
										:disabled="is_readonly"
										:placeholder="__('20 032 3222101076386 90')"
									/>
								</div>
								<div>
									<label class="rc-label">{{ __("Bénéficiaire") }}</label>
									<input v-model="doc.beneficiary_name" type="text" class="rc-input" :disabled="is_readonly" />
								</div>
								<div>
									<label class="rc-label">{{ __("Date opération / Visa") }}</label>
									<input v-model="doc.posting_date" type="date" class="rc-input font-mono" :disabled="is_readonly" />
								</div>

								<div class="sm:col-span-2">
									<label class="rc-label">{{ __("Cachet banque / Visa") }}</label>
									<input v-model="doc.stamp_label" type="text" class="rc-input" :disabled="is_readonly" :placeholder="__('ex: 27 OCT. 2026 Reçu')" />
								</div>
								<div>
									<label class="rc-label">{{ __("Déposant") }}</label>
									<input v-model="doc.depositor_name" type="text" class="rc-input" :disabled="is_readonly" />
								</div>
								<div class="flex items-end pb-1">
									<label class="inline-flex items-center gap-2 text-xs font-medium text-gray-700 cursor-pointer">
										<input
											type="checkbox"
											:checked="Boolean(doc.signature_present)"
											:disabled="is_readonly"
											@change="doc.signature_present = $event.target.checked ? 1 : 0"
										/>
										<span>{{ __("Signature versante présente") }}</span>
									</label>
								</div>
							</div>

							<!-- Verification Badges Row -->
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div class="flex flex-wrap items-center gap-1.5">
									<span
										class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium border"
										:class="doc.stamp_label ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-gray-100 text-gray-600 border-gray-200'"
									>
										{{ __("Cachet") }}: {{ doc.stamp_label || __("Non détecté") }}
									</span>
									<span
										class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium border"
										:class="doc.signature_present ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-800 border-amber-200'"
									>
										{{ __("Signature") }}: {{ doc.signature_present ? __("Présente") : __("À vérifier") }}
									</span>
									<span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-mono font-medium bg-blue-50 text-blue-700 border border-blue-200">
										{{ __("Compte cible") }}: {{ bank_acct_label }}
									</span>
								</div>
								<button
									v-if="!is_readonly"
									type="button"
									class="h-[30px] px-2.5 rounded-lg bg-gray-900 hover:bg-gray-800 text-white text-xs font-medium"
									@click="add_cheque"
								>
									+ {{ __("Ajouter chèque") }}
								</button>
							</div>

							<!-- Math Reconciliation Banner -->
							<div
								class="rounded-xl border p-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
								:class="
									math_check.status === 'Vérifié'
										? 'rc-eq-ok border-emerald-200 bg-emerald-50/70'
										: math_check.status === 'Écart'
											? 'rc-eq-warn border-amber-200 bg-amber-50/70'
											: 'rc-card'
								"
							>
								<div v-if="math_check.status === 'Vérifié'" class="text-emerald-900 font-medium">
									{{ __("Contrôle mathématique validé") }} :
									<span class="font-mono font-bold">{{ fmt3(math_check.sum) }} TND</span> =
									{{ __("Total manuscrit") }} <span class="font-mono font-bold">{{ fmt3(math_check.manu) }} TND</span>
								</div>
								<div v-else-if="math_check.status === 'Écart'" class="text-amber-900 font-medium">
									{{ __("Somme des chèques") }} (<span class="font-mono font-bold">{{ fmt3(math_check.sum) }}</span>) ≠
									{{ __("Total manuscrit") }} (<span class="font-mono font-bold">{{ fmt3(math_check.manu) }}</span>) —
									{{ __("vérifiez le chiffre manuscrit.") }}
								</div>
								<div v-else class="text-gray-600">
									{{ __("Renseignez le Total manuscrit lu ci-dessous pour activer le double contrôle.") }}
								</div>

								<div class="flex items-center gap-1.5">
									<button
										v-if="!is_readonly && doc.cheques.length && math_check.status !== 'Vérifié'"
										type="button"
										class="px-2 py-0.5 rounded-lg border border-gray-200 bg-white hover:bg-gray-50 text-[11px] font-medium text-gray-700"
										@click="set_total_from_sum"
									>
										{{ __("= Somme") }}
									</button>
									<span
										class="inline-flex items-center rounded-full font-mono font-semibold px-2.5 py-0.5 text-[11px]"
										:class="
											math_check.status === 'Vérifié'
												? 'bg-emerald-600 text-white'
												: math_check.status === 'Écart'
													? 'bg-amber-600 text-white'
													: 'bg-gray-200 text-gray-700'
										"
									>
										{{ __("Écart") }}: {{ fmt3(Math.abs(math_check.diff)) }} {{ doc.currency || "TND" }}
									</span>
								</div>
							</div>

							<!-- Cheques Table -->
							<div class="rc-card overflow-hidden">
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs">
										<thead class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
											<tr>
												<th class="py-2 px-2 w-8 text-center">#</th>
												<th class="py-2 px-2 min-w-[175px]">{{ __("Tireur (Émetteur)") }}</th>
												<th class="py-2 px-2 w-[122px]">{{ __("Banque tirée") }}</th>
												<th class="py-2 px-2 w-[124px]">{{ __("N° du chèque") }}</th>
												<th class="py-2 px-2 w-[122px] text-right">{{ __("Montant (TND)") }}</th>
												<th class="py-2 px-2 w-[112px]">{{ __("Confiance OCR") }}</th>
												<th v-if="!is_readonly" class="py-2 px-1 w-8"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!doc.cheques.length">
												<td :colspan="is_readonly ? 6 : 7" class="py-8 text-center text-gray-400">
													{{ __("Aucun chèque saisi. Ajoutez une ligne ou lancez l'OCR.") }}
												</td>
											</tr>
											<tr
												v-for="(c, idx) in doc.cheques"
												:key="c._key"
												class="hover:bg-gray-50/80"
												:class="flt(c.ocr_confidence) > 0 && flt(c.ocr_confidence) < 85 ? 'bg-amber-50/40' : ''"
											>
												<td class="py-1.5 px-2 text-center font-mono text-gray-400">{{ idx + 1 }}</td>
												<td class="py-1.5 px-1.5">
													<input v-model="c.drawer" class="rc-cell font-medium" :disabled="is_readonly" :placeholder="__('Nom tireur…')" />
												</td>
												<td class="py-1.5 px-1.5">
													<input v-model="c.drawee_bank" class="rc-cell" :disabled="is_readonly" :placeholder="__('BIAT, ATB…')" />
												</td>
												<td class="py-1.5 px-1.5">
													<input v-model="c.check_number" class="rc-cell font-mono" :disabled="is_readonly" placeholder="000000" />
												</td>
												<td class="py-1.5 px-1.5">
													<input
														v-model.number="c.amount"
														type="number"
														step="0.001"
														class="rc-cell text-right font-mono font-semibold"
														:class="flt(c.ocr_confidence) < 85 ? 'text-amber-800' : 'text-gray-900'"
														:disabled="is_readonly"
													/>
												</td>
												<td class="py-1.5 px-2">
													<span
														class="inline-flex px-2 py-0.5 rounded-full text-[10.5px] font-mono font-semibold border whitespace-nowrap"
														:class="
															flt(c.ocr_confidence) < 85
																? 'bg-amber-100 text-amber-800 border-amber-200'
																: 'bg-emerald-50 text-emerald-700 border-emerald-200'
														"
													>
														{{ Math.round(flt(c.ocr_confidence)) }}% {{ flt(c.ocr_confidence) < 85 ? __("· vérifier") : "· OK" }}
													</span>
												</td>
												<td v-if="!is_readonly" class="py-1.5 px-1 text-center">
													<button
														type="button"
														class="p-1 rounded hover:bg-rose-50 text-gray-400 hover:text-rose-600 text-xs"
														:title="__('Supprimer')"
														@click="remove_cheque(c._key)"
													>
														✕
													</button>
												</td>
											</tr>
										</tbody>
									</table>
								</div>

								<div class="px-3 py-2.5 bg-gray-50 border-t border-gray-200 flex flex-wrap items-center justify-between gap-2 text-xs">
									<div class="flex flex-wrap items-center gap-3 text-gray-600">
										<span>{{ __("Nombre de chèques") }} : <strong class="font-mono text-gray-900">{{ doc.cheques.length }}</strong></span>
										<label class="inline-flex items-center gap-1.5">
											<span>{{ __("Total manuscrit lu") }} :</span>
											<input
												v-model.number="doc.total_amount"
												type="number"
												step="0.001"
												class="w-28 h-7 px-2 rounded border border-gray-300 bg-white font-mono font-semibold text-right text-xs"
												:disabled="is_readonly"
											/>
											<span class="text-gray-500">{{ doc.currency || "TND" }}</span>
										</label>
									</div>
									<div class="font-mono text-sm">
										{{ __("Somme lignes") }} : <strong class="text-gray-900">{{ fmt3(math_check.sum) }}</strong> {{ doc.currency || "TND" }}
									</div>
								</div>
							</div>

							<!-- Quick Discrepancy Helper -->
							<div
								v-if="suggested_fix && !is_readonly"
								class="rc-eq-warn rounded-xl border border-amber-200 bg-amber-50/70 p-3 flex flex-wrap items-center justify-between gap-2 text-xs"
							>
								<div class="text-amber-900">
									<strong>{{ __("Suggestion VLM") }} ({{ suggested_fix.drawer }}) :</strong>
									{{ __("ajuster") }} <span class="font-mono font-semibold">{{ fmt3(suggested_fix.oldAmt) }}</span> →
									<span class="font-mono font-semibold">{{ fmt3(suggested_fix.newAmt) }} TND</span>
									{{ __("pour annuler l'écart manuscrit.") }}
								</div>
								<button
									type="button"
									class="h-7 px-2.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white font-medium shrink-0"
									@click="apply_suggested_fix"
								>
									{{ __("Appliquer") }} {{ fmt3(suggested_fix.newAmt) }}
								</button>
							</div>
						</div>

						<!-- ========== TAB 2: STRUCTURE & VLM ========== -->
						<div v-show="active_tab === 'schema'" class="space-y-3">
							<div>
								<h3 class="text-sm font-semibold text-gray-900">
									{{ __("Architecture OCR / VLM — Remise de Cheque (Bordereau manuscrit)") }}
								</h3>
								<p class="text-xs text-gray-500 mt-0.5">
									{{ __("Conçu pour les bordereaux tunisiens bilingues (BTK, ATB, BIAT, STB…) remplis à la main.") }}
								</p>
							</div>
							<div class="grid grid-cols-1 md:grid-cols-2 gap-3">
								<div class="rc-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">1. {{ __("Validation RIB Tunisien (20 chiffres)") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Les cases manuscrites du RIB sont contrôlées par longueur exacte (20 chiffres), code banque (20 = BTK, 01 = ATB, 08 = BIAT…) et clé modulo 97.") }}
									</p>
								</div>
								<div class="rc-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">2. {{ __("Double contrôle Somme vs Total manuscrit") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Le VLM lit indépendamment chaque ligne ET la case Montant total. Tout écart (même 0,008 TND) déclenche une alerte visuelle avec suggestion de correction sur la ligne à faible confiance.") }}
									</p>
								</div>
								<div class="rc-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">3. {{ __("Détection Cachet & Signature") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Vérifie la présence du Cachet et visa banque et de la signature versante. Un bordereau tamponné attend l'encaissement sur le Releve Bancaire.") }}
									</p>
								</div>
								<div class="rc-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">4. {{ __("Clé de rapprochement avec le relevé") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Chaque ligne stocke check_number + amount pour matcher automatiquement les lignes Encaissement CHQ du module Releve Bancaire / Rapprochement Manuel.") }}
									</p>
								</div>
							</div>
						</div>

						<!-- ========== TAB 3: JSON & PROMPT ========== -->
						<div v-show="active_tab === 'json'" class="grid grid-cols-1 xl:grid-cols-2 gap-3">
							<div class="rc-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("JSON live (Remise de Cheque)") }}</span>
									<div class="flex gap-1.5">
										<button
											type="button"
											class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold"
											@click="copy_text(json_text, 'JSON')"
										>
											{{ __("Copier") }}
										</button>
										<button
											type="button"
											class="text-[11px] px-2 py-0.5 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-700 font-semibold"
											@click="download_json_file(`remise_cheque_${doc.reference_number || doc.name || 'brouillon'}.json`, json_text)"
										>
											{{ __("Télécharger") }}
										</button>
									</div>
								</div>
								<pre class="p-3 text-[11px] font-mono overflow-auto m-0 leading-relaxed max-h-[480px] bg-slate-950 text-emerald-300">{{ json_text }}</pre>
							</div>
							<div class="rc-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("Prompt système VLM (Bordereau Tunisie)") }}</span>
									<button
										type="button"
										class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold"
										@click="copy_text(prompt_text, 'Prompt VLM')"
									>
										{{ __("Copier") }}
									</button>
								</div>
								<pre class="p-3 text-[11px] font-mono overflow-auto m-0 leading-relaxed whitespace-pre-wrap text-gray-700 max-h-[480px]">{{ prompt_text }}</pre>
							</div>
						</div>

						<!-- ========== TAB 4: ÉCRITURE 511200 ========== -->
						<div v-show="active_tab === 'compta'" class="space-y-3">
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div>
									<h3 class="text-sm font-semibold text-gray-900">{{ __("Schéma comptable proposé (PCG Tunisie)") }}</h3>
									<p class="text-xs text-gray-500 mt-0.5">
										{{ __("Passage transitoire par 511200 · Chèques à l'encaissement avant débouclement sur le relevé bancaire.") }}
									</p>
								</div>
								<button
									type="button"
									class="h-8 px-3 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-xs font-semibold text-blue-700"
									@click="go_page('rapprochement-manuel')"
								>
									{{ __("Rapprochement Manuel") }} →
								</button>
							</div>

							<div class="rc-card overflow-hidden">
								<table class="w-full text-left border-collapse text-xs">
									<thead class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
										<tr>
											<th class="py-2.5 px-3">{{ __("Étape") }}</th>
											<th class="py-2.5 px-3">{{ __("Compte") }}</th>
											<th class="py-2.5 px-3">{{ __("Libellé") }}</th>
											<th class="py-2.5 px-3 text-right">{{ __("Débit (TND)") }}</th>
											<th class="py-2.5 px-3 text-right">{{ __("Crédit (TND)") }}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-gray-100">
										<tr v-for="(r, i) in compta_rows" :key="i">
											<td class="py-2.5 px-3 text-gray-500">{{ r.step }}</td>
											<td class="py-2.5 px-3 font-mono font-medium text-gray-800">{{ r.acct }}</td>
											<td class="py-2.5 px-3 text-gray-600">{{ r.lib }}</td>
											<td class="py-2.5 px-3 text-right font-mono font-semibold text-emerald-700">{{ r.d ? fmt3(r.d) : "—" }}</td>
											<td class="py-2.5 px-3 text-right font-mono font-semibold text-rose-700">{{ r.c ? fmt3(r.c) : "—" }}</td>
										</tr>
									</tbody>
								</table>
							</div>

							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="BQ"
								tiers-title="Clients (411*) / 511200"
								:preview-lines="rc_preview_lines"
								:prechecks="rc_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '') + '-' + math_check.sum"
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
			:suggested-lines="entry_drawer_name === doc.name ? rc_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.rc-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.rc-card { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.rc-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 9px; font-size: 12px; color: #111827; }
.rc-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.rc-input:disabled { opacity: 0.72; cursor: not-allowed; }
.rc-label { display: flex; font-size: 10.5px; font-weight: 500; color: #4b5563; margin-bottom: 2px; }
.rc-cell { width: 100%; background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 5px; font-size: 11.5px; }
.rc-cell:focus { outline: none; background: #fff; border-color: #2490ef; }

/* Espresso dark mode (deep + global so PDF viewer and child panels inherit) */
.rc-island.is-dark, :global([data-theme="dark"] .rc-island) { background: #171717 !important; color: #f8f8f8 !important; color-scheme: dark; }
.rc-island.is-dark :deep(.rc-card), :global([data-theme="dark"] .rc-island .rc-card) { background: #1f1f1f !important; border-color: #343434 !important; }
.rc-island.is-dark :deep(.rc-eq-ok), :global([data-theme="dark"] .rc-island .rc-eq-ok) { background: rgba(5, 150, 105, 0.12) !important; border-color: rgba(16, 185, 129, 0.35) !important; }
.rc-island.is-dark :deep(.rc-eq-warn), :global([data-theme="dark"] .rc-island .rc-eq-warn) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; }
.rc-island.is-dark :deep(.bg-white), :global([data-theme="dark"] .rc-island .bg-white) { background-color: #1f1f1f !important; }
.rc-island.is-dark :deep(.bg-white\/80), :global([data-theme="dark"] .rc-island .bg-white\/80) { background-color: rgba(31, 31, 31, 0.92) !important; }
.rc-island.is-dark :deep(.bg-gray-50), .rc-island.is-dark :deep(.bg-gray-50\/70), .rc-island.is-dark :deep(.bg-gray-50\/50),
.rc-island.is-dark :deep(.bg-\[\#f8f9fb\]), .rc-island.is-dark :deep(.bg-\[\#f4f5f7\]), .rc-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .rc-island .bg-gray-50), :global([data-theme="dark"] .rc-island .bg-gray-50\/70), :global([data-theme="dark"] .rc-island .bg-gray-50\/50),
:global([data-theme="dark"] .rc-island .bg-\[\#f8f9fb\]), :global([data-theme="dark"] .rc-island .bg-\[\#f4f5f7\]), :global([data-theme="dark"] .rc-island .bg-\[\#f5f6f8\]) { background-color: #1a1a1a !important; }
.rc-island.is-dark :deep(.bg-\[\#e9edf2\]), .rc-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .rc-island .bg-\[\#e9edf2\]), :global([data-theme="dark"] .rc-island .bg-gray-100) { background-color: #242424 !important; }
.rc-island.is-dark :deep(.bg-gray-200), :global([data-theme="dark"] .rc-island .bg-gray-200) { background-color: #2e2e2e !important; }
.rc-island.is-dark :deep(.bg-blue-50), .rc-island.is-dark :deep(.bg-blue-50\/25), .rc-island.is-dark :deep(.bg-blue-50\/40), .rc-island.is-dark :deep(.bg-blue-100),
:global([data-theme="dark"] .rc-island .bg-blue-50), :global([data-theme="dark"] .rc-island .bg-blue-50\/25), :global([data-theme="dark"] .rc-island .bg-blue-50\/40), :global([data-theme="dark"] .rc-island .bg-blue-100) { background-color: rgba(37, 99, 235, 0.16) !important; }
.rc-island.is-dark :deep(.bg-emerald-50), .rc-island.is-dark :deep(.bg-emerald-50\/40), .rc-island.is-dark :deep(.bg-emerald-50\/70), .rc-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .rc-island .bg-emerald-50), :global([data-theme="dark"] .rc-island .bg-emerald-50\/40), :global([data-theme="dark"] .rc-island .bg-emerald-50\/70), :global([data-theme="dark"] .rc-island .bg-emerald-100) { background-color: rgba(5, 150, 105, 0.16) !important; }
.rc-island.is-dark :deep(.bg-amber-50), .rc-island.is-dark :deep(.bg-amber-50\/40), .rc-island.is-dark :deep(.bg-amber-50\/70), .rc-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .rc-island .bg-amber-50), :global([data-theme="dark"] .rc-island .bg-amber-50\/40), :global([data-theme="dark"] .rc-island .bg-amber-50\/70), :global([data-theme="dark"] .rc-island .bg-amber-100) { background-color: rgba(217, 119, 6, 0.18) !important; }
.rc-island.is-dark :deep(.bg-rose-50), .rc-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .rc-island .bg-rose-50), :global([data-theme="dark"] .rc-island .bg-red-50) { background-color: rgba(225, 29, 72, 0.16) !important; }
.rc-island.is-dark :deep(.rc-dropdown), :global([data-theme="dark"] .rc-island .rc-dropdown) { background: #262626 !important; border-color: #3f3f3f !important; }
.rc-island.is-dark :deep(.border-gray-300), .rc-island.is-dark :deep(.border-gray-200), .rc-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .rc-island .border-gray-300), :global([data-theme="dark"] .rc-island .border-gray-200), :global([data-theme="dark"] .rc-island .border-gray-100) { border-color: #383838 !important; }
.rc-island.is-dark :deep(.border-blue-200), :global([data-theme="dark"] .rc-island .border-blue-200) { border-color: rgba(59, 130, 246, 0.35) !important; }
.rc-island.is-dark :deep(.border-emerald-200), :global([data-theme="dark"] .rc-island .border-emerald-200) { border-color: rgba(16, 185, 129, 0.35) !important; }
.rc-island.is-dark :deep(.border-amber-200), :global([data-theme="dark"] .rc-island .border-amber-200) { border-color: rgba(245, 158, 11, 0.35) !important; }
.rc-island.is-dark :deep(.border-rose-200), .rc-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .rc-island .border-rose-200), :global([data-theme="dark"] .rc-island .border-red-200) { border-color: rgba(244, 63, 94, 0.35) !important; }
.rc-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.rc-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rc-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rc-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) { border-color: #2c2c2c !important; }
.rc-island.is-dark :deep(.text-gray-900), .rc-island.is-dark :deep(.text-gray-800), .rc-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .rc-island .text-gray-900), :global([data-theme="dark"] .rc-island .text-gray-800), :global([data-theme="dark"] .rc-island .text-gray-700) { color: #f3f3f3 !important; }
.rc-island.is-dark :deep(.text-gray-600), .rc-island.is-dark :deep(.text-gray-500), .rc-island.is-dark :deep(.text-gray-400), .rc-island.is-dark :deep(.rc-label),
:global([data-theme="dark"] .rc-island .text-gray-600), :global([data-theme="dark"] .rc-island .text-gray-500), :global([data-theme="dark"] .rc-island .text-gray-400), :global([data-theme="dark"] .rc-island .rc-label) { color: #a3a3a3 !important; }
.rc-island.is-dark :deep(.text-amber-800), .rc-island.is-dark :deep(.text-amber-900), .rc-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .rc-island .text-amber-800), :global([data-theme="dark"] .rc-island .text-amber-900), :global([data-theme="dark"] .rc-island .text-amber-700) { color: #fcd34d !important; }
.rc-island.is-dark :deep(.text-emerald-700), .rc-island.is-dark :deep(.text-emerald-800), .rc-island.is-dark :deep(.text-emerald-900), .rc-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .rc-island .text-emerald-700), :global([data-theme="dark"] .rc-island .text-emerald-800), :global([data-theme="dark"] .rc-island .text-emerald-900), :global([data-theme="dark"] .rc-island .text-emerald-600) { color: #6ee7b7 !important; }
.rc-island.is-dark :deep(.text-blue-900), .rc-island.is-dark :deep(.text-blue-800), .rc-island.is-dark :deep(.text-blue-700), .rc-island.is-dark :deep(.text-blue-600),
:global([data-theme="dark"] .rc-island .text-blue-900), :global([data-theme="dark"] .rc-island .text-blue-800), :global([data-theme="dark"] .rc-island .text-blue-700), :global([data-theme="dark"] .rc-island .text-blue-600) { color: #93c5fd !important; }
.rc-island.is-dark :deep(.text-rose-700), .rc-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .rc-island .text-rose-700), :global([data-theme="dark"] .rc-island .text-red-700) { color: #fda4af !important; }
.rc-island.is-dark :deep(input), .rc-island.is-dark :deep(select), .rc-island.is-dark :deep(textarea),
:global([data-theme="dark"] .rc-island input), :global([data-theme="dark"] .rc-island select), :global([data-theme="dark"] .rc-island textarea) { background-color: #242424 !important; border-color: #3e3e3e !important; color: #f8f8f8 !important; color-scheme: dark; }
.rc-island.is-dark :deep(.rc-cell), :global([data-theme="dark"] .rc-island .rc-cell) { background-color: transparent !important; border-color: transparent !important; color: #f3f3f3 !important; }
.rc-island.is-dark :deep(.rc-cell:focus), :global([data-theme="dark"] .rc-island .rc-cell:focus) { background-color: #262626 !important; border-color: #2490ef !important; }
.rc-island.is-dark :deep(tr:hover), :global([data-theme="dark"] .rc-island tr:hover) { background-color: #262626 !important; }
.rc-island.is-dark :deep(.hover\:bg-gray-50:hover), .rc-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .rc-island .hover\:bg-gray-50:hover), :global([data-theme="dark"] .rc-island .hover\:bg-gray-100:hover) { background-color: #292929 !important; }
</style>

<!-- Releve Bancaire — Frappe UI split-view OCR/VLM Studio island page for Tunisian
     bank statements (Journal BQ), backed by Releve Bancaire + Releve Bancaire Line
     child table + FacturePdfViewer + EcritureLettragePanel. Native Frappe Desk
     header only, Espresso dark mode, balance control equation, Comm/TVA 19% pairing,
     memorandum filtering, and 532* bank reconciliation mapping. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "Releve Bancaire";
const TITLE = "Releve Bancaire";
const PAGE_SIZE = 50;

const CATEGORIES = ["Effet", "Chèque", "Virement", "TPE", "Espèces", "Comm/TVA", "Réservation", "Autre"];
const CAT_FILTERS = ["Toutes", ...CATEGORIES];
const CAT_STYLES = {
	Effet: "bg-indigo-50 text-indigo-700 border-indigo-200",
	Chèque: "bg-sky-50 text-sky-700 border-sky-200",
	Virement: "bg-purple-50 text-purple-700 border-purple-200",
	TPE: "bg-teal-50 text-teal-700 border-teal-200",
	Espèces: "bg-emerald-50 text-emerald-700 border-emerald-200",
	"Comm/TVA": "bg-amber-50 text-amber-800 border-amber-200",
	Réservation: "bg-slate-100 text-slate-700 border-slate-200",
	Autre: "bg-gray-100 text-gray-700 border-gray-200",
};

const MAPPING_RULES = [
	{
		pattern: "Comm sur Paiement effet / Comm sur remise TPE",
		cat: "Comm/TVA",
		acct: "627100 · Services bancaires",
		dest: "Bank Transaction Rule (Auto-post)",
		route: "bank-transaction-rule",
	},
	{
		pattern: "TVA (appairée 19% à la Comm d'effet)",
		cat: "Comm/TVA",
		acct: "436660 · TVA déductible 19%",
		dest: "Bank Transaction Rule (Ventilation)",
		route: "bank-transaction-rule",
	},
	{
		pattern: "Encaissement effet / Paiement effet",
		cat: "Effet",
		acct: "413000 / 403000 · Effets",
		dest: "Rapprochement Manuel",
		route: "rapprochement-manuel",
	},
	{
		pattern: "Encaissement CHQ / Cheque",
		cat: "Chèque",
		acct: "511200 · Chèques à encaisser",
		dest: "Remise de Chèque",
		route: "",
	},
	{
		pattern: "Remise TPE",
		cat: "TPE",
		acct: "511800 · Recettes cartes TPE",
		dest: "Bank Reconciliation Tool",
		route: "bank-reconciliation-tool",
	},
	{
		pattern: "Verse esp -Agence ...",
		cat: "Espèces",
		acct: "531000 · Caisse principale",
		dest: "Versement Espece",
		route: "",
	},
	{
		pattern: "Vir Emis / Vir Reçu",
		cat: "Virement",
		acct: "401000 / 411000 · Tiers",
		dest: "Rapprochement Manuel",
		route: "rapprochement-manuel",
	},
	{
		pattern: "Reservation / Deblocage Montant CHQ",
		cat: "Réservation",
		acct: "— Mémorandum (net nul)",
		dest: "Exclu de Bank Transaction",
		route: "",
	},
];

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
const active_tab = ref("lines");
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
	let closing_total = 0;
	let total_lines = 0;
	let total_debit = 0;
	let total_pages = 0;
	let max_diff = 0;
	for (const r of rows.value) {
		closing_total += flt(r.closing_balance);
		total_lines += parseInt(r.row_count, 10) || 0;
		total_debit += flt(r.total_debit);
		total_pages += parseInt(r.page_count, 10) || 0;
		max_diff += Math.abs(flt(r.balance_diff));
	}
	return {
		closing_total: round3(closing_total),
		total_lines,
		total_debit: round3(total_debit),
		total_pages,
		total_diff: round3(max_diff),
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
					["bank_account", "like", `%${q}%`],
					["bank_name", "like", `%${q}%`],
					["rib", "like", `%${q}%`],
					["account_number", "like", `%${q}%`],
					["period_label", "like", `%${q}%`],
					["file_name", "like", `%${q}%`],
					["reference_number", "like", `%${q}%`],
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
					"bank_account",
					"bank_name",
					"branch",
					"account_number",
					"currency",
					"posting_date",
					"period_from",
					"period_to",
					"period_label",
					"page_count",
					"reference_number",
					"file_name",
					"opening_balance",
					"total_debit",
					"total_credit",
					"closing_balance",
					"balance_diff",
					"control_status",
					"row_count",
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
		account_holder: ctx.entreprise_label || "",
		company_address: "",
		account_number: "",
		currency: "TND",
		rib: "",
		iban: "",
		swift_bic: "",
		posting_date: today,
		transfer_date: "",
		period_from: "",
		period_to: "",
		period_label: "",
		page_count: 0,
		reference_number: "",
		file_name: "",
		attachment: "",
		opening_balance: 0,
		total_debit: 0,
		total_credit: 0,
		closing_balance: 0,
		balance_diff: 0,
		control_status: "Non vérifié",
		row_count: 0,
		lines: [],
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
const active_cat = ref("Toutes");
const line_search = ref("");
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
			fields: ["name", "bank_name", "agency", "account", "currency", "rib", "iban", "swift_bic"],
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
	if (!doc.iban && b.iban) doc.iban = b.iban;
	if (!doc.swift_bic && b.swift_bic) doc.swift_bic = b.swift_bic;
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
			fieldname: ["name", "bank_name", "agency", "account", "currency", "rib", "iban", "swift_bic"],
		});
	} catch {
		selected_banque_meta.value = null;
	}
}

// ── Balance Control Equation (live) ──────────────────────────────────────────
const control_check = computed(() => {
	const opening = round3(doc.opening_balance);
	const debit = round3(doc.total_debit);
	const credit = round3(doc.total_credit);
	const closing = round3(doc.closing_balance);
	const has_figures = Boolean(opening || debit || credit || closing);
	const expected = round3(opening - debit + credit);
	const diff = has_figures ? round3(Math.abs(expected - closing)) : 0;
	const status = !has_figures ? "Non vérifié" : diff <= 0.001 ? "Vérifié" : "Écart";
	return { opening, debit, credit, closing, expected, diff, has_figures, status };
});

// ── Lines filtering, sums & ATB classification helpers ───────────────────────
const visible_lines = computed(() => {
	const q = line_search.value.trim().toLowerCase();
	return doc.lines.filter((r) => {
		const okCat = active_cat.value === "Toutes" || r.category === active_cat.value;
		const okQ =
			!q ||
			[r.libelle, r.reference, r.category, r.jour, r.value_date]
				.filter(Boolean)
				.join(" ")
				.toLowerCase()
				.includes(q);
		return okCat && okQ;
	});
});

function cat_count(cat) {
	if (cat === "Toutes") return doc.lines.length;
	return doc.lines.filter((l) => l.category === cat).length;
}

const line_totals = computed(() => {
	const list = visible_lines.value;
	let debit = 0;
	let credit = 0;
	let memo_count = 0;
	for (const r of list) {
		if (r.is_memo) {
			memo_count++;
			continue;
		}
		debit += flt(r.debit);
		credit += flt(r.credit);
	}
	return {
		debit: round3(debit),
		credit: round3(credit),
		net: round3(credit - debit),
		memo_count,
	};
});

// Detect ATB Comm + TVA 19% pairs (e.g. Comm 1.500 -> TVA 0.285 on same effet ref)
const detected_comm_tva_pairs = computed(() => {
	const comms = doc.lines.filter((r) => /comm/i.test(r.libelle || "") && flt(r.debit) > 0);
	const tvas = doc.lines.filter((r) => /\btva\b/i.test(r.libelle || "") && flt(r.debit) > 0);
	const pairs = [];
	const used = new Set();
	for (const c of comms) {
		const expectedTva = round3(flt(c.debit) * 0.19);
		const numMatch = (c.libelle || "").match(/\d{6,}/);
		const match = tvas.find((t) => {
			if (used.has(t._key)) return false;
			const sameAmt = Math.abs(flt(t.debit) - expectedTva) <= 0.002;
			const sameRef = numMatch && (t.libelle || "").includes(numMatch[0]);
			return sameRef || sameAmt;
		});
		if (match) {
			used.add(match._key);
			pairs.push({ comm: round3(c.debit), tva: round3(match.debit), ref: numMatch?.[0] || "" });
		}
	}
	return pairs;
});

function classify_libelle(libelle = "") {
	const s = libelle.toLowerCase();
	if (/reservation|deblocage|déblocage|réservation/.test(s)) return { cat: "Réservation", memo: 1 };
	if (/\bcomm\b|\btva\b|commission|frais|agio/.test(s)) return { cat: "Comm/TVA", memo: 0 };
	if (/effet/.test(s)) return { cat: "Effet", memo: 0 };
	if (/\bchq\b|cheque|chèque/.test(s)) return { cat: "Chèque", memo: 0 };
	if (/\btpe\b|carte|monetique/.test(s)) return { cat: "TPE", memo: 0 };
	if (/verse\s*esp|esp[eè]ces|retrait\s*esp/.test(s)) return { cat: "Espèces", memo: 0 };
	if (/\bvir\b|virement/.test(s)) return { cat: "Virement", memo: 0 };
	return { cat: "Autre", memo: 0 };
}

function auto_classify_lines() {
	let changed = 0;
	for (const r of doc.lines) {
		const res = classify_libelle(r.libelle);
		if (r.category !== res.cat || Boolean(r.is_memo) !== Boolean(res.memo)) {
			r.category = res.cat;
			r.is_memo = res.memo;
			changed++;
		}
	}
	toast(
		__("Classification ATB appliquée ({0} ligne(s) mise(s) à jour · {1} paire(s) Comm/TVA détectée(s)).", [
			changed,
			detected_comm_tva_pairs.value.length,
		]),
		"blue"
	);
}

function sync_totals_from_lines() {
	let debit = 0;
	let credit = 0;
	for (const r of doc.lines) {
		if (r.is_memo) continue;
		debit += flt(r.debit);
		credit += flt(r.credit);
	}
	doc.total_debit = round3(debit);
	doc.total_credit = round3(credit);
	toast(__("Totaux Débit/Crédit recalculés depuis les lignes (hors mémorandum)."), "blue");
}

function status_pill_info() {
	if (control_check.value.status === "Vérifié") {
		return { label: `Écart ${fmt3(control_check.value.diff)}`, tone: "ok" };
	}
	if (control_check.value.status === "Écart") {
		return { label: `Écart ${fmt3(control_check.value.diff)}`, tone: "err" };
	}
	if (doc.ocr_status === "Termine") {
		const conf = Math.round(flt(doc.ocr_confidence));
		return { label: conf ? `OCR Traité · ${conf}%` : "OCR Traité", tone: "ok" };
	}
	if (doc.ocr_status === "En cours") return { label: "OCR En cours…", tone: "info" };
	if (doc.ocr_status === "Echec") return { label: "OCR Échec", tone: "err" };
	return {
		label: doc.attachment ? __("Fichier prêt pour OCR") : __("Aucun relevé chargé"),
		tone: doc.attachment ? "info" : "neutral",
	};
}
const status_badge = computed(status_pill_info);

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
		toast(__("Relevé bancaire joint avec succès."), "green");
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
const prompt_text = `Tu es un extracteur OCR/VLM spécialisé dans les relevés bancaires tunisiens (Arab Tunisian Bank - ATB).

Règles strictes :
1. Extraire l'en-tête français (banque, agence, titulaire, numero_compte, devise, rib, iban, bic, periode).
2. Extraire \`solde_ouverture\` (page 1) et \`totaux_debit\`, \`totaux_credit\`, \`solde_cloture\` (dernière page).
3. Pour chaque opération du tableau, retourner :
   - \`jour\` (2 chiffres, ex: "02")
   - \`libelle\` (exact tel qu'imprimé)
   - \`reference\` (code commençant par FT ou TT)
   - \`date_valeur\` (YYYY-MM-DD ou JJ/MM/AA)
   - \`debit\` / \`credit\` (float en TND, 3 décimales exactes, point décimal)
   - \`categorie\`: "Effet" | "Chèque" | "Virement" | "TPE" | "Espèces" | "Comm/TVA" | "Réservation" | "Autre"
4. Ne jamais omettre les petites lignes de commission ou TVA (ex: 0,285 TND).
5. Marquer \`is_memo: true\` pour les paires Reservation / Deblocage à net nul.
6. Vérifier : solde_ouverture - totaux_debit + totaux_credit == solde_cloture.`;

const json_text = computed(() =>
	JSON.stringify(
		{
			doctype: DOCTYPE,
			name: doc.name || null,
			header: {
				bank_account: doc.bank_account || null,
				banque: doc.bank_name || null,
				agence: doc.branch || null,
				titulaire: doc.account_holder || null,
				adresse: doc.company_address || null,
				periode: doc.period_label || null,
				period_from: doc.period_from || null,
				period_to: doc.period_to || null,
				pages: parseInt(doc.page_count, 10) || 0,
				compte: doc.account_number || null,
				devise: doc.currency || "TND",
				rib: doc.rib || null,
				iban: doc.iban || null,
				bic: doc.swift_bic || null,
				solde_ouverture: control_check.value.opening,
				totaux_debit: control_check.value.debit,
				totaux_credit: control_check.value.credit,
				solde_cloture: control_check.value.closing,
			},
			control_check: {
				expected_closing: control_check.value.expected,
				statement_closing: control_check.value.closing,
				diff_tnd: control_check.value.diff,
				status: control_check.value.status,
			},
			lines: doc.lines.map((r) => ({
				jour: r.jour || "",
				operation_date: r.operation_date || null,
				libelle: r.libelle || "",
				reference: r.reference || "",
				date_valeur: r.value_date || null,
				categorie: r.category || "Autre",
				debit: round3(r.debit) || null,
				credit: round3(r.credit) || null,
				is_memo: Boolean(r.is_memo),
			})),
		},
		null,
		2
	)
);

// ── Ecriture & Lettrage preview ──────────────────────────────────────────────
const bank_acct_label = computed(
	() => selected_banque_meta.value?.account || `532100 · ${doc.bank_name || doc.bank_account || "Banque"}`
);
const rb_preview_lines = computed(() => {
	const d = control_check.value.debit || line_totals.value.debit;
	const c = control_check.value.credit || line_totals.value.credit;
	const out = [];
	if (c) {
		out.push({ account: bank_acct_label.value, libelle: "Encaissements relevé", debit: c, credit: 0, tone: "accent" });
		out.push({ account: "411* / 413* / 511* · Contreparties crédits", libelle: "Règlements reçus", debit: 0, credit: c });
	}
	if (d) {
		out.push({ account: "401* / 403* / 627* · Contreparties débits", libelle: "Décaissements & frais", debit: d, credit: 0 });
		out.push({ account: bank_acct_label.value, libelle: "Décaissements relevé", debit: 0, credit: d, tone: "accent" });
	}
	return out;
});

const rb_prechecks = computed(() => [
	{
		label: __("Équation de contrôle (Ouverture − Débit + Crédit = Clôture)"),
		value: control_check.value.status === "Vérifié" ? "0,000 TND ✓" : `${fmt3(control_check.value.diff)} TND`,
		tone: control_check.value.status === "Vérifié" ? "ok" : control_check.value.status === "Écart" ? "danger" : "warn",
	},
	{
		label: __("Paires Comm / TVA 19% détectées"),
		value: `${detected_comm_tva_pairs.value.length} ${__("paire(s)")}`,
		tone: detected_comm_tva_pairs.value.length ? "warn" : "ok",
	},
	{
		label: __("Lignes mémorandum (Réservation / Déblocage)"),
		value: `${line_totals.value.memo_count} ${__("ligne(s)")}`,
		tone: "ok",
	},
]);

// ── CRUD ─────────────────────────────────────────────────────────────────────
function normalize_line(r = {}) {
	return {
		_key: local_key_seq++,
		jour: r.jour || "",
		operation_date: r.operation_date || "",
		libelle: r.libelle || "",
		reference: r.reference || "",
		value_date: r.value_date || "",
		category: r.category || "Autre",
		debit: flt(r.debit),
		credit: flt(r.credit),
		balance: flt(r.balance),
		is_memo: r.is_memo ? 1 : 0,
		pair_ref: r.pair_ref || "",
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
		account_holder: d.account_holder || base.account_holder,
		company_address: d.company_address || "",
		account_number: d.account_number || "",
		currency: d.currency || "TND",
		rib: d.rib || "",
		iban: d.iban || "",
		swift_bic: d.swift_bic || "",
		posting_date: d.posting_date || base.posting_date,
		transfer_date: d.transfer_date || "",
		period_from: d.period_from || "",
		period_to: d.period_to || "",
		period_label: d.period_label || "",
		page_count: parseInt(d.page_count, 10) || 0,
		reference_number: d.reference_number || "",
		file_name: d.file_name || "",
		attachment: d.attachment || "",
		opening_balance: flt(d.opening_balance),
		total_debit: flt(d.total_debit),
		total_credit: flt(d.total_credit),
		closing_balance: flt(d.closing_balance),
		balance_diff: flt(d.balance_diff),
		control_status: d.control_status || "Non vérifié",
		row_count: parseInt(d.row_count, 10) || 0,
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
	doc.lines = Array.isArray(d.lines) ? d.lines.map(normalize_line) : [];
	ocr_boxes.value = parse_boxes(d.ocr_boxes_json);
	load_bank_meta(doc.bank_account);
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	populate_doc(d);
	mode.value = view_mode;
	active_tab.value = "lines";
	update_title();
	nextTick(sync_desk_buttons);
}

function open_new() {
	Object.assign(doc, empty_doc());
	selected_banque_meta.value = null;
	ocr_boxes.value = [];
	active_cat.value = "Toutes";
	line_search.value = "";
	mode.value = "creation";
	active_tab.value = "lines";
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
		active_tab.value = "lines";
		return;
	}
	saving.value = true;
	try {
		const ctx = context_obj() || {};
		const clean_lines = doc.lines
			.filter(
				(l) =>
					(l.libelle || "").trim() ||
					(l.reference || "").trim() ||
					flt(l.debit) ||
					flt(l.credit)
			)
			.map((l) => ({
				jour: (l.jour || "").slice(0, 2),
				operation_date: l.operation_date || null,
				libelle: l.libelle || "",
				reference: l.reference || "",
				value_date: l.value_date || null,
				category: l.category || "Autre",
				debit: round3(l.debit),
				credit: round3(l.credit),
				balance: round3(l.balance),
				is_memo: l.is_memo ? 1 : 0,
				pair_ref: l.pair_ref || "",
			}));

		const payload = {
			doctype: DOCTYPE,
			entreprise: doc.entreprise || ctx.entreprise,
			exercice: doc.exercice || ctx.exercice,
			bank_account: doc.bank_account,
			bank_name: doc.bank_name,
			branch: doc.branch,
			account_holder: doc.account_holder,
			company_address: doc.company_address,
			account_number: doc.account_number,
			currency: doc.currency || "TND",
			rib: doc.rib,
			iban: doc.iban,
			swift_bic: doc.swift_bic,
			posting_date: doc.posting_date,
			period_from: doc.period_from || null,
			period_to: doc.period_to || null,
			period_label: doc.period_label,
			page_count: parseInt(doc.page_count, 10) || 0,
			reference_number: doc.reference_number,
			attachment: doc.attachment,
			opening_balance: round3(doc.opening_balance),
			total_debit: round3(doc.total_debit),
			total_credit: round3(doc.total_credit),
			closing_balance: round3(doc.closing_balance),
			lines: clean_lines,
			status: doc.status,
			description: doc.description,
			ocr_boxes_json: doc.ocr_boxes_json,
			ocr_raw_json: doc.ocr_raw_json,
		};

		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		toast(__("Relevé Bancaire enregistré."), "green");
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

function add_line() {
	const today = frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10);
	doc.lines.push(
		normalize_line({
			jour: today.slice(8, 10),
			libelle: "",
			reference: "",
			value_date: today,
			category: "Virement",
			debit: 0,
			credit: 0,
		})
	);
}

function remove_line(key) {
	doc.lines = doc.lines.filter((r) => r._key !== key);
}

function verify_math() {
	const c = control_check.value;
	if (!c.has_figures) {
		toast(__("Renseignez les soldes d'ouverture, débit, crédit et clôture pour vérifier."), "orange");
		return;
	}
	toast(
		__("Contrôle solde : {0} − {1} + {2} = {3} TND (Relevé: {4} · Écart: {5})", [
			fmt3(c.opening),
			fmt3(c.debit),
			fmt3(c.credit),
			fmt3(c.expected),
			fmt3(c.closing),
			fmt3(c.diff),
		]),
		c.status === "Vérifié" ? "green" : "red"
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
function view_entry_action() {
	window.erpnext?.facturation?.view_entry?.({ entry_doctype: doc.entry_doctype, entry: doc.entry });
}
function open_reconciliation() {
	if (control_check.value.status === "Écart") {
		toast(__("Corrigez l'écart de {0} TND avant l'envoi au rapprochement.", [fmt3(control_check.value.diff)]), "orange");
		return;
	}
	go_page("rapprochement-manuel");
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
	if (window.frappe?.get_route?.()?.[0] !== "releve-bancaire-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;
	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouveau Relevé Bancaire"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => {
		show_viewer.value = !show_viewer.value;
		nextTick(sync_desk_buttons);
	});
	p.add_inner_button(__("Verify Math"), () => verify_math());
	p.add_inner_button(__("Export JSON"), () => {
		download_json_file(`releve_bancaire_${doc.name || "brouillon"}.json`, json_text.value);
		active_tab.value = "json";
	});
	p.add_inner_button(__("Rapprochement"), () => open_reconciliation());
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
	update_title();
	handle_route();
	sync_desk_buttons();
	window.$(document).on("axeane-context-changed.rb-island", () => {
		update_title();
		load_list();
	});
	window.$(document).on("page-change.rb-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.rb-island");
	window.$(document).off("page-change.rb-island");
});
</script>

<template>
	<div class="rb-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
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
					<div class="rb-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Relevés importés") }}</div>
						<div class="font-mono text-xl font-bold text-gray-900 mt-1">{{ total_count }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ context_headline }}</div>
					</div>
					<div class="rb-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Soldes clôture (cumul)") }}</div>
						<div class="font-mono text-xl font-bold text-emerald-700 mt-1">{{ fmt3(list_kpis.closing_total) }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("TND · Page affichée") }}</div>
					</div>
					<div class="rb-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Mouvements extraits") }}</div>
						<div class="font-mono text-xl font-bold text-gray-900 mt-1">{{ list_kpis.total_lines }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">
							{{ list_kpis.total_pages }} {{ __("page(s)") }} · D: {{ fmt3(list_kpis.total_debit) }}
						</div>
					</div>
					<div class="rb-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Écart de contrôle global") }}</div>
						<div
							class="font-mono text-xl font-bold mt-1"
							:class="list_kpis.total_diff <= 0.001 ? 'text-emerald-700' : 'text-rose-700'"
						>
							{{ fmt3(list_kpis.total_diff) }} TND
						</div>
						<div class="text-[11px] text-gray-500 mt-0.5">
							{{ list_kpis.total_diff <= 0.001 ? __("Tous soldes équilibrés") : __("Écart détecté à vérifier") }}
						</div>
					</div>
				</div>

				<div class="rb-card overflow-hidden">
					<div class="px-4 py-2.5 border-b border-gray-200 bg-gray-50/70 flex items-center gap-2 flex-wrap text-xs">
						<span class="font-semibold text-gray-800 mr-1">{{ __("Relevés bancaires") }}</span>
						<input
							v-model="list_search"
							type="text"
							class="rb-input !w-64 !py-1.5"
							:placeholder="__('Filtrer par banque, période, RIB, fichier…')"
							@keyup.enter="page = 1; load_list()"
						/>
						<select v-model="list_status" class="rb-input !w-36 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Statut : Tous") }}</option>
							<option value="Pending">Pending</option>
							<option value="Processed">Processed</option>
							<option value="Rejected">Rejected</option>
						</select>
						<select v-model="list_control" class="rb-input !w-40 !py-1.5" @change="page = 1; load_list()">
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
							+ {{ __("Importer un PDF") }}
						</button>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
									<th class="px-3.5 py-2.5">{{ __("Référence") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Banque / Compte") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Période") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Solde ouverture") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Totaux Débit") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Totaux Crédit") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Solde clôture") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Statut") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Action") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-gray-100">
								<tr v-if="list_loading">
									<td colspan="9" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td>
								</tr>
								<tr v-else-if="!rows.length">
									<td colspan="9" class="px-4 py-12 text-center text-gray-400">
										<div class="font-medium text-gray-600">{{ __("Aucun Relevé Bancaire pour ce contexte.") }}</div>
										<button
											type="button"
											class="mt-3 px-3 py-1.5 rounded-lg bg-[#1d4ed8] hover:bg-blue-800 text-white text-xs font-semibold"
											@click="open_new()"
										>
											+ {{ __("Créer votre premier Relevé Bancaire") }}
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
										<div class="text-[11px] font-mono text-gray-500">
											{{ r.account_number || r.file_name || "—" }} / {{ r.currency || "TND" }}
										</div>
									</td>
									<td class="px-3.5 py-2.5 text-gray-700">
										{{ r.period_label || r.posting_date || "—" }}
										<span v-if="r.page_count" class="text-gray-400 font-mono">({{ r.page_count }} p.)</span>
									</td>
									<td class="px-3.5 py-2.5 text-right font-mono">{{ fmt3(r.opening_balance) }}</td>
									<td class="px-3.5 py-2.5 text-right font-mono text-rose-700">{{ fmt3(r.total_debit) }}</td>
									<td class="px-3.5 py-2.5 text-right font-mono text-emerald-700">{{ fmt3(r.total_credit) }}</td>
									<td class="px-3.5 py-2.5 text-right font-mono font-semibold text-gray-900">{{ fmt3(r.closing_balance) }}</td>
									<td class="px-3.5 py-2.5">
										<span
											class="inline-flex items-center px-2 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap"
											:class="
												r.control_status === 'Vérifié'
													? 'bg-emerald-50 text-emerald-700 border-emerald-200'
													: r.control_status === 'Écart'
														? 'bg-rose-50 text-rose-700 border-rose-200'
														: 'bg-amber-50 text-amber-800 border-amber-200'
											"
										>
											{{
												r.control_status === "Vérifié"
													? `Vérifié · ${fmt3(r.balance_diff)}`
													: r.control_status === "Écart"
														? `Écart · ${fmt3(r.balance_diff)}`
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

				<!-- RIGHT: OCR/VLM BANK STATEMENT STUDIO -->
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
								:class="active_tab === 'lines' ? 'font-semibold border-[#1d4ed8] text-[#1d4ed8]' : 'font-medium border-transparent text-gray-500'"
								@click="active_tab = 'lines'"
							>
								{{ __("Lignes extraites") }}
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
								:class="active_tab === 'rules' ? 'font-semibold border-[#1d4ed8] text-[#1d4ed8]' : 'font-medium border-transparent text-gray-500'"
								@click="active_tab = 'rules'"
							>
								{{ __("Règles & Export 532*") }}
							</button>
						</div>
						<div class="flex items-center gap-2 shrink-0">
							<span v-if="doc.mvt" class="hidden xl:inline font-mono text-[10.5px] text-gray-400">{{ doc.mvt }}</span>
							<span
								class="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap font-mono"
								:class="
									status_badge.tone === 'ok'
										? 'bg-emerald-50 text-emerald-700 border-emerald-200'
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
						<!-- ========== TAB 1: LIGNES EXTRAITES ========== -->
						<div v-show="active_tab === 'lines'" class="space-y-3">
							<!-- Statement Metadata Card -->
							<div class="rb-card p-3 space-y-2.5">
								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
									<!-- Banque Link Autocomplete -->
									<div class="relative">
										<label class="rb-label">{{ __("Banque (Lien)") }} <span class="text-rose-500 ml-0.5">*</span></label>
										<input
											v-model="doc.bank_account"
											type="text"
											class="rb-input"
											:disabled="is_readonly"
											:placeholder="__('ATB, BIAT, STB…')"
											@focus="if (!is_readonly) { bank_dropdown = true; search_banks(doc.bank_account); }"
											@input="bank_dropdown = true; search_banks(doc.bank_account)"
											@blur="setTimeout(() => (bank_dropdown = false), 180)"
										/>
										<div
											v-if="bank_dropdown && bank_options.length && !is_readonly"
											class="rb-dropdown absolute z-30 left-0 right-0 mt-1 rounded-lg border border-gray-200 bg-white shadow-lg max-h-52 overflow-auto"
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
										<label class="rb-label">{{ __("Agence / Nom relevé") }}</label>
										<input v-model="doc.branch" type="text" class="rb-input" :disabled="is_readonly" :placeholder="__('TUNIS NORD')" />
									</div>

									<div>
										<label class="rb-label">{{ __("Date pièce") }}</label>
										<input v-model="doc.posting_date" type="date" class="rb-input font-mono" :disabled="is_readonly" />
									</div>

									<div>
										<label class="rb-label">{{ __("Période / Pages PDF") }}</label>
										<div class="flex gap-1.5">
											<input v-model="doc.period_label" type="text" class="rb-input" :disabled="is_readonly" :placeholder="__('Janvier 2026')" />
											<input v-model.number="doc.page_count" type="number" min="0" class="rb-input !w-16 font-mono text-center" :disabled="is_readonly" :title="__('Pages PDF')" />
										</div>
									</div>
								</div>

								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs pt-1 border-t border-gray-100">
									<div>
										<label class="rb-label">{{ __("Titulaire") }}</label>
										<input v-model="doc.account_holder" type="text" class="rb-input" :disabled="is_readonly" />
									</div>
									<div>
										<label class="rb-label">{{ __("Compte / Devise") }}</label>
										<div class="flex gap-1.5">
											<input v-model="doc.account_number" type="text" class="rb-input font-mono" :disabled="is_readonly" :placeholder="__('116 1100 0062 55')" />
											<input v-model="doc.currency" type="text" class="rb-input !w-16 font-mono text-center" :disabled="is_readonly" />
										</div>
									</div>
									<div>
										<label class="rb-label">{{ __("RIB") }}</label>
										<input v-model="doc.rib" type="text" class="rb-input font-mono text-[11.5px]" :disabled="is_readonly" :placeholder="__('01 085 ...')" />
									</div>
									<div>
										<label class="rb-label">{{ __("IBAN / SWIFT") }}</label>
										<div class="flex gap-1.5">
											<input v-model="doc.iban" type="text" class="rb-input font-mono text-[11px]" :disabled="is_readonly" placeholder="TN59..." />
											<input v-model="doc.swift_bic" type="text" class="rb-input !w-24 font-mono text-[11px]" :disabled="is_readonly" placeholder="BIC" />
										</div>
									</div>
								</div>
							</div>

							<!-- Control Equation Strip -->
							<div
								class="rounded-xl border p-2.5 flex flex-wrap items-center justify-between gap-2"
								:class="
									control_check.status === 'Vérifié'
										? 'rb-eq-ok border-emerald-200 bg-emerald-50/70'
										: control_check.status === 'Écart'
											? 'rb-eq-err border-rose-200 bg-rose-50/70'
											: 'rb-card'
								"
							>
								<div class="flex flex-wrap items-center gap-2 text-xs">
									<div class="bg-white border border-gray-200 rounded-lg px-2.5 py-1.5">
										<div class="text-[10px] text-gray-500 font-medium">{{ __("Solde ouverture") }}</div>
										<input
											v-if="!is_readonly"
											v-model.number="doc.opening_balance"
											type="number"
											step="0.001"
											class="rb-eq-input font-mono font-semibold text-gray-900"
										/>
										<div v-else class="font-mono font-semibold text-gray-900">{{ fmt3(doc.opening_balance) }}</div>
									</div>
									<span class="text-gray-400 font-bold">−</span>
									<div class="bg-white border border-gray-200 rounded-lg px-2.5 py-1.5">
										<div class="text-[10px] text-gray-500 font-medium">{{ __("Totaux Débit") }}</div>
										<input
											v-if="!is_readonly"
											v-model.number="doc.total_debit"
											type="number"
											step="0.001"
											class="rb-eq-input font-mono font-semibold text-rose-700"
										/>
										<div v-else class="font-mono font-semibold text-rose-700">{{ fmt3(doc.total_debit) }}</div>
									</div>
									<span class="text-gray-400 font-bold">+</span>
									<div class="bg-white border border-gray-200 rounded-lg px-2.5 py-1.5">
										<div class="text-[10px] text-gray-500 font-medium">{{ __("Totaux Crédit") }}</div>
										<input
											v-if="!is_readonly"
											v-model.number="doc.total_credit"
											type="number"
											step="0.001"
											class="rb-eq-input font-mono font-semibold text-emerald-700"
										/>
										<div v-else class="font-mono font-semibold text-emerald-700">{{ fmt3(doc.total_credit) }}</div>
									</div>
									<span class="text-gray-400 font-bold">=</span>
									<div class="bg-white border border-emerald-200 rounded-lg px-2.5 py-1.5">
										<div class="text-[10px] text-emerald-700 font-semibold">{{ __("Solde clôture") }}</div>
										<input
											v-if="!is_readonly"
											v-model.number="doc.closing_balance"
											type="number"
											step="0.001"
											class="rb-eq-input font-mono font-bold text-emerald-800"
										/>
										<div v-else class="font-mono font-bold text-emerald-800">{{ fmt3(doc.closing_balance) }}</div>
									</div>
								</div>

								<div class="flex items-center gap-1.5">
									<button
										v-if="!is_readonly && doc.lines.length"
										type="button"
										class="px-2 py-1 rounded-lg border border-gray-200 bg-white hover:bg-gray-50 text-[11px] font-medium text-gray-700"
										:title="__('Recalculer Totaux Débit/Crédit depuis les lignes')"
										@click="sync_totals_from_lines"
									>
										{{ __("∑ Lignes") }}
									</button>
									<span
										class="inline-flex items-center gap-1 rounded-full font-semibold font-mono px-2.5 py-1 text-[11px]"
										:class="
											control_check.status === 'Vérifié'
												? 'bg-emerald-600 text-white'
												: control_check.status === 'Écart'
													? 'bg-rose-600 text-white'
													: 'bg-gray-200 text-gray-700'
										"
									>
										{{ __("Écart") }}: {{ fmt3(control_check.diff) }} {{ doc.currency || "TND" }}
									</span>
								</div>
							</div>

							<!-- Category Filters & Search Toolbar -->
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div class="flex flex-wrap items-center gap-1">
									<button
										v-for="cat in CAT_FILTERS"
										:key="cat"
										type="button"
										class="h-7 px-2.5 rounded-full text-[11px] font-medium border transition"
										:class="
											active_cat === cat
												? 'bg-[#1d4ed8] text-white border-[#1d4ed8]'
												: 'bg-white text-gray-600 border-gray-200 hover:bg-gray-50'
										"
										@click="active_cat = cat"
									>
										{{ cat }}
										<span class="font-mono ml-0.5" :class="active_cat === cat ? 'text-blue-100' : 'text-gray-400'">
											{{ cat_count(cat) }}
										</span>
									</button>
								</div>
								<div class="flex items-center gap-1.5">
									<input
										v-model="line_search"
										type="text"
										class="rb-input !w-44 !py-1"
										:placeholder="__('Rechercher libellé, FT/TT…')"
									/>
									<button
										v-if="!is_readonly && doc.lines.length"
										type="button"
										class="h-[30px] px-2.5 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-700 text-xs font-medium"
										@click="auto_classify_lines"
									>
										{{ __("Auto-classer") }}
									</button>
									<button
										v-if="!is_readonly"
										type="button"
										class="h-[30px] px-2.5 rounded-lg bg-gray-900 hover:bg-gray-800 text-white text-xs font-medium"
										@click="add_line"
									>
										+ {{ __("Ligne") }}
									</button>
								</div>
							</div>

							<!-- Extracted Lines Table -->
							<div class="rb-card overflow-hidden">
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs">
										<thead class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
											<tr>
												<th class="py-2 px-2 w-11 text-center">{{ __("Jour") }}</th>
												<th class="py-2 px-2 min-w-[200px]">{{ __("Libellé") }}</th>
												<th class="py-2 px-2 w-[142px]">{{ __("Référence FT/TT") }}</th>
												<th class="py-2 px-2 w-[112px]">{{ __("Valeur") }}</th>
												<th class="py-2 px-2 w-[114px]">{{ __("Catégorie") }}</th>
												<th class="py-2 px-2 w-[104px] text-right">{{ __("Débit") }}</th>
												<th class="py-2 px-2 w-[104px] text-right">{{ __("Crédit") }}</th>
												<th class="py-2 px-1.5 w-10 text-center" :title="__('Mémorandum (net nul)')">{{ __("Mém.") }}</th>
												<th v-if="!is_readonly" class="py-2 px-1 w-8"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!visible_lines.length">
												<td :colspan="is_readonly ? 8 : 9" class="py-8 text-center text-gray-400">
													{{ __("Aucune ligne extraite. Ajoutez une ligne ou lancez l'extraction OCR/VLM.") }}
												</td>
											</tr>
											<tr
												v-for="r in visible_lines"
												:key="r._key"
												class="hover:bg-gray-50/80 transition-colors"
												:class="r.is_memo ? 'opacity-65' : ''"
											>
												<td class="py-1 px-1.5 text-center">
													<input v-model="r.jour" maxlength="2" class="rb-cell text-center font-mono" :disabled="is_readonly" />
												</td>
												<td class="py-1 px-1.5">
													<input v-model="r.libelle" class="rb-cell font-medium" :disabled="is_readonly" :placeholder="__('Libellé relevé…')" />
												</td>
												<td class="py-1 px-1.5">
													<input v-model="r.reference" class="rb-cell font-mono text-[11px] text-gray-600" :disabled="is_readonly" placeholder="FT…" />
												</td>
												<td class="py-1 px-1.5">
													<input v-model="r.value_date" type="date" class="rb-cell font-mono text-[11px] text-gray-600" :disabled="is_readonly" />
												</td>
												<td class="py-1 px-1.5">
													<select
														v-model="r.category"
														:disabled="is_readonly"
														class="w-full rounded-full border px-2 py-0.5 text-[11px] font-medium outline-none"
														:class="CAT_STYLES[r.category] || CAT_STYLES.Autre"
													>
														<option v-for="c in CATEGORIES" :key="c" :value="c">{{ c }}</option>
													</select>
												</td>
												<td class="py-1 px-1.5">
													<input
														v-model.number="r.debit"
														type="number"
														step="0.001"
														class="rb-cell text-right font-mono"
														:class="flt(r.debit) > 0 ? 'text-rose-700 font-semibold' : 'text-gray-400'"
														:disabled="is_readonly"
													/>
												</td>
												<td class="py-1 px-1.5">
													<input
														v-model.number="r.credit"
														type="number"
														step="0.001"
														class="rb-cell text-right font-mono"
														:class="flt(r.credit) > 0 ? 'text-emerald-700 font-semibold' : 'text-gray-400'"
														:disabled="is_readonly"
													/>
												</td>
												<td class="py-1 px-1.5 text-center">
													<input
														type="checkbox"
														:checked="Boolean(r.is_memo)"
														:disabled="is_readonly"
														@change="r.is_memo = $event.target.checked ? 1 : 0"
													/>
												</td>
												<td v-if="!is_readonly" class="py-1 px-1 text-center">
													<button
														type="button"
														class="p-1 rounded hover:bg-rose-50 text-gray-400 hover:text-rose-600 text-xs"
														:title="__('Supprimer')"
														@click="remove_line(r._key)"
													>
														✕
													</button>
												</td>
											</tr>
										</tbody>
									</table>
								</div>

								<!-- Subtotal Bar -->
								<div class="px-3 py-2 bg-gray-50 border-t border-gray-200 flex flex-wrap items-center justify-between gap-2 text-xs">
									<div class="flex flex-wrap items-center gap-2 text-gray-600">
										<span><strong class="font-mono text-gray-900">{{ visible_lines.length }}</strong> {{ __("ligne(s) affichée(s)") }}</span>
										<span
											v-if="detected_comm_tva_pairs.length"
											class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-amber-50 text-amber-800 border border-amber-200"
										>
											{{ detected_comm_tva_pairs.length }} {{ __("paire(s) Comm/TVA 19%") }}
										</span>
										<span
											v-if="line_totals.memo_count"
											class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-gray-100 text-gray-700 border border-gray-200"
										>
											{{ line_totals.memo_count }} {{ __("mémorandum exclu(s)") }}
										</span>
									</div>
									<div class="flex items-center gap-4 font-mono">
										<span>{{ __("Débit") }}: <strong class="text-rose-700">{{ fmt3(line_totals.debit) }}</strong></span>
										<span>{{ __("Crédit") }}: <strong class="text-emerald-700">{{ fmt3(line_totals.credit) }}</strong></span>
										<span>{{ __("Net") }}: <strong class="text-gray-900">{{ fmt3(line_totals.net) }}</strong></span>
									</div>
								</div>
							</div>
						</div>

						<!-- ========== TAB 2: STRUCTURE & VLM ========== -->
						<div v-show="active_tab === 'schema'" class="space-y-3">
							<div class="flex items-center justify-between">
								<div>
									<h3 class="text-sm font-semibold text-gray-900">
										{{ __("Règles d'extraction VLM / OCR spécifiques aux relevés tunisiens (ATB)") }}
									</h3>
									<p class="text-xs text-gray-500 mt-0.5">
										{{ __("Schéma de validation conçu pour les PDF multi-pages bilingues (Arabe / Français).") }}
									</p>
								</div>
								<span class="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-blue-50 text-blue-700 border border-blue-200">
									Schema v2.1 · ATB
								</span>
							</div>

							<div class="grid grid-cols-1 md:grid-cols-2 gap-3">
								<div class="rb-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">1. {{ __("Équation de contrôle Solde (p.1 ↔ dern. page)") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Le parser extrait obligatoirement solde_ouverture en page 1 et totaux_debit, totaux_credit, solde_cloture en dernière page. Tout écart supérieur à 0,001 TND bloque l'envoi vers le rapprochement.") }}
									</p>
									<div class="mt-2.5 bg-gray-50 border border-gray-200 rounded-lg p-2 font-mono text-[11px] text-gray-700">
										{{ fmt3(control_check.opening) }} − {{ fmt3(control_check.debit) }} + {{ fmt3(control_check.credit) }} = {{ fmt3(control_check.expected) }}
										<span :class="control_check.status === 'Vérifié' ? 'text-emerald-700 font-bold' : 'text-amber-700'">
											{{ control_check.status === "Vérifié" ? "✓" : `(${control_check.status})` }}
										</span>
									</div>
								</div>

								<div class="rb-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">2. {{ __("Appairage automatique Comm + TVA 19%") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Chaque « Comm sur Paiement effet » est souvent séparée de sa ligne TVA (exactement 19%) par une ou deux opérations. Le post-traitement les associe via le numéro d'effet pour ventiler 627100 + 436660.") }}
									</p>
									<div class="mt-2.5 flex items-center gap-2 text-[11px] font-mono">
										<span class="px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">Comm 1,500</span>
										<span class="text-gray-400">× 0,19 =</span>
										<span class="px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200">TVA 0,285</span>
									</div>
								</div>

								<div class="rb-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">3. {{ __("Paires Reservation / Deblocage (net nul)") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Les lignes « Reservation Montant Cheque » et « Deblocage Montant reserve ChQ » s'annulent. Le studio les marque Mémorandum pour éviter tout doublon dans Bank Transaction et dans les sommes Débit/Crédit.") }}
									</p>
								</div>

								<div class="rb-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">4. {{ __("Clés uniques FT / TT & En-tête bilingue") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Les références commençant par FT... (virements, effets, chèques, TPE) ou TT... (versements espèces agence) servent de clé d'idempotence anti-doublon lors des imports.") }}
									</p>
								</div>
							</div>
						</div>

						<!-- ========== TAB 3: JSON & PROMPT ========== -->
						<div v-show="active_tab === 'json'" class="grid grid-cols-1 xl:grid-cols-2 gap-3">
							<div class="rb-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("JSON live (synchronisé avec Lignes)") }}</span>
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
											@click="download_json_file(`releve_bancaire_${doc.name || 'brouillon'}.json`, json_text)"
										>
											{{ __("Télécharger") }}
										</button>
									</div>
								</div>
								<pre class="p-3 text-[11px] font-mono overflow-auto m-0 leading-relaxed max-h-[480px] bg-slate-950 text-emerald-300">{{ json_text }}</pre>
							</div>

							<div class="rb-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("Prompt système VLM (ATB Tunisie)") }}</span>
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

						<!-- ========== TAB 4: RÈGLES & EXPORT 532* ========== -->
						<div v-show="active_tab === 'rules'" class="space-y-3">
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div>
									<h3 class="text-sm font-semibold text-gray-900">
										{{ __("Mapping automatique vers Bank Transaction Rule & PCG 532*") }}
									</h3>
									<p class="text-xs text-gray-500 mt-0.5">
										{{ __("Prévisualisation des règles et écritures prêtes à envoyer vers Rapprochement Manuel et Bank Reconciliation Tool.") }}
									</p>
								</div>
								<button
									type="button"
									class="h-8 px-3 rounded-lg bg-[#1d4ed8] hover:bg-blue-800 text-xs font-semibold text-white"
									@click="open_reconciliation"
								>
									{{ __("Pousser vers") }} {{ doc.bank_account || "532100" }} →
								</button>
							</div>

							<div class="rb-card overflow-hidden">
								<table class="w-full text-left border-collapse text-xs">
									<thead class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
										<tr>
											<th class="py-2.5 px-3">{{ __("Motif / Préfixe libellé ATB") }}</th>
											<th class="py-2.5 px-3">{{ __("Catégorie") }}</th>
											<th class="py-2.5 px-3">{{ __("Compte contrepartie") }}</th>
											<th class="py-2.5 px-3">{{ __("Destination module") }}</th>
											<th class="py-2.5 px-3 text-right">{{ __("Lignes") }}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-gray-100">
										<tr v-for="rule in MAPPING_RULES" :key="rule.pattern" class="hover:bg-gray-50">
											<td class="py-2.5 px-3 font-medium text-gray-800">{{ rule.pattern }}</td>
											<td class="py-2.5 px-3">
												<span class="inline-flex px-2 py-0.5 rounded-full text-[11px] font-medium border" :class="CAT_STYLES[rule.cat]">
													{{ rule.cat }}
												</span>
											</td>
											<td class="py-2.5 px-3 font-mono text-[11px] text-gray-700">{{ rule.acct }}</td>
											<td class="py-2.5 px-3">
												<button
													v-if="rule.route"
													type="button"
													class="text-blue-700 hover:underline font-medium"
													@click="go_page(rule.route)"
												>
													{{ rule.dest }}
												</button>
												<span v-else class="text-gray-600">{{ rule.dest }}</span>
											</td>
											<td class="py-2.5 px-3 text-right font-mono font-semibold text-gray-900">
												{{ cat_count(rule.cat) }}
											</td>
										</tr>
									</tbody>
								</table>
							</div>

							<div class="grid grid-cols-1 md:grid-cols-3 gap-3">
								<div class="rb-card p-3">
									<div class="text-[11px] font-semibold text-gray-500 uppercase">{{ __("Compte Trésorerie") }}</div>
									<div class="text-base font-bold font-mono text-gray-900 mt-1">{{ selected_banque_meta?.account || "532100" }}</div>
									<div class="text-xs text-gray-600 mt-0.5">{{ doc.bank_name || doc.bank_account || __("Banque TND") }}</div>
								</div>
								<div class="rb-card p-3">
									<div class="text-[11px] font-semibold text-gray-500 uppercase">{{ __("Frais & TVA déductible") }}</div>
									<div class="text-base font-bold font-mono text-gray-900 mt-1">627100 / 436660</div>
									<div class="text-xs text-gray-600 mt-0.5">{{ detected_comm_tva_pairs.length }} {{ __("paire(s) 19% détectée(s)") }}</div>
								</div>
								<div class="rb-card p-3">
									<div class="text-[11px] font-semibold text-gray-500 uppercase">{{ __("Idempotence Import") }}</div>
									<div class="text-base font-bold font-mono text-emerald-700 mt-1">{{ __("Clé FT / TT") }}</div>
									<div class="text-xs text-gray-600 mt-0.5">{{ __("0 doublon garanti lors des re-imports") }}</div>
								</div>
							</div>

							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="BQ"
								tiers-title="Banque (532*) / Tiers"
								:preview-lines="rb_preview_lines"
								:prechecks="rb_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '') + '-' + control_check.closing"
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
			:suggested-lines="entry_drawer_name === doc.name ? rb_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.rb-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.rb-card { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.rb-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 9px; font-size: 12px; color: #111827; }
.rb-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.rb-input:disabled { opacity: 0.72; cursor: not-allowed; }
.rb-label { display: flex; font-size: 10.5px; font-weight: 500; color: #4b5563; margin-bottom: 2px; }
.rb-cell { width: 100%; background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 5px; font-size: 11.5px; }
.rb-cell:focus { outline: none; background: #fff; border-color: #2490ef; }
.rb-eq-input { width: 104px; background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 1px 3px; font-size: 12.5px; }
.rb-eq-input:focus { outline: none; background: #fff; border-color: #2490ef; }

/* Espresso dark mode (deep + global so PDF viewer and child panels inherit) */
.rb-island.is-dark, :global([data-theme="dark"] .rb-island) { background: #171717 !important; color: #f8f8f8 !important; color-scheme: dark; }
.rb-island.is-dark :deep(.rb-card), :global([data-theme="dark"] .rb-island .rb-card) { background: #1f1f1f !important; border-color: #343434 !important; }
.rb-island.is-dark :deep(.rb-eq-ok), :global([data-theme="dark"] .rb-island .rb-eq-ok) { background: rgba(5, 150, 105, 0.12) !important; border-color: rgba(16, 185, 129, 0.35) !important; }
.rb-island.is-dark :deep(.rb-eq-err), :global([data-theme="dark"] .rb-island .rb-eq-err) { background: rgba(225, 29, 72, 0.12) !important; border-color: rgba(244, 63, 94, 0.35) !important; }
.rb-island.is-dark :deep(.bg-white), :global([data-theme="dark"] .rb-island .bg-white) { background-color: #1f1f1f !important; }
.rb-island.is-dark :deep(.bg-white\/80), :global([data-theme="dark"] .rb-island .bg-white\/80) { background-color: rgba(31, 31, 31, 0.92) !important; }
.rb-island.is-dark :deep(.bg-gray-50), .rb-island.is-dark :deep(.bg-gray-50\/70), .rb-island.is-dark :deep(.bg-gray-50\/50),
.rb-island.is-dark :deep(.bg-\[\#f8f9fb\]), .rb-island.is-dark :deep(.bg-\[\#f4f5f7\]), .rb-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .rb-island .bg-gray-50), :global([data-theme="dark"] .rb-island .bg-gray-50\/70), :global([data-theme="dark"] .rb-island .bg-gray-50\/50),
:global([data-theme="dark"] .rb-island .bg-\[\#f8f9fb\]), :global([data-theme="dark"] .rb-island .bg-\[\#f4f5f7\]), :global([data-theme="dark"] .rb-island .bg-\[\#f5f6f8\]) { background-color: #1a1a1a !important; }
.rb-island.is-dark :deep(.bg-\[\#e9edf2\]), .rb-island.is-dark :deep(.bg-gray-100), .rb-island.is-dark :deep(.bg-slate-100),
:global([data-theme="dark"] .rb-island .bg-\[\#e9edf2\]), :global([data-theme="dark"] .rb-island .bg-gray-100), :global([data-theme="dark"] .rb-island .bg-slate-100) { background-color: #242424 !important; }
.rb-island.is-dark :deep(.bg-gray-200), :global([data-theme="dark"] .rb-island .bg-gray-200) { background-color: #2e2e2e !important; }
.rb-island.is-dark :deep(.bg-blue-50), .rb-island.is-dark :deep(.bg-blue-50\/25), .rb-island.is-dark :deep(.bg-blue-50\/40), .rb-island.is-dark :deep(.bg-blue-100),
:global([data-theme="dark"] .rb-island .bg-blue-50), :global([data-theme="dark"] .rb-island .bg-blue-50\/25), :global([data-theme="dark"] .rb-island .bg-blue-50\/40), :global([data-theme="dark"] .rb-island .bg-blue-100) { background-color: rgba(37, 99, 235, 0.16) !important; }
.rb-island.is-dark :deep(.bg-emerald-50), .rb-island.is-dark :deep(.bg-emerald-50\/40), .rb-island.is-dark :deep(.bg-emerald-50\/70), .rb-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .rb-island .bg-emerald-50), :global([data-theme="dark"] .rb-island .bg-emerald-50\/40), :global([data-theme="dark"] .rb-island .bg-emerald-50\/70), :global([data-theme="dark"] .rb-island .bg-emerald-100) { background-color: rgba(5, 150, 105, 0.16) !important; }
.rb-island.is-dark :deep(.bg-amber-50), .rb-island.is-dark :deep(.bg-amber-50\/40), .rb-island.is-dark :deep(.bg-amber-50\/70), .rb-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .rb-island .bg-amber-50), :global([data-theme="dark"] .rb-island .bg-amber-50\/40), :global([data-theme="dark"] .rb-island .bg-amber-50\/70), :global([data-theme="dark"] .rb-island .bg-amber-100) { background-color: rgba(217, 119, 6, 0.18) !important; }
.rb-island.is-dark :deep(.bg-rose-50), .rb-island.is-dark :deep(.bg-rose-50\/70), .rb-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .rb-island .bg-rose-50), :global([data-theme="dark"] .rb-island .bg-rose-50\/70), :global([data-theme="dark"] .rb-island .bg-red-50) { background-color: rgba(225, 29, 72, 0.16) !important; }
.rb-island.is-dark :deep(.bg-indigo-50), :global([data-theme="dark"] .rb-island .bg-indigo-50) { background-color: rgba(99, 102, 241, 0.18) !important; }
.rb-island.is-dark :deep(.bg-sky-50), :global([data-theme="dark"] .rb-island .bg-sky-50) { background-color: rgba(14, 165, 233, 0.18) !important; }
.rb-island.is-dark :deep(.bg-purple-50), :global([data-theme="dark"] .rb-island .bg-purple-50) { background-color: rgba(168, 85, 247, 0.18) !important; }
.rb-island.is-dark :deep(.bg-teal-50), :global([data-theme="dark"] .rb-island .bg-teal-50) { background-color: rgba(20, 184, 166, 0.18) !important; }
.rb-island.is-dark :deep(.rb-dropdown), :global([data-theme="dark"] .rb-island .rb-dropdown) { background: #262626 !important; border-color: #3f3f3f !important; }
.rb-island.is-dark :deep(.border-gray-300), .rb-island.is-dark :deep(.border-gray-200), .rb-island.is-dark :deep(.border-gray-100), .rb-island.is-dark :deep(.border-slate-200),
:global([data-theme="dark"] .rb-island .border-gray-300), :global([data-theme="dark"] .rb-island .border-gray-200), :global([data-theme="dark"] .rb-island .border-gray-100), :global([data-theme="dark"] .rb-island .border-slate-200) { border-color: #383838 !important; }
.rb-island.is-dark :deep(.border-blue-200), :global([data-theme="dark"] .rb-island .border-blue-200) { border-color: rgba(59, 130, 246, 0.35) !important; }
.rb-island.is-dark :deep(.border-emerald-200), :global([data-theme="dark"] .rb-island .border-emerald-200) { border-color: rgba(16, 185, 129, 0.35) !important; }
.rb-island.is-dark :deep(.border-amber-200), :global([data-theme="dark"] .rb-island .border-amber-200) { border-color: rgba(245, 158, 11, 0.35) !important; }
.rb-island.is-dark :deep(.border-rose-200), .rb-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .rb-island .border-rose-200), :global([data-theme="dark"] .rb-island .border-red-200) { border-color: rgba(244, 63, 94, 0.35) !important; }
.rb-island.is-dark :deep(.border-indigo-200), :global([data-theme="dark"] .rb-island .border-indigo-200) { border-color: rgba(99, 102, 241, 0.35) !important; }
.rb-island.is-dark :deep(.border-sky-200), :global([data-theme="dark"] .rb-island .border-sky-200) { border-color: rgba(14, 165, 233, 0.35) !important; }
.rb-island.is-dark :deep(.border-purple-200), :global([data-theme="dark"] .rb-island .border-purple-200) { border-color: rgba(168, 85, 247, 0.35) !important; }
.rb-island.is-dark :deep(.border-teal-200), :global([data-theme="dark"] .rb-island .border-teal-200) { border-color: rgba(20, 184, 166, 0.35) !important; }
.rb-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.rb-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rb-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rb-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) { border-color: #2c2c2c !important; }
.rb-island.is-dark :deep(.text-gray-900), .rb-island.is-dark :deep(.text-gray-800), .rb-island.is-dark :deep(.text-gray-700), .rb-island.is-dark :deep(.text-slate-700),
:global([data-theme="dark"] .rb-island .text-gray-900), :global([data-theme="dark"] .rb-island .text-gray-800), :global([data-theme="dark"] .rb-island .text-gray-700), :global([data-theme="dark"] .rb-island .text-slate-700) { color: #f3f3f3 !important; }
.rb-island.is-dark :deep(.text-gray-600), .rb-island.is-dark :deep(.text-gray-500), .rb-island.is-dark :deep(.text-gray-400), .rb-island.is-dark :deep(.rb-label),
:global([data-theme="dark"] .rb-island .text-gray-600), :global([data-theme="dark"] .rb-island .text-gray-500), :global([data-theme="dark"] .rb-island .text-gray-400), :global([data-theme="dark"] .rb-island .rb-label) { color: #a3a3a3 !important; }
.rb-island.is-dark :deep(.text-amber-800), .rb-island.is-dark :deep(.text-amber-900), .rb-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .rb-island .text-amber-800), :global([data-theme="dark"] .rb-island .text-amber-900), :global([data-theme="dark"] .rb-island .text-amber-700) { color: #fcd34d !important; }
.rb-island.is-dark :deep(.text-emerald-700), .rb-island.is-dark :deep(.text-emerald-800), .rb-island.is-dark :deep(.text-emerald-900), .rb-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .rb-island .text-emerald-700), :global([data-theme="dark"] .rb-island .text-emerald-800), :global([data-theme="dark"] .rb-island .text-emerald-900), :global([data-theme="dark"] .rb-island .text-emerald-600) { color: #6ee7b7 !important; }
.rb-island.is-dark :deep(.text-blue-900), .rb-island.is-dark :deep(.text-blue-800), .rb-island.is-dark :deep(.text-blue-700), .rb-island.is-dark :deep(.text-blue-600),
:global([data-theme="dark"] .rb-island .text-blue-900), :global([data-theme="dark"] .rb-island .text-blue-800), :global([data-theme="dark"] .rb-island .text-blue-700), :global([data-theme="dark"] .rb-island .text-blue-600) { color: #93c5fd !important; }
.rb-island.is-dark :deep(.text-rose-700), .rb-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .rb-island .text-rose-700), :global([data-theme="dark"] .rb-island .text-red-700) { color: #fda4af !important; }
.rb-island.is-dark :deep(.text-indigo-700), :global([data-theme="dark"] .rb-island .text-indigo-700) { color: #a5b4fc !important; }
.rb-island.is-dark :deep(.text-sky-700), :global([data-theme="dark"] .rb-island .text-sky-700) { color: #7dd3fc !important; }
.rb-island.is-dark :deep(.text-purple-700), :global([data-theme="dark"] .rb-island .text-purple-700) { color: #d8b4fe !important; }
.rb-island.is-dark :deep(.text-teal-700), :global([data-theme="dark"] .rb-island .text-teal-700) { color: #5eead4 !important; }
.rb-island.is-dark :deep(input), .rb-island.is-dark :deep(select), .rb-island.is-dark :deep(textarea),
:global([data-theme="dark"] .rb-island input), :global([data-theme="dark"] .rb-island select), :global([data-theme="dark"] .rb-island textarea) { background-color: #242424 !important; border-color: #3e3e3e !important; color: #f8f8f8 !important; color-scheme: dark; }
.rb-island.is-dark :deep(.rb-cell), .rb-island.is-dark :deep(.rb-eq-input),
:global([data-theme="dark"] .rb-island .rb-cell), :global([data-theme="dark"] .rb-island .rb-eq-input) { background-color: transparent !important; border-color: transparent !important; color: #f3f3f3 !important; }
.rb-island.is-dark :deep(.rb-cell:focus), .rb-island.is-dark :deep(.rb-eq-input:focus),
:global([data-theme="dark"] .rb-island .rb-cell:focus), :global([data-theme="dark"] .rb-island .rb-eq-input:focus) { background-color: #262626 !important; border-color: #2490ef !important; }
.rb-island.is-dark :deep(tr:hover), :global([data-theme="dark"] .rb-island tr:hover) { background-color: #262626 !important; }
.rb-island.is-dark :deep(.hover\:bg-gray-50:hover), .rb-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .rb-island .hover\:bg-gray-50:hover), :global([data-theme="dark"] .rb-island .hover\:bg-gray-100:hover) { background-color: #292929 !important; }
</style>

<!-- Lettre de Change — Frappe UI split-view OCR/VLM Studio island page under Payable
     (Journal AC), backed by Lettre de Change + FacturePdfViewer + EcritureLettragePanel.
     Native Frappe Desk header only, Espresso dark mode, 12-digit LCN check, 20-digit
     Tunisian RIB mod-97 check, maturity schedule KPIs, and 401* -> 403* -> 532* cycle. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "Lettre de Change";
const TITLE = "Lettre de Change";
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
function days_between(d1, d2) {
	if (!d1 || !d2) return null;
	const a = new Date(d1);
	const b = new Date(d2);
	if (Number.isNaN(a.getTime()) || Number.isNaN(b.getTime())) return null;
	return Math.round((b.getTime() - a.getTime()) / 86400000);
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
const active_tab = ref("fiche");
const active_field = ref("");
const active_hint = ref("");
const uploading = ref(false);
const saving = ref(false);

// ── List / Échéancier state & KPIs ───────────────────────────────────────────
const list_loading = ref(false);
const rows = ref([]);
const total_count = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");

const list_kpis = computed(() => {
	let encours = 0;
	let paid = 0;
	let next_due = null;
	for (const r of rows.value) {
		const amt = flt(r.amount);
		if (r.entry_status === "Comptabilisee" || r.status === "Processed") {
			paid += amt;
		} else {
			encours += amt;
			if (r.due_date && (!next_due || r.due_date < next_due.due_date)) {
				next_due = r;
			}
		}
	}
	return {
		encours: round3(encours),
		paid: round3(paid),
		next_due_date: next_due?.due_date || "—",
		next_due_label: next_due
			? [next_due.drawer_name || next_due.supplier, `${fmt3(next_due.amount)} TND`].filter(Boolean).join(" · ")
			: __("Aucune échéance en attente"),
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
		const q = list_search.value.trim();
		const or_filters = q
			? [
					["name", "like", `%${q}%`],
					["lcn_number", "like", `%${q}%`],
					["supplier", "like", `%${q}%`],
					["drawer_name", "like", `%${q}%`],
					["domiciliation", "like", `%${q}%`],
					["rib", "like", `%${q}%`],
					["linked_facture_achat", "like", `%${q}%`],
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
					"lcn_number",
					"reference_number",
					"supplier",
					"drawer_name",
					"domiciliation",
					"bank_account",
					"posting_date",
					"due_date",
					"days_to_maturity",
					"amount",
					"currency",
					"protestable",
					"acceptation_present",
					"status",
					"ocr_status",
					"entry_status",
					"entry_doctype",
					"entry",
				],
				order_by: "due_date asc, modified desc",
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
		journal: "AC",
		entreprise: ctx.entreprise || "",
		exercice: ctx.exercice || "",
		lcn_number: "",
		reference_number: "",
		creation_place: "",
		posting_date: today,
		due_date: "",
		days_to_maturity: 0,
		transfer_date: "",
		file_name: "",
		attachment: "",
		supplier: "",
		drawer_name: "",
		order_of: "",
		drawee_name: ctx.entreprise_label || "",
		protestable: "Oui",
		rib: "",
		domiciliation: "",
		bank_account: "",
		aval: "",
		stamp_label: "",
		acceptation_present: 0,
		signature_present: 0,
		amount: 0,
		currency: "TND",
		linked_facture_achat: "",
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

// ── Autocompletes (Supplier, Banque, Facture Achat) ──────────────────────────
const supplier_options = ref([]);
const supplier_dropdown = ref(false);
async function search_suppliers(q = "") {
	supplier_options.value =
		(await frappe.xcall("frappe.client.get_list", {
			doctype: "Supplier",
			filters: q ? [["supplier_name", "like", `%${q}%`]] : undefined,
			fields: ["name", "supplier_name"],
			order_by: "supplier_name asc",
			limit_page_length: 25,
		})) || [];
}
function select_supplier(s) {
	doc.supplier = s.name;
	if (!doc.drawer_name) doc.drawer_name = s.supplier_name || s.name;
	if (!doc.order_of) doc.order_of = s.supplier_name || s.name;
	supplier_dropdown.value = false;
}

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
			fields: ["name", "bank_name", "agency", "account", "currency", "rib"],
			order_by: "bank_name asc",
			limit_page_length: 25,
		})) || [];
}
function select_bank(b) {
	doc.bank_account = b.name;
	selected_banque_meta.value = b;
	if (!doc.domiciliation) {
		doc.domiciliation = [b.bank_name || b.name, b.agency].filter(Boolean).join(" ");
	}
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
			fieldname: ["name", "bank_name", "agency", "account", "currency", "rib"],
		});
	} catch {
		selected_banque_meta.value = null;
	}
}

const fa_options = ref([]);
const fa_dropdown = ref(false);
async function search_factures(q = "") {
	const ctx = context_obj() || {};
	const filters = [];
	if (ctx.entreprise) filters.push(["entreprise", "=", ctx.entreprise]);
	if (ctx.exercice) filters.push(["exercice", "=", ctx.exercice]);
	if (doc.supplier) filters.push(["supplier", "=", doc.supplier]);
	fa_options.value =
		(await frappe.xcall("frappe.client.get_list", {
			doctype: "Facture Achat",
			filters,
			or_filters: q
				? [
						["name", "like", `%${q}%`],
						["reference_number", "like", `%${q}%`],
						["supplier", "like", `%${q}%`],
				  ]
				: undefined,
			fields: ["name", "reference_number", "supplier", "posting_date", "total_ttc"],
			order_by: "posting_date desc",
			limit_page_length: 20,
		})) || [];
}
function select_facture(fa) {
	doc.linked_facture_achat = fa.name;
	if (!doc.supplier && fa.supplier) doc.supplier = fa.supplier;
	if (!flt(doc.amount) && flt(fa.total_ttc)) doc.amount = round3(fa.total_ttc);
	fa_dropdown.value = false;
}

// ── Live Validations (LCN 12-digit, RIB 20-digit mod 97, maturity days) ──────
const lcn_digits = computed(() => String(doc.lcn_number || "").replace(/\D/g, ""));
const lcn_valid = computed(() => {
	if (!lcn_digits.value) return null;
	return lcn_digits.value.length === 12;
});

const rib_info = computed(() => {
	const digits = String(doc.rib || "").replace(/\D/g, "");
	if (!digits) return { valid: null, bank: "", message: "" };
	const bank = TN_BANK_CODES[digits.slice(0, 2)] || "";
	if (digits.length !== 20) {
		return { valid: false, bank, message: __("{0}/20 chiffres", [digits.length]) };
	}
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
		bank,
		message: modOk ? __("RIB valide{0}", [bank ? ` · ${bank}` : ""]) : __("Clé RIB invalide (mod 97)"),
	};
});

const maturity_days = computed(() => days_between(doc.posting_date, doc.due_date));

const status_badge = computed(() => {
	if (doc.entry_status === "Comptabilisee") return { label: __("403* Validée"), tone: "ok" };
	if (doc.due_date && maturity_days.value !== null) {
		return { label: __("Éch. {0} j", [maturity_days.value]), tone: maturity_days.value < 0 ? "err" : "warn" };
	}
	if (doc.ocr_status === "Termine") {
		const conf = Math.round(flt(doc.ocr_confidence));
		return { label: conf ? `OCR Traité · ${conf}%` : "OCR Traité", tone: "ok" };
	}
	if (doc.ocr_status === "En cours") return { label: "OCR En cours…", tone: "info" };
	if (doc.ocr_status === "Echec") return { label: "OCR Échec", tone: "err" };
	return {
		label: doc.attachment ? __("Fichier prêt pour OCR") : __("Aucune traite chargée"),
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
		toast(__("Lettre de change jointe avec succès."), "green");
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
const prompt_text = `Tu es un extracteur OCR/VLM spécialisé dans les Lettres de Change Normalisées tunisiennes (LCN / كمبيالة).

1. Extraire numero_lcn (12 chiffres — croiser coin supérieur droit, ligne CMC7 et code-barres).
2. Extraire lieu_creation, date_creation (YYYY-MM-DD), date_echeance (YYYY-MM-DD).
3. Extraire tireur (fournisseur), payer_a_lordre_de, tire (nom + adresse), rib_tire (20 chiffres), domiciliation.
4. Extraire montant_tnd (float, 3 décimales exactes, croiser les 2 cases chiffrées et montant_en_lettres).
5. Extraire protestable ("Oui" | "Non"), acceptation_presente (bool), signature_tire_presente (bool), aval (string | null).`;

const json_text = computed(() =>
	JSON.stringify(
		{
			doctype: DOCTYPE,
			name: doc.name || null,
			section: "Payable",
			numero_lcn: doc.lcn_number || null,
			lieu_creation: doc.creation_place || null,
			date_creation: doc.posting_date || null,
			date_echeance: doc.due_date || null,
			jours_echeance: maturity_days.value,
			supplier: doc.supplier || null,
			tireur_fournisseur: doc.drawer_name || null,
			payer_a_lordre_de: doc.order_of || null,
			tire: doc.drawee_name || null,
			rib_tire: doc.rib || null,
			domiciliation: doc.domiciliation || null,
			bank_account: doc.bank_account || null,
			protestable: doc.protestable || "Oui",
			montant_tnd: round3(doc.amount),
			devise: doc.currency || "TND",
			montant_en_lettres: doc.amount_in_words || null,
			facture_achat_liee: doc.linked_facture_achat || null,
			acceptation_presente: Boolean(doc.acceptation_present),
			signature_tire_presente: Boolean(doc.signature_present),
			stamp_label: doc.stamp_label || null,
			aval: doc.aval || null,
		},
		null,
		2
	)
);

// ── Accounting Cycle 401* -> 403* -> 532* ────────────────────────────────────
const bank_acct_label = computed(
	() => selected_banque_meta.value?.account || `532200 · ${doc.domiciliation || doc.bank_account || "Banque domiciliée"}`
);

const compta_rows = computed(() => {
	const m = round3(doc.amount);
	const lcn = doc.lcn_number || doc.name || "—";
	const tireur = doc.drawer_name || doc.supplier || "Fournisseur";
	const ech = doc.due_date || "—";
	return [
		{ step: "1. Acceptation traite", acct: `401000 · Fournisseurs (${tireur})`, lib: `Règlement par LCN ${lcn}`, d: m, c: 0 },
		{ step: "1. Acceptation traite", acct: "403000 · Fournisseurs — Effets à payer", lib: `LCN ${lcn} (éch. ${ech})`, d: 0, c: m },
		{ step: `2. À l'échéance (${ech})`, acct: "403000 · Fournisseurs — Effets à payer", lib: `Paiement effet ${lcn}`, d: m, c: 0 },
		{ step: `2. À l'échéance (${ech})`, acct: bank_acct_label.value, lib: `Débit auto relevé ${lcn}`, d: 0, c: m },
	];
});

const lcn_preview_lines = computed(() => {
	const m = round3(doc.amount);
	if (!m) return [];
	const lcn = doc.lcn_number || doc.name || "—";
	const tireur = doc.drawer_name || doc.supplier || "Fournisseur";
	return [
		{ account: `401000 · Fournisseurs (${tireur})`, libelle: `Règlement par LCN ${lcn}`, debit: m, credit: 0 },
		{ account: "403000 · Fournisseurs — Effets à payer", libelle: `LCN ${lcn} (éch. ${doc.due_date || "—"})`, debit: 0, credit: m, tone: "accent" },
	];
});

const lcn_prechecks = computed(() => [
	{
		label: __("Numéro LCN normalisé (12 chiffres)"),
		value: lcn_valid.value === true ? `${lcn_digits.value} ✓` : lcn_digits.value ? `${lcn_digits.value.length}/12` : __("Non renseigné"),
		tone: lcn_valid.value === true ? "ok" : "warn",
	},
	{
		label: __("RIB / RIP du Tiré (20 chiffres mod 97)"),
		value: rib_info.value.message || __("Non renseigné"),
		tone: rib_info.value.valid === true ? "ok" : rib_info.value.valid === false ? "warn" : "ok",
	},
	{
		label: __("Acceptation & Signature du tiré"),
		value: doc.acceptation_present && doc.signature_present ? __("Présentes ✓") : __("À vérifier"),
		tone: doc.acceptation_present && doc.signature_present ? "ok" : "warn",
	},
]);

// ── CRUD ─────────────────────────────────────────────────────────────────────
function populate_doc(d) {
	const base = empty_doc();
	Object.assign(doc, base, {
		name: d.name || "",
		mvt: d.mvt || "",
		journal: d.journal || "AC",
		entreprise: d.entreprise || base.entreprise,
		exercice: d.exercice || base.exercice,
		lcn_number: d.lcn_number || "",
		reference_number: d.reference_number || "",
		creation_place: d.creation_place || "",
		posting_date: d.posting_date || base.posting_date,
		due_date: d.due_date || "",
		days_to_maturity: parseInt(d.days_to_maturity, 10) || 0,
		transfer_date: d.transfer_date || "",
		file_name: d.file_name || "",
		attachment: d.attachment || "",
		supplier: d.supplier || "",
		drawer_name: d.drawer_name || "",
		order_of: d.order_of || "",
		drawee_name: d.drawee_name || base.drawee_name,
		protestable: d.protestable || "Oui",
		rib: d.rib || "",
		domiciliation: d.domiciliation || "",
		bank_account: d.bank_account || "",
		aval: d.aval || "",
		stamp_label: d.stamp_label || "",
		acceptation_present: d.acceptation_present ? 1 : 0,
		signature_present: d.signature_present ? 1 : 0,
		amount: flt(d.amount),
		currency: d.currency || "TND",
		linked_facture_achat: d.linked_facture_achat || "",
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
	ocr_boxes.value = parse_boxes(d.ocr_boxes_json);
	load_bank_meta(doc.bank_account);
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	populate_doc(d);
	mode.value = view_mode;
	active_tab.value = "fiche";
	update_title();
	nextTick(sync_desk_buttons);
}

function open_new() {
	Object.assign(doc, empty_doc());
	selected_banque_meta.value = null;
	ocr_boxes.value = [];
	mode.value = "creation";
	active_tab.value = "fiche";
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
	saving.value = true;
	try {
		const ctx = context_obj() || {};
		const payload = {
			doctype: DOCTYPE,
			entreprise: doc.entreprise || ctx.entreprise,
			exercice: doc.exercice || ctx.exercice,
			lcn_number: doc.lcn_number,
			reference_number: doc.lcn_number || doc.reference_number,
			creation_place: doc.creation_place,
			posting_date: doc.posting_date,
			due_date: doc.due_date || null,
			attachment: doc.attachment,
			supplier: doc.supplier || null,
			drawer_name: doc.drawer_name,
			order_of: doc.order_of,
			drawee_name: doc.drawee_name,
			protestable: doc.protestable || "Oui",
			rib: doc.rib,
			domiciliation: doc.domiciliation,
			bank_account: doc.bank_account || null,
			aval: doc.aval,
			stamp_label: doc.stamp_label,
			acceptation_present: doc.acceptation_present ? 1 : 0,
			signature_present: doc.signature_present ? 1 : 0,
			amount: round3(doc.amount),
			currency: doc.currency || "TND",
			linked_facture_achat: doc.linked_facture_achat || null,
			amount_in_words: doc.amount_in_words,
			status: doc.status,
			description: doc.description,
			ocr_boxes_json: doc.ocr_boxes_json,
			ocr_raw_json: doc.ocr_raw_json,
		};

		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		toast(__("Lettre de Change enregistrée."), "green");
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

function verify_math() {
	const msgs = [__("Montant : {0} TND", [fmt3(doc.amount)])];
	if (lcn_valid.value === false) msgs.push(__("LCN : {0}/12 chiffres", [lcn_digits.value.length]));
	else if (lcn_valid.value === true) msgs.push(__("LCN OK (12 chiffres)"));
	if (rib_info.value.message) msgs.push(rib_info.value.message);
	if (maturity_days.value !== null) msgs.push(__("Échéance : {0} j", [maturity_days.value]));
	toast(msgs.join(" · "), lcn_valid.value === false || rib_info.value.valid === false ? "orange" : "green");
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
	if (window.frappe?.get_route?.()?.[0] !== "lettre-de-change-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;
	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouvelle Lettre de Change"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Échéancier"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => {
		show_viewer.value = !show_viewer.value;
		nextTick(sync_desk_buttons);
	});
	p.add_inner_button(__("Verify Math"), () => verify_math());
	p.add_inner_button(__("Export JSON"), () => {
		download_json_file(`lettre_de_change_${doc.lcn_number || doc.name || "brouillon"}.json`, json_text.value);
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
	const base = mode.value === "list" ? __(TITLE) : `${__(TITLE)} / ${doc.lcn_number || doc.name || __("Nouveau")}`;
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
	window.$(document).on("axeane-context-changed.lc-island", () => {
		update_title();
		load_list();
	});
	window.$(document).on("page-change.lc-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.lc-island");
	window.$(document).off("page-change.lc-island");
});
</script>

<template>
	<div class="lc-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">
			{{ render_error }}
		</div>
		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">
				{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}
			</div>
		</div>

		<!-- ==================== LIST / ÉCHÉANCIER MODE ==================== -->
		<template v-else-if="mode === 'list'">
			<div class="flex-1 min-h-0 overflow-auto p-4 space-y-4">
				<div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
					<div class="lc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Traites en portefeuille") }}</div>
						<div class="font-mono text-xl font-bold text-gray-900 mt-1">{{ total_count }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("Section Payable · 403000") }}</div>
					</div>
					<div class="lc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Prochaine échéance") }}</div>
						<div class="font-mono text-xl font-bold text-amber-700 mt-1">{{ list_kpis.next_due_date }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5 truncate">{{ list_kpis.next_due_label }}</div>
					</div>
					<div class="lc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Encours 403000") }}</div>
						<div class="font-mono text-xl font-bold text-blue-700 mt-1">{{ fmt3(list_kpis.encours) }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("TND · Page affichée") }}</div>
					</div>
					<div class="lc-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Payées / Comptabilisées") }}</div>
						<div class="font-mono text-xl font-bold text-emerald-700 mt-1">{{ fmt3(list_kpis.paid) }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("TND · Effets réglés") }}</div>
					</div>
				</div>

				<div class="lc-card overflow-hidden">
					<div class="px-4 py-2.5 border-b border-gray-200 bg-gray-50/70 flex items-center gap-2 flex-wrap text-xs">
						<span class="font-semibold text-gray-800 mr-1">{{ __("Échéancier Lettres de Change (Payable)") }}</span>
						<input
							v-model="list_search"
							type="text"
							class="lc-input !w-64 !py-1.5"
							:placeholder="__('Rechercher N° LCN, fournisseur, RIB…')"
							@keyup.enter="page = 1; load_list()"
						/>
						<select v-model="list_status" class="lc-input !w-36 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Statut : Tous") }}</option>
							<option value="Pending">Pending</option>
							<option value="Processed">Processed</option>
							<option value="Rejected">Rejected</option>
						</select>
						<button
							type="button"
							class="ml-auto px-3 py-1.5 rounded-lg bg-[#1d4ed8] hover:bg-blue-800 text-white text-xs font-semibold"
							@click="open_new()"
						>
							+ {{ __("Scanner une LCN") }}
						</button>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
									<th class="px-3.5 py-2.5">{{ __("N° LCN") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Tireur (Fournisseur)") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Domiciliation") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Création") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Échéance") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Montant (TND)") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Statut") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Action") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-gray-100">
								<tr v-if="list_loading">
									<td colspan="8" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td>
								</tr>
								<tr v-else-if="!rows.length">
									<td colspan="8" class="px-4 py-12 text-center text-gray-400">
										<div class="font-medium text-gray-600">{{ __("Aucune Lettre de Change pour ce contexte.") }}</div>
										<button
											type="button"
											class="mt-3 px-3 py-1.5 rounded-lg bg-[#1d4ed8] hover:bg-blue-800 text-white text-xs font-semibold"
											@click="open_new()"
										>
											+ {{ __("Créer votre première Lettre de Change") }}
										</button>
									</td>
								</tr>
								<tr
									v-for="r in rows"
									:key="r.name"
									class="hover:bg-blue-50/40 cursor-pointer transition"
									@click="open_doc(r.name, 'inspect')"
								>
									<td class="px-3.5 py-2.5 font-mono font-semibold text-blue-700">{{ r.lcn_number || r.reference_number || r.name }}</td>
									<td class="px-3.5 py-2.5 font-semibold text-gray-900">{{ r.drawer_name || r.supplier || "—" }}</td>
									<td class="px-3.5 py-2.5 text-gray-600">{{ r.domiciliation || r.bank_account || "—" }}</td>
									<td class="px-3.5 py-2.5 font-mono text-gray-700">{{ r.posting_date || "—" }}</td>
									<td class="px-3.5 py-2.5 font-mono font-semibold text-amber-800">{{ r.due_date || "—" }}</td>
									<td class="px-3.5 py-2.5 text-right font-mono font-semibold text-gray-900">{{ fmt3(r.amount) }}</td>
									<td class="px-3.5 py-2.5">
										<span
											class="inline-flex items-center px-2 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap"
											:class="
												r.entry_status === 'Comptabilisee' || r.status === 'Processed'
													? 'bg-emerald-50 text-emerald-700 border-emerald-200'
													: r.status === 'Rejected'
														? 'bg-rose-50 text-rose-700 border-rose-200'
														: 'bg-amber-50 text-amber-800 border-amber-200'
											"
										>
											{{
												r.entry_status === "Comptabilisee"
													? __("403* Comptabilisée")
													: r.acceptation_present
														? __("Acceptée · À échoir")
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
				<!-- LEFT: PDF PREVIEW / DROPZONE (no PDF-split bar) -->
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

				<!-- RIGHT: OCR/VLM LCN STUDIO -->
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
								:class="active_tab === 'fiche' ? 'font-semibold border-[#1d4ed8] text-[#1d4ed8]' : 'font-medium border-transparent text-gray-500'"
								@click="active_tab = 'fiche'"
							>
								{{ __("Effet extrait") }}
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
								{{ __("Écriture 403* & Lien 532*") }}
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
						<!-- ========== TAB 1: EFFET EXTRAIT ========== -->
						<div v-show="active_tab === 'fiche'" class="space-y-3">
							<!-- Status & Concordance Banner -->
							<div
								class="rounded-xl border p-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
								:class="lcn_valid === false ? 'lc-eq-warn border-amber-200 bg-amber-50/70' : 'lc-eq-ok border-emerald-200 bg-emerald-50/70'"
							>
								<div class="flex flex-wrap items-center gap-2 text-emerald-900">
									<span class="font-semibold">{{ __("Montant effet") }} :</span>
									<span class="font-mono font-bold text-sm">{{ fmt3(doc.amount) }} {{ doc.currency || "TND" }}</span>
									<span v-if="maturity_days !== null" class="text-gray-400">·</span>
									<span v-if="maturity_days !== null">
										{{ __("Échéance dans") }} <strong class="font-mono">{{ maturity_days }} {{ __("jour(s)") }}</strong> ({{ doc.due_date }})
									</span>
								</div>
								<div class="flex flex-wrap items-center gap-1.5">
									<span
										class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold"
										:class="doc.acceptation_present && doc.signature_present ? 'bg-emerald-600 text-white' : 'bg-amber-600 text-white'"
									>
										{{ doc.acceptation_present && doc.signature_present ? __("Acceptation & Signature OK") : __("Acceptation à vérifier") }}
									</span>
									<span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium bg-white border border-gray-200 text-gray-700">
										{{ __("Protestable") }}: {{ doc.protestable || "Oui" }}
									</span>
								</div>
							</div>

							<!-- Identification LCN & Échéance -->
							<div class="lc-card p-3.5 space-y-2.5">
								<div class="text-xs font-semibold text-gray-900">{{ __("Identification LCN & Échéance") }}</div>
								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
									<div>
										<label class="lc-label justify-between">
											<span>{{ __("N° LCN (12 chiffres)") }}</span>
											<span
												v-if="lcn_valid !== null"
												class="font-mono text-[10px]"
												:class="lcn_valid ? 'text-emerald-700' : 'text-amber-700'"
											>
												{{ lcn_valid ? "12/12 ✓" : `${lcn_digits.length}/12` }}
											</span>
										</label>
										<input v-model="doc.lcn_number" type="text" class="lc-input font-mono font-semibold text-blue-700" :disabled="is_readonly" placeholder="011992394695" />
									</div>
									<div>
										<label class="lc-label">{{ __("Lieu de création") }}</label>
										<input v-model="doc.creation_place" type="text" class="lc-input" :disabled="is_readonly" placeholder="SOUKRA" />
									</div>
									<div>
										<label class="lc-label">{{ __("Date de création") }}</label>
										<input v-model="doc.posting_date" type="date" class="lc-input font-mono" :disabled="is_readonly" />
									</div>
									<div>
										<label class="lc-label text-amber-700 font-semibold">{{ __("Date d'échéance") }}</label>
										<input v-model="doc.due_date" type="date" class="lc-input font-mono font-semibold" :disabled="is_readonly" />
									</div>
								</div>
							</div>

							<!-- Parties & Domiciliation -->
							<div class="lc-card p-3.5 space-y-2.5">
								<div class="text-xs font-semibold text-gray-900">{{ __("Tireur (Fournisseur), Tiré & Domiciliation") }}</div>
								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
									<!-- Supplier Link Autocomplete -->
									<div class="relative">
										<label class="lc-label">{{ __("Fournisseur (Lien)") }}</label>
										<input
											v-model="doc.supplier"
											type="text"
											class="lc-input font-semibold"
											:disabled="is_readonly"
											:placeholder="__('Rechercher fournisseur…')"
											@focus="if (!is_readonly) { supplier_dropdown = true; search_suppliers(doc.supplier); }"
											@input="supplier_dropdown = true; search_suppliers(doc.supplier)"
											@blur="setTimeout(() => (supplier_dropdown = false), 180)"
										/>
										<div
											v-if="supplier_dropdown && supplier_options.length && !is_readonly"
											class="lc-dropdown absolute z-30 left-0 right-0 mt-1 rounded-lg border border-gray-200 bg-white shadow-lg max-h-52 overflow-auto"
										>
											<button
												v-for="s in supplier_options"
												:key="s.name"
												type="button"
												class="w-full text-left px-3 py-2 hover:bg-blue-50 border-b border-gray-100 last:border-0 text-xs"
												@mousedown.prevent="select_supplier(s)"
											>
												<div class="font-semibold text-gray-900">{{ s.supplier_name || s.name }}</div>
											</button>
										</div>
									</div>

									<div>
										<label class="lc-label">{{ __("Tireur / Fournisseur") }}</label>
										<input v-model="doc.drawer_name" type="text" class="lc-input font-semibold" :disabled="is_readonly" placeholder="TUNAP" />
									</div>
									<div>
										<label class="lc-label">{{ __("Payer à l'ordre de") }}</label>
										<input v-model="doc.order_of" type="text" class="lc-input" :disabled="is_readonly" />
									</div>
									<div>
										<label class="lc-label">{{ __("Protestable") }}</label>
										<select v-model="doc.protestable" class="lc-input" :disabled="is_readonly">
											<option value="Oui">{{ __("Oui (قابل للاحتجاج)") }}</option>
											<option value="Non">{{ __("Non") }}</option>
										</select>
									</div>

									<div class="sm:col-span-2">
										<label class="lc-label">{{ __("Tiré (Entreprise)") }}</label>
										<input v-model="doc.drawee_name" type="text" class="lc-input font-medium" :disabled="is_readonly" />
									</div>

									<!-- Banque Link Autocomplete -->
									<div class="relative sm:col-span-2">
										<label class="lc-label">{{ __("Banque domiciliée (Lien)") }}</label>
										<input
											v-model="doc.bank_account"
											type="text"
											class="lc-input"
											:disabled="is_readonly"
											:placeholder="__('BTK, ATB, BIAT…')"
											@focus="if (!is_readonly) { bank_dropdown = true; search_banks(doc.bank_account); }"
											@input="bank_dropdown = true; search_banks(doc.bank_account)"
											@blur="setTimeout(() => (bank_dropdown = false), 180)"
										/>
										<div
											v-if="bank_dropdown && bank_options.length && !is_readonly"
											class="lc-dropdown absolute z-30 left-0 right-0 mt-1 rounded-lg border border-gray-200 bg-white shadow-lg max-h-52 overflow-auto"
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

									<div class="sm:col-span-2">
										<label class="lc-label justify-between">
											<span>{{ __("RIB / RIP du Tiré (20 chiffres)") }}</span>
											<span
												v-if="rib_info.message"
												class="font-mono text-[10px]"
												:class="rib_info.valid ? 'text-emerald-700' : 'text-amber-700'"
											>
												{{ rib_info.message }}
											</span>
										</label>
										<input v-model="doc.rib" type="text" class="lc-input font-mono font-semibold" :disabled="is_readonly" placeholder="20 032 3222101076386 90" />
									</div>
									<div class="sm:col-span-2">
										<label class="lc-label">{{ __("Domiciliation bancaire") }}</label>
										<input v-model="doc.domiciliation" type="text" class="lc-input" :disabled="is_readonly" placeholder="BTK EL MOUROUJ 1 ..." />
									</div>
								</div>
							</div>

							<!-- Montant & Rattachement Payable -->
							<div class="lc-card p-3.5 space-y-2.5">
								<div class="text-xs font-semibold text-gray-900">{{ __("Montant & Rattachement Payable") }}</div>
								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
									<div>
										<label class="lc-label">{{ __("Montant (TND)") }}</label>
										<input v-model.number="doc.amount" type="number" step="0.001" class="lc-input font-mono font-bold text-right" :disabled="is_readonly" />
									</div>

									<!-- Facture Achat autocomplete -->
									<div class="relative">
										<label class="lc-label">{{ __("Facture Achat liée") }}</label>
										<input
											v-model="doc.linked_facture_achat"
											type="text"
											class="lc-input font-mono"
											:disabled="is_readonly"
											placeholder="AC-2026-…"
											@focus="if (!is_readonly) { fa_dropdown = true; search_factures(doc.linked_facture_achat); }"
											@input="fa_dropdown = true; search_factures(doc.linked_facture_achat)"
											@blur="setTimeout(() => (fa_dropdown = false), 180)"
										/>
										<div
											v-if="fa_dropdown && fa_options.length && !is_readonly"
											class="lc-dropdown absolute z-30 left-0 right-0 mt-1 rounded-lg border border-gray-200 bg-white shadow-lg max-h-52 overflow-auto"
										>
											<button
												v-for="fa in fa_options"
												:key="fa.name"
												type="button"
												class="w-full text-left px-3 py-2 hover:bg-blue-50 border-b border-gray-100 last:border-0 text-xs"
												@mousedown.prevent="select_facture(fa)"
											>
												<div class="font-mono font-semibold text-blue-700">{{ fa.name }} · {{ fa.reference_number || "—" }}</div>
												<div class="text-[10.5px] text-gray-500">{{ fa.supplier || "—" }} · {{ fmt3(fa.total_ttc) }} TND</div>
											</button>
										</div>
									</div>

									<div class="sm:col-span-2">
										<label class="lc-label">{{ __("Montant en lettres (OCR)") }}</label>
										<input v-model="doc.amount_in_words" type="text" class="lc-input italic text-[11.5px]" :disabled="is_readonly" />
									</div>

									<div class="sm:col-span-2">
										<label class="lc-label">{{ __("Tampon / Cachet") }}</label>
										<input v-model="doc.stamp_label" type="text" class="lc-input" :disabled="is_readonly" />
									</div>
									<div class="sm:col-span-2">
										<label class="lc-label">{{ __("Aval") }}</label>
										<input v-model="doc.aval" type="text" class="lc-input" :disabled="is_readonly" :placeholder="__('Non renseigné')" />
									</div>
								</div>

								<div class="flex flex-wrap items-center gap-4 pt-1 text-xs text-gray-700">
									<label class="inline-flex items-center gap-2 cursor-pointer">
										<input
											type="checkbox"
											:checked="Boolean(doc.acceptation_present)"
											:disabled="is_readonly"
											@change="doc.acceptation_present = $event.target.checked ? 1 : 0"
										/>
										<span>{{ __("Acceptation présente") }}</span>
									</label>
									<label class="inline-flex items-center gap-2 cursor-pointer">
										<input
											type="checkbox"
											:checked="Boolean(doc.signature_present)"
											:disabled="is_readonly"
											@change="doc.signature_present = $event.target.checked ? 1 : 0"
										/>
										<span>{{ __("Signature tiré présente") }}</span>
									</label>
								</div>
							</div>
						</div>

						<!-- ========== TAB 2: STRUCTURE & VLM (no split/cut card) ========== -->
						<div v-show="active_tab === 'schema'" class="space-y-3">
							<div>
								<h3 class="text-sm font-semibold text-gray-900">{{ __("Règles OCR / VLM — Lettre de Change Normalisée (LCN Tunisie)") }}</h3>
								<p class="text-xs text-gray-500 mt-0.5">
									{{ __("DocType rattaché à la section Payable (effets à payer fournisseurs) aux côtés de Facture Achat, RS Achat et Releve Achat.") }}
								</p>
							</div>
							<div class="grid grid-cols-1 md:grid-cols-3 gap-3">
								<div class="lc-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">1. {{ __("Triple lecture LCN (12 chiffres)") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Le numéro à 12 chiffres apparaît en haut à droite, en ligne CMC7 et dans le code-barres. Cette clé permet d'appairer la ligne Paiement effet du Releve Bancaire à l'échéance.") }}
									</p>
								</div>
								<div class="lc-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">2. {{ __("Double validation Montant & Lettres") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Les deux cases chiffrées sont croisées avec la ligne Montant en lettres. Toute divergence bloque la validation comptable vers 403000.") }}
									</p>
								</div>
								<div class="lc-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">3. {{ __("Alerte Échéance & Trésorerie") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("À la validation, la traite alimente l'échéancier fournisseur et prévient le comptable avant le débit automatique sur le compte domicilié.") }}
									</p>
								</div>
							</div>
						</div>

						<!-- ========== TAB 3: JSON & PROMPT ========== -->
						<div v-show="active_tab === 'json'" class="grid grid-cols-1 xl:grid-cols-2 gap-3">
							<div class="lc-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("JSON live (Lettre de Change)") }}</span>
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
											@click="download_json_file(`lettre_de_change_${doc.lcn_number || doc.name || 'brouillon'}.json`, json_text)"
										>
											{{ __("Télécharger") }}
										</button>
									</div>
								</div>
								<pre class="p-3 text-[11px] font-mono overflow-auto m-0 leading-relaxed max-h-[480px] bg-slate-950 text-emerald-300">{{ json_text }}</pre>
							</div>
							<div class="lc-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("Prompt système VLM (LCN Tunisie)") }}</span>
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

						<!-- ========== TAB 4: ÉCRITURE 403* & LIEN 532* ========== -->
						<div v-show="active_tab === 'compta'" class="space-y-3">
							<div>
								<h3 class="text-sm font-semibold text-gray-900">{{ __("Cycle comptable Effet à Payer (PCG Tunisie)") }}</h3>
								<p class="text-xs text-gray-500 mt-0.5">
									{{ __("Passage de la dette fournisseur (401000) en effet à payer (403000), puis règlement banque à l'échéance.") }}
								</p>
							</div>

							<div class="lc-card overflow-hidden">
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
								journal-label="AC"
								tiers-title="Fournisseurs (401* / 403*)"
								:preview-lines="lcn_preview_lines"
								:prechecks="lcn_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '') + '-' + doc.amount"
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
			:suggested-lines="entry_drawer_name === doc.name ? lcn_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.lc-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.lc-card { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.lc-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 9px; font-size: 12px; color: #111827; }
.lc-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.lc-input:disabled { opacity: 0.72; cursor: not-allowed; }
.lc-label { display: flex; font-size: 10.5px; font-weight: 500; color: #4b5563; margin-bottom: 2px; }

/* Espresso dark mode (deep + global so PDF viewer and child panels inherit) */
.lc-island.is-dark, :global([data-theme="dark"] .lc-island) { background: #171717 !important; color: #f8f8f8 !important; color-scheme: dark; }
.lc-island.is-dark :deep(.lc-card), :global([data-theme="dark"] .lc-island .lc-card) { background: #1f1f1f !important; border-color: #343434 !important; }
.lc-island.is-dark :deep(.lc-eq-ok), :global([data-theme="dark"] .lc-island .lc-eq-ok) { background: rgba(5, 150, 105, 0.12) !important; border-color: rgba(16, 185, 129, 0.35) !important; }
.lc-island.is-dark :deep(.lc-eq-warn), :global([data-theme="dark"] .lc-island .lc-eq-warn) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; }
.lc-island.is-dark :deep(.bg-white), :global([data-theme="dark"] .lc-island .bg-white) { background-color: #1f1f1f !important; }
.lc-island.is-dark :deep(.bg-white\/80), :global([data-theme="dark"] .lc-island .bg-white\/80) { background-color: rgba(31, 31, 31, 0.92) !important; }
.lc-island.is-dark :deep(.bg-gray-50), .lc-island.is-dark :deep(.bg-gray-50\/70), .lc-island.is-dark :deep(.bg-gray-50\/50),
.lc-island.is-dark :deep(.bg-\[\#f8f9fb\]), .lc-island.is-dark :deep(.bg-\[\#f4f5f7\]), .lc-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .lc-island .bg-gray-50), :global([data-theme="dark"] .lc-island .bg-gray-50\/70), :global([data-theme="dark"] .lc-island .bg-gray-50\/50),
:global([data-theme="dark"] .lc-island .bg-\[\#f8f9fb\]), :global([data-theme="dark"] .lc-island .bg-\[\#f4f5f7\]), :global([data-theme="dark"] .lc-island .bg-\[\#f5f6f8\]) { background-color: #1a1a1a !important; }
.lc-island.is-dark :deep(.bg-\[\#e9edf2\]), .lc-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .lc-island .bg-\[\#e9edf2\]), :global([data-theme="dark"] .lc-island .bg-gray-100) { background-color: #242424 !important; }
.lc-island.is-dark :deep(.bg-gray-200), :global([data-theme="dark"] .lc-island .bg-gray-200) { background-color: #2e2e2e !important; }
.lc-island.is-dark :deep(.bg-blue-50), .lc-island.is-dark :deep(.bg-blue-50\/25), .lc-island.is-dark :deep(.bg-blue-50\/40), .lc-island.is-dark :deep(.bg-blue-100),
:global([data-theme="dark"] .lc-island .bg-blue-50), :global([data-theme="dark"] .lc-island .bg-blue-50\/25), :global([data-theme="dark"] .lc-island .bg-blue-50\/40), :global([data-theme="dark"] .lc-island .bg-blue-100) { background-color: rgba(37, 99, 235, 0.16) !important; }
.lc-island.is-dark :deep(.bg-emerald-50), .lc-island.is-dark :deep(.bg-emerald-50\/40), .lc-island.is-dark :deep(.bg-emerald-50\/70), .lc-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .lc-island .bg-emerald-50), :global([data-theme="dark"] .lc-island .bg-emerald-50\/40), :global([data-theme="dark"] .lc-island .bg-emerald-50\/70), :global([data-theme="dark"] .lc-island .bg-emerald-100) { background-color: rgba(5, 150, 105, 0.16) !important; }
.lc-island.is-dark :deep(.bg-amber-50), .lc-island.is-dark :deep(.bg-amber-50\/40), .lc-island.is-dark :deep(.bg-amber-50\/70), .lc-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .lc-island .bg-amber-50), :global([data-theme="dark"] .lc-island .bg-amber-50\/40), :global([data-theme="dark"] .lc-island .bg-amber-50\/70), :global([data-theme="dark"] .lc-island .bg-amber-100) { background-color: rgba(217, 119, 6, 0.18) !important; }
.lc-island.is-dark :deep(.bg-rose-50), .lc-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .lc-island .bg-rose-50), :global([data-theme="dark"] .lc-island .bg-red-50) { background-color: rgba(225, 29, 72, 0.16) !important; }
.lc-island.is-dark :deep(.lc-dropdown), :global([data-theme="dark"] .lc-island .lc-dropdown) { background: #262626 !important; border-color: #3f3f3f !important; }
.lc-island.is-dark :deep(.border-gray-300), .lc-island.is-dark :deep(.border-gray-200), .lc-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .lc-island .border-gray-300), :global([data-theme="dark"] .lc-island .border-gray-200), :global([data-theme="dark"] .lc-island .border-gray-100) { border-color: #383838 !important; }
.lc-island.is-dark :deep(.border-blue-200), :global([data-theme="dark"] .lc-island .border-blue-200) { border-color: rgba(59, 130, 246, 0.35) !important; }
.lc-island.is-dark :deep(.border-emerald-200), :global([data-theme="dark"] .lc-island .border-emerald-200) { border-color: rgba(16, 185, 129, 0.35) !important; }
.lc-island.is-dark :deep(.border-amber-200), :global([data-theme="dark"] .lc-island .border-amber-200) { border-color: rgba(245, 158, 11, 0.35) !important; }
.lc-island.is-dark :deep(.border-rose-200), .lc-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .lc-island .border-rose-200), :global([data-theme="dark"] .lc-island .border-red-200) { border-color: rgba(244, 63, 94, 0.35) !important; }
.lc-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.lc-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .lc-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .lc-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) { border-color: #2c2c2c !important; }
.lc-island.is-dark :deep(.text-gray-900), .lc-island.is-dark :deep(.text-gray-800), .lc-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .lc-island .text-gray-900), :global([data-theme="dark"] .lc-island .text-gray-800), :global([data-theme="dark"] .lc-island .text-gray-700) { color: #f3f3f3 !important; }
.lc-island.is-dark :deep(.text-gray-600), .lc-island.is-dark :deep(.text-gray-500), .lc-island.is-dark :deep(.text-gray-400), .lc-island.is-dark :deep(.lc-label),
:global([data-theme="dark"] .lc-island .text-gray-600), :global([data-theme="dark"] .lc-island .text-gray-500), :global([data-theme="dark"] .lc-island .text-gray-400), :global([data-theme="dark"] .lc-island .lc-label) { color: #a3a3a3 !important; }
.lc-island.is-dark :deep(.text-amber-800), .lc-island.is-dark :deep(.text-amber-900), .lc-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .lc-island .text-amber-800), :global([data-theme="dark"] .lc-island .text-amber-900), :global([data-theme="dark"] .lc-island .text-amber-700) { color: #fcd34d !important; }
.lc-island.is-dark :deep(.text-emerald-700), .lc-island.is-dark :deep(.text-emerald-800), .lc-island.is-dark :deep(.text-emerald-900), .lc-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .lc-island .text-emerald-700), :global([data-theme="dark"] .lc-island .text-emerald-800), :global([data-theme="dark"] .lc-island .text-emerald-900), :global([data-theme="dark"] .lc-island .text-emerald-600) { color: #6ee7b7 !important; }
.lc-island.is-dark :deep(.text-blue-900), .lc-island.is-dark :deep(.text-blue-800), .lc-island.is-dark :deep(.text-blue-700), .lc-island.is-dark :deep(.text-blue-600),
:global([data-theme="dark"] .lc-island .text-blue-900), :global([data-theme="dark"] .lc-island .text-blue-800), :global([data-theme="dark"] .lc-island .text-blue-700), :global([data-theme="dark"] .lc-island .text-blue-600) { color: #93c5fd !important; }
.lc-island.is-dark :deep(.text-rose-700), .lc-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .lc-island .text-rose-700), :global([data-theme="dark"] .lc-island .text-red-700) { color: #fda4af !important; }
.lc-island.is-dark :deep(input), .lc-island.is-dark :deep(select), .lc-island.is-dark :deep(textarea),
:global([data-theme="dark"] .lc-island input), :global([data-theme="dark"] .lc-island select), :global([data-theme="dark"] .lc-island textarea) { background-color: #242424 !important; border-color: #3e3e3e !important; color: #f8f8f8 !important; color-scheme: dark; }
.lc-island.is-dark :deep(tr:hover), :global([data-theme="dark"] .lc-island tr:hover) { background-color: #262626 !important; }
.lc-island.is-dark :deep(.hover\:bg-gray-50:hover), .lc-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .lc-island .hover\:bg-gray-50:hover), :global([data-theme="dark"] .lc-island .hover\:bg-gray-100:hover) { background-color: #292929 !important; }
</style>

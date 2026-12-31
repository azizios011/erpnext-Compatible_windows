<!-- Versement Espece — Frappe UI split-view OCR/VLM Studio island page for Tunisian
     bank cash deposit slips (Journal BQ), backed by Versement Espece + FacturePdfViewer
     + EcritureLettragePanel. Native Frappe Desk header only, Espresso dark mode,
     TT idempotency key, LBA/FT origin & ID capture, Brut - Comm - TVA = Net check,
     and 531* -> 532* (or 580000 transit) accounting preview. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "Versement Espece";
const TITLE = "Versement Espece";
const PAGE_SIZE = 50;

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
const active_tab = ref("fiche");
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
	let total_net = 0;
	let matched_count = 0;
	let total_diff = 0;
	for (const r of rows.value) {
		total_net += flt(r.net_amount) || flt(r.gross_amount);
		if (r.entry_status === "Comptabilisee" || r.status === "Processed") matched_count++;
		total_diff += Math.abs(flt(r.diff_amount));
	}
	return {
		total_net: round3(total_net),
		matched_count,
		total_diff: round3(total_diff),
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
					["branch", "like", `%${q}%`],
					["origin_of_funds", "like", `%${q}%`],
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
					"caisse",
					"account_number",
					"currency",
					"posting_date",
					"operation_time",
					"origin_of_funds",
					"file_name",
					"gross_amount",
					"commission_amount",
					"tva_amount",
					"net_amount",
					"diff_amount",
					"control_status",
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
		caisse: "",
		account_number: "",
		currency: "TND",
		stamp_label: "",
		signature_present: 0,
		account_holder: ctx.entreprise_label || "",
		depositor_name: "",
		id_document: "",
		origin_of_funds: "",
		relation_nature: "",
		posting_date: today,
		operation_time: "",
		transfer_date: "",
		reference_number: "",
		file_name: "",
		attachment: "",
		gross_amount: 0,
		commission_amount: 0,
		tva_amount: 0,
		net_amount: 0,
		diff_amount: 0,
		control_status: "Non vérifié",
		amount_in_words: "",
		use_transit_account: 0,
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
			fields: ["name", "bank_name", "agency", "account", "currency", "rib"],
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
	if (!doc.account_number && b.rib) doc.account_number = b.rib;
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

// ── Math Check (Brut - Commission - TVA == Net) ──────────────────────────────
const math_check = computed(() => {
	const brut = round3(doc.gross_amount);
	const comm = round3(doc.commission_amount);
	const tva = round3(doc.tva_amount);
	const net = round3(doc.net_amount);
	const has_figures = Boolean(brut || comm || tva || net);
	const expected = round3(brut - comm - tva);
	const diff = has_figures ? round3(net - expected) : 0;
	const status = !has_figures ? "Non vérifié" : Math.abs(diff) <= 0.001 ? "Vérifié" : "Écart";
	return { brut, comm, tva, net, expected, diff, has_figures, status };
});

function compute_net_from_gross() {
	doc.net_amount = round3(flt(doc.gross_amount) - flt(doc.commission_amount) - flt(doc.tva_amount));
	toast(__("Montant Net recalculé ({0} TND).", [fmt3(doc.net_amount)]), "blue");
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
		label: doc.attachment ? __("Fichier prêt pour OCR") : __("Aucun reçu chargé"),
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
		toast(__("Reçu de versement joint avec succès."), "green");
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
const prompt_text = `Tu es un extracteur OCR/VLM pour reçus bancaires tunisiens de Versement espèces (ATB - عملية إيداع نقدي).

1. Privilégier le bloc imprimé supérieur (plus fiable) et croiser avec le bloc manuscrit inférieur.
2. Extraire : reference_tt (commence par TT), banque, agence, numero_caisse, date_operation (YYYY-MM-DD HH:MM), numero_compte, titulaire, verse_par, numero_piece_identite, origine_des_fonds, nature_relation.
3. Extraire montant_brut_tnd, commission_tnd (0 si vide), tva_tnd (0 si vide), montant_net_tnd (float, 3 décimales exactes), devise, montant_en_lettres.
4. Vérifier : montant_brut_tnd - commission_tnd - tva_tnd == montant_net_tnd.
5. Détecter signature_presente (bool) et cachet_banque (texte du tampon).`;

const json_text = computed(() =>
	JSON.stringify(
		{
			doctype: DOCTYPE,
			name: doc.name || null,
			bank_account: doc.bank_account || null,
			reference_tt: doc.reference_number || null,
			banque: doc.bank_name || null,
			agence: doc.branch || null,
			numero_caisse: doc.caisse || null,
			date_operation: [doc.posting_date, doc.operation_time].filter(Boolean).join(" ") || null,
			numero_compte: doc.account_number || null,
			titulaire: doc.account_holder || null,
			verse_par: doc.depositor_name || null,
			numero_piece_identite: doc.id_document || null,
			origine_des_fonds: doc.origin_of_funds || null,
			nature_relation: doc.relation_nature || null,
			devise: doc.currency || "TND",
			montant_brut_tnd: math_check.value.brut,
			commission_tnd: math_check.value.comm,
			tva_tnd: math_check.value.tva,
			montant_net_tnd: math_check.value.net,
			ecart_tnd: math_check.value.diff,
			montant_en_lettres: doc.amount_in_words || null,
			signature_presente: Boolean(doc.signature_present),
			cachet_banque: doc.stamp_label || null,
		},
		null,
		2
	)
);

// ── Accounting Preview (531000 -> 532100 or via 580000) ──────────────────────
const bank_acct_label = computed(
	() => selected_banque_meta.value?.account || `532100 · ${doc.bank_name || doc.bank_account || "Banque"}`
);

const compta_rows = computed(() => {
	const { brut, comm, tva, net } = math_check.value;
	const ref = doc.reference_number || doc.name || "—";
	const out = [];
	if (doc.use_transit_account) {
		out.push({ account: "580000 · Virements internes", libelle: `Sortie caisse vers ${doc.bank_name || "banque"} · ${ref}`, debit: brut, credit: 0 });
		out.push({ account: "531000 · Caisse principale", libelle: `Versement espèces · ${ref}`, debit: 0, credit: brut });
		out.push({ account: bank_acct_label.value, libelle: `Crédit compte ${doc.account_number || ""} · ${ref}`.trim(), debit: net, credit: 0, tone: "accent" });
		if (comm > 0) out.push({ account: "627100 · Frais bancaires", libelle: `Commission versement · ${ref}`, debit: comm, credit: 0 });
		if (tva > 0) out.push({ account: "436660 · TVA déductible 19%", libelle: `TVA sur commission · ${ref}`, debit: tva, credit: 0 });
		out.push({ account: "580000 · Virements internes", libelle: `Solde transit · ${ref}`, debit: 0, credit: brut });
	} else {
		out.push({ account: bank_acct_label.value, libelle: `Versement espèces ${doc.branch || ""} · ${ref}`.trim(), debit: net, credit: 0, tone: "accent" });
		if (comm > 0) out.push({ account: "627100 · Frais bancaires", libelle: `Commission versement · ${ref}`, debit: comm, credit: 0 });
		if (tva > 0) out.push({ account: "436660 · TVA déductible 19%", libelle: `TVA sur commission · ${ref}`, debit: tva, credit: 0 });
		out.push({ account: "531000 · Caisse principale", libelle: `Sortie espèces · ${ref}`, debit: 0, credit: brut });
	}
	return out;
});

const ve_prechecks = computed(() => [
	{
		label: __("Contrôle Brut − Commission − TVA = Net"),
		value: math_check.value.status === "Vérifié" ? "0,000 TND ✓" : `${fmt3(Math.abs(math_check.value.diff))} TND`,
		tone: math_check.value.status === "Vérifié" ? "ok" : math_check.value.status === "Écart" ? "warn" : "ok",
	},
	{
		label: __("Clé d'idempotence TT (lien Relevé Bancaire)"),
		value: doc.reference_number || __("Non renseignée"),
		tone: doc.reference_number ? "ok" : "warn",
	},
	{
		label: __("Traçabilité LBA/FT (Origine & ID)"),
		value: doc.origin_of_funds && doc.id_document ? __("Complète") : __("À compléter"),
		tone: doc.origin_of_funds && doc.id_document ? "ok" : "warn",
	},
]);

// ── CRUD ─────────────────────────────────────────────────────────────────────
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
		caisse: d.caisse || "",
		account_number: d.account_number || "",
		currency: d.currency || "TND",
		stamp_label: d.stamp_label || "",
		signature_present: d.signature_present ? 1 : 0,
		account_holder: d.account_holder || base.account_holder,
		depositor_name: d.depositor_name || "",
		id_document: d.id_document || "",
		origin_of_funds: d.origin_of_funds || "",
		relation_nature: d.relation_nature || "",
		posting_date: d.posting_date || base.posting_date,
		operation_time: d.operation_time || "",
		transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "",
		file_name: d.file_name || "",
		attachment: d.attachment || "",
		gross_amount: flt(d.gross_amount),
		commission_amount: flt(d.commission_amount),
		tva_amount: flt(d.tva_amount),
		net_amount: flt(d.net_amount),
		diff_amount: flt(d.diff_amount),
		control_status: d.control_status || "Non vérifié",
		amount_in_words: d.amount_in_words || "",
		use_transit_account: d.use_transit_account ? 1 : 0,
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
	if (!doc.bank_account?.trim()) {
		toast(__("Sélectionnez une banque."), "orange");
		active_tab.value = "fiche";
		return;
	}
	saving.value = true;
	try {
		const ctx = context_obj() || {};
		const payload = {
			doctype: DOCTYPE,
			entreprise: doc.entreprise || ctx.entreprise,
			exercice: doc.exercice || ctx.exercice,
			bank_account: doc.bank_account,
			bank_name: doc.bank_name,
			branch: doc.branch,
			caisse: doc.caisse,
			account_number: doc.account_number,
			currency: doc.currency || "TND",
			stamp_label: doc.stamp_label,
			signature_present: doc.signature_present ? 1 : 0,
			account_holder: doc.account_holder,
			depositor_name: doc.depositor_name,
			id_document: doc.id_document,
			origin_of_funds: doc.origin_of_funds,
			relation_nature: doc.relation_nature,
			posting_date: doc.posting_date,
			operation_time: doc.operation_time,
			reference_number: doc.reference_number,
			attachment: doc.attachment,
			gross_amount: round3(doc.gross_amount),
			commission_amount: round3(doc.commission_amount),
			tva_amount: round3(doc.tva_amount),
			net_amount: round3(doc.net_amount),
			amount_in_words: doc.amount_in_words,
			use_transit_account: doc.use_transit_account ? 1 : 0,
			status: doc.status,
			description: doc.description,
			ocr_boxes_json: doc.ocr_boxes_json,
			ocr_raw_json: doc.ocr_raw_json,
		};

		const saved = doc.name
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		toast(__("Versement Espece enregistré."), "green");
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
	const m = math_check.value;
	if (!m.has_figures) {
		toast(__("Renseignez les montants Brut, Commission, TVA et Net pour vérifier."), "orange");
		return;
	}
	toast(
		__("Brut − Comm − TVA = {0} TND (Net: {1} · Écart: {2})", [
			fmt3(m.expected),
			fmt3(m.net),
			fmt3(Math.abs(m.diff)),
		]),
		m.status === "Vérifié" ? "green" : "orange"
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
	if (window.frappe?.get_route?.()?.[0] !== "versement-espece-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;
	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouveau Versement Espèce"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => {
		show_viewer.value = !show_viewer.value;
		nextTick(sync_desk_buttons);
	});
	p.add_inner_button(__("Verify Math"), () => verify_math());
	p.add_inner_button(__("Export JSON"), () => {
		download_json_file(`versement_espece_${doc.reference_number || doc.name || "brouillon"}.json`, json_text.value);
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
	window.$(document).on("axeane-context-changed.ve-island", () => {
		update_title();
		load_list();
	});
	window.$(document).on("page-change.ve-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.ve-island");
	window.$(document).off("page-change.ve-island");
});
</script>

<template>
	<div class="ve-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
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
					<div class="ve-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Versements espèces") }}</div>
						<div class="font-mono text-xl font-bold text-gray-900 mt-1">{{ total_count }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ context_headline }}</div>
					</div>
					<div class="ve-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Total déposé") }}</div>
						<div class="font-mono text-xl font-bold text-emerald-700 mt-1">{{ fmt3(list_kpis.total_net) }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("TND cumulé · Page affichée") }}</div>
					</div>
					<div class="ve-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Rapprochés relevé") }}</div>
						<div class="font-mono text-xl font-bold text-blue-700 mt-1">{{ list_kpis.matched_count }} / {{ rows.length }}</div>
						<div class="text-[11px] text-gray-500 mt-0.5">{{ __("Via clé d'idempotence TT") }}</div>
					</div>
					<div class="ve-card p-3.5">
						<div class="text-[11px] font-semibold uppercase tracking-wide text-gray-500">{{ __("Écart de contrôle") }}</div>
						<div
							class="font-mono text-xl font-bold mt-1"
							:class="list_kpis.total_diff <= 0.001 ? 'text-emerald-700' : 'text-amber-700'"
						>
							{{ fmt3(list_kpis.total_diff) }} TND
						</div>
						<div class="text-[11px] text-gray-500 mt-0.5">
							{{ list_kpis.total_diff <= 0.001 ? __("Tous reçus équilibrés") : __("Écart détecté à vérifier") }}
						</div>
					</div>
				</div>

				<div class="ve-card overflow-hidden">
					<div class="px-4 py-2.5 border-b border-gray-200 bg-gray-50/70 flex items-center gap-2 flex-wrap text-xs">
						<span class="font-semibold text-gray-800 mr-1">{{ __("Reçus de versement espèces") }}</span>
						<input
							v-model="list_search"
							type="text"
							class="ve-input !w-64 !py-1.5"
							:placeholder="__('Rechercher réf. TT, banque, agence…')"
							@keyup.enter="page = 1; load_list()"
						/>
						<select v-model="list_status" class="ve-input !w-36 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Statut : Tous") }}</option>
							<option value="Pending">Pending</option>
							<option value="Processed">Processed</option>
							<option value="Rejected">Rejected</option>
						</select>
						<select v-model="list_control" class="ve-input !w-40 !py-1.5" @change="page = 1; load_list()">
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
							+ {{ __("Scanner un reçu") }}
						</button>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
									<th class="px-3.5 py-2.5">{{ __("Réf. TT") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Banque / Agence") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Date opération") }}</th>
									<th class="px-3.5 py-2.5">{{ __("Origine") }}</th>
									<th class="px-3.5 py-2.5 text-right">{{ __("Montant Net (TND)") }}</th>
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
										<div class="font-medium text-gray-600">{{ __("Aucun Versement Espece pour ce contexte.") }}</div>
										<button
											type="button"
											class="mt-3 px-3 py-1.5 rounded-lg bg-[#1d4ed8] hover:bg-blue-800 text-white text-xs font-semibold"
											@click="open_new()"
										>
											+ {{ __("Créer votre premier Versement Espece") }}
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
											{{ r.caisse ? `Caisse ${r.caisse} · ` : "" }}{{ r.account_number || r.file_name || "—" }}
										</div>
									</td>
									<td class="px-3.5 py-2.5 font-mono text-gray-700">
										{{ r.posting_date || "—" }} {{ r.operation_time || "" }}
									</td>
									<td class="px-3.5 py-2.5 text-gray-700">{{ r.origin_of_funds || "—" }}</td>
									<td class="px-3.5 py-2.5 text-right font-mono font-semibold text-emerald-700">
										{{ fmt3(flt(r.net_amount) || flt(r.gross_amount)) }}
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
															? 'bg-blue-50 text-blue-700 border-blue-200'
															: 'bg-gray-100 text-gray-700 border-gray-200'
											"
										>
											{{
												r.control_status === "Vérifié"
													? `Vérifié · ${fmt3(0)}`
													: r.control_status === "Écart"
														? `Écart · ${fmt3(Math.abs(flt(r.diff_amount)))}`
														: r.entry_status === "Comptabilisee"
															? __("Rapproché relevé")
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

				<!-- RIGHT: OCR/VLM CASH DEPOSIT STUDIO -->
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
								{{ __("Fiche extraite") }}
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
								{{ __("Écriture 531* → 532*") }}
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
						<!-- ========== TAB 1: FICHE EXTRAITE ========== -->
						<div v-show="active_tab === 'fiche'" class="space-y-3">
							<!-- Math Banner -->
							<div
								class="rounded-xl border p-2.5 flex flex-wrap items-center justify-between gap-2 text-xs"
								:class="
									math_check.status === 'Vérifié'
										? 've-eq-ok border-emerald-200 bg-emerald-50/70'
										: math_check.status === 'Écart'
											? 've-eq-warn border-amber-200 bg-amber-50/70'
											: 've-card'
								"
							>
								<div v-if="math_check.status === 'Vérifié'" class="text-emerald-900 font-medium">
									{{ __("Contrôle validé") }} :
									<span class="font-mono font-bold">{{ fmt3(math_check.brut) }}</span> −
									<span class="font-mono">{{ fmt3(math_check.comm) }}</span> −
									<span class="font-mono">{{ fmt3(math_check.tva) }}</span> =
									<span class="font-mono font-bold">{{ fmt3(math_check.net) }} {{ doc.currency || "TND" }}</span>
								</div>
								<div v-else-if="math_check.status === 'Écart'" class="text-amber-900 font-medium">
									{{ __("Attention : Brut − Comm − TVA") }} (<span class="font-mono font-bold">{{ fmt3(math_check.expected) }}</span>) ≠
									{{ __("Montant Net") }} (<span class="font-mono font-bold">{{ fmt3(math_check.net) }}</span>)
								</div>
								<div v-else class="text-gray-600">
									{{ __("Saisissez les montants Brut, Commission, TVA et Net pour activer le contrôle automatique.") }}
								</div>

								<div class="flex items-center gap-1.5">
									<button
										v-if="!is_readonly && math_check.status === 'Écart'"
										type="button"
										class="px-2 py-0.5 rounded-lg border border-gray-200 bg-white hover:bg-gray-50 text-[11px] font-medium text-gray-700"
										@click="compute_net_from_gross"
									>
										{{ __("Recalculer Net") }}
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

							<!-- Section: Opération & Agence -->
							<div class="ve-card p-3.5 space-y-2.5">
								<div class="flex flex-wrap items-center justify-between gap-2">
									<span class="text-xs font-semibold text-gray-900">{{ __("Opération & Agence bancaire") }}</span>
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
											{{ __("Signature") }}: {{ doc.signature_present ? "OK" : __("À vérifier") }}
										</span>
									</div>
								</div>

								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
									<div>
										<label class="ve-label">{{ __("Réf. Transaction (TT)") }}</label>
										<input v-model="doc.reference_number" type="text" class="ve-input font-mono font-semibold text-blue-700" :disabled="is_readonly" placeholder="TT26303R0F54" />
									</div>

									<!-- Banque Link Autocomplete -->
									<div class="relative">
										<label class="ve-label">{{ __("Banque (Lien)") }} <span class="text-rose-500 ml-0.5">*</span></label>
										<input
											v-model="doc.bank_account"
											type="text"
											class="ve-input font-semibold"
											:disabled="is_readonly"
											:placeholder="__('ATB, BIAT, BTK…')"
											@focus="if (!is_readonly) { bank_dropdown = true; search_banks(doc.bank_account); }"
											@input="bank_dropdown = true; search_banks(doc.bank_account)"
											@blur="setTimeout(() => (bank_dropdown = false), 180)"
										/>
										<div
											v-if="bank_dropdown && bank_options.length && !is_readonly"
											class="ve-dropdown absolute z-30 left-0 right-0 mt-1 rounded-lg border border-gray-200 bg-white shadow-lg max-h-52 overflow-auto"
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
										<label class="ve-label">{{ __("Agence") }}</label>
										<input v-model="doc.branch" type="text" class="ve-input" :disabled="is_readonly" placeholder="Soukra" />
									</div>
									<div>
										<label class="ve-label">{{ __("N° Caisse") }}</label>
										<input v-model="doc.caisse" type="text" class="ve-input font-mono" :disabled="is_readonly" placeholder="1162" />
									</div>

									<div class="sm:col-span-2">
										<label class="ve-label">{{ __("N° Compte crédité") }}</label>
										<input v-model="doc.account_number" type="text" class="ve-input font-mono font-semibold" :disabled="is_readonly" placeholder="116 1100 0062 55" />
									</div>
									<div>
										<label class="ve-label">{{ __("Date & Heure") }}</label>
										<div class="flex gap-1.5">
											<input v-model="doc.posting_date" type="date" class="ve-input font-mono" :disabled="is_readonly" />
											<input v-model="doc.operation_time" type="text" class="ve-input !w-20 font-mono text-center" :disabled="is_readonly" placeholder="13:42" />
										</div>
									</div>
									<div>
										<label class="ve-label">{{ __("Devise") }}</label>
										<input v-model="doc.currency" type="text" class="ve-input font-mono" :disabled="is_readonly" />
									</div>
								</div>
							</div>

							<!-- Section: Titulaire, Partie versante & LBA/FT -->
							<div class="ve-card p-3.5 space-y-2.5">
								<div class="text-xs font-semibold text-gray-900">{{ __("Titulaire, Partie versante & Origine des fonds") }}</div>
								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
									<div class="sm:col-span-2">
										<label class="ve-label">{{ __("Titulaire du compte") }}</label>
										<input v-model="doc.account_holder" type="text" class="ve-input font-medium" :disabled="is_readonly" />
									</div>
									<div>
										<label class="ve-label">{{ __("Versé par") }}</label>
										<input v-model="doc.depositor_name" type="text" class="ve-input" :disabled="is_readonly" />
									</div>
									<div>
										<label class="ve-label">{{ __("N° pièce d'identité / MF") }}</label>
										<input v-model="doc.id_document" type="text" class="ve-input font-mono" :disabled="is_readonly" placeholder="1049028GBM000" />
									</div>
									<div class="sm:col-span-2">
										<label class="ve-label">{{ __("Origine des fonds (LBA/FT)") }}</label>
										<input v-model="doc.origin_of_funds" type="text" class="ve-input" :disabled="is_readonly" placeholder="Recette (Recettes)" />
									</div>
									<div>
										<label class="ve-label">{{ __("Nature de la relation") }}</label>
										<input v-model="doc.relation_nature" type="text" class="ve-input" :disabled="is_readonly" />
									</div>
									<div>
										<label class="ve-label">{{ __("Cachet banque / Visa") }}</label>
										<input v-model="doc.stamp_label" type="text" class="ve-input" :disabled="is_readonly" placeholder="ATB 7635" />
									</div>
								</div>
								<label class="inline-flex items-center gap-2 text-xs font-medium text-gray-700 cursor-pointer pt-1">
									<input
										type="checkbox"
										:checked="Boolean(doc.signature_present)"
										:disabled="is_readonly"
										@change="doc.signature_present = $event.target.checked ? 1 : 0"
									/>
									<span>{{ __("Signature versante présente sur le reçu") }}</span>
								</label>
							</div>

							<!-- Section: Montants -->
							<div class="ve-card p-3.5 space-y-2.5">
								<div class="text-xs font-semibold text-gray-900">{{ __("Montants & Contrôle imprimé / manuscrit") }}</div>
								<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 text-xs">
									<div>
										<label class="ve-label">{{ __("Montant brut (TND)") }}</label>
										<input v-model.number="doc.gross_amount" type="number" step="0.001" class="ve-input font-mono font-bold text-right" :disabled="is_readonly" />
									</div>
									<div>
										<label class="ve-label">{{ __("Commission (TND)") }}</label>
										<input v-model.number="doc.commission_amount" type="number" step="0.001" class="ve-input font-mono text-right" :disabled="is_readonly" />
									</div>
									<div>
										<label class="ve-label">{{ __("TVA (TND)") }}</label>
										<input v-model.number="doc.tva_amount" type="number" step="0.001" class="ve-input font-mono text-right" :disabled="is_readonly" />
									</div>
									<div>
										<label class="ve-label text-emerald-700 font-semibold">{{ __("Montant Net (TND)") }}</label>
										<input v-model.number="doc.net_amount" type="number" step="0.001" class="ve-input font-mono font-bold text-right text-emerald-700" :disabled="is_readonly" />
									</div>
									<div class="sm:col-span-2 xl:col-span-4">
										<label class="ve-label">{{ __("Montant en lettres (concordance imprimé & manuscrit)") }}</label>
										<input v-model="doc.amount_in_words" type="text" class="ve-input italic" :disabled="is_readonly" placeholder="Mille cinq cents dinars" />
									</div>
								</div>
							</div>
						</div>

						<!-- ========== TAB 2: STRUCTURE & VLM ========== -->
						<div v-show="active_tab === 'schema'" class="space-y-3">
							<div>
								<h3 class="text-sm font-semibold text-gray-900">{{ __("Architecture OCR / VLM — Versement Espece (ATB)") }}</h3>
								<p class="text-xs text-gray-500 mt-0.5">
									{{ __("Extraction double couche (reçu thermico-imprimé en haut + bordereau manuscrit en bas).") }}
								</p>
							</div>
							<div class="grid grid-cols-1 md:grid-cols-2 gap-3">
								<div class="ve-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">1. {{ __("Clé d'idempotence TT (lien Relevé Bancaire)") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("La référence TT... suit le même format que les lignes Verse esp du Releve Bancaire ATB et garantit un rapprochement automatique fiable.") }}
									</p>
								</div>
								<div class="ve-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">2. {{ __("Triple contrôle de montant") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Le VLM croise le montant imprimé, le montant en lettres et le montant manuscrit, puis vérifie Brut − Commission − TVA == Montant Net.") }}
									</p>
								</div>
								<div class="ve-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">3. {{ __("Traçabilité fiscale & LBA/FT") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Capture obligatoire de origin_of_funds, id_document (MF/CIN) et depositor_name pour la conformité des dépôts espèces tunisiens.") }}
									</p>
								</div>
								<div class="ve-card p-3.5">
									<div class="text-xs font-semibold text-gray-900">4. {{ __("Validation Visa Agence & Caisse") }}</div>
									<p class="text-xs text-gray-600 mt-2 leading-relaxed">
										{{ __("Détecte le cachet et visa banque, le numéro de caisse et la signature versante avant passage à l'écriture 531000 → 532100.") }}
									</p>
								</div>
							</div>
						</div>

						<!-- ========== TAB 3: JSON & PROMPT ========== -->
						<div v-show="active_tab === 'json'" class="grid grid-cols-1 xl:grid-cols-2 gap-3">
							<div class="ve-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("JSON live (Versement Espece)") }}</span>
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
											@click="download_json_file(`versement_espece_${doc.reference_number || doc.name || 'brouillon'}.json`, json_text)"
										>
											{{ __("Télécharger") }}
										</button>
									</div>
								</div>
								<pre class="p-3 text-[11px] font-mono overflow-auto m-0 leading-relaxed max-h-[480px] bg-slate-950 text-emerald-300">{{ json_text }}</pre>
							</div>
							<div class="ve-card overflow-hidden flex flex-col">
								<div class="px-3 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("Prompt système VLM (Versement ATB)") }}</span>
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

						<!-- ========== TAB 4: ÉCRITURE 531* → 532* ========== -->
						<div v-show="active_tab === 'compta'" class="space-y-3">
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div>
									<h3 class="text-sm font-semibold text-gray-900">{{ __("Écriture comptable générée (PCG Tunisie)") }}</h3>
									<p class="text-xs text-gray-500 mt-0.5">
										{{ __("Transfert direct Caisse (531000) → Banque (532*), ou via compte de transit 580000.") }}
									</p>
								</div>
								<div class="flex items-center gap-2">
									<label class="inline-flex items-center gap-2 text-xs text-gray-700 bg-gray-50 border border-gray-200 px-2.5 py-1.5 rounded-lg cursor-pointer">
										<input
											type="checkbox"
											:checked="Boolean(doc.use_transit_account)"
											:disabled="is_readonly"
											@change="doc.use_transit_account = $event.target.checked ? 1 : 0"
										/>
										<span>{{ __("Utiliser compte transit 580000") }}</span>
									</label>
									<button
										type="button"
										class="h-8 px-3 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-xs font-semibold text-blue-700"
										@click="go_page('rapprochement-manuel')"
									>
										{{ __("Rapprochement Manuel") }} →
									</button>
								</div>
							</div>

							<div class="ve-card overflow-hidden">
								<table class="w-full text-left border-collapse text-xs">
									<thead class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase tracking-wider text-gray-500">
										<tr>
											<th class="py-2.5 px-3">{{ __("Compte") }}</th>
											<th class="py-2.5 px-3">{{ __("Libellé") }}</th>
											<th class="py-2.5 px-3 text-right">{{ __("Débit (TND)") }}</th>
											<th class="py-2.5 px-3 text-right">{{ __("Crédit (TND)") }}</th>
										</tr>
									</thead>
									<tbody class="divide-y divide-gray-100">
										<tr v-for="(r, i) in compta_rows" :key="i">
											<td class="py-2.5 px-3 font-mono font-medium text-gray-800">{{ r.account }}</td>
											<td class="py-2.5 px-3 text-gray-600">{{ r.libelle }}</td>
											<td class="py-2.5 px-3 text-right font-mono font-semibold text-emerald-700">{{ r.debit ? fmt3(r.debit) : "—" }}</td>
											<td class="py-2.5 px-3 text-right font-mono font-semibold text-rose-700">{{ r.credit ? fmt3(r.credit) : "—" }}</td>
										</tr>
									</tbody>
								</table>
							</div>

							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="BQ"
								tiers-title="Caisse (531*) / Banque (532*)"
								:preview-lines="compta_rows"
								:prechecks="ve_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '') + '-' + math_check.net + '-' + doc.use_transit_account"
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
			:suggested-lines="entry_drawer_name === doc.name ? compta_rows : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.ve-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.ve-card { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.ve-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 9px; font-size: 12px; color: #111827; }
.ve-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.ve-input:disabled { opacity: 0.72; cursor: not-allowed; }
.ve-label { display: flex; font-size: 10.5px; font-weight: 500; color: #4b5563; margin-bottom: 2px; }

/* Espresso dark mode (deep + global so PDF viewer and child panels inherit) */
.ve-island.is-dark, :global([data-theme="dark"] .ve-island) { background: #171717 !important; color: #f8f8f8 !important; color-scheme: dark; }
.ve-island.is-dark :deep(.ve-card), :global([data-theme="dark"] .ve-island .ve-card) { background: #1f1f1f !important; border-color: #343434 !important; }
.ve-island.is-dark :deep(.ve-eq-ok), :global([data-theme="dark"] .ve-island .ve-eq-ok) { background: rgba(5, 150, 105, 0.12) !important; border-color: rgba(16, 185, 129, 0.35) !important; }
.ve-island.is-dark :deep(.ve-eq-warn), :global([data-theme="dark"] .ve-island .ve-eq-warn) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; }
.ve-island.is-dark :deep(.bg-white), :global([data-theme="dark"] .ve-island .bg-white) { background-color: #1f1f1f !important; }
.ve-island.is-dark :deep(.bg-white\/80), :global([data-theme="dark"] .ve-island .bg-white\/80) { background-color: rgba(31, 31, 31, 0.92) !important; }
.ve-island.is-dark :deep(.bg-gray-50), .ve-island.is-dark :deep(.bg-gray-50\/70), .ve-island.is-dark :deep(.bg-gray-50\/50),
.ve-island.is-dark :deep(.bg-\[\#f8f9fb\]), .ve-island.is-dark :deep(.bg-\[\#f4f5f7\]), .ve-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .ve-island .bg-gray-50), :global([data-theme="dark"] .ve-island .bg-gray-50\/70), :global([data-theme="dark"] .ve-island .bg-gray-50\/50),
:global([data-theme="dark"] .ve-island .bg-\[\#f8f9fb\]), :global([data-theme="dark"] .ve-island .bg-\[\#f4f5f7\]), :global([data-theme="dark"] .ve-island .bg-\[\#f5f6f8\]) { background-color: #1a1a1a !important; }
.ve-island.is-dark :deep(.bg-\[\#e9edf2\]), .ve-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .ve-island .bg-\[\#e9edf2\]), :global([data-theme="dark"] .ve-island .bg-gray-100) { background-color: #242424 !important; }
.ve-island.is-dark :deep(.bg-gray-200), :global([data-theme="dark"] .ve-island .bg-gray-200) { background-color: #2e2e2e !important; }
.ve-island.is-dark :deep(.bg-blue-50), .ve-island.is-dark :deep(.bg-blue-50\/25), .ve-island.is-dark :deep(.bg-blue-50\/40), .ve-island.is-dark :deep(.bg-blue-100),
:global([data-theme="dark"] .ve-island .bg-blue-50), :global([data-theme="dark"] .ve-island .bg-blue-50\/25), :global([data-theme="dark"] .ve-island .bg-blue-50\/40), :global([data-theme="dark"] .ve-island .bg-blue-100) { background-color: rgba(37, 99, 235, 0.16) !important; }
.ve-island.is-dark :deep(.bg-emerald-50), .ve-island.is-dark :deep(.bg-emerald-50\/40), .ve-island.is-dark :deep(.bg-emerald-50\/70), .ve-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .ve-island .bg-emerald-50), :global([data-theme="dark"] .ve-island .bg-emerald-50\/40), :global([data-theme="dark"] .ve-island .bg-emerald-50\/70), :global([data-theme="dark"] .ve-island .bg-emerald-100) { background-color: rgba(5, 150, 105, 0.16) !important; }
.ve-island.is-dark :deep(.bg-amber-50), .ve-island.is-dark :deep(.bg-amber-50\/40), .ve-island.is-dark :deep(.bg-amber-50\/70), .ve-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .ve-island .bg-amber-50), :global([data-theme="dark"] .ve-island .bg-amber-50\/40), :global([data-theme="dark"] .ve-island .bg-amber-50\/70), :global([data-theme="dark"] .ve-island .bg-amber-100) { background-color: rgba(217, 119, 6, 0.18) !important; }
.ve-island.is-dark :deep(.bg-rose-50), .ve-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .ve-island .bg-rose-50), :global([data-theme="dark"] .ve-island .bg-red-50) { background-color: rgba(225, 29, 72, 0.16) !important; }
.ve-island.is-dark :deep(.ve-dropdown), :global([data-theme="dark"] .ve-island .ve-dropdown) { background: #262626 !important; border-color: #3f3f3f !important; }
.ve-island.is-dark :deep(.border-gray-300), .ve-island.is-dark :deep(.border-gray-200), .ve-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .ve-island .border-gray-300), :global([data-theme="dark"] .ve-island .border-gray-200), :global([data-theme="dark"] .ve-island .border-gray-100) { border-color: #383838 !important; }
.ve-island.is-dark :deep(.border-blue-200), :global([data-theme="dark"] .ve-island .border-blue-200) { border-color: rgba(59, 130, 246, 0.35) !important; }
.ve-island.is-dark :deep(.border-emerald-200), :global([data-theme="dark"] .ve-island .border-emerald-200) { border-color: rgba(16, 185, 129, 0.35) !important; }
.ve-island.is-dark :deep(.border-amber-200), :global([data-theme="dark"] .ve-island .border-amber-200) { border-color: rgba(245, 158, 11, 0.35) !important; }
.ve-island.is-dark :deep(.border-rose-200), .ve-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .ve-island .border-rose-200), :global([data-theme="dark"] .ve-island .border-red-200) { border-color: rgba(244, 63, 94, 0.35) !important; }
.ve-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.ve-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .ve-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .ve-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) { border-color: #2c2c2c !important; }
.ve-island.is-dark :deep(.text-gray-900), .ve-island.is-dark :deep(.text-gray-800), .ve-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .ve-island .text-gray-900), :global([data-theme="dark"] .ve-island .text-gray-800), :global([data-theme="dark"] .ve-island .text-gray-700) { color: #f3f3f3 !important; }
.ve-island.is-dark :deep(.text-gray-600), .ve-island.is-dark :deep(.text-gray-500), .ve-island.is-dark :deep(.text-gray-400), .ve-island.is-dark :deep(.ve-label),
:global([data-theme="dark"] .ve-island .text-gray-600), :global([data-theme="dark"] .ve-island .text-gray-500), :global([data-theme="dark"] .ve-island .text-gray-400), :global([data-theme="dark"] .ve-island .ve-label) { color: #a3a3a3 !important; }
.ve-island.is-dark :deep(.text-amber-800), .ve-island.is-dark :deep(.text-amber-900), .ve-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .ve-island .text-amber-800), :global([data-theme="dark"] .ve-island .text-amber-900), :global([data-theme="dark"] .ve-island .text-amber-700) { color: #fcd34d !important; }
.ve-island.is-dark :deep(.text-emerald-700), .ve-island.is-dark :deep(.text-emerald-800), .ve-island.is-dark :deep(.text-emerald-900), .ve-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .ve-island .text-emerald-700), :global([data-theme="dark"] .ve-island .text-emerald-800), :global([data-theme="dark"] .ve-island .text-emerald-900), :global([data-theme="dark"] .ve-island .text-emerald-600) { color: #6ee7b7 !important; }
.ve-island.is-dark :deep(.text-blue-900), .ve-island.is-dark :deep(.text-blue-800), .ve-island.is-dark :deep(.text-blue-700), .ve-island.is-dark :deep(.text-blue-600),
:global([data-theme="dark"] .ve-island .text-blue-900), :global([data-theme="dark"] .ve-island .text-blue-800), :global([data-theme="dark"] .ve-island .text-blue-700), :global([data-theme="dark"] .ve-island .text-blue-600) { color: #93c5fd !important; }
.ve-island.is-dark :deep(.text-rose-700), .ve-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .ve-island .text-rose-700), :global([data-theme="dark"] .ve-island .text-red-700) { color: #fda4af !important; }
.ve-island.is-dark :deep(input), .ve-island.is-dark :deep(select), .ve-island.is-dark :deep(textarea),
:global([data-theme="dark"] .ve-island input), :global([data-theme="dark"] .ve-island select), :global([data-theme="dark"] .ve-island textarea) { background-color: #242424 !important; border-color: #3e3e3e !important; color: #f8f8f8 !important; color-scheme: dark; }
.ve-island.is-dark :deep(tr:hover), :global([data-theme="dark"] .ve-island tr:hover) { background-color: #262626 !important; }
.ve-island.is-dark :deep(.hover\:bg-gray-50:hover), .ve-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .ve-island .hover\:bg-gray-50:hover), :global([data-theme="dark"] .ve-island .hover\:bg-gray-100:hover) { background-color: #292929 !important; }
</style>

<!-- Releve Vente — Frappe UI split-view OCR/VLM Studio island page for bulk sales
     imports (Journal VT), backed by Releve Vente + Releve Vente Detail records
     via ecriture_lettrage_api.py. Native Frappe Desk header only, Espresso dark
     mode, subtotal/### warning, and Écriture & Lettrage tab. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";
import SaisieEcritureDrawer from "../components/SaisieEcritureDrawer.vue";

const DOCTYPE = "Releve Vente";
const TITLE = "Releve Vente";
const EL_API = "erpnext.custom_modules.facturation.ecriture_lettrage_api.";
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

function flt(v) { const n = parseFloat(v); return Number.isFinite(n) ? n : 0; }
function round3(v) { return Math.round(flt(v) * 1000) / 1000; }
function fmt3(v) {
	const n = round3(v);
	const [i, d] = Math.abs(n).toFixed(3).split(".");
	if (Math.abs(n) < 0.0004) return "0,000";
	return `${n < 0 ? "−" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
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
function toast(msg, indicator = "green") { frappe.show_alert({ message: msg, indicator }); }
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
const has_context = computed(() => { const ctx = context_obj() || {}; return Boolean(ctx.entreprise && ctx.exercice); });
const context_headline = computed(() => {
	const ctx = context_obj() || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice].filter(Boolean).join(" · ");
});

const mode = ref("list");
const is_readonly = computed(() => mode.value === "inspect");
const show_viewer = ref(true);
const active_tab = ref("form");
const active_field = ref("");
const active_hint = ref("");
const uploading = ref(false);
const saving = ref(false);
const show_ht_rem = ref(false);

// ── List state & KPIs ────────────────────────────────────────────────────────
const list_loading = ref(false);
const rows = ref([]);
const total_count = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");

const list_kpis = computed(() => {
	let net_ht = 0;
	let tva = 0;
	let pages = 0;
	for (const r of rows.value) {
		net_ht += flt(r.total_ht) || flt(r.pdf_ref_net_ht);
		tva += flt(r.total_tva) || flt(r.pdf_ref_tva);
		pages += parseInt(r.page_count, 10) || 0;
	}
	return { net_ht: round3(net_ht), tva: round3(tva), pages };
});

async function load_list() {
	if (!has_context.value) return;
	const ctx = context_obj();
	list_loading.value = true;
	try {
		const filters = [["entreprise", "=", ctx.entreprise], ["exercice", "=", ctx.exercice]];
		if (list_status.value !== "all") filters.push(["status", "=", list_status.value]);
		const q = list_search.value.trim();
		const or_filters = q
			? [["name", "like", `%${q}%`], ["reference_number", "like", `%${q}%`], ["file_name", "like", `%${q}%`], ["period_label", "like", `%${q}%`]]
			: undefined;
		rows.value =
			(await frappe.xcall("frappe.client.get_list", {
				doctype: DOCTYPE,
				filters,
				or_filters,
				fields: [
					"name", "mvt", "posting_date", "reference_number", "file_name",
					"period_label", "page_count", "row_count",
					"total_ht", "total_tva", "total_ttc", "pdf_ref_net_ht", "pdf_ref_tva",
					"status", "ocr_status", "entry_status", "entry_doctype", "entry",
				],
				order_by: "modified desc",
				limit_start: (page.value - 1) * PAGE_SIZE,
				limit_page_length: PAGE_SIZE,
			})) || [];
		const counted = await frappe.xcall("frappe.client.get_list", { doctype: DOCTYPE, filters, or_filters, fields: ["name"], limit_page_length: 0 });
		total_count.value = (counted || []).length;
	} finally {
		list_loading.value = false;
	}
}

// ── Document & Detail state ──────────────────────────────────────────────────
function empty_doc() {
	const today = frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10);
	const ctx = context_obj() || {};
	return {
		name: "", mvt: "", journal: "VT", entreprise: ctx.entreprise || "", exercice: ctx.exercice || "",
		posting_date: today, transfer_date: "", reference_number: "", file_name: "", attachment: "",
		period_label: "", page_count: 0, row_count: 0,
		total_ht: 0, total_tva: 0, total_ttc: 0, pdf_ref_net_ht: 0, pdf_ref_tva: 0,
		status: "Pending", ocr_status: "Non traite", ocr_confidence: 0, entry_status: "Non saisie",
		entry_doctype: "", entry: "", description: "",
		ocr_boxes_json: "", ocr_raw_json: "",
	};
}

const doc = reactive(empty_doc());
const ocr_boxes = ref([]);
const details = reactive({ search: "", op_filter: "ALL", rows: [] });

function parse_boxes(raw) {
	if (!raw) return [];
	if (Array.isArray(raw)) return raw;
	try { const p = JSON.parse(raw); return Array.isArray(p) ? p : []; } catch { return []; }
}

const visible_details = computed(() => {
	const q = details.search.trim().toLowerCase();
	return details.rows.filter((r) =>
		(details.op_filter === "ALL" || r.operation === details.op_filter) &&
		(!q || [r.client_code, r.client_name, r.reference].filter(Boolean).join(" ").toLowerCase().includes(q))
	);
});

const details_totals = computed(() => {
	const list = visible_details.value;
	const net_ht = round3(list.reduce((s, r) => s + flt(r.tot_net_ht), 0));
	const tva = round3(list.reduce((s, r) => s + flt(r.montant_tva), 0));
	const ttc = round3(list.reduce((s, r) => s + (r.operation === "Avoir" ? -Math.abs(flt(r.ttc)) : Math.abs(flt(r.ttc))), 0));
	const factures = list.filter((r) => r.operation !== "Avoir").length;
	const avoirs = list.filter((r) => r.operation === "Avoir").length;
	return { net_ht, tva, ttc, factures, avoirs, clients: new Set(list.map((r) => r.client_code).filter(Boolean)).size };
});

function recompute_detail_from_ht(r) {
	r.tot_net_ht = round3(flt(r.ht) - flt(r.remise));
	recompute_detail_tva(r);
}
function recompute_detail_tva(r) {
	r.montant_tva = round3(flt(r.tot_net_ht) * (flt(r.tva_percent) / 100));
	const absTotal = Math.abs(round3(flt(r.tot_net_ht) + flt(r.montant_tva)));
	r.ttc = r.operation === "Avoir" ? -absTotal : absTotal;
}

const status_badge = computed(() => {
	if (doc.entry_status === "Comptabilisee") return { label: __("VT Validée en masse"), tone: "ok" };
	if (doc.ocr_status === "Termine") {
		const conf = Math.round(flt(doc.ocr_confidence));
		return { label: conf ? `OCR Traité · ${conf}%` : __("Sous-totaux ignorés"), tone: "ok" };
	}
	if (doc.ocr_status === "En cours") return { label: "OCR En cours…", tone: "info" };
	if (doc.ocr_status === "Echec") return { label: "OCR Échec", tone: "err" };
	return { label: __("Sous-totaux ignorés"), tone: "ok" };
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
		const resp = await fetch("/api/method/upload_file", { method: "POST", headers, body: fd, credentials: "include" });
		const data = await resp.json();
		if (!resp.ok || !data?.message?.file_url) throw new Error(data?.exception || __("Échec du téléversement."));
		doc.attachment = data.message.file_url;
		doc.file_name = data.message.file_name || file.name;
		toast(__("Relevé joint avec succès."), "green");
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

// ── Schema & VLM Rules (all 9 rules + add-rule builder) ──────────────────────
const schema_fields = ref([
	{ key: "skip_subtotals", type: "Filter Rule", rule: 'Ignorer les lignes commençant par "Total Pour" ou "Grand Total"', req: true },
	{ key: "client_code / client_name", type: "Data", rule: 'Séparer la colonne Client sur "|" (ex: C000169 | PRECISIUM)', req: true },
	{ key: "operation", type: "Data", rule: '"Facture" (positif) ou "Avoir" (valeurs négatives HT/TVA)', req: true },
	{ key: "reference", type: "Data", rule: "N° pièce unique (FCxxxxxx/2026 ou ACxxxxxx/2026)", req: true },
	{ key: "date", type: "Date", rule: "JJ/MM/AAAA → convertir en YYYY-MM-DD", req: true },
	{ key: "ht / remise / net_ht", type: "Currency (TND)", rule: "Garder 3 décimales exactes; vérifier net_ht = ht − remise", req: true },
	{ key: "tva_pct", type: "Percent", rule: "Gérer 7%, 13%, 19% (une même facture peut avoir 2 lignes multi-TVA)", req: true },
	{ key: "montant_tva", type: "Currency (TND)", rule: "Arrondi 3 décimales; vérifier net_ht × tva_pct/100", req: true },
	{ key: "ttc", type: "Currency (TND)", rule: 'Recalculer si "#########" présent dans le Grand Total PDF', req: true },
]);

const add_rule_open = ref(false);
const new_rule = reactive({ key: "", type: "Data", rule: "" });
function save_new_rule() {
	const k = new_rule.key.trim().toLowerCase().replace(/\s+/g, "_");
	if (!k) { toast(__("Saisissez une clé / règle."), "orange"); return; }
	schema_fields.value.push({ key: k, type: new_rule.type, rule: new_rule.rule.trim() || __("Règle personnalisée"), req: false });
	new_rule.key = "";
	new_rule.rule = "";
	add_rule_open.value = false;
	toast(__('Règle "{0}" ajoutée.', [k]), "green");
}
function select_field(fieldName) {
	active_field.value = fieldName || "";
	const m = schema_fields.value.find((f) => f.key === fieldName);
	active_hint.value = m ? `${m.key} (${m.type}) — ${m.rule}` : "";
}

// ── Prompt & Live JSON ───────────────────────────────────────────────────────
const prompt_text = `Tu es un extracteur comptable tunisien spécialisé dans les journaux de vente en masse (Releve Vente exporté depuis Excel).
RÈGLES CRITIQUES :
1. Ignore strictement toutes les lignes "Total Pour ..." et "Grand Total".
2. Sépare la colonne Client sur "|" en client_code et client_name.
3. Conserve le signe négatif sur HT, Remise, Net HT et TVA pour les lignes "Avoir".
4. Une même référence (ex: FC000716/2026) peut apparaître sur plusieurs lignes si plusieurs taux de TVA (7% / 19%).
5. Ne te fie pas aux "#########" en bas de page : recalcule les totaux depuis les lignes extraites.

Retourne un JSON array strict : [{ client_code, client_name, operation, reference, date, ht, remise, net_ht, tva_pct, montant_tva, ttc }]`;

const json_text = computed(() =>
	JSON.stringify(
		{
			doctype: DOCTYPE,
			name: doc.name || null,
			source_pdf: doc.file_name || doc.attachment || null,
			period: doc.period_label || doc.posting_date?.slice(0, 7) || null,
			page_count: parseInt(doc.page_count, 10) || 0,
			grand_total_pdf_ref: {
				net_ht: round3(doc.pdf_ref_net_ht),
				montant_tva: round3(doc.pdf_ref_tva),
			},
			rows_count: visible_details.value.length,
			rows: visible_details.value.map((r) => ({
				client_code: r.client_code,
				client_name: r.client_name,
				operation: r.operation,
				reference: r.reference,
				date: r.date,
				ht: round3(r.ht),
				remise: round3(r.remise),
				net_ht: round3(r.tot_net_ht),
				tva_pct: flt(r.tva_percent),
				montant_tva: round3(r.montant_tva),
				ttc: round3(r.ttc),
			})),
		},
		null,
		2
	)
);

// ── Consolidated VT OD preview ───────────────────────────────────────────────
const rv_preview_lines = computed(() => {
	const list = visible_details.value;
	const fac = list.filter((r) => r.operation !== "Avoir");
	const avo = list.filter((r) => r.operation === "Avoir");
	const facNet = round3(fac.reduce((s, r) => s + flt(r.tot_net_ht), 0));
	const facTva = round3(fac.reduce((s, r) => s + flt(r.montant_tva), 0));
	const facTtc = round3(fac.reduce((s, r) => s + Math.abs(flt(r.ttc)), 0));
	const timbre = Math.max(0, round3(facTtc - facNet - facTva));
	const avoNet = round3(avo.reduce((s, r) => s + Math.abs(flt(r.tot_net_ht)), 0));
	const avoTva = round3(avo.reduce((s, r) => s + Math.abs(flt(r.montant_tva)), 0));
	const avoTtc = round3(avo.reduce((s, r) => s + Math.abs(flt(r.ttc)), 0));
	const avoTimbre = Math.max(0, round3(avoTtc - avoNet - avoTva));
	const out = [];
	if (facTtc) out.push({ account: "411* · Clients (Factures)", libelle: "Ventes consolidées", debit: facTtc, credit: 0, tone: "accent" });
	if (facNet) out.push({ account: "707000 · Ventes de marchandises", libelle: "HT Factures", debit: 0, credit: facNet });
	if (facTva) out.push({ account: "436710 · TVA collectée", libelle: "TVA Factures", debit: 0, credit: facTva });
	if (timbre) out.push({ account: "437100 · Timbre fiscal", libelle: "Timbres (TTC−HT−TVA)", debit: 0, credit: timbre });
	if (avoNet) out.push({ account: "709000 · Rabais / Avoirs accordés", libelle: "Avoirs (HT)", debit: avoNet, credit: 0, tone: "danger" });
	if (avoTva + avoTimbre) out.push({ account: "436710 · TVA sur Avoirs", libelle: "TVA régularisée", debit: round3(avoTva + avoTimbre), credit: 0, tone: "danger" });
	if (avoTtc) out.push({ account: "411* · Clients (Avoirs)", libelle: "Déduction clients", debit: 0, credit: avoTtc, tone: "danger" });
	return out;
});

const rv_prechecks = computed(() => [
	{ label: __("Comptes clients touchés (411*)"), value: `${details_totals.value.clients} ${__("tiers")}`, tone: "accent" },
	{ label: __("Factures à lettrer"), value: `${details_totals.value.factures} ${__("pièce(s)")}`, tone: "ok" },
	{ label: __("Avoirs à imputer"), value: `${details_totals.value.avoirs} ${__("pièce(s)")}`, tone: details_totals.value.avoirs ? "danger" : "ok" },
]);

// ── CRUD ─────────────────────────────────────────────────────────────────────
function populate_doc(d) {
	const base = empty_doc();
	Object.assign(doc, base, {
		name: d.name || "", mvt: d.mvt || "", journal: d.journal || "VT",
		entreprise: d.entreprise || base.entreprise, exercice: d.exercice || base.exercice,
		posting_date: d.posting_date || base.posting_date, transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "", file_name: d.file_name || "", attachment: d.attachment || "",
		period_label: d.period_label || "", page_count: parseInt(d.page_count, 10) || 0, row_count: parseInt(d.row_count, 10) || 0,
		total_ht: flt(d.total_ht), total_tva: flt(d.total_tva), total_ttc: flt(d.total_ttc),
		pdf_ref_net_ht: flt(d.pdf_ref_net_ht), pdf_ref_tva: flt(d.pdf_ref_tva),
		status: d.status || "Pending", ocr_status: d.ocr_status || "Non traite", ocr_confidence: flt(d.ocr_confidence),
		entry_status: d.entry_status || "Non saisie", entry_doctype: d.entry_doctype || "", entry: d.entry || "",
		description: d.description || "", ocr_boxes_json: d.ocr_boxes_json || "", ocr_raw_json: d.ocr_raw_json || "",
	});
	ocr_boxes.value = parse_boxes(d.ocr_boxes_json);
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	populate_doc(d);
	const det = (await frappe.xcall(EL_API + "get_releve_vente_details", { name: d.name })) || {};
	details.rows = (det.rows || []).map((r) => ({
		...r,
		ht: flt(r.ht),
		remise: flt(r.remise),
		tot_net_ht: flt(r.tot_net_ht),
		tva_percent: flt(r.tva_percent),
		montant_tva: flt(r.montant_tva),
		ttc: flt(r.ttc),
	}));
	mode.value = view_mode;
	active_tab.value = "form";
	update_title();
	nextTick(sync_desk_buttons);
}

function open_new() {
	Object.assign(doc, empty_doc());
	details.rows = [];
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
	saving.value = true;
	try {
		const ctx = context_obj() || {};
		const payload = {
			doctype: DOCTYPE,
			entreprise: doc.entreprise || ctx.entreprise,
			exercice: doc.exercice || ctx.exercice,
			file_name: doc.file_name,
			posting_date: doc.posting_date,
			transfer_date: doc.transfer_date || null,
			reference_number: doc.reference_number,
			period_label: doc.period_label,
			page_count: parseInt(doc.page_count, 10) || 0,
			pdf_ref_net_ht: round3(doc.pdf_ref_net_ht),
			pdf_ref_tva: round3(doc.pdf_ref_tva),
			attachment: doc.attachment,
			status: doc.status,
			description: doc.description,
			ocr_boxes_json: doc.ocr_boxes_json,
			ocr_raw_json: doc.ocr_raw_json,
		};
		const wasExisting = Boolean(doc.name);
		const saved = wasExisting
			? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
			: await frappe.xcall("frappe.client.insert", { doc: payload });
		// Always sync details when editing existing docs (so deleting the last row persists)
		if (wasExisting || details.rows.length) {
			await frappe.xcall(EL_API + "save_releve_vente_details", { name: saved.name, rows: details.rows });
		}
		toast(__("Relevé Vente enregistré."), "green");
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
	const t = details_totals.value;
	let bad = 0;
	for (const r of details.rows) {
		if (flt(r.ht) && Math.abs(round3(flt(r.ht) - flt(r.remise)) - round3(r.tot_net_ht)) > 0.002) bad++;
		if (flt(r.tot_net_ht) && flt(r.tva_percent) && Math.abs(round3(flt(r.tot_net_ht) * (flt(r.tva_percent) / 100)) - round3(r.montant_tva)) > 0.005) bad++;
	}
	toast(
		bad
			? __("{0} écart(s) détecté(s) — Net HT {1} · TVA {2} · TTC {3} TND", [bad, fmt3(t.net_ht), fmt3(t.tva), fmt3(t.ttc)])
			: __("Vérifié : Net HT {0} · TVA {1} · TTC {2} TND", [fmt3(t.net_ht), fmt3(t.tva), fmt3(t.ttc)]),
		bad ? "orange" : "green"
	);
}
function add_detail_row() {
	details.rows.unshift({
		client_code: "",
		client_name: "",
		operation: "Facture",
		reference: "",
		date: doc.posting_date,
		ht: 0,
		remise: 0,
		tot_net_ht: 0,
		tva_percent: 19,
		montant_tva: 0,
		ttc: 0,
	});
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
function clear_desk_buttons() { const p = get_desk_page(); if (!p) return; p.clear_actions?.(); p.clear_inner_toolbar?.(); }
function sync_desk_buttons() {
	if (window.frappe?.get_route?.()?.[0] !== "releve-vente-view") return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;
	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouveau Relevé Vente"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => { show_viewer.value = !show_viewer.value; nextTick(sync_desk_buttons); });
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
	window.$(document).on("axeane-context-changed.rv-island", () => { update_title(); load_list(); });
	window.$(document).on("page-change.rv-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.rv-island");
	window.$(document).off("page-change.rv-island");
});
</script>

<template>
	<div class="rv-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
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
					<div class="rv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Relevés importés") }}</div>
						<div class="font-mono text-lg font-bold text-gray-900 mt-1">{{ total_count }}</div>
					</div>
					<div class="rv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Net HT") }}</div>
						<div class="font-mono text-lg font-bold text-gray-900 mt-1">{{ fmt3(list_kpis.net_ht) }}</div>
					</div>
					<div class="rv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("TVA collectée") }}</div>
						<div class="font-mono text-lg font-bold text-blue-700 mt-1">{{ fmt3(list_kpis.tva) }}</div>
					</div>
					<div class="rv-card p-3.5">
						<div class="text-[11px] font-medium text-gray-500">{{ __("Pages traitées") }}</div>
						<div class="font-mono text-lg font-bold text-emerald-700 mt-1">{{ list_kpis.pages }}</div>
					</div>
				</div>

				<div class="rv-card overflow-hidden">
					<div class="px-4 py-2.5 border-b border-gray-200 bg-gray-50/70 flex items-center gap-2 flex-wrap text-xs">
						<span class="font-semibold text-gray-800 mr-2">{{ __("Journaux / Relevés de vente importés") }}</span>
						<input v-model="list_search" type="text" class="rv-input !w-60 !py-1.5" :placeholder="__('Rechercher fichier, période, réf…')" @keyup.enter="page = 1; load_list()" />
						<select v-model="list_status" class="rv-input !w-36 !py-1.5" @change="page = 1; load_list()">
							<option value="all">{{ __("Statut : Tous") }}</option>
							<option value="Pending">Pending</option>
							<option value="Processed">Processed</option>
							<option value="Rejected">Rejected</option>
						</select>
						<span class="ml-auto text-gray-500 font-mono text-[11px]">{{ total_count }} {{ __("relevé(s)") }}</span>
					</div>
					<div class="overflow-x-auto">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="bg-white border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
									<th class="px-4 py-2.5">{{ __("Fichier source") }}</th>
									<th class="px-4 py-2.5">{{ __("Période") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Pages") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("Total Net HT") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("Total TVA") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Statut") }}</th>
									<th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-gray-100">
								<tr v-if="list_loading"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td></tr>
								<tr v-else-if="!rows.length"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Aucun Relevé Vente pour ce contexte.") }}</td></tr>
								<tr v-for="r in rows" :key="r.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_doc(r.name, 'inspect')">
									<td class="px-4 py-2.5 font-semibold text-[#2490ef]">{{ r.file_name || r.reference_number || r.name }}</td>
									<td class="px-4 py-2.5 text-gray-700">{{ r.period_label || r.posting_date || "—" }}</td>
									<td class="px-4 py-2.5 text-center font-mono text-gray-600">{{ r.page_count || "—" }}</td>
									<td class="px-4 py-2.5 text-right font-mono font-bold">{{ fmt3(r.total_ht || r.pdf_ref_net_ht) }}</td>
									<td class="px-4 py-2.5 text-right font-mono font-bold">{{ fmt3(r.total_tva || r.pdf_ref_tva) }}</td>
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

				<!-- RIGHT: BULK STUDIO -->
				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<!-- Tabs Bar + Status Badge -->
					<div class="bg-white border-b border-gray-200 px-3 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'form'">{{ __("Lignes extraites") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'schema'">{{ __("Structure & VLM") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'json'">{{ __("JSON & Prompt") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'od'">{{ __("Écriture & Lettrage") }}</button>
						</div>
						<div class="flex items-center gap-2 shrink-0">
							<span v-if="doc.mvt" class="hidden xl:inline font-mono text-[10.5px] text-gray-400">{{ doc.mvt }}</span>
							<span
								class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-semibold border whitespace-nowrap"
								:class="status_badge.tone === 'ok' ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : status_badge.tone === 'err' ? 'bg-red-50 text-red-700 border-red-200' : 'bg-blue-50 text-blue-700 border-blue-200'"
							>
								<span class="w-1.5 h-1.5 rounded-full" :class="status_badge.tone === 'ok' ? 'bg-emerald-500' : status_badge.tone === 'err' ? 'bg-red-500' : 'bg-blue-500'"></span>
								{{ status_badge.label }}
							</span>
						</div>
					</div>

					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-4 space-y-3.5">
						<!-- ========== TAB 1: LIGNES EXTRAITES ========== -->
						<div v-show="active_tab === 'form'" class="space-y-3.5">
							<!-- 4 KPI Cards matching design -->
							<div class="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
								<div class="rv-card p-2.5">
									<div class="text-[10.5px] font-medium text-gray-500">{{ __("Période importée") }}</div>
									<div class="font-semibold text-xs text-gray-900 mt-0.5 truncate">{{ doc.period_label || doc.posting_date?.slice(0, 7) || "—" }}</div>
									<div class="text-[10px] text-gray-400">{{ doc.page_count ? `${doc.page_count} page(s)` : __("Export XLSX / PDF") }}</div>
								</div>
								<div class="rv-card p-2.5">
									<div class="text-[10.5px] font-medium text-gray-500">{{ __("Lignes affichées") }}</div>
									<div class="font-mono text-sm font-bold text-gray-900 mt-0.5">{{ visible_details.length }} {{ __("ligne(s)") }}</div>
									<div class="text-[10px] text-gray-400">{{ details_totals.factures }} F · {{ details_totals.avoirs }} A</div>
								</div>
								<div class="rv-kpi-blue rounded-xl border border-blue-200 bg-blue-50/40 p-2.5">
									<div class="text-[10px] font-medium text-blue-700">{{ __("Grand Total Net HT (réf. PDF)") }}</div>
									<div class="font-mono text-sm font-bold text-blue-900 mt-0.5">{{ fmt3(doc.pdf_ref_net_ht || details_totals.net_ht) }}</div>
									<div class="text-[10px] text-blue-600">{{ doc.pdf_ref_net_ht ? "TND (réf. PDF)" : "TND (calculé)" }}</div>
								</div>
								<div class="rv-kpi-green rounded-xl border border-emerald-200 bg-emerald-50/40 p-2.5">
									<div class="text-[10px] font-medium text-emerald-700">{{ __("Grand Total TVA (réf. PDF)") }}</div>
									<div class="font-mono text-sm font-bold text-emerald-900 mt-0.5">{{ fmt3(doc.pdf_ref_tva || details_totals.tva) }}</div>
									<div class="text-[10px] text-emerald-600">{{ doc.pdf_ref_tva ? "TND (réf. PDF)" : "TND (calculé)" }}</div>
								</div>
							</div>

							<!-- Overflow Warning Note -->
							<div class="rv-warn-banner rounded-xl bg-amber-50/70 border border-amber-200 px-3 py-2 text-[11.5px] text-amber-900">
								<strong>{{ __("Contrôle import PDF") }} :</strong>
								{{ __("la ligne Grand Total peut afficher") }} <code>#########</code>
								{{ __("pour TTC/HT/Remise dans un PDF exporté depuis Excel — les totaux sont") }}
								<strong>{{ __("recalculés depuis les lignes") }}</strong>
								{{ __("et toutes les lignes") }} <em>Total Pour …</em> {{ __("sont ignorées.") }}
							</div>

							<!-- Metadata card (persisted header fields) -->
							<div class="rv-card p-3 grid grid-cols-2 sm:grid-cols-4 gap-2.5">
								<div><label class="rv-label">{{ __("Référence") }}</label><input v-model="doc.reference_number" type="text" class="rv-input font-mono" :disabled="is_readonly" /></div>
								<div><label class="rv-label">{{ __("Date pièce") }} *</label><input v-model="doc.posting_date" type="date" class="rv-input font-mono" :disabled="is_readonly" /></div>
								<div><label class="rv-label">{{ __("Période importée") }}</label><input v-model="doc.period_label" type="text" class="rv-input" :disabled="is_readonly" placeholder="Février 2026" /></div>
								<div><label class="rv-label">{{ __("Pages PDF") }}</label><input v-model.number="doc.page_count" type="number" min="0" class="rv-input font-mono text-right" :disabled="is_readonly" /></div>
								<div><label class="rv-label">{{ __("Réf. PDF Net HT") }}</label><input v-model.number="doc.pdf_ref_net_ht" type="number" step="0.001" class="rv-input font-mono text-right" :disabled="is_readonly" /></div>
								<div><label class="rv-label">{{ __("Réf. PDF TVA") }}</label><input v-model.number="doc.pdf_ref_tva" type="number" step="0.001" class="rv-input font-mono text-right" :disabled="is_readonly" /></div>
								<div>
									<label class="rv-label">{{ __("Statut") }}</label>
									<select v-model="doc.status" class="rv-input" :disabled="is_readonly">
										<option value="Pending">Pending</option>
										<option value="Processed">Processed</option>
										<option value="Rejected">Rejected</option>
									</select>
								</div>
								<div><label class="rv-label">{{ __("Description") }}</label><input v-model="doc.description" type="text" class="rv-input" :disabled="is_readonly" /></div>
							</div>

							<!-- Filter Bar + Bulk Table -->
							<div class="rv-card overflow-hidden">
								<div class="px-3.5 py-2 bg-gray-50 border-b border-gray-200 flex flex-wrap items-center justify-between gap-2">
									<div class="flex flex-wrap items-center gap-1.5 flex-1">
										<input v-model="details.search" type="text" class="rv-input !w-52 !py-1 text-xs" :placeholder="__('Filtrer client, code, réf…')" />
										<select v-model="details.op_filter" class="rv-input !w-auto !py-1 text-xs font-medium">
											<option value="ALL">{{ __("Toutes opérations") }}</option>
											<option value="Facture">{{ __("Factures") }}</option>
											<option value="Avoir">{{ __("Avoirs (−)") }}</option>
										</select>
										<button type="button" class="px-2 py-1 rounded border border-gray-200 bg-white text-[11px] font-medium text-gray-600 hover:bg-gray-50" @click="show_ht_rem = !show_ht_rem">
											{{ show_ht_rem ? __("Masquer HT/Rem") : __("Afficher HT/Rem") }}
										</button>
									</div>
									<button v-if="!is_readonly" type="button" class="px-2.5 py-1 rounded-lg bg-gray-900 hover:bg-gray-800 text-white text-[11px] font-semibold" @click="add_detail_row">+ {{ __("Ajouter ligne") }}</button>
								</div>

								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-[11.5px] min-w-[740px]">
										<thead>
											<tr class="bg-white border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
												<th class="px-2.5 py-2">{{ __("Code") }}</th>
												<th class="px-2 py-2">{{ __("Client") }}</th>
												<th class="px-2 py-2 text-center">{{ __("Opér.") }}</th>
												<th class="px-2 py-2">{{ __("Référence") }}</th>
												<th class="px-2 py-2">{{ __("Date") }}</th>
												<th v-if="show_ht_rem" class="px-2 py-2 text-right">HT</th>
												<th v-if="show_ht_rem" class="px-2 py-2 text-right">{{ __("Remise") }}</th>
												<th class="px-2 py-2 text-right">{{ __("Net HT") }}</th>
												<th class="px-2 py-2 text-center">TVA%</th>
												<th class="px-2 py-2 text-right">TVA</th>
												<th class="px-2.5 py-2 text-right">TTC</th>
												<th v-if="!is_readonly" class="px-2 py-2 w-8"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!visible_details.length"><td :colspan="(show_ht_rem ? 11 : 9) + (is_readonly ? 0 : 1)" class="px-3 py-6 text-center text-gray-400">{{ __("Aucune ligne Releve Vente Detail.") }}</td></tr>
											<tr v-for="(r, idx) in visible_details" :key="r.name || idx" class="hover:bg-blue-50/30">
												<td class="px-2 py-1.5 w-24"><input v-model="r.client_code" type="text" class="rv-cell font-mono font-semibold text-blue-700" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5 min-w-[140px]"><input v-model="r.client_name" type="text" class="rv-cell font-medium" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5 text-center w-24">
													<select
														v-model="r.operation"
														class="rv-cell text-[10.5px] font-semibold rounded-full border text-center"
														:class="r.operation === 'Avoir' ? 'bg-rose-50 text-rose-700 border-rose-200' : 'bg-blue-50 text-blue-700 border-blue-200'"
														:disabled="is_readonly"
														@change="recompute_detail_tva(r)"
													>
														<option value="Facture">Facture</option>
														<option value="Avoir">Avoir</option>
													</select>
												</td>
												<td class="px-2 py-1.5 w-28"><input v-model="r.reference" type="text" class="rv-cell font-mono font-semibold" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5 w-28"><input v-model="r.date" type="date" class="rv-cell font-mono text-[11px]" :disabled="is_readonly" /></td>
												<td v-if="show_ht_rem" class="px-2 py-1.5 w-24"><input v-model.number="r.ht" type="number" step="0.001" class="rv-cell font-mono text-right" :disabled="is_readonly" @input="recompute_detail_from_ht(r)" /></td>
												<td v-if="show_ht_rem" class="px-2 py-1.5 w-20"><input v-model.number="r.remise" type="number" step="0.001" class="rv-cell font-mono text-right" :disabled="is_readonly" @input="recompute_detail_from_ht(r)" /></td>
												<td class="px-2 py-1.5 w-24"><input v-model.number="r.tot_net_ht" type="number" step="0.001" class="rv-cell font-mono font-semibold text-right" :class="flt(r.tot_net_ht) < 0 ? 'text-rose-700' : ''" :disabled="is_readonly" @input="recompute_detail_tva(r)" /></td>
												<td class="px-2 py-1.5 w-16"><input v-model.number="r.tva_percent" type="number" step="1" class="rv-cell font-mono text-center" :disabled="is_readonly" @input="recompute_detail_tva(r)" /></td>
												<td class="px-2 py-1.5 w-24"><input v-model.number="r.montant_tva" type="number" step="0.001" class="rv-cell font-mono text-right" :class="flt(r.montant_tva) < 0 ? 'text-rose-700' : ''" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5 w-24"><input v-model.number="r.ttc" type="number" step="0.001" class="rv-cell font-mono font-bold text-right" :class="r.operation === 'Avoir' || flt(r.ttc) < 0 ? 'text-rose-700' : 'text-emerald-700'" :disabled="is_readonly" /></td>
												<td v-if="!is_readonly" class="px-1.5 py-1.5 text-center">
													<button type="button" class="text-gray-400 hover:text-rose-600 font-bold" @click="details.rows.splice(details.rows.indexOf(r), 1)">×</button>
												</td>
											</tr>
										</tbody>
										<tfoot>
											<tr class="border-t border-gray-200 bg-gray-50 font-mono font-bold text-[11.5px]">
												<td :colspan="show_ht_rem ? 7 : 5" class="px-2.5 py-2 text-right text-gray-600 font-sans">{{ __("Sous-total échantillon filtré :") }}</td>
												<td class="px-2 py-2 text-right text-gray-900">{{ fmt3(details_totals.net_ht) }}</td>
												<td></td>
												<td class="px-2 py-2 text-right text-blue-700">{{ fmt3(details_totals.tva) }}</td>
												<td class="px-2.5 py-2 text-right text-emerald-700">{{ fmt3(details_totals.ttc) }}</td>
												<td v-if="!is_readonly"></td>
											</tr>
										</tfoot>
									</table>
								</div>
							</div>
						</div>

						<!-- ========== TAB 2: STRUCTURE & VLM ========== -->
						<div v-show="active_tab === 'schema'" class="space-y-3">
							<div class="flex flex-wrap items-center justify-between gap-2">
								<div>
									<h3 class="text-xs font-bold text-gray-900">{{ __("Règles de structure VLM") }} — <span class="font-mono text-blue-700">Releve Vente (Bulk)</span></h3>
									<p class="text-[11px] text-gray-500">{{ __("Adapté aux journaux de vente exportés depuis Excel (1 ligne = 1 facture/avoir).") }}</p>
								</div>
								<button type="button" class="px-2.5 py-1.5 rounded-lg bg-gray-900 hover:bg-gray-800 text-white text-[11px] font-semibold" @click="add_rule_open = !add_rule_open">+ {{ __("Règle") }}</button>
							</div>
							<div v-if="add_rule_open" class="rv-kpi-blue rounded-xl border border-blue-200 bg-blue-50/40 p-3 grid grid-cols-1 sm:grid-cols-4 gap-2 items-end">
								<input v-model="new_rule.key" type="text" class="rv-input font-mono text-xs" placeholder="timbre_detecte" />
								<select v-model="new_rule.type" class="rv-input text-xs">
									<option>Data</option>
									<option>Currency (TND)</option>
									<option>Date</option>
									<option>Filter Rule</option>
									<option>Percent</option>
								</select>
								<input v-model="new_rule.rule" type="text" class="rv-input text-xs" :placeholder="__('Description règle…')" />
								<button type="button" class="h-[34px] rounded-lg bg-[#2490ef] hover:bg-blue-600 text-white text-xs font-semibold" @click="save_new_rule">{{ __("Ajouter") }}</button>
							</div>
							<div class="rv-card overflow-hidden">
								<table class="w-full text-left border-collapse text-xs">
									<thead>
										<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
											<th class="px-3 py-2">{{ __("Champ / Règle") }}</th>
											<th class="px-3 py-2">{{ __("Type") }}</th>
											<th class="px-3 py-2">{{ __("Logique d'extraction VLM") }}</th>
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
							<div class="rv-card overflow-hidden">
								<div class="px-3.5 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Prompt Système VLM / OCR (Releve Vente)") }}</span>
									<button type="button" class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold" @click="copy_text(prompt_text, 'Prompt VLM')">{{ __("Copier Prompt") }}</button>
								</div>
								<pre class="p-3.5 text-[11px] font-mono whitespace-pre-wrap leading-relaxed m-0 overflow-x-auto">{{ prompt_text }}</pre>
							</div>
							<div class="rv-card overflow-hidden">
								<div class="px-3.5 py-2 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-[11px] font-bold uppercase tracking-wide text-gray-700">{{ __("Sortie JSON live (échantillon extrait)") }}</span>
									<button type="button" class="text-[11px] px-2 py-0.5 rounded border border-gray-300 bg-white hover:bg-gray-100 font-semibold" @click="copy_text(json_text, 'JSON')">{{ __("Copier JSON") }}</button>
								</div>
								<pre class="p-3.5 text-[11px] font-mono overflow-x-auto m-0 leading-relaxed max-h-[340px]">{{ json_text }}</pre>
							</div>
						</div>

						<!-- ========== TAB 4: ÉCRITURE & LETTRAGE ========== -->
						<div v-show="active_tab === 'od'" class="space-y-3.5">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="VT"
								tiers-title="Clients (411*)"
								:preview-lines="rv_preview_lines"
								:prechecks="rv_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '') + '-' + details_totals.ttc"
								@open-entry="open_entry_action"
								@view-entry="view_entry_action"
							/>

							<!-- Pre-control Lettrage summary card -->
							<div class="rv-card p-3.5 space-y-2 text-xs">
								<div class="flex items-center justify-between">
									<span class="font-bold text-gray-800">{{ __("Pré-contrôle Lettrage Clients (411*)") }}</span>
									<span class="text-[11px] text-gray-500">{{ __("Prêt pour rapprochement") }}</span>
								</div>
								<div class="space-y-1">
									<div class="flex justify-between">
										<span class="text-gray-600">{{ __("Comptes clients touchés (échantillon)") }}</span>
										<strong class="font-mono">{{ details_totals.clients }} {{ __("tiers (411*)") }}</strong>
									</div>
									<div class="flex justify-between">
										<span class="text-gray-600">{{ __("Factures à lettrer avec règlements/RS") }}</span>
										<strong class="font-mono text-blue-700">{{ details_totals.factures }} {{ __("pièces") }}</strong>
									</div>
									<div class="flex justify-between">
										<span class="text-gray-600">{{ __("Avoirs à imputer sur factures ouvertes") }}</span>
										<strong class="font-mono text-rose-700">{{ details_totals.avoirs }} {{ __("pièces") }}</strong>
									</div>
								</div>
							</div>
						</div>
					</div>
				</section>
			</main>
		</template>
		<SaisieEcritureDrawer
			:open="entry_drawer_open"
			:source-doctype="DOCTYPE"
			:source-name="entry_drawer_name || doc.name || ''"
			:suggested-lines="entry_drawer_name === doc.name ? rv_preview_lines : []"
			:source-meta="entry_drawer_name === doc.name ? { posting_date: doc.posting_date || '', reference_number: doc.reference_number || '', period_month: doc.period_month || '' } : {}"
			@close="entry_drawer_open = false"
			@saved="on_entry_saved"
		/>
	</div>
</template>

<style scoped>
.rv-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.rv-card { background: #ffffff; border: 1px solid #e5e7eb; border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.rv-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 9px; font-size: 12.5px; color: #111827; }
.rv-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.rv-input:disabled { opacity: 0.72; cursor: not-allowed; }
.rv-label { display: flex; font-size: 10.5px; font-weight: 500; color: #4b5563; margin-bottom: 2px; }
.rv-cell { width: 100%; background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 5px; font-size: 11.5px; }
.rv-cell:focus { outline: none; background: #fff; border-color: #2490ef; }

/* Espresso dark mode (deep + global so PDF viewer and child panels inherit) */
.rv-island.is-dark, :global([data-theme="dark"] .rv-island) { background: #171717 !important; color: #f8f8f8 !important; color-scheme: dark; }
.rv-island.is-dark :deep(.rv-card), :global([data-theme="dark"] .rv-island .rv-card) { background: #1f1f1f !important; border-color: #343434 !important; }
.rv-island.is-dark :deep(.bg-white), :global([data-theme="dark"] .rv-island .bg-white) { background-color: #1f1f1f !important; }
.rv-island.is-dark :deep(.bg-white\/80), :global([data-theme="dark"] .rv-island .bg-white\/80) { background-color: rgba(31, 31, 31, 0.92) !important; }
.rv-island.is-dark :deep(.bg-gray-50), .rv-island.is-dark :deep(.bg-gray-50\/70), .rv-island.is-dark :deep(.bg-gray-50\/50),
.rv-island.is-dark :deep(.bg-\[\#f8f9fb\]), .rv-island.is-dark :deep(.bg-\[\#f4f5f7\]), .rv-island.is-dark :deep(.bg-\[\#f5f6f8\]),
:global([data-theme="dark"] .rv-island .bg-gray-50), :global([data-theme="dark"] .rv-island .bg-gray-50\/70), :global([data-theme="dark"] .rv-island .bg-gray-50\/50),
:global([data-theme="dark"] .rv-island .bg-\[\#f8f9fb\]), :global([data-theme="dark"] .rv-island .bg-\[\#f4f5f7\]), :global([data-theme="dark"] .rv-island .bg-\[\#f5f6f8\]) { background-color: #1a1a1a !important; }
.rv-island.is-dark :deep(.bg-\[\#e9edf2\]), .rv-island.is-dark :deep(.bg-gray-100),
:global([data-theme="dark"] .rv-island .bg-\[\#e9edf2\]), :global([data-theme="dark"] .rv-island .bg-gray-100) { background-color: #171717 !important; }
.rv-island.is-dark :deep(.bg-gray-200), :global([data-theme="dark"] .rv-island .bg-gray-200) { background-color: #2e2e2e !important; }
.rv-island.is-dark :deep(.bg-blue-50), .rv-island.is-dark :deep(.bg-blue-50\/25), .rv-island.is-dark :deep(.bg-blue-50\/40), .rv-island.is-dark :deep(.bg-blue-100),
:global([data-theme="dark"] .rv-island .bg-blue-50), :global([data-theme="dark"] .rv-island .bg-blue-50\/25), :global([data-theme="dark"] .rv-island .bg-blue-50\/40), :global([data-theme="dark"] .rv-island .bg-blue-100) { background-color: rgba(37, 99, 235, 0.16) !important; }
.rv-island.is-dark :deep(.bg-emerald-50), .rv-island.is-dark :deep(.bg-emerald-50\/40), .rv-island.is-dark :deep(.bg-emerald-100),
:global([data-theme="dark"] .rv-island .bg-emerald-50), :global([data-theme="dark"] .rv-island .bg-emerald-50\/40), :global([data-theme="dark"] .rv-island .bg-emerald-100) { background-color: rgba(5, 150, 105, 0.16) !important; }
.rv-island.is-dark :deep(.bg-amber-50), .rv-island.is-dark :deep(.bg-amber-50\/40), .rv-island.is-dark :deep(.bg-amber-50\/70), .rv-island.is-dark :deep(.bg-amber-100),
:global([data-theme="dark"] .rv-island .bg-amber-50), :global([data-theme="dark"] .rv-island .bg-amber-50\/40), :global([data-theme="dark"] .rv-island .bg-amber-50\/70), :global([data-theme="dark"] .rv-island .bg-amber-100) { background-color: rgba(217, 119, 6, 0.18) !important; }
.rv-island.is-dark :deep(.bg-rose-50), .rv-island.is-dark :deep(.bg-red-50),
:global([data-theme="dark"] .rv-island .bg-rose-50), :global([data-theme="dark"] .rv-island .bg-red-50) { background-color: rgba(225, 29, 72, 0.16) !important; }
.rv-island.is-dark :deep(.rv-info-banner), :global([data-theme="dark"] .rv-island .rv-info-banner) { background: rgba(37, 99, 235, 0.12) !important; border-color: rgba(59, 130, 246, 0.35) !important; color: #bfdbfe !important; }
.rv-island.is-dark :deep(.rv-warn-banner), :global([data-theme="dark"] .rv-island .rv-warn-banner) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; color: #fde68a !important; }
.rv-island.is-dark :deep(.rv-party-payer), .rv-island.is-dark :deep(.rv-party-cli), .rv-island.is-dark :deep(.rv-kpi-blue),
:global([data-theme="dark"] .rv-island .rv-party-payer), :global([data-theme="dark"] .rv-island .rv-party-cli), :global([data-theme="dark"] .rv-island .rv-kpi-blue) { background: rgba(37, 99, 235, 0.09) !important; border-color: rgba(59, 130, 246, 0.3) !important; }
.rv-island.is-dark :deep(.rv-party-benef), .rv-island.is-dark :deep(.rv-party-ent), .rv-island.is-dark :deep(.rv-kpi-neutral),
:global([data-theme="dark"] .rv-island .rv-party-benef), :global([data-theme="dark"] .rv-island .rv-party-ent), :global([data-theme="dark"] .rv-island .rv-kpi-neutral) { background: #1c1c1c !important; border-color: #343434 !important; }
.rv-island.is-dark :deep(.rv-kpi-amber), :global([data-theme="dark"] .rv-island .rv-kpi-amber) { background: rgba(217, 119, 6, 0.14) !important; border-color: rgba(245, 158, 11, 0.35) !important; }
.rv-island.is-dark :deep(.rv-kpi-green), :global([data-theme="dark"] .rv-island .rv-kpi-green) { background: rgba(5, 150, 105, 0.14) !important; border-color: rgba(16, 185, 129, 0.35) !important; }
.rv-island.is-dark :deep(.rv-dropdown), :global([data-theme="dark"] .rv-island .rv-dropdown) { background: #262626 !important; border-color: #3f3f3f !important; }
.rv-island.is-dark :deep(.border-gray-300), .rv-island.is-dark :deep(.border-gray-200), .rv-island.is-dark :deep(.border-gray-100),
:global([data-theme="dark"] .rv-island .border-gray-300), :global([data-theme="dark"] .rv-island .border-gray-200), :global([data-theme="dark"] .rv-island .border-gray-100) { border-color: #383838 !important; }
.rv-island.is-dark :deep(.border-blue-200), :global([data-theme="dark"] .rv-island .border-blue-200) { border-color: rgba(59, 130, 246, 0.35) !important; }
.rv-island.is-dark :deep(.border-emerald-200), :global([data-theme="dark"] .rv-island .border-emerald-200) { border-color: rgba(16, 185, 129, 0.35) !important; }
.rv-island.is-dark :deep(.border-amber-200), :global([data-theme="dark"] .rv-island .border-amber-200) { border-color: rgba(245, 158, 11, 0.35) !important; }
.rv-island.is-dark :deep(.border-rose-200), .rv-island.is-dark :deep(.border-red-200),
:global([data-theme="dark"] .rv-island .border-rose-200), :global([data-theme="dark"] .rv-island .border-red-200) { border-color: rgba(244, 63, 94, 0.35) !important; }
.rv-island.is-dark :deep(.divide-gray-100 > :not([hidden]) ~ :not([hidden])),
.rv-island.is-dark :deep(.divide-gray-200 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rv-island .divide-gray-100 > :not([hidden]) ~ :not([hidden])),
:global([data-theme="dark"] .rv-island .divide-gray-200 > :not([hidden]) ~ :not([hidden])) { border-color: #2c2c2c !important; }
.rv-island.is-dark :deep(.text-gray-900), .rv-island.is-dark :deep(.text-gray-800), .rv-island.is-dark :deep(.text-gray-700),
:global([data-theme="dark"] .rv-island .text-gray-900), :global([data-theme="dark"] .rv-island .text-gray-800), :global([data-theme="dark"] .rv-island .text-gray-700) { color: #f3f3f3 !important; }
.rv-island.is-dark :deep(.text-gray-600), .rv-island.is-dark :deep(.text-gray-500), .rv-island.is-dark :deep(.text-gray-400), .rv-island.is-dark :deep(.rv-label),
:global([data-theme="dark"] .rv-island .text-gray-600), :global([data-theme="dark"] .rv-island .text-gray-500), :global([data-theme="dark"] .rv-island .text-gray-400), :global([data-theme="dark"] .rv-island .rv-label) { color: #a3a3a3 !important; }
.rv-island.is-dark :deep(.text-amber-800), .rv-island.is-dark :deep(.text-amber-900), .rv-island.is-dark :deep(.text-amber-700),
:global([data-theme="dark"] .rv-island .text-amber-800), :global([data-theme="dark"] .rv-island .text-amber-900), :global([data-theme="dark"] .rv-island .text-amber-700) { color: #fcd34d !important; }
.rv-island.is-dark :deep(.text-emerald-700), .rv-island.is-dark :deep(.text-emerald-800), .rv-island.is-dark :deep(.text-emerald-900), .rv-island.is-dark :deep(.text-emerald-600),
:global([data-theme="dark"] .rv-island .text-emerald-700), :global([data-theme="dark"] .rv-island .text-emerald-800), :global([data-theme="dark"] .rv-island .text-emerald-900), :global([data-theme="dark"] .rv-island .text-emerald-600) { color: #6ee7b7 !important; }
.rv-island.is-dark :deep(.text-blue-900), .rv-island.is-dark :deep(.text-blue-800), .rv-island.is-dark :deep(.text-blue-700), .rv-island.is-dark :deep(.text-blue-600),
:global([data-theme="dark"] .rv-island .text-blue-900), :global([data-theme="dark"] .rv-island .text-blue-800), :global([data-theme="dark"] .rv-island .text-blue-700), :global([data-theme="dark"] .rv-island .text-blue-600) { color: #93c5fd !important; }
.rv-island.is-dark :deep(.text-rose-700), .rv-island.is-dark :deep(.text-red-700),
:global([data-theme="dark"] .rv-island .text-rose-700), :global([data-theme="dark"] .rv-island .text-red-700) { color: #fda4af !important; }
.rv-island.is-dark :deep(input), .rv-island.is-dark :deep(select), .rv-island.is-dark :deep(textarea),
:global([data-theme="dark"] .rv-island input), :global([data-theme="dark"] .rv-island select), :global([data-theme="dark"] .rv-island textarea) { background-color: #242424 !important; border-color: #3e3e3e !important; color: #f8f8f8 !important; color-scheme: dark; }
.rv-island.is-dark :deep(.rv-cell), .rv-island.is-dark :deep(.rv-cell-inp),
:global([data-theme="dark"] .rv-island .rv-cell), :global([data-theme="dark"] .rv-island .rv-cell-inp) { background-color: transparent !important; border-color: transparent !important; color: #f3f3f3 !important; }
.rv-island.is-dark :deep(.rv-cell:focus), .rv-island.is-dark :deep(.rv-cell-inp:focus),
:global([data-theme="dark"] .rv-island .rv-cell:focus), :global([data-theme="dark"] .rv-island .rv-cell-inp:focus) { background-color: #262626 !important; border-color: #2490ef !important; }
.rv-island.is-dark :deep(tr:hover), :global([data-theme="dark"] .rv-island tr:hover) { background-color: #262626 !important; }
.rv-island.is-dark :deep(.hover\:bg-gray-50:hover), .rv-island.is-dark :deep(.hover\:bg-gray-100:hover),
:global([data-theme="dark"] .rv-island .hover\:bg-gray-50:hover), :global([data-theme="dark"] .rv-island .hover\:bg-gray-100:hover) { background-color: #292929 !important; }
</style>

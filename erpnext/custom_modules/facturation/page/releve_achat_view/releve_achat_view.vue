<!-- Releve Achat — Frappe UI split-view island page for bulk purchase imports
     (Journal AC), backed by the Releve Achat DocType + EcritureLettragePanel.
     Includes native Frappe Desk header only, Espresso dark mode, bulk
     Factures/Avoirs filter, and RS >= 1 000 TND eligibility check. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";

const DOCTYPE = "Releve Achat";
const TITLE = "Releve Achat";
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
	return `${n < -0.0004 ? "−" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
}
function toast(msg, indicator = "green") { frappe.show_alert({ message: msg, indicator }); }
function copy_text(txt, label) { navigator.clipboard?.writeText(txt).then(() => toast(__("{0} copié.", [label]), "blue")); }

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

const list_loading = ref(false);
const rows = ref([]);
const total_count = ref(0);
const page = ref(1);
const list_search = ref("");
const list_status = ref("all");

async function load_list() {
	if (!has_context.value) return;
	const ctx = context_obj();
	list_loading.value = true;
	try {
		const filters = [["entreprise", "=", ctx.entreprise], ["exercice", "=", ctx.exercice]];
		if (list_status.value !== "all") filters.push(["status", "=", list_status.value]);
		const or_filters = list_search.value.trim()
			? [
					["name", "like", `%${list_search.value.trim()}%`],
					["supplier", "like", `%${list_search.value.trim()}%`],
					["reference_number", "like", `%${list_search.value.trim()}%`],
					["file_name", "like", `%${list_search.value.trim()}%`],
			  ]
			: undefined;
		rows.value =
			(await frappe.xcall("frappe.client.get_list", {
				doctype: DOCTYPE,
				filters,
				or_filters,
				fields: ["name", "mvt", "supplier", "posting_date", "reference_number", "file_name", "status", "ocr_status", "entry_status", "entry_doctype", "entry"],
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

const doc = reactive({
	name: "", mvt: "", journal: "AC", entreprise: "", exercice: "",
	supplier: "", posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
	transfer_date: "", reference_number: "", file_name: "", attachment: "",
	status: "Pending", ocr_status: "Non traite", entry_status: "Non saisie",
	entry_doctype: "", entry: "", description: "",
});

const bulk = reactive({
	search: "",
	op_filter: "ALL",
	lines: [],
});

const visible_bulk = computed(() => {
	const q = bulk.search.trim().toLowerCase();
	return bulk.lines.filter((r) =>
		(bulk.op_filter === "ALL" || r.op === bulk.op_filter) &&
		(!q || [r.code, r.name, r.ref].filter(Boolean).join(" ").toLowerCase().includes(q))
	);
});

const bulk_totals = computed(() => {
	const list = visible_bulk.value;
	const rs_count = list.filter((r) => r.op !== "Avoir" && flt(r.ttc) >= 1000).length;
	const avoir_count = list.filter((r) => r.op === "Avoir").length;
	const net_ht = round3(list.reduce((s, r) => s + (r.op === "Avoir" ? -Math.abs(flt(r.net)) : flt(r.net)), 0));
	const tva = round3(list.reduce((s, r) => s + (r.op === "Avoir" ? -Math.abs(flt(r.tva)) : flt(r.tva)), 0));
	const ttc = round3(list.reduce((s, r) => s + (r.op === "Avoir" ? -Math.abs(flt(r.ttc)) : flt(r.ttc)), 0));
	return { rs_count, avoir_count, net_ht, tva, ttc };
});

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

const schema_fields = ref([
	{ field: "skip_subtotals", label: "Filtrer sous-totaux", type: "Filter", anchor: "Ignorer Total Pour / Grand Total", rule: "Exclure lignes agrégées" },
	{ field: "supplier_code", label: "Fournisseur (401*)", type: "Data", anchor: "Code 401* | Raison sociale", rule: "Associer au Supplier ERPNext" },
	{ field: "operation", label: "Opération", type: "Select", anchor: "Facture ou Avoir", rule: "Signe négatif conservé sur Avoir" },
	{ field: "reference", label: "N° Facture", type: "Data", anchor: "Réf. pièce fournisseur", rule: "Clé de déduplication" },
	{ field: "net_ht / tva / ttc", label: "Montants (TND)", type: "Currency", anchor: "3 décimales exactes", rule: "Recalculer depuis les lignes" },
	{ field: "rs_eligible", label: "Contrôle RS 1%", type: "Check", anchor: "Facture TTC ≥ 1 000,000 TND", rule: "Flag automatique RS Achat" },
]);

const prompt_text = `Tu es un extracteur comptable tunisien spécialisé dans les relevés / journaux d'ACHAT en masse (Releve Achat).
1. Ignore strictement les lignes "Total Pour" et "Grand Total".
2. Identifie supplier_code (401*), supplier_name, operation ("Facture" ou "Avoir"), reference, date, net_ht, tva_pct, tva_deductible, ttc.
3. Flagge rs_eligible = true pour toute Facture TTC >= 1000.000 TND.`;

const json_text = computed(() => JSON.stringify({ doctype: DOCTYPE, name: doc.name || null, supplier: doc.supplier, posting_date: doc.posting_date, reference_number: doc.reference_number, rows: bulk.lines }, null, 2));

const ra_preview_lines = computed(() => {
	const fac = visible_bulk.value.filter((r) => r.op !== "Avoir");
	const avo = visible_bulk.value.filter((r) => r.op === "Avoir");
	const facNet = round3(fac.reduce((s, r) => s + flt(r.net), 0));
	const facTva = round3(fac.reduce((s, r) => s + flt(r.tva), 0));
	const facTtc = round3(fac.reduce((s, r) => s + flt(r.ttc), 0));
	const timbre = Math.max(0, round3(facTtc - facNet - facTva));
	const avoNet = round3(avo.reduce((s, r) => s + Math.abs(flt(r.net)), 0));
	const avoTva = round3(avo.reduce((s, r) => s + Math.abs(flt(r.tva)), 0));
	const avoTtc = round3(avo.reduce((s, r) => s + Math.abs(flt(r.ttc)), 0));
	const out = [];
	if (facNet) out.push({ account: "607000 · Achats marchandises", libelle: "HT Factures", debit: facNet, credit: 0 });
	if (facTva) out.push({ account: "436660 · TVA déductible", libelle: "TVA Factures", debit: facTva, credit: 0 });
	if (timbre) out.push({ account: "665400 · Timbre fiscal", libelle: "Timbres déduits", debit: timbre, credit: 0 });
	if (facTtc) out.push({ account: `401* · ${doc.supplier || "Fournisseurs"} (Factures)`, libelle: "TTC à payer", debit: 0, credit: facTtc, tone: "accent" });
	if (avoTtc) out.push({ account: `401* · ${doc.supplier || "Fournisseurs"} (Avoirs)`, libelle: "Déduction avoirs", debit: avoTtc, credit: 0, tone: "danger" });
	if (avoNet) out.push({ account: "609000 · RRR obtenus (Avoirs)", libelle: "HT Avoirs", debit: 0, credit: avoNet, tone: "danger" });
	if (avoTva) out.push({ account: "436660 · TVA régularisée", libelle: "TVA Avoirs", debit: 0, credit: avoTva, tone: "danger" });
	return out;
});

const ra_prechecks = computed(() => [
	{ label: __("Factures ≥ 1 000 TND TTC (vérifier RS Achat)"), value: `${bulk_totals.value.rs_count} ${__("pièce(s)")}`, tone: bulk_totals.value.rs_count ? "warn" : "ok" },
	{ label: __("Avoirs à lettrer en déduction"), value: `${bulk_totals.value.avoir_count} ${__("pièce(s)")}`, tone: bulk_totals.value.avoir_count ? "danger" : "ok" },
]);

function reset_doc() {
	const ctx = context_obj() || {};
	Object.assign(doc, {
		name: "", mvt: "", journal: "AC", entreprise: ctx.entreprise || "", exercice: ctx.exercice || "",
		supplier: "", posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
		transfer_date: "", reference_number: "", file_name: "", attachment: "",
		status: "Pending", ocr_status: "Non traite", entry_status: "Non saisie",
		entry_doctype: "", entry: "", description: "",
	});
	bulk.lines = [];
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	Object.assign(doc, {
		name: d.name, mvt: d.mvt || "", journal: d.journal || "AC", entreprise: d.entreprise || "", exercice: d.exercice || "",
		supplier: d.supplier || "", posting_date: d.posting_date || "", transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "", file_name: d.file_name || "", attachment: d.attachment || "",
		status: d.status || "Pending", ocr_status: d.ocr_status || "Non traite", entry_status: d.entry_status || "Non saisie",
		entry_doctype: d.entry_doctype || "", entry: d.entry || "", description: d.description || "",
	});
	mode.value = view_mode;
	active_tab.value = "form";
	update_title();
	nextTick(sync_desk_buttons);
}

function open_new() { reset_doc(); mode.value = "creation"; active_tab.value = "form"; update_title(); nextTick(sync_desk_buttons); }
function back_to_list() { mode.value = "list"; update_title(); nextTick(sync_desk_buttons); load_list(); }

async function save_doc() {
	if (!doc.supplier) { toast(__("Sélectionnez un fournisseur."), "orange"); return; }
	const ctx = context_obj() || {};
	const payload = {
		doctype: DOCTYPE,
		entreprise: doc.entreprise || ctx.entreprise,
		exercice: doc.exercice || ctx.exercice,
		supplier: doc.supplier,
		posting_date: doc.posting_date,
		transfer_date: doc.transfer_date || null,
		reference_number: doc.reference_number,
		attachment: doc.attachment,
		status: doc.status,
		description: doc.description,
	};
	const saved = doc.name
		? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
		: await frappe.xcall("frappe.client.insert", { doc: payload });
	toast(__("Relevé Achat enregistré."), "green");
	await open_doc(saved.name, "modify");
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
	const t = bulk_totals.value;
	toast(__("Contrôle AC : Net HT {0} · TVA {1} · TTC {2} TND", [fmt3(t.net_ht), fmt3(t.tva), fmt3(t.ttc)]), "blue");
}
function open_entry_action(name) { window.erpnext?.facturation?.open_entry?.(DOCTYPE, name || doc.name); }
function view_entry_action() { window.erpnext?.facturation?.view_entry?.({ entry_doctype: doc.entry_doctype, entry: doc.entry }); }

function get_desk_page() { return window.frappe?.get_current_page?.() || window.cur_page?.page?.page || null; }
function clear_desk_buttons() { const p = get_desk_page(); if (!p) return; p.clear_actions?.(); p.clear_inner_toolbar?.(); }
function sync_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	if (!has_context.value) return;
	if (mode.value === "list") {
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouveau Relevé Achat"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => { show_viewer.value = !show_viewer.value; nextTick(sync_desk_buttons); });
	p.add_inner_button(__("Verify Math"), () => verify_math());
	if (doc.name && !doc.entry) p.add_inner_button(__("Saisie écriture"), () => open_entry_action(doc.name));
	else if (doc.entry) p.add_inner_button(__("Voir l'écriture"), () => view_entry_action());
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
	window.$(document).on("axeane-context-changed.ra-island", () => { update_title(); load_list(); });
	window.$(document).on("page-change.ra-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.ra-island");
	window.$(document).off("page-change.ra-island");
});
</script>

<template>
	<div class="ra-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">{{ render_error }}</div>
		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}</div>
		</div>

		<!-- LIST MODE -->
		<template v-else-if="mode === 'list'">
			<div class="bg-white border-b border-gray-200 px-4 py-2.5 flex items-center gap-2 flex-wrap shrink-0 text-xs">
				<input v-model="list_search" type="text" class="ra-input !w-64 !py-1.5" :placeholder="__('Rechercher N°, fournisseur, réf, fichier…')" @keyup.enter="page = 1; load_list()" />
				<select v-model="list_status" class="ra-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Statut : Tous") }}</option>
					<option value="Pending">Pending</option>
					<option value="Processed">Processed</option>
					<option value="Rejected">Rejected</option>
				</select>
				<span class="ml-auto text-gray-500 font-mono">{{ total_count }} {{ __("relevé(s)") }}</span>
			</div>
			<div class="flex-1 min-h-0 overflow-auto p-4">
				<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
					<table class="w-full text-left border-collapse text-xs">
						<thead>
							<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
								<th class="px-4 py-2.5">{{ __("Document") }}</th>
								<th class="px-4 py-2.5">{{ __("Fournisseur (401*)") }}</th>
								<th class="px-4 py-2.5">{{ __("Fichier / Réf.") }}</th>
								<th class="px-4 py-2.5">{{ __("Date") }}</th>
								<th class="px-4 py-2.5">{{ __("OCR") }}</th>
								<th class="px-4 py-2.5">{{ __("Écriture") }}</th>
								<th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-gray-100">
							<tr v-if="list_loading"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td></tr>
							<tr v-else-if="!rows.length"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Aucun Relevé Achat pour ce contexte.") }}</td></tr>
							<tr v-for="r in rows" :key="r.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_doc(r.name, 'inspect')">
								<td class="px-4 py-2.5 font-mono font-semibold text-[#2490ef]">{{ r.name }}</td>
								<td class="px-4 py-2.5 font-medium text-gray-900">{{ r.supplier || "—" }}</td>
								<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.file_name || r.reference_number || "—" }}</td>
								<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.posting_date || "—" }}</td>
								<td class="px-4 py-2.5"><span class="px-2 py-0.5 rounded-full text-[10.5px] border bg-gray-50 text-gray-700 border-gray-200">{{ r.ocr_status || "Non traite" }}</span></td>
								<td class="px-4 py-2.5"><span class="px-2 py-0.5 rounded-full text-[10.5px] border" :class="r.entry_status === 'Comptabilisee' ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-gray-50 text-gray-600 border-gray-200'">{{ r.entry_status || "Non saisie" }}</span></td>
								<td class="px-4 py-2.5 text-right" @click.stop>
									<button type="button" class="px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-xs font-medium" @click="open_doc(r.name, 'modify')">{{ __("Modifier") }}</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- SPLIT-VIEW STUDIO -->
		<template v-else>
			<main class="flex-1 min-h-0 grid" :class="show_viewer ? 'grid-cols-1 lg:grid-cols-12' : 'grid-cols-1'">
				<section v-show="show_viewer" class="lg:col-span-5 min-h-0 border-r border-gray-200 bg-white overflow-hidden flex flex-col">
					<FacturePdfViewer
						:attachment-url="doc.attachment"
						:boxes="[]"
						:active-field="active_field"
						:readonly="is_readonly"
						:doctype="DOCTYPE"
						:docname="doc.name"
						@uploaded="(u) => { doc.attachment = u; doc.file_name = (u || '').split('/').pop(); }"
					/>
				</section>

				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<div class="bg-white border-b border-gray-200 px-3 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'form'">{{ __("Lignes extraites") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'schema'">{{ __("Structure & VLM") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'json'">{{ __("JSON & Prompt") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'od'">{{ __("Écriture & Lettrage") }}</button>
						</div>
						<span v-if="doc.mvt" class="font-mono text-[10.5px] text-gray-400">{{ doc.mvt }}</span>
					</div>

					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-5 space-y-4">
						<!-- TAB 1: BULK FORM -->
						<div v-show="active_tab === 'form'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
								<div class="relative">
									<label class="ra-label">{{ __("Fournisseur (401*)") }} *</label>
									<input v-model="doc.supplier" type="text" class="ra-input font-medium" :disabled="is_readonly" :placeholder="__('Rechercher un fournisseur…')" @focus="supplier_dropdown = true; search_suppliers(doc.supplier || '')" @input="search_suppliers(doc.supplier || '')" @blur="setTimeout(() => supplier_dropdown = false, 160)" />
									<div v-if="supplier_dropdown && supplier_options.length" class="absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
										<button v-for="opt in supplier_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex justify-between" @mousedown.prevent="doc.supplier = opt.name; supplier_dropdown = false">
											<span class="truncate font-medium">{{ opt.supplier_name || opt.name }}</span>
											<span class="font-mono text-[10px] text-gray-400">{{ opt.name }}</span>
										</button>
									</div>
								</div>
								<div><label class="ra-label">{{ __("Référence") }}</label><input v-model="doc.reference_number" type="text" class="ra-input font-mono" :disabled="is_readonly" /></div>
								<div><label class="ra-label">{{ __("Date pièce") }} *</label><input v-model="doc.posting_date" type="date" class="ra-input font-mono" :disabled="is_readonly" /></div>
								<div><label class="ra-label">{{ __("Date transfert") }}</label><input v-model="doc.transfer_date" type="date" class="ra-input font-mono" :disabled="is_readonly" /></div>
								<div>
									<label class="ra-label">{{ __("Statut") }}</label>
									<select v-model="doc.status" class="ra-input" :disabled="is_readonly">
										<option value="Pending">Pending</option><option value="Processed">Processed</option><option value="Rejected">Rejected</option>
									</select>
								</div>
								<div><label class="ra-label">{{ __("Description") }}</label><input v-model="doc.description" type="text" class="ra-input" :disabled="is_readonly" /></div>
							</div>

							<!-- Bulk KPI Strip -->
							<div class="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
								<div class="bg-white border border-gray-200 rounded-xl p-3"><span class="text-[10.5px] text-gray-500">Lignes actives</span><div class="font-mono text-sm font-bold mt-0.5">{{ visible_bulk.length }}</div></div>
								<div class="bg-white border border-gray-200 rounded-xl p-3"><span class="text-[10.5px] text-gray-500">Total Net HT</span><div class="font-mono text-sm font-bold mt-0.5">{{ fmt3(bulk_totals.net_ht) }}</div></div>
								<div class="bg-white border border-gray-200 rounded-xl p-3"><span class="text-[10.5px] text-gray-500">TVA Déd.</span><div class="font-mono text-sm font-bold text-blue-700 mt-0.5">{{ fmt3(bulk_totals.tva) }}</div></div>
								<div class="bg-white border border-amber-200 rounded-xl p-3"><span class="text-[10.5px] text-amber-800">Éligibles RS (≥ 1 000)</span><div class="font-mono text-sm font-bold text-amber-900 mt-0.5">{{ bulk_totals.rs_count }} pièce(s)</div></div>
							</div>

							<!-- Bulk Lines Table -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex flex-wrap items-center justify-between gap-2">
									<div class="flex items-center gap-2 flex-1">
										<input v-model="bulk.search" type="text" class="ra-input !h-8 !max-w-[200px] text-xs" :placeholder="__('Filtrer fournisseur, réf…')" />
										<select v-model="bulk.op_filter" class="ra-input !h-8 !w-auto text-xs">
											<option value="ALL">Toutes opérations</option>
											<option value="Facture">Factures</option>
											<option value="Avoir">Avoirs (−)</option>
										</select>
									</div>
									<button type="button" class="px-2.5 py-1 rounded bg-gray-900 text-white text-[11px] font-semibold" @click="bulk.lines.unshift({ code: '', name: '', op: 'Facture', ref: '', date: doc.posting_date, net: 0, tvaPct: 19, tva: 0, ttc: 0 })">+ {{ __("Ajouter ligne") }}</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[680px]">
										<thead>
											<tr class="border-b border-gray-200 text-[10.5px] uppercase text-gray-500">
												<th class="px-3 py-2">Code</th><th class="px-2 py-2">Fournisseur</th><th class="px-2 py-2">Opér.</th><th class="px-2 py-2">Réf.</th>
												<th class="px-2 py-2 text-right">Net HT</th><th class="px-2 py-2 text-right">TVA</th><th class="px-2 py-2 text-right">TTC</th><th class="px-2 py-2 text-center">RS?</th><th class="px-2 py-2"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!visible_bulk.length"><td colspan="9" class="px-3 py-6 text-center text-gray-400">{{ __("Aucune ligne extraite. Déposez un relevé PDF/XLSX ou ajoutez une ligne.") }}</td></tr>
											<tr v-for="(l, idx) in visible_bulk" :key="idx">
												<td class="px-2 py-1.5"><input v-model="l.code" type="text" class="ra-cell font-mono" /></td>
												<td class="px-2 py-1.5"><input v-model="l.name" type="text" class="ra-cell" /></td>
												<td class="px-2 py-1.5"><select v-model="l.op" class="ra-cell"><option value="Facture">Facture</option><option value="Avoir">Avoir</option></select></td>
												<td class="px-2 py-1.5"><input v-model="l.ref" type="text" class="ra-cell font-mono" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.net" type="number" step="0.001" class="ra-cell font-mono text-right" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.tva" type="number" step="0.001" class="ra-cell font-mono text-right" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.ttc" type="number" step="0.001" class="ra-cell font-mono text-right" /></td>
												<td class="px-2 py-1.5 text-center"><span v-if="l.op !== 'Avoir' && flt(l.ttc) >= 1000" class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-bold">RS 1%</span><span v-else class="text-gray-300">—</span></td>
												<td class="px-2 py-1.5 text-center"><button type="button" class="text-gray-400 hover:text-red-600" @click="bulk.lines.splice(bulk.lines.indexOf(l), 1)">✕</button></td>
											</tr>
										</tbody>
									</table>
								</div>
							</div>
						</div>

						<!-- TAB 2: SCHEMA -->
						<div v-show="active_tab === 'schema'" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
							<table class="w-full text-left border-collapse text-xs">
								<thead><tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase text-gray-500"><th class="py-2 px-3">Field</th><th class="py-2 px-2">Label</th><th class="py-2 px-2">Type</th><th class="py-2 px-2">Anchor</th><th class="py-2 px-3">Rule</th></tr></thead>
								<tbody class="divide-y divide-gray-100">
									<tr v-for="s in schema_fields" :key="s.field"><td class="py-2 px-3 font-mono text-blue-700">{{ s.field }}</td><td class="py-2 px-2 font-medium">{{ s.label }}</td><td class="py-2 px-2 font-mono">{{ s.type }}</td><td class="py-2 px-2 text-gray-600">{{ s.anchor }}</td><td class="py-2 px-3 font-mono text-emerald-700">{{ s.rule }}</td></tr>
								</tbody>
							</table>
						</div>

						<!-- TAB 3: JSON & PROMPT -->
						<div v-show="active_tab === 'json'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden"><div class="px-4 py-2.5 bg-gray-50 border-b flex justify-between"><span class="text-xs font-semibold">JSON Output</span><button type="button" class="text-[11px] px-2.5 py-1 rounded border bg-white" @click="copy_text(json_text, 'JSON')">Copy JSON</button></div><pre class="p-4 text-[11.5px] font-mono overflow-x-auto m-0">{{ json_text }}</pre></div>
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden"><div class="px-4 py-2.5 bg-gray-50 border-b flex justify-between"><span class="text-xs font-semibold">VLM / OCR Prompt</span><button type="button" class="text-[11px] px-2.5 py-1 rounded border bg-white" @click="copy_text(prompt_text, 'Prompt')">Copy Prompt</button></div><pre class="p-4 text-[11.5px] font-mono whitespace-pre-wrap m-0">{{ prompt_text }}</pre></div>
						</div>

						<!-- TAB 4: ÉCRITURE & LETTRAGE -->
						<div v-show="active_tab === 'od'">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="AC"
								tiers-title="Fournisseurs (401*)"
								:preview-lines="ra_preview_lines"
								:prechecks="ra_prechecks"
								:reload-key="doc.entry_status + '-' + (doc.entry || '')"
								@open-entry="open_entry_action"
								@view-entry="view_entry_action"
							/>
						</div>
					</div>
				</section>
			</main>
		</template>
	</div>
</template>

<style scoped>
.ra-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.ra-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 10px; font-size: 13px; color: #111827; }
.ra-input:focus { outline: none; background: #fff; border-color: #2490ef; }
.ra-label { display: flex; font-size: 11.5px; font-weight: 500; color: #4b5563; margin-bottom: 4px; }
.ra-cell { width: 100%; background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 5px; font-size: 11.5px; }
.ra-cell:focus { outline: none; background: #fff; border-color: #2490ef; }

.ra-island.is-dark, :global([data-theme="dark"] .ra-island) { background: #171717 !important; color: #f3f3f3 !important; }
.ra-island.is-dark .bg-white, :global([data-theme="dark"] .ra-island .bg-white) { background-color: #1f1f1f !important; }
.ra-island.is-dark .bg-gray-50, .ra-island.is-dark .bg-\[\#f8f9fb\],
:global([data-theme="dark"] .ra-island .bg-gray-50), :global([data-theme="dark"] .ra-island .bg-\[\#f8f9fb\]) { background-color: #1a1a1a !important; }
.ra-island.is-dark .border-gray-200, .ra-island.is-dark .border-gray-100,
:global([data-theme="dark"] .ra-island .border-gray-200), :global([data-theme="dark"] .ra-island .border-gray-100) { border-color: #383838 !important; }
.ra-island.is-dark .text-gray-900, .ra-island.is-dark .text-gray-800,
:global([data-theme="dark"] .ra-island .text-gray-900), :global([data-theme="dark"] .ra-island .text-gray-800) { color: #f3f3f3 !important; }
.ra-island.is-dark .text-gray-600, .ra-island.is-dark .text-gray-500, .ra-island.is-dark .ra-label,
:global([data-theme="dark"] .ra-island .text-gray-600), :global([data-theme="dark"] .ra-island .text-gray-500), :global([data-theme="dark"] .ra-island .ra-label) { color: #a3a3a3 !important; }
.ra-island.is-dark .ra-input, :global([data-theme="dark"] .ra-island .ra-input) { background: #262626 !important; color: #f3f3f3 !important; border-color: #383838 !important; }
</style>

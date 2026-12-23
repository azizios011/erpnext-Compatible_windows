<!-- Releve Vente — Frappe UI split-view island page for bulk sales imports
     (Journal VT), backed by Releve Vente + real Releve Vente Detail records
     via ecriture_lettrage_api.py. Native Frappe Desk header only, Espresso dark
     mode, subtotal/### warning, and Écriture & Lettrage tab. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";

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
			? [["name", "like", `%${list_search.value.trim()}%`], ["reference_number", "like", `%${list_search.value.trim()}%`], ["file_name", "like", `%${list_search.value.trim()}%`]]
			: undefined;
		rows.value =
			(await frappe.xcall("frappe.client.get_list", {
				doctype: DOCTYPE,
				filters,
				or_filters,
				fields: ["name", "mvt", "posting_date", "reference_number", "file_name", "status", "ocr_status", "entry_status", "entry_doctype", "entry"],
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
	name: "", mvt: "", journal: "VT", entreprise: "", exercice: "",
	posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
	transfer_date: "", reference_number: "", file_name: "", attachment: "",
	status: "Pending", ocr_status: "Non traite", entry_status: "Non saisie",
	entry_doctype: "", entry: "", description: "",
});

const details = reactive({
	search: "",
	op_filter: "ALL",
	rows: [],
});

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

const schema_fields = ref([
	{ field: "skip_subtotals", label: "Filtrer sous-totaux", type: "Filter", anchor: "Ignorer Total Pour / Grand Total", rule: "Exclure lignes agrégées" },
	{ field: "client_code / client_name", label: "Client (411*)", type: "Data", anchor: "Séparer colonne Client sur '|'", rule: "Code client + raison sociale" },
	{ field: "operation", label: "Opération", type: "Data", anchor: "Facture (+) ou Avoir (−)", rule: "Signe négatif conservé sur HT/TVA" },
	{ field: "reference", label: "Référence", type: "Data", anchor: "FCxxxxxx/2026 ou ACxxxxxx/2026", rule: "Multi-lignes possibles si multi-TVA" },
	{ field: "tot_net_ht / tva / ttc", label: "Montants (TND)", type: "Currency", anchor: "Recalculer si ### sur Grand Total PDF", rule: "net_ht = ht − remise" },
]);

const prompt_text = `Tu es un extracteur comptable tunisien spécialisé dans les journaux de vente en masse (Releve Vente exporté depuis Excel).
1. Ignore strictement toutes les lignes "Total Pour ..." et "Grand Total".
2. Sépare Client sur "|" en client_code et client_name.
3. Conserve le signe négatif sur HT, Remise, Net HT et TVA pour les lignes "Avoir".
4. Ne te fie pas aux "#########" en bas de page : recalcule les totaux depuis les lignes extraites.`;

const json_text = computed(() => JSON.stringify({ doctype: DOCTYPE, name: doc.name || null, posting_date: doc.posting_date, reference_number: doc.reference_number, rows: details.rows }, null, 2));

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
	const out = [];
	if (facTtc) out.push({ account: "411* · Clients (Factures)", libelle: "Ventes consolidées", debit: facTtc, credit: 0, tone: "accent" });
	if (facNet) out.push({ account: "707000 · Ventes de marchandises", libelle: "HT Factures", debit: 0, credit: facNet });
	if (facTva) out.push({ account: "436710 · TVA collectée", libelle: "TVA Factures", debit: 0, credit: facTva });
	if (timbre) out.push({ account: "437100 · Timbre fiscal", libelle: "Timbres (TTC−HT−TVA)", debit: 0, credit: timbre });
	if (avoNet) out.push({ account: "709000 · Rabais / Avoirs accordés", libelle: "Avoirs (HT)", debit: avoNet, credit: 0, tone: "danger" });
	if (avoTva) out.push({ account: "436710 · TVA sur Avoirs", libelle: "TVA régularisée", debit: avoTva, credit: 0, tone: "danger" });
	if (avoTtc) out.push({ account: "411* · Clients (Avoirs)", libelle: "Déduction clients", debit: 0, credit: avoTtc, tone: "danger" });
	return out;
});

const rv_prechecks = computed(() => [
	{ label: __("Comptes clients touchés (411*)"), value: `${details_totals.value.clients} ${__("tiers")}`, tone: "accent" },
	{ label: __("Factures à lettrer"), value: `${details_totals.value.factures} ${__("pièce(s)")}`, tone: "ok" },
	{ label: __("Avoirs à imputer"), value: `${details_totals.value.avoirs} ${__("pièce(s)")}`, tone: details_totals.value.avoirs ? "danger" : "ok" },
]);

function reset_doc() {
	const ctx = context_obj() || {};
	Object.assign(doc, {
		name: "", mvt: "", journal: "VT", entreprise: ctx.entreprise || "", exercice: ctx.exercice || "",
		posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
		transfer_date: "", reference_number: "", file_name: "", attachment: "",
		status: "Pending", ocr_status: "Non traite", entry_status: "Non saisie",
		entry_doctype: "", entry: "", description: "",
	});
	details.rows = [];
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	Object.assign(doc, {
		name: d.name, mvt: d.mvt || "", journal: d.journal || "VT", entreprise: d.entreprise || "", exercice: d.exercice || "",
		posting_date: d.posting_date || "", transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "", file_name: d.file_name || "", attachment: d.attachment || "",
		status: d.status || "Pending", ocr_status: d.ocr_status || "Non traite", entry_status: d.entry_status || "Non saisie",
		entry_doctype: d.entry_doctype || "", entry: d.entry || "", description: d.description || "",
	});
	const det = (await frappe.xcall(EL_API + "get_releve_vente_details", { name: d.name })) || {};
	details.rows = det.rows || [];
	mode.value = view_mode;
	active_tab.value = "form";
	update_title();
	nextTick(sync_desk_buttons);
}

function open_new() { reset_doc(); mode.value = "creation"; active_tab.value = "form"; update_title(); nextTick(sync_desk_buttons); }
function back_to_list() { mode.value = "list"; update_title(); nextTick(sync_desk_buttons); load_list(); }

async function save_doc() {
	const ctx = context_obj() || {};
	const payload = {
		doctype: DOCTYPE,
		entreprise: doc.entreprise || ctx.entreprise,
		exercice: doc.exercice || ctx.exercice,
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
	if (details.rows.length) {
		await frappe.xcall(EL_API + "save_releve_vente_details", { name: saved.name, rows: details.rows });
	}
	toast(__("Relevé Vente enregistré."), "green");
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
	const t = details_totals.value;
	toast(__("Contrôle VT : Net HT {0} · TVA {1} · TTC {2} TND", [fmt3(t.net_ht), fmt3(t.tva), fmt3(t.ttc)]), "blue");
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
		p.set_primary_action(__("Nouveau Relevé Vente"), () => open_new());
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

		<!-- LIST MODE -->
		<template v-else-if="mode === 'list'">
			<div class="bg-white border-b border-gray-200 px-4 py-2.5 flex items-center gap-2 flex-wrap shrink-0 text-xs">
				<input v-model="list_search" type="text" class="rv-input !w-64 !py-1.5" :placeholder="__('Rechercher N°, réf, fichier…')" @keyup.enter="page = 1; load_list()" />
				<select v-model="list_status" class="rv-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Statut : Tous") }}</option>
					<option value="Pending">Pending</option><option value="Processed">Processed</option><option value="Rejected">Rejected</option>
				</select>
				<span class="ml-auto text-gray-500 font-mono">{{ total_count }} {{ __("relevé(s)") }}</span>
			</div>
			<div class="flex-1 min-h-0 overflow-auto p-4">
				<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
					<table class="w-full text-left border-collapse text-xs">
						<thead>
							<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
								<th class="px-4 py-2.5">{{ __("Document") }}</th><th class="px-4 py-2.5">{{ __("Fichier / Réf.") }}</th><th class="px-4 py-2.5">{{ __("Date") }}</th>
								<th class="px-4 py-2.5">{{ __("OCR") }}</th><th class="px-4 py-2.5">{{ __("Écriture") }}</th><th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-gray-100">
							<tr v-if="list_loading"><td colspan="6" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td></tr>
							<tr v-else-if="!rows.length"><td colspan="6" class="px-4 py-10 text-center text-gray-400">{{ __("Aucun Relevé Vente pour ce contexte.") }}</td></tr>
							<tr v-for="r in rows" :key="r.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_doc(r.name, 'inspect')">
								<td class="px-4 py-2.5 font-mono font-semibold text-[#2490ef]">{{ r.name }}</td>
								<td class="px-4 py-2.5 font-mono text-gray-700">{{ r.file_name || r.reference_number || "—" }}</td>
								<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.posting_date || "—" }}</td>
								<td class="px-4 py-2.5"><span class="px-2 py-0.5 rounded-full text-[10.5px] border bg-gray-50 text-gray-700 border-gray-200">{{ r.ocr_status || "Non traite" }}</span></td>
								<td class="px-4 py-2.5"><span class="px-2 py-0.5 rounded-full text-[10.5px] border" :class="r.entry_status === 'Comptabilisee' ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-gray-50 text-gray-600 border-gray-200'">{{ r.entry_status || "Non saisie" }}</span></td>
								<td class="px-4 py-2.5 text-right" @click.stop><button type="button" class="px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-xs font-medium" @click="open_doc(r.name, 'modify')">{{ __("Modifier") }}</button></td>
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
					<FacturePdfViewer :attachment-url="doc.attachment" :boxes="[]" :active-field="active_field" :readonly="is_readonly" :doctype="DOCTYPE" :docname="doc.name" @uploaded="(u) => { doc.attachment = u; doc.file_name = (u || '').split('/').pop(); }" />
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
						<!-- TAB 1: BULK DETAILS -->
						<div v-show="active_tab === 'form'" class="space-y-4">
							<div class="rounded-xl bg-amber-50/70 border border-amber-200 px-3.5 py-2 text-xs text-amber-900">
								<strong>{{ __("Contrôle import PDF") }} :</strong> {{ __("les sous-totaux 'Total Pour' sont exclus et les totaux sont recalculés depuis les lignes extraites (même si '#########' apparaît en bas de PDF).") }}
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
								<div><label class="rv-label">{{ __("Référence") }}</label><input v-model="doc.reference_number" type="text" class="rv-input font-mono" :disabled="is_readonly" /></div>
								<div><label class="rv-label">{{ __("Date pièce") }} *</label><input v-model="doc.posting_date" type="date" class="rv-input font-mono" :disabled="is_readonly" /></div>
								<div>
									<label class="rv-label">{{ __("Statut") }}</label>
									<select v-model="doc.status" class="rv-input" :disabled="is_readonly">
										<option value="Pending">Pending</option><option value="Processed">Processed</option><option value="Rejected">Rejected</option>
									</select>
								</div>
								<div><label class="rv-label">{{ __("Description") }}</label><input v-model="doc.description" type="text" class="rv-input" :disabled="is_readonly" /></div>
							</div>

							<div class="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
								<div class="bg-white border border-gray-200 rounded-xl p-3"><span class="text-[10.5px] text-gray-500">Lignes</span><div class="font-mono text-sm font-bold mt-0.5">{{ visible_details.length }}</div></div>
								<div class="bg-white border border-gray-200 rounded-xl p-3"><span class="text-[10.5px] text-gray-500">Net HT</span><div class="font-mono text-sm font-bold mt-0.5">{{ fmt3(details_totals.net_ht) }}</div></div>
								<div class="bg-white border border-gray-200 rounded-xl p-3"><span class="text-[10.5px] text-gray-500">TVA Collectée</span><div class="font-mono text-sm font-bold text-blue-700 mt-0.5">{{ fmt3(details_totals.tva) }}</div></div>
								<div class="bg-white border border-gray-200 rounded-xl p-3"><span class="text-[10.5px] text-gray-500">Total TTC</span><div class="font-mono text-sm font-bold text-emerald-700 mt-0.5">{{ fmt3(details_totals.ttc) }}</div></div>
							</div>

							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex flex-wrap items-center justify-between gap-2">
									<div class="flex items-center gap-2 flex-1">
										<input v-model="details.search" type="text" class="rv-input !h-8 !max-w-[200px] text-xs" :placeholder="__('Filtrer client, code, réf…')" />
										<select v-model="details.op_filter" class="rv-input !h-8 !w-auto text-xs">
											<option value="ALL">Toutes opérations</option><option value="Facture">Factures</option><option value="Avoir">Avoirs (−)</option>
										</select>
									</div>
									<button v-if="!is_readonly" type="button" class="px-2.5 py-1 rounded bg-gray-900 text-white text-[11px] font-semibold" @click="details.rows.unshift({ client_code: '', client_name: '', operation: 'Facture', reference: '', date: doc.posting_date, tot_net_ht: 0, tva_percent: 19, montant_tva: 0, ttc: 0 })">+ {{ __("Ajouter ligne") }}</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[700px]">
										<thead>
											<tr class="border-b border-gray-200 text-[10.5px] uppercase text-gray-500">
												<th class="px-3 py-2">Code Client</th><th class="px-2 py-2">Client</th><th class="px-2 py-2">Opér.</th><th class="px-2 py-2">Réf.</th>
												<th class="px-2 py-2">Date</th><th class="px-2 py-2 text-right">Net HT</th><th class="px-2 py-2 text-right">TVA%</th><th class="px-2 py-2 text-right">TVA</th><th class="px-2 py-2 text-right">TTC</th><th v-if="!is_readonly" class="px-2 py-2"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!visible_details.length"><td :colspan="is_readonly ? 9 : 10" class="px-3 py-6 text-center text-gray-400">{{ __("Aucune ligne Releve Vente Detail.") }}</td></tr>
											<tr v-for="(r, idx) in visible_details" :key="r.name || idx">
												<td class="px-2 py-1.5"><input v-model="r.client_code" type="text" class="rv-cell font-mono" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model="r.client_name" type="text" class="rv-cell" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><select v-model="r.operation" class="rv-cell" :disabled="is_readonly"><option value="Facture">Facture</option><option value="Avoir">Avoir</option></select></td>
												<td class="px-2 py-1.5"><input v-model="r.reference" type="text" class="rv-cell font-mono" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model="r.date" type="date" class="rv-cell font-mono" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model.number="r.tot_net_ht" type="number" step="0.001" class="rv-cell font-mono text-right" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model.number="r.tva_percent" type="number" step="1" class="rv-cell font-mono text-right" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model.number="r.montant_tva" type="number" step="0.001" class="rv-cell font-mono text-right" :disabled="is_readonly" /></td>
												<td class="px-2 py-1.5"><input v-model.number="r.ttc" type="number" step="0.001" class="rv-cell font-mono text-right" :disabled="is_readonly" /></td>
												<td v-if="!is_readonly" class="px-2 py-1.5 text-center"><button type="button" class="text-gray-400 hover:text-red-600" @click="details.rows.splice(details.rows.indexOf(r), 1)">✕</button></td>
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
								journal-label="VT"
								tiers-title="Clients (411*)"
								:preview-lines="rv_preview_lines"
								:prechecks="rv_prechecks"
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
.rv-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.rv-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 10px; font-size: 13px; color: #111827; }
.rv-input:focus { outline: none; background: #fff; border-color: #2490ef; }
.rv-label { display: flex; font-size: 11.5px; font-weight: 500; color: #4b5563; margin-bottom: 4px; }
.rv-cell { width: 100%; background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 3px 5px; font-size: 11.5px; }
.rv-cell:focus { outline: none; background: #fff; border-color: #2490ef; }

.rv-island.is-dark, :global([data-theme="dark"] .rv-island) { background: #171717 !important; color: #f3f3f3 !important; }
.rv-island.is-dark .bg-white, :global([data-theme="dark"] .rv-island .bg-white) { background-color: #1f1f1f !important; }
.rv-island.is-dark .bg-gray-50, .rv-island.is-dark .bg-\[\#f8f9fb\],
:global([data-theme="dark"] .rv-island .bg-gray-50), :global([data-theme="dark"] .rv-island .bg-\[\#f8f9fb\]) { background-color: #1a1a1a !important; }
.rv-island.is-dark .border-gray-200, .rv-island.is-dark .border-gray-100,
:global([data-theme="dark"] .rv-island .border-gray-200), :global([data-theme="dark"] .rv-island .border-gray-100) { border-color: #383838 !important; }
.rv-island.is-dark .text-gray-900, .rv-island.is-dark .text-gray-800,
:global([data-theme="dark"] .rv-island .text-gray-900), :global([data-theme="dark"] .rv-island .text-gray-800) { color: #f3f3f3 !important; }
.rv-island.is-dark .text-gray-600, .rv-island.is-dark .text-gray-500, .rv-island.is-dark .rv-label,
:global([data-theme="dark"] .rv-island .text-gray-600), :global([data-theme="dark"] .rv-island .text-gray-500), :global([data-theme="dark"] .rv-island .rv-label) { color: #a3a3a3 !important; }
.rv-island.is-dark .rv-input, :global([data-theme="dark"] .rv-island .rv-input) { background: #262626 !important; color: #f3f3f3 !important; border-color: #383838 !important; }
</style>

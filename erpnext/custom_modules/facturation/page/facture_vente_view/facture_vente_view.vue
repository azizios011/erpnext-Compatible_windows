<!-- Facture Vente — Frappe UI split-view island page.
     Follows the exact tone of facture_achat_view.vue, adapted to Vente
     (Customer 411*, Journal VT, Entreprise émettrice, TVAs collectées),
     with native Frappe Desk header only and the Écriture & Lettrage tab. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import FacturePdfViewer from "../facture_achat_view/facture_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";

const DOCTYPE = "Facture Vente";
const PAGE = "facture-vente-view";
const TITLE = "Facture Vente";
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
function toast(msg, indicator = "green") {
	frappe.show_alert({ message: msg, indicator });
}
function copy_text(txt, label) {
	navigator.clipboard?.writeText(txt).then(() => toast(__("{0} copié.", [label]), "blue"));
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

const mode = ref("list"); // list | creation | modify | inspect
const is_readonly = computed(() => mode.value === "inspect");
const show_viewer = ref(true);
const active_tab = ref("form"); // form | schema | json | od
const active_field = ref("");

// ── List state ───────────────────────────────────────────────────────────────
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
		const filters = [
			["entreprise", "=", ctx.entreprise],
			["exercice", "=", ctx.exercice],
		];
		if (list_status.value !== "all") {
			filters.push(["status", "=", list_status.value]);
		}
		const or_filters = list_search.value.trim()
			? [
					["name", "like", `%${list_search.value.trim()}%`],
					["customer", "like", `%${list_search.value.trim()}%`],
					["reference_number", "like", `%${list_search.value.trim()}%`],
					["mvt", "like", `%${list_search.value.trim()}%`],
					["file_name", "like", `%${list_search.value.trim()}%`],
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
					"posting_date",
					"reference_number",
					"file_name",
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

// ── Document & Studio Calculator State ───────────────────────────────────────
const doc = reactive({
	name: "",
	mvt: "",
	journal: "VT",
	entreprise: "",
	exercice: "",
	customer: "",
	posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
	transfer_date: "",
	reference_number: "",
	file_name: "",
	attachment: "",
	status: "Pending",
	ocr_status: "Non traite",
	entry_status: "Non saisie",
	entry_doctype: "",
	entry: "",
	description: "",
});

const studio = reactive({
	lines: [],
	timbre: 1.0,
});

const calc = computed(() => {
	let brut = 0;
	let remise = 0;
	let ht = 0;
	let tva = 0;
	for (const l of studio.lines) {
		const b = flt(l.qty) * flt(l.pu);
		const r = b * (flt(l.rem) / 100);
		const n = b - r;
		brut += b;
		remise += r;
		ht += n;
		tva += n * (flt(l.tva) / 100);
	}
	brut = round3(brut);
	remise = round3(remise);
	ht = round3(ht);
	tva = round3(tva);
	const timbre = round3(studio.timbre);
	const ttc = round3(ht + tva + timbre);
	return { brut, remise, ht, tva, timbre, ttc };
});

// ── Customer autocomplete ────────────────────────────────────────────────────
const customer_options = ref([]);
const customer_dropdown = ref(false);
let customer_timer = null;

async function search_customers(q = "") {
	const res = await frappe.xcall("frappe.client.get_list", {
		doctype: "Customer",
		filters: q ? [["customer_name", "like", `%${q}%`]] : undefined,
		fields: ["name", "customer_name"],
		order_by: "customer_name asc",
		limit_page_length: 25,
	});
	customer_options.value = res || [];
}
function on_customer_focus() {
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
	customer_dropdown.value = false;
}

// ── VLM Schema & Prompt ──────────────────────────────────────────────────────
const schema_fields = ref([
	{ field: "enterprise_name", label: "Émetteur (Entreprise)", type: "Data", required: true, anchor: "En-tête facture (MF / RC)", rule: "Correspond au contexte Entreprise" },
	{ field: "reference_number", label: "N° Facture / B.L", type: "Data", required: true, anchor: "B.L FACTURE N° / FACTURE N°", rule: "Identifiant unique facture client" },
	{ field: "posting_date", label: "Date facture", type: "Date", required: true, anchor: "DATE : JJ/MM/AAAA", rule: "YYYY-MM-DD dans l'Exercice" },
	{ field: "customer", label: "Client (411*)", type: "Link", required: true, anchor: "Client / Code client / MF", rule: "Correspond à Customer (411*)" },
	{ field: "lines", label: "Lignes Articles", type: "Table", required: true, anchor: "Code | Désignation | Qté | PU | REM% | TVA% | Net HT", rule: "sum(Net HT) == Total HT" },
	{ field: "tva", label: "TVA Collectée", type: "Currency", required: true, anchor: "Base TVA / Taux 7%-13%-19%", rule: "tva = round3(net_ht * taux / 100)" },
	{ field: "timbre_fiscal", label: "Timbre Fiscal", type: "Currency", required: true, anchor: "Timbre fiscal (défaut 1,000 TND)", rule: "1,000 TND sauf exonération" },
	{ field: "net_a_payer", label: "Net à payer TTC", type: "Currency", required: true, anchor: "TOTAL TTC / Net à payer", rule: "HT + TVA + Timbre = TTC" },
]);

const prompt_text = `Tu es un extracteur comptable tunisien expert des Factures de Vente (B.L FACTURE).
Extrais uniquement un JSON strict lié à l'entreprise émettrice :
- invoice: { number, date (YYYY-MM-DD) }
- client: { code, name, mf, address }
- lines: [{ code_art, designation, qty, pu_ht, remise_pct, tva_pct, total_ht }]
- totals: { total_brut, remise, total_ht, tva, timbre_fiscal, net_a_payer }
Vérifie : total_ht = sum(qty * pu_ht * (1 - remise_pct/100)) et net_a_payer = total_ht + tva + timbre_fiscal.`;

const json_text = computed(() =>
	JSON.stringify(
		{
			doctype: DOCTYPE,
			name: doc.name || null,
			entreprise: doc.entreprise,
			exercice: doc.exercice,
			customer: doc.customer,
			posting_date: doc.posting_date,
			reference_number: doc.reference_number,
			lines: studio.lines,
			totals: calc.value,
		},
		null,
		2
	)
);

const fv_preview_lines = computed(() => {
	const c = calc.value;
	if (c.ttc <= 0 && c.ht <= 0) return [];
	const ref_no = doc.reference_number || doc.name || "";
	const cli = doc.customer || "Client";
	const out = [{ account: `411* · ${cli}`, libelle: `Fact. Vente ${ref_no}`, debit: c.ttc, credit: 0, tone: "accent" }];
	if (c.ht) out.push({ account: "707000 · Ventes de marchandises", libelle: `Fact. Vente ${ref_no}`, debit: 0, credit: c.ht });
	if (c.tva) out.push({ account: "436710 · TVA collectée", libelle: `TVA Fact. ${ref_no}`, debit: 0, credit: c.tva });
	if (c.timbre) out.push({ account: "437100 · Timbre fiscal", libelle: `Timbre Fact. ${ref_no}`, debit: 0, credit: c.timbre });
	return out;
});

const fv_prechecks = computed(() => [
	{ label: __("Client (411*)"), value: doc.customer || __("À sélectionner"), tone: doc.customer ? "accent" : "warn" },
	{ label: __("Net à payer TTC"), value: `${fmt3(calc.value.ttc)} TND`, tone: "ok" },
]);

// ── CRUD & Actions ───────────────────────────────────────────────────────────
function reset_doc() {
	const ctx = context_obj() || {};
	Object.assign(doc, {
		name: "",
		mvt: "",
		journal: "VT",
		entreprise: ctx.entreprise || "",
		exercice: ctx.exercice || "",
		customer: "",
		posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
		transfer_date: "",
		reference_number: "",
		file_name: "",
		attachment: "",
		status: "Pending",
		ocr_status: "Non traite",
		entry_status: "Non saisie",
		entry_doctype: "",
		entry: "",
		description: "",
	});
	studio.lines = [];
	studio.timbre = 1.0;
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	Object.assign(doc, {
		name: d.name,
		mvt: d.mvt || "",
		journal: d.journal || "VT",
		entreprise: d.entreprise || "",
		exercice: d.exercice || "",
		customer: d.customer || "",
		posting_date: d.posting_date || "",
		transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "",
		file_name: d.file_name || "",
		attachment: d.attachment || "",
		status: d.status || "Pending",
		ocr_status: d.ocr_status || "Non traite",
		entry_status: d.entry_status || "Non saisie",
		entry_doctype: d.entry_doctype || "",
		entry: d.entry || "",
		description: d.description || "",
	});
	mode.value = view_mode;
	active_tab.value = "form";
	update_title();
	nextTick(sync_desk_buttons);
}

function open_new() {
	reset_doc();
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
	if (!doc.customer) {
		toast(__("Sélectionnez un client."), "orange");
		return;
	}
	const ctx = context_obj() || {};
	const payload = {
		doctype: DOCTYPE,
		entreprise: doc.entreprise || ctx.entreprise,
		exercice: doc.exercice || ctx.exercice,
		customer: doc.customer,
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
	toast(__("Facture Vente enregistrée."), "green");
	await open_doc(saved.name, "modify");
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
	toast(__("Vérifié : Brut {0} − Remise {1} = HT {2} · TTC {3} TND", [fmt3(c.brut), fmt3(c.remise), fmt3(c.ht), fmt3(c.ttc)]), "blue");
}

function open_entry_action(name) {
	window.erpnext?.facturation?.open_entry?.(DOCTYPE, name || doc.name);
}
function view_entry_action() {
	window.erpnext?.facturation?.view_entry?.({ entry_doctype: doc.entry_doctype, entry: doc.entry });
}
function on_attachment_uploaded(url) {
	doc.attachment = url;
	doc.file_name = (url || "").split("/").pop() || doc.file_name;
}

// ── Native Frappe Desk Header Buttons ────────────────────────────────────────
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
	p.add_inner_button(__("Verify Math"), () => verify_math());
	if (doc.name && !doc.entry) {
		p.add_inner_button(__("Saisie écriture"), () => open_entry_action(doc.name));
	} else if (doc.entry) {
		p.add_inner_button(__("Voir l'écriture"), () => view_entry_action());
	}
	p.add_inner_button(__("Export JSON"), () => { copy_text(json_text.value, "JSON"); active_tab.value = "json"; });
	if (doc.name && mode.value !== "inspect") {
		p.add_inner_button(__("Supprimer"), () => delete_doc());
	}
	if (mode.value === "inspect") {
		p.set_primary_action(__("Modifier"), () => { mode.value = "modify"; nextTick(sync_desk_buttons); });
	} else {
		p.set_primary_action(__("Enregistrer"), () => save_doc());
	}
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
	window.$(document).on("axeane-context-changed.fv-island", () => {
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
	<div ref="island_ref" class="fv-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">{{ render_error }}</div>

		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}</div>
		</div>

		<!-- ═══ LIST MODE ═══ -->
		<template v-else-if="mode === 'list'">
			<div class="bg-white border-b border-gray-200 px-4 py-2.5 flex items-center gap-2 flex-wrap shrink-0 text-xs">
				<input v-model="list_search" type="text" class="fv-input !w-64 !py-1.5" :placeholder="__('Rechercher N°, client, réf, fichier…')" @keyup.enter="page = 1; load_list()" />
				<select v-model="list_status" class="fv-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Statut : Tous") }}</option>
					<option value="Pending">Pending</option>
					<option value="Processed">Processed</option>
					<option value="Rejected">Rejected</option>
				</select>
				<span class="ml-auto text-gray-500 font-mono">{{ total_count }} {{ __("facture(s)") }}</span>
			</div>

			<div class="flex-1 min-h-0 overflow-auto p-4">
				<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
					<table class="w-full text-left border-collapse text-xs">
						<thead>
							<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
								<th class="px-4 py-2.5">{{ __("Document") }}</th>
								<th class="px-4 py-2.5">{{ __("Client (411*)") }}</th>
								<th class="px-4 py-2.5">{{ __("Référence") }}</th>
								<th class="px-4 py-2.5">{{ __("Date") }}</th>
								<th class="px-4 py-2.5">{{ __("OCR") }}</th>
								<th class="px-4 py-2.5">{{ __("Écriture") }}</th>
								<th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-gray-100">
							<tr v-if="list_loading"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td></tr>
							<tr v-else-if="!rows.length"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Aucune Facture Vente pour ce contexte.") }}</td></tr>
							<tr v-for="r in rows" :key="r.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_doc(r.name, 'inspect')">
								<td class="px-4 py-2.5 font-mono font-semibold text-[#2490ef]">{{ r.name }}</td>
								<td class="px-4 py-2.5 font-medium text-gray-900">{{ r.customer || "—" }}</td>
								<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.reference_number || r.file_name || "—" }}</td>
								<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.posting_date || "—" }}</td>
								<td class="px-4 py-2.5"><span class="px-2 py-0.5 rounded-full text-[10.5px] font-medium border bg-gray-50 text-gray-700 border-gray-200">{{ r.ocr_status || "Non traite" }}</span></td>
								<td class="px-4 py-2.5"><span class="px-2 py-0.5 rounded-full text-[10.5px] font-medium border" :class="r.entry_status === 'Comptabilisee' ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-gray-50 text-gray-600 border-gray-200'">{{ r.entry_status || "Non saisie" }}</span></td>
								<td class="px-4 py-2.5 text-right" @click.stop>
									<button type="button" class="px-2.5 py-1 rounded border border-gray-200 bg-white hover:bg-gray-50 text-xs font-medium" @click="open_doc(r.name, 'modify')">{{ __("Modifier") }}</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</div>
		</template>

		<!-- ═══ SPLIT-VIEW STUDIO ═══ -->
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
						@uploaded="on_attachment_uploaded"
					/>
				</section>

				<section :class="show_viewer ? 'lg:col-span-7' : 'lg:col-span-1'" class="min-h-0 bg-[#f8f9fb] flex flex-col overflow-hidden">
					<div class="bg-white border-b border-gray-200 px-3 sm:px-5 flex items-center justify-between gap-2 shrink-0">
						<div class="flex items-center gap-1 sm:gap-2 overflow-x-auto">
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'form'">{{ __("Facture Vente Fields") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'schema'">{{ __("Structure & VLM Rules") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'json'">{{ __("JSON & Prompt") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500 hover:text-gray-800'" @click="active_tab = 'od'">{{ __("Écriture & Lettrage") }}</button>
						</div>
						<div class="flex items-center gap-1.5 text-[10.5px] shrink-0">
							<span class="px-1.5 py-0.5 rounded-full border font-medium" :class="doc.ocr_status === 'Termine' ? 'text-emerald-700 bg-emerald-50 border-emerald-200' : 'text-gray-600 bg-gray-50 border-gray-200'">OCR: {{ doc.ocr_status }}</span>
							<span v-if="doc.mvt" class="font-mono text-gray-400 hidden md:inline">{{ doc.mvt }}</span>
						</div>
					</div>

					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-5 space-y-4">
						<!-- TAB 1: FORM -->
						<div v-show="active_tab === 'form'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4 space-y-3">
								<div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
									<div class="relative">
										<label class="fv-label">{{ __("Client (411*)") }} *</label>
										<input v-model="doc.customer" type="text" class="fv-input font-medium" :disabled="is_readonly" :placeholder="__('Rechercher un client…')" @focus="on_customer_focus" @input="on_customer_input" @blur="on_customer_blur" />
										<div v-if="customer_dropdown && customer_options.length" class="absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
											<button v-for="opt in customer_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex items-center justify-between gap-2" @mousedown.prevent="pick_customer(opt)">
												<span class="font-medium text-gray-900 truncate">{{ opt.customer_name || opt.name }}</span>
												<span class="font-mono text-[10px] text-gray-400">{{ opt.name }}</span>
											</button>
										</div>
									</div>
									<div>
										<label class="fv-label">{{ __("N° Facture / Référence") }}</label>
										<input v-model="doc.reference_number" type="text" class="fv-input font-mono" :disabled="is_readonly" @focus="active_field = 'reference_number'" />
									</div>
									<div>
										<label class="fv-label">{{ __("Date pièce") }} *</label>
										<input v-model="doc.posting_date" type="date" class="fv-input font-mono" :disabled="is_readonly" @focus="active_field = 'posting_date'" />
									</div>
									<div>
										<label class="fv-label">{{ __("Date transfert") }}</label>
										<input v-model="doc.transfer_date" type="date" class="fv-input font-mono" :disabled="is_readonly" />
									</div>
									<div>
										<label class="fv-label">{{ __("Statut") }}</label>
										<select v-model="doc.status" class="fv-input" :disabled="is_readonly">
											<option value="Pending">Pending</option>
											<option value="Processed">Processed</option>
											<option value="Rejected">Rejected</option>
										</select>
									</div>
									<div>
										<label class="fv-label">{{ __("Description / Notes") }}</label>
										<input v-model="doc.description" type="text" class="fv-input" :disabled="is_readonly" />
									</div>
								</div>
							</div>

							<!-- Interactive Studio Line Calculator -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">{{ __("Lignes articles & calcul fiscal (Studio)") }}</span>
									<button type="button" class="px-2.5 py-1 rounded bg-gray-900 text-white text-[11px] font-semibold" @click="studio.lines.push({ code: '', desc: '', qty: 1, pu: 0, rem: 0, tva: 19 })">+ {{ __("Ligne") }}</button>
								</div>
								<div class="overflow-x-auto">
									<table class="w-full text-left border-collapse text-xs min-w-[640px]">
										<thead>
											<tr class="border-b border-gray-200 text-[10.5px] uppercase text-gray-500">
												<th class="px-3 py-2">Code</th>
												<th class="px-3 py-2">Désignation</th>
												<th class="px-2 py-2 text-right">Qté</th>
												<th class="px-2 py-2 text-right">P.U.</th>
												<th class="px-2 py-2 text-right">REM%</th>
												<th class="px-2 py-2 text-right">TVA%</th>
												<th class="px-3 py-2 text-right">Net HT</th>
												<th class="px-2 py-2"></th>
											</tr>
										</thead>
										<tbody class="divide-y divide-gray-100">
											<tr v-if="!studio.lines.length"><td colspan="8" class="px-3 py-5 text-center text-gray-400">{{ __("Ajoutez une ligne pour simuler / vérifier les totaux HT / TVA / TTC.") }}</td></tr>
											<tr v-for="(l, idx) in studio.lines" :key="idx">
												<td class="px-2 py-1.5"><input v-model="l.code" type="text" class="fv-cell-inp font-mono" /></td>
												<td class="px-2 py-1.5"><input v-model="l.desc" type="text" class="fv-cell-inp" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.qty" type="number" step="1" class="fv-cell-inp font-mono text-right" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.pu" type="number" step="0.001" class="fv-cell-inp font-mono text-right" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.rem" type="number" step="0.5" class="fv-cell-inp font-mono text-right" /></td>
												<td class="px-2 py-1.5"><input v-model.number="l.tva" type="number" step="1" class="fv-cell-inp font-mono text-right" /></td>
												<td class="px-3 py-1.5 text-right font-mono font-semibold">{{ fmt3(flt(l.qty) * flt(l.pu) * (1 - flt(l.rem) / 100)) }}</td>
												<td class="px-2 py-1.5 text-center"><button type="button" class="text-gray-400 hover:text-red-600" @click="studio.lines.splice(idx, 1)">✕</button></td>
											</tr>
										</tbody>
									</table>
								</div>
								<div class="px-4 py-3 bg-gray-50 border-t border-gray-200 grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs font-mono">
									<div><span class="block text-[10px] font-sans text-gray-500">TOTAL BRUT</span><strong>{{ fmt3(calc.brut) }}</strong></div>
									<div><span class="block text-[10px] font-sans text-gray-500">REMISE</span><strong class="text-rose-700">−{{ fmt3(calc.remise) }}</strong></div>
									<div><span class="block text-[10px] font-sans text-gray-500">TOTAL HT</span><strong>{{ fmt3(calc.ht) }}</strong></div>
									<div><span class="block text-[10px] font-sans text-gray-500">TVA + TIMBRE</span><strong>{{ fmt3(calc.tva + calc.timbre) }}</strong></div>
									<div><span class="block text-[10px] font-sans text-gray-500">NET À PAYER</span><strong class="text-emerald-700">{{ fmt3(calc.ttc) }} TND</strong></div>
								</div>
							</div>
						</div>

						<!-- TAB 2: SCHEMA -->
						<div v-show="active_tab === 'schema'" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
							<table class="w-full text-left border-collapse text-xs">
								<thead>
									<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase text-gray-500">
										<th class="py-2 px-3">Field</th>
										<th class="py-2 px-2">Label</th>
										<th class="py-2 px-2">Type</th>
										<th class="py-2 px-2">Anchor Hint</th>
										<th class="py-2 px-3">Validation Rule</th>
									</tr>
								</thead>
								<tbody class="divide-y divide-gray-100">
									<tr v-for="s in schema_fields" :key="s.field" class="hover:bg-gray-50 cursor-pointer" @click="active_field = s.field">
										<td class="py-2 px-3 font-mono font-medium text-blue-700">{{ s.field }}</td>
										<td class="py-2 px-2 font-medium">{{ s.label }}</td>
										<td class="py-2 px-2"><span class="text-[10px] font-mono bg-gray-100 px-1.5 py-0.5 rounded">{{ s.type }}</span></td>
										<td class="py-2 px-2 text-gray-600">{{ s.anchor }}</td>
										<td class="py-2 px-3 font-mono text-[10.5px] text-emerald-700">{{ s.rule }}</td>
									</tr>
								</tbody>
							</table>
						</div>

						<!-- TAB 3: JSON & PROMPT -->
						<div v-show="active_tab === 'json'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">JSON Output</span>
									<button type="button" class="text-[11px] px-2.5 py-1 rounded border border-gray-200 bg-white" @click="copy_text(json_text, 'JSON')">Copy JSON</button>
								</div>
								<pre class="p-4 text-[11.5px] font-mono overflow-x-auto m-0">{{ json_text }}</pre>
							</div>
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex items-center justify-between">
									<span class="text-xs font-semibold text-gray-800">VLM / OCR Prompt</span>
									<button type="button" class="text-[11px] px-2.5 py-1 rounded border border-gray-200 bg-white" @click="copy_text(prompt_text, 'Prompt')">Copy Prompt</button>
								</div>
								<pre class="p-4 text-[11.5px] font-mono whitespace-pre-wrap m-0">{{ prompt_text }}</pre>
							</div>
						</div>

						<!-- TAB 4: ÉCRITURE & LETTRAGE -->
						<div v-show="active_tab === 'od'">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="VT"
								tiers-title="Clients (411*)"
								:preview-lines="fv_preview_lines"
								:prechecks="fv_prechecks"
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
.fv-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.fv-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 10px; font-size: 13px; color: #111827; }
.fv-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.fv-label { display: flex; font-size: 11.5px; font-weight: 500; color: #4b5563; margin-bottom: 4px; }
.fv-cell-inp { width: 100%; background: transparent; border-radius: 4px; padding: 3px 5px; font-size: 11.5px; border: 1px solid transparent; }
.fv-cell-inp:focus { outline: none; background: #fff; border-color: #2490ef; }

.fv-island.is-dark,
:global([data-theme="dark"] .fv-island) {
	background: #171717 !important;
	color: #f3f3f3 !important;
}
.fv-island.is-dark .bg-white, :global([data-theme="dark"] .fv-island .bg-white) { background-color: #1f1f1f !important; }
.fv-island.is-dark .bg-gray-50, .fv-island.is-dark .bg-\[\#f8f9fb\],
:global([data-theme="dark"] .fv-island .bg-gray-50), :global([data-theme="dark"] .fv-island .bg-\[\#f8f9fb\]) { background-color: #1a1a1a !important; }
.fv-island.is-dark .border-gray-200, .fv-island.is-dark .border-gray-100,
:global([data-theme="dark"] .fv-island .border-gray-200), :global([data-theme="dark"] .fv-island .border-gray-100) { border-color: #383838 !important; }
.fv-island.is-dark .text-gray-900, .fv-island.is-dark .text-gray-800,
:global([data-theme="dark"] .fv-island .text-gray-900), :global([data-theme="dark"] .fv-island .text-gray-800) { color: #f3f3f3 !important; }
.fv-island.is-dark .text-gray-600, .fv-island.is-dark .text-gray-500, .fv-island.is-dark .fv-label,
:global([data-theme="dark"] .fv-island .text-gray-600), :global([data-theme="dark"] .fv-island .text-gray-500), :global([data-theme="dark"] .fv-island .fv-label) { color: #a3a3a3 !important; }
.fv-island.is-dark .fv-input, :global([data-theme="dark"] .fv-island .fv-input) { background: #262626 !important; color: #f3f3f3 !important; border-color: #383838 !important; }
</style>

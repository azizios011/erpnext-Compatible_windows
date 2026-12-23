<!-- RS Vente — Frappe UI split-view island page for Tunisian TEJ withholding
     certificates received from clients (Payeur = Client 411*, Bénéficiaire =
     Notre Entreprise → Débit 434204 / Crédit 411*). Native Frappe Desk header
     only, Espresso light/dark theme, Écriture & Lettrage tab included. -->
<script setup>
import { useHost } from "@framework/ui/island";
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";

import RsPdfViewer from "../rs_achat_view/rs_pdf_viewer.vue";
import EcritureLettragePanel from "../components/ecriture_lettrage_panel.vue";

const DOCTYPE = "RS Vente";
const TITLE = "RS Vente";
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
function trunc3(v) {
	return Math.floor((flt(v) + 1e-9) * 1000) / 1000;
}
function fmt3(v) {
	const n = Math.round(flt(v) * 1000) / 1000;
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

const mode = ref("list");
const is_readonly = computed(() => mode.value === "inspect");
const show_viewer = ref(true);
const active_tab = ref("form");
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
		if (list_status.value !== "all") filters.push(["status", "=", list_status.value]);
		const or_filters = list_search.value.trim()
			? [
					["name", "like", `%${list_search.value.trim()}%`],
					["customer", "like", `%${list_search.value.trim()}%`],
					["reference_number", "like", `%${list_search.value.trim()}%`],
					["related_invoice", "like", `%${list_search.value.trim()}%`],
					["mvt", "like", `%${list_search.value.trim()}%`],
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
					"related_invoice",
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

// ── Document & Studio TEJ Calculator ─────────────────────────────────────────
const doc = reactive({
	name: "",
	mvt: "",
	journal: "OD",
	entreprise: "",
	exercice: "",
	customer: "",
	posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
	transfer_date: "",
	reference_number: "",
	related_invoice: "",
	file_name: "",
	attachment: "",
	status: "Pending",
	ocr_status: "Non traite",
	entry_status: "Non saisie",
	entry_doctype: "",
	entry: "",
	description: "",
});

const tej = reactive({
	ht: 0,
	tva: 0,
	tva_rs: 0,
	rate: 1.0,
});

const tej_calc = computed(() => {
	const ttc = Math.round((flt(tej.ht) + flt(tej.tva)) * 1000) / 1000;
	const rs = trunc3(ttc * (flt(tej.rate) / 100));
	const servi = Math.round((ttc - rs - flt(tej.tva_rs)) * 1000) / 1000;
	return { ttc, rs, servi };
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
			fields: ["name", "customer_name"],
			order_by: "customer_name asc",
			limit_page_length: 25,
		})) || [];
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

const schema_fields = ref([
	{ field: "reference_number", label: "Référence TEJ / N° Décl.", type: "Data", anchor: "UUID ou N° chez le déclarant", rule: "Identifiant unique certificat TEJ" },
	{ field: "customer", label: "Payeur (Client 411*)", type: "Link", anchor: "Personne ou organisme Payeur", rule: "Inversé vs RS Achat : Payeur = Client" },
	{ field: "beneficiary", label: "Bénéficiaire (Notre Entreprise)", type: "Data", anchor: "Section Bénéficiaire (MF)", rule: "Doit correspondre à l'Entreprise active" },
	{ field: "posting_date", label: "Date de paiement", type: "Date", anchor: "Colonne Date de paiement", rule: "YYYY-MM-DD" },
	{ field: "montant_rs", label: "Montant retenu (434204)", type: "Currency", anchor: "Colonne Montant retenu", rule: "trunc(TTC × Taux / 100, 3)" },
	{ field: "montant_servi", label: "Montant servi (Net reçu)", type: "Currency", anchor: "Colonne Montant servi", rule: "TTC − Montant retenu − TVA RS" },
]);

const prompt_text = `Tu es un extracteur comptable tunisien expert des certificats TEJ (Retenue à la Source — VENTE).
IMPORTANT : Il s'agit d'une RS VENTE.
- "Personne ou organisme Payeur" = NOTRE CLIENT (411*).
- "Bénéficiaire" = NOTRE SOCIÉTÉ (contexte Entreprise).
Règle TEJ : tronquer montant_rs à 3 décimales (millimes) sans arrondi supérieur.`;

const json_text = computed(() =>
	JSON.stringify(
		{
			doctype: DOCTYPE,
			sens: "VENTE_CLIENT_PAYEUR",
			name: doc.name || null,
			customer: doc.customer,
			related_invoice: doc.related_invoice,
			posting_date: doc.posting_date,
			reference_number: doc.reference_number,
			tej_calc: tej_calc.value,
		},
		null,
		2
	)
);

const rsv_preview_lines = computed(() => {
	const rs = tej_calc.value.rs;
	if (rs <= 0) return [];
	const cli = doc.customer || "Client";
	const ref_no = doc.reference_number || doc.name || "";
	return [
		{ account: "434204 · RS / Clients (État)", libelle: `RS/${cli} (${ref_no})`, debit: rs, credit: 0, tone: "accent" },
		{ account: `411* · ${cli}`, libelle: `RS/${cli} (${ref_no})`, debit: 0, credit: rs },
	];
});

const rsv_prechecks = computed(() => [
	{ label: __("Client Payeur (411*)"), value: doc.customer || __("À sélectionner"), tone: doc.customer ? "accent" : "warn" },
	{ label: __("Facture Vente liée"), value: doc.related_invoice || __("Non liée"), tone: doc.related_invoice ? "ok" : "warn" },
	{ label: __("Encaissement net attendu (532*)"), value: `${fmt3(tej_calc.value.servi)} TND`, tone: "ok" },
]);

function reset_doc() {
	const ctx = context_obj() || {};
	Object.assign(doc, {
		name: "",
		mvt: "",
		journal: "OD",
		entreprise: ctx.entreprise || "",
		exercice: ctx.exercice || "",
		customer: "",
		posting_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
		transfer_date: "",
		reference_number: "",
		related_invoice: "",
		file_name: "",
		attachment: "",
		status: "Pending",
		ocr_status: "Non traite",
		entry_status: "Non saisie",
		entry_doctype: "",
		entry: "",
		description: "",
	});
}

async function open_doc(name, view_mode = "inspect") {
	const d = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
	Object.assign(doc, {
		name: d.name,
		mvt: d.mvt || "",
		journal: d.journal || "OD",
		entreprise: d.entreprise || "",
		exercice: d.exercice || "",
		customer: d.customer || "",
		posting_date: d.posting_date || "",
		transfer_date: d.transfer_date || "",
		reference_number: d.reference_number || "",
		related_invoice: d.related_invoice || "",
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
		toast(__("Sélectionnez le client (Payeur)."), "orange");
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
		related_invoice: doc.related_invoice || null,
		attachment: doc.attachment,
		status: doc.status,
		description: doc.description,
	};
	const saved = doc.name
		? await frappe.xcall("frappe.client.save", { doc: { ...payload, name: doc.name } })
		: await frappe.xcall("frappe.client.insert", { doc: payload });
	toast(__("RS Vente enregistrée."), "green");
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
	const c = tej_calc.value;
	toast(__("Contrôle TEJ : TTC {0} · Retenue {1} · Net servi {2} TND", [fmt3(c.ttc), fmt3(c.rs), fmt3(c.servi)]), "blue");
}
function open_entry_action(name) { window.erpnext?.facturation?.open_entry?.(DOCTYPE, name || doc.name); }
function view_entry_action() { window.erpnext?.facturation?.view_entry?.({ entry_doctype: doc.entry_doctype, entry: doc.entry }); }

function get_desk_page() { return window.frappe?.get_current_page?.() || window.cur_page?.page?.page || null; }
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
		p.set_primary_action(__("Nouveau RS Vente"), () => open_new());
		return;
	}
	p.add_inner_button(__("← Liste"), () => back_to_list());
	p.add_inner_button(show_viewer.value ? __("Masquer PDF") : __("Afficher PDF"), () => { show_viewer.value = !show_viewer.value; nextTick(sync_desk_buttons); });
	p.add_inner_button(__("Verify RS Math"), () => verify_math());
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
	window.$(document).on("axeane-context-changed.rsv-island", () => { update_title(); load_list(); });
	window.$(document).on("page-change.rsv-island", () => nextTick(sync_desk_buttons));
});
onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.rsv-island");
	window.$(document).off("page-change.rsv-island");
});
</script>

<template>
	<div class="rsv-island flex flex-col bg-[#f4f5f7] text-[#1f272e] overflow-hidden" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="m-3 p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-mono">{{ render_error }}</div>
		<div v-if="!has_context" class="m-4 p-4 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-sm">
			<div class="font-semibold">{{ __("Contexte comptable requis") }}</div>
			<div class="text-xs text-amber-800 mt-0.5">{{ __("Choisissez une entreprise et un exercice dans le sélecteur de contexte comptable.") }}</div>
		</div>

		<!-- LIST MODE -->
		<template v-else-if="mode === 'list'">
			<div class="bg-white border-b border-gray-200 px-4 py-2.5 flex items-center gap-2 flex-wrap shrink-0 text-xs">
				<input v-model="list_search" type="text" class="rsv-input !w-64 !py-1.5" :placeholder="__('Rechercher N°, client, facture liée…')" @keyup.enter="page = 1; load_list()" />
				<select v-model="list_status" class="rsv-input !w-40 !py-1.5" @change="page = 1; load_list()">
					<option value="all">{{ __("Statut : Tous") }}</option>
					<option value="Pending">Pending</option>
					<option value="Processed">Processed</option>
					<option value="Rejected">Rejected</option>
				</select>
				<span class="ml-auto text-gray-500 font-mono">{{ total_count }} {{ __("certificat(s)") }}</span>
			</div>
			<div class="flex-1 min-h-0 overflow-auto p-4">
				<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
					<table class="w-full text-left border-collapse text-xs">
						<thead>
							<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] font-semibold uppercase tracking-wide text-gray-500">
								<th class="px-4 py-2.5">{{ __("Document") }}</th>
								<th class="px-4 py-2.5">{{ __("Client Payeur (411*)") }}</th>
								<th class="px-4 py-2.5">{{ __("Facture liée") }}</th>
								<th class="px-4 py-2.5">{{ __("Date paiement") }}</th>
								<th class="px-4 py-2.5">{{ __("OCR") }}</th>
								<th class="px-4 py-2.5">{{ __("Écriture") }}</th>
								<th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
							</tr>
						</thead>
						<tbody class="divide-y divide-gray-100">
							<tr v-if="list_loading"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Chargement…") }}</td></tr>
							<tr v-else-if="!rows.length"><td colspan="7" class="px-4 py-10 text-center text-gray-400">{{ __("Aucun certificat RS Vente pour ce contexte.") }}</td></tr>
							<tr v-for="r in rows" :key="r.name" class="hover:bg-blue-50/40 cursor-pointer transition" @click="open_doc(r.name, 'inspect')">
								<td class="px-4 py-2.5 font-mono font-semibold text-[#2490ef]">{{ r.name }}</td>
								<td class="px-4 py-2.5 font-medium text-gray-900">{{ r.customer || "—" }}</td>
								<td class="px-4 py-2.5 font-mono text-gray-600">{{ r.related_invoice || r.reference_number || "—" }}</td>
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
					<RsPdfViewer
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
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'form' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'form'">{{ __("RS Vente Fields") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'schema' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'schema'">{{ __("Structure & VLM Rules") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'json' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'json'">{{ __("JSON & Prompt") }}</button>
							<button type="button" class="py-3 px-2.5 text-xs sm:text-[13px] border-b-2 transition whitespace-nowrap" :class="active_tab === 'od' ? 'font-semibold border-[#2490ef] text-[#2490ef]' : 'font-medium border-transparent text-gray-500'" @click="active_tab = 'od'">{{ __("Écriture & Lettrage") }}</button>
						</div>
						<span v-if="doc.mvt" class="font-mono text-[10.5px] text-gray-400">{{ doc.mvt }}</span>
					</div>

					<div class="flex-1 min-h-0 overflow-y-auto p-3 sm:p-5 space-y-4">
						<!-- Direction Logic Banner (inverted vs RS Achat) -->
						<div class="rounded-xl bg-blue-50/70 border border-blue-200 px-3.5 py-2.5 text-xs text-blue-900">
							<strong>{{ __("Logique Vente (inversée vs RS Achat)") }} :</strong>
							{{ __("le client est le Payeur / Déclarant ; notre entreprise est le Bénéficiaire → Débit 434204 (RS / Clients) · Crédit 411* (Client).") }}
						</div>

						<!-- TAB 1: FORM -->
						<div v-show="active_tab === 'form'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
								<div class="relative">
									<label class="rsv-label">{{ __("Client Payeur (411*)") }} *</label>
									<input v-model="doc.customer" type="text" class="rsv-input font-medium" :disabled="is_readonly" :placeholder="__('Rechercher un client…')" @focus="customer_dropdown = true; search_customers(doc.customer || '')" @input="search_customers(doc.customer || '')" @blur="setTimeout(() => customer_dropdown = false, 160)" />
									<div v-if="customer_dropdown && customer_options.length" class="absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
										<button v-for="opt in customer_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex justify-between" @mousedown.prevent="doc.customer = opt.name; customer_dropdown = false">
											<span class="truncate font-medium">{{ opt.customer_name || opt.name }}</span>
											<span class="font-mono text-[10px] text-gray-400">{{ opt.name }}</span>
										</button>
									</div>
								</div>
								<div class="relative">
									<label class="rsv-label">{{ __("Facture Vente liée") }}</label>
									<input v-model="doc.related_invoice" type="text" class="rsv-input font-mono" :disabled="is_readonly" :placeholder="__('Lier une facture…')" @focus="invoice_dropdown = true; search_invoices(doc.related_invoice || '')" @input="search_invoices(doc.related_invoice || '')" @blur="setTimeout(() => invoice_dropdown = false, 160)" />
									<div v-if="invoice_dropdown && invoice_options.length" class="absolute z-40 left-0 right-0 mt-1 bg-white border border-gray-200 rounded-lg shadow-lg max-h-48 overflow-y-auto">
										<button v-for="opt in invoice_options" :key="opt.name" type="button" class="w-full text-left px-3 py-1.5 text-xs hover:bg-blue-50 flex justify-between" @mousedown.prevent="doc.related_invoice = opt.name; invoice_dropdown = false">
											<span class="font-mono">{{ opt.name }}</span>
											<span class="text-gray-500">{{ opt.reference_number || opt.customer }}</span>
										</button>
									</div>
								</div>
								<div>
									<label class="rsv-label">{{ __("Réf. TEJ / N° Décl.") }}</label>
									<input v-model="doc.reference_number" type="text" class="rsv-input font-mono" :disabled="is_readonly" />
								</div>
								<div>
									<label class="rsv-label">{{ __("Date paiement") }} *</label>
									<input v-model="doc.posting_date" type="date" class="rsv-input font-mono" :disabled="is_readonly" />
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

							<!-- TEJ Calculator -->
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm p-4 space-y-3">
								<div class="flex justify-between items-center">
									<span class="text-xs font-semibold text-gray-800">{{ __("Simulateur TEJ (Troncature 3 décimales)") }}</span>
									<span class="text-[11px] font-mono text-emerald-700">floor(TTC × Taux / 100, 3)</span>
								</div>
								<div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
									<div><label class="rsv-label">Montant HT</label><input v-model.number="tej.ht" type="number" step="0.001" class="rsv-input font-mono text-right" /></div>
									<div><label class="rsv-label">TVA due</label><input v-model.number="tej.tva" type="number" step="0.001" class="rsv-input font-mono text-right" /></div>
									<div><label class="rsv-label">Taux RS (%)</label><input v-model.number="tej.rate" type="number" step="0.5" class="rsv-input font-mono text-right" /></div>
									<div><label class="rsv-label">TVA RS</label><input v-model.number="tej.tva_rs" type="number" step="0.001" class="rsv-input font-mono text-right" /></div>
								</div>
								<div class="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1 font-mono text-xs">
									<div class="rounded-lg bg-gray-50 border border-gray-200 p-2.5"><span class="block font-sans text-[10.5px] text-gray-500">Total TTC</span><strong>{{ fmt3(tej_calc.ttc) }} TND</strong></div>
									<div class="rounded-lg bg-amber-50 border border-amber-200 p-2.5"><span class="block font-sans text-[10.5px] text-amber-800">Montant retenu (434204)</span><strong class="text-amber-900">{{ fmt3(tej_calc.rs) }} TND</strong></div>
									<div class="rounded-lg bg-emerald-50 border border-emerald-200 p-2.5"><span class="block font-sans text-[10.5px] text-emerald-800">Montant servi (Net reçu)</span><strong class="text-emerald-900">{{ fmt3(tej_calc.servi) }} TND</strong></div>
								</div>
							</div>
						</div>

						<!-- TAB 2: SCHEMA -->
						<div v-show="active_tab === 'schema'" class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
							<table class="w-full text-left border-collapse text-xs">
								<thead>
									<tr class="bg-gray-50 border-b border-gray-200 text-[10.5px] uppercase text-gray-500">
										<th class="py-2 px-3">Field</th><th class="py-2 px-2">Label</th><th class="py-2 px-2">Type</th><th class="py-2 px-2">Anchor</th><th class="py-2 px-3">Rule</th>
									</tr>
								</thead>
								<tbody class="divide-y divide-gray-100">
									<tr v-for="s in schema_fields" :key="s.field" class="hover:bg-gray-50">
										<td class="py-2 px-3 font-mono text-blue-700">{{ s.field }}</td>
										<td class="py-2 px-2 font-medium">{{ s.label }}</td>
										<td class="py-2 px-2 font-mono text-[10.5px]">{{ s.type }}</td>
										<td class="py-2 px-2 text-gray-600">{{ s.anchor }}</td>
										<td class="py-2 px-3 font-mono text-[10.5px] text-emerald-700">{{ s.rule }}</td>
									</tr>
								</tbody>
							</table>
						</div>

						<!-- TAB 3: JSON & PROMPT -->
						<div v-show="active_tab === 'json'" class="space-y-4">
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex justify-between"><span class="text-xs font-semibold">JSON Output</span><button type="button" class="text-[11px] px-2.5 py-1 rounded border bg-white" @click="copy_text(json_text, 'JSON')">Copy JSON</button></div>
								<pre class="p-4 text-[11.5px] font-mono overflow-x-auto m-0">{{ json_text }}</pre>
							</div>
							<div class="bg-white border border-gray-200 rounded-xl shadow-sm overflow-hidden">
								<div class="px-4 py-2.5 bg-gray-50 border-b border-gray-200 flex justify-between"><span class="text-xs font-semibold">VLM / OCR Prompt</span><button type="button" class="text-[11px] px-2.5 py-1 rounded border bg-white" @click="copy_text(prompt_text, 'Prompt')">Copy Prompt</button></div>
								<pre class="p-4 text-[11.5px] font-mono whitespace-pre-wrap m-0">{{ prompt_text }}</pre>
							</div>
						</div>

						<!-- TAB 4: ÉCRITURE & LETTRAGE -->
						<div v-show="active_tab === 'od'">
							<EcritureLettragePanel
								:doctype="DOCTYPE"
								:docname="doc.name"
								journal-label="OD"
								tiers-title="Clients (411*)"
								:preview-lines="rsv_preview_lines"
								:prechecks="rsv_prechecks"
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
.rsv-island { height: calc(100vh - var(--page-head-height, 48px) - 12px); min-height: 520px; }
.rsv-input { width: 100%; background: #f3f4f6; border: 1px solid transparent; border-radius: 6px; padding: 6px 10px; font-size: 13px; color: #111827; }
.rsv-input:focus { outline: none; background: #fff; border-color: #2490ef; box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.14); }
.rsv-label { display: flex; font-size: 11.5px; font-weight: 500; color: #4b5563; margin-bottom: 4px; }

.rsv-island.is-dark, :global([data-theme="dark"] .rsv-island) { background: #171717 !important; color: #f3f3f3 !important; }
.rsv-island.is-dark .bg-white, :global([data-theme="dark"] .rsv-island .bg-white) { background-color: #1f1f1f !important; }
.rsv-island.is-dark .bg-gray-50, .rsv-island.is-dark .bg-\[\#f8f9fb\],
:global([data-theme="dark"] .rsv-island .bg-gray-50), :global([data-theme="dark"] .rsv-island .bg-\[\#f8f9fb\]) { background-color: #1a1a1a !important; }
.rsv-island.is-dark .border-gray-200, .rsv-island.is-dark .border-gray-100,
:global([data-theme="dark"] .rsv-island .border-gray-200), :global([data-theme="dark"] .rsv-island .border-gray-100) { border-color: #383838 !important; }
.rsv-island.is-dark .text-gray-900, .rsv-island.is-dark .text-gray-800,
:global([data-theme="dark"] .rsv-island .text-gray-900), :global([data-theme="dark"] .rsv-island .text-gray-800) { color: #f3f3f3 !important; }
.rsv-island.is-dark .text-gray-600, .rsv-island.is-dark .text-gray-500, .rsv-island.is-dark .rsv-label,
:global([data-theme="dark"] .rsv-island .text-gray-600), :global([data-theme="dark"] .rsv-island .text-gray-500), :global([data-theme="dark"] .rsv-island .rsv-label) { color: #a3a3a3 !important; }
.rsv-island.is-dark .rsv-input, :global([data-theme="dark"] .rsv-island .rsv-input) { background: #262626 !important; color: #f3f3f3 !important; border-color: #383838 !important; }
</style>

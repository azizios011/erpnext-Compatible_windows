<script setup>
import { computed, onBeforeUnmount, onErrorCaptured, onMounted, ref, watch } from "vue";
import { Badge, Button, Dialog, FormControl } from "frappe-ui";
import { Link } from "@framework/ui";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	entityType: { type: String, required: true },
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const PAGE_SIZE = 50;

const DEFAULT_CLASSES = [
	{ value: "1", label: "Classe 1 — Capitaux", default_sens: "C" },
	{ value: "2", label: "Classe 2 — Immobilisations", default_sens: "D" },
	{ value: "3", label: "Classe 3 — Stock et Encours", default_sens: "D" },
	{ value: "4", label: "Classe 4 — Tiers", default_sens: "DC" },
	{ value: "5", label: "Classe 5 — Financiers", default_sens: "D" },
	{ value: "6", label: "Classe 6 — Charges", default_sens: "D" },
	{ value: "7", label: "Classe 7 — Produits", default_sens: "C" },
];

const SENS_OPTIONS = [
	{ label: __("C — Crédit"), value: "C" },
	{ label: __("D — Débit"), value: "D" },
	{ label: __("DC — Débit ou crédit"), value: "DC" },
];

const TAX_TYPE_OPTIONS = [
	{ label: "TVA", value: "TVA" },
	{ label: "Timbre fiscal", value: "Timbre fiscal" },
	{ label: "FODEC", value: "FODEC" },
	{ label: "Retenue a la source", value: "Retenue a la source" },
	{ label: "Autre", value: "Autre" },
];

const TAX_SENS_OPTIONS = [
	{ label: __("Achat et Vente"), value: "Achat et Vente" },
	{ label: __("Achat"), value: "Achat" },
	{ label: __("Vente"), value: "Vente" },
];

const CHARGE_TYPE_OPTIONS = [
	{ label: __("On Net Total (% sur HT)"), value: "On Net Total" },
	{ label: __("Actual (Montant fixe)"), value: "Actual" },
	{ label: __("On Item Quantity (Par quantité)"), value: "On Item Quantity" },
	{ label: __("On Previous Row Amount (% sur taxe préc.)"), value: "On Previous Row Amount" },
	{ label: __("On Previous Row Total (% sur total préc.)"), value: "On Previous Row Total" },
];

const STATUS_FILTERS = [
	{ label: __("Tous"), value: "all" },
	{ label: __("Actifs"), value: "active" },
	{ label: __("Désactivés"), value: "disabled" },
];

const SENS_FILTERS = [
	{ label: __("Tous sens"), value: "all" },
	{ label: "C", value: "C" },
	{ label: "D", value: "D" },
	{ label: "DC", value: "DC" },
];

// ── error boundary ───────────────────────────────────────────────────────────
const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── accounting context ───────────────────────────────────────────────────────
function context_entreprise() {
	const ctx = window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
	return ctx?.entreprise || "";
}
function context_entreprise_label() {
	const ctx = window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
	if (!ctx?.entreprise) return "";
	return [ctx.entreprise, ctx.entreprise_label].filter(Boolean).join(" · ");
}

const entreprise = ref(context_entreprise());
const entreprise_label = ref(context_entreprise_label());
const ctx_info = ref(null);

const is_banque = computed(() => props.entityType === "Banque");
const is_tax = computed(() => props.entityType === "Modele Taxe");
const is_party = computed(() => props.entityType === "Client" || props.entityType === "Fournisseur");
const class_options = computed(() => ctx_info.value?.classes || DEFAULT_CLASSES);
const class_filter_options = computed(() => [
	{ label: __("Toutes classes"), value: "all" },
	...class_options.value.map((c) => ({ label: __("Classe {0}", [c.value]), value: c.value })),
]);
const default_classe = computed(() => ctx_info.value?.config?.default_classe || "4");
const default_prefix = computed(() => ctx_info.value?.config?.default_prefix || "");
const default_sens = computed(() => ctx_info.value?.config?.default_sens || "D");
const page_route = computed(() => ctx_info.value?.config?.route || "");
const title_label = computed(() => ctx_info.value?.config?.title || props.entityType);
const singular_label = computed(() => ctx_info.value?.config?.singular || props.entityType);
const is_manager = computed(() =>
	Boolean(ctx_info.value?.is_manager || (frappe.user_roles || []).includes("Accounts Manager"))
);
const longueur = computed(() => Number(ctx_info.value?.entreprise_info?.longueur_compte_comptable) || 0);

// ── routing mode ─────────────────────────────────────────────────────────────
const mode = computed(() => {
	if (!props.route?.length) return "list";
	return props.route[0] === "new" ? "new" : "record";
});
const record_name = computed(() => (mode.value === "record" ? props.route[0] : ""));

// ── list state ───────────────────────────────────────────────────────────────
const rows = ref([]);
const total = ref(0);
const stats = ref({ total: 0, active: 0, disabled: 0, standards: 0 });
const loading_list = ref(false);
const search = ref("");
const status_filter = ref("all");
const classe_filter = ref("all");
const sens_filter = ref("all");
const page = ref(1);
let search_timer = null;

const total_pages = computed(() => Math.max(1, Math.ceil((total.value || 0) / PAGE_SIZE)));

// ── form state ───────────────────────────────────────────────────────────────
const form = ref(empty_form());
const loaded_doc = ref(null);
const loading_form = ref(false);
const saving = ref(false);
const deleting = ref(false);
const unlocking = ref(false);
const delete_also_account = ref(false);
const delete_dialog = ref(false);
const unlock_dialog = ref(false);
const wrong_entreprise = ref(false);
const form_error = ref(null);
const entity_name_touched = ref(false);
const iban_preview = ref("");

// Tax calculation preview state (ERPNext rules)
const sim_net_total = ref(1000);
const sim_qty = ref(1);
const tax_preview = ref({ net_total: 1000, tax_total: 0, grand_total: 1000, breakdown: [] });
let tax_timer = null;

// Inline Banque Journal creation dialog
const journal_dialog = ref(false);
const new_journal_code = ref("");
const new_journal_name = ref("");
const creating_journal = ref(false);

function empty_form() {
	return {
		classe: default_classe.value,
		create_account: true,
		link_existing_account: false,
		account: "",
		parent_chart_of_account: ctx_info.value?.default_parent || "",
		account_number: "",
		account_name: "",
		sens: default_sens.value,
		disabled: 0,
		entity_name: "",
		tax_id: "",
		currency: ctx_info.value?.entreprise_info?.devise || "TND",
		agency: "",
		rib: "",
		iban: "",
		swift_bic: "",
		journal: "",
		entity_disabled: 0,
		// Modele Taxe fields
		tax_sens: "Achat et Vente",
		par_defaut: 0,
		type_taxe: "TVA",
		charge_type: "On Net Total",
		taux: 19,
		montant: 0,
		deductible: 1,
		lignes: [],
	};
}

const is_standard_locked = computed(() => mode.value === "record" && Boolean(loaded_doc.value?.is_standard));
const has_linked_account = computed(() => Boolean(loaded_doc.value?.account));
const number_frozen = computed(() => (mode.value === "record" && has_linked_account.value) || form.value.link_existing_account);
const uses_rate = computed(() =>
	["On Net Total", "On Previous Row Amount", "On Previous Row Total"].includes(form.value.charge_type)
);

const active_prefix_hint = computed(() => {
	if (default_prefix.value && form.value.classe === default_classe.value) {
		return default_prefix.value;
	}
	return form.value.classe || "";
});

const parent_filters = computed(() => {
	const f = { entreprise: entreprise.value, is_group: 1 };
	if (form.value.classe) {
		f.account_number = ["like", `${form.value.classe}%`];
	}
	return f;
});

const existing_account_filters = computed(() => {
	const f = {
		entreprise: entreprise.value,
		is_group: 0,
		is_standard: 0,
		disabled: 0,
	};
	if (form.value.classe) {
		f.classe = form.value.classe;
	}
	return f;
});

const number_hints = computed(() => {
	if (number_frozen.value) return [];
	const hints = [];
	if (active_prefix_hint.value) {
		hints.push(__("Classe {0} (ex: {1}...)", [form.value.classe, active_prefix_hint.value]));
	}
	if (longueur.value) {
		hints.push(__("{0} chiffres", [longueur.value]));
	}
	return hints;
});

function format_amount(val) {
	const num = Number(val || 0);
	return `${num.toFixed(3)} ${ctx_info.value?.entreprise_info?.devise || "TND"}`;
}

function extract_error(error) {
	if (typeof error === "string" && error) return error;
	if (error && typeof error === "object") {
		if (error.message) return String(error.message);
		if (error._server_messages) {
			try {
				const msgs =
					typeof error._server_messages === "string"
						? JSON.parse(error._server_messages)
						: error._server_messages;
				if (Array.isArray(msgs) && msgs.length) {
					const first = typeof msgs[0] === "string" ? JSON.parse(msgs[0]) : msgs[0];
					if (first?.message) return String(first.message).replace(/<[^>]*>/g, "");
				}
			} catch (_e) {
				// fallback below
			}
		}
	}
	return __("Une erreur est survenue.");
}

// ── API calls ────────────────────────────────────────────────────────────────
async function load_context() {
	if (!entreprise.value) {
		ctx_info.value = null;
		return;
	}
	try {
		const res = await frappe.xcall("erpnext.custom_modules.organization.comptes_api.get_entity_context", {
			entity_type: props.entityType,
		});
		ctx_info.value = res;
		if (mode.value === "new") {
			if (!form.value.classe && res?.config?.default_classe) {
				form.value.classe = res.config.default_classe;
			}
			if (!form.value.parent_chart_of_account && res?.default_parent) {
				form.value.parent_chart_of_account = res.default_parent;
			}
			if (!form.value.sens && res?.config?.default_sens) {
				form.value.sens = res.config.default_sens;
			}
		}
	} catch (_e) {
		ctx_info.value = null;
	}
}

async function load_rows() {
	if (!entreprise.value || mode.value !== "list") return;
	loading_list.value = true;
	try {
		const res = await frappe.xcall("erpnext.custom_modules.organization.comptes_api.list_entity_records", {
			entity_type: props.entityType,
			search: search.value,
			status: status_filter.value,
			classe: classe_filter.value,
			sens: sens_filter.value,
			page: page.value,
			page_size: PAGE_SIZE,
		});
		rows.value = res?.rows || [];
		total.value = res?.total || 0;
		stats.value = res?.stats || {};
	} catch (e) {
		frappe.show_alert({ message: extract_error(e), indicator: "red" });
	} finally {
		loading_list.value = false;
	}
}

async function load_record() {
	if (!entreprise.value || mode.value !== "record" || !record_name.value) return;
	loading_form.value = true;
	form_error.value = null;
	wrong_entreprise.value = false;
	try {
		const res = await frappe.xcall("erpnext.custom_modules.organization.comptes_api.get_entity_record", {
			entity_type: props.entityType,
			name: record_name.value,
		});
		if (res?.wrong_entreprise) {
			wrong_entreprise.value = true;
			loaded_doc.value = null;
			return;
		}
		loaded_doc.value = res;
		entity_name_touched.value = true;
		form.value = {
			classe: res.classe || default_classe.value,
			create_account: Boolean(res.account),
			link_existing_account: false,
			account: res.account || "",
			parent_chart_of_account: res.parent_chart_of_account || "",
			account_number: res.account_number || "",
			account_name: res.account_name || "",
			sens: res.sens || default_sens.value,
			disabled: res.disabled ? 1 : 0,
			entity_name: res.entity_name || res.account_name || "",
			tax_id: res.tax_id || "",
			currency: res.currency || ctx_info.value?.entreprise_info?.devise || "TND",
			agency: res.agency || "",
			rib: res.rib || "",
			iban: res.iban || "",
			swift_bic: res.swift_bic || "",
			journal: res.journal || "",
			entity_disabled: res.entity_disabled ? 1 : 0,
			tax_sens: res.tax_sens || "Achat et Vente",
			par_defaut: res.par_defaut ? 1 : 0,
			type_taxe: res.type_taxe || "TVA",
			charge_type: res.charge_type || "On Net Total",
			taux: Number(res.taux || 0),
			montant: Number(res.montant || 0),
			deductible: res.deductible ? 1 : 0,
			lignes: res.lignes || [],
		};
		iban_preview.value = res.iban || "";
		if (is_tax.value) {
			await refresh_tax_preview();
		}
	} catch (e) {
		form_error.value = extract_error(e);
	} finally {
		loading_form.value = false;
	}
}

async function refresh_tax_preview() {
	if (!is_tax.value) return;
	try {
		const res = await frappe.xcall("erpnext.custom_modules.organization.comptes_api.calculate_tax_preview", {
			charge_type: form.value.charge_type,
			net_total: Number(sim_net_total.value || 0),
			taux: Number(form.value.taux || 0),
			montant: Number(form.value.montant || 0),
			qty: Number(sim_qty.value || 1),
		});
		if (res) {
			tax_preview.value = res;
		}
	} catch (_e) {
		// keep previous preview
	}
}

function init_new_form() {
	loaded_doc.value = null;
	wrong_entreprise.value = false;
	form_error.value = null;
	entity_name_touched.value = false;
	iban_preview.value = "";
	form.value = empty_form();
	if (props.query?.parent) {
		form.value.parent_chart_of_account = String(props.query.parent);
	}
	if (props.query?.account) {
		form.value.link_existing_account = true;
		form.value.account = String(props.query.account);
	}
	if (is_tax.value) {
		refresh_tax_preview();
	}
}

function on_classe_change() {
	const meta = class_options.value.find((c) => c.value === form.value.classe);
	if (mode.value === "new" && !form.value.link_existing_account) {
		form.value.parent_chart_of_account = "";
		if (meta?.default_sens) {
			form.value.sens = meta.default_sens;
		}
	}
}

async function save_form() {
	form_error.value = null;
	const needs_new_account = !form.value.link_existing_account && (!is_tax.value || form.value.create_account || Boolean(form.value.account_number?.trim()));

	if (form.value.link_existing_account) {
		if (!form.value.account) {
			form_error.value = __("Sélectionnez un compte existant.");
			return;
		}
	} else if (mode.value === "new" && needs_new_account) {
		if (!is_tax.value && !form.value.account_number?.trim()) {
			form_error.value = __("Le code du compte est obligatoire.");
			return;
		}
		if (!is_tax.value && !form.value.account_name?.trim()) {
			form_error.value = __("Le libellé du compte est obligatoire.");
			return;
		}
	}
	if (!form.value.entity_name?.trim() && !form.value.account_name?.trim()) {
		form_error.value = is_tax.value ? __("Le titre du modèle de taxe est obligatoire.") : __("Le nom est obligatoire.");
		return;
	}
	if (is_banque.value && !form.value.journal?.trim()) {
		form_error.value = __("Le journal de banque est obligatoire.");
		return;
	}

	saving.value = true;
	try {
		const payload = {
			...form.value,
			create_account: form.value.create_account ? 1 : 0,
			link_existing_account: form.value.link_existing_account ? 1 : 0,
			disabled: form.value.disabled ? 1 : 0,
			entity_disabled: form.value.entity_disabled ? 1 : 0,
			par_defaut: form.value.par_defaut ? 1 : 0,
			deductible: form.value.deductible ? 1 : 0,
		};
		const res = await frappe.xcall("erpnext.custom_modules.organization.comptes_api.save_entity_record", {
			entity_type: props.entityType,
			payload: JSON.stringify(payload),
			record_name: mode.value === "record" ? record_name.value : null,
		});
		if (res?.status === "ok") {
			frappe.show_alert({
				message:
					mode.value === "new"
						? __("Créé avec succès : {0}", [res.name])
						: __("Enregistré : {0}", [res.name]),
				indicator: "green",
			});
			go_list();
		}
	} catch (e) {
		form_error.value = extract_error(e);
	} finally {
		saving.value = false;
	}
}

async function confirm_delete() {
	if (!record_name.value) return;
	deleting.value = true;
	try {
		await frappe.xcall("erpnext.custom_modules.organization.comptes_api.delete_entity_record", {
			entity_type: props.entityType,
			name: record_name.value,
			delete_account: delete_also_account.value ? 1 : 0,
		});
		delete_dialog.value = false;
		frappe.show_alert({ message: __("Supprimé : {0}", [record_name.value]), indicator: "green" });
		go_list();
	} catch (e) {
		form_error.value = extract_error(e);
		delete_dialog.value = false;
	} finally {
		deleting.value = false;
	}
}

async function confirm_unlock() {
	if (!loaded_doc.value?.account) return;
	unlocking.value = true;
	try {
		await frappe.xcall("frappe.client.set_value", {
			doctype: "Chart of Account",
			name: loaded_doc.value.account,
			fieldname: "is_standard",
			value: 0,
		});
		unlock_dialog.value = false;
		frappe.show_alert({ message: __("Compte déverrouillé."), indicator: "green" });
		await load_record();
	} catch (e) {
		form_error.value = extract_error(e);
		unlock_dialog.value = false;
	} finally {
		unlocking.value = false;
	}
}

async function open_journal_modal() {
	new_journal_code.value = "";
	new_journal_name.value = form.value.entity_name || form.value.account_name || "";
	journal_dialog.value = true;
	try {
		const res = await frappe.xcall("erpnext.custom_modules.organization.doctype.banque.banque.next_journal_code");
		new_journal_code.value = res?.code || "BQ1";
	} catch (_e) {
		new_journal_code.value = "BQ1";
	}
}

async function submit_new_journal() {
	if (!new_journal_code.value.trim() || !new_journal_name.value.trim()) {
		frappe.show_alert({ message: __("Code et nom du journal obligatoires."), indicator: "orange" });
		return;
	}
	creating_journal.value = true;
	try {
		const res = await frappe.xcall("erpnext.custom_modules.organization.doctype.banque.banque.create_journal", {
			code: new_journal_code.value.trim(),
			name: new_journal_name.value.trim(),
		});
		if (res?.journal) {
			form.value.journal = res.journal;
			journal_dialog.value = false;
			frappe.show_alert({ message: __("Journal créé : {0}", [res.journal]), indicator: "green" });
		}
	} catch (e) {
		frappe.show_alert({ message: extract_error(e), indicator: "red" });
	} finally {
		creating_journal.value = false;
	}
}

// ── navigation ───────────────────────────────────────────────────────────────
function go_list() {
	frappe.set_route(page_route.value || "plan-comptable");
	load_rows();
}
function go_new() {
	frappe.set_route(page_route.value, "new");
}
function go_record(name) {
	frappe.set_route(page_route.value, name);
}
function go_plan_comptable() {
	frappe.set_route("plan-comptable");
}

// ── watchers ─────────────────────────────────────────────────────────────────
watch(
	() => form.value.account_name,
	(val) => {
		if (mode.value === "new" && !entity_name_touched.value) {
			form.value.entity_name = val || "";
		}
	}
);

watch(
	() => form.value.account,
	async (val) => {
		if (mode.value === "new" && form.value.link_existing_account && val) {
			try {
				const acc = await frappe.xcall("frappe.client.get_value", {
					doctype: "Chart of Account",
					filters: { name: val },
					fieldname: ["account_number", "account_name", "parent_chart_of_account", "classe", "sens", "disabled"],
				});
				if (acc) {
					form.value.account_number = acc.account_number || "";
					form.value.account_name = acc.account_name || "";
					form.value.parent_chart_of_account = acc.parent_chart_of_account || "";
					form.value.classe = acc.classe || form.value.classe;
					form.value.sens = acc.sens || default_sens.value;
					form.value.disabled = acc.disabled ? 1 : 0;
					if (!entity_name_touched.value) {
						form.value.entity_name = acc.account_name || "";
					}
				}
			} catch (_e) {
				// ignore lookup error
			}
		}
	}
);

watch(
	() => form.value.rib,
	async (val) => {
		if (!is_banque.value) return;
		const clean = String(val || "").replace(/\s+/g, "");
		if (clean.length === 20 && /^\d+$/.test(clean)) {
			try {
				const res = await frappe.xcall("erpnext.custom_modules.organization.comptes_api.preview_iban", {
					rib: clean,
				});
				iban_preview.value = res?.iban || "";
			} catch (_e) {
				iban_preview.value = "";
			}
		} else {
			iban_preview.value = "";
		}
	}
);

watch(
	[() => form.value.charge_type, () => form.value.taux, () => form.value.montant, sim_net_total, sim_qty],
	() => {
		if (!is_tax.value || mode.value === "list") return;
		clearTimeout(tax_timer);
		tax_timer = setTimeout(refresh_tax_preview, 180);
	}
);

watch(search, () => {
	clearTimeout(search_timer);
	search_timer = setTimeout(() => {
		page.value = 1;
		load_rows();
	}, 250);
});

watch([status_filter, classe_filter, sens_filter], () => {
	page.value = 1;
	load_rows();
});

watch(page, () => load_rows());

watch(
	[mode, record_name, () => ctx_info.value],
	() => {
		if (mode.value === "list") emit("title", title_label.value);
		else if (mode.value === "new") emit("title", __("Nouveau — {0}", [singular_label.value]));
		else emit("title", record_name.value || singular_label.value);
	},
	{ immediate: true }
);

watch(
	() => [mode.value, record_name.value],
	async () => {
		if (!entreprise.value) return;
		if (!ctx_info.value) await load_context();
		if (mode.value === "list") await load_rows();
		else if (mode.value === "new") init_new_form();
		else await load_record();
	}
);

function on_context_change() {
	entreprise.value = context_entreprise();
	entreprise_label.value = context_entreprise_label();
	page.value = 1;
	load_context().then(() => {
		if (mode.value === "list") load_rows();
		else if (mode.value === "new") init_new_form();
		else load_record();
	});
}

onMounted(async () => {
	window.addEventListener("axeane:context-change", on_context_change);
	await load_context();
	if (mode.value === "list") await load_rows();
	else if (mode.value === "new") init_new_form();
	else await load_record();
});

onBeforeUnmount(() => {
	clearTimeout(search_timer);
	clearTimeout(tax_timer);
	window.removeEventListener("axeane:context-change", on_context_change);
});
</script>

<template>
	<div class="h-full overflow-y-auto bg-surface-gray-1/40">
		<div v-if="render_error" class="mx-auto w-full max-w-[1600px] px-6 pt-4 lg:px-10">
			<pre class="whitespace-pre-wrap rounded border border-surface-red-3 bg-surface-red-1 p-3 text-p-sm text-ink-red-6">{{ render_error }}</pre>
		</div>

		<!-- Sticky Top Bar -->
		<div class="sticky top-0 z-20 border-b border-surface-gray-2 bg-surface-white">
			<div class="mx-auto flex w-full max-w-[1600px] flex-wrap items-center justify-between gap-3 px-6 py-3.5 lg:px-10">
				<div class="flex min-w-0 items-center gap-3">
					<Button
						v-if="mode !== 'list'"
						variant="subtle"
						icon-left="arrow-left"
						:label="__('Retour')"
						@click="go_list"
					/>
					<h1 class="truncate text-p-base font-semibold text-ink-gray-9">
						<template v-if="mode === 'list'">{{ title_label }}</template>
						<template v-else-if="mode === 'new'">{{ __("Nouveau — {0}", [singular_label]) }}</template>
						<template v-else>
							{{ loaded_doc?.account_number ? `${loaded_doc.account_number} — ${loaded_doc.entity_name || loaded_doc.account_name}` : record_name }}
						</template>
					</h1>
					<div class="hidden h-4 w-px bg-surface-gray-2 sm:block" />
					<div
						v-if="entreprise"
						class="hidden min-w-0 items-center gap-1.5 rounded-md border border-surface-gray-2 bg-surface-gray-1 px-2.5 py-1 text-p-sm font-medium text-ink-gray-7 sm:inline-flex"
						:title="__('Défini par le contexte comptable')"
					>
						<span class="truncate">{{ entreprise_label || entreprise }}</span>
					</div>
				</div>

				<div v-if="entreprise" class="flex items-center gap-2">
					<template v-if="mode === 'list'">
						<Button variant="subtle" :label="__('Plan comptable')" @click="go_plan_comptable" />
						<Button variant="solid" icon-left="plus" :label="__('Nouveau')" @click="go_new" />
					</template>
					<template v-else>
						<Button
							v-if="mode === 'record' && is_standard_locked && is_manager"
							variant="subtle"
							:label="__('Déverrouiller')"
							@click="unlock_dialog = true"
						/>
						<Button
							v-if="mode === 'record' && !is_standard_locked"
							variant="subtle"
							theme="red"
							:label="__('Supprimer')"
							@click="delete_dialog = true"
						/>
						<Button
							variant="solid"
							:loading="saving"
							:label="mode === 'new' ? __('Créer') : __('Enregistrer')"
							@click="save_form"
						/>
					</template>
				</div>
			</div>
		</div>

		<!-- Content Area -->
		<div class="mx-auto w-full max-w-[1600px] space-y-5 px-6 py-6 pb-16 lg:px-10">
			<div v-if="!entreprise" class="rounded-lg border border-surface-gray-2 bg-surface-white p-12 text-center shadow-xs">
				<h3 class="text-p-base font-semibold text-ink-gray-9">
					{{ __("Choisissez une entreprise dans le contexte comptable") }}
				</h3>
				<p class="mt-1 text-p-sm text-ink-gray-5">
					{{ __("Cette vue suit automatiquement l'entreprise définie dans le contexte comptable.") }}
				</p>
			</div>

			<!-- ══ LIST MODE ══ -->
			<template v-else-if="mode === 'list'">
				<!-- KPI Cards -->
				<div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-4 py-3 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Total") }}</div>
						<div class="mt-1 text-xl font-semibold text-ink-gray-9">{{ stats.total || 0 }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-4 py-3 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Actifs") }}</div>
						<div class="mt-1 text-xl font-semibold text-ink-green-6">{{ stats.active || 0 }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-4 py-3 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Désactivés") }}</div>
						<div class="mt-1 text-xl font-semibold text-ink-gray-6">{{ stats.disabled || 0 }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white px-4 py-3 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Comptes standards") }}</div>
						<div class="mt-1 text-xl font-semibold text-ink-amber-6">{{ stats.standards || 0 }}</div>
					</div>
				</div>

				<!-- Filters & Table Card -->
				<div class="overflow-hidden rounded-lg border border-surface-gray-2 bg-surface-white shadow-xs">
					<div class="flex flex-wrap items-center gap-3 border-b border-surface-gray-2 px-4 py-3">
						<FormControl
							v-model="search"
							type="text"
							class="min-w-[240px] flex-1"
							:placeholder="__('Rechercher par code, libellé, nom...')"
						/>
						<FormControl v-model="classe_filter" type="select" class="w-40" :options="class_filter_options" />
						<FormControl v-model="status_filter" type="select" class="w-36" :options="STATUS_FILTERS" />
						<FormControl v-model="sens_filter" type="select" class="w-32" :options="SENS_FILTERS" />
					</div>

					<div v-if="loading_list" class="p-10 text-center text-p-sm text-ink-gray-5">
						{{ __("Chargement...") }}
					</div>

					<div v-else-if="!rows.length" class="p-12 text-center">
						<h3 class="text-p-base font-semibold text-ink-gray-9">{{ __("Aucun enregistrement") }}</h3>
						<p class="mt-1 text-p-sm text-ink-gray-5">
							{{ __("Créez le premier élément en choisissant directement sa classe du Plan Comptable.") }}
						</p>
						<div class="mt-4">
							<Button variant="solid" icon-left="plus" :label="__('Nouveau')" @click="go_new" />
						</div>
					</div>

					<div v-else class="overflow-x-auto">
						<table class="w-full border-collapse text-left text-p-sm">
							<thead class="border-b border-surface-gray-2 bg-surface-gray-1/60 text-xs font-medium uppercase tracking-wide text-ink-gray-5">
								<tr>
									<th class="px-4 py-2.5">{{ __("Code") }}</th>
									<th class="px-4 py-2.5">{{ __("Classe") }}</th>
									<th class="px-4 py-2.5">{{ __("Libellé du compte") }}</th>
									<th class="px-4 py-2.5">{{ is_tax ? __("Titre") : __("Nom") }}</th>
									<th class="px-4 py-2.5">{{ __("Parent") }}</th>
									<th class="px-4 py-2.5">{{ __("Sens") }}</th>
									<th v-if="is_party" class="px-4 py-2.5">{{ __("Matricule Fiscal") }}</th>
									<th v-if="is_banque" class="px-4 py-2.5">{{ __("Journal") }}</th>
									<th v-if="is_banque" class="px-4 py-2.5">{{ __("RIB") }}</th>
									<th v-if="is_banque" class="px-4 py-2.5">{{ __("Devise") }}</th>
									<th v-if="is_tax" class="px-4 py-2.5">{{ __("Type") }}</th>
									<th v-if="is_tax" class="px-4 py-2.5">{{ __("Calcul") }}</th>
									<th v-if="is_tax" class="px-4 py-2.5">{{ __("Taux / Montant") }}</th>
									<th class="px-4 py-2.5">{{ __("Statut") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-surface-gray-2">
								<tr
									v-for="row in rows"
									:key="row.name"
									class="cursor-pointer transition-colors hover:bg-surface-gray-1/70"
									@click="go_record(row.name)"
								>
									<td class="whitespace-nowrap px-4 py-2.5 font-mono text-xs font-semibold text-ink-gray-9">
										{{ row.account_number || "—" }}
										<Badge v-if="row.is_standard" class="ml-1.5" theme="blue" variant="subtle" :label="__('Std')" />
									</td>
									<td class="whitespace-nowrap px-4 py-2.5">
										<Badge v-if="row.classe" theme="blue" variant="subtle" :label="`Cl. ${row.classe}`" />
										<span v-else class="text-ink-gray-4">—</span>
									</td>
									<td class="px-4 py-2.5 font-medium text-ink-gray-9">{{ row.account_name || "—" }}</td>
									<td class="px-4 py-2.5 text-ink-gray-7">
										{{ row.entity_name }}
										<Badge v-if="is_tax && row.par_defaut" class="ml-1.5" theme="green" variant="subtle" :label="__('Défaut')" />
									</td>
									<td class="whitespace-nowrap px-4 py-2.5 font-mono text-xs text-ink-gray-5">
										{{ row.parent_number || "—" }}
									</td>
									<td class="px-4 py-2.5">
										<Badge theme="gray" variant="subtle" :label="row.sens || '—'" />
									</td>
									<td v-if="is_party" class="px-4 py-2.5 font-mono text-xs text-ink-gray-7">
										{{ row.tax_id || "—" }}
									</td>
									<td v-if="is_banque" class="px-4 py-2.5 text-ink-gray-7">
										{{ row.journal ? `${row.journal}${row.journal_name ? " · " + row.journal_name : ""}` : "—" }}
									</td>
									<td v-if="is_banque" class="whitespace-nowrap px-4 py-2.5 font-mono text-xs text-ink-gray-7">
										{{ row.rib || "—" }}
									</td>
									<td v-if="is_banque" class="px-4 py-2.5 text-ink-gray-7">
										{{ row.currency || "—" }}
									</td>
									<td v-if="is_tax" class="px-4 py-2.5 text-ink-gray-7">
										{{ row.type_taxe || "—" }}
									</td>
									<td v-if="is_tax" class="whitespace-nowrap px-4 py-2.5 text-xs text-ink-gray-6">
										{{ row.charge_type || "On Net Total" }}
									</td>
									<td v-if="is_tax" class="whitespace-nowrap px-4 py-2.5 font-mono text-xs font-semibold text-ink-gray-9">
										<template v-if="Number(row.taux)">{{ Number(row.taux) }}%</template>
										<template v-else-if="Number(row.montant)">{{ format_amount(row.montant) }}</template>
										<template v-else>—</template>
									</td>
									<td class="px-4 py-2.5">
										<Badge
											:theme="row.disabled || row.entity_disabled ? 'red' : 'green'"
											variant="subtle"
											:label="row.disabled || row.entity_disabled ? __('Désactivé') : __('Actif')"
										/>
									</td>
								</tr>
							</tbody>
						</table>
					</div>

					<div v-if="total > PAGE_SIZE" class="flex items-center justify-between border-t border-surface-gray-2 px-4 py-2.5 text-xs text-ink-gray-5">
						<span>{{ __("{0} résultat(s) — Page {1} / {2}", [total, page, total_pages]) }}</span>
						<div class="flex items-center gap-2">
							<Button variant="subtle" size="sm" :disabled="page <= 1" :label="__('Précédent')" @click="page--" />
							<Button variant="subtle" size="sm" :disabled="page >= total_pages" :label="__('Suivant')" @click="page++" />
						</div>
					</div>
				</div>
			</template>

			<!-- ══ CREATE / EDIT FORM MODE ══ -->
			<template v-else>
				<div v-if="loading_form" class="rounded-lg border border-surface-gray-2 bg-surface-white p-10 text-center text-p-sm text-ink-gray-5">
					{{ __("Chargement...") }}
				</div>

				<div v-else-if="wrong_entreprise" class="rounded-lg border border-surface-amber-3 bg-surface-amber-1 p-6 text-p-sm text-ink-amber-7">
					{{ __("Cet enregistrement appartient à une autre entreprise que le contexte comptable actuel.") }}
				</div>

				<div v-else class="space-y-5">
					<div v-if="form_error" class="rounded-lg border border-surface-red-3 bg-surface-red-1 px-4 py-3 text-p-sm text-ink-red-6">
						{{ form_error }}
					</div>

					<div v-if="is_standard_locked" class="rounded-lg border border-surface-blue-3 bg-surface-blue-1 px-4 py-3 text-p-sm text-ink-blue-7">
						{{ __("Compte standard (verrouillé) — les champs comptables sont en lecture seule. Un Accounts Manager peut le déverrouiller.") }}
					</div>

					<!-- Card 1: Plan Comptable Account Creation (with selectable Class 1..7) -->
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs">
						<div class="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 pb-3">
							<div>
								<h2 class="text-p-base font-semibold text-ink-gray-9">
									{{ __("Compte du Plan Comptable") }}
								</h2>
								<p class="text-xs text-ink-gray-5">
									{{ __("Choisissez la classe comptable (1 à 7) : le compte est lié à cet enregistrement pour vos écritures et exports.") }}
								</p>
							</div>
							<div class="flex flex-wrap items-center gap-2">
								<label
									v-if="is_tax && mode === 'new' && !form.link_existing_account"
									class="inline-flex cursor-pointer items-center gap-2 rounded-md border border-surface-gray-2 bg-surface-gray-1 px-3 py-1.5 text-xs font-medium text-ink-gray-7"
								>
									<input v-model="form.create_account" type="checkbox" class="rounded" />
									{{ __("Créer un compte maintenant") }}
								</label>
								<label
									v-if="mode === 'new' || (is_tax && !has_linked_account)"
									class="inline-flex cursor-pointer items-center gap-2 rounded-md border border-surface-gray-2 bg-surface-gray-1 px-3 py-1.5 text-xs font-medium text-ink-gray-7"
								>
									<input v-model="form.link_existing_account" type="checkbox" class="rounded" />
									{{ __("Lier un compte existant") }}
								</label>
							</div>
						</div>

						<div v-if="form.link_existing_account" class="mb-4 grid grid-cols-1 gap-4 md:grid-cols-2">
							<FormControl
								v-model="form.classe"
								type="select"
								:label="__('Filtrer par classe')"
								:options="class_options"
								@update:modelValue="on_classe_change"
							/>
							<div class="space-y-1.5">
								<div class="text-xs font-medium text-ink-gray-5">{{ __("Compte existant") }} *</div>
								<Link
									:key="`${entreprise}-${form.classe}-existing`"
									v-model="form.account"
									doctype="Chart of Account"
									:filters="existing_account_filters"
								/>
							</div>
						</div>

						<div v-if="!is_tax || form.create_account || has_linked_account || form.link_existing_account" class="grid grid-cols-1 gap-4 md:grid-cols-2">
							<!-- Class 1..7 Selector -->
							<FormControl
								v-model="form.classe"
								type="select"
								:label="__('Classe comptable (1 à 7)') + ' *'"
								:options="class_options"
								:disabled="number_frozen || is_standard_locked"
								@update:modelValue="on_classe_change"
							/>

							<!-- Parent Group Account -->
							<div class="space-y-1.5">
								<div class="text-xs font-medium text-ink-gray-5">{{ __("Sous-compte de") }}</div>
								<Link
									:key="`${entreprise}-${form.classe}-parent`"
									v-model="form.parent_chart_of_account"
									doctype="Chart of Account"
									:filters="parent_filters"
									:disabled="is_standard_locked || form.link_existing_account"
								/>
							</div>

							<!-- Account Code -->
							<div class="space-y-1">
								<FormControl
									v-model="form.account_number"
									type="text"
									:label="__('Code du compte') + (is_tax ? '' : ' *')"
									:placeholder="active_prefix_hint ? `${active_prefix_hint}...` : ''"
									:disabled="number_frozen || is_standard_locked"
								/>
								<p v-if="number_hints.length" class="text-xs text-ink-gray-5">
									{{ number_hints.join(" · ") }}
								</p>
							</div>

							<!-- Sens -->
							<FormControl
								v-model="form.sens"
								type="select"
								:label="__('Sens') + ' *'"
								:options="SENS_OPTIONS"
								:disabled="is_standard_locked || form.link_existing_account"
							/>

							<!-- Account Name / Libellé -->
							<div class="md:col-span-2">
								<FormControl
									v-model="form.account_name"
									type="text"
									:label="__('Libellé') + (is_tax ? '' : ' *')"
									:placeholder="__('Ex: Client ACME / Fournisseur XYZ / BIAT TND / TVA Collectée 19%')"
									:disabled="is_standard_locked || form.link_existing_account"
								/>
							</div>

							<!-- Disabled Account -->
							<div class="flex items-end pb-1">
								<label class="inline-flex cursor-pointer items-center gap-2 text-p-sm text-ink-gray-7">
									<input
										type="checkbox"
										:checked="Boolean(form.disabled)"
										@change="form.disabled = $event.target.checked ? 1 : 0"
									/>
									{{ __("Désactiver ce compte") }}
								</label>
							</div>
						</div>
					</div>

					<!-- Card 2: Entity-specific Fields -->
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs">
						<div class="mb-4 border-b border-surface-gray-2 pb-3">
							<h2 class="text-p-base font-semibold text-ink-gray-9">
								{{ __("Informations {0}", [singular_label]) }}
							</h2>
						</div>

						<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
							<FormControl
								v-model="form.entity_name"
								type="text"
								:label="(is_tax ? __('Titre du modèle') : __('Nom {0}', [singular_label])) + ' *'"
								@update:modelValue="entity_name_touched = true"
							/>

							<!-- Client / Fournisseur -->
							<FormControl
								v-if="is_party"
								v-model="form.tax_id"
								type="text"
								:label="__('Matricule Fiscal / Tax ID')"
							/>

							<!-- Banque -->
							<template v-if="is_banque">
								<div class="space-y-1.5">
									<div class="flex items-center justify-between">
										<div class="text-xs font-medium text-ink-gray-5">{{ __("Journal Banque") }} *</div>
										<button
											type="button"
											class="text-xs font-medium text-ink-blue-6 hover:underline"
											@click="open_journal_modal"
										>
											+ {{ __("Créer un journal") }}
										</button>
									</div>
									<Link
										v-model="form.journal"
										doctype="Journal"
										:filters="{ journal_type: 'Banque', disabled: 0 }"
									/>
								</div>

								<div class="space-y-1.5">
									<div class="text-xs font-medium text-ink-gray-5">{{ __("Devise") }}</div>
									<Link v-model="form.currency" doctype="Currency" />
								</div>

								<FormControl v-model="form.agency" type="text" :label="__('Agence')" />

								<FormControl
									v-model="form.rib"
									type="text"
									:label="__('RIB (20 chiffres)')"
									placeholder="08001000123456789012"
								/>

								<FormControl
									:model-value="iban_preview || form.iban"
									type="text"
									:label="__('IBAN (calculé automatiquement)')"
									:disabled="true"
								/>

								<FormControl v-model="form.swift_bic" type="text" :label="__('SWIFT / BIC')" />

								<div class="flex items-end pb-1">
									<label class="inline-flex cursor-pointer items-center gap-2 text-p-sm text-ink-gray-7">
										<input
											type="checkbox"
											:checked="Boolean(form.entity_disabled)"
											@change="form.entity_disabled = $event.target.checked ? 1 : 0"
										/>
										{{ __("Désactiver la banque") }}
									</label>
								</div>
							</template>

							<!-- Modele Taxe (ERPNext rate calculation) -->
							<template v-if="is_tax">
								<FormControl
									v-model="form.type_taxe"
									type="select"
									:label="__('Type de taxe')"
									:options="TAX_TYPE_OPTIONS"
								/>

								<FormControl
									v-model="form.tax_sens"
									type="select"
									:label="__('Sens')"
									:options="TAX_SENS_OPTIONS"
								/>

								<FormControl
									v-model="form.charge_type"
									type="select"
									:label="__('Type de calcul (ERPNext)')"
									:options="CHARGE_TYPE_OPTIONS"
								/>

								<FormControl
									v-if="uses_rate"
									v-model="form.taux"
									type="number"
									step="0.001"
									:label="__('Taux (%)')"
								/>

								<FormControl
									v-else
									v-model="form.montant"
									type="number"
									step="0.001"
									:label="__('Montant fixe')"
								/>

								<div class="flex flex-wrap items-center gap-5 pt-2 md:col-span-2">
									<label class="inline-flex cursor-pointer items-center gap-2 text-p-sm text-ink-gray-7">
										<input
											type="checkbox"
											:checked="Boolean(form.par_defaut)"
											@change="form.par_defaut = $event.target.checked ? 1 : 0"
										/>
										{{ __("Modèle par défaut pour ce sens") }}
									</label>
									<label class="inline-flex cursor-pointer items-center gap-2 text-p-sm text-ink-gray-7">
										<input
											type="checkbox"
											:checked="Boolean(form.deductible)"
											@change="form.deductible = $event.target.checked ? 1 : 0"
										/>
										{{ __("Taxe déductible") }}
									</label>
									<label class="inline-flex cursor-pointer items-center gap-2 text-p-sm text-ink-gray-7">
										<input
											type="checkbox"
											:checked="Boolean(form.entity_disabled)"
											@change="form.entity_disabled = $event.target.checked ? 1 : 0"
										/>
										{{ __("Désactiver le modèle") }}
									</label>
								</div>
							</template>
						</div>
					</div>

					<!-- Card 3: Live ERPNext Tax Calculation Preview (Modele Taxe only) -->
					<div v-if="is_tax" class="rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs">
						<div class="mb-4 border-b border-surface-gray-2 pb-3">
							<h2 class="text-p-base font-semibold text-ink-gray-9">
								{{ __("Simulateur de calcul (logique ERPNext)") }}
							</h2>
							<p class="text-xs text-ink-gray-5">
								{{ __("Vérifiez le calcul en direct selon le type choisi ({0}).", [form.charge_type]) }}
							</p>
						</div>

						<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
							<FormControl
								v-model="sim_net_total"
								type="number"
								step="0.001"
								:label="__('Montant HT (Net Total)')"
							/>
							<FormControl
								v-model="sim_qty"
								type="number"
								step="1"
								:label="__('Quantité')"
							/>
						</div>

						<div class="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
							<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/60 px-4 py-3">
								<div class="text-xs text-ink-gray-5">{{ __("Base HT") }}</div>
								<div class="mt-1 font-mono text-base font-semibold text-ink-gray-9">
									{{ format_amount(tax_preview.net_total) }}
								</div>
							</div>
							<div class="rounded-md border border-surface-blue-2 bg-surface-blue-1/50 px-4 py-3">
								<div class="text-xs text-ink-blue-7">{{ __("Montant Taxe") }}</div>
								<div class="mt-1 font-mono text-base font-semibold text-ink-blue-7">
									{{ format_amount(tax_preview.tax_total) }}
								</div>
							</div>
							<div class="rounded-md border border-surface-green-2 bg-surface-green-1/50 px-4 py-3">
								<div class="text-xs text-ink-green-7">{{ __("Total TTC") }}</div>
								<div class="mt-1 font-mono text-base font-semibold text-ink-green-7">
									{{ format_amount(tax_preview.grand_total) }}
								</div>
							</div>
						</div>
					</div>
				</div>
			</template>
		</div>

		<!-- Delete Dialog -->
		<Dialog v-model="delete_dialog" :options="{ title: __('Confirmer la suppression') }">
			<template #body-content>
				<p class="text-p-sm text-ink-gray-7">
					{{ __("Supprimer {0} ?", [record_name]) }}
				</p>
				<label
					v-if="loaded_doc && loaded_doc.account && !loaded_doc.is_standard"
					class="mt-3 flex cursor-pointer items-center gap-2 text-p-sm text-ink-gray-7"
				>
					<input v-model="delete_also_account" type="checkbox" />
					{{ __("Supprimer également le compte comptable lié ({0})", [loaded_doc.account_number]) }}
				</label>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="delete_dialog = false" />
				<Button variant="solid" theme="red" :loading="deleting" :label="__('Supprimer')" @click="confirm_delete" />
			</template>
		</Dialog>

		<!-- Unlock Standard Account Dialog -->
		<Dialog v-model="unlock_dialog" :options="{ title: __('Déverrouiller le compte standard') }">
			<template #body-content>
				<p class="text-p-sm text-ink-gray-7">
					{{ __("Ce compte deviendra modifiable comme un compte personnalisé. Continuer ?") }}
				</p>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="unlock_dialog = false" />
				<Button variant="solid" :loading="unlocking" :label="__('Déverrouiller')" @click="confirm_unlock" />
			</template>
		</Dialog>

		<!-- Create Banque Journal Dialog -->
		<Dialog v-model="journal_dialog" :options="{ title: __('Créer un journal Banque') }">
			<template #body-content>
				<div class="space-y-3">
					<FormControl v-model="new_journal_code" type="text" :label="__('Code journal') + ' *'" />
					<FormControl v-model="new_journal_name" type="text" :label="__('Nom du journal') + ' *'" />
				</div>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="journal_dialog = false" />
				<Button variant="solid" :loading="creating_journal" :label="__('Créer')" @click="submit_new_journal" />
			</template>
		</Dialog>
	</div>
</template>

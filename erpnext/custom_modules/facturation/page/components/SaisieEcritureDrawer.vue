<!-- Compact right-side Entries ("Saisie écriture") drawer embedded across all
     11 Facturation document islands. Auto-selects Payable / Receivable /
     Treasury / Declaration Transaction from sourceDoctype, resolves the
     document's LLM/OCR previewLines to real Chart of Account records, lets the
     accountant adjust and post without leaving Facturation.
     Uses pure Vue + window.frappe (no bare frappe-ui/@framework imports) so it
     bundles cleanly inside every Facturation page island. -->
<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";

const frappe = window.frappe;
const __ = window.__ || ((s) => s);

const props = defineProps({
	open: { type: Boolean, default: false },
	sourceDoctype: { type: String, required: true },
	sourceName: { type: String, default: "" },
	suggestedLines: { type: Array, default: () => [] },
	sourceMeta: { type: Object, default: () => ({}) },
});

const emit = defineEmits(["close", "saved"]);

const ENTRIES_API = "erpnext.custom_modules.entries.api";
const DECL_ENGINE = "erpnext.custom_modules.entries.declaration_engine";
const COMPTE_SEARCH = "erpnext.custom_modules.organization.tiers_accounts.compte_search";

const ENTRY_DOCTYPE_MAP = {
	"Facture Achat": "Payable Transaction",
	"RS Achat": "Payable Transaction",
	"Releve Achat": "Payable Transaction",
	"Lettre de Change": "Payable Transaction",
	"Facture Vente": "Receivable Transaction",
	"RS Vente": "Receivable Transaction",
	"Releve Vente": "Receivable Transaction",
	"Releve Bancaire": "Treasury Transaction",
	"Remise de Cheque": "Treasury Transaction",
	"Versement Espece": "Treasury Transaction",
	Mensuelle: "Declaration Transaction",
};

const PAGE_BY_ENTRY = {
	"Payable Transaction": "payable",
	"Receivable Transaction": "receivable",
	"Treasury Transaction": "treasury",
	"Declaration Transaction": "declaration",
};

const DEFAULT_JOURNAL_MAP = {
	"Payable Transaction": "AC",
	"Receivable Transaction": "VT",
	"Treasury Transaction": "BQ",
	"Declaration Transaction": "DC",
};

const BADGE_CLASS_MAP = {
	"Payable Transaction": "bg-blue-50 text-blue-700 border-blue-200",
	"Receivable Transaction": "bg-emerald-50 text-emerald-700 border-emerald-200",
	"Treasury Transaction": "bg-amber-50 text-amber-800 border-amber-200",
	"Declaration Transaction": "bg-purple-50 text-purple-700 border-purple-200",
};

const MONTHS = [
	{ value: "01", label: "01 — Janvier" },
	{ value: "02", label: "02 — Février" },
	{ value: "03", label: "03 — Mars" },
	{ value: "04", label: "04 — Avril" },
	{ value: "05", label: "05 — Mai" },
	{ value: "06", label: "06 — Juin" },
	{ value: "07", label: "07 — Juillet" },
	{ value: "08", label: "08 — Août" },
	{ value: "09", label: "09 — Septembre" },
	{ value: "10", label: "10 — Octobre" },
	{ value: "11", label: "11 — Novembre" },
	{ value: "12", label: "12 — Décembre" },
];

const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};
const fmt3 = (v) => {
	const n = Math.round(flt(v) * 1000) / 1000;
	const [i, d] = Math.abs(n).toFixed(3).split(".");
	return `${n < -0.0004 ? "−" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
};

const entry_doctype = computed(() => ENTRY_DOCTYPE_MAP[props.sourceDoctype] || "");
const is_declaration = computed(() => entry_doctype.value === "Declaration Transaction");
const entry_page = computed(() => PAGE_BY_ENTRY[entry_doctype.value] || "");
const badge_cls = computed(() => BADGE_CLASS_MAP[entry_doctype.value] || "bg-slate-100 text-slate-700 border-slate-200");
const show_tresorerie = computed(() => Boolean(Number(frappe.boot?.axeane_context?.flux_tresorerie_autorise)));

const loading = ref(false);
const saving = ref(false);
const error_msg = ref("");
const info_msg = ref("");
const mode = ref("creation"); // creation | modify | inspect
const can_modify = ref(true);
const used_suggestions = ref(false);

const journal_options = ref([]);
const tresorerie_options = ref([]);
const model_options = ref([]);
const selected_model = ref("");

const party_rule = ref({ prefix: "", side: "", label: "" });

const form = ref({
	name: "",
	mvt: "",
	journal: "AC",
	devise: "TND",
	date_operation: "",
	ref_doc: "",
	libelle: "",
	apply_libelle_to_lines: 0,
	status: "Brouillon",
	lines: [],
});

// Declaration Transaction compact state
const decl_form = ref({
	name: "",
	mois: "",
	type_declaration: "Principale",
	status: "Brouillon",
	tva_a_payer: 0,
	credit_suivant: 0,
	total_a_payer: 0,
});

// Account autocomplete state
const active_acc_idx = ref(-1);
const acc_suggestions = ref([]);
const acc_loading = ref(false);
let acc_timer = null;

function empty_line() {
	return {
		account: "",
		account_label: "",
		suggested_account: "",
		libelle: "",
		tresorerie: "",
		debit: "",
		credit: "",
	};
}

const total_debit = computed(() =>
	Math.round(form.value.lines.reduce((s, l) => s + flt(l.debit), 0) * 1000) / 1000
);
const total_credit = computed(() =>
	Math.round(form.value.lines.reduce((s, l) => s + flt(l.credit), 0) * 1000) / 1000
);
const diff = computed(() => Math.round((total_debit.value - total_credit.value) * 1000) / 1000);
const is_balanced = computed(() => Math.abs(diff.value) <= 0.001);
const editable = computed(() => mode.value !== "inspect" && can_modify.value);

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
				const txt = (msgs || [])
					.map((m) => (typeof m === "string" ? JSON.parse(m)?.message : m?.message))
					.filter(Boolean)
					.join(" · ");
				if (txt) return txt;
			} catch {
				// ignore
			}
		}
	}
	return __("Une erreur est survenue.");
}

async function load_options() {
	try {
		const jrows = await frappe.xcall("frappe.client.get_list", {
			doctype: "Journal",
			filters: { disabled: 0 },
			fields: ["name", "journal_name"],
			order_by: "name asc",
			limit_page_length: 100,
		});
		journal_options.value = (jrows || []).map((j) => ({
			value: j.name,
			label: j.journal_name ? `${j.name} — ${j.journal_name}` : j.name,
		}));
	} catch (_e) {
		journal_options.value = [];
	}

	if (show_tresorerie.value) {
		try {
			tresorerie_options.value = (await frappe.xcall(`${ENTRIES_API}.get_tresorerie_options`)) || [];
		} catch (_e) {
			tresorerie_options.value = [];
		}
	}
}

async function load_models(journal) {
	if (!journal) {
		model_options.value = [];
		return;
	}
	try {
		model_options.value = (await frappe.xcall(`${ENTRIES_API}.get_journal_models`, { journal })) || [];
	} catch (_e) {
		model_options.value = [];
	}
}

async function hydrate_account_labels(lines) {
	const ids = [...new Set((lines || []).map((l) => l.account).filter(Boolean))];
	if (!ids.length) return lines;
	try {
		const rows = await frappe.xcall("frappe.client.get_list", {
			doctype: "Chart of Account",
			filters: { name: ["in", ids] },
			fields: ["name", "account_number", "account_name"],
			limit_page_length: ids.length,
		});
		const map = {};
		(rows || []).forEach((r) => {
			map[r.name] = r.account_number ? `${r.account_number} · ${r.account_name}` : r.name;
		});
		return lines.map((l) => ({
			...l,
			account_label: l.account_label || map[l.account] || l.account || "",
		}));
	} catch (_e) {
		return lines;
	}
}

async function apply_suggested_lines() {
	if (!props.suggestedLines?.length) {
		info_msg.value = __("Aucune suggestion OCR/LLM disponible pour ce document.");
		return;
	}
	loading.value = true;
	error_msg.value = "";
	try {
		const resolved = await frappe.xcall(`${ENTRIES_API}.resolve_suggested_lines`, {
			entry_doctype: entry_doctype.value,
			source_doctype: props.sourceDoctype,
			source_name: props.sourceName || "",
			lines: JSON.stringify(props.suggestedLines),
		});
		form.value.lines = (resolved || []).map((l) => ({
			account: l.account || "",
			account_label: l.account_number ? `${l.account_number} · ${l.account_name}` : "",
			suggested_account: l.suggested_account || "",
			libelle: l.libelle || "",
			tresorerie: l.tresorerie || "",
			debit: l.debit ? l.debit : "",
			credit: l.credit ? l.credit : "",
		}));
		used_suggestions.value = true;
		const unmatched = form.value.lines.filter((l) => !l.account).length;
		if (unmatched) {
			info_msg.value = __(
				"{0} ligne(s) pré-remplie(s) depuis les suggestions OCR/LLM. Vérifiez/choisissez le compte exact pour {1} ligne(s).",
				[form.value.lines.length, unmatched]
			);
		} else {
			info_msg.value = __("Toutes les lignes suggérées ont été associées au plan comptable.");
		}
	} catch (err) {
		error_msg.value = extract_error(err);
	} finally {
		loading.value = false;
	}
}

async function apply_selected_model() {
	if (!selected_model.value) return;
	try {
		const res = await frappe.xcall(`${ENTRIES_API}.get_journal_model_lines`, { model: selected_model.value });
		const raw = (res?.lines || []).map((l) => ({
			account: l.account || "",
			account_label: "",
			suggested_account: "",
			libelle: l.libelle || "",
			tresorerie: "",
			debit: flt(l.debit) || "",
			credit: flt(l.credit) || "",
		}));
		form.value.lines = await hydrate_account_labels(raw);
		used_suggestions.value = false;
		info_msg.value = __("Modèle « {0} » appliqué.", [res?.model_name || selected_model.value]);
		selected_model.value = "";
	} catch (err) {
		error_msg.value = extract_error(err);
	}
}

async function init_drawer() {
	error_msg.value = "";
	info_msg.value = "";
	used_suggestions.value = false;
	active_acc_idx.value = -1;
	acc_suggestions.value = [];

	if (!props.open || !entry_doctype.value) return;

	if (!props.sourceName) {
		error_msg.value = __("Enregistrez d'abord le document pour générer son MVT et comptabiliser l'écriture.");
		return;
	}

	loading.value = true;
	try {
		await load_options();

		const target = await frappe.xcall(`${ENTRIES_API}.open_entry`, {
			source_doctype: props.sourceDoctype,
			source_name: props.sourceName,
			mode: "auto",
		});

		mode.value = target?.mode || "creation";
		can_modify.value = target?.can_modify !== false;

		if (is_declaration.value) {
			const defaults = target?.defaults || {};
			if (target?.name && mode.value !== "creation") {
				const loaded = await frappe.xcall("frappe.client.get", {
					doctype: "Declaration Transaction",
					name: target.name,
				});
				decl_form.value = {
					name: loaded.name,
					mois: loaded.mois || defaults.mois || "",
					type_declaration: loaded.type_declaration || "Principale",
					status: loaded.status || "Brouillon",
					tva_a_payer: flt(loaded.tva_a_payer),
					credit_suivant: flt(loaded.credit_suivant),
					total_a_payer: flt(loaded.total_a_payer),
				};
			} else {
				decl_form.value = {
					name: "",
					mois: defaults.mois || props.sourceMeta?.period_month || "",
					type_declaration: "Principale",
					status: "Brouillon",
					tva_a_payer: 0,
					credit_suivant: 0,
					total_a_payer: 0,
				};
			}
			return;
		}

		// Payable / Receivable / Treasury
		if (target?.name && mode.value !== "creation") {
			const loaded = await frappe.xcall("frappe.client.get", {
				doctype: entry_doctype.value,
				name: target.name,
			});
			const hydrated = await hydrate_account_labels(
				(loaded.lines || []).map((l) => ({
					account: l.account || "",
					account_label: "",
					suggested_account: "",
					libelle: l.libelle || "",
					tresorerie: l.tresorerie || "",
					debit: flt(l.debit) || "",
					credit: flt(l.credit) || "",
				}))
			);
			form.value = {
				name: loaded.name,
				mvt: loaded.mvt || loaded.name,
				journal: loaded.journal || DEFAULT_JOURNAL_MAP[entry_doctype.value] || "AC",
				devise: loaded.devise || "TND",
				date_operation: loaded.date_operation || frappe.datetime?.get_today?.() || "",
				ref_doc: loaded.ref_doc || "",
				libelle: loaded.libelle || "",
				apply_libelle_to_lines: loaded.apply_libelle_to_lines ? 1 : 0,
				status: loaded.status || "Brouillon",
				lines: hydrated.length ? hydrated : [empty_line(), empty_line()],
			};
			const defaults = await frappe.xcall(`${ENTRIES_API}.get_entry_defaults`, {
				entry_doctype: entry_doctype.value,
				source_doctype: props.sourceDoctype,
				source_name: props.sourceName,
			});
			party_rule.value = {
				prefix: defaults.tiers_prefix || "",
				side: defaults.tiers_side || "",
				label: defaults.tiers_label || "",
			};
			await load_models(form.value.journal);
		} else {
			const defaults = await frappe.xcall(`${ENTRIES_API}.get_entry_defaults`, {
				entry_doctype: entry_doctype.value,
				source_doctype: props.sourceDoctype,
				source_name: props.sourceName,
			});
			party_rule.value = {
				prefix: defaults.tiers_prefix || "",
				side: defaults.tiers_side || "",
				label: defaults.tiers_label || "",
			};
			const j_code = defaults.journal || DEFAULT_JOURNAL_MAP[entry_doctype.value] || "AC";
			form.value = {
				name: "",
				mvt: defaults.mvt || "",
				journal: j_code,
				devise: "TND",
				date_operation: props.sourceMeta?.posting_date || frappe.datetime?.get_today?.() || "",
				ref_doc: defaults.ref_doc || props.sourceMeta?.reference_number || "",
				libelle: `${props.sourceDoctype} ${defaults.ref_doc || props.sourceName}`.trim(),
				apply_libelle_to_lines: 0,
				status: "Brouillon",
				lines: [empty_line(), empty_line()],
			};
			await load_models(j_code);

			// Prioritize OCR/LLM previewLines passed from Facturation!
			if (props.suggestedLines?.length) {
				await apply_suggested_lines();
			} else if ((defaults.lines || []).length) {
				const hydrated = await hydrate_account_labels(
					defaults.lines.map((l) => ({
						account: l.account || "",
						account_label: "",
						suggested_account: "",
						libelle: l.libelle || "",
						tresorerie: "",
						debit: "",
						credit: "",
					}))
				);
				form.value.lines = hydrated;
			}
		}
	} catch (err) {
		error_msg.value = extract_error(err);
	} finally {
		loading.value = false;
	}
}

function on_account_input(idx, val) {
	active_acc_idx.value = idx;
	form.value.lines[idx].account_label = val;
	form.value.lines[idx].account = "";
	clearTimeout(acc_timer);
	acc_loading.value = true;
	acc_timer = setTimeout(async () => {
		try {
			const rows = await frappe.xcall(COMPTE_SEARCH, {
				doctype: "Chart of Account",
				txt: val || "",
				searchfield: "name",
				start: 0,
				page_len: 30,
			});
			acc_suggestions.value = rows || [];
		} catch (_e) {
			acc_suggestions.value = [];
		} finally {
			acc_loading.value = false;
		}
	}, 180);
}

function on_account_focus(idx) {
	active_acc_idx.value = idx;
	on_account_input(idx, form.value.lines[idx].account_label || "");
}

function pick_account(idx, row) {
	form.value.lines[idx].account = row.name;
	form.value.lines[idx].account_label = `${row.account_number} · ${row.account_name}`;
	active_acc_idx.value = -1;
	acc_suggestions.value = [];
}

function close_dropdown_delayed() {
	setTimeout(() => {
		active_acc_idx.value = -1;
	}, 160);
}

function add_line() {
	form.value.lines.push(empty_line());
}
function remove_line(idx) {
	if (form.value.lines.length <= 1) return;
	form.value.lines.splice(idx, 1);
}

function auto_balance_row(idx) {
	const cur_d = flt(form.value.lines[idx].debit);
	const cur_c = flt(form.value.lines[idx].credit);
	const remaining = Math.round((total_debit.value - cur_d - (total_credit.value - cur_c)) * 1000) / 1000;
	if (remaining > 0) {
		form.value.lines[idx].debit = "";
		form.value.lines[idx].credit = remaining;
	} else if (remaining < 0) {
		form.value.lines[idx].credit = "";
		form.value.lines[idx].debit = Math.abs(remaining);
	}
}

async function save_entry() {
	error_msg.value = "";
	if (!props.sourceName) {
		error_msg.value = __("Enregistrez d'abord le document source.");
		return;
	}
	const clean_lines = form.value.lines
		.filter((l) => l.account || flt(l.debit) || flt(l.credit))
		.map((l) => ({
			account: l.account,
			libelle: l.libelle || "",
			tresorerie: l.tresorerie || "",
			debit: flt(l.debit),
			credit: flt(l.credit),
		}));

	if (clean_lines.length < 2) {
		error_msg.value = __("Une écriture nécessite au moins deux lignes.");
		return;
	}
	if (clean_lines.some((l) => !l.account)) {
		error_msg.value = __("Sélectionnez un compte du plan comptable pour chaque ligne.");
		return;
	}
	if (!is_balanced.value) {
		error_msg.value = __("L'écriture n'est pas équilibrée (écart : {0} TND).", [fmt3(diff.value)]);
		return;
	}

	const payload = {
		doctype: entry_doctype.value,
		date_operation: form.value.date_operation || frappe.datetime?.get_today?.(),
		journal: form.value.journal,
		devise: form.value.devise || "TND",
		ref_doc: form.value.ref_doc || "",
		libelle: form.value.libelle || "",
		apply_libelle_to_lines: form.value.apply_libelle_to_lines ? 1 : 0,
		source_doctype: props.sourceDoctype,
		source_name: props.sourceName,
		lines: clean_lines,
	};

	saving.value = true;
	try {
		let saved;
		if (form.value.name) {
			saved = await frappe.xcall("frappe.client.save", { doc: { ...payload, name: form.value.name } });
		} else {
			saved = await frappe.xcall("frappe.client.insert", { doc: payload });
		}
		form.value.name = saved.name;
		form.value.mvt = saved.mvt || saved.name;
		form.value.status = saved.status || "Comptabilise";
		mode.value = "modify";
		frappe.show_alert({ message: __("Écriture comptabilisée : {0}", [saved.name]), indicator: "green" });
		emit("saved", { entry: saved.name, entry_doctype: entry_doctype.value, entry_status: "Comptabilisee" });
	} catch (err) {
		error_msg.value = extract_error(err);
	} finally {
		saving.value = false;
	}
}

async function compute_declaration() {
	error_msg.value = "";
	if (!decl_form.value.mois) {
		error_msg.value = __("Choisissez le mois de la déclaration.");
		return;
	}
	saving.value = true;
	try {
		const res = await frappe.xcall(`${DECL_ENGINE}.compute_declaration`, {
			mois: decl_form.value.mois,
			type_declaration: decl_form.value.type_declaration || "Principale",
			mensuelle: props.sourceName || "",
		});
		decl_form.value.name = res?.name || decl_form.value.name;
		decl_form.value.tva_a_payer = flt(res?.tva_a_payer);
		decl_form.value.credit_suivant = flt(res?.credit_suivant);
		decl_form.value.total_a_payer = flt(res?.total_a_payer);
		frappe.show_alert({ message: __("Déclaration calculée : {0}", [res?.name || ""]), indicator: "green" });
		emit("saved", { entry: res?.name || "", entry_doctype: "Declaration Transaction", entry_status: "Comptabilisee" });
	} catch (err) {
		error_msg.value = extract_error(err);
	} finally {
		saving.value = false;
	}
}

function open_full_page() {
	if (!entry_page.value) return;
	if (is_declaration.value && decl_form.value.name) {
		frappe.set_route(entry_page.value, "inspect", decl_form.value.name);
	} else if (form.value.name) {
		frappe.set_route(entry_page.value, "modify", form.value.name);
	} else {
		frappe.set_route(entry_page.value, "creation", {
			source_doctype: props.sourceDoctype,
			source_name: props.sourceName,
		});
	}
	emit("close");
}

function on_keydown(e) {
	if (e.key === "Escape" && props.open) emit("close");
}

watch(() => props.open, (isOpen) => {
	if (isOpen) init_drawer();
});
watch(
	() => [form.value.libelle, form.value.apply_libelle_to_lines],
	([lib, apply]) => {
		if (apply && lib) form.value.lines.forEach((l) => { l.libelle = lib; });
	}
);

onMounted(() => window.addEventListener("keydown", on_keydown));
onUnmounted(() => {
	clearTimeout(acc_timer);
	window.removeEventListener("keydown", on_keydown);
});
</script>

<template>
	<div v-if="open" class="fixed inset-0 z-[1065] flex justify-end">
		<!-- Backdrop: closes panel on outside click -->
		<div class="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]" @click="emit('close')"></div>

		<aside class="relative z-10 flex h-full w-full max-w-[880px] flex-col border-l border-slate-300 bg-white shadow-2xl">
			<!-- Header -->
			<div class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-5 py-3">
				<div class="min-w-0">
					<div class="flex flex-wrap items-center gap-2">
						<h3 class="text-sm font-bold text-slate-900">{{ __("Saisie écriture") }}</h3>
						<span class="inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold" :class="badge_cls">
							{{ __(entry_doctype) }}
						</span>
						<span
							v-if="!is_declaration && form.mvt"
							class="rounded bg-white px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700 border border-slate-200"
						>
							{{ form.mvt }}
						</span>
						<span
							v-if="!is_declaration && form.status"
							class="rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
							:class="form.status === 'Comptabilise' ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-800'"
						>
							{{ form.status }}
						</span>
					</div>
					<p class="mt-0.5 truncate text-[11px] text-slate-500">
						{{ __(sourceDoctype) }} · {{ sourceName || __("Document non enregistré") }}
						<span v-if="party_rule.label" class="ml-2 text-slate-400">
							({{ party_rule.prefix }}* {{ party_rule.label }} → {{ party_rule.side }})
						</span>
					</p>
				</div>

				<div class="flex shrink-0 items-center gap-1.5">
					<button
						v-if="sourceName"
						type="button"
						class="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
						@click="open_full_page"
					>
						{{ __("Pleine page ↗") }}
					</button>
					<button
						type="button"
						class="inline-flex h-8 w-8 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900"
						:title="__('Fermer')"
						@click="emit('close')"
					>
						✕
					</button>
				</div>
			</div>

			<!-- Body -->
			<div class="min-h-0 flex-1 overflow-y-auto p-5 space-y-4">
				<div v-if="error_msg" class="rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
					{{ error_msg }}
				</div>
				<div v-if="info_msg && !error_msg" class="rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs text-blue-700">
					{{ info_msg }}
				</div>

				<div v-if="loading" class="flex items-center justify-center py-16 text-xs text-slate-500">
					{{ __("Chargement de l'écriture...") }}
				</div>

				<!-- DECLARATION TRANSACTION (Mensuelle) -->
				<template v-else-if="is_declaration && sourceName">
					<div class="rounded-lg border border-slate-200 bg-white p-4 space-y-4">
						<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
							<div>
								<label class="mb-1 block text-[11px] font-semibold text-slate-600">{{ __("Mois") }}</label>
								<select v-model="decl_form.mois" class="h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-xs">
									<option v-for="m in MONTHS" :key="m.value" :value="m.value">{{ m.label }}</option>
								</select>
							</div>
							<div>
								<label class="mb-1 block text-[11px] font-semibold text-slate-600">{{ __("Type") }}</label>
								<select v-model="decl_form.type_declaration" class="h-9 w-full rounded-md border border-slate-300 bg-white px-2.5 text-xs">
									<option value="Principale">{{ __("Principale") }}</option>
									<option value="Complementaire">{{ __("Complémentaire") }}</option>
								</select>
							</div>
						</div>

						<div class="grid grid-cols-3 gap-3">
							<div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
								<div class="text-[10.5px] font-semibold uppercase text-slate-500">{{ __("TVA à payer") }}</div>
								<div class="mt-1 font-mono text-sm font-bold text-slate-900">{{ fmt3(decl_form.tva_a_payer) }}</div>
							</div>
							<div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
								<div class="text-[10.5px] font-semibold uppercase text-slate-500">{{ __("Crédit suivant") }}</div>
								<div class="mt-1 font-mono text-sm font-bold text-blue-700">{{ fmt3(decl_form.credit_suivant) }}</div>
							</div>
							<div class="rounded-lg border border-slate-200 bg-slate-50 p-3">
								<div class="text-[10.5px] font-semibold uppercase text-slate-500">{{ __("Total à payer") }}</div>
								<div class="mt-1 font-mono text-sm font-bold text-emerald-700">{{ fmt3(decl_form.total_a_payer) }}</div>
							</div>
						</div>
					</div>
				</template>

				<!-- PAYABLE / RECEIVABLE / TREASURY -->
				<template v-else-if="sourceName">
					<!-- Header fields -->
					<div class="grid grid-cols-2 gap-3 rounded-lg border border-slate-200 bg-slate-50/60 p-3.5 sm:grid-cols-4">
						<div>
							<label class="mb-1 block text-[10.5px] font-semibold uppercase text-slate-500">{{ __("Journal") }}</label>
							<select
								v-model="form.journal"
								class="h-8 w-full rounded-md border border-slate-300 bg-white px-2 text-xs"
								:disabled="!editable"
								@change="load_models(form.journal)"
							>
								<option v-for="j in journal_options" :key="j.value" :value="j.value">{{ j.label }}</option>
							</select>
						</div>
						<div>
							<label class="mb-1 block text-[10.5px] font-semibold uppercase text-slate-500">{{ __("Date op.") }}</label>
							<input
								v-model="form.date_operation"
								type="date"
								class="h-8 w-full rounded-md border border-slate-300 bg-slate-100 px-2 font-mono text-xs text-slate-700"
								disabled
							/>
						</div>
						<div>
							<label class="mb-1 block text-[10.5px] font-semibold uppercase text-slate-500">{{ __("Réf / N° doc") }}</label>
							<input
								v-model="form.ref_doc"
								type="text"
								class="h-8 w-full rounded-md border border-slate-300 bg-white px-2 font-mono text-xs"
								:disabled="!editable"
							/>
						</div>
						<div>
							<label class="mb-1 block text-[10.5px] font-semibold uppercase text-slate-500">{{ __("Devise") }}</label>
							<input
								v-model="form.devise"
								type="text"
								class="h-8 w-full rounded-md border border-slate-300 bg-white px-2 font-mono text-xs"
								:disabled="!editable"
							/>
						</div>
						<div class="col-span-2 sm:col-span-3">
							<label class="mb-1 block text-[10.5px] font-semibold uppercase text-slate-500">{{ __("Libellé général") }}</label>
							<input
								v-model="form.libelle"
								type="text"
								class="h-8 w-full rounded-md border border-slate-300 bg-white px-2.5 text-xs"
								:disabled="!editable"
							/>
						</div>
						<div class="flex items-end pb-1">
							<label class="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
								<input v-model="form.apply_libelle_to_lines" type="checkbox" :true-value="1" :false-value="0" :disabled="!editable" />
								{{ __("Appliquer lignes") }}
							</label>
						</div>
					</div>

					<!-- Toolbar: Suggestions & Model -->
					<div v-if="editable" class="flex flex-wrap items-center justify-between gap-2">
						<div class="flex flex-wrap items-center gap-2">
							<button
								v-if="suggestedLines?.length"
								type="button"
								class="inline-flex h-8 items-center gap-1.5 rounded-md border border-blue-200 bg-blue-50 px-3 text-[11.5px] font-semibold text-blue-700 hover:bg-blue-100"
								@click="apply_suggested_lines"
							>
								{{ __("Recharger suggestions OCR/LLM ({0})", [suggestedLines.length]) }}
							</button>
							<select
								v-if="model_options.length"
								v-model="selected_model"
								class="h-8 rounded-md border border-slate-300 bg-white px-2 text-[11.5px] text-slate-700"
								@change="apply_selected_model"
							>
								<option value="">{{ __("Appliquer un modèle...") }}</option>
								<option v-for="m in model_options" :key="m.name" :value="m.name">
									{{ m.model_name }} ({{ m.line_count }})
								</option>
							</select>
						</div>
						<button
							type="button"
							class="inline-flex h-8 items-center rounded-md border border-slate-300 bg-white px-3 text-[11.5px] font-semibold text-slate-700 hover:bg-slate-50"
							@click="add_line"
						>
							+ {{ __("Ligne") }}
						</button>
					</div>

					<!-- Lines Grid -->
					<div class="overflow-visible rounded-lg border border-slate-200 bg-white">
						<table class="w-full border-collapse text-left text-xs">
							<thead>
								<tr class="border-b border-slate-200 bg-slate-50 text-[10.5px] font-semibold uppercase text-slate-500">
									<th class="px-2.5 py-2 w-[34%]">{{ __("Compte") }}</th>
									<th class="px-2 py-2">{{ __("Libellé") }}</th>
									<th v-if="show_tresorerie" class="px-2 py-2 w-28">{{ __("Tréso.") }}</th>
									<th class="px-2 py-2 w-28 text-right">{{ __("Débit") }}</th>
									<th class="px-2 py-2 w-28 text-right">{{ __("Crédit") }}</th>
									<th v-if="editable" class="px-2 py-2 w-14 text-center"></th>
								</tr>
							</thead>
							<tbody class="divide-y divide-slate-100">
								<tr v-for="(line, idx) in form.lines" :key="idx" class="align-top">
									<td class="relative px-2 py-2">
										<input
											:value="line.account_label"
											type="text"
											class="h-8 w-full rounded-md border px-2 font-mono text-[11.5px] outline-none focus:border-blue-500"
											:class="line.account ? 'border-slate-300 bg-white' : 'border-amber-400 bg-amber-50/50'"
											:placeholder="__('Chercher compte (401, 607...)')"
											:disabled="!editable"
											@focus="on_account_focus(idx)"
											@input="on_account_input(idx, $event.target.value)"
											@blur="close_dropdown_delayed"
										/>
										<div
											v-if="line.suggested_account && !line.account"
											class="mt-0.5 truncate text-[10px] font-medium text-amber-700"
											:title="line.suggested_account"
										>
											{{ __("Suggestion :") }} {{ line.suggested_account }}
										</div>
										<div
											v-else-if="line.suggested_account && used_suggestions"
											class="mt-0.5 truncate text-[10px] text-slate-400"
											:title="line.suggested_account"
										>
											{{ line.suggested_account }}
										</div>
										<!-- Dropdown -->
										<div
											v-if="editable && active_acc_idx === idx && (acc_suggestions.length || acc_loading)"
											class="absolute left-2 right-2 top-10 z-50 max-h-52 overflow-auto rounded-md border border-slate-200 bg-white shadow-lg"
										>
											<div v-if="acc_loading" class="px-3 py-2 text-[11px] text-slate-400">{{ __("Recherche...") }}</div>
											<button
												v-for="opt in acc_suggestions"
												:key="opt.name"
												type="button"
												class="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[11.5px] hover:bg-blue-50"
												@mousedown.prevent="pick_account(idx, opt)"
											>
												<span class="font-mono font-semibold text-slate-900">{{ opt.account_number }}</span>
												<span class="truncate text-slate-600">{{ opt.account_name }}</span>
											</button>
										</div>
									</td>
									<td class="px-2 py-2">
										<input
											v-model="line.libelle"
											type="text"
											class="h-8 w-full rounded-md border border-slate-300 bg-white px-2 text-[11.5px]"
											:disabled="!editable"
										/>
									</td>
									<td v-if="show_tresorerie" class="px-2 py-2">
										<select
											v-model="line.tresorerie"
											class="h-8 w-full rounded-md border border-slate-300 bg-white px-1.5 text-[11px]"
											:disabled="!editable"
										>
											<option value="">—</option>
											<option v-for="t in tresorerie_options" :key="t.name" :value="t.name">{{ t.libelle || t.name }}</option>
										</select>
									</td>
									<td class="px-2 py-2">
										<input
											v-model="line.debit"
											type="number"
											step="0.001"
											min="0"
											class="h-8 w-full rounded-md border border-slate-300 bg-white px-2 text-right font-mono text-[11.5px]"
											:disabled="!editable"
											@focus="if (flt(line.debit) === 0 && flt(line.credit) === 0 && diff < 0) line.debit = Math.abs(diff);"
										/>
									</td>
									<td class="px-2 py-2">
										<input
											v-model="line.credit"
											type="number"
											step="0.001"
											min="0"
											class="h-8 w-full rounded-md border border-slate-300 bg-white px-2 text-right font-mono text-[11.5px]"
											:disabled="!editable"
											@focus="if (flt(line.credit) === 0 && flt(line.debit) === 0 && diff > 0) line.credit = diff;"
										/>
									</td>
									<td v-if="editable" class="px-1 py-2 text-center whitespace-nowrap">
										<button
											type="button"
											class="mr-0.5 rounded px-1 py-1 text-[10px] font-semibold text-blue-600 hover:bg-blue-50"
											:title="__('Équilibrer cette ligne')"
											@click="auto_balance_row(idx)"
										>
											=
										</button>
										<button
											type="button"
											class="rounded px-1.5 py-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
											:title="__('Supprimer la ligne')"
											@click="remove_line(idx)"
										>
											×
										</button>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</template>
			</div>

			<!-- Sticky Footer -->
			<div class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50 px-5 py-3">
				<div v-if="!is_declaration && sourceName" class="flex flex-wrap items-center gap-4 text-xs">
					<div>
						<span class="text-slate-500">{{ __("Débit") }} :</span>
						<span class="ml-1 font-mono font-bold text-slate-900">{{ fmt3(total_debit) }}</span>
					</div>
					<div>
						<span class="text-slate-500">{{ __("Crédit") }} :</span>
						<span class="ml-1 font-mono font-bold text-slate-900">{{ fmt3(total_credit) }}</span>
					</div>
					<span
						class="rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
						:class="is_balanced ? 'bg-emerald-100 text-emerald-700' : 'bg-red-100 text-red-700'"
					>
						{{ is_balanced ? __("Équilibré") : __("Écart : {0}", [fmt3(diff)]) }}
					</span>
				</div>
				<div v-else class="text-xs text-slate-500">
					{{ __("Les modifications sont comptabilisées dans le grand livre.") }}
				</div>

				<div class="flex items-center gap-2">
					<button
						type="button"
						class="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
						@click="emit('close')"
					>
						{{ __("Fermer") }}
					</button>
					<button
						v-if="is_declaration && sourceName"
						type="button"
						class="rounded-md bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
						:disabled="saving"
						@click="compute_declaration"
					>
						{{ saving ? __("Calcul...") : __("Calculer la déclaration") }}
					</button>
					<button
						v-else-if="editable && sourceName"
						type="button"
						class="rounded-md bg-slate-900 px-4 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
						:disabled="saving || !is_balanced"
						@click="save_entry"
					>
						{{ saving ? __("Enregistrement...") : (form.name ? __("Mettre à jour") : __("Comptabiliser")) }}
					</button>
				</div>
			</div>
		</aside>
	</div>
</template>

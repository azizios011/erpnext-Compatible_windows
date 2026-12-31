<script setup>
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref, watch } from "vue";
import { Badge, Button, Dialog, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.organization.master_data_api";
const PAGE = "exercice-view";

const STATUS_OPTIONS = [
	{ label: __("Ouvert"), value: "Ouvert" },
	{ label: __("Clôturé"), value: "Cloture" },
];

const STATUS_FILTERS = [
	{ label: __("Tous"), value: "all" },
	{ label: __("Ouverts"), value: "Ouvert" },
	{ label: __("Clôturés"), value: "Cloture" },
];

const render_error = ref(null);
onErrorCaptured((error, _inst, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

const mode = computed(() => {
	if (!props.route?.length) return "list";
	return props.route[0] === "new" ? "new" : "record";
});
const record_name = computed(() => (mode.value === "record" ? props.route[0] : ""));

const entreprises = ref([]);
const active_entreprise = ref("");
const perms = ref({ can_create: false, can_write: false, can_delete: false });
const record_perms = ref({ can_write: false, can_delete: false });

const rows = ref([]);
const stats = ref({ total: 0, ouvert: 0, cloture: 0, entreprises: 0 });
const search = ref("");
const filter_entreprise = ref("all");
const filter_status = ref("all");
const loading = ref(false);

const current_year = new Date().getFullYear();
const form = ref({
	entreprise: "",
	entreprise_label: "",
	annee: current_year,
	libelle: `EX ${current_year}`,
	date_debut: "",
	date_fin: "",
	status: "Ouvert",
});

const saving = ref(false);
const form_error = ref("");
const delete_dialog = ref(false);
const deleting = ref(false);

const entreprise_filter_options = computed(() => [
	{ label: __("Toutes entreprises"), value: "all" },
	...entreprises.value.map((e) => ({
		label: e.raison_sociale ? `${e.code || e.name} — ${e.raison_sociale}` : e.name,
		value: e.name,
	})),
]);

const entreprise_select_options = computed(() =>
	entreprises.value.map((e) => ({
		label: e.raison_sociale ? `${e.code || e.name} — ${e.raison_sociale}` : e.name,
		value: e.name,
	}))
);

const can_edit_form = computed(() => (mode.value === "new" ? perms.value.can_create : record_perms.value.can_write));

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

function clear_desk_buttons() {
	if (window.frappe?.get_route?.()?.[0] !== PAGE) return;
	const p = window.frappe?.get_current_page?.() || window.cur_page?.page?.page;
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}

function load_context() {
	return frappe.xcall(`${API}.get_exercice_context`).then((res) => {
		entreprises.value = res?.entreprises || [];
		active_entreprise.value = res?.active_entreprise || "";
		perms.value = res?.permissions || perms.value;
		if (active_entreprise.value && filter_entreprise.value === "all") {
			filter_entreprise.value = active_entreprise.value;
		}
	});
}

function load_list() {
	loading.value = true;
	frappe
		.xcall(`${API}.list_exercices`, {
			search: search.value,
			entreprise: filter_entreprise.value,
			status: filter_status.value,
		})
		.then((res) => {
			rows.value = res?.rows || [];
			stats.value = res?.stats || { total: 0, ouvert: 0, cloture: 0, entreprises: 0 };
			if (res?.permissions) perms.value = res.permissions;
		})
		.finally(() => {
			loading.value = false;
		});
}

function apply_default_dates() {
	if (mode.value !== "new") return;
	const ent = form.value.entreprise;
	const yr = Number(form.value.annee || 0);
	form.value.libelle = yr > 0 ? `EX ${yr}` : "";
	if (!ent || yr <= 0) return;
	frappe
		.xcall(`${API}.get_exercice_default_dates`, { entreprise: ent, annee: yr })
		.then((res) => {
			if (res?.date_debut) form.value.date_debut = res.date_debut;
			if (res?.date_fin) form.value.date_fin = res.date_fin;
			if (res?.libelle) form.value.libelle = res.libelle;
		})
		.catch(() => {});
}

function load_record() {
	form_error.value = "";
	if (mode.value === "new") {
		const default_ent =
			props.query?.entreprise ||
			(filter_entreprise.value !== "all" ? filter_entreprise.value : "") ||
			active_entreprise.value ||
			entreprises.value[0]?.name ||
			"";
		form.value = {
			entreprise: default_ent,
			entreprise_label: "",
			annee: current_year,
			libelle: `EX ${current_year}`,
			date_debut: "",
			date_fin: "",
			status: "Ouvert",
		};
		emit("title", __("Nouvel Exercice"));
		apply_default_dates();
		return;
	}
	if (mode.value !== "record") {
		emit("title", __("Exercices"));
		load_list();
		return;
	}
	loading.value = true;
	frappe
		.xcall(`${API}.get_exercice`, { name: record_name.value })
		.then((res) => {
			const doc = res?.doc || {};
			form.value = {
				entreprise: doc.entreprise || "",
				entreprise_label: doc.entreprise_label || doc.entreprise || "",
				annee: Number(doc.annee || current_year),
				libelle: doc.libelle || "",
				date_debut: doc.date_debut || "",
				date_fin: doc.date_fin || "",
				status: doc.status || "Ouvert",
			};
			record_perms.value = res?.permissions || { can_write: false, can_delete: false };
			emit("title", `${doc.entreprise} · ${doc.libelle || doc.name}`);
		})
		.finally(() => {
			loading.value = false;
		});
}

function save() {
	form_error.value = "";
	saving.value = true;
	frappe
		.xcall(`${API}.save_exercice`, {
			payload: JSON.stringify({
				entreprise: form.value.entreprise,
				annee: Number(form.value.annee || 0),
				date_debut: form.value.date_debut,
				date_fin: form.value.date_fin,
				status: form.value.status,
			}),
			record_name: mode.value === "record" ? record_name.value : null,
		})
		.then((res) => {
			frappe.show_alert({ message: __("Exercice enregistré."), indicator: "green" });
			frappe.set_route(PAGE, res.name);
		})
		.catch((err) => {
			form_error.value = extract_error(err);
		})
		.finally(() => {
			saving.value = false;
		});
}

function confirm_delete() {
	deleting.value = true;
	frappe
		.xcall(`${API}.delete_exercice`, { name: record_name.value })
		.then(() => {
			frappe.show_alert({ message: __("Exercice supprimé."), indicator: "green" });
			delete_dialog.value = false;
			frappe.set_route(PAGE);
		})
		.catch((err) => {
			form_error.value = extract_error(err);
			delete_dialog.value = false;
		})
		.finally(() => {
			deleting.value = false;
		});
}

let search_timer = null;
watch(search, () => {
	clearTimeout(search_timer);
	search_timer = setTimeout(load_list, 200);
});
watch([filter_entreprise, filter_status], () => {
	if (mode.value === "list") load_list();
});
watch(
	() => [form.value.entreprise, form.value.annee],
	() => {
		if (mode.value === "new") apply_default_dates();
	}
);
watch(
	() => props.route,
	() => {
		load_record();
		nextTick(clear_desk_buttons);
	},
	{ deep: true }
);

function on_context_changed() {
	load_context().then(() => {
		if (mode.value === "list") load_list();
	});
}

onMounted(() => {
	window.$(document).on("page-change.exercice-view-island", () => nextTick(clear_desk_buttons));
	window.$(document).on("axeane-context-change.exercice-view-island", on_context_changed);
	load_context().then(load_record);
	setTimeout(clear_desk_buttons, 60);
});
onUnmounted(() => {
	window.$(document).off("page-change.exercice-view-island");
	window.$(document).off("axeane-context-change.exercice-view-island");
});
</script>

<template>
	<div class="min-h-full bg-surface-gray-1/50 p-6">
		<div v-if="render_error" class="rounded-lg border border-surface-red-3 bg-surface-red-1 p-4 text-sm text-ink-red-7">
			{{ render_error }}
		</div>

		<div v-else class="mx-auto max-w-6xl space-y-5">
			<!-- Header -->
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div class="flex items-center gap-3">
					<Button
						v-if="mode !== 'list'"
						variant="subtle"
						icon-left="arrow-left"
						:label="__('Retour')"
						@click="frappe.set_route(PAGE)"
					/>
					<div>
						<h1 class="text-xl font-semibold text-ink-gray-9">
							{{
								mode === "list"
									? __("Exercices Comptables")
									: mode === "new"
										? __("Nouvel Exercice")
										: `${form.entreprise} · ${form.libelle || record_name}`
							}}
						</h1>
						<p class="text-xs text-ink-gray-5">
							{{
								mode === "list"
									? __("Gérez les périodes d'exercice par entreprise (dates d'ouverture, de clôture et statut).")
									: __("Les dates par défaut sont calculées selon les paramètres d'arrêté de l'entreprise.")
							}}
						</p>
					</div>
				</div>
				<div class="flex items-center gap-2">
					<Button
						v-if="mode === 'list' && perms.can_create"
						variant="solid"
						icon-left="plus"
						:label="__('Nouvel exercice')"
						@click="frappe.set_route(PAGE, 'new')"
					/>
					<template v-else-if="mode !== 'list'">
						<Button
							v-if="mode === 'record' && record_perms.can_delete"
							variant="subtle"
							theme="red"
							icon-left="trash-2"
							:label="__('Supprimer')"
							@click="delete_dialog = true"
						/>
						<Button
							v-if="can_edit_form"
							variant="solid"
							:loading="saving"
							:label="__('Enregistrer')"
							@click="save"
						/>
					</template>
				</div>
			</div>

			<!-- LIST VIEW -->
			<template v-if="mode === 'list'">
				<div class="grid grid-cols-2 gap-3 md:grid-cols-4">
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Total exercices") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-gray-9">{{ stats.total }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Ouverts") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-green-7">{{ stats.ouvert }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Clôturés") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-gray-6">{{ stats.cloture }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Entreprises") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-blue-7">{{ stats.entreprises }}</div>
					</div>
				</div>

				<div class="rounded-lg border border-surface-gray-2 bg-surface-white shadow-xs">
					<div class="flex flex-wrap items-center gap-3 border-b border-surface-gray-2 p-4">
						<FormControl v-model="search" type="text" class="w-64" :placeholder="__('Rechercher exercice ou année...')" />
						<FormControl v-model="filter_entreprise" type="select" class="w-64" :options="entreprise_filter_options" />
						<div class="ml-auto flex items-center gap-1 rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-0.5">
							<button
								v-for="s in STATUS_FILTERS"
								:key="s.value"
								type="button"
								class="rounded px-2.5 py-1 text-xs font-medium transition"
								:class="
									filter_status === s.value
										? 'bg-surface-white text-ink-gray-9 shadow-xs'
										: 'text-ink-gray-6 hover:text-ink-gray-9'
								"
								@click="filter_status = s.value"
							>
								{{ s.label }}
							</button>
						</div>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead>
								<tr class="border-b border-surface-gray-2 bg-surface-gray-1/40 text-left text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
									<th class="px-4 py-2.5">{{ __("Libellé") }}</th>
									<th class="px-4 py-2.5">{{ __("Entreprise") }}</th>
									<th class="px-4 py-2.5">{{ __("Année") }}</th>
									<th class="px-4 py-2.5">{{ __("Date début") }}</th>
									<th class="px-4 py-2.5">{{ __("Date fin") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Statut") }}</th>
								</tr>
							</thead>
							<tbody>
								<tr v-if="loading">
									<td colspan="6" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Chargement...") }}</td>
								</tr>
								<tr v-else-if="!rows.length">
									<td colspan="6" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Aucun exercice trouvé.") }}</td>
								</tr>
								<tr
									v-for="row in rows"
									:key="row.name"
									class="cursor-pointer border-b border-surface-gray-2/70 transition last:border-b-0 hover:bg-surface-gray-1/60"
									@click="frappe.set_route(PAGE, row.name)"
								>
									<td class="px-4 py-3 font-mono font-semibold text-ink-gray-9">{{ row.libelle }}</td>
									<td class="px-4 py-3 text-ink-gray-8">
										<span class="font-medium">{{ row.entreprise }}</span>
										<span v-if="row.entreprise_label && row.entreprise_label !== row.entreprise" class="ml-1.5 text-xs text-ink-gray-5">
											{{ row.entreprise_label }}
										</span>
									</td>
									<td class="px-4 py-3 font-mono text-ink-gray-7">{{ row.annee }}</td>
									<td class="px-4 py-3 font-mono text-xs text-ink-gray-7">{{ row.date_debut }}</td>
									<td class="px-4 py-3 font-mono text-xs text-ink-gray-7">{{ row.date_fin }}</td>
									<td class="px-4 py-3 text-center">
										<Badge
											:theme="row.status === 'Cloture' ? 'gray' : 'green'"
											:label="row.status === 'Cloture' ? __('Clôturé') : __('Ouvert')"
										/>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</template>

			<!-- FORM VIEW -->
			<template v-else>
				<div v-if="form_error" class="rounded-lg border border-surface-red-3 bg-surface-red-1 p-3 text-sm text-ink-red-7">
					{{ form_error }}
				</div>

				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs">
					<h2 class="mb-4 border-b border-surface-gray-2 pb-3 text-base font-semibold text-ink-gray-9">
						{{ __("Informations de l'exercice") }}
					</h2>
					<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
						<FormControl
							v-if="mode === 'new'"
							v-model="form.entreprise"
							type="select"
							:label="__('Entreprise') + ' *'"
							:options="entreprise_select_options"
						/>
						<FormControl
							v-else
							:model-value="form.entreprise_label ? `${form.entreprise} — ${form.entreprise_label}` : form.entreprise"
							type="text"
							:label="__('Entreprise')"
							:disabled="true"
						/>

						<FormControl
							v-model="form.annee"
							type="number"
							:label="__('Année') + ' *'"
							:disabled="mode !== 'new'"
						/>

						<FormControl
							v-model="form.date_debut"
							type="date"
							:label="__('Date début') + ' *'"
							:disabled="!can_edit_form"
						/>
						<FormControl
							v-model="form.date_fin"
							type="date"
							:label="__('Date fin') + ' *'"
							:disabled="!can_edit_form"
						/>

						<FormControl
							v-model="form.status"
							type="select"
							:label="__('Statut')"
							:options="STATUS_OPTIONS"
							:disabled="!can_edit_form"
						/>
						<FormControl
							:model-value="form.libelle"
							type="text"
							:label="__('Libellé')"
							:disabled="true"
						/>
					</div>
				</div>
			</template>
		</div>

		<Dialog v-model="delete_dialog" :options="{ title: __('Supprimer cet exercice ?') }">
			<template #body-content>
				<p class="text-sm text-ink-gray-7">{{ __("Confirmez la suppression de l'exercice {0}.", [record_name]) }}</p>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="delete_dialog = false" />
				<Button variant="solid" theme="red" :loading="deleting" :label="__('Supprimer')" @click="confirm_delete" />
			</template>
		</Dialog>
	</div>
</template>

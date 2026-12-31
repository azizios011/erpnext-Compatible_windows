<script setup>
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref, watch } from "vue";
import { Badge, Button, Dialog, FormControl } from "frappe-ui";
import MasterDataImportDialog from "./MasterDataImportDialog.vue";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	doctype: { type: String, required: true },
	pageRoute: { type: String, required: true },
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.organization.master_data_api";

const META = {
	"Forme Juridique": {
		title: __("Formes Juridiques"),
		singular: __("Forme Juridique"),
		subtitle: __("Référentiel des formes juridiques des entreprises (SARL, SUARL, SA, PP...)."),
		search_placeholder: __("Rechercher forme juridique ou code..."),
		new_label: __("Nouvelle forme juridique"),
	},
	"Convention Collective": {
		title: __("Conventions Collectives"),
		singular: __("Convention Collective"),
		subtitle: __("Paramètres de durée de travail (jours, heures = jours × 8) et droit au congé."),
		search_placeholder: __("Rechercher code ou libellé..."),
		new_label: __("Nouvelle convention"),
	},
	Activite: {
		title: __("Activités"),
		singular: __("Activité"),
		subtitle: __("Nomenclature des secteurs et codes d'activité."),
		search_placeholder: __("Rechercher code ou libellé..."),
		new_label: __("Nouvelle activité"),
	},
	"Operation Tresorerie": {
		title: __("Opérations de Trésorerie"),
		singular: __("Opération de Trésorerie"),
		subtitle: __("Rubriques du tableau de flux de trésorerie par type de plan et catégorie."),
		search_placeholder: __("Rechercher libellé..."),
		new_label: __("Ajouter une opération"),
	},
};

const TYPE_PLAN_OPTIONS = [
	{ label: __("Société"), value: "Societe" },
	{ label: __("Personne Physique"), value: "Personne Physique" },
];

const CATEGORIE_OPTIONS = [
	{ label: "Exploitation", value: "Exploitation" },
	{ label: "Investissement", value: "Investissement" },
	{ label: "Financement", value: "Financement" },
];

const CATEGORIE_THEME = {
	Exploitation: "blue",
	Investissement: "purple",
	Financement: "amber",
};

const VISIBLE_FILTERS = [
	{ label: __("Toutes"), value: "all" },
	{ label: __("Visibles"), value: "visible" },
	{ label: __("Masquées"), value: "hidden" },
];

const render_error = ref(null);
onErrorCaptured((error, _inst, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

const cfg = computed(() => META[props.doctype] || META["Forme Juridique"]);
const mode = computed(() => {
	if (!props.route?.length) return "list";
	return props.route[0] === "new" ? "new" : "record";
});
const record_name = computed(() => (mode.value === "record" ? props.route[0] : ""));

const perms = ref({ can_create: false, can_write: false, can_delete: false, can_import: false });
const record_perms = ref({ can_write: false, can_delete: false });

const rows = ref([]);
const stats = ref({ total: 0, Exploitation: 0, Investissement: 0, Financement: 0, visible: 0, hidden: 0 });
const search = ref("");
const type_plan_filter = ref("Societe");
const categorie_filter = ref("Exploitation");
const visible_filter = ref("all");
const loading = ref(false);

const import_open = ref(false);
const saving = ref(false);
const form_error = ref("");
const delete_dialog = ref(false);
const deleting = ref(false);

const form = ref({});

function default_form() {
	if (props.doctype === "Forme Juridique") {
		return { forme_juridique_name: "", code: "" };
	}
	if (props.doctype === "Convention Collective") {
		return { code: "", libelle: "", nombre_jours: 0, nombre_heures: 0, droit_conge: 0 };
	}
	if (props.doctype === "Activite") {
		return { code: "", libelle: "" };
	}
	return {
		libelle: "",
		categorie: categorie_filter.value === "all" ? "Exploitation" : categorie_filter.value,
		type_plan: type_plan_filter.value,
		visible: 1,
		ordre: 0,
	};
}

const can_edit_form = computed(() => (mode.value === "new" ? perms.value.can_create : record_perms.value.can_write));

const computed_heures = computed(() => {
	if (props.doctype !== "Convention Collective") return 0;
	return Number(form.value.nombre_jours || 0) * 8;
});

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
	if (window.frappe?.get_route?.()?.[0] !== props.pageRoute) return;
	const p = window.frappe?.get_current_page?.() || window.cur_page?.page?.page;
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}

function load_list() {
	loading.value = true;
	frappe
		.xcall(`${API}.list_master_data`, {
			doctype: props.doctype,
			search: search.value,
			type_plan: props.doctype === "Operation Tresorerie" ? type_plan_filter.value : "all",
			categorie: props.doctype === "Operation Tresorerie" ? categorie_filter.value : "all",
			visible: props.doctype === "Operation Tresorerie" ? visible_filter.value : "all",
		})
		.then((res) => {
			rows.value = res?.rows || [];
			stats.value = res?.stats || { total: 0 };
			if (res?.permissions) perms.value = res.permissions;
		})
		.finally(() => {
			loading.value = false;
		});
}

function load_record() {
	form_error.value = "";
	if (mode.value === "new") {
		form.value = default_form();
		emit("title", cfg.value.new_label);
		if (!perms.value.can_create && !perms.value.can_write) {
			// Ensure perms are populated when deep-linking directly to /new
			frappe
				.xcall(`${API}.list_master_data`, { doctype: props.doctype })
				.then((res) => {
					if (res?.permissions) perms.value = res.permissions;
				})
				.catch(() => {});
		}
		return;
	}
	if (mode.value !== "record") {
		emit("title", cfg.value.title);
		load_list();
		return;
	}
	loading.value = true;
	frappe
		.xcall(`${API}.get_master_data_record`, { doctype: props.doctype, name: record_name.value })
		.then((res) => {
			form.value = { ...default_form(), ...(res?.doc || {}) };
			record_perms.value = res?.permissions || { can_write: false, can_delete: false };
			const label =
				form.value.forme_juridique_name || form.value.libelle || form.value.code || record_name.value;
			emit("title", `${cfg.value.singular} · ${label}`);
		})
		.finally(() => {
			loading.value = false;
		});
}

function save() {
	form_error.value = "";
	saving.value = true;
	const payload = { ...form.value };
	if (props.doctype === "Convention Collective") {
		payload.nombre_heures = computed_heures.value;
	}
	frappe
		.xcall(`${API}.save_master_data_record`, {
			doctype: props.doctype,
			payload: JSON.stringify(payload),
			record_name: mode.value === "record" ? record_name.value : null,
		})
		.then((res) => {
			frappe.show_alert({ message: __("Enregistré."), indicator: "green" });
			frappe.set_route(props.pageRoute, res.name);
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
		.xcall(`${API}.delete_master_data_record`, { doctype: props.doctype, name: record_name.value })
		.then(() => {
			frappe.show_alert({ message: __("Supprimé."), indicator: "green" });
			delete_dialog.value = false;
			frappe.set_route(props.pageRoute);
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
	search_timer = setTimeout(() => {
		if (mode.value === "list") load_list();
	}, 200);
});
watch([type_plan_filter, categorie_filter, visible_filter], () => {
	if (mode.value === "list") load_list();
});
watch(
	() => props.route,
	() => {
		load_record();
		nextTick(clear_desk_buttons);
	},
	{ deep: true }
);

const event_ns = `page-change.md-${props.pageRoute}`;
onMounted(() => {
	window.$(document).on(event_ns, () => nextTick(clear_desk_buttons));
	load_record();
	setTimeout(clear_desk_buttons, 60);
});
onUnmounted(() => {
	window.$(document).off(event_ns);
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
						@click="frappe.set_route(pageRoute)"
					/>
					<div>
						<h1 class="text-xl font-semibold text-ink-gray-9">
							{{
								mode === "list"
									? cfg.title
									: mode === "new"
										? cfg.new_label
										: form.forme_juridique_name || form.libelle || form.code || record_name
							}}
						</h1>
						<p class="text-xs text-ink-gray-5">{{ cfg.subtitle }}</p>
					</div>
				</div>

				<div class="flex items-center gap-2">
					<template v-if="mode === 'list'">
						<Button
							v-if="perms.can_import"
							variant="outline"
							icon-left="upload"
							:label="__('Importer (.xlsx)')"
							@click="import_open = true"
						/>
						<Button
							v-if="perms.can_create"
							variant="solid"
							icon-left="plus"
							:label="cfg.new_label"
							@click="frappe.set_route(pageRoute, 'new')"
						/>
					</template>
					<template v-else>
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
				<!-- KPI / Summary strip -->
				<div v-if="doctype === 'Operation Tresorerie'" class="grid grid-cols-2 gap-3 md:grid-cols-4">
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Total ({0})", [type_plan_filter]) }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-gray-9">{{ stats.total || 0 }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Exploitation") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-blue-7">{{ stats.Exploitation || 0 }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Investissement") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-purple-7">{{ stats.Investissement || 0 }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Financement") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-amber-7">{{ stats.Financement || 0 }}</div>
					</div>
				</div>

				<div class="rounded-lg border border-surface-gray-2 bg-surface-white shadow-xs">
					<!-- Filters -->
					<div class="flex flex-wrap items-center gap-3 border-b border-surface-gray-2 p-4">
						<FormControl v-model="search" type="text" class="w-64" :placeholder="cfg.search_placeholder" />

						<template v-if="doctype === 'Operation Tresorerie'">
							<div class="flex items-center gap-1 rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-0.5">
								<button
									v-for="tp in TYPE_PLAN_OPTIONS"
									:key="tp.value"
									type="button"
									class="rounded px-2.5 py-1 text-xs font-medium transition"
									:class="
										type_plan_filter === tp.value
											? 'bg-surface-white text-ink-gray-9 shadow-xs'
											: 'text-ink-gray-6 hover:text-ink-gray-9'
									"
									@click="type_plan_filter = tp.value"
								>
									{{ tp.label }}
								</button>
							</div>

							<div class="flex flex-wrap items-center gap-1 rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-0.5">
								<button
									type="button"
									class="rounded px-2.5 py-1 text-xs font-medium transition"
									:class="
										categorie_filter === 'all'
											? 'bg-surface-white text-ink-gray-9 shadow-xs'
											: 'text-ink-gray-6 hover:text-ink-gray-9'
									"
									@click="categorie_filter = 'all'"
								>
									{{ __("Toutes") }} ({{ stats.total || 0 }})
								</button>
								<button
									v-for="cat in CATEGORIE_OPTIONS"
									:key="cat.value"
									type="button"
									class="rounded px-2.5 py-1 text-xs font-medium transition"
									:class="
										categorie_filter === cat.value
											? 'bg-surface-white text-ink-gray-9 shadow-xs'
											: 'text-ink-gray-6 hover:text-ink-gray-9'
									"
									@click="categorie_filter = cat.value"
								>
									{{ cat.label }} ({{ stats[cat.value] || 0 }})
								</button>
							</div>

							<div class="ml-auto flex items-center gap-1 rounded-md border border-surface-gray-2 bg-surface-gray-1/60 p-0.5">
								<button
									v-for="v in VISIBLE_FILTERS"
									:key="v.value"
									type="button"
									class="rounded px-2.5 py-1 text-xs font-medium transition"
									:class="
										visible_filter === v.value
											? 'bg-surface-white text-ink-gray-9 shadow-xs'
											: 'text-ink-gray-6 hover:text-ink-gray-9'
									"
									@click="visible_filter = v.value"
								>
									{{ v.label }}
								</button>
							</div>
						</template>

						<div v-else class="ml-auto text-xs font-medium text-ink-gray-5">
							{{ rows.length }} / {{ stats.total || 0 }} {{ __("élément(s)") }}
						</div>
					</div>

					<!-- Table -->
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead>
								<tr class="border-b border-surface-gray-2 bg-surface-gray-1/40 text-left text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
									<template v-if="doctype === 'Forme Juridique'">
										<th class="px-4 py-2.5">{{ __("Forme Juridique") }}</th>
										<th class="px-4 py-2.5">{{ __("Code") }}</th>
									</template>
									<template v-else-if="doctype === 'Convention Collective'">
										<th class="px-4 py-2.5">{{ __("Code") }}</th>
										<th class="px-4 py-2.5">{{ __("Libellé") }}</th>
										<th class="px-4 py-2.5 text-right">{{ __("Jours") }}</th>
										<th class="px-4 py-2.5 text-right">{{ __("Heures") }}</th>
										<th class="px-4 py-2.5 text-right">{{ __("Droit congé") }}</th>
									</template>
									<template v-else-if="doctype === 'Activite'">
										<th class="px-4 py-2.5">{{ __("Code") }}</th>
										<th class="px-4 py-2.5">{{ __("Libellé") }}</th>
									</template>
									<template v-else>
										<th class="px-4 py-2.5">{{ __("Libellé") }}</th>
										<th class="px-4 py-2.5">{{ __("Catégorie") }}</th>
										<th class="px-4 py-2.5">{{ __("Type Plan") }}</th>
										<th class="px-4 py-2.5 text-right">{{ __("Ordre") }}</th>
										<th class="px-4 py-2.5 text-center">{{ __("Visible") }}</th>
									</template>
								</tr>
							</thead>
							<tbody>
								<tr v-if="loading">
									<td colspan="5" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Chargement...") }}</td>
								</tr>
								<tr v-else-if="!rows.length">
									<td colspan="5" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Aucun enregistrement trouvé.") }}</td>
								</tr>
								<tr
									v-for="row in rows"
									:key="row.name"
									class="cursor-pointer border-b border-surface-gray-2/70 transition last:border-b-0 hover:bg-surface-gray-1/60"
									@click="frappe.set_route(pageRoute, row.name)"
								>
									<template v-if="doctype === 'Forme Juridique'">
										<td class="px-4 py-3 font-medium text-ink-gray-9">{{ row.forme_juridique_name }}</td>
										<td class="px-4 py-3 font-mono text-ink-gray-6">{{ row.code || "—" }}</td>
									</template>
									<template v-else-if="doctype === 'Convention Collective'">
										<td class="px-4 py-3 font-mono font-semibold text-ink-gray-9">{{ row.code }}</td>
										<td class="px-4 py-3 text-ink-gray-8">{{ row.libelle }}</td>
										<td class="px-4 py-3 text-right font-mono text-ink-gray-7">{{ row.nombre_jours }}</td>
										<td class="px-4 py-3 text-right font-mono text-ink-gray-7">{{ row.nombre_heures }}</td>
										<td class="px-4 py-3 text-right font-mono text-ink-gray-7">{{ row.droit_conge }}</td>
									</template>
									<template v-else-if="doctype === 'Activite'">
										<td class="px-4 py-3 font-mono font-semibold text-ink-gray-9">{{ row.code }}</td>
										<td class="px-4 py-3 text-ink-gray-8">{{ row.libelle }}</td>
									</template>
									<template v-else>
										<td class="px-4 py-3 font-medium text-ink-gray-9">{{ row.libelle }}</td>
										<td class="px-4 py-3">
											<Badge :theme="CATEGORIE_THEME[row.categorie] || 'gray'" :label="row.categorie" />
										</td>
										<td class="px-4 py-3 text-xs text-ink-gray-6">{{ row.type_plan }}</td>
										<td class="px-4 py-3 text-right font-mono text-ink-gray-7">{{ row.ordre }}</td>
										<td class="px-4 py-3 text-center">
											<Badge
												:theme="row.visible ? 'green' : 'gray'"
												:label="row.visible ? __('Oui') : __('Masquée')"
											/>
										</td>
									</template>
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
						{{ __("Informations") }}
					</h2>

					<div v-if="doctype === 'Forme Juridique'" class="grid grid-cols-1 gap-4 md:grid-cols-2">
						<FormControl
							v-model="form.forme_juridique_name"
							type="text"
							:label="__('Forme Juridique') + ' *'"
							placeholder="SARL, SUARL, SA..."
							:disabled="!can_edit_form"
						/>
						<FormControl
							v-model="form.code"
							type="text"
							:label="__('Code')"
							:disabled="!can_edit_form"
						/>
					</div>

					<div v-else-if="doctype === 'Convention Collective'" class="grid grid-cols-1 gap-4 md:grid-cols-2">
						<FormControl
							v-model="form.code"
							type="text"
							:label="__('Code') + ' *'"
							:disabled="!can_edit_form"
						/>
						<FormControl
							v-model="form.libelle"
							type="text"
							:label="__('Libellé') + ' *'"
							:disabled="!can_edit_form"
						/>
						<FormControl
							v-model="form.nombre_jours"
							type="number"
							:label="__('Nombre de jours') + ' *'"
							:disabled="!can_edit_form"
						/>
						<FormControl
							:model-value="computed_heures"
							type="number"
							:label="__('Nombre d\'heures (8h/jour)')"
							:disabled="true"
						/>
						<FormControl
							v-model="form.droit_conge"
							type="number"
							:label="__('Droit au congé') + ' *'"
							:disabled="!can_edit_form"
						/>
					</div>

					<div v-else-if="doctype === 'Activite'" class="grid grid-cols-1 gap-4 md:grid-cols-2">
						<FormControl
							v-model="form.code"
							type="text"
							:label="__('Code') + ' *'"
							:disabled="!can_edit_form"
						/>
						<FormControl
							v-model="form.libelle"
							type="text"
							:label="__('Libellé') + ' *'"
							:disabled="!can_edit_form"
						/>
					</div>

					<div v-else class="space-y-4">
						<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
							<FormControl
								v-model="form.libelle"
								type="text"
								class="md:col-span-2"
								:label="__('Libellé') + ' *'"
								:disabled="!can_edit_form"
							/>
							<FormControl
								v-model="form.categorie"
								type="select"
								:label="__('Catégorie') + ' *'"
								:options="CATEGORIE_OPTIONS"
								:disabled="!can_edit_form"
							/>
							<FormControl
								v-model="form.type_plan"
								type="select"
								:label="__('Type Plan') + ' *'"
								:options="TYPE_PLAN_OPTIONS"
								:disabled="!can_edit_form"
							/>
							<FormControl
								v-model="form.ordre"
								type="number"
								:label="__('Ordre')"
								:disabled="!can_edit_form"
							/>
						</div>
						<label class="flex cursor-pointer items-center gap-2 pt-1 text-sm text-ink-gray-7">
							<input v-model="form.visible" type="checkbox" :true-value="1" :false-value="0" :disabled="!can_edit_form" />
							{{ __("Visible dans les états de trésorerie") }}
						</label>
					</div>
				</div>
			</template>
		</div>

		<MasterDataImportDialog v-model:open="import_open" :target="doctype" @imported="load_list" />

		<Dialog v-model="delete_dialog" :options="{ title: __('Supprimer cet enregistrement ?') }">
			<template #body-content>
				<p class="text-sm text-ink-gray-7">{{ __("Confirmez la suppression de {0}.", [record_name]) }}</p>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="delete_dialog = false" />
				<Button variant="solid" theme="red" :loading="deleting" :label="__('Supprimer')" @click="confirm_delete" />
			</template>
		</Dialog>
	</div>
</template>

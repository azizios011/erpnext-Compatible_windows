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

const API = "erpnext.custom_modules.entries.journal_api";

const JOURNAL_TYPES = [
	{ label: __("Tous types"), value: "all" },
	{ label: "Achat", value: "Achat" },
	{ label: "Vente", value: "Vente" },
	{ label: "Banque", value: "Banque" },
	{ label: "Retenue", value: "Retenue" },
	{ label: "Declaration", value: "Declaration" },
	{ label: "Operations Diverses", value: "Operations Diverses" },
];

const TYPE_EDIT_OPTIONS = JOURNAL_TYPES.slice(1);

const TYPE_THEME = {
	Achat: "blue",
	Vente: "green",
	Banque: "amber",
	Retenue: "purple",
	Declaration: "gray",
	"Operations Diverses": "gray",
};

const STATUS_FILTERS = [
	{ label: __("Tous"), value: "all" },
	{ label: __("Actifs"), value: "active" },
	{ label: __("Désactivés"), value: "disabled" },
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

const rows = ref([]);
const stats = ref({ total: 0, active: 0, disabled: 0, models_total: 0 });
const search = ref("");
const filter_type = ref("all");
const filter_status = ref("all");
const loading = ref(false);

const form = ref({ journal_code: "", journal_name: "", journal_type: "Operations Diverses", disabled: 0 });
const linked_models = ref([]);
const linked_banques = ref([]);
const saving = ref(false);
const delete_dialog = ref(false);
const deleting = ref(false);

function load_list() {
	loading.value = true;
	frappe
		.xcall(`${API}.list_journals`, {
			search: search.value,
			journal_type: filter_type.value,
			status: filter_status.value,
		})
		.then((res) => {
			rows.value = res?.rows || [];
			stats.value = res?.stats || { total: 0, active: 0, disabled: 0, models_total: 0 };
		})
		.finally(() => {
			loading.value = false;
		});
}

function load_record() {
	if (mode.value === "new") {
		form.value = { journal_code: "", journal_name: "", journal_type: "Operations Diverses", disabled: 0 };
		linked_models.value = [];
		linked_banques.value = [];
		emit("title", __("Nouveau Journal"));
		return;
	}
	if (mode.value !== "record") {
		emit("title", __("Journaux"));
		load_list();
		return;
	}
	loading.value = true;
	frappe
		.xcall(`${API}.get_journal`, { name: record_name.value })
		.then((res) => {
			const doc = res?.doc || {};
			form.value = {
				journal_code: doc.journal_code || "",
				journal_name: doc.journal_name || "",
				journal_type: doc.journal_type || "Operations Diverses",
				disabled: Number(doc.disabled) ? 1 : 0,
			};
			linked_models.value = res?.models || [];
			linked_banques.value = res?.banques || [];
			emit("title", `${doc.journal_code} · ${doc.journal_name}`);
		})
		.finally(() => {
			loading.value = false;
		});
}

function save() {
	saving.value = true;
	frappe
		.xcall(`${API}.save_journal`, {
			payload: JSON.stringify(form.value),
			record_name: mode.value === "record" ? record_name.value : null,
		})
		.then((res) => {
			frappe.show_alert({ message: __("Journal enregistré."), indicator: "green" });
			frappe.set_route("journal-view", res.name);
		})
		.finally(() => {
			saving.value = false;
		});
}

function confirm_delete() {
	deleting.value = true;
	frappe
		.xcall(`${API}.delete_journal`, { name: record_name.value })
		.then(() => {
			frappe.show_alert({ message: __("Journal supprimé."), indicator: "green" });
			delete_dialog.value = false;
			frappe.set_route("journal-view");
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
watch([filter_type, filter_status], load_list);
function clear_desk_buttons() {
	if (window.frappe?.get_route?.()?.[0] !== "journal-view") return;
	const p = window.frappe?.get_current_page?.() || window.cur_page?.page?.page;
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}

watch(() => props.route, () => {
	load_record();
	nextTick(clear_desk_buttons);
}, { deep: true });
onMounted(() => {
	window.$(document).on("page-change.journal-view-island", () => nextTick(clear_desk_buttons));
	load_record();
	setTimeout(clear_desk_buttons, 60);
});
onUnmounted(() => {
	window.$(document).off("page-change.journal-view-island");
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
						@click="frappe.set_route('journal-view')"
					/>
					<div>
						<h1 class="text-xl font-semibold text-ink-gray-9">
							{{ mode === "list" ? __("Journaux Comptables") : mode === "new" ? __("Nouveau Journal") : form.journal_code }}
						</h1>
						<p class="text-xs text-ink-gray-5">
							{{
								mode === "list"
									? __("Classifiez vos écritures (AC, VT, BQ, RS, DC, OD) et accédez à leurs modèles.")
									: __("Configurez le code, le type et consultez les modèles d'écritures liés.")
							}}
						</p>
					</div>
				</div>
				<div class="flex items-center gap-2">
					<Button
						variant="outline"
						icon-left="file-code"
						:label="__('Modèles d\'écritures')"
						@click="frappe.set_route('journal-model-view')"
					/>
					<Button
						v-if="mode === 'list'"
						variant="solid"
						icon-left="plus"
						:label="__('Nouveau journal')"
						@click="frappe.set_route('journal-view', 'new')"
					/>
					<template v-else>
						<Button
							v-if="mode === 'record'"
							variant="subtle"
							theme="red"
							icon-left="trash-2"
							:label="__('Supprimer')"
							@click="delete_dialog = true"
						/>
						<Button variant="solid" :loading="saving" :label="__('Enregistrer')" @click="save" />
					</template>
				</div>
			</div>

			<!-- LIST VIEW -->
			<template v-if="mode === 'list'">
				<div class="grid grid-cols-2 gap-3 md:grid-cols-4">
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Total journaux") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-gray-9">{{ stats.total }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Actifs") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-green-7">{{ stats.active }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Désactivés") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-gray-6">{{ stats.disabled }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Modèles d'écritures") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-blue-7">{{ stats.models_total }}</div>
					</div>
				</div>

				<div class="rounded-lg border border-surface-gray-2 bg-surface-white shadow-xs">
					<div class="flex flex-wrap items-center gap-3 border-b border-surface-gray-2 p-4">
						<FormControl v-model="search" type="text" class="w-64" :placeholder="__('Rechercher code ou nom...')" />
						<FormControl v-model="filter_type" type="select" class="w-48" :options="JOURNAL_TYPES" />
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
									<th class="px-4 py-2.5">{{ __("Code") }}</th>
									<th class="px-4 py-2.5">{{ __("Nom du journal") }}</th>
									<th class="px-4 py-2.5">{{ __("Type") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Modèles") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Statut") }}</th>
								</tr>
							</thead>
							<tbody>
								<tr v-if="loading">
									<td colspan="5" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Chargement...") }}</td>
								</tr>
								<tr v-else-if="!rows.length">
									<td colspan="5" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Aucun journal trouvé.") }}</td>
								</tr>
								<tr
									v-for="row in rows"
									:key="row.name"
									class="cursor-pointer border-b border-surface-gray-2/70 transition last:border-b-0 hover:bg-surface-gray-1/60"
									@click="frappe.set_route('journal-view', row.name)"
								>
									<td class="px-4 py-3 font-mono font-semibold text-ink-gray-9">{{ row.journal_code }}</td>
									<td class="px-4 py-3 text-ink-gray-8">{{ row.journal_name }}</td>
									<td class="px-4 py-3">
										<Badge :theme="TYPE_THEME[row.journal_type] || 'gray'" :label="row.journal_type || '—'" />
									</td>
									<td class="px-4 py-3 text-center">
										<button
											type="button"
											class="rounded-full bg-surface-blue-1 px-2.5 py-0.5 text-xs font-semibold text-ink-blue-7 hover:underline"
											@click.stop="frappe.set_route('journal-model-view', { journal: row.name })"
										>
											{{ row.model_count || 0 }}
										</button>
									</td>
									<td class="px-4 py-3 text-center">
										<Badge :theme="row.disabled ? 'gray' : 'green'" :label="row.disabled ? __('Désactivé') : __('Actif')" />
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</template>

			<!-- FORM VIEW -->
			<template v-else>
				<div class="grid grid-cols-1 gap-5 lg:grid-cols-3">
					<div class="space-y-4 rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs lg:col-span-2">
						<h2 class="border-b border-surface-gray-2 pb-3 text-base font-semibold text-ink-gray-9">
							{{ __("Informations du journal") }}
						</h2>
						<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
							<FormControl v-model="form.journal_code" type="text" :label="__('Code journal') + ' *'" placeholder="AC, VT, BQ..." />
							<FormControl v-model="form.journal_type" type="select" :label="__('Type de journal')" :options="TYPE_EDIT_OPTIONS" />
							<FormControl v-model="form.journal_name" type="text" class="md:col-span-2" :label="__('Nom du journal') + ' *'" />
						</div>
						<label class="flex cursor-pointer items-center gap-2 pt-1 text-sm text-ink-gray-7">
							<input v-model="form.disabled" type="checkbox" :true-value="1" :false-value="0" />
							{{ __("Journal désactivé") }}
						</label>
					</div>

					<div class="space-y-4">
						<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
							<div class="mb-3 flex items-center justify-between border-b border-surface-gray-2 pb-2">
								<h3 class="text-sm font-semibold text-ink-gray-9">{{ __("Modèles liés") }} ({{ linked_models.length }})</h3>
								<Button
									v-if="mode === 'record'"
									variant="subtle"
									size="sm"
									icon-left="plus"
									:label="__('Nouveau')"
									@click="frappe.set_route('journal-model-view', 'new', { journal: record_name })"
								/>
							</div>
							<div v-if="!linked_models.length" class="py-4 text-center text-xs text-ink-gray-5">
								{{ __("Aucun modèle d'écriture pour ce journal.") }}
							</div>
							<div v-else class="space-y-2">
								<button
									v-for="m in linked_models"
									:key="m.name"
									type="button"
									class="w-full rounded-md border border-surface-gray-2 p-2.5 text-left transition hover:bg-surface-gray-1/60"
									@click="frappe.set_route('journal-model-view', m.name)"
								>
									<div class="flex items-center justify-between gap-2">
										<span class="truncate text-sm font-medium text-ink-gray-9">{{ m.model_name }}</span>
										<Badge v-if="m.is_default" size="sm" theme="green" :label="__('Défaut')" />
									</div>
									<div class="mt-0.5 text-xs text-ink-gray-5">{{ m.line_count || 0 }} {{ __("ligne(s)") }}</div>
								</button>
							</div>
						</div>

						<div v-if="linked_banques.length" class="rounded-lg border border-surface-gray-2 bg-surface-white p-5 shadow-xs">
							<h3 class="mb-2 border-b border-surface-gray-2 pb-2 text-sm font-semibold text-ink-gray-9">{{ __("Banques liées") }}</h3>
							<div v-for="b in linked_banques" :key="b.name" class="text-xs text-ink-gray-7">
								<a class="font-medium text-ink-blue-6 hover:underline" @click.prevent="frappe.set_route('banque-view', b.name)">
									{{ b.bank_name }}
								</a>
								<span class="ml-1 font-mono text-ink-gray-5">({{ b.account }})</span>
							</div>
						</div>
					</div>
				</div>
			</template>
		</div>

		<Dialog v-model="delete_dialog" :options="{ title: __('Supprimer ce journal ?') }">
			<template #body-content>
				<p class="text-sm text-ink-gray-7">{{ __("Confirmez la suppression du journal {0}.", [record_name]) }}</p>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="delete_dialog = false" />
				<Button variant="solid" theme="red" :loading="deleting" :label="__('Supprimer')" @click="confirm_delete" />
			</template>
		</Dialog>
	</div>
</template>

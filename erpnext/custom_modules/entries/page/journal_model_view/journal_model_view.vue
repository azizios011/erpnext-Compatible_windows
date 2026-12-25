<script setup>
import { computed, onErrorCaptured, onMounted, ref, watch } from "vue";
import { Badge, Button, Dialog, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.entries.journal_api";

const SIDE_OPTIONS = [
	{ label: __("Débit"), value: "Debit" },
	{ label: __("Crédit"), value: "Credit" },
];

const AMOUNT_SOURCE_OPTIONS = [
	{ label: __("Manuel"), value: "Manual" },
	{ label: "Total TTC", value: "Total TTC" },
	{ label: "Total HT", value: "Total HT" },
	{ label: "Remise", value: "Remise" },
	{ label: "Net HT", value: "Net HT" },
	{ label: "Montant TVA", value: "Montant TVA" },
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

const journal_options = ref([]);
const rows = ref([]);
const stats = ref({ total: 0, defaults: 0, journals_covered: 0, total_lines: 0 });
const search = ref("");
const filter_journal = ref(props.query?.journal || "all");
const default_only = ref(false);
const loading = ref(false);

const form = ref({
	journal: "",
	model_name: "",
	is_default: 0,
	match_keyword: "",
	lines: [],
});
const account_suggestions = ref([]);
const active_line_idx = ref(-1);
const saving = ref(false);
const delete_dialog = ref(false);
const deleting = ref(false);

const journal_filter_options = computed(() => [
	{ label: __("Tous journaux"), value: "all" },
	...journal_options.value.map((j) => ({ label: `${j.journal_code} — ${j.journal_name}`, value: j.name })),
]);
const journal_select_options = computed(() =>
	journal_options.value.map((j) => ({ label: `${j.journal_code} — ${j.journal_name}`, value: j.name }))
);
const debit_count = computed(() => form.value.lines.filter((l) => l.side === "Debit").length);
const credit_count = computed(() => form.value.lines.filter((l) => l.side === "Credit").length);

function empty_line(side = "Debit") {
	return { account: "", account_label: "", side, libelle: "", amount_source: "Manual" };
}

function load_journals() {
	return frappe.xcall(`${API}.get_journal_options`).then((res) => {
		journal_options.value = res || [];
	});
}

function load_list() {
	loading.value = true;
	frappe
		.xcall(`${API}.list_journal_models`, {
			search: search.value,
			journal: filter_journal.value,
			default_only: default_only.value ? 1 : 0,
		})
		.then((res) => {
			rows.value = res?.rows || [];
			stats.value = res?.stats || { total: 0, defaults: 0, journals_covered: 0, total_lines: 0 };
		})
		.finally(() => {
			loading.value = false;
		});
}

function load_record() {
	if (mode.value === "new") {
		form.value = {
			journal: props.query?.journal || journal_options.value[0]?.name || "",
			model_name: "",
			is_default: 0,
			match_keyword: "",
			lines: [empty_line("Debit"), empty_line("Credit")],
		};
		emit("title", __("Nouveau Modèle d'écriture"));
		return;
	}
	if (mode.value !== "record") {
		emit("title", __("Modèles d'écritures"));
		load_list();
		return;
	}
	loading.value = true;
	frappe
		.xcall(`${API}.get_journal_model`, { name: record_name.value })
		.then((res) => {
			const doc = res?.doc || {};
			form.value = {
				journal: doc.journal || "",
				model_name: doc.model_name || "",
				is_default: Number(doc.is_default) ? 1 : 0,
				match_keyword: doc.match_keyword || "",
				lines: (doc.lines || []).map((l) => ({
					account: l.account || "",
					account_label: l.account_number ? `${l.account_number} · ${l.account_name}` : l.account || "",
					side: l.side || "Debit",
					libelle: l.libelle || "",
					amount_source: l.amount_source || "Manual",
				})),
			};
			emit("title", `${doc.journal} — ${doc.model_name}`);
		})
		.finally(() => {
			loading.value = false;
		});
}

let acc_timer = null;
function on_account_input(idx, txt) {
	active_line_idx.value = idx;
	form.value.lines[idx].account_label = txt;
	clearTimeout(acc_timer);
	acc_timer = setTimeout(() => {
		frappe.xcall(`${API}.search_coa_accounts`, { txt, limit: 20 }).then((res) => {
			account_suggestions.value = res || [];
		});
	}, 180);
}

function pick_account(idx, acc) {
	form.value.lines[idx].account = acc.name;
	form.value.lines[idx].account_label = `${acc.account_number} · ${acc.account_name}`;
	active_line_idx.value = -1;
	account_suggestions.value = [];
}

function add_line(side = "Debit") {
	form.value.lines.push(empty_line(side));
}

function remove_line(idx) {
	form.value.lines.splice(idx, 1);
}

function save() {
	saving.value = true;
	const payload = {
		journal: form.value.journal,
		model_name: form.value.model_name,
		is_default: form.value.is_default ? 1 : 0,
		match_keyword: form.value.match_keyword,
		lines: form.value.lines.map((l) => ({
			account: l.account,
			side: l.side,
			libelle: l.libelle,
			amount_source: l.amount_source,
		})),
	};
	frappe
		.xcall(`${API}.save_journal_model_record`, {
			payload: JSON.stringify(payload),
			record_name: mode.value === "record" ? record_name.value : null,
		})
		.then((res) => {
			frappe.show_alert({ message: __("Modèle enregistré."), indicator: "green" });
			frappe.set_route("journal-model-view", res.name);
		})
		.finally(() => {
			saving.value = false;
		});
}

function confirm_delete() {
	deleting.value = true;
	frappe
		.xcall(`${API}.delete_journal_model`, { name: record_name.value })
		.then(() => {
			frappe.show_alert({ message: __("Modèle supprimé."), indicator: "green" });
			delete_dialog.value = false;
			frappe.set_route("journal-model-view");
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
watch([filter_journal, default_only], load_list);
watch(() => props.route, load_record, { deep: true });
onMounted(() => {
	load_journals().then(load_record);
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
						@click="frappe.set_route('journal-model-view')"
					/>
					<div>
						<h1 class="text-xl font-semibold text-ink-gray-9">
							{{
								mode === "list"
									? __("Modèles d'écritures")
									: mode === "new"
										? __("Nouveau Modèle d'écriture")
										: form.model_name
							}}
						</h1>
						<p class="text-xs text-ink-gray-5">
							{{
								__("Modèles appelés par « Appel Modele » dans Achats, Ventes et Trésorerie.")
							}}
						</p>
					</div>
				</div>
				<div class="flex items-center gap-2">
					<Button
						variant="outline"
						icon-left="layers"
						:label="__('Journaux')"
						@click="frappe.set_route('journal-view')"
					/>
					<Button
						v-if="mode === 'list'"
						variant="solid"
						icon-left="plus"
						:label="__('Nouveau modèle')"
						@click="frappe.set_route('journal-model-view', 'new')"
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
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Total modèles") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-gray-9">{{ stats.total }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Modèles par défaut") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-green-7">{{ stats.defaults }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Journaux couverts") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-blue-7">{{ stats.journals_covered }}</div>
					</div>
					<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
						<div class="text-xs font-medium text-ink-gray-5">{{ __("Lignes configurées") }}</div>
						<div class="mt-1 text-2xl font-semibold text-ink-gray-7">{{ stats.total_lines }}</div>
					</div>
				</div>

				<div class="rounded-lg border border-surface-gray-2 bg-surface-white shadow-xs">
					<div class="flex flex-wrap items-center gap-3 border-b border-surface-gray-2 p-4">
						<FormControl v-model="search" type="text" class="w-64" :placeholder="__('Rechercher modèle ou mot-clé...')" />
						<FormControl v-model="filter_journal" type="select" class="w-56" :options="journal_filter_options" />
						<label class="ml-auto flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-7">
							<input v-model="default_only" type="checkbox" />
							{{ __("Par défaut uniquement") }}
						</label>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead>
								<tr class="border-b border-surface-gray-2 bg-surface-gray-1/40 text-left text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
									<th class="px-4 py-2.5">{{ __("Journal") }}</th>
									<th class="px-4 py-2.5">{{ __("Nom du modèle") }}</th>
									<th class="px-4 py-2.5">{{ __("Mot-clé") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Lignes") }}</th>
									<th class="px-4 py-2.5 text-center">{{ __("Défaut") }}</th>
								</tr>
							</thead>
							<tbody>
								<tr v-if="loading">
									<td colspan="5" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Chargement...") }}</td>
								</tr>
								<tr v-else-if="!rows.length">
									<td colspan="5" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Aucun modèle d'écriture trouvé.") }}</td>
								</tr>
								<tr
									v-for="row in rows"
									:key="row.name"
									class="cursor-pointer border-b border-surface-gray-2/70 transition last:border-b-0 hover:bg-surface-gray-1/60"
									@click="frappe.set_route('journal-model-view', row.name)"
								>
									<td class="px-4 py-3">
										<Badge theme="blue" :label="row.journal" />
									</td>
									<td class="px-4 py-3 font-medium text-ink-gray-9">{{ row.model_name }}</td>
									<td class="px-4 py-3 font-mono text-xs text-ink-gray-6">{{ row.match_keyword || "—" }}</td>
									<td class="px-4 py-3 text-center text-ink-gray-7">{{ row.line_count || 0 }}</td>
									<td class="px-4 py-3 text-center">
										<Badge v-if="row.is_default" theme="green" :label="__('Défaut')" />
										<span v-else class="text-xs text-ink-gray-4">—</span>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</template>

			<!-- FORM VIEW -->
			<template v-else>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs">
					<h2 class="mb-4 border-b border-surface-gray-2 pb-3 text-base font-semibold text-ink-gray-9">
						{{ __("Paramètres du modèle") }}
					</h2>
					<div class="grid grid-cols-1 gap-4 md:grid-cols-3">
						<FormControl v-model="form.journal" type="select" :label="__('Journal') + ' *'" :options="journal_select_options" />
						<FormControl v-model="form.model_name" type="text" :label="__('Nom du modèle') + ' *'" />
						<FormControl v-model="form.match_keyword" type="text" :label="__('Mot-clé de détection')" placeholder="Ex: STEG, SONEDE..." />
					</div>
					<label class="mt-4 flex cursor-pointer items-center gap-2 text-sm text-ink-gray-7">
						<input v-model="form.is_default" type="checkbox" :true-value="1" :false-value="0" />
						{{ __("Modèle par défaut pour ce journal") }}
					</label>
				</div>

				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs">
					<div class="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 pb-3">
						<div class="flex items-center gap-3">
							<h2 class="text-base font-semibold text-ink-gray-9">{{ __("Lignes d'écriture") }}</h2>
							<Badge theme="blue" :label="`${debit_count} ${__('Débit')}`" />
							<Badge theme="amber" :label="`${credit_count} ${__('Crédit')}`" />
						</div>
						<div class="flex items-center gap-2">
							<Button variant="subtle" size="sm" icon-left="plus" :label="__('Ligne Débit')" @click="add_line('Debit')" />
							<Button variant="subtle" size="sm" icon-left="plus" :label="__('Ligne Crédit')" @click="add_line('Credit')" />
						</div>
					</div>

					<div class="overflow-visible">
						<table class="w-full text-sm">
							<thead>
								<tr class="border-b border-surface-gray-2 text-left text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
									<th class="w-1/3 py-2 pr-3">{{ __("Compte comptable") }}</th>
									<th class="w-28 py-2 pr-3">{{ __("Sens") }}</th>
									<th class="py-2 pr-3">{{ __("Libellé") }}</th>
									<th class="w-40 py-2 pr-3">{{ __("Source montant") }}</th>
									<th class="w-10 py-2"></th>
								</tr>
							</thead>
							<tbody>
								<tr v-for="(line, idx) in form.lines" :key="idx" class="border-b border-surface-gray-2/60 last:border-b-0">
									<td class="relative py-2 pr-3">
										<input
											:value="line.account_label"
											type="text"
											class="w-full rounded-md border border-surface-gray-3 bg-surface-white px-2.5 py-1.5 font-mono text-xs text-ink-gray-9 focus:border-surface-blue-4 focus:outline-none"
											:placeholder="__('Chercher compte (ex: 401, 607)...')"
											@input="on_account_input(idx, $event.target.value)"
											@focus="on_account_input(idx, line.account_label || '')"
										/>
										<div
											v-if="active_line_idx === idx && account_suggestions.length"
											class="absolute left-0 right-3 z-20 mt-1 max-h-48 overflow-y-auto rounded-md border border-surface-gray-2 bg-surface-white shadow-md"
										>
											<button
												v-for="acc in account_suggestions"
												:key="acc.name"
												type="button"
												class="flex w-full items-center justify-between px-2.5 py-1.5 text-left text-xs hover:bg-surface-blue-1/60"
												@click="pick_account(idx, acc)"
											>
												<span class="truncate">
													<strong class="font-mono">{{ acc.account_number }}</strong> — {{ acc.account_name }}
												</span>
											</button>
										</div>
									</td>
									<td class="py-2 pr-3">
										<FormControl v-model="line.side" type="select" :options="SIDE_OPTIONS" />
									</td>
									<td class="py-2 pr-3">
										<FormControl v-model="line.libelle" type="text" :placeholder="__('Libellé optionnel...')" />
									</td>
									<td class="py-2 pr-3">
										<FormControl v-model="line.amount_source" type="select" :options="AMOUNT_SOURCE_OPTIONS" />
									</td>
									<td class="py-2 text-right">
										<Button variant="ghost" theme="red" icon="trash-2" size="sm" @click="remove_line(idx)" />
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</template>
		</div>

		<Dialog v-model="delete_dialog" :options="{ title: __('Supprimer ce modèle ?') }">
			<template #body-content>
				<p class="text-sm text-ink-gray-7">{{ __("Confirmez la suppression du modèle {0}.", [record_name]) }}</p>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="delete_dialog = false" />
				<Button variant="solid" theme="red" :loading="deleting" :label="__('Supprimer')" @click="confirm_delete" />
			</template>
		</Dialog>
	</div>
</template>

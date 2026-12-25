<!-- Model dialogs shared by the payable, receivable, and treasury islands:
     "Appel Modele" opens a panel listing the journal's available Journal Models
     with line preview and loads the selected model into the grid; "Enreg. Modele"
     saves the grid's accounts and sides as a new Journal Model. -->
<script setup>
import { ref, watch } from "vue";
import { Badge, Button, Dialog, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;
const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};

const props = defineProps({
	journal: { type: String, default: "" },
	lines: { type: Array, default: () => [] },
});
const emit = defineEmits(["apply-lines"]);

const METHOD = "erpnext.custom_modules.entries.api";

const appel_open = ref(false);
const models = ref([]);
const selected_model = ref("");
const preview_lines = ref([]);
const preview_loading = ref(false);
const enreg_open = ref(false);
const model_name = ref("");
let saved_lines = [];

function fetch_preview(model_name_val) {
	if (!model_name_val) {
		preview_lines.value = [];
		return;
	}
	preview_loading.value = true;
	frappe
		.xcall(`${METHOD}.get_journal_model_lines`, { model: model_name_val })
		.then((result) => {
			preview_lines.value = (result && result.lines) || [];
		})
		.catch(() => {
			preview_lines.value = [];
		})
		.finally(() => {
			preview_loading.value = false;
		});
}

watch(selected_model, (val) => {
	if (appel_open.value) fetch_preview(val);
});

function open_appel() {
	if (!props.journal) {
		frappe.msgprint({
			title: __("Appel Modele"),
			message: __("Pick a journal first."),
			indicator: "orange",
		});
		return;
	}
	frappe.xcall(`${METHOD}.get_journal_models`, { journal: props.journal }).then((rows) => {
		models.value = rows || [];
		if (!models.value.length) {
			frappe.msgprint({
				title: __("Appel Modele"),
				message: __("Journal {0} has no Journal Model yet.", [props.journal]),
				indicator: "orange",
			});
			return;
		}
		const initial = (models.value.find((m) => m.is_default) || models.value[0]).name;
		selected_model.value = initial;
		appel_open.value = true;
		fetch_preview(initial);
	});
}

function load_model() {
	if (!selected_model.value) return;
	frappe.xcall(`${METHOD}.get_journal_model_lines`, { model: selected_model.value }).then((result) => {
		emit("apply-lines", (result && result.lines) || []);
		frappe.show_alert(__("Model {0} loaded.", [selected_model.value]));
		appel_open.value = false;
	});
}

function open_manage_models() {
	frappe.set_route("journal-model-view");
	appel_open.value = false;
}

function open_enreg() {
	const lines = (props.lines || [])
		.filter((line) => line.account)
		.map((line) => ({
			account: line.account,
			side: flt(line.debit) > 0 ? "Debit" : "Credit",
			libelle: line.libelle || "",
			amount_source: "Manual",
		}));
	if (!lines.length) {
		frappe.msgprint({
			title: __("Enreg. Modele"),
			message: __("The grid has no account lines to save as a model."),
			indicator: "orange",
		});
		return;
	}
	saved_lines = lines;
	model_name.value = __("Model {0}", [frappe.datetime.get_today()]);
	enreg_open.value = true;
}

function save_model() {
	frappe
		.xcall(`${METHOD}.save_journal_model`, {
			journal: props.journal,
			model_name: model_name.value,
			lines: JSON.stringify(saved_lines),
		})
		.then(() => {
			frappe.show_alert({
				message: __("Model {0} saved for journal {1}.", [model_name.value, props.journal]),
				indicator: "green",
			});
			enreg_open.value = false;
		});
}

defineExpose({ open_appel, open_enreg });
</script>

<template>
	<Dialog v-model="appel_open" :options="{ title: __('Appel Modele — {0}', [props.journal]), size: '2xl' }">
		<template #body-content>
			<div class="grid grid-cols-1 gap-4 md:grid-cols-2">
				<div class="space-y-2">
					<div class="flex items-center justify-between">
						<span class="text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
							{{ __("Modèles disponibles") }} ({{ models.length }})
						</span>
						<button
							type="button"
							class="text-xs font-medium text-ink-blue-6 hover:underline"
							@click="open_manage_models"
						>
							{{ __("Gérer les modèles") }}
						</button>
					</div>
					<div class="max-h-64 space-y-1.5 overflow-y-auto pr-1">
						<button
							v-for="m in models"
							:key="m.name"
							type="button"
							class="w-full rounded-md border px-3 py-2 text-left transition"
							:class="
								selected_model === m.name
									? 'border-surface-blue-4 bg-surface-blue-1/60 shadow-xs'
									: 'border-surface-gray-2 bg-surface-white hover:bg-surface-gray-1/60'
							"
							@click="selected_model = m.name"
							@dblclick="selected_model = m.name; load_model()"
						>
							<div class="flex items-center justify-between gap-2">
								<span class="truncate text-sm font-semibold text-ink-gray-9">
									{{ m.model_name || m.name }}
								</span>
								<Badge v-if="m.is_default" theme="green" size="sm" :label="__('Défaut')" />
							</div>
							<div class="mt-0.5 flex items-center gap-2 text-xs text-ink-gray-5">
								<span>{{ m.line_count || 0 }} {{ __("ligne(s)") }}</span>
								<span v-if="m.match_keyword" class="truncate">· {{ m.match_keyword }}</span>
							</div>
						</button>
					</div>
				</div>

				<div class="rounded-md border border-surface-gray-2 bg-surface-gray-1/40 p-3">
					<div class="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-gray-5">
						{{ __("Aperçu des lignes") }}
					</div>
					<div v-if="preview_loading" class="py-6 text-center text-xs text-ink-gray-5">
						{{ __("Chargement...") }}
					</div>
					<div v-else-if="!preview_lines.length" class="py-6 text-center text-xs text-ink-gray-5">
						{{ __("Aucune ligne configurée.") }}
					</div>
					<div v-else class="max-h-56 overflow-y-auto">
						<table class="w-full text-xs">
							<thead>
								<tr class="border-b border-surface-gray-2 text-left text-ink-gray-5">
									<th class="py-1 pr-2">{{ __("Compte") }}</th>
									<th class="py-1 pr-2">{{ __("Sens") }}</th>
									<th class="py-1">{{ __("Source") }}</th>
								</tr>
							</thead>
							<tbody>
								<tr
									v-for="(ln, idx) in preview_lines"
									:key="idx"
									class="border-b border-surface-gray-2/60 last:border-b-0"
								>
									<td class="py-1.5 pr-2 font-mono text-ink-gray-8">{{ ln.account }}</td>
									<td class="py-1.5 pr-2">
										<Badge
											size="sm"
											:theme="ln.side === 'Credit' ? 'amber' : 'blue'"
											:label="ln.side === 'Credit' ? __('Crédit') : __('Débit')"
										/>
									</td>
									<td class="py-1.5 text-ink-gray-6">{{ ln.amount_source || "Manual" }}</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</template>
		<template #actions>
			<Button variant="subtle" :label="__('Annuler')" @click="appel_open = false" />
			<Button variant="solid" :label="__('Charger le modèle')" :disabled="!selected_model" @click="load_model" />
		</template>
	</Dialog>

	<Dialog v-model="enreg_open" :options="{ title: __('Enreg. Modele') }">
		<template #body-content>
			<FormControl v-model="model_name" type="text" :label="__('Nom du modèle')" />
		</template>
		<template #actions>
			<Button variant="subtle" :label="__('Annuler')" @click="enreg_open = false" />
			<Button variant="solid" :label="__('Enregistrer')" @click="save_model" />
		</template>
	</Dialog>
</template>

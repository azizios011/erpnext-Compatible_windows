<!-- Entreprises — xlsx import dialog for the Import Configuration hub.
     Mirrors PlanComptableImportDialog using organization.importing.{template,validate,import_records}. -->
<script setup>
import { computed, ref, watch } from "vue";
import { Button, Dialog, Spinner } from "frappe-ui";
import { useUploader } from "@framework/ui/FileUpload";

const frappe = window.frappe;
const __ = window.__;

const open = defineModel("open", { type: Boolean, default: false });
const emit = defineEmits(["imported"]);

const TARGET = "Entreprise";
const API = "erpnext.custom_modules.organization.importing.";

// choose | uploading | checking | summary | importing | done
const step = ref("choose");
const file_url = ref("");
const file_name = ref("");
const result = ref(null);
const final_result = ref(null);
const dialog_errors = ref([]);
const drag_over = ref(false);
const file_input = ref(null);
const template_loading = ref(false);

const uploader = useUploader({
	multiple: false,
	isPrivate: true,
	restrictions: { allowed_file_types: [".xlsx"] },
});

watch(open, (isOpen) => {
	if (isOpen) reset();
});

function reset() {
	step.value = "choose";
	file_url.value = "";
	file_name.value = "";
	result.value = null;
	final_result.value = null;
	dialog_errors.value = [];
	drag_over.value = false;
	uploader.clear();
	if (file_input.value) file_input.value.value = "";
}

async function download_template() {
	template_loading.value = true;
	dialog_errors.value = [];
	try {
		const res = await frappe.xcall(API + "template", { target: TARGET });
		if (res?.file_url) {
			window.open(res.file_url, "_blank");
		}
	} catch (error) {
		dialog_errors.value = [extract_error(error)];
	} finally {
		template_loading.value = false;
	}
}

function pick_file() {
	file_input.value?.click();
}

function on_change(event) {
	const files = event.target?.files;
	if (files?.length) void handle_files(files);
	event.target.value = "";
}

function on_drop(event) {
	drag_over.value = false;
	const files = event.dataTransfer?.files;
	if (files?.length) void handle_files(files);
}

async function handle_files(files) {
	dialog_errors.value = [];
	const file = files[0];
	if (!file) return;
	if (!file.name.toLowerCase().endsWith(".xlsx")) {
		dialog_errors.value = [__("Le fichier doit être un classeur Excel .xlsx.")];
		return;
	}
	uploader.clear();
	uploader.add([file]);
	step.value = "uploading";
	try {
		const results = await uploader.commit();
		const uploaded = results?.[0];
		if (!uploaded?.file_url) {
			throw new Error(__("L'envoi du fichier a échoué."));
		}
		file_url.value = uploaded.file_url;
		file_name.value = uploaded.file_name || file.name;
		await run_check();
	} catch (error) {
		dialog_errors.value = collect_upload_errors(error);
		uploader.clear();
		step.value = "choose";
	}
}

function collect_upload_errors(error) {
	const messages = [...(uploader.errors.value || [])];
	const item_error = uploader.items.find((item) => item.error)?.error;
	if (item_error) messages.push(item_error);
	if (!messages.length) messages.push(error?.message || String(error));
	return messages;
}

function extract_error(error) {
	if (typeof error === "string" && error) return error;
	if (error && typeof error === "object") {
		if (error.message) return String(error.message);
		if (error._server_messages) {
			try {
				const messages =
					typeof error._server_messages === "string"
						? JSON.parse(error._server_messages)
						: error._server_messages;
				const text = (messages || [])
					.map((m) => (typeof m === "string" ? JSON.parse(m)?.message : m?.message))
					.filter(Boolean)
					.join(" · ");
				if (text) return text;
			} catch {
				// fall through
			}
		}
		if (error.exc) return String(error.exc).split("\n").pop();
	}
	return __("L'import a échoué — voir le message d'erreur affiché.");
}

async function run_check() {
	step.value = "checking";
	dialog_errors.value = [];
	try {
		result.value = await frappe.xcall(API + "validate", {
			file_url: file_url.value,
			target: TARGET,
		});
		step.value = "summary";
	} catch (error) {
		dialog_errors.value = [extract_error(error)];
		step.value = "choose";
	}
}

async function run_import() {
	step.value = "importing";
	dialog_errors.value = [];
	try {
		final_result.value = await frappe.xcall(API + "import_records", {
			file_url: file_url.value,
			target: TARGET,
		});
		emit("imported", final_result.value);
		step.value = "done";
	} catch (error) {
		dialog_errors.value = [extract_error(error)];
		step.value = "summary";
	}
}

const has_errors = computed(() => (result.value?.error_count || 0) > 0);
const preview_columns = computed(() => (result.value?.columns || []).slice(0, 8));
</script>

<template>
	<Dialog v-model="open" :title="__('Importer Entreprises')" :options="{ size: '2xl' }">
		<template #default>
			<div v-if="dialog_errors.length" class="mb-4 rounded-lg border border-surface-red-3 bg-surface-red-1 p-3">
				<div class="text-p-sm font-semibold text-ink-red-8">{{ __("Erreur") }}</div>
				<ul class="mt-1 list-disc space-y-0.5 pl-5 text-p-sm text-ink-red-7">
					<li v-for="(message, index) in dialog_errors" :key="index">{{ message }}</li>
				</ul>
			</div>

			<!-- Choose file -->
			<div v-if="step === 'choose' || step === 'uploading'" class="space-y-3">
				<div class="flex items-center justify-between gap-2">
					<p class="text-p-sm text-ink-gray-6">
						{{ __("Un classeur .xlsx conforme à l'Import Configuration d'Entreprise.") }}
					</p>
					<Button
						variant="subtle"
						size="sm"
						:loading="template_loading"
						:label="__('Télécharger le modèle')"
						@click="download_template"
					/>
				</div>

				<div
					v-if="!uploader.items.length"
					class="cursor-pointer rounded-lg border border-dashed border-surface-gray-3 bg-surface-gray-1/40 p-6 text-center transition-colors hover:bg-surface-gray-1"
					:class="{ 'border-ink-gray-5 bg-surface-gray-1': drag_over }"
					@click="pick_file"
					@dragover.prevent="drag_over = true"
					@dragleave.prevent="drag_over = false"
					@drop.prevent="on_drop"
				>
					<p class="text-p-sm font-medium text-ink-gray-7">{{ __("Déposez le fichier Excel .xlsx ici") }}</p>
					<p class="mt-0.5 text-xs text-ink-gray-5">{{ __("ou") }}</p>
					<div class="mt-2">
						<Button variant="subtle" :label="__('Parcourir')" @click.stop="pick_file" />
					</div>
				</div>

				<div v-else class="rounded-lg border border-surface-gray-2 bg-surface-gray-1/60 p-4">
					<div class="flex items-center gap-3">
						<Spinner v-if="step === 'uploading'" class="size-4 shrink-0" />
						<div class="min-w-0 flex-1">
							<div class="truncate text-p-sm font-semibold text-ink-gray-9">
								{{ file_name || uploader.items[0]?.name }}
							</div>
							<div class="text-xs text-ink-gray-5">
								{{ step === "uploading" ? __("Envoi du fichier...") : __("Fichier reçu.") }}
							</div>
						</div>
					</div>
				</div>
				<input ref="file_input" type="file" accept=".xlsx" class="hidden" @change="on_change" />
			</div>

			<!-- Checking -->
			<div v-else-if="step === 'checking'" class="flex items-center gap-3 rounded-lg border border-surface-gray-2 bg-surface-gray-1/60 p-4">
				<Spinner class="size-4 shrink-0" />
				<span class="text-p-sm text-ink-gray-7">{{ __("Validation du fichier...") }}</span>
			</div>

			<!-- Summary -->
			<div v-else-if="step === 'summary' && result" class="space-y-4">
				<div v-if="has_errors" class="rounded-lg border border-surface-red-3 bg-surface-red-1 p-3">
					<div class="text-p-sm font-semibold text-ink-red-8">
						{{ __("{0} ligne(s) invalide(s).", [result.error_count]) }}
					</div>
					<p v-if="result.error_count > (result.errors?.length || 0)" class="mt-0.5 text-xs text-ink-red-7">
						{{ __("Premières {0} affichées.", [result.errors.length]) }}
					</p>
					<ul class="mt-2 max-h-56 list-disc space-y-0.5 overflow-y-auto pl-5 text-xs text-ink-red-8">
						<li v-for="(err, idx) in result.errors" :key="idx">{{ err }}</li>
					</ul>
				</div>

				<template v-else>
					<div class="rounded-lg border border-surface-green-3 bg-surface-green-1 p-3 text-p-sm text-ink-green-8">
						<b>{{ __("Validation OK") }} — {{ __("Lignes valides: {0}", [result.row_count]) }}</b>
						<div class="mt-0.5 text-xs">
							{{ __("Cliquer Importer pour écrire ces {0} ligne(s) dans Entreprise.", [result.row_count]) }}
						</div>
					</div>

					<div v-if="result.preview?.length" class="max-h-60 overflow-auto rounded border border-surface-gray-2">
						<table class="w-full text-left border-collapse text-xs">
							<thead>
								<tr class="border-b border-surface-gray-2 bg-surface-gray-1">
									<th v-for="col in preview_columns" :key="col" class="px-2.5 py-1.5 font-semibold text-ink-gray-6">
										{{ col }}
									</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-surface-gray-2">
								<tr v-for="(row, ridx) in result.preview" :key="ridx">
									<td v-for="col in preview_columns" :key="col" class="px-2.5 py-1.5 text-ink-gray-8 whitespace-nowrap">
										{{ row[col] || "" }}
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</template>
			</div>

			<!-- Importing -->
			<div v-else-if="step === 'importing'" class="flex items-center gap-3 rounded-lg border border-surface-gray-2 bg-surface-gray-1/60 p-4">
				<Spinner class="size-4 shrink-0" />
				<span class="text-p-sm text-ink-gray-7">{{ __("Import en cours...") }}</span>
			</div>

			<!-- Done -->
			<div v-else-if="step === 'done' && final_result" class="rounded-lg border border-surface-green-3 bg-surface-green-1 p-4 text-p-sm text-ink-green-8">
				<div class="font-semibold">{{ __("Import terminé") }}</div>
				<div class="mt-1">
					{{ __("{0} créé(s) · {1} mis à jour · {2} ignoré(s)", [final_result.inserted || 0, final_result.updated || 0, final_result.skipped || 0]) }}
				</div>
			</div>
		</template>

		<template #actions>
			<template v-if="step === 'choose' || step === 'uploading'">
				<Button variant="subtle" :label="__('Fermer')" :disabled="step === 'uploading'" @click="open = false" />
			</template>
			<template v-else-if="step === 'summary' && result">
				<Button variant="ghost" :label="__('Choisir un autre fichier')" @click="reset" />
				<Button
					v-if="!has_errors"
					variant="solid"
					:label="__('Importer {0} entreprise(s)', [result.row_count])"
					@click="run_import"
				/>
			</template>
			<template v-else-if="step === 'done'">
				<Button variant="solid" :label="__('Fermer')" @click="open = false" />
			</template>
		</template>
	</Dialog>
</template>

<script setup>
import { onMounted, onUnmounted, ref, watch } from "vue";

const frappe = window.frappe;
const __ = window.__ || ((s) => s);

const props = defineProps({
	open: { type: Boolean, default: false },
	entryDoctype: { type: String, required: true },
	entryName: { type: String, default: "" },
	currentSourceDoctype: { type: String, default: "" },
	currentSourceName: { type: String, default: "" },
});

const emit = defineEmits(["close", "attached", "preview"]);

const API = "erpnext.custom_modules.entries.api";

const loading = ref(false);
const attaching = ref("");
const error_msg = ref("");
const search = ref("");
const selected_dt = ref("all");
const with_attachment_only = ref(false);
const source_doctypes = ref([]);
const rows = ref([]);

let search_timer = null;

async function load_docs() {
	if (!props.open) return;
	loading.value = true;
	error_msg.value = "";
	try {
		const res = await frappe.xcall(`${API}.list_attachable_facturation_docs`, {
			entry_doctype: props.entryDoctype,
			search: search.value,
			source_doctype: selected_dt.value,
			with_attachment_only: with_attachment_only.value ? 1 : 0,
		});
		source_doctypes.value = res?.source_doctypes || [];
		rows.value = res?.rows || [];
	} catch (err) {
		error_msg.value = err?.message || __("Impossible de charger les documents Facturation.");
	} finally {
		loading.value = false;
	}
}

async function attach(row) {
	const key = `${row.source_doctype}::${row.source_name}`;
	attaching.value = key;
	error_msg.value = "";
	try {
		const res = await frappe.xcall(`${API}.attach_facturation_source`, {
			entry_doctype: props.entryDoctype,
			source_doctype: row.source_doctype,
			source_name: row.source_name,
			entry_name: props.entryName || "",
		});
		emit("attached", res);
		emit("close");
	} catch (err) {
		error_msg.value = err?.message || __("Impossible d'attacher ce document.");
	} finally {
		attaching.value = "";
	}
}

function is_current(row) {
	return row.source_doctype === props.currentSourceDoctype && row.source_name === props.currentSourceName;
}

function is_linked_elsewhere(row) {
	return Boolean(row.entry && row.entry !== props.entryName);
}

function on_keydown(e) {
	if (e.key === "Escape" && props.open) emit("close");
}

watch(
	() => props.open,
	(isOpen) => {
		if (isOpen) {
			search.value = "";
			selected_dt.value = "all";
			error_msg.value = "";
			load_docs();
		}
	}
);
watch([selected_dt, with_attachment_only], () => load_docs());
watch(search, () => {
	clearTimeout(search_timer);
	search_timer = setTimeout(load_docs, 220);
});

onMounted(() => window.addEventListener("keydown", on_keydown));
onUnmounted(() => {
	clearTimeout(search_timer);
	window.removeEventListener("keydown", on_keydown);
});
</script>

<template>
	<div v-if="open" class="fixed inset-0 z-[1060] flex items-center justify-center p-4">
		<!-- Backdrop: closes panel when clicking outside -->
		<div class="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]" @click="emit('close')"></div>

		<div class="relative z-10 flex max-h-[85vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl">
			<!-- Header -->
			<div class="flex shrink-0 items-center justify-between gap-3 border-b border-slate-200 bg-slate-50 px-5 py-3.5">
				<div>
					<h3 class="text-sm font-semibold text-slate-900">
						{{ __("Joindre un document Facturation") }}
					</h3>
					<p class="text-[11.5px] text-slate-500">
						{{ __("Sélectionnez une pièce de l'espace Facturation pour {0}.", [__(entryDoctype)]) }}
					</p>
				</div>
				<button
					type="button"
					class="inline-flex h-8 w-8 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
					:title="__('Fermer')"
					@click="emit('close')"
				>
					✕
				</button>
			</div>

			<!-- Filters -->
			<div class="flex shrink-0 flex-wrap items-center gap-2.5 border-b border-slate-200 bg-white px-5 py-3">
				<input
					v-model="search"
					type="search"
					class="h-8 min-w-[220px] flex-1 rounded-md border border-slate-300 bg-white px-3 text-xs text-slate-900 outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
					:placeholder="__('Rechercher réf, MVT, fichier, tiers...')"
				/>

				<div class="flex flex-wrap items-center gap-1">
					<button
						type="button"
						class="h-7 rounded-full border px-2.5 text-[11px] font-medium transition"
						:class="selected_dt === 'all' ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'"
						@click="selected_dt = 'all'"
					>
						{{ __("Tous") }}
					</button>
					<button
						v-for="dt in source_doctypes"
						:key="dt"
						type="button"
						class="h-7 rounded-full border px-2.5 text-[11px] font-medium transition"
						:class="selected_dt === dt ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100'"
						@click="selected_dt = dt"
					>
						{{ __(dt) }}
					</button>
				</div>

				<label class="flex cursor-pointer items-center gap-1.5 text-[11.5px] text-slate-600">
					<input v-model="with_attachment_only" type="checkbox" class="rounded border-slate-300" />
					{{ __("Avec pièce jointe") }}
				</label>
			</div>

			<!-- Error -->
			<div v-if="error_msg" class="mx-5 mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
				{{ error_msg }}
			</div>

			<!-- List -->
			<div class="min-h-0 flex-1 overflow-auto">
				<table class="w-full border-collapse text-left text-xs">
					<thead class="sticky top-0 z-10 border-b border-slate-200 bg-slate-50 text-[10.5px] font-semibold uppercase tracking-wide text-slate-500">
						<tr>
							<th class="px-4 py-2.5">{{ __("Type / N°") }}</th>
							<th class="px-3 py-2.5">{{ __("Réf / Tiers") }}</th>
							<th class="px-3 py-2.5">{{ __("Date") }}</th>
							<th class="px-3 py-2.5">{{ __("Pièce") }}</th>
							<th class="px-3 py-2.5 text-center">{{ __("Statut") }}</th>
							<th class="px-4 py-2.5 text-right">{{ __("Action") }}</th>
						</tr>
					</thead>
					<tbody class="divide-y divide-slate-100">
						<tr v-if="loading">
							<td colspan="6" class="px-4 py-10 text-center text-slate-500">{{ __("Chargement...") }}</td>
						</tr>
						<tr v-else-if="!rows.length">
							<td colspan="6" class="px-4 py-10 text-center text-slate-500">
								{{ __("Aucun document Facturation trouvé dans le contexte actuel.") }}
							</td>
						</tr>
						<tr v-for="row in rows" :key="`${row.source_doctype}::${row.source_name}`" class="hover:bg-slate-50">
							<td class="px-4 py-2.5">
								<div class="font-mono font-semibold text-slate-900">{{ row.source_name }}</div>
								<div class="text-[11px] text-slate-500">{{ __(row.source_doctype) }}</div>
							</td>
							<td class="max-w-[220px] px-3 py-2.5">
								<div class="truncate font-medium text-slate-800">{{ row.reference_number || "—" }}</div>
								<div v-if="row.party_label" class="truncate text-[11px] text-slate-500">{{ row.party_label }}</div>
							</td>
							<td class="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] text-slate-600">
								{{ row.posting_date || "—" }}
							</td>
							<td class="px-3 py-2.5">
								<button
									v-if="row.attachment"
									type="button"
									class="inline-flex items-center gap-1 rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700 hover:bg-blue-100"
									@click="emit('preview', row)"
								>
									<span>{{ __("Aperçu") }}</span>
								</button>
								<span v-else class="text-slate-300">—</span>
							</td>
							<td class="px-3 py-2.5 text-center">
								<span
									v-if="is_current(row)"
									class="inline-flex rounded-full bg-emerald-100 px-2 py-0.5 text-[10.5px] font-semibold text-emerald-700"
								>
									{{ __("Lié ici") }}
								</span>
								<span
									v-else-if="is_linked_elsewhere(row)"
									class="inline-flex rounded-full bg-amber-100 px-2 py-0.5 text-[10.5px] font-medium text-amber-800"
									:title="row.entry"
								>
									{{ __("Lié") }}
								</span>
								<span
									v-else
									class="inline-flex rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-600"
								>
									{{ __("Disponible") }}
								</span>
							</td>
							<td class="whitespace-nowrap px-4 py-2.5 text-right">
								<button
									v-if="!is_current(row) && !is_linked_elsewhere(row)"
									type="button"
									class="inline-flex h-7 items-center rounded-md bg-slate-900 px-3 text-[11px] font-semibold text-white transition hover:bg-slate-700 disabled:opacity-50"
									:disabled="attaching === `${row.source_doctype}::${row.source_name}`"
									@click="attach(row)"
								>
									{{ attaching === `${row.source_doctype}::${row.source_name}` ? "..." : __("Attacher") }}
								</button>
								<span v-else-if="is_current(row)" class="text-[11px] font-medium text-emerald-700">{{ __("Actuel") }}</span>
								<span v-else class="font-mono text-[10.5px] text-slate-400">{{ row.entry }}</span>
							</td>
						</tr>
					</tbody>
				</table>
			</div>

			<!-- Footer -->
			<div class="flex shrink-0 items-center justify-end border-t border-slate-200 bg-slate-50 px-5 py-2.5">
				<button
					type="button"
					class="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
					@click="emit('close')"
				>
					{{ __("Fermer") }}
				</button>
			</div>
		</div>
	</div>
</template>

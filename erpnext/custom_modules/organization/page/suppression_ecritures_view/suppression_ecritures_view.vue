<script setup>
import { computed, onBeforeUnmount, onErrorCaptured, onMounted, ref } from "vue";
import { Badge, Button, Dialog, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.organization.suppression_ecritures_api";

const ENTRY_TYPE_OPTIONS = [
	{ label: __("Tous"), value: "" },
	{ label: "Payable", value: "Payable" },
	{ label: "Receivable", value: "Receivable" },
	{ label: "Treasury", value: "Treasury" },
	{ label: "Declaration", value: "Declaration" },
];

const ORIGIN_OPTIONS = [
	{ label: __("Tous"), value: "" },
	{ label: __("Importé"), value: "Imported" },
	{ label: __("Saisie"), value: "Saisie" },
];

const TYPE_THEME = {
	Payable: "blue",
	Receivable: "green",
	Treasury: "amber",
	Declaration: "purple",
	"Sans écriture": "gray",
};

const render_error = ref(null);
onErrorCaptured((error, _inst, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── Filters & Pagination ────────────────────────────────────────────────────
const filters = ref({
	journal: "",
	mvt: "",
	ref_doc: "",
	date_from: "",
	date_to: "",
	compte: "",
	libelle: "",
	entry_type: "",
	origin: "",
});

const page = ref(1);
const page_size = ref(20);
const rows = ref([]);
const total = ref(0);
const counts_info = ref({ counts: {}, total: 0, lettered: 0 });
const loading = ref(false);

// ── Selection ───────────────────────────────────────────────────────────────
const selected = ref({});
const select_all_matching = ref(false);

// ── Confirm dialog & background deletion job ────────────────────────────────
const confirm_dialog = ref(false);
const confirm_mode = ref("selected"); // 'selected' | 'all'
const confirm_info = ref({ counts: {}, total: 0, lettered: 0 });
const confirm_text = ref("");
const force_delete = ref(false);
const deleting = ref(false);
const job_state = ref(null);
let poll_timer = null;

const is_system_manager = computed(() => (frappe.user_roles || []).includes("System Manager"));
const selected_list = computed(() => Object.values(selected.value));
const selected_count = computed(() => (select_all_matching.value ? total.value : selected_list.value.length));
const all_page_checked = computed(
	() => rows.value.length > 0 && rows.value.every((r) => Boolean(selected.value[row_key(r)]))
);

const page_from = computed(() => (total.value ? (page.value - 1) * page_size.value + 1 : 0));
const page_to = computed(() => Math.min(page.value * page_size.value, total.value));

function row_key(row) {
	return `${row.doctype}::${row.name}`;
}

function clean_filters() {
	const out = {};
	for (const [k, v] of Object.entries(filters.value)) {
		if (v !== "" && v !== null && v !== undefined) out[k] = String(v).trim();
	}
	return out;
}

function format_amount(val) {
	const n = Number(val || 0);
	return n.toLocaleString("fr-TN", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
}

function stop_polling() {
	if (poll_timer) {
		clearInterval(poll_timer);
		poll_timer = null;
	}
}

// ── Search & Counts ─────────────────────────────────────────────────────────
function run_search(target_page = 1) {
	page.value = target_page;
	select_all_matching.value = false;
	loading.value = true;
	const f_json = JSON.stringify(clean_filters());

	Promise.all([
		frappe.xcall(`${API}.search_transactions`, {
			filters: f_json,
			page: page.value,
			page_size: page_size.value,
		}),
		frappe.xcall(`${API}.count_transactions`, { filters: f_json }),
	])
		.then(([search_res, count_res]) => {
			rows.value = search_res?.rows || [];
			total.value = search_res?.total || 0;
			counts_info.value = count_res || { counts: {}, total: total.value, lettered: 0 };
		})
		.finally(() => {
			loading.value = false;
		});
}

function reset_filters() {
	filters.value = {
		journal: "",
		mvt: "",
		ref_doc: "",
		date_from: "",
		date_to: "",
		compte: "",
		libelle: "",
		entry_type: "",
		origin: "",
	};
	selected.value = {};
	run_search(1);
}

function toggle_row(row) {
	const k = row_key(row);
	const next = { ...selected.value };
	if (next[k]) {
		delete next[k];
		select_all_matching.value = false;
	} else {
		next[k] = {
			name: row.name,
			doctype: row.doctype,
			journal: row.journal,
			mvt: row.mvt,
			entry_type: row.entry_type,
			has_lettered: row.has_lettered,
		};
	}
	selected.value = next;
}

function toggle_all_page(checked) {
	const next = { ...selected.value };
	for (const r of rows.value) {
		const k = row_key(r);
		if (checked) {
			next[k] = {
				name: r.name,
				doctype: r.doctype,
				journal: r.journal,
				mvt: r.mvt,
				entry_type: r.entry_type,
				has_lettered: r.has_lettered,
			};
		} else {
			delete next[k];
			select_all_matching.value = false;
		}
	}
	selected.value = next;
}

function select_all_results() {
	select_all_matching.value = true;
	toggle_all_page(true);
}

// ── Deletion flow ───────────────────────────────────────────────────────────
function open_delete_dialog(mode) {
	confirm_mode.value = mode;
	confirm_text.value = "";
	force_delete.value = false;

	if (mode === "selected" && !select_all_matching.value) {
		const counts = {};
		let lettered = 0;
		for (const item of selected_list.value) {
			const label = item.entry_type || item.doctype;
			counts[label] = (counts[label] || 0) + 1;
			if (item.has_lettered) lettered += 1;
		}
		confirm_info.value = { counts, total: selected_list.value.length, lettered };
		confirm_dialog.value = true;
		return;
	}

	frappe
		.xcall(`${API}.count_transactions`, { filters: JSON.stringify(clean_filters()) })
		.then((res) => {
			confirm_info.value = res || { counts: {}, total: 0, lettered: 0 };
			confirm_dialog.value = true;
		});
}

function start_delete_polling(job_id) {
	stop_polling();
	const poll = () => {
		frappe
			.xcall(`${API}.get_delete_job_status`, { job_id })
			.then((st) => {
				if (!st) return;
				job_state.value = st;
				if (st.status === "done") {
					stop_polling();
					deleting.value = false;
					const r = st.result || {};
					frappe.show_alert(
						{
							message: __("{0} supprimées, {1} ignorées, {2} échouées", [
								r.deleted || 0,
								r.skipped || 0,
								r.failed || 0,
							]),
							indicator: r.deleted ? "green" : "orange",
						},
						8
					);
					selected.value = {};
					select_all_matching.value = false;
					run_search(1);
				} else if (st.status === "error" || st.status === "unknown") {
					stop_polling();
					deleting.value = false;
				}
			})
			.catch(() => {});
	};
	poll();
	poll_timer = setInterval(poll, 1200);
}

function execute_delete() {
	if (confirm_text.value.trim() !== "SUPPRIMER") {
		frappe.msgprint(__("Tapez exactement SUPPRIMER pour confirmer."));
		return;
	}

	const args = { force: force_delete.value ? 1 : 0 };
	if (confirm_mode.value === "all" || select_all_matching.value) {
		args.filters = JSON.stringify(clean_filters());
		args.select_all = 1;
	} else {
		args.names = JSON.stringify(selected_list.value);
	}

	deleting.value = true;
	confirm_dialog.value = false;
	frappe
		.xcall(`${API}.delete_transactions`, args)
		.then((res) => {
			if (res?.enqueued && res?.job_id) {
				job_state.value = {
					status: "running",
					pct: 5,
					message: __("Suppression de {0} écritures en arrière-plan...", [res.count || 0]),
				};
				start_delete_polling(res.job_id);
			} else {
				deleting.value = false;
				job_state.value = null;
				frappe.show_alert(
					{
						message: __("{0} supprimées, {1} ignorées (lettrées), {2} échouées", [
							res?.deleted || 0,
							res?.skipped || 0,
							res?.failed || 0,
						]),
						indicator: res?.deleted ? "green" : "orange",
					},
					10
				);
				selected.value = {};
				select_all_matching.value = false;
				run_search(1);
			}
		})
		.catch(() => {
			deleting.value = false;
		});
}

onMounted(() => {
	emit("title", __("Suppression des Écritures"));
	run_search(1);
});

onBeforeUnmount(stop_polling);
</script>

<template>
	<div class="h-full overflow-y-auto bg-surface-gray-1/50 p-6">
		<div v-if="render_error" class="rounded-lg border border-surface-red-3 bg-surface-red-1 p-4 text-sm text-ink-red-7">
			{{ render_error }}
		</div>

		<div v-else class="mx-auto max-w-6xl space-y-5">
			<!-- Header -->
			<div class="flex flex-wrap items-center justify-between gap-3">
				<div>
					<h1 class="text-xl font-semibold text-ink-gray-9">{{ __("Suppression des Écritures") }}</h1>
					<p class="text-xs text-ink-gray-5">
						{{ __("Recherchez et supprimez les écritures (Payable, Receivable, Treasury, DM ou Grand Livre hérité) du contexte actif.") }}
					</p>
				</div>
				<div class="flex flex-wrap items-center gap-2">
					<Button
						variant="outline"
						icon-left="refresh-cw"
						:loading="loading"
						:label="__('Actualiser')"
						@click="run_search(page)"
					/>
					<Button
						variant="subtle"
						theme="red"
						icon-left="trash-2"
						:disabled="selected_count === 0 || deleting"
						:label="__('Supprimer la sélection ({0})', [selected_count])"
						@click="open_delete_dialog('selected')"
					/>
					<Button
						variant="solid"
						theme="red"
						icon-left="alert-triangle"
						:disabled="counts_info.total === 0 || deleting"
						:label="__('Tout supprimer ({0})', [counts_info.total])"
						@click="open_delete_dialog('all')"
					/>
				</div>
			</div>

			<!-- KPI Cards -->
			<div class="grid grid-cols-2 gap-3 md:grid-cols-4">
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Écritures trouvées") }}</div>
					<div class="mt-1 text-2xl font-semibold text-ink-gray-9">{{ counts_info.total || 0 }}</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Lettrées / Pointées") }}</div>
					<div class="mt-1 text-2xl font-semibold text-ink-amber-7">{{ counts_info.lettered || 0 }}</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Sélectionnées") }}</div>
					<div class="mt-1 text-2xl font-semibold text-ink-blue-7">{{ selected_count }}</div>
				</div>
				<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs">
					<div class="text-xs font-medium text-ink-gray-5">{{ __("Répartition") }}</div>
					<div class="mt-1.5 flex flex-wrap gap-1">
						<template v-for="(cnt, label) in counts_info.counts || {}" :key="label">
							<Badge v-if="cnt > 0" size="sm" :theme="TYPE_THEME[label] || 'gray'" :label="`${label}: ${cnt}`" />
						</template>
						<span v-if="!counts_info.total" class="text-xs text-ink-gray-4">—</span>
					</div>
				</div>
			</div>

			<!-- Background deletion progress -->
			<div
				v-if="job_state && deleting"
				class="rounded-lg border border-surface-blue-3 bg-surface-white p-4 shadow-xs"
			>
				<div class="mb-2 flex items-center justify-between text-xs font-semibold text-ink-blue-7">
					<span>{{ __("Suppression en arrière-plan...") }}</span>
					<span class="font-mono">{{ job_state.pct || 0 }}%</span>
				</div>
				<div class="mb-2 h-2 overflow-hidden rounded-full bg-surface-gray-2">
					<div
						class="h-full animate-pulse rounded-full bg-blue-600 transition-all duration-300"
						:style="{ width: `${Math.max(0, Math.min(100, Number(job_state.pct || 0)))}%`, backgroundColor: '#2563eb' }"
					/>
				</div>
				<div class="text-xs text-ink-gray-6">{{ job_state.message }}</div>
			</div>

			<!-- Filters Card -->
			<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-4 shadow-xs" @keyup.enter="run_search(1)">
				<div class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
					<FormControl v-model="filters.journal" type="text" :label="__('Journal')" placeholder="AC, VT, BQ..." />
					<FormControl v-model="filters.mvt" type="text" :label="__('MVT')" />
					<FormControl v-model="filters.ref_doc" type="text" :label="__('N° Doc')" />
					<FormControl v-model="filters.compte" type="text" :label="__('Compte')" placeholder="401, 411..." />
					<FormControl v-model="filters.libelle" type="text" :label="__('Libellé contient')" />
					<FormControl v-model="filters.date_from" type="date" :label="__('Date de')" />
					<FormControl v-model="filters.date_to" type="date" :label="__('Date à')" />
					<FormControl v-model="filters.entry_type" type="select" :label="__('Type')" :options="ENTRY_TYPE_OPTIONS" />
					<FormControl v-model="filters.origin" type="select" :label="__('Origine')" :options="ORIGIN_OPTIONS" />
					<div class="flex items-end gap-2">
						<Button variant="solid" class="flex-1" :loading="loading" :label="__('Rechercher')" @click="run_search(1)" />
						<Button variant="subtle" :label="__('RAZ')" @click="reset_filters" />
					</div>
				</div>
			</div>

			<!-- Select all matching banner -->
			<div
				v-if="total > rows.length"
				class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-surface-blue-3 bg-surface-blue-1 px-4 py-2.5 text-xs text-ink-blue-7"
			>
				<span v-if="!select_all_matching">
					{{ __("Affichage de {0} écritures sur {1} correspondantes.", [rows.length, total]) }}
				</span>
				<span v-else class="font-semibold">
					{{ __("Toutes les {0} écritures correspondantes sont sélectionnées.", [total]) }}
				</span>
				<button
					v-if="!select_all_matching"
					type="button"
					class="font-semibold underline hover:no-underline"
					@click="select_all_results"
				>
					{{ __("Sélectionner les {0} écritures", [total]) }}
				</button>
				<button
					v-else
					type="button"
					class="font-semibold underline hover:no-underline"
					@click="select_all_matching = false; selected = {}"
				>
					{{ __("Annuler la sélection") }}
				</button>
			</div>

			<!-- Results Table Card -->
			<div class="rounded-lg border border-surface-gray-2 bg-surface-white shadow-xs">
				<div class="overflow-x-auto">
					<table class="w-full text-left text-sm">
						<thead>
							<tr class="border-b border-surface-gray-2 bg-surface-gray-1/70 text-xs uppercase text-ink-gray-5">
								<th class="w-10 px-3 py-2.5 text-center">
									<input
										type="checkbox"
										:checked="all_page_checked"
										@change="toggle_all_page($event.target.checked)"
									/>
								</th>
								<th class="px-3 py-2.5 font-medium">{{ __("MVT") }}</th>
								<th class="px-3 py-2.5 font-medium">{{ __("Journal") }}</th>
								<th class="px-3 py-2.5 font-medium">{{ __("Date") }}</th>
								<th class="px-3 py-2.5 font-medium">{{ __("Libellé") }}</th>
								<th class="px-3 py-2.5 font-medium">{{ __("Réf") }}</th>
								<th class="px-3 py-2.5 text-right font-medium">{{ __("Débit") }}</th>
								<th class="px-3 py-2.5 text-right font-medium">{{ __("Crédit") }}</th>
								<th class="px-3 py-2.5 font-medium">{{ __("Type") }}</th>
								<th class="px-3 py-2.5 text-center font-medium">{{ __("Origine") }}</th>
								<th class="px-3 py-2.5 text-center font-medium">{{ __("Lettré") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="loading">
								<td colspan="11" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Chargement...") }}</td>
							</tr>
							<tr v-else-if="!rows.length">
								<td colspan="11" class="px-4 py-8 text-center text-xs text-ink-gray-5">{{ __("Aucune écriture trouvée.") }}</td>
							</tr>
							<tr
								v-for="row in rows"
								:key="row_key(row)"
								class="border-b border-surface-gray-2/70 transition last:border-b-0 hover:bg-surface-gray-1/60"
							>
								<td class="px-3 py-2.5 text-center">
									<input
										type="checkbox"
										:checked="Boolean(selected[row_key(row)])"
										@change="toggle_row(row)"
									/>
								</td>
								<td class="px-3 py-2.5 font-mono text-xs font-semibold text-ink-gray-9">{{ row.mvt || "—" }}</td>
								<td class="px-3 py-2.5 font-mono text-xs text-ink-gray-8">{{ row.journal || "—" }}</td>
								<td class="px-3 py-2.5 font-mono text-xs text-ink-gray-7">{{ row.date_operation || "—" }}</td>
								<td class="max-w-xs truncate px-3 py-2.5 text-xs text-ink-gray-8" :title="row.libelle">{{ row.libelle || "—" }}</td>
								<td class="px-3 py-2.5 font-mono text-xs text-ink-gray-6">{{ row.ref_doc || "—" }}</td>
								<td class="px-3 py-2.5 text-right font-mono text-xs text-ink-gray-9">{{ format_amount(row.total_debit) }}</td>
								<td class="px-3 py-2.5 text-right font-mono text-xs text-ink-gray-9">{{ format_amount(row.total_credit) }}</td>
								<td class="px-3 py-2.5">
									<Badge size="sm" :theme="TYPE_THEME[row.entry_type] || 'gray'" :label="row.entry_type" />
								</td>
								<td class="px-3 py-2.5 text-center">
									<Badge size="sm" :theme="row.imported ? 'blue' : 'gray'" :label="row.imported ? __('Importé') : __('Saisie')" />
								</td>
								<td class="px-3 py-2.5 text-center">
									<Badge v-if="row.has_lettered" size="sm" theme="red" :label="__('Oui')" />
									<span v-else class="text-xs text-ink-gray-4">—</span>
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<!-- Pagination bar -->
				<div class="flex flex-wrap items-center justify-between gap-2 border-t border-surface-gray-2 px-4 py-3 text-xs text-ink-gray-6">
					<span>{{ total ? `${page_from}–${page_to} / ${total}` : __("0 résultat") }}</span>
					<div class="flex items-center gap-2">
						<select
							v-model.number="page_size"
							class="rounded border border-surface-gray-3 bg-surface-white px-2 py-1 text-xs text-ink-gray-8"
							@change="run_search(1)"
						>
							<option :value="20">20 / page</option>
							<option :value="50">50 / page</option>
							<option :value="100">100 / page</option>
						</select>
						<Button variant="subtle" size="sm" :disabled="page <= 1 || loading" :label="__('Précédent')" @click="run_search(page - 1)" />
						<Button variant="subtle" size="sm" :disabled="page_to >= total || loading" :label="__('Suivant')" @click="run_search(page + 1)" />
					</div>
				</div>
			</div>
		</div>

		<!-- Confirmation Dialog -->
		<Dialog v-model="confirm_dialog" :options="{ title: __('Confirmer la suppression') }">
			<template #body-content>
				<div class="space-y-3 text-sm text-ink-gray-8">
					<div>
						<div class="mb-1.5 font-semibold">{{ __("Écritures à supprimer :") }}</div>
						<ul class="list-disc space-y-0.5 pl-5 text-xs">
							<template v-for="(cnt, type) in confirm_info.counts || {}" :key="type">
								<li v-if="cnt">{{ type }} : <strong>{{ cnt }}</strong></li>
							</template>
						</ul>
						<div class="mt-2 text-xs">
							{{ __("Total") }} : <strong>{{ confirm_info.total || 0 }}</strong>
						</div>
					</div>

					<div
						v-if="confirm_info.lettered"
						class="rounded-md border border-surface-amber-3 bg-surface-amber-1 p-2.5 text-xs text-ink-amber-7"
					>
						{{ __("{0} écriture(s) lettrée(s)/pointée(s) seront ignorées", [confirm_info.lettered]) }}
						{{ is_system_manager ? __(", sauf si vous cochez Forcer.") : "." }}
					</div>

					<FormControl
						v-model="confirm_text"
						type="text"
						:label="__('Tapez SUPPRIMER pour confirmer *')"
						placeholder="SUPPRIMER"
					/>

					<label v-if="is_system_manager && confirm_info.lettered" class="flex cursor-pointer items-center gap-2 text-xs text-ink-red-7">
						<input v-model="force_delete" type="checkbox" />
						<span>{{ __("Forcer (supprimer même les écritures lettrées/pointées)") }}</span>
					</label>
				</div>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Annuler')" @click="confirm_dialog = false" />
				<Button variant="solid" theme="red" :loading="deleting" :label="__('Supprimer')" @click="execute_delete" />
			</template>
		</Dialog>
	</div>
</template>

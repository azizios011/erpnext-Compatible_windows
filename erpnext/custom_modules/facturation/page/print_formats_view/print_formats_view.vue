<script setup>
import { computed, onErrorCaptured, onMounted, ref } from "vue";
import { Badge, Button, FormControl } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__ || ((s) => s);

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const API = "erpnext.custom_modules.facturation.print_format_api";

const render_error = ref(null);
onErrorCaptured((error, _inst, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── View Mode: "list" | "editor" ────────────────────────────────────────────
const view_mode = ref("list");

// ── Metadata ────────────────────────────────────────────────────────────────
const sections = ref([
	{
		section: "Payable",
		doctype: "Payable Print Format",
		category_options: ["Facture Achat", "RS Achat", "Releve Achat"],
		single_layout: false,
		owner_fields: ["supplier"],
	},
	{
		section: "Receivable",
		doctype: "Receivable Print Format",
		category_options: ["Facture Vente", "RS Vente", "Releve Vente"],
		single_layout: true,
		owner_fields: ["client"],
	},
	{
		section: "Treasury",
		doctype: "Treasury Print Format",
		category_options: ["Releve Bancaire", "Remise de Cheque", "Versement Espece"],
		single_layout: false,
		owner_fields: ["bank", "beneficiary"],
	},
	{
		section: "Declaration",
		doctype: "Declaration Print Format",
		category_options: ["Mensuelle"],
		single_layout: true,
		owner_fields: ["month"],
	},
	{
		section: "Reports",
		doctype: "Reports Print Format",
		category_options: ["Ledger"],
		single_layout: false,
		owner_fields: ["ledger_type"],
	},
]);

// ── List state ──────────────────────────────────────────────────────────────
const loading_list = ref(false);
const rows = ref([]);
const search_query = ref("");
const filter_section = ref("");
const filter_mode = ref("");

// ── Editor state ────────────────────────────────────────────────────────────
const empty_form = () => ({
	name: "",
	doctype: "Payable Print Format",
	section: "Payable",
	category: "Facture Achat",
	template_title: "",
	layout_id: "default",
	editor_mode: "HTML/CSS",
	status: "Draft",
	is_default: 1,
	supplier: "",
	client: "",
	bank: "",
	beneficiary: "",
	month: "",
	ledger_type: "",
	logo: "",
	html_code: "",
	css_code: "",
	python_code: "",
	validation_status: "Not Validated",
	validation_log: "",
	extraction_schema: "",
	validated_hash: "",
	validated_on: "",
});

const form = ref(empty_form());
const saving = ref(false);
const validating = ref(false);
const previewing = ref(false);
const copying_prompt = ref(false);
const show_validation_log = ref(false);
const preview = ref(null); // { file_url, kind: "pdf" | "xlsx" }
const preview_error = ref("");
const preview_warnings = ref([]);

// ── Computed ────────────────────────────────────────────────────────────────
const current_section_cfg = computed(() =>
	sections.value.find((s) => s.section === form.value.section) || sections.value[0]
);

const category_options = computed(() => current_section_cfg.value?.category_options || []);

const html_line_count = computed(() => (form.value.html_code || "").split("\n").length);
const css_line_count = computed(() => (form.value.css_code || "").split("\n").length);
const py_line_count = computed(() => (form.value.python_code || "").split("\n").length);

const SECTION_THEME = {
	Payable: "blue",
	Receivable: "green",
	Treasury: "amber",
	Declaration: "purple",
	Reports: "indigo",
};

function validation_theme(val) {
	if (!val) return "gray";
	if (String(val).startsWith("Passed")) return "green";
	if (String(val).startsWith("Failed")) return "red";
	return "gray";
}

function status_theme(st) {
	return st === "Active" ? "green" : st === "Archived" ? "gray" : "amber";
}

function short_date(val) {
	if (!val) return "—";
	return String(val).slice(0, 16);
}

// ── List Actions ────────────────────────────────────────────────────────────
function load_metadata() {
	frappe
		.xcall(`${API}.get_print_format_metadata`)
		.then((res) => {
			if (res?.sections?.length) sections.value = res.sections;
		})
		.catch(() => {});
}

function load_list() {
	loading_list.value = true;
	frappe
		.xcall(`${API}.list_print_formats`, {
			section: filter_section.value || "",
			editor_mode: filter_mode.value || "",
			search: search_query.value || "",
		})
		.then((res) => {
			rows.value = res?.rows || [];
		})
		.finally(() => {
			loading_list.value = false;
		});
}

function open_new() {
	const cfg = sections.value[0];
	form.value = {
		...empty_form(),
		section: cfg.section,
		doctype: cfg.doctype,
		category: cfg.category_options[0] || "",
		layout_id: "default",
		editor_mode: "HTML/CSS",
		html_code: `<div class="doc">\n  <h1>{{ header.title or "Document" }}</h1>\n  <p>{{ header.subtitle or "" }}</p>\n</div>\n`,
		css_code: `body { font-family: Arial, sans-serif; font-size: 12px; color: #1f2937; }\n.doc h1 { font-size: 18px; margin-bottom: 6px; }\n`,
		python_code: `# Print Designer (tunisian_univer_engine) XLSX template\n# Implement build(data, out_path) using openpyxl\n`,
	};
	preview.value = null;
	preview_error.value = "";
	show_validation_log.value = false;
	view_mode.value = "editor";
}

function open_existing(row) {
	preview.value = null;
	preview_error.value = "";
	show_validation_log.value = false;
	frappe
		.xcall(`${API}.get_print_format`, {
			doctype: row.doctype,
			name: row.name,
		})
		.then((doc) => {
			if (!doc) return;
			form.value = { ...empty_form(), ...doc };
			view_mode.value = "editor";
		});
}

function delete_row(row) {
	frappe.confirm(
		__("Supprimer le format « {0} » ?", [row.template_title || row.name]),
		() => {
			frappe
				.xcall(`${API}.delete_print_format`, {
					doctype: row.doctype,
					name: row.name,
				})
				.then(() => {
					frappe.show_alert({ message: __("Format supprimé."), indicator: "green" });
					load_list();
				});
		}
	);
}

function back_to_list() {
	view_mode.value = "list";
	load_list();
}

// ── Editor Actions ──────────────────────────────────────────────────────────
function on_section_change(new_section) {
	const cfg = sections.value.find((s) => s.section === new_section);
	if (!cfg) return;
	form.value.section = cfg.section;
	form.value.doctype = cfg.doctype;
	if (!cfg.category_options.includes(form.value.category)) {
		form.value.category = cfg.category_options[0] || "";
	}
	if (cfg.single_layout) {
		form.value.layout_id = "default";
	}
}

function handle_tab(event, field) {
	const el = event.target;
	const start = el.selectionStart;
	const end = el.selectionEnd;
	const val = form.value[field] || "";
	form.value[field] = val.slice(0, start) + "  " + val.slice(end);
	requestAnimationFrame(() => {
		el.selectionStart = el.selectionEnd = start + 2;
	});
}

function save_format() {
	saving.value = true;
	frappe
		.xcall(`${API}.save_print_format`, {
			payload: JSON.stringify(form.value),
		})
		.then((saved) => {
			if (saved) {
				form.value = { ...empty_form(), ...saved };
				frappe.show_alert({ message: __("Format enregistré : {0}", [saved.name]), indicator: "green" });
			}
		})
		.finally(() => {
			saving.value = false;
		});
}

function copy_prompt() {
	const category = form.value.category || "";
	if (!category) return;
	copying_prompt.value = true;
	frappe
		.xcall("frappe.custom_modules.axeane_settings.api.get_template_prompt", {
			document_type: category,
			mode: form.value.editor_mode || "HTML/CSS",
		})
		.then(async (res) => {
			const text = res?.content || "";
			if (!text) {
				frappe.show_alert({ message: __("Aucun prompt trouvé pour {0}.", [category]), indicator: "orange" });
				return;
			}
			try {
				await navigator.clipboard.writeText(text);
			} catch {
				const ta = document.createElement("textarea");
				ta.value = text;
				document.body.appendChild(ta);
				ta.select();
				document.execCommand("copy");
				ta.remove();
			}
			frappe.show_alert({
				message: __("Prompt {0} ({1}) copié !", [category, form.value.editor_mode || "HTML/CSS"]),
				indicator: "green",
			});
		})
		.finally(() => {
			copying_prompt.value = false;
		});
}

function validate_format() {
	validating.value = true;
	show_validation_log.value = true;
	frappe
		.xcall(`${API}.validate_print_format`, {
			template: form.value.name || "",
			template_doctype: form.value.doctype || "",
			category: form.value.category || "",
			editor_mode: form.value.editor_mode || "HTML/CSS",
			html_code: form.value.html_code || "",
			css_code: form.value.css_code || "",
			python_code: form.value.python_code || "",
			logo: form.value.logo || "",
		})
		.then((res) => {
			if (!res) return;
			form.value.validation_status = res.status;
			form.value.validation_log = res.log;
			form.value.extraction_schema = res.schema;
			form.value.validated_hash = res.validated_hash;
			form.value.validated_on = res.validated_on;
			frappe.show_alert({
				message: __("Validation : {0}", [res.status]),
				indicator: String(res.status || "").startsWith("Passed") ? "green" : "red",
			});
		})
		.finally(() => {
			validating.value = false;
		});
}

function extract_frappe_error(err, fallback) {
	if (!err) return fallback;
	try {
		if (err._server_messages) {
			const arr = JSON.parse(err._server_messages);
			const msgs = arr.map((item) => {
				try { return JSON.parse(item).message || item; } catch { return item; }
			}).filter(Boolean);
			if (msgs.length) return msgs.join("\n");
		}
	} catch {}
	if (err.exception) return String(err.exception);
	if (err.message) return String(err.message);
	return fallback;
}

function run_preview() {
	previewing.value = true;
	preview_error.value = "";
	preview_warnings.value = [];
	frappe
		.xcall(`${API}.preview_print_format`, {
			template: form.value.name || "",
			template_doctype: form.value.doctype || "",
			category: form.value.category || "",
			editor_mode: form.value.editor_mode || "HTML/CSS",
			html_code: form.value.html_code || "",
			css_code: form.value.css_code || "",
			python_code: form.value.python_code || "",
			logo: form.value.logo || "",
		})
		.then((res) => {
			if (res?.file_url) {
				preview.value = { file_url: res.file_url, kind: res.kind || "pdf" };
				preview_warnings.value = res.warnings || [];
			}
		})
		.catch((err) => {
			preview_error.value = extract_frappe_error(err, __("Échec de la génération de l'aperçu."));
		})
		.finally(() => {
			previewing.value = false;
		});
}

onMounted(() => {
	emit("title", __("Print Formats"));
	load_metadata();
	load_list();
});
</script>

<template>
	<div class="flex h-full flex-col overflow-hidden bg-surface-gray-1/60">
		<div v-if="render_error" class="m-5 rounded-lg border border-surface-red-3 bg-surface-red-1 p-4 text-sm text-ink-red-7">
			{{ render_error }}
		</div>

		<!-- ══════════════════ LIST VIEW ══════════════════ -->
		<div v-else-if="view_mode === 'list'" class="flex-1 overflow-y-auto p-5 md:p-6">
			<div class="mx-auto max-w-7xl space-y-4">
				<!-- Header -->
				<div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-surface-gray-2 bg-surface-white px-5 py-4 shadow-xs">
					<div>
						<div class="flex items-center gap-2">
							<h1 class="text-lg font-semibold text-ink-gray-9">{{ __("Print Formats") }}</h1>
							<Badge theme="gray" size="sm" :label="String(rows.length)" />
						</div>
						<p class="text-xs text-ink-gray-5">
							{{ __("Tous les modèles d'impression Facturation (Payable, Receivable, Treasury, Declaration) — éditeur HTML/CSS (Jinja PDF) & Python (XLSX Print Designer).") }}
						</p>
					</div>
					<div class="flex items-center gap-2">
						<Button variant="outline" icon-left="refresh-cw" :loading="loading_list" :label="__('Actualiser')" @click="load_list" />
						<Button variant="solid" icon-left="plus" :label="__('Nouveau format')" @click="open_new" />
					</div>
				</div>

				<!-- Filters -->
				<div class="flex flex-wrap items-center gap-2 rounded-lg border border-surface-gray-2 bg-surface-white p-3 shadow-xs">
					<div class="w-full sm:w-72">
						<FormControl
							v-model="search_query"
							type="text"
							:placeholder="__('Rechercher par titre, type, catégorie...')"
							@keyup.enter="load_list"
							@update:model-value="load_list"
						/>
					</div>

					<div class="flex flex-wrap items-center gap-1">
						<button
							v-for="sec in ['', 'Payable', 'Receivable', 'Treasury', 'Declaration']"
							:key="sec || 'all'"
							type="button"
							class="rounded-md px-2.5 py-1 text-xs font-medium transition"
							:class="filter_section === sec ? 'bg-surface-gray-9 text-white' : 'bg-surface-gray-1 text-ink-gray-7 hover:bg-surface-gray-2'"
							@click="filter_section = sec; load_list()"
						>
							{{ sec || __("Tous") }}
						</button>
					</div>

					<div class="ml-auto flex items-center gap-1">
						<button
							v-for="m in ['', 'HTML/CSS', 'Python']"
							:key="m || 'all-m'"
							type="button"
							class="rounded-md px-2.5 py-1 text-xs font-medium transition"
							:class="filter_mode === m ? 'bg-surface-blue-2 text-ink-blue-7 border border-surface-blue-4' : 'bg-surface-gray-1 text-ink-gray-6 hover:bg-surface-gray-2'"
							@click="filter_mode = m; load_list()"
						>
							{{ m || __("Tous modes") }}
						</button>
					</div>
				</div>

				<!-- Table -->
				<div class="overflow-hidden rounded-lg border border-surface-gray-2 bg-surface-white shadow-xs">
					<div v-if="loading_list" class="p-10 text-center text-xs text-ink-gray-5">
						{{ __("Chargement des formats...") }}
					</div>
					<div v-else-if="!rows.length" class="p-12 text-center">
						<p class="text-sm font-medium text-ink-gray-7">{{ __("Aucun format d'impression trouvé") }}</p>
						<p class="mt-1 text-xs text-ink-gray-5">{{ __("Créez un premier modèle HTML/CSS (Jinja PDF) ou Python (XLSX Print Designer).") }}</p>
						<Button class="mt-4" variant="solid" size="sm" icon-left="plus" :label="__('Créer un format')" @click="open_new" />
					</div>
					<div v-else class="overflow-x-auto">
						<table class="w-full text-left text-xs">
							<thead>
								<tr class="border-b border-surface-gray-2 bg-surface-gray-1/70 text-[11px] uppercase tracking-wide text-ink-gray-5">
									<th class="px-4 py-2.5 font-medium">{{ __("Titre") }}</th>
									<th class="px-4 py-2.5 font-medium">{{ __("Type") }}</th>
									<th class="px-4 py-2.5 font-medium">{{ __("Catégorie") }}</th>
									<th class="px-4 py-2.5 font-medium">{{ __("Mode") }}</th>
									<th class="px-4 py-2.5 font-medium">{{ __("Propriétaire") }}</th>
									<th class="px-4 py-2.5 font-medium">{{ __("Statut") }}</th>
									<th class="px-4 py-2.5 font-medium">{{ __("Validation") }}</th>
									<th class="px-4 py-2.5 font-medium">{{ __("Modifié") }}</th>
									<th class="px-4 py-2.5 text-right font-medium">{{ __("Actions") }}</th>
								</tr>
							</thead>
							<tbody class="divide-y divide-surface-gray-2/70">
								<tr
									v-for="row in rows"
									:key="`${row.doctype}:${row.name}`"
									class="cursor-pointer transition hover:bg-surface-gray-1/50"
									@click="open_existing(row)"
								>
									<td class="px-4 py-3">
										<div class="font-semibold text-ink-gray-9">{{ row.template_title }}</div>
										<div class="font-mono text-[11px] text-ink-gray-5">{{ row.name }}</div>
									</td>
									<td class="px-4 py-3">
										<Badge size="sm" :theme="SECTION_THEME[row.section] || 'gray'" :label="row.section" />
									</td>
									<td class="px-4 py-3 text-ink-gray-8">{{ row.category }}</td>
									<td class="px-4 py-3">
										<Badge
											size="sm"
											:theme="row.editor_mode === 'Python' ? 'purple' : 'blue'"
											:label="row.editor_mode === 'Python' ? 'Python · XLSX' : 'HTML/CSS · PDF'"
										/>
									</td>
									<td class="px-4 py-3 text-ink-gray-6">{{ row.owner_label || "—" }}</td>
									<td class="px-4 py-3">
										<Badge size="sm" :theme="status_theme(row.status)" :label="row.status" />
									</td>
									<td class="px-4 py-3">
										<Badge size="sm" :theme="validation_theme(row.validation_status)" :label="row.validation_status" />
									</td>
									<td class="px-4 py-3 font-mono text-[11px] text-ink-gray-5">{{ short_date(row.modified) }}</td>
									<td class="px-4 py-3 text-right" @click.stop>
										<div class="inline-flex items-center gap-1.5">
											<Button variant="outline" size="sm" :label="__('Ouvrir')" @click="open_existing(row)" />
											<Button variant="ghost" size="sm" icon="trash-2" @click="delete_row(row)" />
										</div>
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
			</div>
		</div>

		<!-- ══════════════════ SPLIT-SCREEN STUDIO EDITOR ══════════════════ -->
		<div v-else class="flex min-h-0 flex-1 flex-col">
			<!-- Studio Toolbar -->
			<div class="flex flex-wrap items-center justify-between gap-2 border-b border-surface-gray-2 bg-surface-white px-4 py-2.5">
				<div class="flex flex-wrap items-center gap-2">
					<Button variant="outline" size="sm" icon-left="arrow-left" :label="__('Liste')" @click="back_to_list" />
					<div class="h-4 w-px bg-surface-gray-2" />
					<span class="text-sm font-semibold text-ink-gray-9">
						{{ form.template_title || form.name || __("Nouveau format") }}
					</span>
					<Badge size="sm" :theme="SECTION_THEME[form.section] || 'gray'" :label="form.section" />
					<Badge size="sm" :theme="validation_theme(form.validation_status)" :label="form.validation_status" />
				</div>

				<div class="flex flex-wrap items-center gap-2">
					<!-- Editor Mode Switcher -->
					<div class="inline-flex rounded-md border border-surface-gray-2 bg-surface-gray-1 p-0.5">
						<button
							type="button"
							class="rounded px-2.5 py-1 text-xs font-medium transition"
							:class="form.editor_mode === 'HTML/CSS' ? 'bg-surface-white text-ink-blue-7 shadow-xs' : 'text-ink-gray-6 hover:text-ink-gray-9'"
							@click="form.editor_mode = 'HTML/CSS'"
						>
							HTML / CSS
						</button>
						<button
							type="button"
							class="rounded px-2.5 py-1 text-xs font-medium transition"
							:class="form.editor_mode === 'Python' ? 'bg-surface-white text-ink-purple-7 shadow-xs' : 'text-ink-gray-6 hover:text-ink-gray-9'"
							@click="form.editor_mode = 'Python'"
						>
							Python (XLSX)
						</button>
					</div>

					<Button variant="outline" size="sm" icon-left="copy" :loading="copying_prompt" :label="__('Copier prompt')" @click="copy_prompt" />
					<Button variant="outline" size="sm" icon-left="check-circle" :loading="validating" :label="__('Valider')" @click="validate_format" />
					<Button variant="outline" size="sm" icon-left="eye" :loading="previewing" :label="__('Aperçu')" @click="run_preview" />
					<Button variant="solid" size="sm" icon-left="save" :loading="saving" :label="__('Enregistrer')" @click="save_format" />
				</div>
			</div>

			<!-- Compact Metadata Strip -->
			<div class="grid grid-cols-2 gap-2 border-b border-surface-gray-2 bg-surface-white px-4 py-2 md:grid-cols-6">
				<FormControl
					:model-value="form.section"
					type="select"
					:label="__('Type / Section')"
					:options="sections.map((s) => ({ label: s.section, value: s.section }))"
					:disabled="Boolean(form.name)"
					@update:model-value="on_section_change"
				/>
				<FormControl
					v-model="form.category"
					type="select"
					:label="__('Catégorie')"
					:options="category_options.map((c) => ({ label: c, value: c }))"
				/>
				<FormControl
					v-model="form.template_title"
					type="text"
					:label="__('Titre')"
					:placeholder="__('Ex: Facture Standard')"
				/>
				<FormControl
					v-model="form.layout_id"
					type="text"
					:label="__('Layout ID')"
					:disabled="Boolean(current_section_cfg?.single_layout)"
				/>
				<FormControl
					v-model="form.status"
					type="select"
					:label="__('Statut')"
					:options="[
						{ label: 'Draft', value: 'Draft' },
						{ label: 'Active', value: 'Active' },
					]"
				/>
				<FormControl
					v-if="form.section === 'Reports' && !form.is_default"
					v-model="form.ledger_type"
					type="select"
					:label="__('Type Grand Livre')"
					:options="[
						{ label: __('Tous'), value: '' },
						{ label: 'General', value: 'General' },
						{ label: 'Auxiliaire Tous', value: 'Auxiliaire Tous' },
						{ label: 'Auxiliaire Client', value: 'Auxiliaire Client' },
						{ label: 'Auxiliaire Fournisseur', value: 'Auxiliaire Fournisseur' },
					]"
				/>
				<div class="flex items-end pb-1.5">
					<label class="flex cursor-pointer items-center gap-2 text-xs font-medium text-ink-gray-8">
						<input v-model="form.is_default" type="checkbox" :true-value="1" :false-value="0" />
						<span>{{ __("Par défaut") }}</span>
					</label>
				</div>
			</div>

			<!-- Two-Column Split Studio: Code Editor | Live Preview -->
			<div class="grid min-h-0 flex-1 grid-cols-1 divide-y divide-surface-gray-2 lg:grid-cols-2 lg:divide-x lg:divide-y-0">
				<!-- LEFT: Code Editor Pane(s) -->
				<div class="flex min-h-0 flex-col bg-surface-white">
					<!-- HTML/CSS: TWO stacked editor parts -->
					<template v-if="form.editor_mode === 'HTML/CSS'">
						<div class="flex min-h-0 flex-1 flex-col border-b border-surface-gray-2">
							<div class="flex items-center justify-between bg-surface-gray-1 px-3 py-1.5 text-[11px]">
								<span class="font-semibold uppercase tracking-wide text-ink-blue-7">HTML / Jinja</span>
								<span class="font-mono text-ink-gray-5">{{ html_line_count }} lignes</span>
							</div>
							<textarea
								v-model="form.html_code"
								spellcheck="false"
								class="min-h-0 flex-1 resize-none bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-100 outline-none"
								placeholder="<!-- Template Jinja HTML -->"
								@keydown.tab.prevent="handle_tab($event, 'html_code')"
							/>
						</div>
						<div class="flex min-h-0 flex-1 flex-col">
							<div class="flex items-center justify-between bg-surface-gray-1 px-3 py-1.5 text-[11px]">
								<span class="font-semibold uppercase tracking-wide text-ink-blue-7">CSS</span>
								<span class="font-mono text-ink-gray-5">{{ css_line_count }} lignes</span>
							</div>
							<textarea
								v-model="form.css_code"
								spellcheck="false"
								class="min-h-0 flex-1 resize-none bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-100 outline-none"
								placeholder="/* Styles CSS pour le rendu PDF */"
								@keydown.tab.prevent="handle_tab($event, 'css_code')"
							/>
						</div>
					</template>

					<!-- Python: ONE full-height editor part -->
					<template v-else>
						<div class="flex min-h-0 flex-1 flex-col">
							<div class="flex items-center justify-between bg-surface-gray-1 px-3 py-1.5 text-[11px]">
								<span class="font-semibold uppercase tracking-wide text-ink-purple-7">Python · Print Designer XLSX</span>
								<span class="font-mono text-ink-gray-5">{{ py_line_count }} lignes</span>
							</div>
							<textarea
								v-model="form.python_code"
								spellcheck="false"
								class="min-h-0 flex-1 resize-none bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-100 outline-none"
								placeholder="# Script Python (tunisian_univer_engine)"
								@keydown.tab.prevent="handle_tab($event, 'python_code')"
							/>
						</div>
					</template>

					<!-- Collapsible Validation Output -->
					<div v-if="show_validation_log || form.validation_log" class="border-t border-surface-gray-2 bg-surface-gray-1/60">
						<button
							type="button"
							class="flex w-full items-center justify-between px-3 py-1.5 text-left text-[11px] font-semibold text-ink-gray-7"
							@click="show_validation_log = !show_validation_log"
						>
							<span>{{ __("Journal de validation") }} · {{ form.validation_status }}</span>
							<span>{{ show_validation_log ? "▾" : "▸" }}</span>
						</button>
						<pre
							v-if="show_validation_log"
							class="max-h-36 overflow-auto border-t border-surface-gray-2 bg-surface-white px-3 py-2 font-mono text-[11px] text-ink-gray-8 whitespace-pre-wrap"
						>{{ form.validation_log || __("Aucune sortie.") }}</pre>
					</div>
				</div>

				<!-- RIGHT: Live Preview Pane -->
				<div class="flex min-h-0 flex-col bg-surface-gray-1/40">
					<div class="flex items-center justify-between border-b border-surface-gray-2 bg-surface-gray-1 px-3 py-1.5 text-[11px]">
						<span class="font-semibold uppercase tracking-wide text-ink-gray-7">
							{{ form.editor_mode === 'Python' ? __('Aperçu XLSX (Print Designer)') : __('Aperçu PDF (Jinja)') }}
						</span>
						<a
							v-if="preview?.file_url"
							:href="preview.file_url"
							target="_blank"
							class="font-medium text-ink-blue-7 hover:underline"
						>
							{{ __("Ouvrir dans un onglet") }}
						</a>
					</div>

					<div v-if="preview_error" class="m-4 rounded-md border border-surface-red-3 bg-surface-red-1 p-3 text-xs text-ink-red-7 whitespace-pre-wrap">
						{{ preview_error }}
					</div>
					<div
						v-if="preview_warnings.length && !preview_error"
						class="border-b border-surface-amber-3 bg-surface-amber-1 px-3 py-1.5 text-[11px] text-ink-amber-7"
					>
						<strong>{{ __("Aperçu avec données fictives") }} :</strong> {{ preview_warnings[0] }}
						<span v-if="preview_warnings.length > 1"> (+{{ preview_warnings.length - 1 }})</span>
					</div>

					<div v-else-if="previewing" class="flex flex-1 items-center justify-center p-8 text-xs text-ink-gray-5">
						{{ __("Génération de l'aperçu via le moteur Print Designer...") }}
					</div>

					<iframe
						v-else-if="preview?.file_url && preview.kind === 'pdf'"
						:src="preview.file_url"
						class="min-h-0 flex-1 w-full bg-surface-white"
						title="Print Format Preview"
					/>

					<div v-else-if="preview?.file_url && preview.kind === 'xlsx'" class="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
						<div class="rounded-lg border border-surface-gray-2 bg-surface-white p-6 shadow-xs">
							<div class="text-sm font-semibold text-ink-gray-9">{{ __("Fichier XLSX généré") }}</div>
							<p class="mt-1 text-xs text-ink-gray-5">
								{{ __("LibreOffice n'est pas disponible pour la conversion PDF ; téléchargez directement l'Excel généré.") }}
							</p>
							<a :href="preview.file_url" download class="mt-4 inline-block">
								<Button variant="solid" size="sm" icon-left="download" :label="__('Télécharger XLSX')" />
							</a>
						</div>
					</div>

					<div v-else class="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
						<div class="max-w-xs space-y-2">
							<div class="text-sm font-medium text-ink-gray-7">{{ __("Aucun aperçu généré") }}</div>
							<p class="text-xs text-ink-gray-5">
								{{
									form.editor_mode === "Python"
										? __("Exécute le script Python avec le moteur XLSX de Print Designer (tunisian_univer_engine).")
										: __("Compile le HTML/CSS Jinja en PDF via la logique PDF de Print Designer.")
								}}
							</p>
							<Button variant="outline" size="sm" icon-left="eye" :label="__('Générer l\'aperçu')" @click="run_preview" />
						</div>
					</div>
				</div>
			</div>
		</div>
	</div>
</template>

<!-- Envoi Multiple des documents — upload several files and create one
     Facturation document per file, grouped by the chosen month and the
     accounting context's Exercice year (no Année dropdown).

     Frappe UI island page following the exact design rhythm and Espresso dark
     mode tokens of the Entries / Facturation studio islands. Preserves all
     backend calls 1:1 (get_upload_targets, upload_file, send_documents,
     preview_mensuelle_workbook, import_mensuelle_workbook). -->
<script setup>
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref, watch } from "vue";
import { useHost } from "@framework/ui/island";
import { Badge, Button, FormControl, Progress } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;
const host = useHost();
const is_dark = computed(
	() => host?.theme === "dark" || document.documentElement.getAttribute("data-theme") === "dark"
);

const ALLOWED = ["pdf", "jpg", "jpeg", "png", "tif", "tiff", "xlsx"];
const MONTHS = [
	"Janvier",
	"Février",
	"Mars",
	"Avril",
	"Mai",
	"Juin",
	"Juillet",
	"Août",
	"Septembre",
	"Octobre",
	"Novembre",
	"Décembre",
];

// ── Render error guard ───────────────────────────────────────────────────────
const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── Accounting context (fiscal year chooser drives the year automatically) ───
function get_context() {
	return window.axeane?.context?.get?.() || frappe.boot?.axeane_context || {};
}
const ctx_ref = ref(get_context());
const context_headline = computed(() => {
	const ctx = ctx_ref.value || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
});
const exercice_debut = computed(() =>
	ctx_ref.value?.date_debut ? frappe.datetime.str_to_obj(ctx_ref.value.date_debut) : null
);
const exercice_fin = computed(() =>
	ctx_ref.value?.date_fin ? frappe.datetime.str_to_obj(ctx_ref.value.date_fin) : null
);
const year = computed(() => {
	if (ctx_ref.value?.annee) return parseInt(ctx_ref.value.annee, 10);
	if (exercice_debut.value) return exercice_debut.value.getFullYear();
	return new Date().getFullYear();
});

const month = ref(null);
const doctype = ref(null);
const type_groups = ref([]);
const types_error = ref(false);
const types_loading = ref(false);

const items = ref([]);
const summary = ref("");
const open_list_doctype = ref("");
const sending = ref(false);
const dragging = ref(false);
const file_input = ref(null);

// Mensuelle workbooks: preview before confirming import
const is_mensuelle = computed(() => doctype.value === "Mensuelle");
const previews = ref({}); // file_url -> {sheets: [...], recap_months: [...]}
const overwrite = ref(false);
const importing = ref(false);
const preview_count = computed(() => Object.keys(previews.value).length);
const can_import = computed(
	() => preview_count.value > 0 && !importing.value && !items.value.some((item) => item.status === "error")
);

const month_options = computed(() => {
	const y = year.value;
	let first = 1;
	let last = 12;
	if (exercice_debut.value) {
		if (exercice_debut.value.getFullYear() > y) {
			first = 13;
		} else if (exercice_debut.value.getFullYear() === y) {
			first = exercice_debut.value.getMonth() + 1;
		}
		if (exercice_fin.value) {
			if (exercice_fin.value.getFullYear() === y) {
				last = Math.min(last, exercice_fin.value.getMonth() + 1);
			} else if (exercice_fin.value.getFullYear() < y) {
				last = 0;
			}
		}
	}
	const options = [];
	for (let m = first; m <= last; m++) {
		options.push({ label: `${String(m).padStart(2, "0")} — ${MONTHS[m - 1]}`, value: m });
	}
	return options;
});

// Keep month valid when context year changes
watch(year, () => {
	const value = parseInt(month.value, 10) || 0;
	if (value && !month_options.value.some((o) => o.value === value)) {
		month.value = null;
	}
});

const type_options = computed(() => {
	const options = [];
	type_groups.value.forEach((group) => {
		(group.doctypes || []).forEach((dt) => options.push({ label: dt, value: dt }));
	});
	return options;
});

const period_label = computed(() => {
	if (is_mensuelle.value) return __("Multi-mois");
	if (!month.value) return `— / ${year.value}`;
	return `${String(month.value).padStart(2, "0")}/${year.value}`;
});

// ── KPI counters (real queue states only — no "Découpé" status) ──────────────
const kpi_pending = computed(() => items.value.filter((i) => i.status === "idle").length);
const kpi_running = computed(() => items.value.filter((i) => i.status === "uploading").length);
const kpi_done = computed(() => items.value.filter((i) => i.status === "sent" || i.status === "uploaded").length);
const kpi_error = computed(() => items.value.filter((i) => i.status === "error").length);

const pending_items = computed(() => items.value.filter((item) => !item.done && !item.error));
const can_send = computed(
	() => Boolean(doctype.value && pending_items.value.length && (is_mensuelle.value || (month.value && year.value)))
);
const can_cancel = computed(() => items.value.length > 0 || kpi_running.value > 0);
const send_btn_label = computed(() => {
	if (is_mensuelle.value) return pending_items.value.length ? `${__("Analyser")} (${pending_items.value.length})` : __("Analyser");
	return pending_items.value.length ? `${__("Envoyer")} (${pending_items.value.length})` : __("Envoyer le lot");
});

function status_meta(item) {
	if (item.status === "error") return { cls: "em-pill-err", label: __("Erreur") };
	if (item.status === "sent") return { cls: "em-pill-ok", label: __("Envoyé") };
	if (item.status === "uploaded") return { cls: "em-pill-blue", label: __("Prêt") };
	if (item.status === "uploading") return { cls: "em-pill-blue", label: __("Envoi..."), spin: true };
	return { cls: "em-pill-neutral", label: __("En attente") };
}

function file_ext(name) {
	return String(name || "").split(".").pop().toLowerCase();
}
function file_kind(name) {
	const ext = file_ext(name);
	if (ext === "xlsx") return "xlsx";
	if (ext === "pdf") return "pdf";
	return "img";
}
function allowed(file) {
	return ALLOWED.includes(file_ext(file.name));
}
function fmt_size(bytes) {
	if (bytes > 1048576) return (bytes / 1048576).toFixed(2) + " Mo";
	return Math.max(1, Math.round(bytes / 1024)) + " Ko";
}

// ── File queue management ────────────────────────────────────────────────────
let item_seq = 0;

function add_files(files) {
	[...(files || [])].forEach((file) => {
		if (!allowed(file)) {
			frappe.msgprint({
				title: file.name,
				message: __("Type de fichier non supporté (pdf, jpg, jpeg, png, tif, tiff, xlsx)."),
				indicator: "red",
			});
			return;
		}
		items.value.push({
			id: ++item_seq,
			file,
			name: file.name,
			size: file.size,
			progress: 0,
			status: "idle", // idle | uploading | uploaded | sent | error
			error: "",
			file_url: "",
			docname: "",
			done: false,
			controller: null,
		});
	});
}

function remove_item(item) {
	if (item.status === "uploading" || sending.value) return;
	const index = items.value.indexOf(item);
	if (index !== -1) items.value.splice(index, 1);
}

function pick_files() {
	file_input.value?.click();
}
function on_pick(e) {
	add_files(e.target.files);
	e.target.value = "";
}
function on_drop(e) {
	dragging.value = false;
	add_files(e.dataTransfer?.files || []);
}

// ── Upload & send (unchanged backend calls) ──────────────────────────────────
function upload_one(item) {
	return new Promise((resolve) => {
		const xhr = new XMLHttpRequest();
		item.controller = { abort: () => xhr.abort() };
		const form = new FormData();
		form.append("file", item.file);
		form.append("is_private", "1");
		xhr.open("POST", "/api/method/upload_file");
		xhr.setRequestHeader("X-Frappe-CSRF-Token", frappe.csrf_token);
		xhr.upload.onprogress = (e) => {
			if (e.lengthComputable) {
				item.progress = Math.round((e.loaded / e.total) * 100);
			}
		};
		xhr.onload = () => {
			try {
				const body = JSON.parse(xhr.responseText);
				const message = body.message || {};
				if (xhr.status === 200 && message.file_url) {
					item.file_url = message.file_url;
					item.docname = message.name;
					item.status = "uploaded";
					item.progress = 100;
				} else {
					item.error = body._server_messages
						? JSON.parse(body._server_messages)
								.map((m) => (JSON.parse(m) || {}).message || "")
								.join(" ")
						: __("Échec de l'upload") + " (" + xhr.status + ")";
					item.status = "error";
				}
			} catch {
				item.error = __("Échec de l'upload") + " (" + xhr.status + ")";
				item.status = "error";
			}
			resolve();
		};
		xhr.onerror = () => {
			item.error = __("Échec de l'upload");
			item.status = "error";
			resolve();
		};
		xhr.send(form);
	});
}

function chunks(list, size) {
	const batches = [];
	for (let i = 0; i < list.length; i += size) {
		batches.push(list.slice(i, i + size));
	}
	return batches;
}

async function open_ocr_helper() {
	if (!window.erpnext?.facturation?.open_ai_ocr_panel) {
		frappe.msgprint(__("Module OCR Helper indisponible. Rechargez la page."));
		return;
	}
	if (!items.value.length) {
		frappe.msgprint(__("Importez d'abord des documents."));
		return;
	}
	const target_doctype = doctype.value;
	window.erpnext.facturation.open_ai_ocr_panel({
		mode: "ocr_only",
		doctype: target_doctype,
		getFiles: async () => {
			const pending = items.value.filter((item) => !item.done && !item.error && !item.file_url);
			for (const item of pending) {
				item.status = "uploading";
				await upload_one(item);
			}
			return items.value
				.filter((item) => item.file_url && !item.done)
				.map((item) => ({ uid: item.uid || item.name, file_url: item.file_url, file_name: item.name || item.file?.name || "" }));
		},
		onApplyAssignments: (assignments) => {
			let changed = 0;
			const chosen_types = new Set();
			assignments.forEach((a) => {
				const item = items.value.find(
					(q) => (a.file_url && q.file_url === a.file_url) || (a.file_name && q.name === a.file_name)
				);
				if (!item) return;
				const next_dt = a.target_doctype || target_doctype;
				chosen_types.add(next_dt);
				if ((item.target_doctype || target_doctype) !== next_dt) {
					changed += 1;
				}
				item.target_doctype = next_dt;
			});
			if (chosen_types.size === 1) {
				doctype.value = [...chosen_types][0];
			}
			summary.value = changed
				? __("{0} type(s) corrigé(s) — cliquez sur Envoyer pour créer les documents.", [changed])
				: __("Types vérifiés — cliquez sur Envoyer pour créer les documents.");
			frappe.show_alert({ message: summary.value, indicator: changed ? "blue" : "green" });
		},
	});
}

async function send() {
	if (!can_send.value || sending.value) return;
	const target_doctype = doctype.value;
	if (target_doctype === "Mensuelle") {
		return mensuelle_flow();
	}
	const target_month = parseInt(month.value, 10);
	const target_year = parseInt(year.value, 10);
	sending.value = true;

	const pending = items.value.filter((item) => !item.done && !item.error && !item.file_url);
	for (const item of pending) {
		item.status = "uploading";
		await upload_one(item);
	}

	const ready = items.value.filter((item) => item.file_url && !item.done);
	const by_doctype = {};
	ready.forEach((item) => {
		const dt = item.target_doctype || target_doctype;
		by_doctype[dt] = by_doctype[dt] || [];
		by_doctype[dt].push(item);
	});
	const sent_doctypes = Object.keys(by_doctype);
	for (const [dt, group_items] of Object.entries(by_doctype)) {
		for (const batch of chunks(group_items, 50)) {
			try {
				const result = await frappe.xcall(
					"erpnext.custom_modules.facturation.api.send_documents",
					{
						doctype: dt,
						month: target_month,
						year: target_year,
						files: JSON.stringify(batch.map((item) => item.file_url)),
					}
				);
				(result?.results || []).forEach((row) => {
					const item = items.value.find((q) => q.file_url === row.file_url);
					if (!item) return;
					if (row.ok) {
						item.done = true;
						item.status = "sent";
						item.docname = row.name;
					} else {
						item.error = row.error || __("Échec de création");
						item.file_url = "";
						item.status = "error";
					}
				});
			} catch (error) {
				batch.forEach((item) => {
					item.error = error?.message || __("Échec de création");
					item.status = "error";
				});
			}
		}
	}
	const final_open_dt = sent_doctypes.length === 1 ? sent_doctypes[0] : target_doctype;

	const ok_count = items.value.filter((item) => item.status === "sent").length;
	summary.value = __("{0} document(s) envoyé(s)", [ok_count]);
	const failures = items.value.filter((item) => item.error);
	if (!failures.length && ok_count && sent_doctypes.length === 1) {
		setTimeout(() => open_list(final_open_dt), 1000);
	} else if (ok_count) {
		open_list_doctype.value = final_open_dt;
	}
	sending.value = false;
}

// ── Mensuelle workbook flow ──────────────────────────────────────────────────
async function mensuelle_flow() {
	sending.value = true;
	try {
		const pending = items.value.filter((item) => !item.done && !item.error && !item.file_url);
		for (const item of pending) {
			item.status = "uploading";
			await upload_one(item);
		}
		const ready = items.value.filter((item) => item.file_url && !item.done);
		for (const item of ready) {
			item.status = "uploading";
			try {
				const preview = await frappe.xcall(
					"erpnext.custom_modules.facturation.api.preview_mensuelle_workbook",
					{ file_url: item.file_url }
				);
				previews.value = { ...previews.value, [item.file_url]: preview || { sheets: [] } };
				item.status = "uploaded";
			} catch (error) {
				item.error = error?.message || __("Analyse impossible");
				item.status = "error";
			}
		}
		summary.value = preview_count.value
			? __("Classeurs analysés : {0} — confirmez l'import ci-dessous", [preview_count.value])
			: "";
	} finally {
		sending.value = false;
	}
}

async function import_workbooks() {
	if (!can_import.value || importing.value) return;
	importing.value = true;
	try {
		for (const [file_url] of Object.entries(previews.value)) {
			const item = items.value.find((q) => q.file_url === file_url);
			try {
				const result = await frappe.xcall(
					"erpnext.custom_modules.facturation.api.import_mensuelle_workbook",
					{ file_url, overwrite: overwrite.value ? 1 : 0 }
				);
				const created = (result?.results || []).filter((row) => row.ok && !row.skipped).length;
				const skipped = (result?.results || []).filter((row) => row.skipped).length;
				const failed = (result?.results || []).filter((row) => !row.ok).length;
				if (item) {
					item.done = true;
					item.status = failed ? "error" : "sent";
					item.docname = (result?.results || []).find((row) => row.ok && !row.skipped)?.name || "";
					item.error = failed
						? __("{0} feuille(s) en erreur", [failed])
						: skipped
							? __("{0} feuille(s) ignorée(s) (déjà présentes)", [skipped])
							: "";
				}
				summary.value = __("Mensuelles créées/remplacées : {0}, ignorées : {1}, échecs : {2}", [
					created,
					skipped,
					failed,
				]);
			} catch (error) {
				if (item) {
					item.error = error?.message || __("Import impossible");
					item.status = "error";
				}
			}
		}
		delete_imported_previews();
	} finally {
		importing.value = false;
	}
}

function delete_imported_previews() {
	const kept = {};
	Object.entries(previews.value).forEach(([file_url, preview]) => {
		const item = items.value.find((q) => q.file_url === file_url);
		if (!item || !item.done) kept[file_url] = preview;
	});
	previews.value = kept;
}

function sheet_status_theme(sheet) {
	if (!sheet.ok) return "red";
	if (sheet.existing_mensuelle) return "orange";
	return "green";
}

function cancel() {
	items.value.forEach((item) => item.status === "uploading" && item.controller?.abort());
	items.value.splice(0, items.value.length);
	previews.value = {};
	summary.value = "";
	open_list_doctype.value = "";
}

function open_list(target_doctype) {
	frappe.route_options = { status: "Pending" };
	frappe.set_route("List", target_doctype);
}

async function load_targets() {
	types_loading.value = true;
	types_error.value = false;
	try {
		const result = await frappe.xcall("erpnext.custom_modules.facturation.api.get_upload_targets");
		type_groups.value = result?.groups || [];
		types_error.value = !type_groups.value.length;
	} catch {
		types_error.value = true;
	} finally {
		types_loading.value = false;
	}
}

function refresh_page() {
	ctx_ref.value = get_context();
	load_targets();
	frappe.show_alert({ message: __("File d'attente et contexte actualisés"), indicator: "blue" });
}

// ── Native Frappe Desk page-head buttons (matches all other islands) ─────────
function get_desk_page() {
	return window.frappe?.get_current_page?.() || window.cur_page?.page?.page || null;
}
function clear_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}
function sync_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	p.add_inner_button(__("Actualiser"), () => refresh_page());
	if (open_list_doctype.value) {
		p.add_inner_button(__("Ouvrir la liste"), () => open_list(open_list_doctype.value));
	}
	if (can_send.value && !sending.value) {
		p.set_primary_action(send_btn_label.value, () => send());
	}
}

watch([can_send, sending, send_btn_label, open_list_doctype], () => nextTick(sync_desk_buttons));

function on_context_changed() {
	ctx_ref.value = get_context();
}

onMounted(async () => {
	window.$(document).on("page-change.envoi-multiple-island", () => nextTick(sync_desk_buttons));
	window.$(document).on("axeane-context-change.envoi-multiple-island", on_context_changed);
	setTimeout(sync_desk_buttons, 60);
	await load_targets();
});

onUnmounted(() => {
	window.$(document).off("page-change.envoi-multiple-island");
	window.$(document).off("axeane-context-change.envoi-multiple-island");
	clear_desk_buttons();
});
</script>

<template>
	<div class="envoi-island h-full overflow-y-auto" :class="is_dark ? 'is-dark' : ''">
		<div v-if="render_error" class="mx-auto w-full max-w-[1320px] px-4 pt-4">
			<pre class="em-err-box whitespace-pre-wrap rounded-xl p-3.5 text-[13px]">{{ render_error }}</pre>
		</div>

		<main class="mx-auto w-full max-w-[1320px] space-y-4 p-4 pb-16">
			<!-- Context Sub-bar -->
			<div class="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
				<div class="em-lbl flex items-center gap-2">
					<span class="size-1.5 rounded-full bg-emerald-500"></span>
					<span class="em-strong font-semibold">{{ context_headline || __("Contexte comptable") }}</span>
					<span class="em-faint">·</span>
					<span>{{ __("Import groupé PDF, images et XLSX") }}</span>
				</div>
				<span class="em-pill-blue rounded-full px-2.5 py-0.5 text-[11px] font-medium">
					{{ __("Batch Upload") }}
				</span>
			</div>

			<!-- KPI Summary Strip -->
			<div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
				<div class="em-card rounded-xl p-3.5">
					<div class="em-lbl text-[11px] font-semibold uppercase tracking-wider">{{ __("En attente d'envoi") }}</div>
					<div class="em-strong mt-1 font-mono text-[20px] font-bold tabular-nums">{{ kpi_pending }}</div>
					<div class="em-lbl mt-0.5 text-[12px]">{{ __("Fichiers prêts dans la file") }}</div>
				</div>
				<div class="em-card rounded-xl p-3.5">
					<div class="em-blue-text text-[11px] font-semibold uppercase tracking-wider">{{ __("En cours d'envoi") }}</div>
					<div class="em-blue-text mt-1 font-mono text-[20px] font-bold tabular-nums">{{ kpi_running }}</div>
					<div class="em-lbl mt-0.5 text-[12px]">{{ __("Transfert & création") }}</div>
				</div>
				<div class="em-card rounded-xl p-3.5">
					<div class="em-ok-text text-[11px] font-semibold uppercase tracking-wider">{{ __("Envoyés / Prêts") }}</div>
					<div class="em-ok-text mt-1 font-mono text-[20px] font-bold tabular-nums">{{ kpi_done }}</div>
					<div class="em-lbl mt-0.5 text-[12px]">{{ __("Documents créés ou analysés") }}</div>
				</div>
				<div class="em-card rounded-xl p-3.5">
					<div class="em-err-text text-[11px] font-semibold uppercase tracking-wider">{{ __("Erreurs") }}</div>
					<div class="em-err-text mt-1 font-mono text-[20px] font-bold tabular-nums">{{ kpi_error }}</div>
					<div class="em-lbl mt-0.5 text-[12px]">{{ __("À vérifier ou renvoyer") }}</div>
				</div>
			</div>

			<!-- Upload Configuration & Dropzone Card -->
			<section class="em-card space-y-4 rounded-xl p-5">
				<!-- Mensuelle info banner -->
				<div v-if="is_mensuelle" class="em-info-box rounded-xl px-4 py-3 text-[12.5px]">
					{{
						__(
							"Classeur de déclaration mensuelle : il est analysé en une Mensuelle par feuille mensuelle (DM 01 à dm 10). L'onglet RECAP sert de contrôle et les feuilles de travail sont ignorées."
						)
					}}
				</div>

				<!-- Mois + Type document (NO Année dropdown — fiscal year comes from context chooser) -->
				<div class="em-form-grid grid grid-cols-1 gap-4" :class="is_mensuelle ? 'md:grid-cols-1' : 'md:grid-cols-2'">
					<div v-if="!is_mensuelle">
						<FormControl
							v-model="month"
							type="select"
							:label="__('Mois')"
							:options="month_options"
							:placeholder="types_error ? __('Erreur de chargement') : __('Choisir mois')"
							size="md"
							fill-width
						/>
						<div class="em-faint mt-1 text-[11px]">
							{{ __("Exercice actif :") }} <strong class="font-mono">{{ year }}</strong>
						</div>
					</div>
					<div>
						<FormControl
							v-model="doctype"
							type="select"
							:label="__('Type document')"
							:options="type_options"
							:placeholder="types_loading ? __('Chargement...') : types_error ? __('Erreur de chargement') : __('Choisir type')"
							size="md"
							fill-width
						/>
					</div>
				</div>

				<!-- Drag & Drop Zone -->
				<div
					class="em-dropzone cursor-pointer rounded-xl p-8 text-center transition-all"
					:class="dragging ? 'is-dragover' : ''"
					@click="pick_files"
					@dragover.prevent="dragging = true"
					@dragleave.prevent="dragging = false"
					@drop.prevent="on_drop"
				>
					<input
						ref="file_input"
						type="file"
						multiple
						class="hidden"
						:accept="ALLOWED.map((ext) => '.' + ext).join(',')"
						@change="on_pick"
					/>
					<div class="em-drop-icon mx-auto mb-3 flex size-12 items-center justify-center rounded-xl">
						<svg class="size-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
							<path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242" />
							<path d="M12 12v9" />
							<path d="m16 16-4-4-4 4" />
						</svg>
					</div>
					<div class="em-strong text-[14px] font-semibold">{{ __("Faites glisser des fichiers ici") }}</div>
					<div class="em-lbl mt-1 text-[12px]">
						{{ __("pdf, jpg, jpeg, png, tif, tiff ou xlsx · Jusqu'à 50 fichiers par lot") }}
					</div>
					<button
						type="button"
						class="em-btn em-btn-outline mt-4 h-9 px-4 text-[12px] font-semibold shadow-sm"
						@click.stop="pick_files"
					>
						<span>{{ __("Choisir des documents") }}</span>
					</button>
				</div>

				<!-- Actions Row -->
				<div class="flex flex-wrap items-center justify-between gap-3 pt-1">
					<div class="flex flex-wrap items-center gap-3 text-[12px]">
						<span v-if="summary" class="em-lbl font-medium">{{ summary }}</span>
						<button
							v-if="open_list_doctype"
							type="button"
							class="em-blue-text font-semibold hover:underline"
							@click="open_list(open_list_doctype)"
						>
							{{ __("Ouvrir la liste →") }}
						</button>
					</div>
					<div class="flex items-center gap-2">
						<button
							type="button"
							class="em-btn em-btn-outline h-9 px-3.5 text-[12px]"
							:disabled="!can_cancel || sending"
							@click="cancel"
						>
							{{ __("Annuler") }}
						</button>
						<button
							type="button"
							class="em-btn em-btn-outline h-9 px-3.5 text-[12px]"
							:disabled="!items.length || sending"
							@click="open_ocr_helper"
						>
							{{ __("OCR Helper") }}
						</button>
						<button
							type="button"
							class="em-btn em-btn-primary h-9 px-4 text-[12px] font-semibold shadow-sm"
							:disabled="!can_send || sending"
							@click="send"
						>
							<span>{{ sending ? __("Envoi en cours...") : send_btn_label }}</span>
						</button>
					</div>
				</div>
			</section>

			<!-- Staging Queue Table Card -->
			<section class="em-card overflow-hidden rounded-xl">
				<div class="em-card-bar flex flex-wrap items-center justify-between gap-2 px-4 py-3">
					<div class="flex items-center gap-2">
						<h2 class="em-strong text-[12px] font-semibold uppercase tracking-wider">{{ __("File d'envoi") }}</h2>
						<span class="em-pill-neutral rounded-full px-2 py-0.5 font-mono text-[11px] font-medium">
							{{ items.length }} {{ items.length > 1 ? __("fichiers") : __("fichier") }}
						</span>
					</div>
					<div class="em-lbl text-[11px]">
						{{ __("Période cible :") }} <strong class="font-mono">{{ period_label }}</strong>
					</div>
				</div>

				<div v-if="items.length" class="overflow-x-auto">
					<table class="w-full min-w-[760px] border-collapse text-left text-[12px]">
						<thead>
							<tr class="em-grid-head text-[10.5px] uppercase tracking-wider">
								<th class="min-w-[240px] px-3 py-2.5 font-semibold">{{ __("Fichier") }}</th>
								<th class="w-[175px] px-2 py-2.5 font-semibold">{{ __("Type document") }}</th>
								<th class="w-[100px] px-2 py-2.5 font-semibold">{{ __("Période") }}</th>
								<th class="w-[90px] px-2 py-2.5 text-right font-semibold">{{ __("Taille") }}</th>
								<th class="w-[155px] px-2 py-2.5 font-semibold">{{ __("Progression") }}</th>
								<th class="w-[140px] px-3 py-2.5 font-semibold">{{ __("Statut") }}</th>
								<th class="w-10 px-2 py-2.5"></th>
							</tr>
						</thead>
						<tbody class="em-grid-body">
							<tr v-for="item in items" :key="item.id" class="em-grid-row transition-colors">
								<td class="px-3 py-2.5">
									<div class="flex min-w-0 items-center gap-2.5">
										<span class="em-file-icon flex size-7 shrink-0 items-center justify-center rounded-lg">
											<svg v-if="file_kind(item.name) === 'xlsx'" class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
												<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
												<path d="M14 2v6h6M8 13h8M8 17h8M12 13v4" />
											</svg>
											<svg v-else-if="file_kind(item.name) === 'pdf'" class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
												<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
												<path d="M14 2v6h6M16 13H8M16 17H8M10 9H8" />
											</svg>
											<svg v-else class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
												<rect x="3" y="3" width="18" height="18" rx="2" />
												<circle cx="9" cy="9" r="2" />
												<path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21" />
											</svg>
										</span>
										<div class="min-w-0">
											<div class="em-strong truncate font-medium">{{ item.name }}</div>
											<div v-if="item.error" class="em-err-text truncate text-[11px]" :title="item.error">{{ item.error }}</div>
										</div>
									</div>
								</td>
								<td class="px-2 py-2">
									<span class="em-pill-neutral rounded-md px-2 py-0.5 text-[11px] font-medium">
										{{ item.target_doctype || doctype || "—" }}
									</span>
								</td>
								<td class="em-lbl px-2 py-2 font-mono">{{ period_label }}</td>
								<td class="em-lbl px-2 py-2 text-right font-mono tabular-nums">{{ fmt_size(item.size) }}</td>
								<td class="px-2 py-2">
									<div class="flex items-center gap-2">
										<div class="flex-1">
											<Progress :value="item.progress" />
										</div>
										<span class="em-faint w-8 text-right font-mono text-[10.5px]">{{ item.progress }}%</span>
									</div>
								</td>
								<td class="px-3 py-2" :title="item.error || ''">
									<span class="em-pill" :class="status_meta(item).cls">
										<span v-if="status_meta(item).spin" class="size-2.5 animate-spin rounded-full border-2 border-current border-t-transparent" />
										{{ status_meta(item).label }}
									</span>
								</td>
								<td class="px-2 py-2 text-center">
									<button
										type="button"
										class="em-remove-btn rounded p-1"
										:disabled="item.status === 'uploading' || sending"
										:title="__('Retirer')"
										@click="remove_item(item)"
									>
										<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
											<path d="M18 6 6 18M6 6l12 12" />
										</svg>
									</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>

				<div v-else class="em-lbl py-10 text-center text-[12.5px]">
					{{ __("Aucun document dans la file — glissez vos fichiers PDF, images ou Excel ci-dessus.") }}
				</div>
			</section>

			<!-- Mensuelle workbook preview: one row per monthly sheet -->
			<section v-if="preview_count" class="space-y-4">
				<div
					v-for="(preview, file_url) in previews"
					:key="file_url"
					class="em-card overflow-hidden rounded-xl"
				>
					<div class="em-card-bar flex flex-wrap items-center justify-between gap-2 px-4 py-3">
						<div class="em-strong text-[13px] font-semibold">{{ file_url.split("/").pop() }}</div>
						<label class="em-lbl flex cursor-pointer items-center gap-2 text-[12px]">
							<input v-model="overwrite" type="checkbox" class="size-4 rounded border-slate-300 text-blue-600" />
							<span>{{ __("Remplacer les documents Pending existants") }}</span>
						</label>
					</div>
					<div class="overflow-x-auto">
						<table class="w-full min-w-[700px] border-collapse text-left text-[12px]">
							<thead>
								<tr class="em-grid-head text-[10.5px] uppercase tracking-wider">
									<th class="px-4 py-2 font-semibold">{{ __("Feuille") }}</th>
									<th class="px-4 py-2 font-semibold">{{ __("Mois") }}</th>
									<th class="px-4 py-2 font-semibold">{{ __("Layout") }}</th>
									<th class="px-4 py-2 font-semibold">{{ __("Mensuelle") }}</th>
									<th class="px-4 py-2 font-semibold">{{ __("Declaration (Entries)") }}</th>
									<th class="px-4 py-2 font-semibold">{{ __("Erreurs") }}</th>
								</tr>
							</thead>
							<tbody class="em-grid-body">
								<tr v-for="sheet in preview.sheets" :key="sheet.sheet" class="em-grid-row">
									<td class="em-strong px-4 py-2 font-medium">{{ sheet.sheet }}</td>
									<td class="em-lbl px-4 py-2 font-mono">{{ sheet.month }}</td>
									<td class="em-lbl px-4 py-2">{{ sheet.layout }}</td>
									<td class="px-4 py-2">
										<Badge
											variant="subtle"
											size="sm"
											:theme="sheet_status_theme(sheet)"
											:label="sheet.existing_mensuelle ? `${sheet.existing_mensuelle} (${sheet.existing_status})` : '—'"
										/>
									</td>
									<td class="em-lbl px-4 py-2">
										{{ sheet.declaration ? `${sheet.declaration} (${sheet.declaration_status})` : "—" }}
									</td>
									<td class="px-4 py-2" :class="sheet.errors.length ? 'em-err-text font-medium' : 'em-lbl'">
										{{ sheet.errors.length ? sheet.errors.join(" ; ") : "—" }}
									</td>
								</tr>
							</tbody>
						</table>
					</div>
				</div>
				<div class="flex justify-end">
					<Button
						variant="solid"
						:label="__('Importer les déclarations')"
						:loading="importing"
						:disabled="!can_import"
						@click="import_workbooks"
					/>
				</div>
			</section>
		</main>
	</div>
</template>

<style scoped>
/* ── Light Design Tokens ─────────────────────────────────────────────────── */
.envoi-island {
	--em-canvas: #f5f6f8;
	--em-surface: #ffffff;
	--em-surface-alt: rgba(248, 250, 252, 0.72);
	--em-surface-head: #f8fafc;
	--em-surface-track: #f1f5f9;
	--em-surface-hover: rgba(239, 246, 255, 0.45);
	--em-border: #e2e8f0;
	--em-border-input: #d1d5db;
	--em-divider: #f1f5f9;
	--em-text: #0f172a;
	--em-text-secondary: #334155;
	--em-text-muted: #64748b;
	--em-text-faint: #94a3b8;
	--em-blue-bg: #eff6ff;
	--em-blue-fg: #1d4ed8;
	--em-blue-bd: #bfdbfe;
	--em-accent: #1d4ed8;
	--em-accent-hover: #1e40af;
	--em-ok-bg: #ecfdf5;
	--em-ok-fg: #047857;
	--em-ok-bd: #a7f3d0;
	--em-err-bg: #fef2f2;
	--em-err-fg: #b91c1c;
	--em-err-bd: #fecaca;
	--em-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);

	background: var(--em-canvas);
	color: var(--em-text);
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	-webkit-font-smoothing: antialiased;
}

/* ── Exact Frappe Espresso Dark Mode Tokens ──────────────────────────────── */
.envoi-island.is-dark,
:global([data-theme="dark"] .envoi-island) {
	--em-canvas: #171717;
	--em-surface: #1f1f1f;
	--em-surface-alt: #242424;
	--em-surface-head: #242424;
	--em-surface-track: #292929;
	--em-surface-hover: #292929;
	--em-border: #383838;
	--em-border-input: #424242;
	--em-divider: #292929;
	--em-text: #f8f8f8;
	--em-text-secondary: #d9d9d9;
	--em-text-muted: #999999;
	--em-text-faint: #7a7a7a;
	--em-blue-bg: #0f233d;
	--em-blue-fg: #76bef9;
	--em-blue-bd: #063465;
	--em-accent: #2563eb;
	--em-accent-hover: #3b82f6;
	--em-ok-bg: #0a3020;
	--em-ok-fg: #7edaa1;
	--em-ok-bd: #173b2c;
	--em-err-bg: #4c0d0d;
	--em-err-fg: #f79596;
	--em-err-bd: #6b1515;
	--em-shadow: none;

	color-scheme: dark;
}

.em-card { background: var(--em-surface); border: 1px solid var(--em-border); box-shadow: var(--em-shadow); }
.em-card-bar { background: var(--em-surface-alt); border-bottom: 1px solid var(--em-border); }
.em-grid-head { background: var(--em-surface-head); border-bottom: 1px solid var(--em-border); color: var(--em-text-muted); }
.em-grid-body > tr + tr { border-top: 1px solid var(--em-divider); }
.em-grid-row:hover { background: var(--em-surface-hover); }
.em-strong { color: var(--em-text); }
.em-lbl { color: var(--em-text-muted); }
.em-faint { color: var(--em-text-faint); }
.em-blue-text { color: var(--em-blue-fg); }
.em-ok-text { color: var(--em-ok-fg); }
.em-err-text { color: var(--em-err-fg); }

.em-pill {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	padding: 2px 8px;
	border-radius: 9999px;
	font-size: 11px;
	font-weight: 500;
	white-space: nowrap;
}
.em-pill-neutral { background: var(--em-surface-track); color: var(--em-text-secondary); border: 1px solid var(--em-border); }
.em-pill-blue { background: var(--em-blue-bg); color: var(--em-blue-fg); border: 1px solid var(--em-blue-bd); }
.em-pill-ok { background: var(--em-ok-bg); color: var(--em-ok-fg); border: 1px solid var(--em-ok-bd); }
.em-pill-err { background: var(--em-err-bg); color: var(--em-err-fg); border: 1px solid var(--em-err-bd); }
.em-info-box { background: var(--em-blue-bg); border: 1px solid var(--em-blue-bd); color: var(--em-blue-fg); }
.em-err-box { background: var(--em-err-bg); border: 1px solid var(--em-err-bd); color: var(--em-err-fg); }

.em-file-icon {
	background: var(--em-surface-track);
	border: 1px solid var(--em-border);
	color: var(--em-text-muted);
}

.em-dropzone {
	border: 2px dashed var(--em-border-input);
	background: var(--em-surface-head);
}
.em-dropzone:hover,
.em-dropzone.is-dragover {
	border-color: var(--em-blue-fg);
	background: var(--em-blue-bg);
}
.em-drop-icon {
	background: var(--em-blue-bg);
	color: var(--em-blue-fg);
	border: 1px solid var(--em-blue-bd);
}

.em-btn {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	gap: 6px;
	border-radius: 8px;
	font-weight: 500;
	cursor: pointer;
	transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}
.em-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.em-btn-outline {
	background: var(--em-surface);
	border: 1px solid var(--em-border);
	color: var(--em-text-secondary);
}
.em-btn-outline:hover:not(:disabled) {
	background: var(--em-surface-track);
	color: var(--em-text);
}
.em-btn-primary {
	background: var(--em-accent);
	border: 1px solid var(--em-accent);
	color: #ffffff;
}
.em-btn-primary:hover:not(:disabled) {
	background: var(--em-accent-hover);
	border-color: var(--em-accent-hover);
}
.em-remove-btn { color: var(--em-text-faint); cursor: pointer; }
.em-remove-btn:hover:not(:disabled) { background: var(--em-err-bg); color: var(--em-err-fg); }
.em-remove-btn:disabled { opacity: 0.35; cursor: not-allowed; }

.em-form-grid :deep(label),
.em-form-grid :deep([data-slot="label"]) {
	font-size: 11px !important;
	font-weight: 600 !important;
	text-transform: uppercase;
	letter-spacing: 0.04em;
	color: var(--em-text-muted) !important;
	margin-bottom: 5px !important;
}
.em-form-grid :deep(select),
.em-form-grid :deep(input) {
	height: 36px !important;
	min-height: 36px !important;
	border-radius: 8px !important;
	border: 1px solid var(--em-border-input) !important;
	background-color: var(--em-surface) !important;
	color: var(--em-text) !important;
	font-size: 12.5px !important;
}
.envoi-island.is-dark .em-form-grid :deep(select),
.envoi-island.is-dark .em-form-grid :deep(input),
:global([data-theme="dark"] .envoi-island .em-form-grid select),
:global([data-theme="dark"] .envoi-island .em-form-grid input) {
	background-color: #242424 !important;
}
</style>

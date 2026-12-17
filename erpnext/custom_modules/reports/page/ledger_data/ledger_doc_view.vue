<!-- Embedded PDF / XLSX document viewer for the Ledger Data (Grand Livre) island.
     Reuses print_designer.api.ledger_documents async preparation + polling and
     embeds the standalone bundled Sheets / PDF preview editors. -->
<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { Button } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	kind: { type: String, required: true }, // "pdf" | "xlsx"
	filters: { type: Object, required: true },
	reloadToken: { type: Number, default: 0 },
});

const GL_DOC_API = {
	prepare: "print_designer.api.ledger_documents.prepare_grand_livre_document",
	status: "print_designer.api.ledger_documents.get_grand_livre_document_status",
	cancel: "print_designer.api.ledger_documents.cancel_grand_livre_document",
};
const GL_DOC_EVENT_PROGRESS = "grand_livre_document_progress";
const GL_DOC_POLL_MS = 1500;
const GL_DOC_HARD_TIMEOUT_MS = 30 * 60 * 1000;

const state = ref("loading"); // "loading" | "too_large" | "error" | "done"
const status_text = ref(__("Generation du Grand Livre..."));
const error_text = ref("");
const too_large_info = ref({ rows: 0, pages: 0 });
const result_doc = ref(null);
const can_cancel = ref(false);
const iframe_ref = ref(null);

let generation = 0;
let poll_timer = null;
let current_cache_key = "";
let started_at = 0;
let progress_handler = null;
let message_handler = null;

function stop_async() {
	if (poll_timer) {
		clearTimeout(poll_timer);
		poll_timer = null;
	}
	if (progress_handler) {
		frappe.realtime.off(GL_DOC_EVENT_PROGRESS, progress_handler);
		progress_handler = null;
	}
	if (message_handler) {
		window.removeEventListener("message", message_handler);
		message_handler = null;
	}
}

function serialized_filters() {
	const f = props.filters || {};
	return JSON.stringify({
		ledger_type: f.ledger_type || "General",
		journal: Array.isArray(f.journal) ? f.journal : [],
		period_type: f.period_type || "Mensuelle",
		month: f.month || "Janvier",
		quarter: f.quarter || "T1",
		from_date: f.from_date || "",
		to_date: f.to_date || "",
		devise: f.devise || "",
		lettrage: f.lettrage || "Tous",
		extract_type: f.extract_type || "Tous les comptes",
		account: f.account || "",
		from_account: f.from_account || "",
		to_account: f.to_account || "",
		saisie_libre: f.saisie_libre || "",
		mvt: f.mvt || "",
		libelle: f.libelle || "",
		ref_doc: f.ref_doc || "",
	});
}

async function doc_call(method, args) {
	const r = await frappe.call({ method, args, type: "POST" });
	return r.message || {};
}

function mount_editor_handshake(file_docname) {
	if (message_handler) {
		window.removeEventListener("message", message_handler);
		message_handler = null;
	}
	const is_xlsx = props.kind === "xlsx";
	const ready_type = is_xlsx ? "sheets-editor-ready" : "pdf-editor-ready";
	const init_type = is_xlsx ? "sheets-editor-init" : "pdf-editor-init";

	message_handler = (ev) => {
		const iframe = iframe_ref.value;
		if (!iframe || ev.source !== iframe.contentWindow) return;
		const data = ev.data || {};
		if (data.type !== ready_type) return;
		iframe.contentWindow.postMessage(
			{
				type: init_type,
				file: file_docname,
				lang: frappe.boot.lang || "en",
				csrfToken: frappe.csrf_token,
				fullName: frappe.user_info(frappe.session.user).fullname,
				readonly: true,
				mode: "preview",
			},
			window.location.origin
		);
	};
	window.addEventListener("message", message_handler);
}

function apply_done(result) {
	stop_async();
	can_cancel.value = false;
	if (!result || !result.file) {
		state.value = "error";
		error_text.value = __("Le document n'a pas de fichier associe.");
		return;
	}
	result_doc.value = result;
	state.value = "done";
	mount_editor_handshake(result.file);
}

function start_polling(gen, cache_key) {
	const tick = async () => {
		if (gen !== generation) return;
		try {
			const res = await doc_call(GL_DOC_API.status, { cache_key, kind: props.kind });
			if (gen !== generation) return;
			if (res.status === "done" && res.file_url) {
				apply_done(res);
				return;
			}
			if (res.status === "failed") {
				stop_async();
				can_cancel.value = false;
				state.value = "error";
				error_text.value = res.error || __("La generation a echoue. Reessayez.");
				return;
			}
			if (res.status === "cancelled") {
				stop_async();
				can_cancel.value = false;
				state.value = "error";
				error_text.value = __("Generation annulee.");
				return;
			}
			if (res.status === "unknown") {
				stop_async();
				can_cancel.value = false;
				state.value = "error";
				error_text.value = __("La generation a ete perdue: reessayez.");
				return;
			}
			if (Date.now() - started_at > GL_DOC_HARD_TIMEOUT_MS) {
				stop_async();
				can_cancel.value = false;
				state.value = "error";
				error_text.value = __("La generation depasse {0} minutes: reessayez ou reduisez la periode.", [
					Math.round(GL_DOC_HARD_TIMEOUT_MS / 60000),
				]);
				return;
			}
			if (res.progress) status_text.value = res.progress;
			poll_timer = setTimeout(tick, GL_DOC_POLL_MS);
		} catch {
			if (gen !== generation) return;
			if (Date.now() - started_at > GL_DOC_HARD_TIMEOUT_MS) {
				stop_async();
				can_cancel.value = false;
				state.value = "error";
				error_text.value = __("La generation a depasse le delai imparti.");
				return;
			}
			poll_timer = setTimeout(tick, GL_DOC_POLL_MS);
		}
	};
	poll_timer = setTimeout(tick, GL_DOC_POLL_MS);
}

async function prepare(force = 0) {
	stop_async();
	const gen = ++generation;
	state.value = "loading";
	status_text.value = __("Generation du Grand Livre...");
	error_text.value = "";
	result_doc.value = null;
	can_cancel.value = false;
	current_cache_key = "";

	try {
		const res = await doc_call(GL_DOC_API.prepare, {
			filters: serialized_filters(),
			kind: props.kind,
			force,
		});
		if (gen !== generation) return;

		if (res.status === "done" && res.file_url) {
			apply_done(res);
			return;
		}
		if (res.status === "error") {
			state.value = "error";
			error_text.value = res.error || __("La generation a echoue.");
			return;
		}
		if (res.status === "too_large") {
			state.value = "too_large";
			too_large_info.value = { rows: res.rows || 0, pages: res.pages || 0 };
			return;
		}

		current_cache_key = res.cache_key || "";
		started_at = Date.now();
		can_cancel.value = true;
		status_text.value = res.progress || __("Generation en tache de fond...");

		progress_handler = (event) => {
			if (gen === generation && event && event.cache_key === current_cache_key) {
				status_text.value = event.progress || "";
			}
		};
		frappe.realtime.on(GL_DOC_EVENT_PROGRESS, progress_handler);
		start_polling(gen, current_cache_key);
	} catch {
		if (gen !== generation) return;
		state.value = "error";
		error_text.value = __("La generation a echoue. Reessayez.");
	}
}

async function cancel_job() {
	if (!current_cache_key) return;
	try {
		await doc_call(GL_DOC_API.cancel, { cache_key: current_cache_key, kind: props.kind });
	} catch {
		// ignore cancel errors
	}
	stop_async();
	generation += 1;
	can_cancel.value = false;
	state.value = "error";
	error_text.value = __("Generation annulee.");
}

function trigger_download(kind, res) {
	if (!res || !res.file_url) return;
	const anchor = document.createElement("a");
	anchor.href = res.file_url + (res.file_url.includes("?") ? "&" : "?") + "v=" + Date.now();
	anchor.download = res.name || `grand-livre.${kind}`;
	document.body.appendChild(anchor);
	anchor.click();
	anchor.remove();
}

function print_pdf() {
	try {
		iframe_ref.value?.contentWindow?.print();
	} catch {
		frappe.msgprint({ message: __("L'impression n'est pas disponible ici."), indicator: "red" });
	}
}

watch(
	() => [props.kind, props.reloadToken],
	() => prepare(0)
);

onMounted(() => prepare(0));
onBeforeUnmount(() => {
	generation += 1;
	stop_async();
});
</script>

<template>
	<div class="gl-doc-shell">
		<div v-if="state !== 'done'" class="gl-doc-banner">
			<span class="gl-doc-status text-muted">{{ status_text }}</span>
			<div class="gl-doc-banner-actions">
				<Button v-if="can_cancel" variant="subtle" size="sm" @click="cancel_job">{{ __("Annuler") }}</Button>
			</div>
		</div>

		<div v-if="state === 'done'" class="gl-doc-done-bar">
			<span class="gl-doc-pages-badge">{{ __("Pages") }}: {{ result_doc?.pages || "?" }}</span>
			<div class="gl-doc-done-actions">
				<Button v-if="kind === 'pdf'" variant="subtle" size="sm" @click="print_pdf">{{ __("Imprimer") }}</Button>
				<Button v-if="result_doc?.file_url" variant="subtle" size="sm" @click="trigger_download(kind, result_doc)">
					{{ kind === "xlsx" ? __("Telecharger .xlsx") : __("Telecharger .pdf") }}
				</Button>
				<Button variant="subtle" size="sm" @click="prepare(1)">{{ __("Regenerer") }}</Button>
			</div>
		</div>

		<div class="gl-doc-stage">
			<div v-if="state === 'loading'" class="gl-doc-center">
				<div class="text-muted">{{ status_text }}</div>
			</div>

			<div v-else-if="state === 'too_large'" class="gl-doc-alert">
				<span>
					{{ __("{0} lignes (~{1} pages): choisissez un mois ou un compte.", [too_large_info.rows, too_large_info.pages]) }}
				</span>
				<Button variant="solid" size="sm" @click="prepare(1)">{{ __("Generer quand meme") }}</Button>
			</div>

			<div v-else-if="state === 'error'" class="gl-doc-center">
				<div class="text-muted gl-doc-err-msg">{{ error_text }}</div>
				<div class="gl-doc-err-btns">
					<Button variant="solid" size="sm" @click="prepare(0)">{{ __("Reessayer") }}</Button>
				</div>
			</div>

			<iframe
				v-else-if="state === 'done'"
				ref="iframe_ref"
				class="gl-doc-iframe"
				:title="kind === 'xlsx' ? __('Grand Livre XLSX') : __('Grand Livre PDF')"
				:src="
					kind === 'xlsx'
						? '/assets/print_designer/editors/sheets/index.html'
						: '/assets/print_designer/editors/pdf/index.html'
				"
			/>
		</div>
	</div>
</template>

<style scoped>
.gl-doc-shell {
	display: flex;
	flex-direction: column;
	flex: 1 1 auto;
	min-height: 0;
	background: var(--card-bg);
	border: 1px solid var(--border-color);
	border-radius: 8px;
	overflow: hidden;
}
.gl-doc-banner,
.gl-doc-done-bar {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 6px 12px;
	border-bottom: 1px solid var(--border-color);
	background: var(--control-bg);
	font-size: 12px;
}
.gl-doc-done-actions,
.gl-doc-banner-actions {
	display: flex;
	align-items: center;
	gap: 6px;
}
.gl-doc-pages-badge {
	font-weight: 600;
	color: var(--text-color);
}
.gl-doc-stage {
	position: relative;
	flex: 1 1 auto;
	min-height: 480px;
}
.gl-doc-center {
	position: absolute;
	inset: 0;
	display: flex;
	flex-direction: column;
	align-items: center;
	justify-content: center;
	gap: 12px;
	padding: 20px;
	text-align: center;
}
.gl-doc-err-msg {
	max-width: 480px;
}
.gl-doc-alert {
	margin: 16px;
	padding: 12px 14px;
	border-radius: 8px;
	border: 1px solid var(--yellow-300, #fcd34d);
	background: var(--yellow-50, #fffbeb);
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 12px;
	font-size: 13px;
}
.gl-doc-iframe {
	border: 0;
	width: 100%;
	height: 100%;
	min-height: calc(100vh - 210px);
	display: block;
}
</style>

<!-- Interactive PDF / Image preview with OCR bounding-box overlay for Facture Achat.
     Uses PyMuPDF server-side rendering (via facturation.api) with native iframe
     fallback, supports direct upload/attach, pan/zoom/rotate, page navigation,
     zone filtering, and two-way field highlighting. -->
<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	fileUrl: { type: String, default: "" },
	docname: { type: String, default: "" },
	boxes: { type: Array, default: () => [] },
	activeField: { type: String, default: "" },
	activeHint: { type: String, default: "" },
	readonly: { type: Boolean, default: false },
	uploading: { type: Boolean, default: false },
});

const emit = defineEmits(["select-field", "upload-file", "remove-file"]);

const API = "erpnext.custom_modules.facturation.api";
const MIN_ZOOM = 40;
const MAX_ZOOM = 240;

const ZONES = [
	{ id: "all", label: "All", dot: "" },
	{ id: "doc", label: "Header", dot: "#2563eb" },
	{ id: "supplier", label: "Fournisseur", dot: "#7c3aed" },
	{ id: "client", label: "Client", dot: "#0891b2" },
	{ id: "items", label: "Lignes", dot: "#d97706" },
	{ id: "tax", label: "TVA/Paiement", dot: "#059669" },
	{ id: "totals", label: "Totaux", dot: "#dc2626" },
];

const loading_info = ref(false);
const loading_page = ref(false);
const viewer_error = ref("");
const fallback_iframe = ref(false);

const doc_info = ref({ url: "", kind: "none", page_count: 0, filename: "" });
const current_page = ref(1);
const current_src = ref("");
const img_natural_w = ref(0);
const img_natural_h = ref(0);

const fit_mode = ref(true);
const zoom_pct = ref(100);
const rotation = ref(0);
const show_boxes = ref(true);
const show_labels = ref(true);
const filter_group = ref("all");

const viewport_ref = ref(null);
const viewport_w = ref(560);
const file_input_ref = ref(null);
const is_panning = ref(false);

let pan_state = { x: 0, y: 0, left: 0, top: 0 };
let load_seq = 0;
let page_seq = 0;
let resize_observer = null;
const page_cache = new Map();

const is_pdf_ext = (u) => String(u || "").toLowerCase().split("?")[0].endsWith(".pdf");

const display_filename = computed(() => {
	if (doc_info.value.filename) return doc_info.value.filename;
	const clean = String(props.fileUrl || "").split("?")[0];
	try {
		return decodeURIComponent(clean.split("/").pop() || "");
	} catch {
		return clean.split("/").pop() || "";
	}
});

const has_file = computed(() => Boolean(props.fileUrl));
const is_sideways = computed(() => Math.abs(rotation.value) % 180 !== 0);

const effective_scale = computed(() => {
	if (!img_natural_w.value || !img_natural_h.value) return 1;
	if (!fit_mode.value) return zoom_pct.value / 100;
	const avail_w = Math.max(220, (viewport_w.value || 560) - 36);
	const base_w = is_sideways.value ? img_natural_h.value : img_natural_w.value;
	if (!base_w) return 1;
	return Math.min(1.5, Math.max(0.25, avail_w / base_w));
});

const display_zoom_pct = computed(() => Math.round(effective_scale.value * 100));

const stage_w = computed(() => Math.max(1, Math.round((img_natural_w.value || 611) * effective_scale.value)));
const stage_h = computed(() => Math.max(1, Math.round((img_natural_h.value || 840) * effective_scale.value)));

const outer_w = computed(() => (is_sideways.value ? stage_h.value : stage_w.value));
const outer_h = computed(() => (is_sideways.value ? stage_w.value : stage_h.value));

const visible_boxes = computed(() => {
	if (!show_boxes.value) return [];
	return (props.boxes || []).filter((b) => {
		if (b.page && Number(b.page) !== Number(current_page.value)) return false;
		if (filter_group.value !== "all" && b.group !== filter_group.value) return false;
		return true;
	});
});

function box_style(b) {
	return {
		left: `${b.x}%`,
		top: `${b.y}%`,
		width: `${b.w}%`,
		height: `${b.h}%`,
	};
}

function reset_view() {
	fit_mode.value = true;
	zoom_pct.value = 100;
	rotation.value = 0;
}

function zoom_in() {
	const base = fit_mode.value ? display_zoom_pct.value : zoom_pct.value;
	fit_mode.value = false;
	zoom_pct.value = Math.min(MAX_ZOOM, Math.round(base / 20) * 20 + 20);
}

function zoom_out() {
	const base = fit_mode.value ? display_zoom_pct.value : zoom_pct.value;
	fit_mode.value = false;
	zoom_pct.value = Math.max(MIN_ZOOM, Math.round(base / 20) * 20 - 20);
}

function rotate_cw() {
	rotation.value = (rotation.value + 90) % 360;
}

function open_external() {
	if (props.fileUrl) window.open(props.fileUrl, "_blank", "noopener");
}

function trigger_upload() {
	if (props.readonly || props.uploading) return;
	file_input_ref.value?.click();
}

function on_file_chosen(ev) {
	const file = ev.target.files?.[0];
	ev.target.value = "";
	if (file) emit("upload-file", file);
}

function on_drop(ev) {
	if (props.readonly || props.uploading) return;
	const file = ev.dataTransfer?.files?.[0];
	if (file) emit("upload-file", file);
}

function on_img_load(ev) {
	const img = ev.target;
	if (!img_natural_w.value && img.naturalWidth) img_natural_w.value = img.naturalWidth;
	if (!img_natural_h.value && img.naturalHeight) img_natural_h.value = img.naturalHeight;
}

function on_img_error() {
	if (doc_info.value.kind === "pdf") {
		fallback_iframe.value = true;
	} else {
		viewer_error.value = __("Impossible d'afficher l'image.");
	}
}

async function fetch_pdf_page(page_num) {
	const url = props.fileUrl;
	if (!url) return;
	const key = `${url}::${page_num}`;
	if (page_cache.has(key)) {
		const cached = page_cache.get(key);
		current_page.value = cached.page;
		current_src.value = cached.data_url;
		img_natural_w.value = cached.width;
		img_natural_h.value = cached.height;
		fallback_iframe.value = false;
		return;
	}

	const seq = ++page_seq;
	loading_page.value = true;
	viewer_error.value = "";
	try {
		const res = await frappe.xcall(`${API}.render_attachment_pdf_page`, {
			file_url: url,
			page: page_num,
			dpi: 160,
		});
		if (seq !== page_seq) return;
		if (res && res.data_url) {
			page_cache.set(key, res);
			current_page.value = res.page;
			doc_info.value.page_count = res.page_count || doc_info.value.page_count;
			current_src.value = res.data_url;
			img_natural_w.value = res.width || 611;
			img_natural_h.value = res.height || 840;
			fallback_iframe.value = false;
		} else {
			fallback_iframe.value = true;
		}
	} catch {
		if (seq !== page_seq) return;
		fallback_iframe.value = true;
	} finally {
		if (seq === page_seq) loading_page.value = false;
	}
}

async function load_document() {
	const url = props.fileUrl;
	const seq = ++load_seq;
	viewer_error.value = "";
	fallback_iframe.value = false;
	current_src.value = "";
	current_page.value = 1;
	img_natural_w.value = 0;
	img_natural_h.value = 0;
	page_cache.clear();
	reset_view();

	if (!url) {
		doc_info.value = { url: "", kind: "none", page_count: 0, filename: "" };
		return;
	}

	loading_info.value = true;
	try {
		const info = await frappe.xcall(`${API}.get_attachment_preview_info`, { file_url: url });
		if (seq !== load_seq) return;
		doc_info.value = info || { url, kind: is_pdf_ext(url) ? "pdf" : "image", page_count: 1, filename: "" };
		if (doc_info.value.kind === "pdf") {
			await fetch_pdf_page(1);
		} else if (doc_info.value.kind === "image") {
			current_src.value = url;
		}
	} catch {
		if (seq !== load_seq) return;
		doc_info.value = { url, kind: is_pdf_ext(url) ? "pdf" : "image", page_count: 1, filename: "" };
		if (is_pdf_ext(url)) {
			fallback_iframe.value = true;
		} else {
			current_src.value = url;
		}
	} finally {
		if (seq === load_seq) loading_info.value = false;
	}
}

function prev_page() {
	if (current_page.value > 1) fetch_pdf_page(current_page.value - 1);
}

function next_page() {
	if (current_page.value < (doc_info.value.page_count || 1)) fetch_pdf_page(current_page.value + 1);
}

function on_pointer_down(ev) {
	if (ev.button !== 0 || ev.target.closest(".fa-bbox")) return;
	const vp = viewport_ref.value;
	if (!vp) return;
	is_panning.value = true;
	pan_state = { x: ev.clientX, y: ev.clientY, left: vp.scrollLeft, top: vp.scrollTop };
	window.addEventListener("mousemove", on_pointer_move);
	window.addEventListener("mouseup", on_pointer_up);
}

function on_pointer_move(ev) {
	if (!is_panning.value || !viewport_ref.value) return;
	viewport_ref.value.scrollLeft = pan_state.left - (ev.clientX - pan_state.x);
	viewport_ref.value.scrollTop = pan_state.top - (ev.clientY - pan_state.y);
}

function on_pointer_up() {
	is_panning.value = false;
	window.removeEventListener("mousemove", on_pointer_move);
	window.removeEventListener("mouseup", on_pointer_up);
}

function show_all_zones_and_boxes() {
	filter_group.value = "all";
	show_boxes.value = true;
}

defineExpose({ show_all_zones_and_boxes });

watch(() => props.fileUrl, load_document, { immediate: true });

onMounted(() => {
	if (viewport_ref.value && typeof ResizeObserver !== "undefined") {
		resize_observer = new ResizeObserver((entries) => {
			for (const e of entries) {
				viewport_w.value = e.contentRect.width;
			}
		});
		resize_observer.observe(viewport_ref.value);
		viewport_w.value = viewport_ref.value.clientWidth || 560;
	}
});

onUnmounted(() => {
	resize_observer?.disconnect();
	window.removeEventListener("mousemove", on_pointer_move);
	window.removeEventListener("mouseup", on_pointer_up);
});
</script>

<template>
	<div
		class="fa-viewer flex flex-col h-full min-h-0 bg-[#e9edf2] border-r border-gray-300 select-none"
		@dragover.prevent
		@drop.prevent="on_drop"
	>
		<!-- Preview Toolbar -->
		<div class="bg-white border-b border-gray-200 px-3 py-2 flex items-center justify-between gap-2 shrink-0">
			<div class="flex items-center gap-2 min-w-0">
				<svg class="w-4 h-4 text-red-500 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
					<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
					<polyline points="14 2 14 8 20 8" />
					<line x1="16" y1="13" x2="8" y2="13" />
					<line x1="16" y1="17" x2="8" y2="17" />
				</svg>
				<span class="text-xs font-semibold text-gray-800 truncate" :title="display_filename">
					{{ display_filename || __("Aucune pièce jointe") }}
				</span>
				<div v-if="has_file && doc_info.page_count > 0" class="flex items-center gap-0.5 shrink-0 bg-gray-100 rounded px-1 py-0.5">
					<button
						v-if="doc_info.page_count > 1"
						type="button"
						class="px-1 text-[11px] text-gray-600 hover:text-gray-900 disabled:opacity-30"
						:disabled="current_page <= 1 || loading_page"
						@click="prev_page"
					>‹</button>
					<span class="text-[10px] font-mono text-gray-600">p. {{ current_page }}/{{ doc_info.page_count }}</span>
					<button
						v-if="doc_info.page_count > 1"
						type="button"
						class="px-1 text-[11px] text-gray-600 hover:text-gray-900 disabled:opacity-30"
						:disabled="current_page >= doc_info.page_count || loading_page"
						@click="next_page"
					>›</button>
				</div>
			</div>

			<div class="flex items-center gap-1 shrink-0">
				<button
					type="button"
					class="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-1 rounded border transition"
					:class="show_boxes ? 'border-blue-200 bg-blue-50 text-blue-700' : 'border-gray-200 bg-white text-gray-600 hover:bg-gray-50'"
					:title="__('Afficher/masquer les zones OCR')"
					@click="show_boxes = !show_boxes"
				>
					<svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
						<path d="M3 7V5a2 2 0 0 1 2-2h2" />
						<path d="M17 3h2a2 2 0 0 1 2 2v2" />
						<path d="M21 17v2a2 2 0 0 1-2 2h-2" />
						<path d="M7 21H5a2 2 0 0 1-2-2v-2" />
					</svg>
					<span class="hidden xl:inline">Boxes</span>
				</button>
				<button
					type="button"
					class="p-1 rounded border transition"
					:class="show_labels ? 'border-blue-200 bg-blue-50 text-blue-700' : 'border-gray-200 bg-white text-gray-600 hover:bg-gray-50'"
					:title="__('Afficher/masquer les étiquettes')"
					@click="show_labels = !show_labels"
				>
					<svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
						<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z" />
						<line x1="7" y1="7" x2="7.01" y2="7" />
					</svg>
				</button>
				<div class="h-4 w-px bg-gray-200 mx-0.5"></div>
				<button type="button" class="p-1 rounded hover:bg-gray-100 text-gray-600" :title="__('Zoom arrière')" @click="zoom_out">−</button>
				<span class="text-[11px] font-mono text-gray-600 w-9 text-center">{{ display_zoom_pct }}%</span>
				<button type="button" class="p-1 rounded hover:bg-gray-100 text-gray-600" :title="__('Zoom avant')" @click="zoom_in">+</button>
				<button type="button" class="p-1 rounded hover:bg-gray-100 text-gray-600 text-[11px]" :title="__('Pivoter 90°')" @click="rotate_cw">↻</button>
				<button type="button" class="p-1 rounded hover:bg-gray-100 text-gray-600 text-[11px]" :title="__('Ajuster à la largeur')" @click="reset_view">⤢</button>
				<template v-if="!readonly">
					<div class="h-4 w-px bg-gray-200 mx-0.5"></div>
					<button
						type="button"
						class="inline-flex items-center gap-1 text-[11px] font-medium px-2 py-1 rounded border border-gray-200 bg-white text-gray-700 hover:bg-gray-50 disabled:opacity-50"
						:disabled="uploading"
						:title="__('Joindre ou remplacer le PDF / image')"
						@click="trigger_upload"
					>
						<span>{{ uploading ? "…" : has_file ? __("Remplacer") : __("Joindre") }}</span>
					</button>
				</template>
				<button
					v-if="has_file"
					type="button"
					class="p-1 rounded hover:bg-gray-100 text-gray-600 text-[11px]"
					:title="__('Ouvrir dans un nouvel onglet')"
					@click="open_external"
				>↗</button>
				<input
					ref="file_input_ref"
					type="file"
					class="hidden"
					accept=".pdf,.png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff"
					@change="on_file_chosen"
				/>
			</div>
		</div>

		<!-- Zone Filter Legend Strip -->
		<div class="bg-white border-b border-gray-200 px-3 py-1.5 flex items-center gap-2 overflow-x-auto text-[10.5px] font-medium shrink-0">
			<span class="text-gray-400 uppercase tracking-wider text-[9.5px] shrink-0">Zones:</span>
			<button
				v-for="z in ZONES"
				:key="z.id"
				type="button"
				class="px-1.5 py-0.5 rounded inline-flex items-center gap-1 shrink-0 transition"
				:class="
					filter_group === z.id
						? z.id === 'all'
							? 'bg-gray-900 text-white'
							: 'bg-gray-100 ring-1 ring-gray-400 text-gray-900'
						: 'text-gray-600 hover:bg-gray-100'
				"
				@click="filter_group = z.id"
			>
				<span v-if="z.dot" class="w-2 h-2 rounded-sm shrink-0" :style="{ background: z.dot }"></span>
				<span>{{ z.label }}</span>
			</button>
		</div>

		<!-- Scrollable Canvas -->
		<div
			ref="viewport_ref"
			class="flex-1 min-h-0 overflow-auto p-4 flex justify-center items-start"
			:class="{ 'cursor-grabbing': is_panning, 'cursor-grab': has_file && !fallback_iframe && !is_panning }"
			@mousedown="on_pointer_down"
		>
			<!-- Empty / Upload drop zone -->
			<div
				v-if="!has_file"
				class="w-full max-w-md my-auto border-2 border-dashed border-gray-300 bg-white/80 rounded-xl p-8 text-center flex flex-col items-center gap-3"
			>
				<div class="w-12 h-12 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center">
					<svg class="w-6 h-6" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8">
						<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
						<polyline points="17 8 12 3 7 8" />
						<line x1="12" y1="3" x2="12" y2="15" />
					</svg>
				</div>
				<div>
					<div class="text-sm font-semibold text-gray-800">{{ __("Déposez la facture scannée ici") }}</div>
					<div class="text-xs text-gray-500 mt-0.5">{{ __("PDF, PNG, JPG, TIF — aperçu interactif & zones OCR") }}</div>
				</div>
				<button
					v-if="!readonly"
					type="button"
					class="mt-1 px-3.5 py-2 text-xs font-medium rounded-md bg-[#2490ef] hover:bg-blue-600 text-white transition"
					:disabled="uploading"
					@click="trigger_upload"
				>
					{{ uploading ? __("Téléversement...") : __("Choisir un fichier") }}
				</button>
			</div>

			<!-- Loading -->
			<div v-else-if="loading_info || loading_page" class="my-auto text-xs text-gray-500 bg-white px-4 py-2.5 rounded-lg shadow-sm border border-gray-200">
				{{ __("Chargement de l'aperçu...") }}
			</div>

			<!-- Native iframe fallback for PDFs -->
			<iframe
				v-else-if="fallback_iframe && doc_info.kind === 'pdf'"
				:src="fileUrl"
				class="w-full h-full min-h-[480px] bg-white border border-gray-300 rounded shadow"
				title="Facture PDF"
			></iframe>

			<!-- Error -->
			<div v-else-if="viewer_error" class="my-auto text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg p-4 max-w-sm text-center">
				{{ viewer_error }}
			</div>

			<!-- Rendered PDF/Image stage + OCR Bounding Boxes -->
			<div
				v-else-if="current_src"
				class="relative shrink-0"
				:style="{ width: outer_w + 'px', height: outer_h + 'px' }"
			>
				<div
					class="absolute top-1/2 left-1/2 bg-white shadow-xl border border-gray-300 rounded-sm overflow-visible"
					:style="{
						width: stage_w + 'px',
						height: stage_h + 'px',
						transform: `translate(-50%, -50%) rotate(${rotation}deg)`,
						transformOrigin: 'center center',
					}"
				>
					<img
						:src="current_src"
						:alt="display_filename"
						class="block w-full h-full pointer-events-none"
						draggable="false"
						@load="on_img_load"
						@error="on_img_error"
					/>
					<div class="fa-bbox-layer">
						<div
							v-for="(b, idx) in visible_boxes"
							:key="`${b.field}-${idx}`"
							class="fa-bbox"
							:class="[`fa-grp-${b.group || 'doc'}`, { 'is-inside': b.inside, 'is-active': activeField === b.field }]"
							:style="box_style(b)"
							:title="b.label || b.field"
							@click.stop="emit('select-field', b.field)"
						>
							<span v-if="show_labels" class="fa-bbox-tag">{{ b.label || b.field }}</span>
						</div>
					</div>
				</div>
			</div>
		</div>

		<!-- Bottom Status Hint -->
		<div class="bg-white border-t border-gray-200 px-3 py-1.5 text-[11px] text-gray-500 flex items-center justify-between gap-2 shrink-0">
			<span class="truncate">
				{{ activeHint || __("Cliquez sur une zone surlignée pour inspecter son champ ERPNext et sa règle VLM.") }}
			</span>
			<span class="font-mono text-[10px] text-gray-400 shrink-0">
				<template v-if="img_natural_w">{{ img_natural_w }}×{{ img_natural_h }} • </template>TND (3 dec)
			</span>
		</div>
	</div>
</template>

<style scoped>
.fa-bbox-layer {
	position: absolute;
	inset: 0;
	pointer-events: none;
}

.fa-bbox {
	position: absolute;
	border: 2px solid;
	border-radius: 3px;
	pointer-events: auto;
	cursor: pointer;
	transition: box-shadow 0.15s ease, background-color 0.15s ease;
}

.fa-bbox:hover,
.fa-bbox.is-active {
	z-index: 30;
	box-shadow: 0 0 0 3px rgba(36, 144, 239, 0.35), 0 4px 12px rgba(15, 23, 42, 0.18);
}

.fa-bbox-tag {
	position: absolute;
	top: -17px;
	left: -2px;
	font-size: 9.5px;
	font-weight: 600;
	line-height: 1;
	padding: 3px 5px;
	border-radius: 3px 3px 3px 0;
	color: #fff;
	white-space: nowrap;
	pointer-events: none;
	box-shadow: 0 1px 2px rgba(0, 0, 0, 0.18);
}

.fa-bbox.is-inside .fa-bbox-tag {
	top: 1px;
	left: 1px;
	border-radius: 2px;
}

.fa-grp-doc { border-color: #2563eb; background: rgba(37, 99, 235, 0.10); }
.fa-grp-doc .fa-bbox-tag { background: #2563eb; }
.fa-grp-doc.is-active, .fa-grp-doc:hover { background: rgba(37, 99, 235, 0.22); }

.fa-grp-supplier { border-color: #7c3aed; background: rgba(124, 58, 237, 0.10); }
.fa-grp-supplier .fa-bbox-tag { background: #7c3aed; }
.fa-grp-supplier.is-active, .fa-grp-supplier:hover { background: rgba(124, 58, 237, 0.22); }

.fa-grp-client { border-color: #0891b2; background: rgba(8, 145, 178, 0.10); }
.fa-grp-client .fa-bbox-tag { background: #0891b2; }
.fa-grp-client.is-active, .fa-grp-client:hover { background: rgba(8, 145, 178, 0.22); }

.fa-grp-items { border-color: #d97706; background: rgba(217, 119, 6, 0.08); }
.fa-grp-items .fa-bbox-tag { background: #d97706; }
.fa-grp-items.is-active, .fa-grp-items:hover { background: rgba(217, 119, 6, 0.20); }

.fa-grp-tax { border-color: #059669; background: rgba(5, 150, 105, 0.10); }
.fa-grp-tax .fa-bbox-tag { background: #059669; }
.fa-grp-tax.is-active, .fa-grp-tax:hover { background: rgba(5, 150, 105, 0.22); }

.fa-grp-totals { border-color: #dc2626; background: rgba(220, 38, 38, 0.09); }
.fa-grp-totals .fa-bbox-tag { background: #dc2626; }
.fa-grp-totals.is-active, .fa-grp-totals:hover { background: rgba(220, 38, 38, 0.20); }
</style>

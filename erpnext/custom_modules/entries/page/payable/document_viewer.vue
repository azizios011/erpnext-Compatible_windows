<!-- Scanned document viewer shared by the payable and receivable islands
     (identical copies: toolchain rule, bd3ffc3cab).
     Supports PDFs (multi-page PyMuPDF rendering with native iframe fallback)
     and images with click-and-drag pan, zoom, fit-to-width, 90° rotation,
     and page navigation. -->
<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	url: { type: String, default: "" },
	sourceDoctype: { type: String, default: "" },
	sourceName: { type: String, default: "" },
	collapsible: { type: Boolean, default: true },
});

const emit = defineEmits(["open-source", "close"]);

const METHOD = "erpnext.custom_modules.entries.api";
const MIN_ZOOM = 25;
const MAX_ZOOM = 300;

const loading_info = ref(false);
const loading_page = ref(false);
const viewer_error = ref("");
const fallback_iframe = ref(false);

const doc_info = ref({
	url: "",
	kind: "none",
	page_count: 0,
	filename: "",
});

const current_page = ref(1);
const current_src = ref("");
const img_natural_w = ref(0);
const img_natural_h = ref(0);

const fit_mode = ref(true);
const zoom_pct = ref(100);
const rotation = ref(0);

const viewport_ref = ref(null);
const viewport_w = ref(0);
const is_panning = ref(false);

let pan_state = { x: 0, y: 0, left: 0, top: 0 };
let load_seq = 0;
let page_seq = 0;
let resize_observer = null;
const page_cache = new Map();

const is_pdf_ext = (u) => String(u || "").toLowerCase().split("?")[0].endsWith(".pdf");

const effective_url = computed(() => doc_info.value.url || props.url || "");
const display_filename = computed(() => {
	if (doc_info.value.filename) return doc_info.value.filename;
	const clean = String(props.url || "").split("?")[0];
	return clean.split("/").pop() || __("Pièce source");
});

const is_sideways = computed(() => Math.abs(rotation.value) % 180 !== 0);

const effective_scale = computed(() => {
	if (!img_natural_w.value || !img_natural_h.value) return 1;
	if (!fit_mode.value) return zoom_pct.value / 100;
	const avail_w = Math.max(200, (viewport_w.value || 520) - 36);
	const base_w = is_sideways.value ? img_natural_h.value : img_natural_w.value;
	if (!base_w) return 1;
	return Math.min(1.5, Math.max(0.25, avail_w / base_w));
});

const display_zoom_pct = computed(() => Math.round(effective_scale.value * 100));

const target_w = computed(() => Math.max(1, Math.round((img_natural_w.value || 800) * effective_scale.value)));
const target_h = computed(() => Math.max(1, Math.round((img_natural_h.value || 1000) * effective_scale.value)));

const stage_box_style = computed(() => {
	if (!img_natural_w.value || !img_natural_h.value) return {};
	const w = is_sideways.value ? target_h.value : target_w.value;
	const h = is_sideways.value ? target_w.value : target_h.value;
	return {
		width: `${w}px`,
		height: `${h}px`,
	};
});

const image_transform_style = computed(() => ({
	width: `${target_w.value}px`,
	height: `${target_h.value}px`,
	transform: `translate(-50%, -50%) rotate(${rotation.value}deg)`,
}));

const show_page_nav = computed(
	() => !fallback_iframe.value && doc_info.value.kind === "pdf" && doc_info.value.page_count > 0
);
const show_image_controls = computed(
	() => !fallback_iframe.value && (doc_info.value.kind === "image" || (doc_info.value.kind === "pdf" && doc_info.value.page_count > 0))
);

async function load_pdf_page(page_num) {
	const target = Math.max(1, Math.min(page_num, doc_info.value.page_count || 1));
	const cache_key = `${props.sourceDoctype}:${props.sourceName}:${effective_url.value}:${target}`;
	current_page.value = target;

	if (page_cache.has(cache_key)) {
		const cached = page_cache.get(cache_key);
		current_src.value = cached.data_url;
		img_natural_w.value = cached.width || img_natural_w.value;
		img_natural_h.value = cached.height || img_natural_h.value;
		return;
	}

	const seq = ++page_seq;
	loading_page.value = true;
	viewer_error.value = "";
	try {
		const res = await frappe.xcall(`${METHOD}.render_source_pdf_page`, {
			source_doctype: props.sourceDoctype,
			source_name: props.sourceName,
			page: target,
			dpi: 160,
		});
		if (seq !== page_seq) return;
		if (res?.data_url) {
			page_cache.set(cache_key, {
				data_url: res.data_url,
				width: res.width || 0,
				height: res.height || 0,
			});
			current_src.value = res.data_url;
			if (res.width) img_natural_w.value = res.width;
			if (res.height) img_natural_h.value = res.height;
		} else {
			fallback_iframe.value = true;
		}
	} catch (_err) {
		if (seq !== page_seq) return;
		fallback_iframe.value = true;
	} finally {
		if (seq === page_seq) loading_page.value = false;
	}
}

async function init_viewer() {
	const seq = ++load_seq;
	loading_info.value = false;
	loading_page.value = false;
	viewer_error.value = "";
	fallback_iframe.value = false;
	current_src.value = "";
	current_page.value = 1;
	img_natural_w.value = 0;
	img_natural_h.value = 0;
	fit_mode.value = true;
	zoom_pct.value = 100;
	rotation.value = 0;
	doc_info.value = { url: props.url || "", kind: "none", page_count: 0, filename: "" };

	if (!props.url) return;

	if (!props.sourceDoctype || !props.sourceName) {
		if (is_pdf_ext(props.url)) {
			doc_info.value = { url: props.url, kind: "pdf", page_count: 0, filename: "" };
			fallback_iframe.value = true;
		} else {
			doc_info.value = { url: props.url, kind: "image", page_count: 1, filename: "" };
			current_src.value = props.url;
		}
		return;
	}

	loading_info.value = true;
	try {
		const info = await frappe.xcall(`${METHOD}.get_source_attachment_info`, {
			source_doctype: props.sourceDoctype,
			source_name: props.sourceName,
		});
		if (seq !== load_seq) return;
		doc_info.value = info || { url: props.url, kind: "other", page_count: 0, filename: "" };

		if (doc_info.value.kind === "pdf") {
			if (doc_info.value.page_count > 0) {
				await load_pdf_page(1);
			} else {
				fallback_iframe.value = true;
			}
		} else if (doc_info.value.kind === "image") {
			current_src.value = doc_info.value.url || props.url;
		}
	} catch (_err) {
		if (seq !== load_seq) return;
		if (is_pdf_ext(props.url)) {
			doc_info.value = { url: props.url, kind: "pdf", page_count: 0, filename: "" };
			fallback_iframe.value = true;
		} else {
			doc_info.value = { url: props.url, kind: "image", page_count: 1, filename: "" };
			current_src.value = props.url;
		}
	} finally {
		if (seq === load_seq) loading_info.value = false;
	}
}

function on_img_load(event) {
	const img = event?.target;
	if (!img) return;
	if (img.naturalWidth) img_natural_w.value = img.naturalWidth;
	if (img.naturalHeight) img_natural_h.value = img.naturalHeight;
}

function zoom_step(delta) {
	const base = fit_mode.value ? display_zoom_pct.value : zoom_pct.value;
	fit_mode.value = false;
	zoom_pct.value = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Math.round((base + delta) / 5) * 5));
}

function reset_fit() {
	fit_mode.value = true;
	if (viewport_ref.value) {
		viewport_ref.value.scrollTop = 0;
		viewport_ref.value.scrollLeft = 0;
	}
}

function set_zoom_100() {
	fit_mode.value = false;
	zoom_pct.value = 100;
}

function rotate_by(deg) {
	rotation.value = (rotation.value + deg + 360) % 360;
}

function prev_page() {
	if (current_page.value > 1) load_pdf_page(current_page.value - 1);
}

function next_page() {
	if (current_page.value < doc_info.value.page_count) load_pdf_page(current_page.value + 1);
}

function on_wheel(event) {
	if (!(event.ctrlKey || event.metaKey)) return;
	if (!show_image_controls.value) return;
	event.preventDefault();
	zoom_step(event.deltaY < 0 ? 15 : -15);
}

function on_pan_move(event) {
	if (!is_panning.value || !viewport_ref.value) return;
	const dx = event.clientX - pan_state.x;
	const dy = event.clientY - pan_state.y;
	viewport_ref.value.scrollLeft = pan_state.left - dx;
	viewport_ref.value.scrollTop = pan_state.top - dy;
}

function on_pan_end() {
	if (!is_panning.value) return;
	is_panning.value = false;
	window.removeEventListener("mousemove", on_pan_move);
	window.removeEventListener("mouseup", on_pan_end);
}

function on_pan_start(event) {
	if (event.button !== 0 || !show_image_controls.value || !viewport_ref.value) return;
	event.preventDefault();
	is_panning.value = true;
	pan_state = {
		x: event.clientX,
		y: event.clientY,
		left: viewport_ref.value.scrollLeft,
		top: viewport_ref.value.scrollTop,
	};
	window.addEventListener("mousemove", on_pan_move);
	window.addEventListener("mouseup", on_pan_end);
}

function measure_viewport() {
	if (viewport_ref.value) {
		viewport_w.value = viewport_ref.value.clientWidth;
	}
}

onMounted(() => {
	measure_viewport();
	if (typeof ResizeObserver !== "undefined" && viewport_ref.value) {
		resize_observer = new ResizeObserver(() => measure_viewport());
		resize_observer.observe(viewport_ref.value);
	}
});

onUnmounted(() => {
	on_pan_end();
	if (resize_observer) {
		resize_observer.disconnect();
		resize_observer = null;
	}
});

watch(
	() => [props.url, props.sourceDoctype, props.sourceName],
	() => init_viewer(),
	{ immediate: true }
);
</script>

<template>
	<div class="flex h-full flex-col overflow-hidden bg-[#eef0f3]">
		<!-- Viewer Toolbar -->
		<div class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#d1d8dd] bg-white px-3 py-2">
			<!-- Left: File / Source badge -->
			<div class="flex min-w-0 items-center gap-2">
				<span class="flex size-6 shrink-0 items-center justify-center rounded border border-[#e2e6ea] bg-[#f4f5f7] text-[#525c68]">
					<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
						<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
						<polyline points="14 2 14 8 20 8" />
					</svg>
				</span>
				<div class="min-w-0">
					<div class="truncate text-[12px] font-semibold text-[#1f272e]" :title="display_filename">
						{{ display_filename }}
					</div>
					<button
						v-if="sourceDoctype && sourceName"
						type="button"
						class="block truncate text-[11px] font-medium text-[#2490ef] hover:underline"
						@click="emit('open-source')"
					>
						{{ __(sourceDoctype) }} · {{ sourceName }}
					</button>
				</div>
			</div>

			<!-- Center/Right: Navigation + Zoom + Rotate + External + Collapse -->
			<div class="flex flex-wrap items-center gap-1.5">
				<!-- PDF Page Navigation -->
				<div v-if="show_page_nav" class="inline-flex items-center rounded border border-[#d1d8dd] bg-[#f8f9fa]">
					<button
						type="button"
						class="inline-flex h-7 w-7 items-center justify-center text-[#36414c] transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-40"
						:disabled="current_page <= 1 || loading_page"
						:title="__('Page précédente')"
						@click="prev_page"
					>
						<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<path d="m15 18-6-6 6-6" />
						</svg>
					</button>
					<span class="border-x border-[#e2e6ea] px-2 font-mono text-[11px] font-semibold text-[#1f272e]">
						{{ current_page }} / {{ doc_info.page_count }}
					</span>
					<button
						type="button"
						class="inline-flex h-7 w-7 items-center justify-center text-[#36414c] transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-40"
						:disabled="current_page >= doc_info.page_count || loading_page"
						:title="__('Page suivante')"
						@click="next_page"
					>
						<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
							<path d="m9 18 6-6-6-6" />
						</svg>
					</button>
				</div>

				<!-- Zoom & Rotate Controls -->
				<template v-if="show_image_controls">
					<div class="inline-flex items-center rounded border border-[#d1d8dd] bg-[#f8f9fa]">
						<button
							type="button"
							class="inline-flex h-7 w-7 items-center justify-center text-[13px] font-bold text-[#36414c] transition-colors hover:bg-white disabled:opacity-40"
							:disabled="display_zoom_pct <= MIN_ZOOM"
							:title="__('Zoom arrière')"
							@click="zoom_step(-20)"
						>
							−
						</button>
						<button
							type="button"
							class="h-7 border-x border-[#e2e6ea] px-2 font-mono text-[11px] font-semibold text-[#1f272e] transition-colors hover:bg-white"
							:title="__('Cliquer pour taille 100%')"
							@click="fit_mode ? set_zoom_100() : reset_fit()"
						>
							{{ display_zoom_pct }}%
						</button>
						<button
							type="button"
							class="inline-flex h-7 w-7 items-center justify-center text-[13px] font-bold text-[#36414c] transition-colors hover:bg-white disabled:opacity-40"
							:disabled="display_zoom_pct >= MAX_ZOOM"
							:title="__('Zoom avant')"
							@click="zoom_step(20)"
						>
							+
						</button>
					</div>

					<button
						type="button"
						class="h-7 rounded border px-2 text-[11px] font-medium transition-colors"
						:class="fit_mode ? 'border-[#2490ef] bg-[#eef6fe] text-[#1474cc]' : 'border-[#d1d8dd] bg-[#f8f9fa] text-[#36414c] hover:bg-white'"
						:title="__('Ajuster à la largeur')"
						@click="reset_fit"
					>
						{{ __("Ajuster") }}
					</button>

					<div class="inline-flex items-center rounded border border-[#d1d8dd] bg-[#f8f9fa]">
						<button
							type="button"
							class="inline-flex h-7 w-7 items-center justify-center text-[#36414c] transition-colors hover:bg-white"
							:title="__('Pivoter à gauche (-90°)')"
							@click="rotate_by(-90)"
						>
							<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
								<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
								<path d="M3 3v5h5" />
							</svg>
						</button>
						<button
							type="button"
							class="inline-flex h-7 w-7 items-center justify-center border-l border-[#e2e6ea] text-[#36414c] transition-colors hover:bg-white"
							:title="__('Pivoter à droite (+90°)')"
							@click="rotate_by(90)"
						>
							<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
								<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8" />
								<path d="M21 3v5h-5" />
							</svg>
						</button>
					</div>
				</template>

				<!-- Open original in new tab -->
				<a
					v-if="effective_url"
					:href="effective_url"
					target="_blank"
					rel="noopener noreferrer"
					class="inline-flex h-7 w-7 items-center justify-center rounded border border-[#d1d8dd] bg-[#f8f9fa] text-[#36414c] transition-colors hover:bg-white hover:text-[#2490ef]"
					:title="__('Ouvrir dans un nouvel onglet')"
				>
					<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
						<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
						<polyline points="15 3 21 3 21 9" />
						<line x1="10" y1="14" x2="21" y2="3" />
					</svg>
				</a>

				<!-- Collapse / Hide split pane -->
				<button
					v-if="collapsible"
					type="button"
					class="inline-flex h-7 w-7 items-center justify-center rounded border border-[#d1d8dd] bg-[#f8f9fa] text-[#525c68] transition-colors hover:bg-white hover:text-[#1f272e]"
					:title="__('Masquer la pièce jointe')"
					@click="emit('close')"
				>
					<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
						<line x1="18" y1="6" x2="6" y2="18" />
						<line x1="6" y1="6" x2="18" y2="18" />
					</svg>
				</button>
			</div>
		</div>

		<!-- Viewport Canvas -->
		<div
			ref="viewport_ref"
			class="relative flex-1 overflow-auto select-none"
			:class="show_image_controls ? (is_panning ? 'cursor-grabbing' : 'cursor-grab') : ''"
			@mousedown="on_pan_start"
			@wheel="on_wheel"
		>
			<!-- Initial metadata loader -->
			<div v-if="loading_info" class="flex h-full items-center justify-center p-6">
				<div class="flex flex-col items-center gap-2 text-[12px] text-[#525c68]">
					<div class="size-6 animate-spin rounded-full border-2 border-[#d1d8dd] border-t-[#2490ef]" />
					<span>{{ __("Chargement de la pièce...") }}</span>
				</div>
			</div>

			<!-- Native PDF iframe fallback -->
			<iframe
				v-else-if="fallback_iframe && effective_url"
				:src="effective_url"
				class="h-full w-full border-0 bg-white"
			></iframe>

			<!-- Interactive Pan/Zoom/Rotate Canvas (Image or PyMuPDF rendered PDF page) -->
			<div
				v-else-if="current_src"
				class="flex min-h-full min-w-full items-center justify-center p-4"
			>
				<div
					class="relative shrink-0 overflow-hidden rounded-[2px] bg-white shadow-[0_2px_10px_rgba(0,0,0,0.16)]"
					:style="stage_box_style"
				>
					<img
						:src="current_src"
						:alt="display_filename"
						draggable="false"
						class="absolute left-1/2 top-1/2 max-w-none select-none"
						:style="image_transform_style"
						@load="on_img_load"
					/>
					<div
						v-if="loading_page"
						class="absolute inset-0 flex items-center justify-center bg-white/70 backdrop-blur-[1px]"
					>
						<div class="size-6 animate-spin rounded-full border-2 border-[#d1d8dd] border-t-[#2490ef]" />
					</div>
				</div>
			</div>

			<!-- Non-previewable file fallback -->
			<div v-else-if="effective_url" class="flex h-full items-center justify-center p-6">
				<div class="max-w-xs rounded-md border border-[#d1d8dd] bg-white p-5 text-center shadow-xs">
					<p class="text-[13px] font-semibold text-[#1f272e]">{{ display_filename }}</p>
					<p class="mt-1 text-[12px] text-[#68717a]">
						{{ __("Aperçu intégré indisponible pour ce format.") }}
					</p>
					<a
						:href="effective_url"
						target="_blank"
						rel="noopener noreferrer"
						class="mt-3 inline-flex items-center gap-1.5 rounded bg-[#2490ef] px-3 py-1.5 text-[12px] font-medium text-white hover:bg-[#1a7fd8]"
					>
						{{ __("Ouvrir le fichier") }}
					</a>
				</div>
			</div>
		</div>

		<!-- Subtle Hint Footer -->
		<div
			v-if="show_image_controls"
			class="flex shrink-0 items-center justify-between border-t border-[#d1d8dd] bg-[#f8f9fa] px-3 py-1 text-[11px] text-[#68717a]"
		>
			<span>{{ __("Glisser pour déplacer · Ctrl + molette pour zoomer") }}</span>
			<span v-if="rotation" class="font-mono">{{ rotation }}°</span>
		</div>
	</div>
</template>

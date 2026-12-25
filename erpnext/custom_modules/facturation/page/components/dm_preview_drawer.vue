<!-- Shared right-side Frappe Jinja HTML/PDF & XLSX preview drawer for
     Déclaration Mensuelle (Facturation, Entries, and Reports Recap). -->
<script setup>
import { ref } from "vue";

const props = defineProps({
	open: { type: Boolean, default: false },
	title: { type: String, default: "Aperçu Déclaration Mensuelle" },
	engine: { type: String, default: "" },
	filename: { type: String, default: "declaration.pdf" },
	loading: { type: Boolean, default: false },
	exporting: { type: Boolean, default: false },
	error: { type: String, default: "" },
	pdfWarning: { type: String, default: "" },
	html: { type: String, default: "" },
	pdfUrl: { type: String, default: "" },
	view: { type: String, default: "html" },
	showXlsx: { type: Boolean, default: true },
});

const emit = defineEmits(["close", "refresh", "export-xlsx", "update:view"]);
const iframe_ref = ref(null);
const __ = window.__ || ((s) => s);

function download_pdf() {
	if (!props.pdfUrl) return;
	const a = document.createElement("a");
	a.href = props.pdfUrl;
	a.download = props.filename;
	document.body.appendChild(a);
	a.click();
	a.remove();
}

function print_html() {
	iframe_ref.value?.contentWindow?.print?.();
}
</script>

<template>
	<div v-if="open" class="fixed inset-0 z-[1050] flex justify-end">
		<div class="fixed inset-0 bg-slate-900/35 backdrop-blur-[1px]" @click="emit('close')"></div>
		<aside class="relative z-10 flex h-full w-full max-w-[900px] flex-col border-l border-gray-300 bg-white shadow-2xl">
			<div class="flex shrink-0 items-center justify-between gap-2 border-b border-gray-200 bg-white px-4 py-3">
				<div class="min-w-0">
					<div class="truncate text-sm font-semibold text-gray-900">{{ title }}</div>
					<div class="truncate text-[11px] text-gray-500">{{ engine || filename }}</div>
				</div>
				<div class="flex shrink-0 items-center gap-1.5">
					<button
						type="button"
						class="rounded border px-2 py-1 text-[11px] font-medium"
						:class="view === 'pdf' ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-200 bg-white text-gray-700'"
						@click="emit('update:view', 'pdf')"
					>
						PDF
					</button>
					<button
						type="button"
						class="rounded border px-2 py-1 text-[11px] font-medium"
						:class="view === 'html' ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-200 bg-white text-gray-700'"
						@click="emit('update:view', 'html')"
					>
						HTML
					</button>
					<button
						type="button"
						class="rounded border border-gray-200 bg-white px-2 py-1 text-xs font-medium text-gray-700 hover:bg-gray-50"
						:disabled="loading"
						@click="emit('refresh')"
					>
						{{ __("Actualiser") }}
					</button>
					<button
						v-if="showXlsx"
						type="button"
						class="rounded border border-emerald-600 bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
						:disabled="exporting"
						@click="emit('export-xlsx')"
					>
						{{ exporting ? __("Export…") : __("XLSX") }}
					</button>
					<button
						v-if="pdfUrl"
						type="button"
						class="rounded bg-[#2490ef] px-2.5 py-1 text-xs font-medium text-white hover:bg-blue-600"
						@click="download_pdf"
					>
						{{ __("Télécharger") }}
					</button>
					<button
						v-else-if="html"
						type="button"
						class="rounded bg-[#2490ef] px-2.5 py-1 text-xs font-medium text-white hover:bg-blue-600"
						@click="print_html"
					>
						{{ __("Imprimer / PDF") }}
					</button>
					<button
						type="button"
						class="rounded p-1.5 text-sm leading-none text-gray-500 hover:bg-gray-100"
						@click="emit('close')"
					>
						✕
					</button>
				</div>
			</div>
			<div class="flex min-h-0 flex-1 flex-col gap-2 bg-[#e5e7eb] p-3">
				<div
					v-if="pdfWarning && !loading && !error"
					class="shrink-0 rounded-md border border-amber-200 bg-amber-50 px-3 py-1.5 text-[11px] text-amber-800"
				>
					{{ __("Mode HTML actif (moteur PDF Chromium indisponible) : ") }}{{ pdfWarning }}
				</div>
				<div v-if="loading" class="m-auto rounded-lg border border-gray-200 bg-white px-5 py-3 text-xs text-gray-600 shadow-sm">
					{{ __("Génération de l'aperçu...") }}
				</div>
				<div v-else-if="error" class="m-auto max-w-md rounded-lg border border-red-200 bg-red-50 p-4 text-xs text-red-700">
					{{ error }}
				</div>
				<iframe
					v-else-if="view === 'pdf' && pdfUrl"
					:src="pdfUrl"
					class="h-full w-full rounded-md border border-gray-300 bg-white shadow"
					:title="title"
				></iframe>
				<iframe
					v-else-if="html"
					ref="iframe_ref"
					:srcdoc="html"
					class="h-full w-full rounded-md border border-gray-300 bg-white shadow"
					:title="title"
				></iframe>
			</div>
		</aside>
	</div>
</template>

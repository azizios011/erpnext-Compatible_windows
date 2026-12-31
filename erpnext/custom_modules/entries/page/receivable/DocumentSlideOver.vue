<script setup>
import { onMounted, onUnmounted } from "vue";
import DocumentViewer from "./document_viewer.vue";

const __ = window.__ || ((s) => s);

const props = defineProps({
	open: { type: Boolean, default: false },
	url: { type: String, default: "" },
	sourceDoctype: { type: String, default: "" },
	sourceName: { type: String, default: "" },
	filename: { type: String, default: "" },
});

const emit = defineEmits(["close", "open-source"]);

function on_keydown(e) {
	if (e.key === "Escape" && props.open) emit("close");
}

onMounted(() => window.addEventListener("keydown", on_keydown));
onUnmounted(() => window.removeEventListener("keydown", on_keydown));
</script>

<template>
	<div v-if="open" class="fixed inset-0 z-[1050] flex justify-end">
		<!-- Backdrop: closes panel when clicking outside -->
		<div class="fixed inset-0 bg-slate-900/35 backdrop-blur-[1px]" @click="emit('close')"></div>
		<aside class="relative z-10 flex h-full w-full max-w-[780px] flex-col border-l border-slate-300 bg-white shadow-2xl">
			<div class="flex shrink-0 items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2.5">
				<div class="min-w-0">
					<div class="truncate text-sm font-semibold text-slate-900">
						{{ filename || __("Document joint") }}
					</div>
					<div v-if="sourceDoctype && sourceName" class="truncate text-[11px] text-slate-500">
						{{ __(sourceDoctype) }} · {{ sourceName }}
					</div>
				</div>
				<button
					type="button"
					class="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
					:title="__('Fermer')"
					@click="emit('close')"
				>
					✕
				</button>
			</div>
			<div class="min-h-0 flex-1 bg-slate-100">
				<DocumentViewer
					:url="url"
					:source-doctype="sourceDoctype"
					:source-name="sourceName"
					:collapsible="false"
					@open-source="emit('open-source')"
					@close="emit('close')"
				/>
			</div>
		</aside>
	</div>
</template>

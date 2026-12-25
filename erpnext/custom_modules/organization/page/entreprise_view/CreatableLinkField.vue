<script setup>
import { computed, inject } from "vue";
import { Link } from "@framework/ui";
import { LinkTitlesKey } from "@framework/ui/FormLayout";

const props = defineProps({
	modelValue: { type: [String, Number, null], default: null },
	field: { type: Object, required: true },
	doc: { type: Object, default: null },
});
const emit = defineEmits(["update:modelValue", "change"]);

const titles = inject(LinkTitlesKey, null);
const quickCreate = inject("axeane:quick_create", null);

const title = computed(() =>
	props.modelValue ? titles?.value?.[`${props.field.options}::${props.modelValue}`] : undefined
);

const value = computed({
	get: () => props.modelValue ?? null,
	set: (v) => {
		emit("update:modelValue", v);
		emit("change", v);
	},
});

const can_quick_create = computed(() => Boolean(quickCreate && props.field?.options && !props.field?.readOnly));

function clear_value() {
	value.value = null;
}

function open_create(query = "") {
	if (!can_quick_create.value) return;
	quickCreate({
		doctype: props.field.options,
		fieldname: props.field.fieldname,
		query: typeof query === "string" ? query : "",
	});
}
</script>

<template>
	<Link
		v-model="value"
		:doctype="field.options ?? ''"
		:filters="field.filters"
		:label="field.label"
		:description="field.description"
		:placeholder="field.placeholder"
		:required="field.reqd"
		:disabled="field.readOnly"
		:title="title"
		:creatable="can_quick_create"
		@create="open_create"
	>
		<template #suffix>
			<button
				v-if="!field.readOnly && value"
				type="button"
				:aria-label="__('Effacer')"
				class="hidden size-4 place-items-center rounded text-ink-gray-5 hover:bg-surface-gray-3 hover:text-ink-gray-7 group-hover:grid group-focus-within:grid"
				@click.stop="clear_value"
				@pointerdown.stop
			>
				<span class="lucide-x size-3.5" />
			</button>
			<button
				v-if="can_quick_create"
				type="button"
				:title="__('Créer {0}', [__(field.options)])"
				:aria-label="__('Créer {0}', [__(field.options)])"
				class="grid size-5 place-items-center rounded text-ink-gray-5 hover:bg-surface-gray-3 hover:text-ink-gray-9"
				@click.stop="open_create('')"
				@pointerdown.stop
			>
				<span class="lucide-plus size-3.5" />
			</button>
		</template>

		<template #item-create="{ query }">
			<div class="flex items-center gap-1.5 text-ink-blue-6">
				<span class="lucide-plus size-3.5 shrink-0" />
				<span class="truncate">
					{{ __("Créer") }}
					<span v-if="query" class="font-medium">{{ query }}</span>
					<span v-else>{{ __(field.options) }}</span>
				</span>
			</div>
		</template>
	</Link>
</template>

<script setup>
import MasterDataIsland from "./MasterDataIsland.vue";

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);
</script>

<template>
	<MasterDataIsland
		doctype="Forme Juridique"
		page-route="forme-juridique-view"
		:route="route"
		:query="query"
		@title="emit('title', $event)"
	/>
</template>

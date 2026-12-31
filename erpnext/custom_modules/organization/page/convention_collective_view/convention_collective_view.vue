<script setup>
import MasterDataIsland from "../forme_juridique_view/MasterDataIsland.vue";

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);
</script>

<template>
	<MasterDataIsland
		doctype="Convention Collective"
		page-route="convention-collective-view"
		:route="route"
		:query="query"
		@title="emit('title', $event)"
	/>
</template>

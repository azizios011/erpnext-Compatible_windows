<script setup>
import AccountEntityIsland from "../../components/AccountEntityIsland.vue";

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);
</script>

<template>
	<AccountEntityIsland
		entity-type="Fournisseur"
		:route="route"
		:query="query"
		@title="emit('title', $event)"
	/>
</template>

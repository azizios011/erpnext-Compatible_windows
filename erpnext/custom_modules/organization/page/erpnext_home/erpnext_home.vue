<script setup>
import { computed, onMounted } from "vue";
import { Badge, Button } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__ || ((s) => s);

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const userName = computed(() => {
	return frappe?.session?.user_fullname || frappe?.session?.user || __("User");
});

const blockedModules = computed(() => {
	return new Set(frappe?.boot?.user?.block_modules || []);
});

const MODULES = [
	{
		module: "Organization",
		title: "Organization",
		description: "Companies, chart of accounts, clients, suppliers, tax models, and Axeane Bridge.",
		route: "/desk/organization",
		badge: "Core",
	},
	{
		module: "Facturation",
		title: "Facturation",
		description: "Invoices, withholding certificates (RS), statements, and print formats.",
		route: "/desk/facturation",
		badge: "Billing",
	},
	{
		module: "Entries",
		title: "Entries",
		description: "Receivable, payable, treasury, and fiscal declaration entries.",
		route: "/desk/entries",
		badge: "Ledger",
	},
	{
		module: "Bank Reconciliation",
		title: "Bank Reconciliation",
		description: "Bank statements, clearance summaries, rules, and manual reconciliation.",
		route: "/desk/bank-reconciliation",
		badge: "Bank",
	},
	{
		module: "Reports",
		title: "Reports",
		description: "Financial statements, monthly declarations, and general ledger reports.",
		route: "/desk/reports",
		badge: "Reports",
	},
];

const visibleModules = computed(() => {
	return MODULES.filter((m) => !blockedModules.value.has(m.module));
});

function openRoute(route) {
	window.location.href = route;
}

onMounted(() => {
	emit("title", __("ERPNext Home"));
});
</script>

<template>
	<div class="erp-home-island">
		<div class="erp-home-header">
			<div>
				<h1 class="erp-home-title">{{ __("Welcome back, {0}", [userName]) }}</h1>
				<p class="erp-home-subtitle">
					{{ __("Accounting & ERPNext custom modules available for your account.") }}
				</p>
			</div>
			<Badge :label="`${visibleModules.length} ${visibleModules.length === 1 ? 'Module' : 'Modules'}`" theme="blue" />
		</div>

		<div v-if="visibleModules.length" class="erp-home-grid">
			<div
				v-for="item in visibleModules"
				:key="item.module"
				class="erp-home-card"
				@click="openRoute(item.route)"
			>
				<div class="erp-home-card-top">
					<h2 class="erp-home-card-title">{{ __(item.title) }}</h2>
					<Badge :label="__(item.badge)" theme="gray" />
				</div>
				<p class="erp-home-card-desc">{{ __(item.description) }}</p>
				<div class="erp-home-card-foot">
					<Button variant="subtle" size="sm" @click.stop="openRoute(item.route)">
						{{ __("Open") }}
					</Button>
				</div>
			</div>
		</div>

		<div v-else class="erp-home-empty">
			<h2 class="erp-home-card-title">{{ __("No modules assigned yet") }}</h2>
			<p class="erp-home-card-desc">
				{{ __("Ask your administrator to enable ERPNext modules on your AR Employee record.") }}
			</p>
		</div>
	</div>
</template>

<style scoped>
.erp-home-island {
	width: 100%;
	max-width: 1120px;
	margin: 0 auto;
	padding: 28px 24px;
	color: var(--text-color);
}
.erp-home-header {
	display: flex;
	align-items: flex-start;
	justify-content: space-between;
	gap: 16px;
	margin-bottom: 24px;
}
.erp-home-title {
	font-size: 24px;
	font-weight: 700;
	margin: 0 0 6px;
	color: var(--heading-color, var(--text-color));
}
.erp-home-subtitle {
	font-size: 14px;
	margin: 0;
	color: var(--text-muted);
}
.erp-home-grid {
	display: grid;
	grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
	gap: 16px;
}
.erp-home-card {
	display: flex;
	flex-direction: column;
	gap: 10px;
	padding: 18px 20px;
	border-radius: 12px;
	border: 1px solid var(--border-color);
	background: var(--card-bg, var(--fg-color));
	cursor: pointer;
	transition: border-color 0.15s ease, transform 0.15s ease;
}
.erp-home-card:hover {
	border-color: var(--primary);
	transform: translateY(-2px);
}
.erp-home-card-top {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
}
.erp-home-card-title {
	font-size: 16px;
	font-weight: 600;
	margin: 0;
	color: var(--heading-color, var(--text-color));
}
.erp-home-card-desc {
	font-size: 13px;
	line-height: 1.5;
	margin: 0;
	color: var(--text-muted);
	flex: 1;
}
.erp-home-card-foot {
	display: flex;
	justify-content: flex-end;
	margin-top: 4px;
}
.erp-home-empty {
	border: 1px dashed var(--border-color);
	border-radius: 12px;
	padding: 36px 24px;
	text-align: center;
	background: var(--card-bg, var(--fg-color));
}
</style>

<script setup>
import { computed, onMounted, ref } from "vue";
import { Badge, Button } from "frappe-ui";

const frappe = window.frappe;
const __ = window.__ || ((s) => s);

defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

const loading = ref(true);
const error = ref("");
const activeTab = ref("overview");
const payload = ref({
	context: {
		has_context: false,
		entreprise: "",
		entreprise_label: "",
		exercice: "",
		exercice_label: "",
	},
	modules: [],
});

const userName = computed(() => {
	return frappe?.session?.user_fullname || frappe?.session?.user || __("User");
});

const modules = computed(() => payload.value.modules || []);
const ctx = computed(() => payload.value.context || {});

const modByKey = computed(() => {
	const map = {};
	for (const m of modules.value) {
		map[m.module] = m;
	}
	return map;
});

const activeModule = computed(() => {
	if (activeTab.value === "overview") return null;
	return modByKey.value[activeTab.value] || null;
});

const facturation = computed(() => modByKey.value["Facturation"] || null);
const entries = computed(() => modByKey.value["Entries"] || null);
const bank = computed(() => modByKey.value["Bank Reconciliation"] || null);
const reports = computed(() => modByKey.value["Reports"] || null);
const organization = computed(() => modByKey.value["Organization"] || null);

const groupedReportLinks = computed(() => {
	if (!reports.value?.links) return [];
	const groups = {};
	for (const link of reports.value.links) {
		const g = link.group || __("General");
		if (!groups[g]) groups[g] = [];
		groups[g].push(link);
	}
	return Object.entries(groups).map(([label, items]) => ({ label, items }));
});

const summaryKpis = computed(() => {
	const list = [];
	if (facturation.value) {
		list.push({
			label: __("Facturation Pending"),
			value: facturation.value.pending,
			sub: __("{0} total docs", [facturation.value.total]),
			tab: "Facturation",
			theme: facturation.value.pending > 0 ? "amber" : "green",
		});
	}
	if (entries.value) {
		list.push({
			label: __("Draft Entries"),
			value: entries.value.draft,
			sub: __("{0} posted", [entries.value.posted]),
			tab: "Entries",
			theme: entries.value.draft > 0 ? "amber" : "green",
		});
	}
	if (entries.value?.ecritures) {
		const e = entries.value.ecritures;
		const pct = e.total ? Math.round((e.lettre / e.total) * 100) : 0;
		list.push({
			label: __("Ledger Lines"),
			value: e.total,
			sub: __("{0}% lettré", [pct]),
			tab: "Reports",
			theme: "blue",
		});
	}
	if (organization.value) {
		list.push({
			label: __("Entreprises"),
			value: organization.value.entreprises_total,
			sub: __("{0} open exercices", [organization.value.exercices_ouvert]),
			tab: "Organization",
			theme: "gray",
		});
	}
	return list;
});

function formatAmount(val) {
	const n = Number(val || 0);
	return n.toLocaleString(undefined, {
		minimumFractionDigits: 3,
		maximumFractionDigits: 3,
	});
}

function pct(part, total) {
	if (!total) return 0;
	return Math.min(100, Math.round(((part || 0) / total) * 100));
}

function openRoute(route) {
	if (!route) return;
	window.location.href = route;
}

async function fetchDashboard() {
	loading.value = true;
	error.value = "";
	try {
		const res = await frappe.call({
			method: "erpnext.custom_modules.organization.home_dashboard_api.get_home_dashboard",
		});
		payload.value = res.message || { context: {}, modules: [] };
		if (activeTab.value !== "overview" && !modByKey.value[activeTab.value]) {
			activeTab.value = "overview";
		}
	} catch (e) {
		error.value = e?.message || __("Unable to load dashboard data.");
	} finally {
		loading.value = false;
	}
}

onMounted(() => {
	emit("title", __("Home"));
	fetchDashboard();
});
</script>

<template>
	<div class="hd-scroll">
		<div class="hd-island">
		<header class="hd-header">
			<div class="hd-header-left">
				<h1 class="hd-title">{{ __("Welcome back, {0}", [userName]) }}</h1>
				<div class="hd-subtitle-row">
					<span class="hd-subtitle">{{ __("Unified dashboard across your accounting workspaces.") }}</span>
					<template v-if="ctx.has_context">
						<Badge :label="`${ctx.entreprise_label} · ${ctx.exercice_label}`" theme="blue" />
					</template>
					<template v-else-if="ctx.entreprise_label">
						<Badge :label="`${ctx.entreprise_label} · ${__('All Exercices')}`" theme="gray" />
					</template>
					<template v-else>
						<Badge :label="__('All accessible companies')" theme="gray" />
					</template>
				</div>
			</div>
			<div class="hd-header-actions">
				<Button variant="subtle" size="sm" :loading="loading" @click="fetchDashboard">
					{{ __("Refresh") }}
				</Button>
			</div>
		</header>

		<div v-if="error" class="hd-state hd-error">
			<p>{{ error }}</p>
			<Button variant="subtle" size="sm" @click="fetchDashboard">{{ __("Retry") }}</Button>
		</div>

		<template v-else-if="!loading || modules.length">
			<section v-if="summaryKpis.length" class="hd-kpi-strip">
				<button
					v-for="kpi in summaryKpis"
					:key="kpi.label"
					type="button"
					class="hd-kpi-card"
					@click="activeTab = kpi.tab"
				>
					<span class="hd-kpi-label">{{ kpi.label }}</span>
					<span class="hd-kpi-value">{{ kpi.value }}</span>
					<span class="hd-kpi-sub">{{ kpi.sub }}</span>
				</button>
			</section>

			<nav v-if="modules.length" class="hd-tabs" role="tablist">
				<button
					type="button"
					class="hd-tab"
					:class="{ active: activeTab === 'overview' }"
					@click="activeTab = 'overview'"
				>
					{{ __("Overview") }}
				</button>
				<button
					v-for="m in modules"
					:key="m.module"
					type="button"
					class="hd-tab"
					:class="{ active: activeTab === m.module }"
					@click="activeTab = m.module"
				>
					{{ m.title }}
				</button>
			</nav>

			<div v-if="!modules.length && !loading" class="hd-state">
				<h2 class="hd-card-title">{{ __("No modules assigned yet") }}</h2>
				<p class="hd-muted">
					{{ __("Ask your administrator to enable ERPNext modules on your AR Employee record.") }}
				</p>
			</div>

			<!-- OVERVIEW: Dashboard card for each workspace -->
			<section v-else-if="activeTab === 'overview'" class="hd-overview-grid">
				<!-- Facturation Overview Card -->
				<article v-if="facturation" class="hd-ws-card">
					<div class="hd-ws-head">
						<div>
							<h2 class="hd-card-title">{{ facturation.title }}</h2>
							<p class="hd-muted">{{ __("{0} documents across 4 groups", [facturation.total]) }}</p>
						</div>
						<Badge
							:label="facturation.pending > 0 ? `${facturation.pending} ${__('Pending')}` : __('Up to date')"
							:theme="facturation.pending > 0 ? 'amber' : 'green'"
						/>
					</div>

					<div class="hd-progress">
						<div class="hd-progress-bar green" :style="{ width: `${pct(facturation.processed, facturation.total)}%` }" />
						<div class="hd-progress-bar amber" :style="{ width: `${pct(facturation.pending, facturation.total)}%` }" />
						<div class="hd-progress-bar red" :style="{ width: `${pct(facturation.rejected, facturation.total)}%` }" />
					</div>
					<div class="hd-legend">
						<span>{{ __("Processed") }}: <b>{{ facturation.processed }}</b></span>
						<span>{{ __("Pending") }}: <b>{{ facturation.pending }}</b></span>
						<span>{{ __("Rejected") }}: <b>{{ facturation.rejected }}</b></span>
					</div>

					<div class="hd-mini-list">
						<div v-for="g in facturation.groups" :key="g.key" class="hd-mini-row">
							<span>{{ g.label }}</span>
							<span class="hd-mini-stats">
								<b>{{ g.total }}</b>
								<span v-if="g.pending" class="hd-pill-warn">{{ g.pending }} {{ __("pending") }}</span>
							</span>
						</div>
					</div>

					<div class="hd-ws-foot">
						<Button variant="subtle" size="sm" @click="activeTab = 'Facturation'">{{ __("Details") }}</Button>
						<Button variant="outline" size="sm" @click="openRoute(facturation.route)">{{ __("Open Workspace") }}</Button>
					</div>
				</article>

				<!-- Entries Overview Card -->
				<article v-if="entries" class="hd-ws-card">
					<div class="hd-ws-head">
						<div>
							<h2 class="hd-card-title">{{ entries.title }}</h2>
							<p class="hd-muted">{{ __("{0} transactions · {1} ledger lines", [entries.total, entries.ecritures.total]) }}</p>
						</div>
						<Badge
							:label="entries.draft > 0 ? `${entries.draft} ${__('Draft')}` : __('All posted')"
							:theme="entries.draft > 0 ? 'amber' : 'green'"
						/>
					</div>

					<div class="hd-progress">
						<div class="hd-progress-bar green" :style="{ width: `${pct(entries.posted, entries.total)}%` }" />
						<div class="hd-progress-bar amber" :style="{ width: `${pct(entries.draft, entries.total)}%` }" />
					</div>
					<div class="hd-legend">
						<span>{{ __("Posted / Filed") }}: <b>{{ entries.posted }}</b></span>
						<span>{{ __("Draft") }}: <b>{{ entries.draft }}</b></span>
					</div>

					<div class="hd-mini-list">
						<div v-for="it in entries.items" :key="it.doctype" class="hd-mini-row hd-clickable" @click="openRoute(it.route)">
							<span>{{ it.label }}</span>
							<span class="hd-mini-stats">
								<b>{{ it.total }}</b>
								<span v-if="it.draft" class="hd-pill-warn">{{ it.draft }} {{ __("draft") }}</span>
							</span>
						</div>
					</div>

					<div class="hd-ws-foot">
						<Button variant="subtle" size="sm" @click="activeTab = 'Entries'">{{ __("Details") }}</Button>
						<Button variant="outline" size="sm" @click="openRoute(entries.route)">{{ __("Open Workspace") }}</Button>
					</div>
				</article>

				<!-- Bank Reconciliation Overview Card -->
				<article v-if="bank" class="hd-ws-card">
					<div class="hd-ws-head">
						<div>
							<h2 class="hd-card-title">{{ bank.title }}</h2>
							<p class="hd-muted">{{ __("{0} banks · {1} opening balances", [bank.banques_count, bank.solde_initial_count]) }}</p>
						</div>
						<Badge
							:label="bank.releve_pending > 0 ? `${bank.releve_pending} ${__('Pending')}` : __('Clear')"
							:theme="bank.releve_pending > 0 ? 'amber' : 'green'"
						/>
					</div>

					<div class="hd-mini-list">
						<div class="hd-mini-row">
							<span>{{ __("Bank Statements") }}</span>
							<span class="hd-mini-stats"><b>{{ bank.releve_total }}</b></span>
						</div>
						<div class="hd-mini-row">
							<span>{{ __("Pending Statements") }}</span>
							<span class="hd-mini-stats"><b>{{ bank.releve_pending }}</b></span>
						</div>
						<div class="hd-mini-row">
							<span>{{ __("Opening Balance Total") }}</span>
							<span class="hd-mini-stats"><b>{{ formatAmount(bank.solde_initial_amount) }}</b></span>
						</div>
						<div class="hd-mini-row">
							<span>{{ __("Treasury Drafts") }}</span>
							<span class="hd-mini-stats"><b>{{ bank.treasury_draft }}</b></span>
						</div>
					</div>

					<div class="hd-ws-foot">
						<Button variant="subtle" size="sm" @click="activeTab = 'Bank Reconciliation'">{{ __("Details") }}</Button>
						<Button variant="outline" size="sm" @click="openRoute(bank.route)">{{ __("Open Workspace") }}</Button>
					</div>
				</article>

				<!-- Reports Overview Card -->
				<article v-if="reports" class="hd-ws-card">
					<div class="hd-ws-head">
						<div>
							<h2 class="hd-card-title">{{ reports.title }}</h2>
							<p class="hd-muted">{{ __("{0} lettrage groups · {1} declarations", [reports.lettrage_groups, reports.declarations_total]) }}</p>
						</div>
						<Badge :label="`${pct(reports.ecritures_lettre, reports.ecritures_total)}% ${__('lettré')}`" theme="blue" />
					</div>

					<div class="hd-progress">
						<div class="hd-progress-bar blue" :style="{ width: `${pct(reports.ecritures_lettre, reports.ecritures_total)}%` }" />
					</div>
					<div class="hd-legend">
						<span>{{ __("Lettré") }}: <b>{{ reports.ecritures_lettre }}</b></span>
						<span>{{ __("Non-lettré") }}: <b>{{ reports.ecritures_non_lettre }}</b></span>
					</div>

					<div class="hd-chip-wrap">
						<button
							v-for="lnk in reports.links.slice(0, 6)"
							:key="lnk.route"
							type="button"
							class="hd-chip"
							@click="openRoute(lnk.route)"
						>
							{{ lnk.label }}
						</button>
					</div>

					<div class="hd-ws-foot">
						<Button variant="subtle" size="sm" @click="activeTab = 'Reports'">{{ __("Details") }}</Button>
						<Button variant="outline" size="sm" @click="openRoute(reports.route)">{{ __("Open Workspace") }}</Button>
					</div>
				</article>

				<!-- Organization Overview Card -->
				<article v-if="organization" class="hd-ws-card">
					<div class="hd-ws-head">
						<div>
							<h2 class="hd-card-title">{{ organization.title }}</h2>
							<p class="hd-muted">{{ __("{0} created companies · {1} open exercices", [organization.entreprises_creee, organization.exercices_ouvert]) }}</p>
						</div>
						<Badge :label="`${organization.entreprises_total} ${__('Companies')}`" theme="gray" />
					</div>

					<div class="hd-mini-grid">
						<button
							v-for="metric in organization.metrics.slice(0, 6)"
							:key="metric.label"
							type="button"
							class="hd-mini-box"
							@click="openRoute(metric.route)"
						>
							<span class="hd-mini-box-num">{{ metric.count }}</span>
							<span class="hd-mini-box-label">{{ metric.label }}</span>
						</button>
					</div>

					<div class="hd-ws-foot">
						<Button variant="subtle" size="sm" @click="activeTab = 'Organization'">{{ __("Details") }}</Button>
						<Button variant="outline" size="sm" @click="openRoute(organization.route)">{{ __("Open Workspace") }}</Button>
					</div>
				</article>
			</section>

			<!-- DETAIL TAB: FACTURATION -->
			<section v-else-if="activeTab === 'Facturation' && facturation" class="hd-detail">
				<div class="hd-detail-head">
					<div>
						<h2 class="hd-section-title">{{ __("Facturation Dashboard") }}</h2>
						<p class="hd-muted">{{ __("Every document type grouped by Payable, Receivable, Treasury, and Declaration.") }}</p>
					</div>
					<Button variant="outline" size="sm" @click="openRoute(facturation.route)">{{ __("Open Facturation") }}</Button>
				</div>

				<div class="hd-detail-kpis">
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Total Documents") }}</span><span class="hd-kpi-value">{{ facturation.total }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Pending") }}</span><span class="hd-kpi-value warn">{{ facturation.pending }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Processed") }}</span><span class="hd-kpi-value ok">{{ facturation.processed }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Rejected") }}</span><span class="hd-kpi-value err">{{ facturation.rejected }}</span></div>
				</div>

				<div class="hd-group-grid">
					<article v-for="g in facturation.groups" :key="g.key" class="hd-ws-card">
						<div class="hd-ws-head">
							<h3 class="hd-card-title">{{ g.label }}</h3>
							<Badge :label="`${g.total} ${__('docs')}`" :theme="g.pending > 0 ? 'amber' : 'gray'" />
						</div>
						<div class="hd-table-wrap">
							<table class="hd-table">
								<thead>
									<tr>
										<th>{{ __("Document") }}</th>
										<th class="num">{{ __("Total") }}</th>
										<th class="num">{{ __("Pending") }}</th>
										<th class="num">{{ __("Done") }}</th>
										<th class="num">{{ __("Amount") }}</th>
									</tr>
								</thead>
								<tbody>
									<tr v-for="doc in g.docs" :key="doc.doctype" class="hd-clickable" @click="openRoute(doc.route)">
										<td>{{ doc.label }}</td>
										<td class="num"><b>{{ doc.total }}</b></td>
										<td class="num"><span :class="{ 'hd-txt-warn': doc.pending > 0 }">{{ doc.pending }}</span></td>
										<td class="num"><span class="hd-txt-ok">{{ doc.processed }}</span></td>
										<td class="num">
											<span v-if="doc.amount_label">{{ formatAmount(doc.amount) }}</span>
											<span v-else class="hd-muted">—</span>
										</td>
									</tr>
								</tbody>
							</table>
						</div>
					</article>
				</div>

				<article class="hd-ws-card">
					<h3 class="hd-card-title">{{ __("Tools & Print Formats") }}</h3>
					<div class="hd-chip-wrap">
						<button v-for="lnk in facturation.quick_links" :key="lnk.route" type="button" class="hd-chip" @click="openRoute(lnk.route)">
							{{ lnk.label }}
						</button>
					</div>
				</article>
			</section>

			<!-- DETAIL TAB: ENTRIES -->
			<section v-else-if="activeTab === 'Entries' && entries" class="hd-detail">
				<div class="hd-detail-head">
					<div>
						<h2 class="hd-section-title">{{ __("Entries Dashboard") }}</h2>
						<p class="hd-muted">{{ __("Transactions and General Ledger (Ecriture Comptable) totals.") }}</p>
					</div>
					<Button variant="outline" size="sm" @click="openRoute(entries.route)">{{ __("Open Entries") }}</Button>
				</div>

				<div class="hd-detail-kpis">
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Total Transactions") }}</span><span class="hd-kpi-value">{{ entries.total }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Draft (Brouillon)") }}</span><span class="hd-kpi-value warn">{{ entries.draft }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Ledger Debit") }}</span><span class="hd-kpi-value sm">{{ formatAmount(entries.ecritures.debit) }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Ledger Credit") }}</span><span class="hd-kpi-value sm">{{ formatAmount(entries.ecritures.credit) }}</span></div>
				</div>

				<div class="hd-group-grid">
					<article v-for="it in entries.items" :key="it.doctype" class="hd-ws-card hd-clickable" @click="openRoute(it.route)">
						<div class="hd-ws-head">
							<h3 class="hd-card-title">{{ it.label }}</h3>
							<Badge :label="it.draft > 0 ? `${it.draft} ${__('Brouillon')}` : __('Up to date')" :theme="it.draft > 0 ? 'amber' : 'green'" />
						</div>
						<div class="hd-mini-list">
							<div v-for="(cnt, st) in it.by_status" :key="st" class="hd-mini-row">
								<span>{{ __(st) }}</span>
								<b>{{ cnt }}</b>
							</div>
							<div class="hd-mini-row">
								<span>{{ __("Total Amount") }}</span>
								<b>{{ formatAmount(it.amount) }}</b>
							</div>
						</div>
					</article>
				</div>
			</section>

			<!-- DETAIL TAB: BANK RECONCILIATION -->
			<section v-else-if="activeTab === 'Bank Reconciliation' && bank" class="hd-detail">
				<div class="hd-detail-head">
					<div>
						<h2 class="hd-section-title">{{ __("Bank Reconciliation Dashboard") }}</h2>
						<p class="hd-muted">{{ __("Bank statements, opening balances, and reconciliation tools.") }}</p>
					</div>
					<Button variant="outline" size="sm" @click="openRoute(bank.route)">{{ __("Open Bank Reconciliation") }}</Button>
				</div>

				<div class="hd-detail-kpis">
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Bank Statements") }}</span><span class="hd-kpi-value">{{ bank.releve_total }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Pending Statements") }}</span><span class="hd-kpi-value warn">{{ bank.releve_pending }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Opening Balances") }}</span><span class="hd-kpi-value sm">{{ formatAmount(bank.solde_initial_amount) }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Treasury Drafts") }}</span><span class="hd-kpi-value">{{ bank.treasury_draft }}</span></div>
				</div>

				<div class="hd-group-grid">
					<article v-for="lnk in bank.links" :key="lnk.route" class="hd-ws-card hd-clickable" @click="openRoute(lnk.route)">
						<h3 class="hd-card-title">{{ lnk.label }}</h3>
						<p class="hd-muted">{{ lnk.desc }}</p>
						<div class="hd-ws-foot"><span class="hd-link-text">{{ __("Open") }} &rarr;</span></div>
					</article>
				</div>
			</section>

			<!-- DETAIL TAB: REPORTS -->
			<section v-else-if="activeTab === 'Reports' && reports" class="hd-detail">
				<div class="hd-detail-head">
					<div>
						<h2 class="hd-section-title">{{ __("Reports Dashboard") }}</h2>
						<p class="hd-muted">{{ __("Financial statements, reconciliation status, and monthly declarations.") }}</p>
					</div>
					<Button variant="outline" size="sm" @click="openRoute(reports.route)">{{ __("Open Reports") }}</Button>
				</div>

				<div class="hd-detail-kpis">
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Ledger Lines") }}</span><span class="hd-kpi-value">{{ reports.ecritures_total }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Lettré") }}</span><span class="hd-kpi-value ok">{{ reports.ecritures_lettre }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Lettrage Groups") }}</span><span class="hd-kpi-value">{{ reports.lettrage_groups }}</span></div>
					<div class="hd-kpi-card static"><span class="hd-kpi-label">{{ __("Filed Declarations") }}</span><span class="hd-kpi-value">{{ reports.declarations_depose }} / {{ reports.declarations_total }}</span></div>
				</div>

				<div class="hd-group-grid">
					<article v-for="grp in groupedReportLinks" :key="grp.label" class="hd-ws-card">
						<h3 class="hd-card-title">{{ grp.label }}</h3>
						<div class="hd-mini-list">
							<button v-for="lnk in grp.items" :key="lnk.route" type="button" class="hd-mini-row hd-clickable hd-btn-reset" @click="openRoute(lnk.route)">
								<span>{{ lnk.label }}</span>
								<span class="hd-muted">&rarr;</span>
							</button>
						</div>
					</article>
				</div>
			</section>

			<!-- DETAIL TAB: ORGANIZATION -->
			<section v-else-if="activeTab === 'Organization' && organization" class="hd-detail">
				<div class="hd-detail-head">
					<div>
						<h2 class="hd-section-title">{{ __("Organization Dashboard") }}</h2>
						<p class="hd-muted">{{ __("Companies, fiscal years, partners, chart of accounts, journals, and tools.") }}</p>
					</div>
					<Button variant="outline" size="sm" @click="openRoute(organization.route)">{{ __("Open Organization") }}</Button>
				</div>

				<div class="hd-org-grid">
					<button
						v-for="metric in organization.metrics"
						:key="metric.label"
						type="button"
						class="hd-kpi-card"
						@click="openRoute(metric.route)"
					>
						<span class="hd-kpi-label">{{ metric.label }}</span>
						<span class="hd-kpi-value">{{ metric.count }}</span>
						<span class="hd-kpi-sub">{{ __("Open") }} &rarr;</span>
					</button>
				</div>

				<article class="hd-ws-card">
					<h3 class="hd-card-title">{{ __("Master Data & Administration Tools") }}</h3>
					<div class="hd-chip-wrap">
						<button v-for="tool in organization.tools" :key="tool.route" type="button" class="hd-chip" @click="openRoute(tool.route)">
							{{ tool.label }}
						</button>
					</div>
				</article>
			</section>
		</template>

		<div v-else class="hd-state">
			<p class="hd-muted">{{ __("Loading workspace dashboards...") }}</p>
		</div>
		</div>
	</div>
</template>

<style scoped>
.hd-scroll {
	height: 100%;
	width: 100%;
	overflow-y: auto;
}
.hd-island {
	width: 100%;
	max-width: 1200px;
	margin: 0 auto;
	padding: 24px 24px 48px;
	color: var(--text-color);
	display: flex;
	flex-direction: column;
	gap: 20px;
}
.hd-header {
	display: flex;
	align-items: flex-start;
	justify-content: space-between;
	gap: 16px;
	flex-wrap: wrap;
}
.hd-title {
	font-size: 24px;
	font-weight: 700;
	margin: 0 0 6px;
	color: var(--heading-color, var(--text-color));
}
.hd-subtitle-row {
	display: flex;
	align-items: center;
	gap: 10px;
	flex-wrap: wrap;
}
.hd-subtitle,
.hd-muted {
	font-size: 13px;
	color: var(--text-muted);
	margin: 0;
}
.hd-kpi-strip,
.hd-detail-kpis,
.hd-org-grid {
	display: grid;
	grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
	gap: 12px;
}
.hd-kpi-card {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: 4px;
	padding: 16px 18px;
	border-radius: 12px;
	border: 1px solid var(--border-color);
	background: var(--card-bg, var(--fg-color));
	text-align: left;
	cursor: pointer;
	transition: border-color 0.15s ease;
}
.hd-kpi-card.static {
	cursor: default;
}
.hd-kpi-card:not(.static):hover {
	border-color: var(--primary);
}
.hd-kpi-label {
	font-size: 12px;
	font-weight: 500;
	color: var(--text-muted);
}
.hd-kpi-value {
	font-size: 26px;
	font-weight: 700;
	line-height: 1.2;
	color: var(--heading-color, var(--text-color));
}
.hd-kpi-value.sm {
	font-size: 20px;
}
.hd-kpi-value.warn,
.hd-txt-warn {
	color: var(--orange-600, #d97706);
}
.hd-kpi-value.ok,
.hd-txt-ok {
	color: var(--green-600, #16a34a);
}
.hd-kpi-value.err {
	color: var(--red-600, #dc2626);
}
.hd-kpi-sub {
	font-size: 12px;
	color: var(--text-muted);
}
.hd-tabs {
	display: flex;
	gap: 6px;
	flex-wrap: wrap;
	border-bottom: 1px solid var(--border-color);
	padding-bottom: 10px;
}
.hd-tab {
	border: 1px solid transparent;
	background: transparent;
	color: var(--text-muted);
	padding: 6px 12px;
	border-radius: 8px;
	font-size: 13px;
	font-weight: 500;
	cursor: pointer;
}
.hd-tab:hover {
	background: var(--surface-gray-2, var(--bg-light-gray));
	color: var(--text-color);
}
.hd-tab.active {
	background: var(--surface-gray-2, var(--bg-light-gray));
	border-color: var(--border-color);
	color: var(--heading-color, var(--text-color));
}
.hd-overview-grid,
.hd-group-grid {
	display: grid;
	grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
	gap: 16px;
}
.hd-ws-card {
	display: flex;
	flex-direction: column;
	gap: 12px;
	padding: 18px 20px;
	border-radius: 12px;
	border: 1px solid var(--border-color);
	background: var(--card-bg, var(--fg-color));
}
.hd-ws-head {
	display: flex;
	align-items: flex-start;
	justify-content: space-between;
	gap: 10px;
}
.hd-card-title {
	font-size: 15px;
	font-weight: 600;
	margin: 0;
	color: var(--heading-color, var(--text-color));
}
.hd-section-title {
	font-size: 18px;
	font-weight: 600;
	margin: 0 0 4px;
	color: var(--heading-color, var(--text-color));
}
.hd-detail {
	display: flex;
	flex-direction: column;
	gap: 16px;
}
.hd-detail-head {
	display: flex;
	align-items: flex-start;
	justify-content: space-between;
	gap: 12px;
	flex-wrap: wrap;
}
.hd-progress {
	display: flex;
	height: 6px;
	width: 100%;
	border-radius: 999px;
	overflow: hidden;
	background: var(--surface-gray-2, var(--bg-light-gray));
}
.hd-progress-bar.green {
	background: var(--green-500, #22c55e);
}
.hd-progress-bar.amber {
	background: var(--amber-500, #f59e0b);
}
.hd-progress-bar.red {
	background: var(--red-500, #ef4444);
}
.hd-progress-bar.blue {
	background: var(--blue-500, #3b82f6);
}
.hd-legend {
	display: flex;
	gap: 14px;
	flex-wrap: wrap;
	font-size: 12px;
	color: var(--text-muted);
}
.hd-mini-list {
	display: flex;
	flex-direction: column;
	gap: 2px;
}
.hd-mini-row {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 6px 8px;
	border-radius: 8px;
	font-size: 13px;
}
.hd-btn-reset {
	width: 100%;
	border: none;
	background: transparent;
	color: inherit;
	text-align: left;
}
.hd-clickable {
	cursor: pointer;
}
.hd-clickable:hover {
	background: var(--surface-gray-2, var(--bg-light-gray));
}
.hd-mini-stats {
	display: inline-flex;
	align-items: center;
	gap: 8px;
}
.hd-pill-warn {
	font-size: 11px;
	color: var(--orange-600, #d97706);
}
.hd-mini-grid {
	display: grid;
	grid-template-columns: repeat(3, 1fr);
	gap: 8px;
}
.hd-mini-box {
	border: 1px solid var(--border-color);
	background: var(--surface-base, var(--bg-color));
	border-radius: 8px;
	padding: 10px 8px;
	display: flex;
	flex-direction: column;
	align-items: center;
	gap: 2px;
	cursor: pointer;
}
.hd-mini-box:hover {
	border-color: var(--primary);
}
.hd-mini-box-num {
	font-size: 18px;
	font-weight: 700;
	color: var(--heading-color, var(--text-color));
}
.hd-mini-box-label {
	font-size: 11px;
	color: var(--text-muted);
	text-align: center;
}
.hd-chip-wrap {
	display: flex;
	flex-wrap: wrap;
	gap: 8px;
}
.hd-chip {
	border: 1px solid var(--border-color);
	background: var(--surface-base, var(--bg-color));
	color: var(--text-color);
	border-radius: 8px;
	padding: 5px 10px;
	font-size: 12px;
	cursor: pointer;
}
.hd-chip:hover {
	border-color: var(--primary);
}
.hd-ws-foot {
	display: flex;
	justify-content: flex-end;
	gap: 8px;
	margin-top: auto;
	padding-top: 4px;
}
.hd-link-text {
	font-size: 13px;
	font-weight: 500;
	color: var(--primary);
}
.hd-table-wrap {
	overflow-x: auto;
}
.hd-table {
	width: 100%;
	border-collapse: collapse;
	font-size: 13px;
}
.hd-table th {
	font-size: 11px;
	font-weight: 600;
	text-transform: uppercase;
	color: var(--text-muted);
	padding: 6px 8px;
	border-bottom: 1px solid var(--border-color);
	text-align: left;
}
.hd-table td {
	padding: 8px;
	border-bottom: 1px solid var(--border-color);
}
.hd-table tr:last-child td {
	border-bottom: none;
}
.hd-table .num {
	text-align: right;
	white-space: nowrap;
}
.hd-state {
	border: 1px dashed var(--border-color);
	border-radius: 12px;
	padding: 36px 24px;
	text-align: center;
	background: var(--card-bg, var(--fg-color));
}
.hd-error {
	display: flex;
	flex-direction: column;
	align-items: center;
	gap: 10px;
}
</style>

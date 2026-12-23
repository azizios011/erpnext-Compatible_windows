<!-- Shared 'Écriture & Lettrage' tab panel used by all 6 Facturation islands
     (Facture Achat, RS Achat, Releve Achat, Facture Vente, RS Vente, Releve Vente).
     Reads real Ecriture Comptable rows + lettrage status when posted; otherwise
     shows the live balanced preview passed via :preview-lines. -->
<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";

const frappe = window.frappe;
const __ = window.__;

const props = defineProps({
	doctype: { type: String, required: true },
	docname: { type: String, default: "" },
	journalLabel: { type: String, default: "OD" },
	tiersTitle: { type: String, default: "Tiers (401* / 411*)" },
	previewLines: { type: Array, default: () => [] },
	prechecks: { type: Array, default: () => [] },
	reloadKey: { type: [Number, String], default: 0 },
});

const emit = defineEmits(["open-entry", "view-entry"]);

const API = "erpnext.custom_modules.facturation.ecriture_lettrage_api.get_doc_ecriture_lettrage";
const loading = ref(false);
const state = reactive({
	linked: false,
	entry_doctype: "",
	entry: "",
	entry_status: "Non saisie",
	mvt: "",
	journal: "",
	lines: [],
	totals: { total_debit: 0, total_credit: 0, diff: 0, balanced: true },
	lettrage: { total: 0, lettre: 0, partiel: 0, non_lettre: 0, tiers_accounts: [] },
});

function flt(v) {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
}

function fmt(v) {
	const n = Math.round(flt(v) * 1000) / 1000;
	const [i, d] = Math.abs(n).toFixed(3).split(".");
	return `${n < -0.0004 ? "−" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
}

const display_lines = computed(() =>
	state.lines.length ? state.lines : props.previewLines
);

const is_preview = computed(() => !state.lines.length);

const display_totals = computed(() => {
	if (state.lines.length) return state.totals;
	const total_debit = props.previewLines.reduce((s, r) => s + flt(r.debit), 0);
	const total_credit = props.previewLines.reduce((s, r) => s + flt(r.credit), 0);
	const diff = total_debit - total_credit;
	return {
		total_debit,
		total_credit,
		diff,
		balanced: Math.abs(diff) < 0.005,
	};
});

async function load() {
	if (!props.docname) {
		state.linked = false;
		state.lines = [];
		state.entry = "";
		state.entry_doctype = "";
		state.mvt = "";
		state.lettrage = { total: 0, lettre: 0, partiel: 0, non_lettre: 0, tiers_accounts: [] };
		return;
	}
	loading.value = true;
	try {
		const res = (await frappe.xcall(API, { doctype: props.doctype, name: props.docname })) || {};
		state.linked = Boolean(res.linked);
		state.entry_doctype = res.entry_doctype || "";
		state.entry = res.entry || "";
		state.entry_status = res.entry_status || "Non saisie";
		state.mvt = res.mvt || "";
		state.journal = res.journal || props.journalLabel;
		state.lines = res.lines || [];
		Object.assign(state.totals, res.totals || { total_debit: 0, total_credit: 0, diff: 0, balanced: true });
		Object.assign(state.lettrage, res.lettrage || { total: 0, lettre: 0, partiel: 0, non_lettre: 0, tiers_accounts: [] });
	} catch (_) {
		state.lines = [];
	} finally {
		loading.value = false;
	}
}

function open_lettrage(account = "") {
	if (account) {
		frappe.route_options = { account };
	}
	frappe.set_route("lettrage");
}

function open_linked_entry() {
	if (state.entry_doctype && state.entry) {
		const slug = {
			"Payable Transaction": "payable",
			"Receivable Transaction": "receivable",
		}[state.entry_doctype];
		if (slug) {
			frappe.set_route(slug, "inspect", state.entry);
			return;
		}
		frappe.set_route("Form", state.entry_doctype, state.entry);
		return;
	}
	emit("view-entry");
}

watch(() => [props.docname, props.reloadKey], () => load());
onMounted(() => load());
</script>

<template>
	<div class="el-wrap">
		<!-- Journal Entry Card -->
		<section class="el-card">
			<div class="el-card-head">
				<div class="el-head-left">
					<span class="el-title">
						{{ is_preview ? __("Aperçu écriture {0} (non comptabilisée)", [journalLabel]) : __("Écriture comptable générée ({0})", [state.journal || journalLabel]) }}
					</span>
					<span v-if="state.mvt" class="el-chip el-mono">{{ state.mvt }}</span>
					<span v-if="loading" class="el-muted">{{ __("Chargement…") }}</span>
				</div>
				<div class="el-head-right">
					<span class="el-pill" :class="display_totals.balanced ? 'is-ok' : 'is-warn'">
						{{ display_totals.balanced ? __("Débit = Crédit") : __("Écart : {0}", [fmt(display_totals.diff)]) }}
					</span>
					<button
						v-if="state.entry"
						type="button"
						class="el-btn"
						@click="open_linked_entry"
					>
						{{ __("Voir l'écriture") }}
					</button>
					<button
						v-else-if="docname"
						type="button"
						class="el-btn el-btn-primary"
						@click="emit('open-entry', docname)"
					>
						{{ __("Saisie écriture") }}
					</button>
				</div>
			</div>

			<div class="el-table-wrap">
				<table class="el-table">
					<thead>
						<tr>
							<th>{{ __("Compte") }}</th>
							<th>{{ __("Libellé") }}</th>
							<th class="el-right">{{ __("Débit (TND)") }}</th>
							<th class="el-right">{{ __("Crédit (TND)") }}</th>
							<th v-if="!is_preview" class="el-center">{{ __("Lettrage") }}</th>
						</tr>
					</thead>
					<tbody>
						<tr v-if="!display_lines.length">
							<td :colspan="is_preview ? 4 : 5" class="el-empty">
								{{ __("Aucune ligne d'écriture disponible. Enregistrez ou saisissez l'écriture comptable.") }}
							</td>
						</tr>
						<tr v-for="(line, idx) in display_lines" :key="line.name || idx" :class="{ 'is-avoir': line.tone === 'danger' }">
							<td class="el-mono el-strong" :class="line.tone === 'accent' ? 'el-accent' : line.tone === 'danger' ? 'el-danger' : ''">
								{{ line.account_label || line.account }}
							</td>
							<td class="el-libelle">{{ line.libelle || "—" }}</td>
							<td class="el-right el-mono el-strong" :class="flt(line.debit) ? (line.tone === 'danger' ? 'el-danger' : '') : 'el-dash'">
								{{ flt(line.debit) ? fmt(line.debit) : "—" }}
							</td>
							<td class="el-right el-mono el-strong" :class="flt(line.credit) ? (line.tone === 'danger' ? 'el-danger' : '') : 'el-dash'">
								{{ flt(line.credit) ? fmt(line.credit) : "—" }}
							</td>
							<td v-if="!is_preview" class="el-center">
								<span v-if="line.lettrage" class="el-pill is-ok el-mono">{{ line.lettrage }}</span>
								<span v-else class="el-dash">—</span>
							</td>
						</tr>
					</tbody>
					<tfoot v-if="display_lines.length">
						<tr>
							<td colspan="2" class="el-right el-muted">{{ __("Totaux") }} :</td>
							<td class="el-right el-mono el-strong">{{ fmt(display_totals.total_debit) }}</td>
							<td class="el-right el-mono el-strong">{{ fmt(display_totals.total_credit) }}</td>
							<td v-if="!is_preview" />
						</tr>
					</tfoot>
				</table>
			</div>
		</section>

		<!-- Lettrage Pre-control Card -->
		<section class="el-card">
			<div class="el-card-head">
				<span class="el-title">{{ __("Pré-contrôle Lettrage — {0}", [tiersTitle]) }}</span>
				<button type="button" class="el-btn" @click="open_lettrage(state.lettrage.tiers_accounts[0]?.value || '')">
					{{ __("Ouvrir Lettrage") }}
				</button>
			</div>

			<div class="el-summary">
				<template v-if="state.lettrage.total > 0">
					<div class="el-sum-row">
						<span>{{ __("Lignes tiers lettrées / partielles / non lettrées") }}</span>
						<strong class="el-mono">
							<span class="el-ok">{{ state.lettrage.lettre }}</span> /
							<span class="el-warn">{{ state.lettrage.partiel }}</span> /
							<span>{{ state.lettrage.non_lettre }}</span>
						</strong>
					</div>
					<div v-for="acc in state.lettrage.tiers_accounts" :key="acc.value" class="el-sum-row">
						<span class="el-mono el-accent">{{ acc.label }}</span>
						<button type="button" class="el-link-btn" @click="open_lettrage(acc.value)">
							{{ acc.status }} →
						</button>
					</div>
				</template>

				<div v-for="(pc, i) in prechecks" :key="i" class="el-sum-row">
					<span>{{ pc.label }}</span>
					<strong class="el-mono" :class="pc.tone === 'warn' ? 'el-warn' : pc.tone === 'danger' ? 'el-danger' : pc.tone === 'ok' ? 'el-ok' : pc.tone === 'accent' ? 'el-accent' : ''">
						{{ pc.value }}
					</strong>
				</div>

				<div v-if="!state.lettrage.total && !prechecks.length" class="el-muted">
					{{ __("En attente de comptabilisation pour suivre le statut de lettrage des tiers.") }}
				</div>
			</div>
		</section>
	</div>
</template>

<style scoped>
.el-wrap {
	display: flex;
	flex-direction: column;
	gap: 12px;
}
.el-card {
	background: var(--el-surface, #ffffff);
	border: 1px solid var(--el-border, #e2e8f0);
	border-radius: 12px;
	overflow: hidden;
	box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
}
:global([data-theme="dark"] .el-card),
:global(.is-dark .el-card) {
	--el-surface: #1f1f1f;
	--el-surface-alt: #242424;
	--el-border: #383838;
	--el-divider: #2e2e2e;
	--el-text: #f3f3f3;
	--el-muted: #a3a3a3;
	--el-accent: #60a5fa;
	--el-ok: #7edaa1;
	--el-warn: #fcd34d;
	--el-danger: #fda4af;
}
.el-card-head {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 10px 14px;
	background: var(--el-surface-alt, #f8fafc);
	border-bottom: 1px solid var(--el-border, #e2e8f0);
}
.el-head-left, .el-head-right {
	display: flex;
	align-items: center;
	gap: 8px;
	flex-wrap: wrap;
}
.el-title {
	font-size: 12px;
	font-weight: 700;
	color: var(--el-text, #0f172a);
}
.el-mono {
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
	font-variant-numeric: tabular-nums;
}
.el-chip {
	font-size: 10.5px;
	padding: 2px 7px;
	border-radius: 6px;
	background: var(--el-surface, #fff);
	border: 1px solid var(--el-border, #e2e8f0);
	color: var(--el-muted, #64748b);
}
.el-pill {
	font-size: 11px;
	font-weight: 600;
	padding: 2px 8px;
	border-radius: 99px;
}
.el-pill.is-ok { background: #ecfdf5; color: #047857; border: 1px solid #a7f3d0; }
.el-pill.is-warn { background: #fffbeb; color: #92400e; border: 1px solid #fde68a; }
:global([data-theme="dark"] .el-pill.is-ok), :global(.is-dark .el-pill.is-ok) { background: #0a3020; color: #7edaa1; border-color: #173b2c; }
:global([data-theme="dark"] .el-pill.is-warn), :global(.is-dark .el-pill.is-warn) { background: #3d2c0a; color: #fcd34d; border-color: #5c4312; }

.el-btn {
	height: 27px;
	padding: 0 10px;
	border-radius: 7px;
	border: 1px solid var(--el-border, #cbd5e1);
	background: var(--el-surface, #fff);
	color: var(--el-text, #0f172a);
	font-size: 11.5px;
	font-weight: 600;
	cursor: pointer;
}
.el-btn-primary {
	background: #2490ef;
	border-color: #2490ef;
	color: #fff;
}
.el-table-wrap { overflow-x: auto; }
.el-table { width: 100%; border-collapse: collapse; font-size: 12px; color: var(--el-text, #0f172a); }
.el-table thead th {
	padding: 8px 12px;
	text-align: left;
	font-size: 10.5px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.03em;
	color: var(--el-muted, #64748b);
	border-bottom: 1px solid var(--el-border, #e2e8f0);
}
.el-table tbody td, .el-table tfoot td {
	padding: 8px 12px;
	border-bottom: 1px solid var(--el-divider, #f1f5f9);
}
.el-table tfoot td {
	background: var(--el-surface-alt, #f8fafc);
	border-bottom: none;
}
.el-right { text-align: right !important; }
.el-center { text-align: center !important; }
.el-strong { font-weight: 600; }
.el-muted { color: var(--el-muted, #64748b); font-size: 11.5px; }
.el-dash { color: #cbd5e1; }
.el-accent { color: var(--el-accent, #1d4ed8); }
.el-ok { color: var(--el-ok, #047857); }
.el-warn { color: var(--el-warn, #b45309); }
.el-danger { color: var(--el-danger, #be123c); }
.el-empty { text-align: center !important; padding: 24px !important; color: var(--el-muted, #64748b); }
.el-summary { padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; font-size: 12px; color: var(--el-text, #0f172a); }
.el-sum-row { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.el-link-btn { background: none; border: none; padding: 0; color: var(--el-accent, #1d4ed8); font-size: 11.5px; font-weight: 600; cursor: pointer; }
.el-link-btn:hover { text-decoration: underline; }
</style>

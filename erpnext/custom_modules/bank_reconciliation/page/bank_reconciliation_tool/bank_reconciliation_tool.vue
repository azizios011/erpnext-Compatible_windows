<!-- Bank Reconciliation Tool — Frappe UI Vue 3 island page.
     Wraps core ERPNext bank_reconciliation_tool whitelisted APIs through
     bank_islands_api.py (zero core edits). Native Frappe Desk header only,
     Espresso light/dark theme. -->
<script setup>
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref, watch } from "vue";
import { useHost } from "@framework/ui/island";

const frappe = window.frappe;
const __ = window.__;
const host = useHost();
const is_dark = computed(
	() => host?.theme === "dark" || document.documentElement.getAttribute("data-theme") === "dark"
);

const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};

const emit = defineEmits(["title"]);
const API = "erpnext.custom_modules.bank_reconciliation.bank_islands_api.";
const CORE_API = "erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.";

const render_error = ref(null);
onErrorCaptured((err, _inst, info) => {
	render_error.value = `${err?.message || String(err)} (${info})`;
	return false;
});

const loading = ref(false);
const options = reactive({ companies: [], bank_accounts: [], accounts: [] });
const filters = reactive({
	company: "",
	bank_account: "",
	from_date: "",
	to_date: frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10),
	closing_balance: 0,
	status_filter: "ALL", // ALL | Unmatched | Matched
	search: "",
});
const active_tab = ref("match"); // match | report
const currency = ref("TND");
const opening_balance = ref(0);
const book_balance = ref(0);
const gl_account = ref("");
const transactions = ref([]);

// Drawer state
const drawer_open = ref(false);
const drawer_tx = ref(null);
const drawer_loading = ref(false);
const linked_vouchers = ref([]);
const drawer_tab = ref("link"); // link | entry
const entry_form = reactive({
	account: "",
	cheque_no: "",
	posting_date: "",
	user_remark: "",
});

const filtered_bank_accounts = computed(() =>
	filters.company
		? options.bank_accounts.filter((ba) => ba.company === filters.company)
		: options.bank_accounts
);

const filtered_accounts = computed(() =>
	filters.company ? options.accounts.filter((a) => a.company === filters.company) : options.accounts
);

function tx_amount(tx) {
	return flt(tx.deposit) - flt(tx.withdrawal);
}

function is_reconciled(tx) {
	return flt(tx.unallocated_amount) <= 0.0005;
}

const kpis = computed(() => {
	const total = transactions.value.length;
	const matched = transactions.value.filter(is_reconciled).length;
	const pending = total - matched;
	const pct = total ? Math.round((matched / total) * 100) : 0;
	const diff = flt(filters.closing_balance) - flt(book_balance.value);
	return { total, matched, pending, pct, diff };
});

const visible_transactions = computed(() => {
	const q = filters.search.trim().toLowerCase();
	return transactions.value.filter((tx) => {
		const rec = is_reconciled(tx);
		if (filters.status_filter === "Unmatched" && rec) return false;
		if (filters.status_filter === "Matched" && !rec) return false;
		if (!q) return true;
		return [tx.name, tx.reference_number, tx.description, tx.party, tx.status]
			.filter(Boolean)
			.join(" ")
			.toLowerCase()
			.includes(q);
	});
});

function fmt(value, with_sign = false) {
	const v = Math.round(flt(value) * 1000) / 1000;
	const [i, d] = Math.abs(v).toFixed(3).split(".");
	const grouped = i.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
	if (Math.abs(v) < 0.0005) return "0,000";
	if (v < 0) return `−${grouped},${d}`;
	return with_sign ? `+${grouped},${d}` : `${grouped},${d}`;
}

function fmt_date(value) {
	if (!value) return "";
	const parts = String(value).slice(0, 10).split("-");
	return parts.length === 3 ? `${parts[2]}/${parts[1]}/${parts[0]}` : String(value);
}

// ── Data Loading ─────────────────────────────────────────────────────────────
async function init() {
	loading.value = true;
	try {
		const res = (await frappe.xcall(API + "get_brt_options")) || {};
		options.companies = res.companies || [];
		options.bank_accounts = res.bank_accounts || [];
		options.accounts = res.accounts || [];
		const def = res.defaults || {};
		filters.company = def.company || options.companies[0]?.name || "";
		filters.bank_account =
			def.bank_account ||
			options.bank_accounts.find((b) => !filters.company || b.company === filters.company)?.name ||
			"";
		if (def.from_date) filters.from_date = def.from_date;
		if (def.to_date) filters.to_date = def.to_date;
		filters.closing_balance = flt(def.closing_balance);
		if (filters.bank_account) await load_data();
	} catch (err) {
		render_error.value = err?.message || String(err);
	} finally {
		loading.value = false;
	}
}

async function load_data() {
	if (!filters.bank_account) {
		transactions.value = [];
		return;
	}
	loading.value = true;
	try {
		const res =
			(await frappe.xcall(API + "get_brt_data", {
				company: filters.company,
				bank_account: filters.bank_account,
				from_date: filters.from_date || null,
				to_date: filters.to_date || null,
				all_transactions: 1,
			})) || {};
		transactions.value = res.transactions || [];
		opening_balance.value = flt(res.opening_balance);
		book_balance.value = flt(res.account_balance);
		currency.value = res.currency || "TND";
		gl_account.value = res.gl_account || "";
	} catch (err) {
		render_error.value = err?.message || String(err);
	} finally {
		loading.value = false;
	}
}

function on_company_change() {
	const match = filtered_bank_accounts.value[0];
	filters.bank_account = match ? match.name : "";
	load_data();
}

// ── Actions (core ERPNext endpoints) ─────────────────────────────────────────
async function auto_reconcile() {
	if (!filters.bank_account) {
		frappe.msgprint({ message: __("Sélectionnez un compte bancaire."), indicator: "orange" });
		return;
	}
	try {
		await frappe.xcall(CORE_API + "auto_reconcile_vouchers", {
			bank_account: filters.bank_account,
			from_date: filters.from_date || null,
			to_date: filters.to_date || null,
		});
		frappe.show_alert({ message: __("Auto-rapprochement terminé."), indicator: "green" });
		await load_data();
	} catch (err) {
		frappe.msgprint({ message: err?.message || String(err), indicator: "red" });
	}
}

async function open_drawer(tx) {
	drawer_tx.value = tx;
	drawer_open.value = true;
	drawer_tab.value = "link";
	linked_vouchers.value = [];
	entry_form.account = filtered_accounts.value[0]?.name || "";
	entry_form.cheque_no = tx.reference_number || "";
	entry_form.posting_date = tx.date || filters.to_date;
	entry_form.user_remark = tx.description || "";
	drawer_loading.value = true;
	try {
		const res = await frappe.xcall(CORE_API + "get_linked_payments", {
			bank_transaction_name: tx.name,
			from_date: filters.from_date || null,
			to_date: filters.to_date || null,
		});
		linked_vouchers.value = res || [];
	} catch (_) {
		linked_vouchers.value = [];
	} finally {
		drawer_loading.value = false;
	}
}

function close_drawer() {
	drawer_open.value = false;
	drawer_tx.value = null;
}

async function match_voucher(v) {
	const tx = drawer_tx.value;
	if (!tx) return;
	await frappe.xcall(CORE_API + "reconcile_vouchers", {
		bank_transaction_name: tx.name,
		vouchers: [
			{
				payment_doctype: v.doctype || v[1],
				payment_name: v.name || v[2],
				amount: Math.abs(tx_amount(tx)),
			},
		],
	});
	frappe.show_alert({ message: __("Transaction allouée."), indicator: "green" });
	close_drawer();
	await load_data();
}

async function create_quick_entry() {
	const tx = drawer_tx.value;
	if (!tx || !entry_form.account) {
		frappe.msgprint({ message: __("Choisissez un compte de contrepartie."), indicator: "orange" });
		return;
	}
	const amt = Math.abs(tx_amount(tx));
	const is_deposit = tx_amount(tx) >= 0;
	await frappe.xcall(CORE_API + "create_bank_entry_and_reconcile", {
		bank_transaction_name: tx.name,
		cheque_date: entry_form.posting_date,
		posting_date: entry_form.posting_date,
		cheque_no: entry_form.cheque_no || tx.name,
		user_remark: entry_form.user_remark || tx.description || "",
		entries: [
			{
				account: entry_form.account,
				debit: is_deposit ? 0 : amt,
				credit: is_deposit ? amt : 0,
			},
		],
	});
	frappe.show_alert({ message: __("Écriture créée et rapprochée."), indicator: "green" });
	close_drawer();
	await load_data();
}

function open_classic_form() {
	frappe.set_route("Form", "Bank Reconciliation Tool");
}

function open_tx(tx) {
	frappe.set_route("Form", "Bank Transaction", tx.name);
}

// ── Native Frappe Desk Header Buttons ────────────────────────────────────────
function get_desk_page() {
	return window.frappe?.get_current_page?.() || window.cur_page?.page?.page || null;
}

function clear_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	p.clear_actions?.();
	p.clear_inner_toolbar?.();
}

function sync_desk_buttons() {
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();
	p.add_inner_button(__("Formulaire classique"), () => open_classic_form());
	p.add_inner_button(__("État de rapprochement"), () => { active_tab.value = "report"; });
	p.add_inner_button(__("Actualiser"), () => load_data());
	p.set_primary_action(__("Auto-match"), () => auto_reconcile());
}

onMounted(() => {
	emit("title", __("Bank Reconciliation Tool"));
	sync_desk_buttons();
	init();
	window.$(document).on("page-change.brt-island", () => nextTick(sync_desk_buttons));
});

onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("page-change.brt-island");
});
</script>

<template>
	<div class="brt-island" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="brt-banner-err">{{ render_error }}</div>

		<!-- Scope card -->
		<section class="brt-card brt-scope">
			<div class="brt-scope-grid">
				<div class="brt-field">
					<label>{{ __("Société (Company)") }}</label>
					<select v-model="filters.company" class="brt-input" @change="on_company_change">
						<option value="">{{ __("Toutes") }}</option>
						<option v-for="c in options.companies" :key="c.name" :value="c.name">{{ c.name }}</option>
					</select>
				</div>
				<div class="brt-field brt-wide">
					<label>{{ __("Compte Bancaire (Bank Account)") }}</label>
					<select v-model="filters.bank_account" class="brt-input" @change="load_data">
						<option value="">{{ __("Sélectionner un compte bancaire…") }}</option>
						<option v-for="ba in filtered_bank_accounts" :key="ba.name" :value="ba.name">
							{{ ba.name }}{{ ba.account ? " · " + ba.account : "" }}
						</option>
					</select>
				</div>
				<div class="brt-field">
					<label>{{ __("Du") }}</label>
					<input v-model="filters.from_date" type="date" class="brt-input brt-mono" @change="load_data" />
				</div>
				<div class="brt-field">
					<label>{{ __("Au (Clôture relevé)") }}</label>
					<input v-model="filters.to_date" type="date" class="brt-input brt-mono" @change="load_data" />
				</div>
				<div class="brt-field">
					<label>{{ __("Solde Relevé Clôture") }}</label>
					<input v-model.number="filters.closing_balance" type="number" step="0.001" class="brt-input brt-mono brt-right" />
				</div>
			</div>
		</section>

		<div v-if="!options.bank_accounts.length" class="brt-empty-box">
			<div class="brt-strong">{{ __("Aucun Bank Account ERPNext configuré") }}</div>
			<div class="brt-muted" style="margin-top: 6px;">
				{{ __("Pour rapprocher le grand livre Axeane (Ecriture Comptable), utilisez Rapprochement Manuel.") }}
			</div>
			<button type="button" class="brt-btn-primary" style="margin-top: 12px;" @click="frappe.set_route('rapprochement_manuel')">
				{{ __("Ouvrir Rapprochement Manuel") }}
			</button>
		</div>

		<template v-else>
			<!-- KPI Strip -->
			<section class="brt-kpi-grid">
				<div class="brt-card brt-kpi">
					<div class="brt-kpi-lbl">{{ __("Solde Relevé Clôture") }}</div>
					<div class="brt-kpi-val brt-mono">{{ fmt(filters.closing_balance) }}</div>
					<div class="brt-kpi-sub">{{ currency }} · {{ __("Relevé bancaire") }}</div>
				</div>
				<div class="brt-card brt-kpi">
					<div class="brt-kpi-lbl">{{ __("Solde Comptable") }}</div>
					<div class="brt-kpi-val brt-mono">{{ fmt(book_balance) }}</div>
					<div class="brt-kpi-sub">{{ gl_account || __("Compte GL") }}</div>
				</div>
				<div class="brt-card brt-kpi">
					<div class="brt-kpi-lbl">{{ __("Progression du match") }}</div>
					<div class="brt-kpi-val brt-mono brt-ok-txt">{{ kpis.pct }}%</div>
					<div class="brt-progress"><div class="brt-progress-fill" :style="{ width: kpis.pct + '%' }" /></div>
				</div>
				<div class="brt-card brt-kpi">
					<div class="brt-kpi-lbl">{{ __("Écart résiduel") }}</div>
					<div class="brt-kpi-val brt-mono" :class="Math.abs(kpis.diff) < 0.0005 ? 'brt-ok-txt' : 'brt-warn-txt'">
						{{ fmt(kpis.diff, true) }}
					</div>
					<div class="brt-kpi-sub">{{ kpis.pending }} {{ __("transaction(s) à traiter") }}</div>
				</div>
			</section>

			<!-- Tabs -->
			<div class="brt-tabs-row">
				<div class="brt-tabs">
					<button type="button" class="brt-tab" :class="{ active: active_tab === 'match' }" @click="active_tab = 'match'">
						{{ __("Transactions & Match") }}
					</button>
					<button type="button" class="brt-tab" :class="{ active: active_tab === 'report' }" @click="active_tab = 'report'">
						{{ __("État de rapprochement") }}
					</button>
				</div>
			</div>

			<!-- Tab 1: Transactions -->
			<section v-if="active_tab === 'match'" class="brt-card brt-table-card">
				<div class="brt-toolbar">
					<div class="brt-pills">
						<button type="button" class="brt-pill" :class="{ active: filters.status_filter === 'ALL' }" @click="filters.status_filter = 'ALL'">{{ __("Toutes") }}</button>
						<button type="button" class="brt-pill" :class="{ active: filters.status_filter === 'Unmatched' }" @click="filters.status_filter = 'Unmatched'">{{ __("Non rapprochées") }}</button>
						<button type="button" class="brt-pill" :class="{ active: filters.status_filter === 'Matched' }" @click="filters.status_filter = 'Matched'">{{ __("Rapprochées") }}</button>
					</div>
					<input v-model="filters.search" type="text" class="brt-input brt-search" :placeholder="__('Rechercher réf., libellé, tiers…')" />
				</div>
				<div class="brt-table-wrap">
					<table class="brt-table">
						<thead>
							<tr>
								<th>{{ __("Date") }}</th>
								<th>{{ __("Réf.") }}</th>
								<th>{{ __("Libellé bancaire") }}</th>
								<th class="brt-right">{{ __("Montant") }}</th>
								<th class="brt-right">{{ __("Non alloué") }}</th>
								<th class="brt-center">{{ __("Statut") }}</th>
								<th class="brt-right">{{ __("Action") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="loading"><td colspan="7" class="brt-empty-row">{{ __("Chargement…") }}</td></tr>
							<tr v-else-if="!visible_transactions.length"><td colspan="7" class="brt-empty-row">{{ __("Aucune transaction bancaire trouvée.") }}</td></tr>
							<tr v-for="tx in visible_transactions" :key="tx.name" class="brt-row">
								<td class="brt-mono brt-muted">{{ fmt_date(tx.date) }}</td>
								<td class="brt-mono">
									<button type="button" class="brt-link" @click="open_tx(tx)">{{ tx.reference_number || tx.name }}</button>
								</td>
								<td class="brt-desc">{{ tx.description || "—" }}</td>
								<td class="brt-right brt-mono" :class="tx_amount(tx) >= 0 ? 'brt-ok-txt' : 'brt-strong'">
									{{ fmt(tx_amount(tx), true) }}
								</td>
								<td class="brt-right brt-mono">{{ fmt(tx.unallocated_amount) }}</td>
								<td class="brt-center">
									<span class="brt-badge" :class="is_reconciled(tx) ? 'brt-badge-ok' : 'brt-badge-open'">
										{{ is_reconciled(tx) ? __("Rapprochée") : __("Non rapprochée") }}
									</span>
								</td>
								<td class="brt-right">
									<button v-if="!is_reconciled(tx)" type="button" class="brt-btn-sm" @click="open_drawer(tx)">
										{{ __("Allouer / OD") }}
									</button>
									<button v-else type="button" class="brt-btn-sm" @click="open_tx(tx)">{{ __("Voir") }}</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>

			<!-- Tab 2: Statement summary -->
			<section v-else class="brt-card brt-report-card">
				<div class="brt-report-grid">
					<div class="brt-report-box">
						<h3>{{ __("I. Position selon le Relevé Bancaire") }}</h3>
						<div class="brt-rep-line"><span>{{ __("Solde d'ouverture GL") }}</span><span class="brt-mono">{{ fmt(opening_balance) }}</span></div>
						<div class="brt-rep-line brt-rep-total"><span>{{ __("Solde relevé clôture") }}</span><span class="brt-mono">{{ fmt(filters.closing_balance) }} {{ currency }}</span></div>
					</div>
					<div class="brt-report-box">
						<h3>{{ __("II. Position Comptable") }}</h3>
						<div class="brt-rep-line"><span>{{ __("Solde comptable à date") }}</span><span class="brt-mono">{{ fmt(book_balance) }}</span></div>
						<div class="brt-rep-line brt-rep-total"><span>{{ __("Écart (I − II)") }}</span><span class="brt-mono" :class="Math.abs(kpis.diff) < 0.0005 ? 'brt-ok-txt' : 'brt-warn-txt'">{{ fmt(kpis.diff, true) }} {{ currency }}</span></div>
					</div>
				</div>
			</section>
		</template>

		<!-- Slide-over Drawer -->
		<div v-if="drawer_open" class="brt-backdrop" @click="close_drawer" />
		<aside v-if="drawer_open && drawer_tx" class="brt-drawer">
			<div class="brt-drawer-head">
				<div>
					<h3>{{ __("Allouer / Comptabiliser") }}</h3>
					<div class="brt-mono brt-muted">{{ drawer_tx.name }} · {{ fmt_date(drawer_tx.date) }}</div>
				</div>
				<button type="button" class="brt-btn-sm" @click="close_drawer">✕</button>
			</div>
			<div class="brt-drawer-body">
				<div class="brt-tx-summary">
					<div class="brt-strong">{{ drawer_tx.description || "—" }}</div>
					<div class="brt-mono" style="font-size: 16px; font-weight: 700; margin-top: 4px;">
						{{ fmt(tx_amount(drawer_tx), true) }} {{ currency }}
					</div>
				</div>
				<div class="brt-tabs">
					<button type="button" class="brt-tab" :class="{ active: drawer_tab === 'link' }" @click="drawer_tab = 'link'">{{ __("Pièces liées") }}</button>
					<button type="button" class="brt-tab" :class="{ active: drawer_tab === 'entry' }" @click="drawer_tab = 'entry'">{{ __("Créer écriture OD") }}</button>
				</div>

				<div v-if="drawer_tab === 'link'" class="brt-voucher-list">
					<div v-if="drawer_loading" class="brt-muted">{{ __("Recherche de correspondances…") }}</div>
					<div v-else-if="!linked_vouchers.length" class="brt-muted">{{ __("Aucune pièce correspondante trouvée.") }}</div>
					<div v-for="(v, idx) in linked_vouchers" :key="idx" class="brt-voucher-item">
						<div>
							<div class="brt-mono brt-strong">{{ v.name || v[2] }}</div>
							<div class="brt-muted">{{ v.doctype || v[1] }}</div>
						</div>
						<button type="button" class="brt-btn-primary" @click="match_voucher(v)">{{ __("Allouer") }}</button>
					</div>
				</div>

				<div v-else class="brt-entry-form">
					<div class="brt-field">
						<label>{{ __("Compte de contrepartie") }} *</label>
						<select v-model="entry_form.account" class="brt-input">
							<option v-for="a in filtered_accounts" :key="a.name" :value="a.name">{{ a.name }}</option>
						</select>
					</div>
					<div class="brt-field">
						<label>{{ __("Date comptable") }}</label>
						<input v-model="entry_form.posting_date" type="date" class="brt-input brt-mono" />
					</div>
					<div class="brt-field">
						<label>{{ __("Réf. / N° chèque") }}</label>
						<input v-model="entry_form.cheque_no" type="text" class="brt-input brt-mono" />
					</div>
					<div class="brt-field">
						<label>{{ __("Libellé comptable") }}</label>
						<input v-model="entry_form.user_remark" type="text" class="brt-input" />
					</div>
					<button type="button" class="brt-btn-primary" style="width: 100%; margin-top: 6px;" @click="create_quick_entry">
						{{ __("Créer & Rapprocher") }}
					</button>
				</div>
			</div>
		</aside>
	</div>
</template>

<style scoped>
.brt-island {
	--brt-surface: #ffffff;
	--brt-surface-alt: #f8fafc;
	--brt-surface-hover: #f8fafc;
	--brt-surface-track: #f1f5f9;
	--brt-border: #e2e8f0;
	--brt-border-input: #d1d5db;
	--brt-divider: #f1f5f9;
	--brt-text: #0f172a;
	--brt-text-muted: #64748b;
	--brt-accent: #2563eb;
	--brt-ok-bg: #ecfdf5;
	--brt-ok-fg: #047857;
	--brt-ok-bd: #a7f3d0;
	--brt-warn-fg: #b45309;
	--brt-btn-bg: #0f172a;
	--brt-btn-fg: #ffffff;

	display: flex;
	flex-direction: column;
	gap: 12px;
	box-sizing: border-box;
	padding: 12px 16px 24px;
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	color: var(--brt-text);
}
.brt-island.is-dark,
:global([data-theme="dark"] .brt-island) {
	--brt-surface: #1f1f1f;
	--brt-surface-alt: #242424;
	--brt-surface-hover: #292929;
	--brt-surface-track: #292929;
	--brt-border: #383838;
	--brt-border-input: #424242;
	--brt-divider: #2e2e2e;
	--brt-text: #f3f3f3;
	--brt-text-muted: #a3a3a3;
	--brt-accent: #60a5fa;
	--brt-ok-bg: #0a3020;
	--brt-ok-fg: #7edaa1;
	--brt-ok-bd: #173b2c;
	--brt-warn-fg: #fcd34d;
	--brt-btn-bg: #f3f3f3;
	--brt-btn-fg: #171717;
}
.brt-mono { font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }
.brt-card { background: var(--brt-surface); border: 1px solid var(--brt-border); border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.brt-banner-err { background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; border-radius: 10px; padding: 10px 14px; font-size: 12.5px; }
.brt-empty-box { background: var(--brt-surface); border: 1px dashed var(--brt-border-input); border-radius: 12px; padding: 40px 24px; text-align: center; }

.brt-scope { padding: 12px 14px; }
.brt-scope-grid { display: grid; grid-template-columns: 1fr 1.6fr 1fr 1fr 1fr; gap: 10px; align-items: flex-end; }
@media (max-width: 1100px) { .brt-scope-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.brt-field { display: flex; flex-direction: column; gap: 4px; }
.brt-field label { font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.03em; color: var(--brt-text-muted); }
.brt-input { height: 34px; background: var(--brt-surface); border: 1px solid var(--brt-border-input); border-radius: 8px; padding: 0 10px; font-size: 12.5px; color: var(--brt-text); width: 100%; box-sizing: border-box; }
.brt-input:focus { outline: none; border-color: var(--brt-accent); }
.brt-right { text-align: right !important; }
.brt-center { text-align: center !important; }
.brt-muted { color: var(--brt-text-muted); font-size: 11.5px; }
.brt-strong { font-weight: 600; }
.brt-ok-txt { color: var(--brt-ok-fg); font-weight: 600; }
.brt-warn-txt { color: var(--brt-warn-fg); font-weight: 600; }

.brt-kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
@media (max-width: 1024px) { .brt-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.brt-kpi { padding: 12px 14px; }
.brt-kpi-lbl { font-size: 11px; color: var(--brt-text-muted); font-weight: 500; }
.brt-kpi-val { font-size: 18px; font-weight: 700; margin-top: 3px; }
.brt-kpi-sub { font-size: 11px; color: var(--brt-text-muted); margin-top: 2px; }
.brt-progress { height: 5px; background: var(--brt-surface-track); border-radius: 99px; margin-top: 7px; overflow: hidden; }
.brt-progress-fill { height: 100%; background: #10b981; border-radius: 99px; }

.brt-tabs-row { display: flex; align-items: center; }
.brt-tabs { display: inline-flex; gap: 3px; background: var(--brt-surface); border: 1px solid var(--brt-border); border-radius: 10px; padding: 3px; }
.brt-tab { border: none; background: transparent; color: var(--brt-text-muted); font-size: 12px; font-weight: 600; padding: 6px 12px; border-radius: 7px; cursor: pointer; }
.brt-tab.active { background: var(--brt-btn-bg); color: var(--brt-btn-fg); }

.brt-table-card { overflow: hidden; }
.brt-toolbar { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; padding: 10px 14px; background: var(--brt-surface-alt); border-bottom: 1px solid var(--brt-border); }
.brt-pills { display: flex; gap: 4px; flex-wrap: wrap; }
.brt-pill { border: 1px solid transparent; background: transparent; color: var(--brt-text-muted); font-size: 11.5px; font-weight: 600; padding: 4px 10px; border-radius: 99px; cursor: pointer; }
.brt-pill.active { background: var(--brt-surface); border-color: var(--brt-border); color: var(--brt-accent); }
.brt-search { max-width: 260px; height: 30px; font-size: 12px; }

.brt-table-wrap { overflow-x: auto; }
.brt-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.brt-table thead th { background: var(--brt-surface-alt); border-bottom: 1px solid var(--brt-border); padding: 9px 12px; text-align: left; font-size: 10.5px; font-weight: 700; text-transform: uppercase; color: var(--brt-text-muted); }
.brt-table tbody td { border-bottom: 1px solid var(--brt-divider); padding: 9px 12px; white-space: nowrap; }
.brt-row:hover { background: var(--brt-surface-hover); }
.brt-desc { max-width: 300px; overflow: hidden; text-overflow: ellipsis; }
.brt-empty-row { text-align: center !important; padding: 36px !important; color: var(--brt-text-muted); }
.brt-link { background: none; border: none; padding: 0; color: var(--brt-accent); font-weight: 600; cursor: pointer; }

.brt-badge { display: inline-flex; padding: 2px 8px; border-radius: 99px; font-size: 11px; font-weight: 600; border: 1px solid transparent; }
.brt-badge-ok { background: var(--brt-ok-bg); color: var(--brt-ok-fg); border-color: var(--brt-ok-bd); }
.brt-badge-open { background: var(--brt-surface-track); color: var(--brt-text-muted); border-color: var(--brt-border); }

.brt-btn-sm, .brt-btn-primary { height: 28px; padding: 0 11px; border-radius: 7px; font-size: 11.5px; font-weight: 600; cursor: pointer; border: 1px solid var(--brt-border-input); }
.brt-btn-sm { background: var(--brt-surface); color: var(--brt-text); }
.brt-btn-primary { background: var(--brt-btn-bg); color: var(--brt-btn-fg); border-color: var(--brt-btn-bg); }

.brt-report-card { padding: 16px; }
.brt-report-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
@media (max-width: 900px) { .brt-report-grid { grid-template-columns: 1fr; } }
.brt-report-box { border: 1px solid var(--brt-border); border-radius: 10px; padding: 14px; background: var(--brt-surface-alt); }
.brt-report-box h3 { margin: 0 0 12px; font-size: 11.5px; font-weight: 700; text-transform: uppercase; color: var(--brt-text-muted); }
.brt-rep-line { display: flex; justify-content: space-between; padding: 5px 0; font-size: 13px; }
.brt-rep-total { border-top: 1px solid var(--brt-border); margin-top: 8px; padding-top: 10px; font-weight: 700; font-size: 14px; }

.brt-backdrop { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45); z-index: 1040; }
.brt-drawer { position: fixed; top: 0; right: 0; bottom: 0; width: min(440px, 100vw); background: var(--brt-surface); border-left: 1px solid var(--brt-border); z-index: 1050; display: flex; flex-direction: column; box-shadow: -8px 0 30px rgba(0, 0, 0, 0.2); }
.brt-drawer-head { display: flex; justify-content: space-between; align-items: center; padding: 14px 18px; border-bottom: 1px solid var(--brt-border); }
.brt-drawer-head h3 { margin: 0; font-size: 14px; font-weight: 700; }
.brt-drawer-body { padding: 16px 18px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
.brt-tx-summary { background: var(--brt-surface-alt); border: 1px solid var(--brt-border); border-radius: 10px; padding: 12px; }
.brt-voucher-list { display: flex; flex-direction: column; gap: 8px; }
.brt-voucher-item { display: flex; justify-content: space-between; align-items: center; border: 1px solid var(--brt-border); border-radius: 8px; padding: 10px 12px; }
.brt-entry-form { display: flex; flex-direction: column; gap: 10px; }
</style>

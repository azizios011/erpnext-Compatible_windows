<!-- Bank Transaction Rule — Frappe UI Vue 3 island page.
     Wraps core ERPNext Bank Transaction Rule DocType via bank_islands_api.py
     (zero core edits). Includes live rule simulator calling core
     BankTransactionRule.evaluate_rule, full condition/account editor drawer,
     native Frappe Desk header only, and Espresso light/dark theme. -->
<script setup>
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, reactive, ref } from "vue";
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

const render_error = ref(null);
onErrorCaptured((err, _inst, info) => {
	render_error.value = `${err?.message || String(err)} (${info})`;
	return false;
});

const loading = ref(false);
const tester_open = ref(true);
const rows = ref([]);
const kpis = reactive({ total: 0, bank_entry: 0, payment_entry: 0, transfer: 0 });
const options = reactive({ companies: [], accounts: [], party_types: ["Customer", "Supplier", "Employee", "Shareholder"] });
const filters = reactive({ search: "", company: "ALL", transaction_type: "ALL", classify_as: "ALL" });

const tester = reactive({ description: "", amount: -45, company: "", result: null, ran: false });

const drawer_open = ref(false);
const editing_name = ref("");
const form = reactive({
	name: "",
	rule_name: "",
	priority: 10,
	company: "",
	transaction_type: "Any",
	min_amount: "",
	max_amount: "",
	rule_description: "",
	classify_as: "Bank Entry",
	account: "",
	party_type: "",
	party: "",
	bank_entry_type: "Single Account",
	description_rules: [{ check: "Contains", value: "" }],
	accounts: [],
});

const company_accounts = computed(() =>
	form.company ? options.accounts.filter((a) => a.company === form.company) : options.accounts
);

function fmt(value) {
	const v = Math.round(flt(value) * 1000) / 1000;
	const [i, d] = Math.abs(v).toFixed(3).split(".");
	return `${v < 0 ? "−" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, " ")},${d}`;
}

async function load() {
	loading.value = true;
	try {
		const res =
			(await frappe.xcall(API + "get_btr_list", {
				search: filters.search,
				company: filters.company,
				transaction_type: filters.transaction_type,
				classify_as: filters.classify_as,
			})) || {};
		rows.value = res.rows || [];
		Object.assign(kpis, res.kpis || {});
		if (res.options?.companies) {
			options.companies = res.options.companies;
			if (!tester.company && options.companies.length) tester.company = options.companies[0];
		}
		if (res.options?.accounts) options.accounts = res.options.accounts;
	} catch (err) {
		render_error.value = err?.message || String(err);
	} finally {
		loading.value = false;
	}
}

async function run_test() {
	try {
		tester.result = await frappe.xcall(API + "test_btr", {
			description: tester.description,
			amount: flt(tester.amount),
			company: tester.company || options.companies[0] || "",
		});
		tester.ran = true;
	} catch (err) {
		frappe.msgprint({ message: err?.message || String(err), indicator: "red" });
	}
}

function open_drawer(rule = null) {
	editing_name.value = rule ? rule.name : "";
	form.name = rule ? rule.name : "";
	form.rule_name = rule ? rule.rule_name : "";
	form.priority = rule ? rule.priority : (kpis.total + 1) * 10;
	form.company = rule ? rule.company : options.companies[0] || "";
	form.transaction_type = rule ? rule.transaction_type : "Any";
	form.min_amount = rule && rule.min_amount != null ? rule.min_amount : "";
	form.max_amount = rule && rule.max_amount != null ? rule.max_amount : "";
	form.rule_description = rule ? rule.rule_description || "" : "";
	form.classify_as = rule ? rule.classify_as || "Bank Entry" : "Bank Entry";
	form.account = rule ? rule.account || "" : "";
	form.party_type = rule ? rule.party_type || "" : "";
	form.party = rule ? rule.party || "" : "";
	form.bank_entry_type = rule ? rule.bank_entry_type || "Single Account" : "Single Account";
	form.description_rules = rule?.description_rules?.length
		? rule.description_rules.map((c) => ({ ...c }))
		: [{ check: "Contains", value: "" }];
	form.accounts = rule?.accounts?.length ? rule.accounts.map((a) => ({ ...a })) : [];
	drawer_open.value = true;
}

function close_drawer() {
	drawer_open.value = false;
}

function add_condition() {
	form.description_rules.push({ check: "Contains", value: "" });
}
function remove_condition(idx) {
	if (form.description_rules.length > 1) form.description_rules.splice(idx, 1);
}
function add_account_row() {
	form.accounts.push({ account: "", party_type: "", party: "", debit: "", credit: "", user_remark: "" });
}
function remove_account_row(idx) {
	form.accounts.splice(idx, 1);
}

async function save_rule() {
	if (!form.rule_name.trim()) {
		frappe.msgprint({ message: __("Le nom de la règle est requis."), indicator: "orange" });
		return;
	}
	if (!form.description_rules.some((c) => (c.value || "").trim())) {
		frappe.msgprint({ message: __("Ajoutez au moins une condition de description."), indicator: "orange" });
		return;
	}
	await frappe.xcall(API + "save_btr", {
		doc: {
			name: editing_name.value || undefined,
			rule_name: form.rule_name.trim(),
			priority: Number(form.priority || 0),
			company: form.company,
			transaction_type: form.transaction_type,
			min_amount: form.min_amount,
			max_amount: form.max_amount,
			rule_description: form.rule_description,
			classify_as: form.classify_as,
			account: form.account,
			party_type: form.party_type,
			party: form.party,
			bank_entry_type: form.bank_entry_type,
			description_rules: form.description_rules,
			accounts: form.accounts,
		},
	});
	frappe.show_alert({ message: __("Règle enregistrée."), indicator: "green" });
	close_drawer();
	await load();
}

function delete_rule(r) {
	frappe.confirm(__("Supprimer la règle {0} ?", [r.rule_name]), async () => {
		await frappe.xcall(API + "delete_btr", { name: r.name });
		frappe.show_alert({ message: __("Règle supprimée."), indicator: "blue" });
		await load();
	});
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
	p.add_inner_button(tester_open.value ? __("Masquer simulateur") : __("Tester une ligne"), () => {
		tester_open.value = !tester_open.value;
		nextTick(sync_desk_buttons);
	});
	p.add_inner_button(__("Vue classique"), () => frappe.set_route("List", "Bank Transaction Rule"));
	p.add_inner_button(__("Actualiser"), () => load());
	p.set_primary_action(__("Nouvelle règle"), () => open_drawer(null));
}

onMounted(() => {
	emit("title", __("Bank Transaction Rule"));
	sync_desk_buttons();
	load();
	window.$(document).on("page-change.btr-island", () => nextTick(sync_desk_buttons));
});

onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("page-change.btr-island");
});
</script>

<template>
	<div class="btr-island" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="btr-banner-err">{{ render_error }}</div>

		<!-- KPI Strip -->
		<section class="btr-kpi-grid">
			<div class="btr-card btr-kpi">
				<div class="btr-kpi-lbl">{{ __("Total règles") }}</div>
				<div class="btr-kpi-val btr-mono">{{ kpis.total }}</div>
				<div class="btr-kpi-sub">{{ __("Évaluées par priorité croissante") }}</div>
			</div>
			<div class="btr-card btr-kpi">
				<div class="btr-kpi-lbl">{{ __("Bank Entry") }}</div>
				<div class="btr-kpi-val btr-mono btr-blue-txt">{{ kpis.bank_entry }}</div>
				<div class="btr-kpi-sub">{{ __("Frais, agios, opérations") }}</div>
			</div>
			<div class="btr-card btr-kpi">
				<div class="btr-kpi-lbl">{{ __("Payment Entry") }}</div>
				<div class="btr-kpi-val btr-mono btr-ok-txt">{{ kpis.payment_entry }}</div>
				<div class="btr-kpi-sub">{{ __("Règlements tiers") }}</div>
			</div>
			<div class="btr-card btr-kpi">
				<div class="btr-kpi-lbl">{{ __("Transfer") }}</div>
				<div class="btr-kpi-val btr-mono btr-warn-txt">{{ kpis.transfer }}</div>
				<div class="btr-kpi-sub">{{ __("Virements internes") }}</div>
			</div>
		</section>

		<!-- Live Rule Tester -->
		<section v-show="tester_open" class="btr-card btr-tester">
			<div class="btr-tester-head">
				<div>
					<h2>{{ __("Simulateur de règle en direct") }}</h2>
					<div class="btr-muted">{{ __("Exécute la vraie méthode evaluate_rule sur les règles enregistrées.") }}</div>
				</div>
			</div>
			<div class="btr-tester-grid">
				<div class="btr-field btr-span-5">
					<label>{{ __("Libellé bancaire") }}</label>
					<input v-model="tester.description" type="text" class="btr-input" :placeholder="__('Ex: COMM. TENUE COMPTE NOV 2026')" @keyup.enter="run_test" />
				</div>
				<div class="btr-field btr-span-3">
					<label>{{ __("Montant (− sortie / + entrée)") }}</label>
					<input v-model.number="tester.amount" type="number" step="0.001" class="btr-input btr-right btr-mono" />
				</div>
				<div class="btr-field btr-span-2">
					<label>{{ __("Société") }}</label>
					<select v-model="tester.company" class="btr-input">
						<option v-for="c in options.companies" :key="c" :value="c">{{ c }}</option>
					</select>
				</div>
				<div class="btr-field btr-span-2">
					<button type="button" class="btr-btn-primary" style="width: 100%; height: 34px;" @click="run_test">
						{{ __("Évaluer") }}
					</button>
				</div>
			</div>
			<div v-if="tester.ran && tester.result" class="btr-test-result">
				<template v-if="tester.result.matched">
					<span class="btr-dot is-ok" />
					<strong>{{ __("Règle déclenchée") }} :</strong> {{ tester.result.rule.rule_name }}
					<span class="btr-chip btr-mono">Prio. {{ tester.result.rule.priority }}</span>
					<span class="btr-chip">{{ tester.result.rule.classify_as }}</span>
					<span v-if="tester.result.condition" class="btr-muted">
						({{ tester.result.condition.check }}: "{{ tester.result.condition.value }}")
					</span>
				</template>
				<template v-else>
					<span class="btr-dot is-muted" />
					<span class="btr-muted">{{ __("Aucune règle ne correspond à cette ligne.") }}</span>
				</template>
			</div>
		</section>

		<!-- Rules Table -->
		<section class="btr-card btr-table-card">
			<div class="btr-toolbar">
				<div class="btr-toolbar-left">
					<input v-model="filters.search" type="text" class="btr-input btr-search" :placeholder="__('Rechercher règle, mot-clé, compte…')" @input="load" />
					<select v-model="filters.company" class="btr-input btr-select-sm" @change="load">
						<option value="ALL">{{ __("Toutes sociétés") }}</option>
						<option v-for="c in options.companies" :key="c" :value="c">{{ c }}</option>
					</select>
					<select v-model="filters.transaction_type" class="btr-input btr-select-sm" @change="load">
						<option value="ALL">{{ __("Tous sens") }}</option>
						<option value="Any">Any</option>
						<option value="Withdrawal">Withdrawal</option>
						<option value="Deposit">Deposit</option>
					</select>
					<select v-model="filters.classify_as" class="btr-input btr-select-sm" @change="load">
						<option value="ALL">{{ __("Tous types") }}</option>
						<option value="Bank Entry">Bank Entry</option>
						<option value="Payment Entry">Payment Entry</option>
						<option value="Transfer">Transfer</option>
					</select>
				</div>
				<span class="btr-muted">{{ rows.length }} {{ __("règle(s)") }}</span>
			</div>

			<div class="btr-table-wrap">
				<table class="btr-table">
					<thead>
						<tr>
							<th class="btr-center">{{ __("Prio.") }}</th>
							<th>{{ __("Règle") }}</th>
							<th>{{ __("Conditions de description") }}</th>
							<th>{{ __("Imputation cible") }}</th>
							<th class="btr-center">{{ __("Type") }}</th>
							<th class="btr-right">{{ __("Actions") }}</th>
						</tr>
					</thead>
					<tbody>
						<tr v-if="loading"><td colspan="6" class="btr-empty-row">{{ __("Chargement…") }}</td></tr>
						<tr v-else-if="!rows.length"><td colspan="6" class="btr-empty-row">{{ __("Aucune règle configurée. Cliquez sur Nouvelle règle.") }}</td></tr>
						<tr v-for="r in rows" :key="r.name" class="btr-row">
							<td class="btr-center"><span class="btr-chip btr-mono">{{ r.priority }}</span></td>
							<td>
								<div class="btr-strong">{{ r.rule_name }}</div>
								<div class="btr-muted btr-mono">{{ r.company }} · {{ r.transaction_type }}</div>
							</td>
							<td>
								<div class="btr-conds">
									<span v-for="(c, idx) in r.description_rules" :key="idx" class="btr-kw-chip btr-mono">
										{{ c.check }}: {{ c.value }}
									</span>
								</div>
								<div v-if="r.min_amount || r.max_amount" class="btr-muted btr-mono" style="margin-top: 3px;">
									{{ r.min_amount ? "≥ " + fmt(r.min_amount) : "" }} {{ r.max_amount ? "≤ " + fmt(r.max_amount) : "" }}
								</div>
							</td>
							<td>
								<div class="btr-mono btr-strong">{{ r.account || r.party || "—" }}</div>
								<div class="btr-muted">{{ r.bank_entry_type }}</div>
							</td>
							<td class="btr-center"><span class="btr-badge">{{ r.classify_as }}</span></td>
							<td class="btr-right btr-nowrap">
								<button type="button" class="btr-btn-sm" @click="open_drawer(r)">{{ __("Modifier") }}</button>
								<button type="button" class="btr-btn-sm btr-btn-danger" @click="delete_rule(r)">{{ __("Suppr.") }}</button>
							</td>
						</tr>
					</tbody>
				</table>
			</div>
		</section>

		<!-- Editor Drawer -->
		<div v-if="drawer_open" class="btr-backdrop" @click="close_drawer" />
		<aside v-if="drawer_open" class="btr-drawer">
			<div class="btr-drawer-head">
				<h3>{{ editing_name ? __("Modifier la règle") : __("Nouvelle règle bancaire") }}</h3>
				<button type="button" class="btr-btn-sm" @click="close_drawer">✕</button>
			</div>
			<div class="btr-drawer-body">
				<div class="btr-form-row-2">
					<div class="btr-field">
						<label>{{ __("Nom de la règle") }} *</label>
						<input v-model="form.rule_name" type="text" class="btr-input" :disabled="Boolean(editing_name)" />
					</div>
					<div class="btr-field">
						<label>{{ __("Priorité") }} *</label>
						<input v-model.number="form.priority" type="number" class="btr-input btr-mono" />
					</div>
				</div>
				<div class="btr-form-row-2">
					<div class="btr-field">
						<label>{{ __("Société") }} *</label>
						<select v-model="form.company" class="btr-input">
							<option v-for="c in options.companies" :key="c" :value="c">{{ c }}</option>
						</select>
					</div>
					<div class="btr-field">
						<label>{{ __("Transaction Type") }} *</label>
						<select v-model="form.transaction_type" class="btr-input">
							<option value="Any">Any</option>
							<option value="Withdrawal">Withdrawal</option>
							<option value="Deposit">Deposit</option>
						</select>
					</div>
				</div>
				<div class="btr-form-row-2">
					<div class="btr-field">
						<label>{{ __("Min Amount") }}</label>
						<input v-model="form.min_amount" type="number" step="0.001" class="btr-input btr-mono" />
					</div>
					<div class="btr-field">
						<label>{{ __("Max Amount") }}</label>
						<input v-model="form.max_amount" type="number" step="0.001" class="btr-input btr-mono" />
					</div>
				</div>

				<div class="btr-subpanel">
					<div class="btr-subpanel-head">
						<span>{{ __("Conditions de description") }} *</span>
						<button type="button" class="btr-btn-sm" @click="add_condition">+ {{ __("Condition") }}</button>
					</div>
					<div v-for="(c, idx) in form.description_rules" :key="idx" class="btr-cond-row">
						<select v-model="c.check" class="btr-input" style="max-width: 135px;">
							<option value="Contains">Contains</option>
							<option value="Starts With">Starts With</option>
							<option value="Ends With">Ends With</option>
							<option value="Regex">Regex</option>
						</select>
						<input v-model="c.value" type="text" class="btr-input btr-mono" :placeholder="__('Mot-clé / regex…')" />
						<button type="button" class="btr-btn-sm" @click="remove_condition(idx)">✕</button>
					</div>
				</div>

				<div class="btr-subpanel">
					<div class="btr-subpanel-head"><span>{{ __("Action comptable") }}</span></div>
					<div class="btr-form-row-2">
						<div class="btr-field">
							<label>{{ __("Classify As") }}</label>
							<select v-model="form.classify_as" class="btr-input">
								<option value="Bank Entry">Bank Entry</option>
								<option value="Payment Entry">Payment Entry</option>
								<option value="Transfer">Transfer</option>
							</select>
						</div>
						<div class="btr-field">
							<label>{{ __("Bank Entry Type") }}</label>
							<select v-model="form.bank_entry_type" class="btr-input">
								<option value="Single Account">Single Account</option>
								<option value="Multiple Accounts">Multiple Accounts</option>
							</select>
						</div>
					</div>
					<div class="btr-field">
						<label>{{ __("Compte (Account)") }}</label>
						<select v-model="form.account" class="btr-input">
							<option value="">—</option>
							<option v-for="a in company_accounts" :key="a.name" :value="a.name">{{ a.name }}</option>
						</select>
					</div>
					<div class="btr-form-row-2">
						<div class="btr-field">
							<label>{{ __("Party Type") }}</label>
							<select v-model="form.party_type" class="btr-input">
								<option value="">—</option>
								<option v-for="pt in options.party_types" :key="pt" :value="pt">{{ pt }}</option>
							</select>
						</div>
						<div class="btr-field">
							<label>{{ __("Party") }}</label>
							<input v-model="form.party" type="text" class="btr-input" />
						</div>
					</div>
				</div>

				<div v-if="form.bank_entry_type === 'Multiple Accounts'" class="btr-subpanel">
					<div class="btr-subpanel-head">
						<span>{{ __("Lignes de comptes multiples") }}</span>
						<button type="button" class="btr-btn-sm" @click="add_account_row">+ {{ __("Ligne") }}</button>
					</div>
					<div v-for="(a, idx) in form.accounts" :key="idx" class="btr-cond-row">
						<select v-model="a.account" class="btr-input">
							<option value="">—</option>
							<option v-for="opt in company_accounts" :key="opt.name" :value="opt.name">{{ opt.name }}</option>
						</select>
						<input v-model="a.debit" type="text" class="btr-input btr-mono" placeholder="Debit" style="max-width: 90px;" />
						<input v-model="a.credit" type="text" class="btr-input btr-mono" placeholder="Credit" style="max-width: 90px;" />
						<button type="button" class="btr-btn-sm" @click="remove_account_row(idx)">✕</button>
					</div>
				</div>
			</div>
			<div class="btr-drawer-foot">
				<button type="button" class="btr-btn-sm" @click="close_drawer">{{ __("Annuler") }}</button>
				<button type="button" class="btr-btn-primary" @click="save_rule">{{ __("Enregistrer la règle") }}</button>
			</div>
		</aside>
	</div>
</template>

<style scoped>
.btr-island {
	--btr-surface: #ffffff;
	--btr-surface-alt: #f8fafc;
	--btr-surface-hover: #f8fafc;
	--btr-surface-track: #f1f5f9;
	--btr-border: #e2e8f0;
	--btr-border-input: #d1d5db;
	--btr-divider: #f1f5f9;
	--btr-text: #0f172a;
	--btr-text-muted: #64748b;
	--btr-accent: #2563eb;
	--btr-ok-fg: #047857;
	--btr-warn-fg: #b45309;
	--btr-btn-bg: #0f172a;
	--btr-btn-fg: #ffffff;

	display: flex;
	flex-direction: column;
	gap: 12px;
	box-sizing: border-box;
	padding: 12px 16px 24px;
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	color: var(--btr-text);
}
.btr-island.is-dark,
:global([data-theme="dark"] .btr-island) {
	--btr-surface: #1f1f1f;
	--btr-surface-alt: #242424;
	--btr-surface-hover: #292929;
	--btr-surface-track: #292929;
	--btr-border: #383838;
	--btr-border-input: #424242;
	--btr-divider: #2e2e2e;
	--btr-text: #f3f3f3;
	--btr-text-muted: #a3a3a3;
	--btr-accent: #60a5fa;
	--btr-ok-fg: #7edaa1;
	--btr-warn-fg: #fcd34d;
	--btr-btn-bg: #f3f3f3;
	--btr-btn-fg: #171717;
}
.btr-mono { font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }
.btr-card { background: var(--btr-surface); border: 1px solid var(--btr-border); border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.btr-banner-err { background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; border-radius: 10px; padding: 10px 14px; font-size: 12.5px; }

.btr-kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
@media (max-width: 1024px) { .btr-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.btr-kpi { padding: 12px 14px; }
.btr-kpi-lbl { font-size: 11px; color: var(--btr-text-muted); font-weight: 500; }
.btr-kpi-val { font-size: 18px; font-weight: 700; margin-top: 3px; }
.btr-kpi-sub { font-size: 11px; color: var(--btr-text-muted); margin-top: 2px; }
.btr-blue-txt { color: var(--btr-accent); }
.btr-ok-txt { color: var(--btr-ok-fg); }
.btr-warn-txt { color: var(--btr-warn-fg); }

.btr-tester { padding: 14px; }
.btr-tester-head { margin-bottom: 10px; }
.btr-tester-head h2 { margin: 0 0 2px; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }
.btr-tester-grid { display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); gap: 10px; align-items: flex-end; }
.btr-span-5 { grid-column: span 5; }
.btr-span-3 { grid-column: span 3; }
.btr-span-2 { grid-column: span 2; }
@media (max-width: 900px) { .btr-span-5, .btr-span-3, .btr-span-2 { grid-column: span 12; } }
.btr-test-result { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; padding: 9px 12px; border-radius: 8px; border: 1px solid var(--btr-border); background: var(--btr-surface-alt); font-size: 12.5px; }
.btr-dot { width: 8px; height: 8px; border-radius: 99px; display: inline-block; }
.btr-dot.is-ok { background: #10b981; }
.btr-dot.is-muted { background: #94a3b8; }

.btr-field { display: flex; flex-direction: column; gap: 4px; }
.btr-field label { font-size: 10.5px; font-weight: 700; text-transform: uppercase; color: var(--btr-text-muted); }
.btr-input { height: 34px; background: var(--btr-surface); border: 1px solid var(--btr-border-input); border-radius: 8px; padding: 0 10px; font-size: 12.5px; color: var(--btr-text); width: 100%; box-sizing: border-box; }
.btr-input:focus { outline: none; border-color: var(--btr-accent); }
.btr-right { text-align: right !important; }
.btr-center { text-align: center !important; }
.btr-muted { color: var(--btr-text-muted); font-size: 11.5px; }
.btr-strong { font-weight: 600; }
.btr-nowrap { white-space: nowrap; }

.btr-table-card { overflow: hidden; }
.btr-toolbar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; padding: 10px 14px; background: var(--btr-surface-alt); border-bottom: 1px solid var(--btr-border); }
.btr-toolbar-left { display: flex; flex-wrap: wrap; gap: 8px; flex: 1; }
.btr-search { max-width: 260px; height: 32px; }
.btr-select-sm { width: auto; min-width: 130px; height: 32px; }

.btr-table-wrap { overflow-x: auto; }
.btr-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.btr-table thead th { background: var(--btr-surface-alt); border-bottom: 1px solid var(--btr-border); padding: 9px 12px; text-align: left; font-size: 10.5px; font-weight: 700; text-transform: uppercase; color: var(--btr-text-muted); }
.btr-table tbody td { border-bottom: 1px solid var(--btr-divider); padding: 10px 12px; vertical-align: middle; }
.btr-row:hover { background: var(--btr-surface-hover); }
.btr-empty-row { text-align: center !important; padding: 36px !important; color: var(--btr-text-muted); }

.btr-conds { display: flex; flex-wrap: wrap; gap: 4px; }
.btr-kw-chip { font-size: 10.5px; padding: 2px 7px; border-radius: 5px; background: var(--btr-surface-track); border: 1px solid var(--btr-border); color: var(--btr-accent); }
.btr-chip, .btr-badge { display: inline-flex; padding: 2px 8px; border-radius: 99px; font-size: 11px; font-weight: 600; background: var(--btr-surface-track); border: 1px solid var(--btr-border); }

.btr-btn-sm, .btr-btn-primary { height: 28px; padding: 0 11px; border-radius: 7px; font-size: 11.5px; font-weight: 600; cursor: pointer; border: 1px solid var(--btr-border-input); margin-left: 4px; }
.btr-btn-sm { background: var(--btr-surface); color: var(--btr-text); }
.btr-btn-danger:hover { background: #fef2f2; color: #b91c1c; border-color: #fecaca; }
.btr-btn-primary { background: var(--btr-btn-bg); color: var(--btr-btn-fg); border-color: var(--btr-btn-bg); }

.btr-backdrop { position: fixed; inset: 0; background: rgba(15, 23, 42, 0.45); z-index: 1040; }
.btr-drawer { position: fixed; top: 0; right: 0; bottom: 0; width: min(520px, 100vw); background: var(--btr-surface); border-left: 1px solid var(--btr-border); z-index: 1050; display: flex; flex-direction: column; box-shadow: -8px 0 30px rgba(0, 0, 0, 0.2); }
.btr-drawer-head { display: flex; justify-content: space-between; align-items: center; padding: 14px 18px; border-bottom: 1px solid var(--btr-border); }
.btr-drawer-head h3 { margin: 0; font-size: 14px; font-weight: 700; }
.btr-drawer-body { flex: 1; padding: 16px 18px; overflow-y: auto; display: flex; flex-direction: column; gap: 12px; }
.btr-drawer-foot { display: flex; justify-content: flex-end; gap: 8px; padding: 12px 18px; border-top: 1px solid var(--btr-border); background: var(--btr-surface-alt); }
.btr-form-row-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.btr-subpanel { border: 1px solid var(--btr-border); border-radius: 10px; padding: 12px; background: var(--btr-surface-alt); display: flex; flex-direction: column; gap: 8px; }
.btr-subpanel-head { display: flex; justify-content: space-between; align-items: center; font-size: 11px; font-weight: 700; text-transform: uppercase; color: var(--btr-text-muted); }
.btr-cond-row { display: flex; gap: 6px; align-items: center; }
</style>

<!-- Solde Initial Banque — Frappe UI Vue 3 island page.
     Backed by bank_islands_api.py + rapprochement_api.set_solde_initial
     over the Solde Initial Banque DocType (unique per Exercice + Compte).
     Native Frappe Desk header only, Espresso light/dark theme. -->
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
const MONTHS = [
	"Janvier", "Fevrier", "Mars", "Avril", "Mai", "Juin",
	"Juillet", "Aout", "Septembre", "Octobre", "Novembre", "Decembre",
];

const render_error = ref(null);
onErrorCaptured((err, _inst, info) => {
	render_error.value = `${err?.message || String(err)} (${info})`;
	return false;
});

const mode = ref("list"); // "list" | "detail"
const loading = ref(false);
const saving = ref(false);
const rows = ref([]);
const options = reactive({ accounts: [], months: MONTHS });
const kpis = reactive({
	count: 0,
	debit_count: 0,
	credit_count: 0,
	total_initial: 0,
	total_book: 0,
	total_gap: 0,
	bank_accounts_count: 0,
});
const filters = reactive({ search: "", sens: "ALL", mois: "ALL" });

const form = reactive({
	name: "",
	account: "",
	solde_initial: 0,
	sens: "Debit",
	mois: "Janvier",
	book_balance: 0,
	solde_releve_theorique: 0,
	count_non_rapprochees: 0,
	count_rapprochees: 0,
	as_of: "",
});
const is_new = computed(() => !form.name);

const context_obj = () => window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
const has_context = computed(() => {
	const ctx = context_obj() || {};
	return Boolean(ctx.entreprise && ctx.exercice);
});
const context_headline = computed(() => {
	const ctx = context_obj() || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
});

const signed_form_initial = computed(() => {
	const amt = Math.abs(flt(form.solde_initial));
	return form.sens === "Credit" ? -amt : amt;
});
const form_gap = computed(() => signed_form_initial.value - flt(form.book_balance));
const form_balanced = computed(() => Math.abs(form_gap.value) < 0.0005);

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

function account_label(acc) {
	return options.accounts.find((a) => a.value === acc)?.label || acc || "—";
}

// ── Read ─────────────────────────────────────────────────────────────────────
async function load_list() {
	if (!has_context.value) return;
	loading.value = true;
	try {
		const res =
			(await frappe.xcall(API + "get_solde_initial_list", {
				search: filters.search,
				sens: filters.sens,
				mois: filters.mois,
			})) || {};
		rows.value = res.rows || [];
		Object.assign(kpis, res.kpis || {});
		if (res.options?.accounts) options.accounts = res.options.accounts;
		if (res.options?.months) options.months = res.options.months;
	} catch (err) {
		render_error.value = err?.message || String(err);
	} finally {
		loading.value = false;
	}
}

async function refresh_book_balance() {
	if (!form.account) {
		form.book_balance = 0;
		form.solde_releve_theorique = 0;
		form.count_non_rapprochees = 0;
		form.count_rapprochees = 0;
		return;
	}
	try {
		const res =
			(await frappe.xcall(API + "get_solde_initial_book_balance", {
				account: form.account,
				mois: form.mois,
			})) || {};
		form.book_balance = flt(res.solde_comptable);
		form.solde_releve_theorique = flt(res.solde_releve_theorique);
		form.count_non_rapprochees = Number(res.count_non_rapprochees || 0);
		form.count_rapprochees = Number(res.count_rapprochees || 0);
		form.as_of = res.as_of || "";
	} catch (err) {
		render_error.value = err?.message || String(err);
	}
}

// ── Navigation ───────────────────────────────────────────────────────────────
function open_list() {
	mode.value = "list";
	update_title();
	nextTick(sync_desk_buttons);
	load_list();
}

function open_detail(row) {
	form.name = row.name || "";
	form.account = row.account || "";
	form.solde_initial = flt(row.solde_initial);
	form.sens = row.sens || "Debit";
	form.mois = row.mois || "Janvier";
	form.book_balance = flt(row.book_balance);
	form.solde_releve_theorique = flt(row.solde_releve_theorique);
	form.count_non_rapprochees = Number(row.count_non_rapprochees || 0);
	form.count_rapprochees = Number(row.count_rapprochees || 0);
	form.as_of = row.as_of || "";
	mode.value = "detail";
	update_title();
	nextTick(sync_desk_buttons);
}

function start_new() {
	const used = new Set(rows.value.map((r) => r.account));
	const free = options.accounts.find((a) => !used.has(a.value))?.value || "";
	form.name = "";
	form.account = free;
	form.solde_initial = 0;
	form.sens = "Debit";
	form.mois = "Janvier";
	form.book_balance = 0;
	form.solde_releve_theorique = 0;
	form.count_non_rapprochees = 0;
	form.count_rapprochees = 0;
	form.as_of = "";
	mode.value = "detail";
	update_title();
	nextTick(sync_desk_buttons);
	if (free) refresh_book_balance();
}

function use_book_balance() {
	const bal = flt(form.book_balance);
	form.solde_initial = Math.abs(Math.round(bal * 1000) / 1000);
	form.sens = bal < 0 ? "Credit" : "Debit";
}

// ── Writes ───────────────────────────────────────────────────────────────────
async function save_record() {
	if (!form.account) {
		frappe.msgprint({ message: __("Choisissez un compte de banque."), indicator: "orange" });
		return;
	}
	if (flt(form.solde_initial) < 0) {
		frappe.msgprint({
			message: __("Le solde initial est un montant positif ; utilisez le sens (Débit / Crédit)."),
			indicator: "orange",
		});
		return;
	}
	saving.value = true;
	try {
		const res = await frappe.xcall(API + "save_solde_initial", {
			account: form.account,
			solde_initial: flt(form.solde_initial),
			mois: form.mois,
			sens: form.sens,
		});
		form.name = res.name;
		frappe.show_alert({
			message: __("Solde initial enregistré : {0}", [res.name]),
			indicator: "green",
		});
		await load_list();
		await refresh_book_balance();
		update_title();
	} finally {
		saving.value = false;
	}
}

function delete_record(name = form.name) {
	if (!name) return;
	frappe.confirm(__("Supprimer le solde initial {0} ?", [name]), async () => {
		await frappe.xcall(API + "delete_solde_initial", { name });
		frappe.show_alert({ message: __("Supprimé : {0}", [name]), indicator: "blue" });
		open_list();
	});
}

function open_rapprochement(account) {
	frappe.route_options = { account };
	frappe.set_route("rapprochement_manuel");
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
	if (!has_context.value) return;

	if (mode.value === "list") {
		p.add_inner_button(__("Rapprochement Manuel"), () => frappe.set_route("rapprochement_manuel"));
		p.add_inner_button(__("Actualiser"), () => load_list());
		p.set_primary_action(__("Nouveau"), () => start_new());
	} else {
		p.add_inner_button(__("Liste"), () => open_list());
		p.add_inner_button(__("Charger solde 532*"), () => refresh_book_balance());
		if (!is_new.value) {
			p.add_inner_button(__("Supprimer"), () => delete_record(form.name));
		}
		p.set_primary_action(__("Enregistrer"), () => save_record());
	}
}

function update_title() {
	const base =
		mode.value === "detail"
			? `${__("Solde Initial Banque")} / ${form.name || __("Nouveau")}`
			: __("Solde Initial Banque");
	emit("title", [base, context_headline.value].filter(Boolean).join(" · "));
}

watch([has_context, mode], () => nextTick(sync_desk_buttons));

function on_context_changed() {
	update_title();
	sync_desk_buttons();
	mode.value = "list";
	load_list();
}

onMounted(() => {
	update_title();
	sync_desk_buttons();
	load_list();
	window.$(document).on("axeane-context-changed.sib-island", on_context_changed);
	window.$(document).on("page-change.sib-island", () => nextTick(sync_desk_buttons));
});

onBeforeUnmount(() => {
	clear_desk_buttons();
	window.$(document).off("axeane-context-changed.sib-island");
	window.$(document).off("page-change.sib-island");
});
</script>

<template>
	<div class="sib-island" :class="{ 'is-dark': is_dark }">
		<div v-if="render_error" class="sib-banner-err">{{ render_error }}</div>

		<div v-if="!has_context" class="sib-empty-context">
			<div class="sib-empty-title">{{ __("Aucun contexte comptable sélectionné") }}</div>
			<div class="sib-empty-sub">{{ __("Choisissez une entreprise et un exercice dans le contexte comptable.") }}</div>
		</div>

		<!-- ═══ LIST VIEW ═══ -->
		<template v-else-if="mode === 'list'">
			<section class="sib-kpi-grid">
				<div class="sib-card sib-kpi">
					<div class="sib-kpi-lbl">{{ __("Comptes initialisés") }}</div>
					<div class="sib-kpi-val sib-mono">{{ kpis.count }} / {{ kpis.bank_accounts_count }}</div>
					<div class="sib-kpi-sub">{{ kpis.debit_count }} {{ __("débit") }} · {{ kpis.credit_count }} {{ __("crédit") }}</div>
				</div>
				<div class="sib-card sib-kpi">
					<div class="sib-kpi-lbl">{{ __("Total Soldes Relevés") }}</div>
					<div class="sib-kpi-val sib-mono">{{ fmt(kpis.total_initial, true) }}</div>
					<div class="sib-kpi-sub">{{ __("TND · Signé selon sens relevé") }}</div>
				</div>
				<div class="sib-card sib-kpi">
					<div class="sib-kpi-lbl">{{ __("Total Soldes Comptables") }}</div>
					<div class="sib-kpi-val sib-mono">{{ fmt(kpis.total_book, true) }}</div>
					<div class="sib-kpi-sub">{{ __("Comptes 532* (Grand Livre)") }}</div>
				</div>
				<div class="sib-card sib-kpi">
					<div class="sib-kpi-lbl">{{ __("Écart global") }}</div>
					<div class="sib-kpi-val sib-mono" :class="Math.abs(kpis.total_gap) < 0.0005 ? 'sib-ok-txt' : 'sib-warn-txt'">
						{{ fmt(kpis.total_gap, true) }}
					</div>
					<div class="sib-kpi-sub">{{ __("Relevé initial − Comptable") }}</div>
				</div>
			</section>

			<section class="sib-card sib-table-card">
				<div class="sib-toolbar">
					<div class="sib-toolbar-left">
						<input
							v-model="filters.search"
							type="text"
							class="sib-input sib-search"
							:placeholder="__('Rechercher référence, compte banque, mois…')"
							@input="load_list"
						/>
						<select v-model="filters.mois" class="sib-input sib-select-sm" @change="load_list">
							<option value="ALL">{{ __("Tous les mois") }}</option>
							<option v-for="m in options.months" :key="m" :value="m">{{ __(m) }}</option>
						</select>
						<select v-model="filters.sens" class="sib-input sib-select-sm" @change="load_list">
							<option value="ALL">{{ __("Tous sens") }}</option>
							<option value="Debit">{{ __("Débit (créditeur banque)") }}</option>
							<option value="Credit">{{ __("Crédit (débiteur banque)") }}</option>
						</select>
					</div>
					<div class="sib-meta">{{ rows.length }} {{ __("compte(s)") }}</div>
				</div>

				<div class="sib-table-wrap">
					<table class="sib-table">
						<thead>
							<tr>
								<th>{{ __("Référence") }}</th>
								<th>{{ __("Compte Bancaire") }}</th>
								<th>{{ __("Mois") }}</th>
								<th class="sib-center">{{ __("Sens") }}</th>
								<th class="sib-num">{{ __("Solde Relevé Initial") }}</th>
								<th class="sib-num">{{ __("Solde Comptable") }}</th>
								<th class="sib-num">{{ __("Écart") }}</th>
								<th class="sib-center">{{ __("Non rappr.") }}</th>
								<th class="sib-num">{{ __("Action") }}</th>
							</tr>
						</thead>
						<tbody>
							<tr v-if="loading">
								<td colspan="9" class="sib-empty-row">{{ __("Chargement…") }}</td>
							</tr>
							<tr v-else-if="!rows.length">
								<td colspan="9" class="sib-empty-row">
									{{ __("Aucun solde initial enregistré pour cet exercice. Cliquez sur Nouveau.") }}
								</td>
							</tr>
							<tr v-for="r in rows" :key="r.name" class="sib-row" @click="open_detail(r)">
								<td class="sib-mono sib-link-txt">{{ r.name }}</td>
								<td>
									<div class="sib-strong">{{ r.account_label }}</div>
									<div class="sib-sub sib-mono">{{ r.account }}</div>
								</td>
								<td>{{ r.mois }}</td>
								<td class="sib-center">
									<span class="sib-badge" :class="r.sens === 'Debit' ? 'sib-badge-ok' : 'sib-badge-err'">
										{{ r.sens === "Debit" ? __("Débit (+)") : __("Crédit (−)") }}
									</span>
								</td>
								<td class="sib-num sib-mono sib-strong">{{ fmt(r.solde_initial) }}</td>
								<td class="sib-num sib-mono">{{ fmt(r.book_balance, true) }}</td>
								<td class="sib-num">
									<span class="sib-pill" :class="Math.abs(r.ecart) < 0.0005 ? 'sib-badge-ok' : 'sib-badge-warn'">
										{{ fmt(r.ecart, true) }}
									</span>
								</td>
								<td class="sib-center sib-mono sib-muted">{{ r.count_non_rapprochees }}</td>
								<td class="sib-num" @click.stop>
									<button type="button" class="sib-btn-sm" @click="open_detail(r)">{{ __("Ouvrir") }}</button>
								</td>
							</tr>
						</tbody>
					</table>
				</div>
			</section>
		</template>

		<!-- ═══ DETAIL / EDIT VIEW ═══ -->
		<template v-else>
			<!-- Reconciliation Equation Bridge -->
			<section class="sib-card sib-bridge">
				<div class="sib-bridge-grid">
					<div class="sib-bridge-box">
						<div class="sib-kpi-lbl">{{ __("Solde Relevé Initial (signé)") }}</div>
						<div class="sib-bridge-val sib-mono">{{ fmt(signed_form_initial, true) }}</div>
						<div class="sib-kpi-sub">{{ form.sens === "Debit" ? __("Argent disponible") : __("Découvert bancaire") }}</div>
					</div>
					<div class="sib-bridge-op">−</div>
					<div class="sib-bridge-box">
						<div class="sib-kpi-lbl">{{ __("Solde Comptable (Grand Livre)") }}</div>
						<div class="sib-bridge-val sib-mono">{{ fmt(form.book_balance, true) }}</div>
						<div class="sib-kpi-sub">{{ form.as_of ? __("Arrêté au {0}", [fmt_date(form.as_of)]) : __("Comptes 532*") }}</div>
					</div>
					<div class="sib-bridge-op">=</div>
					<div class="sib-bridge-box">
						<div class="sib-kpi-lbl">{{ __("Écart constaté") }}</div>
						<div class="sib-bridge-val sib-mono" :class="form_balanced ? 'sib-ok-txt' : 'sib-warn-txt'">
							{{ fmt(form_gap, true) }} TND
						</div>
						<div class="sib-kpi-sub">{{ form.count_non_rapprochees }} {{ __("ligne(s) non rapprochée(s)") }}</div>
					</div>
				</div>
				<div class="sib-bridge-foot">
					<div class="sib-status-line">
						<span class="sib-status-dot" :class="form_balanced ? 'is-ok' : 'is-warn'" />
						<span>
							{{
								form_balanced
									? __("Équilibré avec le Grand Livre à la date de référence.")
									: __("Écart à expliquer par les opérations en suspens dans Rapprochement Manuel / Bank Reconciliation Statement.")
							}}
						</span>
					</div>
					<button
						v-if="form.account"
						type="button"
						class="sib-btn-sm"
						@click="open_rapprochement(form.account)"
					>
						{{ __("Voir dans Rapprochement Manuel") }}
					</button>
				</div>
			</section>

			<!-- Form + Sign convention -->
			<section class="sib-detail-grid">
				<div class="sib-card sib-form-card">
					<div class="sib-card-head">
						<h2>{{ __("Paramètres du solde d'ouverture") }}</h2>
						<span class="sib-mono sib-muted">{{ __("Devise : TND (3 décimales)") }}</span>
					</div>
					<div class="sib-form-grid">
						<div class="sib-field sib-col-span-2">
							<label>{{ __("Compte de banque (Chart of Account)") }} *</label>
							<select
								v-model="form.account"
								class="sib-input"
								:disabled="!is_new"
								@change="refresh_book_balance"
							>
								<option value="">{{ __("Sélectionner un compte bancaire…") }}</option>
								<option v-for="a in options.accounts" :key="a.value" :value="a.value">
									{{ a.label }}
								</option>
							</select>
						</div>

						<div class="sib-field">
							<label>{{ __("Mois d'application") }} *</label>
							<select v-model="form.mois" class="sib-input" @change="refresh_book_balance">
								<option v-for="m in options.months" :key="m" :value="m">{{ __(m) }}</option>
							</select>
						</div>

						<div class="sib-field">
							<label>{{ __("Sens (relevé banque)") }} *</label>
							<select v-model="form.sens" class="sib-input">
								<option value="Debit">{{ __("Debit — solde créditeur banque (+)") }}</option>
								<option value="Credit">{{ __("Credit — solde débiteur banque (−)") }}</option>
							</select>
						</div>

						<div class="sib-field sib-col-span-2">
							<label>{{ __("Solde initial (montant positif, TND)") }} *</label>
							<div class="sib-input-row">
								<input
									v-model.number="form.solde_initial"
									type="number"
									step="0.001"
									min="0"
									class="sib-input sib-mono sib-input-amt"
								/>
								<button type="button" class="sib-btn-sm sib-nowrap" @click="use_book_balance">
									{{ __("Aligner sur 532*") }}
								</button>
							</div>
						</div>
					</div>
				</div>

				<div class="sib-card sib-help-card">
					<div class="sib-card-head">
						<h2>{{ __("Convention de signe") }}</h2>
					</div>
					<p class="sib-help-text">
						<strong class="sib-ok-txt">{{ __("Debit (+)") }}</strong> :
						{{ __("Solde créditeur sur le relevé bancaire (argent disponible sur le compte).") }}
					</p>
					<p class="sib-help-text">
						<strong class="sib-err-txt">{{ __("Credit (−)") }}</strong> :
						{{ __("Solde débiteur sur le relevé bancaire (découvert).") }}
					</p>
					<div class="sib-help-box">
						<div class="sib-kpi-lbl">{{ __("Solde relevé théorique calculé") }}</div>
						<div class="sib-mono sib-strong" style="font-size: 16px; margin-top: 4px;">
							{{ fmt(form.solde_releve_theorique, true) }} TND
						</div>
						<div class="sib-kpi-sub" style="margin-top: 4px;">
							{{ form.count_rapprochees }} {{ __("rapprochée(s)") }} · {{ form.count_non_rapprochees }} {{ __("en attente") }}
						</div>
					</div>
				</div>
			</section>
		</template>
	</div>
</template>

<style scoped>
.sib-island {
	--sib-surface: #ffffff;
	--sib-surface-alt: #f8fafc;
	--sib-surface-hover: #f8fafc;
	--sib-surface-track: #f1f5f9;
	--sib-border: #e2e8f0;
	--sib-border-input: #d1d5db;
	--sib-divider: #f1f5f9;
	--sib-text: #0f172a;
	--sib-text-muted: #64748b;
	--sib-accent: #2563eb;
	--sib-ok-bg: #ecfdf5;
	--sib-ok-fg: #047857;
	--sib-ok-bd: #a7f3d0;
	--sib-warn-bg: #fffbeb;
	--sib-warn-fg: #92400e;
	--sib-warn-bd: #fde68a;
	--sib-err-bg: #fef2f2;
	--sib-err-fg: #be123c;
	--sib-err-bd: #fecaca;

	display: flex;
	flex-direction: column;
	gap: 12px;
	box-sizing: border-box;
	padding: 12px 16px 24px;
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	color: var(--sib-text);
	-webkit-font-smoothing: antialiased;
}

.sib-island.is-dark,
:global([data-theme="dark"] .sib-island) {
	--sib-surface: #1f1f1f;
	--sib-surface-alt: #242424;
	--sib-surface-hover: #292929;
	--sib-surface-track: #292929;
	--sib-border: #383838;
	--sib-border-input: #424242;
	--sib-divider: #2e2e2e;
	--sib-text: #f3f3f3;
	--sib-text-muted: #a3a3a3;
	--sib-accent: #60a5fa;
	--sib-ok-bg: #0a3020;
	--sib-ok-fg: #7edaa1;
	--sib-ok-bd: #173b2c;
	--sib-warn-bg: #3d2c0a;
	--sib-warn-fg: #fcd34d;
	--sib-warn-bd: #5c4312;
	--sib-err-bg: #3b1219;
	--sib-err-fg: #fda4af;
	--sib-err-bd: #5c1f29;
}

.sib-mono { font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; }
.sib-card { background: var(--sib-surface); border: 1px solid var(--sib-border); border-radius: 12px; box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04); }
.sib-banner-err { background: var(--sib-err-bg); border: 1px solid var(--sib-err-bd); color: var(--sib-err-fg); border-radius: 10px; padding: 10px 14px; font-size: 12.5px; }
.sib-empty-context { background: var(--sib-surface); border: 1px dashed var(--sib-border-input); border-radius: 14px; padding: 48px 24px; text-align: center; }
.sib-empty-title { font-size: 15px; font-weight: 600; }
.sib-empty-sub { font-size: 13px; color: var(--sib-text-muted); margin-top: 4px; }

.sib-kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
@media (max-width: 1024px) { .sib-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.sib-kpi { padding: 12px 14px; }
.sib-kpi-lbl { font-size: 11px; font-weight: 500; color: var(--sib-text-muted); }
.sib-kpi-val { font-size: 18px; font-weight: 700; margin-top: 4px; }
.sib-kpi-sub { font-size: 11px; color: var(--sib-text-muted); margin-top: 2px; }

.sib-table-card { overflow: hidden; }
.sib-toolbar {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 10px 14px;
	background: var(--sib-surface-alt);
	border-bottom: 1px solid var(--sib-border);
}
.sib-toolbar-left { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; flex: 1; }
.sib-meta { font-size: 11.5px; color: var(--sib-text-muted); }

.sib-input {
	height: 34px;
	background: var(--sib-surface);
	border: 1px solid var(--sib-border-input);
	border-radius: 8px;
	padding: 0 10px;
	font-size: 12.5px;
	color: var(--sib-text);
	width: 100%;
	box-sizing: border-box;
}
.sib-input:focus { outline: none; border-color: var(--sib-accent); box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14); }
.sib-input:disabled { opacity: 0.7; cursor: not-allowed; }
.sib-search { max-width: 280px; }
.sib-select-sm { width: auto; min-width: 145px; }
.sib-input-amt { text-align: right; font-weight: 700; font-size: 14px; }
.sib-input-row { display: flex; gap: 8px; align-items: center; }

.sib-table-wrap { overflow-x: auto; }
.sib-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.sib-table thead th {
	background: var(--sib-surface-alt);
	border-bottom: 1px solid var(--sib-border);
	padding: 9px 12px;
	text-align: left;
	font-size: 10.5px;
	font-weight: 700;
	text-transform: uppercase;
	letter-spacing: 0.03em;
	color: var(--sib-text-muted);
	white-space: nowrap;
}
.sib-table tbody td { border-bottom: 1px solid var(--sib-divider); padding: 10px 12px; white-space: nowrap; }
.sib-row { cursor: pointer; }
.sib-row:hover { background: var(--sib-surface-hover); }
.sib-empty-row { text-align: center !important; padding: 36px 16px !important; color: var(--sib-text-muted) !important; }
.sib-num { text-align: right !important; }
.sib-center { text-align: center !important; }
.sib-strong { font-weight: 600; color: var(--sib-text); }
.sib-sub { font-size: 11px; color: var(--sib-text-muted); }
.sib-muted { color: var(--sib-text-muted); font-size: 11.5px; }
.sib-link-txt { color: var(--sib-accent); font-weight: 600; }
.sib-ok-txt { color: var(--sib-ok-fg); }
.sib-warn-txt { color: var(--sib-warn-fg); }
.sib-err-txt { color: var(--sib-err-fg); }

.sib-badge, .sib-pill {
	display: inline-flex;
	align-items: center;
	padding: 2px 8px;
	border-radius: 99px;
	font-size: 11px;
	font-weight: 600;
	border: 1px solid transparent;
}
.sib-pill { border-radius: 6px; font-family: "JetBrains Mono", monospace; }
.sib-badge-ok { background: var(--sib-ok-bg); color: var(--sib-ok-fg); border-color: var(--sib-ok-bd); }
.sib-badge-warn { background: var(--sib-warn-bg); color: var(--sib-warn-fg); border-color: var(--sib-warn-bd); }
.sib-badge-err { background: var(--sib-err-bg); color: var(--sib-err-fg); border-color: var(--sib-err-bd); }

.sib-btn-sm {
	height: 30px;
	padding: 0 11px;
	border-radius: 7px;
	border: 1px solid var(--sib-border-input);
	background: var(--sib-surface);
	color: var(--sib-text);
	font-size: 12px;
	font-weight: 600;
	cursor: pointer;
}
.sib-btn-sm:hover { background: var(--sib-surface-hover); }
.sib-nowrap { white-space: nowrap; flex-shrink: 0; }

/* Bridge */
.sib-bridge { padding: 14px; }
.sib-bridge-grid {
	display: grid;
	grid-template-columns: 1fr auto 1fr auto 1fr;
	gap: 10px;
	align-items: center;
}
@media (max-width: 900px) {
	.sib-bridge-grid { grid-template-columns: 1fr; }
	.sib-bridge-op { display: none; }
}
.sib-bridge-box { background: var(--sib-surface-alt); border: 1px solid var(--sib-border); border-radius: 10px; padding: 12px 14px; }
.sib-bridge-val { font-size: 18px; font-weight: 700; margin-top: 3px; }
.sib-bridge-op { font-size: 20px; font-weight: 700; color: var(--sib-text-muted); padding: 0 4px; }
.sib-bridge-foot {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	justify-content: space-between;
	gap: 10px;
	margin-top: 12px;
	padding-top: 10px;
	border-top: 1px solid var(--sib-divider);
}
.sib-status-line { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--sib-text-muted); }
.sib-status-dot { width: 8px; height: 8px; border-radius: 99px; flex-shrink: 0; }
.sib-status-dot.is-ok { background: #10b981; }
.sib-status-dot.is-warn { background: #f59e0b; }

/* Detail */
.sib-detail-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); gap: 12px; }
@media (max-width: 1024px) { .sib-detail-grid { grid-template-columns: 1fr; } }
.sib-form-card, .sib-help-card { padding: 14px 16px; }
.sib-card-head {
	display: flex;
	justify-content: space-between;
	align-items: center;
	padding-bottom: 10px;
	margin-bottom: 12px;
	border-bottom: 1px solid var(--sib-divider);
}
.sib-card-head h2 { margin: 0; font-size: 11.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--sib-text-muted); }
.sib-form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
@media (max-width: 640px) { .sib-form-grid { grid-template-columns: 1fr; } .sib-col-span-2 { grid-column: auto !important; } }
.sib-col-span-2 { grid-column: span 2; }
.sib-field { display: flex; flex-direction: column; gap: 5px; }
.sib-field label { font-size: 11.5px; font-weight: 600; color: var(--sib-text); }
.sib-help-text { font-size: 12.5px; line-height: 1.5; color: var(--sib-text-muted); margin: 0 0 10px; }
.sib-help-box { background: var(--sib-surface-alt); border: 1px solid var(--sib-border); border-radius: 10px; padding: 12px; margin-top: 8px; }
</style>

<!-- Lines grid shared by the payable and receivable islands
     (identical copies: the island toolchain resolves bare imports only for
     files inside a discovered page directory — commit bd3ffc3cab).

     Columns: No / Compte / Libelle / Trésorerie / Debit / Credit / Actions.
     The rows array is owned by the parent form and mutated in place; the parent
     recomputes the totals. The Trésorerie column renders only when the
     Entreprise allows the cash-flow model. The third-party rule (401 Credit
     / 411 Debit, read from the server via get_entry_defaults) highlights the
     expected side and warns on the opposite one without ever blocking. -->
<script setup>
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { Badge } from "frappe-ui";
import AccountAutocomplete from "./account_autocomplete.vue";

const frappe = window.frappe;
const __ = window.__;
const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};

const props = defineProps({
	lines: { type: Array, default: () => [] },
	partyRule: { type: Object, default: () => ({ prefix: "", side: "", label: "" }) },
	showTresorerie: { type: Boolean, default: false },
	devise: { type: String, default: "TND" },
	readOnly: { type: Boolean, default: false },
});
const emit = defineEmits(["add-row", "remove-row"]);

const EXPECTED_CLASSES = "border-amber-300 bg-amber-50/70";

// ── Compte picker: server search over the context Entreprise's accounts ──────
const account_options = ref([]);
const known_accounts = ref({});
let account_timer = null;

function load_account_options(txt = "") {
	if (account_timer) clearTimeout(account_timer);
	account_timer = setTimeout(() => {
		frappe.xcall("erpnext.custom_modules.organization.tiers_accounts.compte_search", {
			doctype: "Chart of Account",
			txt: txt || "",
			searchfield: "name",
			start: 0,
			page_len: 500,
		}).then((rows) => {
			const options = (rows || []).map((r) => ({
				label: `${r.account_number} · ${r.account_name}`,
				value: r.name,
			}));
			if (txt === "" && !options.length && account_options.value.length) return;
			account_options.value = options;
			(rows || []).forEach((r) => remember_account(r.name, r.account_number, r.account_name));
		});
	}, 250);
}

function remember_account(name, account_number, account_name) {
	if (!name) return;
	known_accounts.value = {
		...known_accounts.value,
		[name]: { account_number: account_number || "", account_name: account_name || "" },
	};
}

function set_account(row, index, value) {
	if (!value) {
		row.account = "";
		row.account_number = "";
		row.account_name = "";
		return;
	}
	if (typeof value === "object") {
		row.account = value.value;
		row.account_number = value.account_number || "";
		row.account_name = value.account_name || "";
		remember_account(value.value, value.account_number, value.account_name);
	} else {
		row.account = value;
		if (known_accounts.value[value]) {
			row.account_number = known_accounts.value[value].account_number;
		} else {
			frappe.db.get_value("Chart of Account", value, ["account_number", "account_name"]).then((r) => {
				const values = r?.message || {};
				remember_account(value, values.account_number, values.account_name);
				row.account_number = values.account_number || "";
			});
		}
	}
	const expected = expected_side(row);
	if (expected) {
		nextTick(() => focus_side(index, expected));
	}
}

// ── third-party side reminder (never blocks; avoirs reverse the side) ────────
function expected_side(row) {
	const rule = props.partyRule || {};
	const number = row.account_number || "";
	if (!rule.prefix) return "";
	return number.startsWith(rule.prefix) && number.length > rule.prefix.length ? rule.side : "";
}

function badge_text(row) {
	const expected = expected_side(row);
	if (!expected) return "";
	const word = expected === "Credit" ? "Crédit" : "Débit";
	return `${word} · ${props.partyRule.label}`;
}

function row_note(row, side) {
	if (props.readOnly) return "";
	const expected = expected_side(row);
	if (!expected || expected === side) return "";
	const amount_on_side = side === "Debit" ? flt(row.debit) : flt(row.credit);
	if (amount_on_side <= 0) return "";
	const word = expected === "Credit" ? "crédit" : "débit";
	return __("Compte {0}: {1} attendu (avoir ?)", [props.partyRule.label, word]);
}

// ── Trésorerie picker ────────────────────────────────────────────────────────
const tresorerie_options = ref([]);
const tresorerie_error = ref("");

const tresorerie_empty_message = computed(() =>
	tresorerie_error.value ? __("Erreur: {0}", [tresorerie_error.value]) : ""
);

function load_tresorerie_options() {
	tresorerie_error.value = "";
	frappe
		.xcall("erpnext.custom_modules.entries.api.get_tresorerie_options")
		.then((rows) => {
			const options = (rows || []).map((r) => ({
				label: r.libelle || r.name,
				value: r.name,
			}));
			if (!options.length) {
				console.error("get_tresorerie_options: no visible Operation Tresorerie for this plan type");
			}
			tresorerie_options.value = options;
		})
		.catch((err) => {
			console.error("get_tresorerie_options failed:", err);
			tresorerie_options.value = [];
			tresorerie_error.value = err?.message || String(err);
		});
}

onMounted(() => {
	load_account_options("");
	if (props.showTresorerie) load_tresorerie_options();
});

watch(
	() => props.lines,
	(lines) => {
		(lines || []).forEach((row) => {
			if (!row.account || row.account_number !== undefined) return;
			row.account_number = "";
			frappe.db.get_value("Chart of Account", row.account, ["account_number", "account_name"]).then((r) => {
				const values = r?.message || {};
				remember_account(row.account, values.account_number, values.account_name);
				row.account_number = values.account_number || "";
				row.account_name = values.account_name || "";
			});
		});
	},
	{ immediate: true, deep: true }
);

function on_debit_input(row) {
	row.credit = "";
}
function on_credit_input(row) {
	row.debit = "";
}

const grid_root = ref(null);

function focus_side(index, side) {
	nextTick(() => {
		const input = grid_root.value?.querySelector(
			`tr[data-row-index="${index}"] input[data-side="${side}"]`
		);
		if (input) input.focus();
	});
}

// ── auto-balance (Axeane-style "Solder / Équilibrer la ligne") ──────────────
function equilibrer_row(row) {
	if (props.readOnly) return;
	let other_debit = 0;
	let other_credit = 0;
	(props.lines || []).forEach((l) => {
		if (l !== row) {
			other_debit += flt(l.debit);
			other_credit += flt(l.credit);
		}
	});
	const diff = flt(other_debit - other_credit);
	if (diff > 0) {
		// Total debit exceeds total credit => this line needs credit
		row.credit = diff.toFixed(3);
		row.debit = "";
	} else if (diff < 0) {
		// Total credit exceeds total debit => this line needs debit
		row.debit = Math.abs(diff).toFixed(3);
		row.credit = "";
	}
}

// ── inline column totals (Odoo-style ledger footer) ──────────────────────────
const total_debit = computed(() => flt(props.lines.reduce((sum, line) => sum + flt(line.debit), 0)));
const total_credit = computed(() => flt(props.lines.reduce((sum, line) => sum + flt(line.credit), 0)));
const solde = computed(() => total_debit.value - total_credit.value);
const active_rows = computed(() =>
	props.lines.filter((line) => line.account || flt(line.debit) || flt(line.credit)).length
);

const fmt_amount = (value) =>
	new Intl.NumberFormat("fr-FR", {
		minimumFractionDigits: 3,
		maximumFractionDigits: 3,
	}).format(Number(value) || 0);

const footer_label_colspan = computed(() => (props.showTresorerie ? 4 : 3));
</script>

<template>
	<div ref="grid_root">
		<div class="overflow-hidden rounded border border-[#d1d8dd] bg-white">
			<div class="overflow-x-auto">
				<table class="entry-grid-table w-full border-collapse text-left">
					<thead>
						<tr class="border-b border-[#d1d8dd] bg-[#f4f5f7]">
							<th class="w-11 border-r border-[#e2e6ea] px-2 py-2 text-center text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">
								{{ __("No") }}
							</th>
							<th class="min-w-[260px] border-r border-[#e2e6ea] px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">
								{{ __("Compte") }}
							</th>
							<th class="min-w-[200px] border-r border-[#e2e6ea] px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">
								{{ __("Libelle") }}
							</th>
							<th
								v-if="showTresorerie"
								class="min-w-[170px] border-r border-[#e2e6ea] px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#525c68]"
							>
								{{ __("Trésorerie") }}
							</th>
							<th class="w-40 border-r border-[#e2e6ea] px-3 py-2 text-end text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">
								{{ __("Debit") }}
							</th>
							<th
								class="w-40 px-3 py-2 text-end text-[11px] font-semibold uppercase tracking-wider text-[#525c68]"
								:class="{ 'border-r border-[#e2e6ea]': !readOnly }"
							>
								{{ __("Credit") }}
							</th>
							<th v-if="!readOnly" class="w-16 bg-[#f4f5f7] px-1 py-2 text-center text-[11px] font-semibold uppercase tracking-wider text-[#525c68]">
								{{ __("Actions") }}
							</th>
						</tr>
					</thead>

					<tbody class="divide-y divide-[#e5e9ed]">
						<tr
							v-for="(row, index) in lines"
							:key="index"
							:data-row-index="index"
							class="group align-top transition-colors hover:bg-[#f9fafb]"
						>
							<td class="border-r border-[#eef0f2] px-2 py-2.5 text-center font-mono text-[12px] text-[#8d99a6]">
								{{ index + 1 }}
							</td>
							<td class="border-r border-[#eef0f2] px-1.5 py-1">
								<AccountAutocomplete
									:model-value="row.account"
									:placeholder="__('code · libellé')"
									:disabled="readOnly"
									:seamless="true"
									@select="(opt) => set_account(row, index, opt)"
									@update:model-value="(val) => { if (!val) set_account(row, index, null); }"
								/>
							</td>
							<td class="border-r border-[#eef0f2] px-1.5 py-1">
								<input
									v-model="row.libelle"
									type="text"
									:disabled="readOnly"
									:placeholder="readOnly ? '' : __('Libellé de la ligne...')"
									class="h-8 w-full rounded-[3px] border border-transparent bg-transparent px-2 text-[13px] text-[#1f272e] placeholder:text-[#b0b8c1] hover:bg-[#f8f9fa] focus:border-[#2490ef] focus:bg-white focus:outline-none focus:ring-1 focus:ring-[#2490ef]/30 disabled:bg-transparent disabled:text-[#525c68]"
								/>
							</td>
							<td v-if="showTresorerie" class="border-r border-[#eef0f2] px-1.5 py-1">
								<AccountAutocomplete
									v-model="row.tresorerie"
									:options="tresorerie_options"
									:empty-message="tresorerie_empty_message"
									:static-mode="true"
									:placeholder="__('Trésorerie')"
									:disabled="readOnly"
									:seamless="true"
								/>
							</td>
							<td class="border-r border-[#eef0f2] px-1.5 py-1 text-end">
								<div class="flex flex-col items-end gap-1">
									<input
										v-model="row.debit"
										type="number"
										step="0.001"
										min="0"
										placeholder="0.000"
										data-side="Debit"
										:disabled="readOnly"
										class="h-8 w-full rounded-[3px] border px-2 text-end font-mono text-[13px] tabular-nums text-[#1f272e] placeholder:text-[#c4cbd2] focus:border-[#2490ef] focus:bg-white focus:outline-none focus:ring-1 focus:ring-[#2490ef]/30 disabled:bg-transparent disabled:text-[#525c68]"
										:class="expected_side(row) === 'Debit' ? EXPECTED_CLASSES : 'border-transparent bg-transparent hover:bg-[#f8f9fa]'"
										@input="on_debit_input(row)"
									/>
									<Badge v-if="expected_side(row) === 'Debit'" variant="subtle" theme="orange" size="sm" :label="badge_text(row)" />
									<div v-if="row_note(row, 'Debit')" class="px-1 text-start text-[11px] font-medium text-amber-700">
										{{ row_note(row, "Debit") }}
									</div>
								</div>
							</td>
							<td
								class="px-1.5 py-1 text-end"
								:class="{ 'border-r border-[#eef0f2]': !readOnly }"
							>
								<div class="flex flex-col items-end gap-1">
									<input
										v-model="row.credit"
										type="number"
										step="0.001"
										min="0"
										placeholder="0.000"
										data-side="Credit"
										:disabled="readOnly"
										class="h-8 w-full rounded-[3px] border px-2 text-end font-mono text-[13px] tabular-nums text-[#1f272e] placeholder:text-[#c4cbd2] focus:border-[#2490ef] focus:bg-white focus:outline-none focus:ring-1 focus:ring-[#2490ef]/30 disabled:bg-transparent disabled:text-[#525c68]"
										:class="expected_side(row) === 'Credit' ? EXPECTED_CLASSES : 'border-transparent bg-transparent hover:bg-[#f8f9fa]'"
										@input="on_credit_input(row)"
									/>
									<Badge v-if="expected_side(row) === 'Credit'" variant="subtle" theme="orange" size="sm" :label="badge_text(row)" />
									<div v-if="row_note(row, 'Credit')" class="px-1 text-start text-[11px] font-medium text-amber-700">
										{{ row_note(row, "Credit") }}
									</div>
								</div>
							</td>
							<td v-if="!readOnly" class="px-1 py-1 text-center align-middle">
								<div class="inline-flex items-center gap-1">
									<button
										type="button"
										class="inline-flex h-7 w-7 items-center justify-center rounded text-[#8d99a6] transition-all hover:bg-amber-50 hover:text-amber-700"
										:title="__('Équilibrer / Solder cette ligne')"
										@click="equilibrer_row(row)"
									>
										<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
											<path d="m16 3 4 4-4 4" />
											<path d="M20 7H4" />
											<path d="m8 21-4-4 4-4" />
											<path d="M4 17h16" />
										</svg>
									</button>
									<button
										type="button"
										class="inline-flex h-7 w-7 items-center justify-center rounded text-[#98a1ab] opacity-60 transition-all hover:bg-red-50 hover:text-red-600 group-hover:opacity-100"
										:title="__('Supprimer la ligne')"
										@click="emit('remove-row', index)"
									>
										<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
											<path d="M3 6h18" />
											<path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6" />
											<path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2" />
										</svg>
									</button>
								</div>
							</td>
						</tr>
					</tbody>

					<tfoot>
						<tr class="border-t-2 border-[#d1d8dd] bg-[#f8f9fa]">
							<td :colspan="footer_label_colspan" class="border-r border-[#e2e6ea] px-3 py-2">
								<div class="flex flex-wrap items-center justify-between gap-3">
									<button
										v-if="!readOnly"
										type="button"
										class="inline-flex items-center gap-1.5 rounded px-2 py-1 text-[13px] font-medium text-[#2490ef] transition-colors hover:bg-[#e8f3fe] hover:text-[#1474cc]"
										@click="emit('add-row')"
									>
										<svg class="size-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2">
											<line x1="12" y1="5" x2="12" y2="19" />
											<line x1="5" y1="12" x2="19" y2="12" />
										</svg>
										<span>{{ __("Ajouter une ligne") }}</span>
									</button>
									<span v-else class="text-[12px] font-medium text-[#68717a]">
										{{ __("Total des lignes") }}
									</span>

									<div class="flex items-center gap-2 text-[12px] text-[#68717a]">
										<span>{{ active_rows }} {{ active_rows > 1 ? __("lignes actives") : __("ligne active") }}</span>
										<span v-if="active_rows > 0 && Math.abs(solde) >= 0.001" class="rounded bg-red-50 px-2 py-0.5 font-medium text-red-700">
											{{ __("Écart") }} : {{ fmt_amount(solde) }} {{ devise }}
										</span>
										<span v-else-if="active_rows > 0" class="rounded bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
											✓ {{ __("Équilibrée") }}
										</span>
									</div>
								</div>
							</td>
							<td class="border-r border-[#e2e6ea] px-3 py-2 text-end font-mono text-[13px] font-bold tabular-nums text-[#1f272e]">
								{{ fmt_amount(total_debit) }}
							</td>
							<td
								class="px-3 py-2 text-end font-mono text-[13px] font-bold tabular-nums text-[#1f272e]"
								:class="{ 'border-r border-[#e2e6ea]': !readOnly }"
							>
								{{ fmt_amount(total_credit) }}
							</td>
							<td v-if="!readOnly" class="px-1 py-2"></td>
						</tr>
					</tfoot>
				</table>
			</div>
		</div>
	</div>
</template>

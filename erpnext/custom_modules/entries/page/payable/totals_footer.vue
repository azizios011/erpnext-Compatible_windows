<!-- Totals footer shared by the payable and receivable islands
     (identical copies): sleek Odoo/Frappe-style sticky accounting balance bar
     live-recomputed from the grid rows — visible on a new, unsaved entry too. -->
<script setup>
import { computed } from "vue";

const props = defineProps({
	lines: { type: Array, default: () => [] },
	devise: { type: String, default: "" },
	fullWidth: { type: Boolean, default: false },
});

const flt = (v) => {
	const n = parseFloat(v);
	return Number.isFinite(n) ? n : 0;
};

const active_rows = computed(() =>
	props.lines.filter((line) => line.account || flt(line.debit) || flt(line.credit)).length
);
const total_debit = computed(() => flt(props.lines.reduce((sum, line) => sum + flt(line.debit), 0)));
const total_credit = computed(() => flt(props.lines.reduce((sum, line) => sum + flt(line.credit), 0)));
const solde = computed(() => total_debit.value - total_credit.value);
const solde_ok = computed(() => Math.abs(solde.value) < 0.001 && active_rows.value > 0);

const fmt = (value) => {
	const text = new Intl.NumberFormat("fr-FR", {
		minimumFractionDigits: 3,
		maximumFractionDigits: 3,
	}).format(Number(value) || 0);
	return props.devise ? `${text} ${props.devise}` : text;
};
</script>

<template>
	<footer class="et-totals-bar sticky bottom-0 z-10 shrink-0">
		<div class="mx-auto flex flex-wrap items-center justify-between gap-4 px-5 py-2.5" :class="fullWidth ? 'max-w-full' : 'max-w-[1360px]'">
			<div class="flex items-center gap-2.5 text-[12px]">
				<span class="et-pill-neutral inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 font-medium">
					<span>{{ __("Mvt Compte") }}</span>
					<span class="et-strong font-mono font-bold">{{ active_rows }}</span>
				</span>
				<span
					v-if="solde_ok"
					class="et-badge-ok inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-semibold"
				>
					<span class="size-1.5 rounded-full bg-emerald-500"></span>
					{{ __("Équilibré") }}
				</span>
				<span
					v-else-if="active_rows > 0"
					class="et-badge-err inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-semibold"
				>
					<span class="size-1.5 rounded-full bg-red-500"></span>
					{{ __("Écart") }} : {{ fmt(Math.abs(solde)) }}
				</span>
			</div>

			<div class="flex flex-wrap items-center gap-4 sm:gap-6 font-mono text-[13px]">
				<div class="flex items-baseline gap-1.5">
					<span class="et-lbl font-sans text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Tot Debit") }}</span>
					<span class="et-strong font-bold tabular-nums">{{ fmt(total_debit) }}</span>
				</div>
				<div class="et-divider h-4 w-px" />
				<div class="flex items-baseline gap-1.5">
					<span class="et-lbl font-sans text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Tot Credit") }}</span>
					<span class="et-strong font-bold tabular-nums">{{ fmt(total_credit) }}</span>
				</div>
				<div class="et-divider h-4 w-px" />
				<div class="flex items-baseline gap-1.5">
					<span class="et-lbl font-sans text-[10.5px] font-semibold uppercase tracking-wider">{{ __("Solde") }}</span>
					<span
						class="font-bold tabular-nums"
						:class="solde_ok ? 'et-solde-ok' : active_rows === 0 ? 'et-lbl' : 'et-solde-err'"
					>
						{{ fmt(solde) }}
					</span>
				</div>
			</div>
		</div>
	</footer>
</template>

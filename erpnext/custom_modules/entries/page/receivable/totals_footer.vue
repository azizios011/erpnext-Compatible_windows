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
	<div class="sticky bottom-0 z-10 shrink-0 border-t border-[#d1d8dd] bg-white/95 backdrop-blur-sm">
		<div class="mx-auto flex flex-wrap items-center justify-between gap-4 px-6 py-2.5" :class="fullWidth ? 'max-w-full' : 'max-w-[1280px]'">
			<div class="flex items-center gap-3 text-[12px]">
				<span class="inline-flex items-center gap-1.5 rounded border border-[#e2e6ea] bg-[#f4f5f7] px-2.5 py-1 font-medium text-[#36414c]">
					<span class="text-[#68717a]">{{ __("Mvt Compte") }}</span>
					<span class="font-mono font-bold text-[#1f272e]">{{ active_rows }}</span>
				</span>
				<span
					v-if="solde_ok"
					class="inline-flex items-center gap-1.5 rounded border border-emerald-200 bg-emerald-50 px-2.5 py-1 font-medium text-emerald-700"
				>
					<span class="size-1.5 rounded-full bg-emerald-500"></span>
					{{ __("Écriture équilibrée") }}
				</span>
				<span
					v-else-if="active_rows > 0"
					class="inline-flex items-center gap-1.5 rounded border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-800"
				>
					<span class="size-1.5 rounded-full bg-amber-500"></span>
					{{ __("Écriture déséquilibrée") }}
				</span>
			</div>

			<div class="flex flex-wrap items-center gap-6 text-[13px]">
				<div class="flex items-baseline gap-2">
					<span class="text-[11px] font-semibold uppercase tracking-wider text-[#68717a]">{{ __("Tot Debit") }}</span>
					<span class="font-mono font-bold tabular-nums text-[#1f272e]">{{ fmt(total_debit) }}</span>
				</div>
				<div class="h-3.5 w-px bg-[#d1d8dd]" />
				<div class="flex items-baseline gap-2">
					<span class="text-[11px] font-semibold uppercase tracking-wider text-[#68717a]">{{ __("Tot Credit") }}</span>
					<span class="font-mono font-bold tabular-nums text-[#1f272e]">{{ fmt(total_credit) }}</span>
				</div>
				<div class="h-3.5 w-px bg-[#d1d8dd]" />
				<div class="flex items-baseline gap-2">
					<span class="text-[11px] font-semibold uppercase tracking-wider text-[#68717a]">{{ __("Solde") }}</span>
					<span
						class="font-mono font-bold tabular-nums"
						:class="solde_ok ? 'text-emerald-700' : active_rows === 0 ? 'text-[#68717a]' : 'text-red-600'"
					>
						{{ fmt(solde) }}
					</span>
				</div>
			</div>
		</div>
	</div>
</template>

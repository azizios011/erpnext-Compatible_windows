<!-- Declaration Transaction — Frappe UI island page for Déclaration Mensuelle.

     Routes (props.route / props.query):
       - /app/declaration                   → list of all declarations for the context Exercice
       - /app/declaration/creation          → pick Mois + Type and run Calculer from ledger
       - /app/declaration/modify/<NAME>     → edit / compute / cloture / depose
       - /app/declaration/inspect/<NAME>    → view (same screen; status governs editability)
       - /app/declaration/<NAME>            → redirected to inspect

     Workflow is driven strictly by erpnext.custom_modules.entries.declaration_engine:
       Brouillon (Calculer, Save carry, Cloturer) -> Cloture (De-cloturer, Deposer) -> Depose (read-only). -->
<script setup>
import DmPreviewDrawer from "../../../facturation/page/components/dm_preview_drawer.vue";
import DocumentSlideOver from "./DocumentSlideOver.vue";
import AttachFacturationModal from "./AttachFacturationModal.vue";
import { computed, nextTick, onErrorCaptured, onMounted, onUnmounted, ref, watch } from "vue";
import { useHost } from "@framework/ui/island";
import { Button, Dialog, FormControl } from "frappe-ui";

// ── constants ────────────────────────────────────────────────────────────────
const DOCTYPE = "Declaration Transaction";
const PAGE = "declaration";
const TITLE = "Declaration Transaction";
const ENGINE = "erpnext.custom_modules.entries.declaration_engine";

const MONTHS = [
	{ value: "01", label: "01 — Janvier" },
	{ value: "02", label: "02 — Février" },
	{ value: "03", label: "03 — Mars" },
	{ value: "04", label: "04 — Avril" },
	{ value: "05", label: "05 — Mai" },
	{ value: "06", label: "06 — Juin" },
	{ value: "07", label: "07 — Juillet" },
	{ value: "08", label: "08 — Août" },
	{ value: "09", label: "09 — Septembre" },
	{ value: "10", label: "10 — Octobre" },
	{ value: "11", label: "11 — Novembre" },
	{ value: "12", label: "12 — Décembre" },
];
const MONTH_LABEL = Object.fromEntries(MONTHS.map((m) => [m.value, m.label]));

const TYPE_OPTIONS = [
	{ value: "Principale", label: "Principale (Acte 0)" },
	{ value: "Complementaire", label: "Complémentaire" },
];

const SITUATION_OPTIONS = [
	{ value: "Liquidee", label: "Liquidée" },
	{ value: "Payee", label: "Payée" },
	{ value: "Annulee", label: "Annulée" },
];

const PORTAL_IMPOTS = [
	"Retenue a la Source",
	"TFP",
	"FOPROLOS",
	"TVA",
	"Droit de timbre",
	"TCL",
	"Reliquat minimum de perception",
];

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

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title"]);

// ── helpers ──────────────────────────────────────────────────────────────────
function context_obj() {
	return window.axeane?.context?.get?.() || frappe.boot?.axeane_context || null;
}
function context_entreprise() {
	return context_obj()?.entreprise || "";
}
function context_exercice() {
	return context_obj()?.exercice || "";
}
function context_headline() {
	const ctx = context_obj() || {};
	return [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label || ctx.exercice]
		.filter(Boolean)
		.join(" · ");
}

const TN_FMT = new Intl.NumberFormat("fr-FR", {
	minimumFractionDigits: 3,
	maximumFractionDigits: 3,
});
function fmt_tn(val) {
	return TN_FMT.format(flt(val));
}
function fmt_pct(val) {
	const n = flt(val);
	if (!n) return "—";
	return `${n.toLocaleString("fr-FR", { maximumFractionDigits: 3 })} %`;
}
function fmt_date_fr(iso) {
	if (!iso || typeof iso !== "string" || !iso.includes("-")) return iso || "—";
	const [y, m, d] = iso.slice(0, 10).split("-");
	if (!y || !m || !d) return iso;
	return `${d}-${m}-${y}`;
}

function extract_error(error) {
	if (typeof error === "string" && error) return error;
	if (error && typeof error === "object") {
		if (error.message) return String(error.message);
		if (error._server_messages) {
			try {
				const messages =
					typeof error._server_messages === "string"
						? JSON.parse(error._server_messages)
						: error._server_messages;
				const text = (messages || [])
					.map((m) => (typeof m === "string" ? JSON.parse(m)?.message : m?.message))
					.filter(Boolean)
					.join(" · ");
				if (text) return text;
			} catch {
				// fall through
			}
		}
		if (error.exc) return String(error.exc).split("\n").pop();
	}
	return __("Une erreur est survenue — voir le message d'erreur affiché.");
}

const render_error = ref(null);
onErrorCaptured((error, _instance, info) => {
	render_error.value = `${error?.message || String(error)} (${info})`;
	return false;
});

// ── routing ──────────────────────────────────────────────────────────────────
const mode = computed(() => {
	if (!props.route?.length) return "list";
	const head = props.route[0];
	if (head === "creation" || head === "modify" || head === "inspect") return head;
	return "redirect";
});
const record_name = computed(() =>
	mode.value === "modify" || mode.value === "inspect" ? props.route?.[1] || "" : ""
);

// ── list mode ────────────────────────────────────────────────────────────────
const declarations = ref([]);
const ENTRIES_API = "erpnext.custom_modules.entries.api";
const row_attachments = ref({});
const slide_doc = ref({ open: false, url: "", source_doctype: "", source_name: "", filename: "" });
const attach_open = ref(false);
const mensuelle_attachment = ref("");

function open_slide_doc(info) {
	if (!info?.attachment) return;
	slide_doc.value = {
		open: true,
		url: info.attachment,
		source_doctype: info.source_doctype || "Mensuelle",
		source_name: info.source_name || "",
		filename: info.file_name || "",
	};
}
function close_slide_doc() {
	slide_doc.value = { ...slide_doc.value, open: false };
}
async function load_row_attachments() {
	const names = (declarations.value || []).map((r) => r.name).filter(Boolean);
	if (!names.length) {
		row_attachments.value = {};
		return;
	}
	try {
		row_attachments.value = (await frappe.xcall(`${ENTRIES_API}.get_entries_source_attachments`, {
			entry_doctype: DOCTYPE,
			names: JSON.stringify(names),
		})) || {};
	} catch (_e) {
		row_attachments.value = {};
	}
}
async function load_mensuelle_attachment(mensuelle_name) {
	mensuelle_attachment.value = "";
	if (!mensuelle_name) return;
	try {
		const r = await frappe.xcall("frappe.client.get_value", {
			doctype: "Mensuelle",
			filters: { name: mensuelle_name },
			fieldname: ["attachment"],
		});
		mensuelle_attachment.value = r?.attachment || "";
	} catch (_e) {}
}
function on_source_attached(res) {
	if (!doc.value || !res) return;
	doc.value.mensuelle = res.source_name || "";
	mensuelle_attachment.value = res.attachment || "";
	frappe.show_alert({ message: __("Mensuelle rattachée : {0}", [res.source_name]), indicator: "green" });
	nextTick(sync_desk_buttons);
}
const list_loading = ref(false);
const list_search = ref("");
const list_statut = ref("ALL");
const list_type = ref("ALL");

async function load_list() {
	if (!context_entreprise() || !context_exercice()) return;
	list_loading.value = true;
	try {
		const rows = await frappe.xcall("frappe.client.get_list", {
			doctype: DOCTYPE,
			fields: [
				"name",
				"mois",
				"annee",
				"type_declaration",
				"status",
				"numero_declaration",
				"total_a_payer",
				"tva_a_payer",
				"credit_suivant",
				"montant_liquide",
				"echeance",
			],
			filters: { entreprise: context_entreprise(), exercice: context_exercice() },
			order_by: "mois asc, type_declaration asc",
			limit_page_length: 200,
		});
		declarations.value = rows || [];
		await load_row_attachments();
	} finally {
		list_loading.value = false;
	}
}

const filtered_list = computed(() => {
	const q = list_search.value.trim().toLowerCase();
	return declarations.value.filter((r) => {
		if (list_statut.value !== "ALL" && r.status !== list_statut.value) return false;
		if (list_type.value !== "ALL" && r.type_declaration !== list_type.value) return false;
		if (q) {
			const hay = `${MONTH_LABEL[r.mois] || r.mois} ${r.name} ${r.numero_declaration || ""} ${r.type_declaration || ""}`.toLowerCase();
			if (!hay.includes(q)) return false;
		}
		return true;
	});
});

const kpi_unique_months = computed(() => new Set(declarations.value.map((r) => r.mois)).size);
const kpi_month_pct = computed(() => Math.min(100, Math.round((kpi_unique_months.value / 12) * 100)));
const kpi_total_payer = computed(() =>
	declarations.value.reduce((s, r) => s + flt(r.total_a_payer), 0)
);
const kpi_latest_credit = computed(() => {
	if (!declarations.value.length) return 0;
	const sorted = [...declarations.value]
		.filter((r) => r.type_declaration === "Principale")
		.sort((a, b) => String(b.mois || "").localeCompare(String(a.mois || "")));
	const last = sorted[0] || declarations.value[declarations.value.length - 1];
	return flt(last?.credit_suivant);
});
const kpi_pending_count = computed(() =>
	declarations.value.filter((r) => r.status !== "Depose").length
);

function open_decl(row) {
	frappe.set_route(PAGE, "inspect", row.name);
}
function new_decl() {
	frappe.set_route(PAGE, "creation");
}
function go_back() {
	frappe.set_route(PAGE, {});
}

// ── detail / creation mode ───────────────────────────────────────────────────
const doc = ref(null);
const loading_doc = ref(false);
const busy = ref(false);
const page_error = ref(null);
const form_error = ref(null);
const active_tab = ref("rubriques");

// Editable portal draft (used during Depose dialog or when editing a Cloture doc)
const portal_draft = ref({
	numero_declaration: "",
	acte: 0,
	date_liquidation: "",
	date_operation: "",
	mode_paiement: "",
	quittance: "",
	situation_paiement: "Liquidee",
	montant_liquide: 0,
	date_depot: "",
	portail_lignes: [],
});

const is_new = computed(() => mode.value === "creation");
const status = computed(() => doc.value?.status || "Brouillon");
const is_brouillon = computed(() => status.value === "Brouillon");
const is_cloture = computed(() => status.value === "Cloture");
const is_depose = computed(() => status.value === "Depose");
const can_edit_portal = computed(() => is_cloture.value);

const page_title_text = computed(() => {
	const m = doc.value?.mois || "01";
	const y = doc.value?.annee || "";
	const t = doc.value?.type_declaration || "Principale";
	return y ? `Déclaration ${m} / ${y} — ${t}` : `Déclaration ${m} — ${t}`;
});

const form_tva_is_report = computed(() => flt(doc.value?.credit_suivant) > 0.0005);
const form_recon_diff = computed(() => {
	const calc = flt(doc.value?.total_a_payer);
	const liq = flt(is_depose.value ? doc.value?.montant_liquide : portal_draft.value.montant_liquide);
	return Number((liq - calc).toFixed(3));
});
const form_has_liq = computed(() =>
	is_depose.value || flt(portal_draft.value.montant_liquide) > 0
);
const form_recon_ok = computed(() => form_has_liq.value && Math.abs(form_recon_diff.value) < 0.002);

function sync_portal_draft(d) {
	portal_draft.value = {
		numero_declaration: d.numero_declaration || "",
		acte: d.acte || 0,
		date_liquidation: d.date_liquidation || "",
		date_operation: d.date_operation || "",
		mode_paiement: d.mode_paiement || "",
		quittance: d.quittance || "",
		situation_paiement: d.situation_paiement || "Liquidee",
		montant_liquide: flt(d.montant_liquide) || flt(d.total_a_payer),
		date_depot: d.depose_le || frappe.datetime.now_datetime(),
		portail_lignes: (d.portail_lignes || []).map((l) => ({
			impot: l.impot || PORTAL_IMPOTS[0],
			montant_principal: flt(l.montant_principal),
			deduction: flt(l.deduction),
			taxe_due_ou_report: flt(l.taxe_due_ou_report),
			penalites_retard: flt(l.penalites_retard),
			total: flt(l.total),
		})),
	};
}

function default_next_month() {
	if (!declarations.value.length) return "01";
	const used = new Set(declarations.value.filter((d) => d.type_declaration === "Principale").map((d) => d.mois));
	for (const m of MONTHS) {
		if (!used.has(m.value)) return m.value;
	}
	return "12";
}

function init_new() {
	page_error.value = null;
	form_error.value = null;
	active_tab.value = "rubriques";
	const q = props.query || {};
	const mois = q.mois || default_next_month();
	doc.value = {
		doctype: DOCTYPE,
		name: "",
		mois,
		annee: context_obj()?.annee || "",
		type_declaration: q.type_declaration || "Principale",
		status: "Brouillon",
		mensuelle: q.mensuelle || "",
		report_credit_anterieur: 0,
		rubriques: [],
		portail_lignes: [],
		tva_collectee: 0,
		tva_deductible: 0,
		tva_a_payer: 0,
		credit_suivant: 0,
		total_rs: 0,
		total_tfp: 0,
		total_foprolos: 0,
		total_timbre: 0,
		total_tcl: 0,
		total_a_payer: 0,
		avertissements: "",
	};
	sync_portal_draft(doc.value);
}

async function init_record(name) {
	page_error.value = null;
	form_error.value = null;
	loading_doc.value = true;
	try {
		const loaded = await frappe.xcall("frappe.client.get", { doctype: DOCTYPE, name });
		if (loaded.entreprise !== context_entreprise() || loaded.exercice !== context_exercice()) {
			page_error.value = [
				__("La déclaration {0} appartient à un autre contexte comptable ({1} · {2}).", [
					name,
					loaded.entreprise,
					loaded.exercice,
				]),
			];
			doc.value = null;
			return;
		}
		doc.value = loaded;
		sync_portal_draft(loaded);
		await load_mensuelle_attachment(loaded.mensuelle || "");
	} catch (error) {
		doc.value = null;
		page_error.value = [extract_error(error)];
	} finally {
		loading_doc.value = false;
	}
}

// ── actions wired to declaration_engine.py ───────────────────────────────────
async function compute_dm() {
	if (!doc.value?.mois) {
		frappe.show_alert({ message: __("Choisissez le mois de la déclaration."), indicator: "orange" });
		return;
	}
	form_error.value = null;
	busy.value = true;
	try {
		const res = await frappe.xcall(`${ENGINE}.compute_declaration`, {
			mois: doc.value.mois,
			type_declaration: doc.value.type_declaration || "Principale",
			mensuelle: doc.value.mensuelle || "",
		});
		frappe.show_alert({
			message: __("Déclaration calculée : TVA à payer {0}, Total {1}", [
				fmt_tn(res?.tva_a_payer),
				fmt_tn(res?.total_a_payer),
			]),
			indicator: "green",
		});
		if (res?.name && (is_new.value || res.name !== doc.value.name)) {
			frappe.set_route(PAGE, "inspect", res.name);
		} else if (doc.value?.name) {
			await init_record(doc.value.name);
		}
	} catch (error) {
		form_error.value = [extract_error(error)];
	} finally {
		busy.value = false;
	}
}

async function save_carry() {
	if (!doc.value || is_new.value || !is_brouillon.value) return;
	form_error.value = null;
	busy.value = true;
	try {
		const saved = await frappe.xcall("frappe.client.save", {
			doc: {
				...doc.value,
				report_credit_anterieur: flt(doc.value.report_credit_anterieur),
			},
		});
		doc.value = saved;
		sync_portal_draft(saved);
		frappe.show_alert({ message: __("Déclaration enregistrée."), indicator: "green" });
	} catch (error) {
		form_error.value = [extract_error(error)];
	} finally {
		busy.value = false;
	}
}

function cloture_dm() {
	if (!doc.value?.name || !is_brouillon.value) return;
	frappe.confirm(
		__("Clôturer la déclaration {0} ? Les écritures utilisées seront verrouillées.", [doc.value.name]),
		async () => {
			form_error.value = null;
			busy.value = true;
			try {
				const res = await frappe.xcall(`${ENGINE}.cloture_declaration`, { name: doc.value.name });
				frappe.show_alert({
					message: __("Déclaration clôturée ({0} écritures verrouillées).", [res?.rows_stamped ?? 0]),
					indicator: "blue",
				});
				await init_record(doc.value.name);
			} catch (error) {
				form_error.value = [extract_error(error)];
			} finally {
				busy.value = false;
			}
		}
	);
}

async function decloture_dm() {
	if (!doc.value?.name || !is_cloture.value) return;
	form_error.value = null;
	busy.value = true;
	try {
		await frappe.xcall(`${ENGINE}.decloture_declaration`, { name: doc.value.name });
		frappe.show_alert({ message: __("Déclaration dé-clôturée."), indicator: "orange" });
		await init_record(doc.value.name);
	} catch (error) {
		form_error.value = [extract_error(error)];
	} finally {
		busy.value = false;
	}
}

async function depose_dm() {
	if (!doc.value?.name || !is_cloture.value) return;
	if (!portal_draft.value.numero_declaration?.trim()) {
		active_tab.value = "portail";
		form_error.value = [__("Renseignez le N° déclaration (reçu portail e-tasrih) avant de déposer.")];
		return;
	}
	form_error.value = null;
	busy.value = true;
	try {
		const args = {
			name: doc.value.name,
			numero_declaration: portal_draft.value.numero_declaration.trim(),
			situation_paiement: portal_draft.value.situation_paiement || "Liquidee",
			acte: parseInt(portal_draft.value.acte, 10) || 0,
			date_liquidation: portal_draft.value.date_liquidation || "",
			date_operation: portal_draft.value.date_operation || "",
			mode_paiement: portal_draft.value.mode_paiement || "",
			quittance: portal_draft.value.quittance || "",
			montant_liquide: flt(portal_draft.value.montant_liquide),
			date_depot: portal_draft.value.date_depot || frappe.datetime.now_datetime(),
		};
		if (portal_draft.value.portail_lignes.length) {
			args.portail_lignes = JSON.stringify(portal_draft.value.portail_lignes);
		}
		await frappe.xcall(`${ENGINE}.depose_declaration`, args);
		frappe.show_alert({ message: __("Déclaration déposée."), indicator: "green" });
		await init_record(doc.value.name);
	} catch (error) {
		form_error.value = [extract_error(error)];
	} finally {
		busy.value = false;
	}
}

function add_portal_line() {
	portal_draft.value.portail_lignes.push({
		impot: PORTAL_IMPOTS[0],
		montant_principal: 0,
		deduction: 0,
		taxe_due_ou_report: 0,
		penalites_retard: 0,
		total: 0,
	});
}

function update_portal_line_total(line) {
	line.total = Number((flt(line.taxe_due_ou_report || line.montant_principal - line.deduction) + flt(line.penalites_retard)).toFixed(3));
}

function open_mensuelle() {
	if (doc.value?.mensuelle) frappe.set_route("Form", "Mensuelle", doc.value.mensuelle);
}
function open_report_dm() {
	frappe.set_route("declaration_mensuelle");
}

// ── rubrique ledger drill-down modal ─────────────────────────────────────────
const drill_open = ref(false);
const drill_loading = ref(false);
const drill_data = ref({ code: "", libelle: "", rows: [], total_debit: 0, total_credit: 0 });

async function open_rubrique_drill(row) {
	if (!doc.value?.name || !row?.code) return;
	drill_open.value = true;
	drill_loading.value = true;
	drill_data.value = { code: row.code, libelle: row.libelle || "", rows: [], total_debit: 0, total_credit: 0 };
	try {
		const res = await frappe.xcall(`${ENGINE}.get_rubrique_ledger`, {
			name: doc.value.name,
			code: row.code,
		});
		drill_data.value = {
			code: res?.code || row.code,
			libelle: row.libelle || "",
			rows: res?.rows || [],
			total_debit: flt(res?.total_debit),
			total_credit: flt(res?.total_credit),
		};
	} catch (error) {
		frappe.show_alert({ message: extract_error(error), indicator: "red" });
		drill_open.value = false;
	} finally {
		drill_loading.value = false;
	}
}

function open_ledger_source(row) {
	if (!row?.source_entry_doctype || !row?.source_entry) return;
	const slug = {
		"Payable Transaction": "payable",
		"Receivable Transaction": "receivable",
		"Treasury Transaction": "treasury",
		"Declaration Transaction": "declaration",
	}[row.source_entry_doctype];
	drill_open.value = false;
	if (slug) frappe.set_route(slug, "inspect", row.source_entry);
	else frappe.set_route("Form", row.source_entry_doctype, row.source_entry);
}

// ── badges ───────────────────────────────────────────────────────────────────
function status_badge_class(st) {
	if (st === "Depose") return "et-badge-ok";
	if (st === "Cloture") return "dm-badge-blue";
	return "et-badge-warn";
}
function status_label(st) {
	if (st === "Depose") return __("Déposée");
	if (st === "Cloture") return __("Clôturée");
	return __("Brouillon");
}
function famille_badge_class(fam) {
	const f = String(fam || "").trim().toUpperCase();
	if (f.startsWith("RS")) return "dm-gp-RS";
	if (f.startsWith("TFP")) return "dm-gp-TFP";
	if (f.startsWith("FOP")) return "dm-gp-FOPR";
	if (f.startsWith("TVA")) return "dm-gp-TVA";
	if (f.startsWith("DT") || f.includes("TIMB")) return "dm-gp-DT";
	if (f.startsWith("TCL")) return "dm-gp-TCL";
	return "dm-gp-AUTRE";
}

// ── Native Frappe Desk page-head buttons ─────────────────────────────────────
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
	if (window.frappe?.get_route?.()?.[0] !== PAGE) return;
	const p = get_desk_page();
	if (!p) return;
	clear_desk_buttons();

	if (mode.value === "list") {
		if (context_entreprise() && context_exercice()) {
			p.add_inner_button(__("Rapport DM"), () => open_report_dm());
			p.set_primary_action(__("Nouvelle déclaration"), () => new_decl());
		}
		return;
	}

	p.add_inner_button(__("← Liste"), () => go_back());
	if (mensuelle_attachment.value) {
		p.add_inner_button(__("Voir document"), () => {
			open_slide_doc({
				attachment: mensuelle_attachment.value,
				source_doctype: "Mensuelle",
				source_name: doc.value?.mensuelle || "",
				file_name: "",
			});
		});
	}
	if (is_new.value || is_brouillon.value || !doc.value?.mensuelle) {
		p.add_inner_button(
			doc.value?.mensuelle ? __("Changer document") : __("Joindre document"),
			() => { attach_open.value = true; }
		);
	}
	if (doc.value?.mensuelle) {
		p.add_inner_button(__("Voir Mensuelle"), () => open_mensuelle());
	}
	p.add_inner_button(__("Rapport DM"), () => open_report_dm());

	if (is_new.value) {
		p.set_primary_action(__("Calculer"), () => compute_dm());
	} else if (is_brouillon.value) {
		p.add_inner_button(__("Recalculer"), () => compute_dm());
		p.add_inner_button(__("Clôturer"), () => cloture_dm());
		p.set_primary_action(__("Enregistrer"), () => save_carry());
	} else if (is_cloture.value) {
		p.add_inner_button(__("Dé-clôturer"), () => decloture_dm());
		p.set_primary_action(__("Déposer"), () => {
			if (active_tab.value !== "portail" && !portal_draft.value.numero_declaration?.trim()) {
				active_tab.value = "portail";
			} else {
				depose_dm();
			}
		});
	}
}

watch(
	[mode, () => doc.value?.name, () => doc.value?.status, () => doc.value?.mensuelle, mensuelle_attachment],
	() => nextTick(sync_desk_buttons)
);

onMounted(() => {
	window.$(document).on("page-change.declaration-island", () => nextTick(sync_desk_buttons));
	setTimeout(sync_desk_buttons, 60);
});
onUnmounted(() => {
	window.$(document).off("page-change.declaration-island");
	clear_desk_buttons();
});

watch(
	() => props.route,
	async (route) => {
		if (!route?.length) {
			emit("title", __(TITLE));
			await load_list();
			return;
		}
		const head = route[0];
		if (head === "creation") {
			emit("title", `${__(TITLE)} · ${__("Nouvelle déclaration")}`);
			if (!declarations.value.length) await load_list();
			init_new();
			return;
		}
		if (head === "modify" || head === "inspect") {
			if (!route[1]) {
				page_error.value = [__("Cette route demande le nom d'une déclaration.")];
				emit("title", __(TITLE));
				return;
			}
			emit("title", `${__(TITLE)} · ${route[1]}`);
			await init_record(route[1]);
			return;
		}
		frappe.set_route(PAGE, "inspect", head);
	},
	{ immediate: true }
);

// ── Official Déclaration Mensuelle Jinja HTML/PDF & XLSX preview ────────────
const DM_EXPORT_API = "erpnext.custom_modules.facturation.dm_api";
const dm_preview_open = ref(false);
const dm_preview_loading = ref(false);
const dm_preview_exporting = ref(false);
const dm_preview_error = ref("");
const dm_preview_warning = ref("");
const dm_preview_view = ref("html");
const dm_preview_engine = ref("");
const dm_preview_filename = ref("declaration.pdf");
const dm_preview_html = ref("");
const dm_preview_pdf_url = ref("");

function _dm_revoke_url() {
	if (dm_preview_pdf_url.value) {
		URL.revokeObjectURL(dm_preview_pdf_url.value);
		dm_preview_pdf_url.value = "";
	}
}

function _dm_download_b64(b64, filename, mime) {
	const bin = atob(b64);
	const bytes = new Uint8Array(bin.length);
	for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
	const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
	const a = document.createElement("a");
	a.href = url;
	a.download = filename;
	document.body.appendChild(a);
	a.click();
	a.remove();
	setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function refresh_dm_preview() {
	if (!doc.name) return;
	dm_preview_loading.value = true;
	dm_preview_error.value = "";
	dm_preview_warning.value = "";
	try {
		const res = await frappe.xcall(`${DM_EXPORT_API}.render_declaration_transaction_html`, { name: doc.name });
		dm_preview_html.value = res.html || "";
		dm_preview_engine.value = res.engine || "";
		dm_preview_filename.value = res.filename || "declaration.pdf";
		_dm_revoke_url();
		if (res.pdf_base64) {
			const bin = atob(res.pdf_base64);
			const bytes = new Uint8Array(bin.length);
			for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
			dm_preview_pdf_url.value = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
			dm_preview_view.value = "pdf";
		} else {
			dm_preview_warning.value = res.pdf_error || __("Rendu Chromium indisponible — affichage HTML.");
			dm_preview_view.value = "html";
		}
	} catch (err) {
		dm_preview_error.value = err?.message || String(err);
	} finally {
		dm_preview_loading.value = false;
	}
}

function open_dm_preview() {
	if (!doc.name) return;
	dm_preview_open.value = true;
	refresh_dm_preview();
}

async function export_dm_xlsx() {
	if (!doc.name) return;
	dm_preview_exporting.value = true;
	try {
		const res = await frappe.xcall(`${DM_EXPORT_API}.export_declaration_transaction_xlsx`, { name: doc.name });
		if (res?.xlsx_base64) {
			_dm_download_b64(
				res.xlsx_base64,
				res.filename || "DM.xlsx",
				"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
			);
		}
	} catch (err) {
		dm_preview_error.value = err?.message || String(err);
	} finally {
		dm_preview_exporting.value = false;
	}
}
</script>

<template>
	<div class="entries-island h-full overflow-y-auto" :class="is_dark ? 'is-dark' : ''">
		<div v-if="render_error" class="mx-auto w-full max-w-[1440px] px-4 pt-4 sm:px-6">
			<pre class="et-err-box whitespace-pre-wrap rounded-xl p-3.5 text-[13px]">{{ render_error }}</pre>
		</div>

		<!-- ══ LIST VIEW ══════════════════════════════════════════════════════ -->
		<main v-if="mode === 'list'" class="mx-auto max-w-[1440px] space-y-4 px-4 py-5 pb-16 sm:px-6">
			<div v-if="!context_entreprise() || !context_exercice()" class="et-card rounded-xl p-10 text-center">
				<h3 class="et-strong text-[15px] font-semibold">
					{{ __("Choisissez une entreprise et un exercice dans le contexte comptable") }}
				</h3>
				<p class="et-lbl mx-auto mt-1.5 max-w-sm text-[13px]">
					{{ __("Les déclarations mensuelles suivent l'entreprise et l'exercice du contexte comptable.") }}
				</p>
			</div>

			<template v-else>
				<!-- Context Strip -->
				<div class="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
					<div class="et-lbl flex items-center gap-2">
						<span class="size-1.5 rounded-full bg-emerald-500"></span>
						<span class="et-strong font-semibold">{{ context_headline() }}</span>
						<span class="et-faint">·</span>
						<span>{{ __("Déclaration Mensuelle (DM)") }}</span>
					</div>
					<span class="dm-badge-blue inline-flex items-center rounded-full px-2.5 py-0.5 font-mono text-[11px] font-medium">
						{{ declarations.length }} {{ __("déclarations") }}
					</span>
				</div>

				<!-- 4 KPI Strip -->
				<div class="grid grid-cols-2 gap-3.5 lg:grid-cols-4">
					<div class="et-card rounded-xl p-4">
						<div class="et-lbl text-[11px] font-medium">{{ __("Déclarations effectuées") }}</div>
						<div class="mt-1 flex items-baseline gap-2">
							<span class="et-strong font-mono text-[20px] font-bold tabular-nums">{{ declarations.length }}</span>
							<span class="et-faint font-mono text-[12px]">/ 12 {{ __("mois") }}</span>
						</div>
						<div class="dm-progress-track mt-2 h-1.5 w-full overflow-hidden rounded-full">
							<div class="h-full rounded-full bg-blue-600 transition-all" :style="{ width: `${kpi_month_pct}%` }" />
						</div>
					</div>
					<div class="et-card rounded-xl p-4">
						<div class="et-lbl text-[11px] font-medium">{{ __("Total à payer (exercice)") }}</div>
						<div class="et-strong mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(kpi_total_payer) }}</div>
						<div class="et-faint mt-0.5 text-[10.5px]">{{ __("TND cumulé") }}</div>
					</div>
					<div class="et-card rounded-xl p-4">
						<div class="et-lbl text-[11px] font-medium">{{ __("Dernier crédit TVA (R)") }}</div>
						<div class="et-link mt-1 font-mono text-[20px] font-bold tabular-nums">{{ fmt_tn(kpi_latest_credit) }}</div>
						<div class="et-faint mt-0.5 text-[10.5px]">{{ __("À reporter sur mois suivant") }}</div>
					</div>
					<div class="et-card rounded-xl p-4">
						<div class="et-lbl text-[11px] font-medium">{{ __("Brouillons / Clôturées") }}</div>
						<div class="dm-amber mt-1 font-mono text-[20px] font-bold tabular-nums">{{ kpi_pending_count }}</div>
						<div class="et-faint mt-0.5 text-[10.5px]">{{ __("À clôturer ou déposer") }}</div>
					</div>
				</div>

				<!-- List Table Card -->
				<div class="et-card overflow-hidden rounded-xl">
					<div class="et-card-bar flex flex-wrap items-center justify-between gap-2.5 p-3.5">
						<div class="flex flex-1 flex-wrap items-center gap-2">
							<div class="relative min-w-[200px] max-w-xs flex-1">
								<svg class="et-faint pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
									<circle cx="11" cy="11" r="8" />
									<path d="m21 21-4.3-4.3" />
								</svg>
								<input
									v-model="list_search"
									type="search"
									class="et-input w-full pl-9"
									:placeholder="__('Rechercher mois, réf, e-tasrih...')"
								/>
							</div>
							<select v-model="list_statut" class="et-input w-auto min-w-[140px]">
								<option value="ALL">{{ __("Statut : tous") }}</option>
								<option value="Brouillon">{{ __("Brouillon") }}</option>
								<option value="Cloture">{{ __("Clôturée") }}</option>
								<option value="Depose">{{ __("Déposée") }}</option>
							</select>
							<select v-model="list_type" class="et-input w-auto min-w-[150px]">
								<option value="ALL">{{ __("Type : tous") }}</option>
								<option value="Principale">{{ __("Principale") }}</option>
								<option value="Complementaire">{{ __("Complémentaire") }}</option>
							</select>
						</div>
					</div>

					<div class="overflow-x-auto">
						<table class="w-full min-w-[860px] border-collapse text-left text-[12.5px]">
							<thead>
								<tr class="et-grid-head text-[10.5px] uppercase tracking-wider">
									<th class="w-36 px-4 py-2.5 font-semibold">{{ __("Mois") }}</th>
									<th class="px-3 py-2.5 font-semibold">{{ __("Référence") }}</th>
									<th class="w-32 px-3 py-2.5 font-semibold">{{ __("Type") }}</th>
									<th class="w-40 px-3 py-2.5 font-semibold">{{ __("N° e-tasrih") }}</th>
									<th class="w-32 px-3 py-2.5 text-right font-semibold">{{ __("Total Calculé") }}</th>
									<th class="w-36 px-3 py-2.5 text-right font-semibold">{{ __("TVA (ب / R)") }}</th>
									<th class="w-32 px-3 py-2.5 text-right font-semibold">{{ __("Liquidé") }}</th>
									<th class="w-28 px-3 py-2.5 text-center font-semibold">{{ __("Statut") }}</th>
									<th class="w-24 px-3 py-2.5 text-center font-semibold">{{ __("Document") }}</th>
									<th class="w-20 px-4 py-2.5 text-right font-semibold">{{ __("Action") }}</th>
								</tr>
							</thead>
							<tbody class="et-grid-body">
								<template v-if="list_loading">
									<tr v-for="i in 5" :key="i">
										<td v-for="j in 10" :key="j" class="px-3 py-3">
											<div class="et-skeleton h-4 w-3/4 animate-pulse rounded" />
										</td>
									</tr>
								</template>
								<template v-else-if="filtered_list.length">
									<tr
										v-for="row in filtered_list"
										:key="row.name"
										class="et-grid-row cursor-pointer transition-colors"
										@click="open_decl(row)"
									>
										<td class="et-strong whitespace-nowrap px-4 py-2.5 font-semibold">
											{{ MONTH_LABEL[row.mois] || row.mois }}
										</td>
										<td class="et-link whitespace-nowrap px-3 py-2.5 font-mono font-semibold">
											{{ row.name }}
										</td>
										<td class="et-lbl px-3 py-2.5">
											{{ row.type_declaration === 'Complementaire' ? __('Complémentaire') : __('Principale') }}
										</td>
										<td class="et-lbl whitespace-nowrap px-3 py-2.5 font-mono text-[12px]">
											{{ row.numero_declaration || "—" }}
										</td>
										<td class="et-strong px-3 py-2.5 text-right font-mono font-medium tabular-nums">
											{{ fmt_tn(row.total_a_payer) }}
										</td>
										<td
											class="px-3 py-2.5 text-right font-mono font-semibold tabular-nums"
											:class="flt(row.credit_suivant) > 0.0005 ? 'et-link' : 'et-strong'"
										>
											<template v-if="flt(row.credit_suivant) > 0.0005">R · {{ fmt_tn(row.credit_suivant) }}</template>
											<template v-else>ب · {{ fmt_tn(row.tva_a_payer) }}</template>
										</td>
										<td class="et-debit px-3 py-2.5 text-right font-mono font-semibold tabular-nums">
											{{ fmt_tn(row.montant_liquide) }}
										</td>
										<td class="px-3 py-2.5 text-center">
											<span class="inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold" :class="status_badge_class(row.status)">
												{{ status_label(row.status) }}
											</span>
										</td>
										<td class="px-3 py-2.5 text-center">
											<button v-if="row_attachments[row.name]?.attachment" type="button" class="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700 transition hover:bg-blue-100" :title="row_attachments[row.name]?.file_name || row_attachments[row.name]?.source_name" @click.stop="open_slide_doc(row_attachments[row.name])">{{ __("Voir") }}</button>
											<span v-else class="et-faint">—</span>
										</td>
										<td class="px-4 py-2.5 text-right">
											<button type="button" class="et-link text-[12px] font-semibold" @click.stop="open_decl(row)">
												{{ __("Ouvrir →") }}
											</button>
										</td>
									</tr>
								</template>
								<template v-else>
									<tr>
										<td colspan="10" class="et-lbl px-6 py-12 text-center">
											{{ __("Aucune déclaration trouvée.") }}
										</td>
									</tr>
								</template>
							</tbody>
						</table>
					</div>
				</div>
			</template>
		</main>

		<!-- ══ DETAIL / CREATION VIEW ═════════════════════════════════════════ -->
		<main v-else class="mx-auto max-w-[1440px] space-y-4 px-4 py-5 pb-28 sm:px-6">
			<div v-if="page_error?.length" class="et-err-box rounded-xl p-4">
				<div class="text-[13px] font-semibold">{{ __("Impossible d'ouvrir la déclaration") }}</div>
				<ul class="mt-2 list-disc space-y-1 pl-5 text-[13px]">
					<li v-for="(msg, i) in page_error" :key="i">{{ msg }}</li>
				</ul>
			</div>

			<div v-else-if="loading_doc" class="et-card rounded-xl p-6">
				<div class="et-skeleton h-10 w-64 animate-pulse rounded-lg" />
				<div class="mt-6 grid grid-cols-1 gap-4 md:grid-cols-5">
					<div v-for="i in 5" :key="i" class="et-skeleton h-9 animate-pulse rounded-lg" />
				</div>
				<div class="et-skeleton mt-6 h-48 animate-pulse rounded-lg" />
			</div>

			<template v-else-if="doc">
				<!-- Header Control Card -->
				<section class="et-card overflow-hidden rounded-xl">
					<div class="et-doc-head flex flex-col justify-between gap-3 px-5 py-4 sm:flex-row sm:items-center">
						<div class="flex items-start gap-3 sm:items-center">
							<div class="dm-icon flex size-10 shrink-0 items-center justify-center rounded-xl">
								<svg class="size-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8">
									<rect x="4" y="2" width="16" height="20" rx="2" />
									<line x1="8" y1="6" x2="16" y2="6" />
									<line x1="8" y1="10" x2="16" y2="10" />
									<line x1="8" y1="14" x2="12" y2="14" />
								</svg>
							</div>
							<div>
								<div class="flex flex-wrap items-center gap-2">
									<span class="et-faint text-[11px] font-semibold uppercase tracking-wider">
										{{ __("Moteur Fiscal · Déclaration Mensuelle") }}
									</span>
									<span class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold" :class="status_badge_class(status)">
										<span class="size-1.5 rounded-full bg-current" />
										{{ status_label(status) }}
									</span>
									<span v-if="doc.name" class="dm-badge-blue rounded px-2 py-0.5 font-mono text-[11px] font-semibold">
										{{ doc.name }}
									</span>
								</div>
								<h1 class="et-strong mt-0.5 text-[18px] font-bold tracking-tight">
									{{ page_title_text }}
								</h1>
							</div>
						</div>

						<!-- Workflow Stepper (real statuses: Brouillon -> Cloture -> Depose) -->
						<div class="et-segmented inline-flex shrink-0 items-center self-start rounded-lg p-1 text-[12px] font-medium sm:self-center">
							<span
								class="rounded-md px-3 py-1 transition-colors"
								:class="is_brouillon ? 'et-badge-warn font-semibold shadow-sm' : 'et-faint'"
							>
								{{ __("Brouillon") }}
							</span>
							<span
								class="rounded-md px-3 py-1 transition-colors"
								:class="is_cloture ? 'dm-badge-blue font-semibold shadow-sm' : 'et-faint'"
							>
								{{ __("Clôturée") }}
							</span>
							<span
								class="rounded-md px-3 py-1 transition-colors"
								:class="is_depose ? 'et-badge-ok font-semibold shadow-sm' : 'et-faint'"
							>
								{{ __("Déposée") }}
							</span>
						</div>
					</div>

					<div v-if="form_error?.length" class="et-err-box mx-5 mt-4 rounded-xl px-4 py-3 text-[13px]">
						<ul class="list-disc space-y-0.5 pl-5">
							<li v-for="(msg, i) in form_error" :key="i">{{ msg }}</li>
						</ul>
					</div>

					<div class="frappe-form-grid grid grid-cols-1 gap-4 p-5 sm:grid-cols-2 lg:grid-cols-12">
						<div class="lg:col-span-2">
							<FormControl
								v-model="doc.mois"
								type="select"
								:label="__('Mois')"
								:options="MONTHS"
								:required="true"
								:disabled="!is_new"
							/>
						</div>
						<div class="lg:col-span-3">
							<FormControl
								v-model="doc.type_declaration"
								type="select"
								:label="__('Type')"
								:options="TYPE_OPTIONS"
								:required="true"
								:disabled="!is_new"
							/>
						</div>
						<div class="lg:col-span-3">
							<FormControl
								v-model="doc.report_credit_anterieur"
								type="number"
								step="0.001"
								:label="__('Crédit reporté antérieur')"
								:disabled="!is_brouillon || is_new"
							/>
							<div class="et-faint mt-1 text-[10.5px]">{{ __("Négatif = crédit (1ère décl. ou report)") }}</div>
						</div>
						<div class="lg:col-span-2">
							<FormControl :model-value="status_label(status)" :label="__('Statut')" :disabled="true" />
						</div>
						<div class="lg:col-span-2">
							<FormControl :model-value="'TND · 3 déc.'" :label="__('Devise / Précision')" :disabled="true" />
						</div>
					</div>
				</section>

				<!-- Workspace Tabs Card -->
				<div class="et-card overflow-hidden rounded-xl">
					<div class="et-card-bar flex items-center justify-between gap-3 px-4 sm:px-5">
						<div class="flex items-center gap-1 overflow-x-auto sm:gap-2">
							<button
								type="button"
								class="dm-tab-btn"
								:class="active_tab === 'rubriques' ? 'is-active' : ''"
								@click="active_tab = 'rubriques'"
							>
								{{ __("Rubriques & Calcul") }}
							</button>
							<button
								type="button"
								class="dm-tab-btn"
								:class="active_tab === 'portail' ? 'is-active' : ''"
								@click="active_tab = 'portail'"
							>
								{{ __("Portail e-tasrih") }}
							</button>
							<button
								type="button"
								class="dm-tab-btn"
								:class="active_tab === 'totaux' ? 'is-active' : ''"
								@click="active_tab = 'totaux'"
							>
								{{ __("Totaux & Avertissements") }}
							</button>
						</div>

						<div class="flex shrink-0 items-center gap-1.5">
							<button v-if="!is_new && doc.name" type="button" class="h-7 rounded-lg border border-gray-300 bg-white px-2.5 text-[11.5px] font-medium text-gray-700 hover:bg-gray-50" @click="open_dm_preview">{{ __("Aperçu DM") }}</button>
							<button v-if="!is_new && doc.name" type="button" class="h-7 rounded-lg border border-emerald-600 bg-emerald-600 px-2.5 text-[11.5px] font-semibold text-white hover:bg-emerald-700" :disabled="dm_preview_exporting" @click="export_dm_xlsx">{{ __("XLSX") }}</button>
						<button
							v-if="is_brouillon"
							type="button"
							class="dm-recalc-btn h-7 shrink-0 rounded-lg px-2.5 text-[11.5px] font-semibold"
							:disabled="busy"
							@click="compute_dm"
						>
							{{ is_new ? __("Calculer") : __("Recalculer") }}
						</button>
						</div>
					</div>

					<!-- TAB 1: RUBRIQUES & CALCUL -->
					<div v-show="active_tab === 'rubriques'">
						<!-- 5 KPI Summary Strip -->
						<div class="et-doc-head grid grid-cols-2 gap-3 p-4 md:grid-cols-5">
							<div class="dm-kpi-box rounded-lg p-3">
								<div class="et-lbl text-[10.5px] font-medium">{{ __("RS Total") }}</div>
								<div class="et-strong mt-0.5 font-mono text-[14px] font-bold tabular-nums">{{ fmt_tn(doc.total_rs) }}</div>
							</div>
							<div class="dm-kpi-box rounded-lg p-3">
								<div class="et-lbl text-[10.5px] font-medium">{{ __("TFP + FOPROLOS") }}</div>
								<div class="et-strong mt-0.5 font-mono text-[14px] font-bold tabular-nums">{{ fmt_tn(flt(doc.total_tfp) + flt(doc.total_foprolos)) }}</div>
							</div>
							<div class="dm-kpi-box rounded-lg p-3">
								<div class="et-lbl text-[10.5px] font-medium">{{ __("TVA (Net / Report)") }}</div>
								<div class="mt-0.5 font-mono text-[14px] font-bold tabular-nums" :class="form_tva_is_report ? 'et-debit' : 'et-strong'">
									{{ form_tva_is_report ? `R · ${fmt_tn(doc.credit_suivant)}` : `ب · ${fmt_tn(doc.tva_a_payer)}` }}
								</div>
							</div>
							<div class="dm-kpi-box rounded-lg p-3">
								<div class="et-lbl text-[10.5px] font-medium">{{ __("DT + TCL") }}</div>
								<div class="et-strong mt-0.5 font-mono text-[14px] font-bold tabular-nums">{{ fmt_tn(flt(doc.total_timbre) + flt(doc.total_tcl)) }}</div>
							</div>
							<div class="dm-kpi-total col-span-2 rounded-lg p-3 md:col-span-1">
								<div class="text-[10.5px] font-medium opacity-75">{{ __("Total À Payer") }}</div>
								<div class="mt-0.5 font-mono text-[14px] font-bold tabular-nums">{{ fmt_tn(doc.total_a_payer) }}</div>
							</div>
						</div>

						<!-- Engine Calculation Table -->
						<div class="overflow-x-auto">
							<table class="w-full min-w-[900px] border-collapse text-left text-[12.5px]">
								<thead>
									<tr class="et-grid-head text-[10.5px] uppercase tracking-wider">
										<th class="w-20 px-4 py-2.5 font-semibold">{{ __("Famille") }}</th>
										<th class="w-24 px-2 py-2.5 font-semibold">{{ __("Code") }}</th>
										<th class="px-2 py-2.5 font-semibold">{{ __("Rubrique fiscale") }}</th>
										<th class="w-32 px-2 py-2.5 text-right font-semibold">{{ __("Brut (TND)") }}</th>
										<th class="w-24 px-2 py-2.5 text-right font-semibold">{{ __("Taux %") }}</th>
										<th class="w-32 px-2 py-2.5 text-right font-semibold">{{ __("Retenu") }}</th>
										<th class="w-32 px-2 py-2.5 text-right font-semibold">{{ __("Théorique") }}</th>
										<th class="w-28 px-2 py-2.5 text-right font-semibold">{{ __("Écart") }}</th>
										<th class="w-24 px-4 py-2.5 text-center font-semibold">{{ __("Écritures") }}</th>
									</tr>
								</thead>
								<tbody class="et-grid-body">
									<template v-if="doc.rubriques?.length">
										<tr
											v-for="r in doc.rubriques"
											:key="r.code"
											class="et-grid-row cursor-pointer transition-colors"
											:title="__('Cliquez pour voir les écritures du grand livre')"
											@click="open_rubrique_drill(r)"
										>
											<td class="px-4 py-2">
												<span class="dm-grp-pill" :class="famille_badge_class(r.famille)">{{ r.famille || "—" }}</span>
											</td>
											<td class="et-link px-2 py-2 font-mono text-[11.5px] font-semibold">{{ r.code }}</td>
											<td class="et-strong px-2 py-2 font-medium">{{ r.libelle }}</td>
											<td class="et-lbl px-2 py-2 text-right font-mono tabular-nums">{{ fmt_tn(r.montant_brut) }}</td>
											<td class="et-link px-2 py-2 text-right font-mono font-semibold tabular-nums">{{ fmt_pct(r.taux) }}</td>
											<td class="px-2 py-2 text-right font-mono font-semibold tabular-nums" :class="flt(r.retenu) < 0 ? 'et-debit' : 'et-strong'">
												{{ fmt_tn(r.retenu) }}
											</td>
											<td class="et-lbl px-2 py-2 text-right font-mono tabular-nums">{{ fmt_tn(r.retenu_theorique) }}</td>
											<td
												class="px-2 py-2 text-right font-mono font-semibold tabular-nums"
												:class="Math.abs(flt(r.ecart_theorique)) > 0.005 ? 'dm-amber' : 'et-faint'"
											>
												{{ fmt_tn(r.ecart_theorique) }}
											</td>
											<td class="px-4 py-2 text-center">
												<span class="et-pill-neutral rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold">
													{{ r.nb_ecritures || 0 }}
												</span>
											</td>
										</tr>
									</template>
									<template v-else>
										<tr>
											<td colspan="9" class="et-lbl px-6 py-12 text-center">
												{{ __("Aucune rubrique calculée — choisissez le mois et cliquez sur Calculer.") }}
											</td>
										</tr>
									</template>
								</tbody>
							</table>
						</div>
					</div>

					<!-- TAB 2: PORTAIL E-TASRIH -->
					<div v-show="active_tab === 'portail'" class="space-y-5 p-5">
						<div class="frappe-form-grid grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
							<div>
								<FormControl
									v-model="portal_draft.numero_declaration"
									:label="__('N° déclaration')"
									:placeholder="__('Numéro du reçu e-tasrih')"
									:disabled="!can_edit_portal"
								/>
							</div>
							<div>
								<FormControl
									v-model="portal_draft.acte"
									type="number"
									:label="__('Acte')"
									:disabled="!can_edit_portal"
								/>
							</div>
							<div>
								<FormControl
									v-model="portal_draft.date_liquidation"
									type="date"
									:label="__('Date liquidation')"
									:disabled="!can_edit_portal"
								/>
							</div>
							<div>
								<FormControl
									v-model="portal_draft.date_operation"
									type="date"
									:label="__('Date opération')"
									:disabled="!can_edit_portal"
								/>
							</div>
							<div>
								<FormControl
									v-model="portal_draft.mode_paiement"
									:label="__('Mode paiement')"
									:placeholder="__('Télépaiement, Virement...')"
									:disabled="!can_edit_portal"
								/>
							</div>
							<div>
								<FormControl
									v-model="portal_draft.quittance"
									:label="__('Quittance')"
									:disabled="!can_edit_portal"
								/>
							</div>
							<div>
								<FormControl
									v-model="portal_draft.situation_paiement"
									type="select"
									:label="__('Situation paiement')"
									:options="SITUATION_OPTIONS"
									:disabled="!can_edit_portal"
								/>
							</div>
							<div>
								<FormControl
									v-model="portal_draft.montant_liquide"
									type="number"
									step="0.001"
									:label="__('Montant liquidé (TND)')"
									:disabled="!can_edit_portal"
								/>
								<div
									v-if="form_has_liq"
									class="mt-1 text-[10.5px] font-semibold"
									:class="form_recon_ok ? 'et-debit' : 'dm-amber'"
								>
									{{ form_recon_ok ? __("✓ Exact match vs calculé") : `${__("Écart :")} ${fmt_tn(form_recon_diff)} TND` }}
								</div>
							</div>
						</div>

						<!-- Portal Meta Row -->
						<div v-if="doc.echeance || doc.depose_le" class="flex flex-wrap gap-3 text-[12px]">
							<span v-if="doc.echeance" class="et-pill-neutral rounded-lg px-3 py-1">
								{{ __("Échéance :") }} <strong class="font-mono">{{ fmt_date_fr(doc.echeance) }}</strong>
							</span>
							<span v-if="doc.depose_le" class="et-badge-ok rounded-lg px-3 py-1">
								{{ __("Déposé le :") }} <strong class="font-mono">{{ doc.depose_le }}</strong>
							</span>
						</div>

						<!-- Lignes portail child table -->
						<div class="et-grid-card overflow-hidden rounded-xl">
							<div class="et-card-bar flex items-center justify-between px-4 py-2.5">
								<h3 class="et-strong text-[12px] font-semibold uppercase tracking-wide">
									{{ __("Lignes portail (Reçu e-tasrih)") }}
								</h3>
								<button
									v-if="can_edit_portal"
									type="button"
									class="et-btn et-btn-outline h-7 px-2.5 text-[11.5px]"
									@click="add_portal_line"
								>
									+ {{ __("Ajouter ligne") }}
								</button>
							</div>
							<div class="overflow-x-auto">
								<table class="w-full min-w-[700px] border-collapse text-left text-[12px]">
									<thead>
										<tr class="et-grid-head text-[10.5px] uppercase tracking-wider">
											<th class="px-4 py-2">{{ __("Impôt") }}</th>
											<th class="w-32 px-2 py-2 text-right">{{ __("Principal") }}</th>
											<th class="w-28 px-2 py-2 text-right">{{ __("Déduction") }}</th>
											<th class="w-32 px-2 py-2 text-right">{{ __("Due / Report") }}</th>
											<th class="w-28 px-2 py-2 text-right">{{ __("Pénalités") }}</th>
											<th class="w-32 px-3 py-2 text-right">{{ __("Total") }}</th>
											<th v-if="can_edit_portal" class="w-10 px-2 py-2"></th>
										</tr>
									</thead>
									<tbody class="et-grid-body">
										<tr v-for="(line, idx) in portal_draft.portail_lignes" :key="idx" class="et-grid-row">
											<td class="px-3 py-1.5">
												<select v-if="can_edit_portal" v-model="line.impot" class="et-cell-input w-full rounded px-2 py-1">
													<option v-for="opt in PORTAL_IMPOTS" :key="opt" :value="opt">{{ opt }}</option>
												</select>
												<span v-else class="et-strong font-medium">{{ line.impot }}</span>
											</td>
											<td class="px-2 py-1.5 text-right">
												<input v-if="can_edit_portal" v-model.number="line.montant_principal" type="number" step="0.001" class="et-cell-input w-full rounded px-2 py-1 text-right font-mono" @input="update_portal_line_total(line)" />
												<span v-else class="font-mono tabular-nums">{{ fmt_tn(line.montant_principal) }}</span>
											</td>
											<td class="px-2 py-1.5 text-right">
												<input v-if="can_edit_portal" v-model.number="line.deduction" type="number" step="0.001" class="et-cell-input w-full rounded px-2 py-1 text-right font-mono" @input="update_portal_line_total(line)" />
												<span v-else class="font-mono tabular-nums">{{ fmt_tn(line.deduction) }}</span>
											</td>
											<td class="px-2 py-1.5 text-right">
												<input v-if="can_edit_portal" v-model.number="line.taxe_due_ou_report" type="number" step="0.001" class="et-cell-input w-full rounded px-2 py-1 text-right font-mono" @input="update_portal_line_total(line)" />
												<span v-else class="font-mono tabular-nums">{{ fmt_tn(line.taxe_due_ou_report) }}</span>
											</td>
											<td class="px-2 py-1.5 text-right">
												<input v-if="can_edit_portal" v-model.number="line.penalites_retard" type="number" step="0.001" class="et-cell-input w-full rounded px-2 py-1 text-right font-mono" @input="update_portal_line_total(line)" />
												<span v-else class="font-mono tabular-nums">{{ fmt_tn(line.penalites_retard) }}</span>
											</td>
											<td class="et-strong px-3 py-1.5 text-right font-mono font-semibold tabular-nums">
												{{ fmt_tn(line.total) }}
											</td>
											<td v-if="can_edit_portal" class="px-2 py-1.5 text-center">
												<button type="button" class="et-faint hover:text-red-500" @click="portal_draft.portail_lignes.splice(idx, 1)">✕</button>
											</td>
										</tr>
										<tr v-if="!portal_draft.portail_lignes.length">
											<td :colspan="can_edit_portal ? 7 : 6" class="et-lbl px-4 py-6 text-center">
												{{ can_edit_portal ? __("Optionnel — sans lignes, les totaux calculés seront pré-remplis au dépôt.") : __("Aucune ligne portail enregistrée.") }}
											</td>
										</tr>
									</tbody>
								</table>
							</div>
						</div>

						<div v-if="can_edit_portal" class="flex justify-end">
							<button type="button" class="dm-btn-primary h-9 rounded-lg px-4 text-[12.5px] font-semibold" :disabled="busy" @click="depose_dm">
								{{ __("Enregistrer le dépôt e-tasrih") }}
							</button>
						</div>
					</div>

					<!-- TAB 3: TOTAUX & AVERTISSEMENTS -->
					<div v-show="active_tab === 'totaux'" class="space-y-4 p-5">
						<div class="grid grid-cols-2 gap-3 md:grid-cols-5">
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("TVA collectée") }}</div>
								<div class="et-strong mt-1 font-mono text-[16px] font-bold tabular-nums">{{ fmt_tn(doc.tva_collectee) }}</div>
							</div>
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("TVA déductible") }}</div>
								<div class="et-debit mt-1 font-mono text-[16px] font-bold tabular-nums">{{ fmt_tn(doc.tva_deductible) }}</div>
							</div>
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("TVA à payer") }}</div>
								<div class="et-strong mt-1 font-mono text-[16px] font-bold tabular-nums">{{ fmt_tn(doc.tva_a_payer) }}</div>
							</div>
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("Crédit suivant") }}</div>
								<div class="et-link mt-1 font-mono text-[16px] font-bold tabular-nums">{{ fmt_tn(doc.credit_suivant) }}</div>
							</div>
							<div class="dm-kpi-total rounded-xl p-3.5">
								<div class="text-[11px] opacity-75">{{ __("Total à payer") }}</div>
								<div class="mt-1 font-mono text-[16px] font-bold tabular-nums">{{ fmt_tn(doc.total_a_payer) }}</div>
							</div>
						</div>

						<div class="grid grid-cols-2 gap-3 md:grid-cols-5">
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("Total RS") }}</div>
								<div class="et-strong mt-1 font-mono text-[15px] font-bold tabular-nums">{{ fmt_tn(doc.total_rs) }}</div>
							</div>
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("Total TFP") }}</div>
								<div class="et-strong mt-1 font-mono text-[15px] font-bold tabular-nums">{{ fmt_tn(doc.total_tfp) }}</div>
							</div>
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("Total FOPROLOS") }}</div>
								<div class="et-strong mt-1 font-mono text-[15px] font-bold tabular-nums">{{ fmt_tn(doc.total_foprolos) }}</div>
							</div>
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("Total Timbre") }}</div>
								<div class="et-strong mt-1 font-mono text-[15px] font-bold tabular-nums">{{ fmt_tn(doc.total_timbre) }}</div>
							</div>
							<div class="dm-kpi-box rounded-xl p-3.5">
								<div class="et-lbl text-[11px]">{{ __("Total TCL") }}</div>
								<div class="et-strong mt-1 font-mono text-[15px] font-bold tabular-nums">{{ fmt_tn(doc.total_tcl) }}</div>
							</div>
						</div>

						<div v-if="doc.avertissements" class="et-badge-warn rounded-xl p-4 text-[12.5px]">
							<div class="font-semibold">{{ __("Avertissements") }}</div>
							<pre class="mt-1 whitespace-pre-wrap font-sans">{{ doc.avertissements }}</pre>
						</div>
					</div>
				</div>
			</template>
		</main>

		<!-- Sticky Bottom Financial Summary Bar (detail mode) -->
		<footer v-if="mode !== 'list' && doc && !loading_doc && !page_error?.length" class="et-totals-bar sticky bottom-0 z-20 shrink-0">
			<div class="mx-auto flex h-14 max-w-[1440px] items-center justify-between gap-4 px-4 sm:px-6">
				<div class="flex items-center gap-2.5 text-[12px]">
					<span
						v-if="form_recon_ok"
						class="et-badge-ok inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-semibold"
					>
						<span class="size-1.5 rounded-full bg-emerald-500"></span>
						{{ __("Calculé = Liquidé") }}
					</span>
					<span
						v-else-if="form_has_liq"
						class="et-badge-warn inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-semibold"
					>
						<span class="size-1.5 rounded-full bg-amber-500"></span>
						{{ __("Écart :") }} {{ fmt_tn(form_recon_diff) }}
					</span>
					<span v-else class="et-pill-neutral inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-medium">
						{{ __("Non déposé") }}
					</span>
					<span v-if="doc.echeance" class="et-faint hidden sm:inline">
						{{ __("Échéance :") }} {{ fmt_date_fr(doc.echeance) }}
					</span>
				</div>

				<div class="flex items-center gap-4 font-mono text-[12px] sm:gap-7 sm:text-[13px]">
					<div class="flex items-center gap-1.5">
						<span class="et-lbl hidden font-sans text-[10.5px] font-semibold uppercase sm:inline">{{ __("Total Calculé") }}</span>
						<span class="et-strong font-bold tabular-nums">{{ fmt_tn(doc.total_a_payer) }}</span>
						<span class="et-faint text-[10.5px]">TND</span>
					</div>
					<div class="et-divider h-4 w-px" />
					<div class="flex items-center gap-1.5">
						<span class="et-lbl hidden font-sans text-[10.5px] font-semibold uppercase sm:inline">
							{{ form_tva_is_report ? __("Crédit TVA") : __("TVA à payer") }}
						</span>
						<span class="et-link font-bold tabular-nums">
							{{ fmt_tn(form_tva_is_report ? doc.credit_suivant : doc.tva_a_payer) }}
						</span>
						<span class="et-faint text-[10.5px]">{{ form_tva_is_report ? "R" : "ب" }}</span>
					</div>
					<div class="et-divider h-4 w-px" />
					<div class="flex items-center gap-1.5">
						<span class="et-lbl hidden font-sans text-[10.5px] font-semibold uppercase sm:inline">{{ __("Net Liquidé") }}</span>
						<span class="et-debit font-bold tabular-nums">
							{{ fmt_tn(is_depose ? doc.montant_liquide : portal_draft.montant_liquide) }}
						</span>
						<span class="et-faint text-[10.5px]">TND</span>
					</div>
				</div>
			</div>
		</footer>

		<!-- Rubrique Ledger Drill-down Modal -->
		<Dialog v-model="drill_open" :options="{ size: '4xl', title: `${__('Écritures de la rubrique')} ${drill_data.code}${drill_data.libelle ? ' — ' + drill_data.libelle : ''}` }">
			<template #body-content>
				<div v-if="drill_loading" class="py-8 text-center text-[13px] opacity-70">
					{{ __("Chargement des écritures...") }}
				</div>
				<div v-else class="max-h-[420px] overflow-auto rounded-lg border border-slate-200">
					<table class="w-full border-collapse text-left text-[12px]">
						<thead class="bg-slate-50 text-[10.5px] uppercase text-slate-500">
							<tr>
								<th class="px-3 py-2">{{ __("Date") }}</th>
								<th class="px-2 py-2">{{ __("Jrn") }}</th>
								<th class="px-2 py-2">{{ __("Mvt") }}</th>
								<th class="px-2 py-2">{{ __("Compte") }}</th>
								<th class="px-2 py-2">{{ __("Libellé") }}</th>
								<th class="px-2 py-2 text-right">{{ __("Débit") }}</th>
								<th class="px-2 py-2 text-right">{{ __("Crédit") }}</th>
								<th class="px-2 py-2"></th>
							</tr>
						</thead>
						<tbody class="divide-y divide-slate-100">
							<tr v-for="row in drill_data.rows" :key="row.name">
								<td class="whitespace-nowrap px-3 py-1.5 font-mono">{{ fmt_date_fr(row.posting_date) }}</td>
								<td class="px-2 py-1.5 font-mono">{{ row.journal }}</td>
								<td class="px-2 py-1.5 font-mono">{{ row.mvt }}</td>
								<td class="px-2 py-1.5 font-mono">{{ row.account }}</td>
								<td class="px-2 py-1.5">{{ row.libelle }}</td>
								<td class="px-2 py-1.5 text-right font-mono">{{ fmt_tn(row.debit) }}</td>
								<td class="px-2 py-1.5 text-right font-mono">{{ fmt_tn(row.credit) }}</td>
								<td class="px-2 py-1.5 text-right">
									<button
										v-if="row.source_entry_doctype && row.source_entry"
										type="button"
										class="font-semibold text-blue-600 hover:underline"
										@click="open_ledger_source(row)"
									>
										{{ __("Ouvrir") }}
									</button>
								</td>
							</tr>
							<tr v-if="!drill_data.rows.length">
								<td colspan="8" class="px-3 py-6 text-center text-slate-400">{{ __("Aucune écriture.") }}</td>
							</tr>
						</tbody>
						<tfoot class="bg-slate-50 font-semibold">
							<tr>
								<td colspan="5" class="px-3 py-2">{{ __("Totaux") }}</td>
								<td class="px-2 py-2 text-right font-mono">{{ fmt_tn(drill_data.total_debit) }}</td>
								<td class="px-2 py-2 text-right font-mono">{{ fmt_tn(drill_data.total_credit) }}</td>
								<td></td>
							</tr>
						</tfoot>
					</table>
				</div>
			</template>
			<template #actions>
				<Button variant="subtle" :label="__('Fermer')" @click="drill_open = false" />
			</template>
		</Dialog>
		<DmPreviewDrawer
			:open="dm_preview_open"
			:title="__('Déclaration Mensuelle — Officielle (Jinja / XLSX)')"
			:engine="dm_preview_engine"
			:filename="dm_preview_filename"
			:loading="dm_preview_loading"
			:exporting="dm_preview_exporting"
			:error="dm_preview_error"
			:pdf-warning="dm_preview_warning"
			:html="dm_preview_html"
			:pdf-url="dm_preview_pdf_url"
			v-model:view="dm_preview_view"
			@close="dm_preview_open = false"
			@refresh="refresh_dm_preview"
			@export-xlsx="export_dm_xlsx"
		/>
		<DocumentSlideOver
			:open="slide_doc.open"
			:url="slide_doc.url"
			:source-doctype="slide_doc.source_doctype"
			:source-name="slide_doc.source_name"
			:filename="slide_doc.filename"
			@close="close_slide_doc"
			@open-source="() => { if (slide_doc.source_name) { close_slide_doc(); frappe.set_route('mensuelle-view', 'inspect', slide_doc.source_name); } }"
		/>
		<AttachFacturationModal
			:open="attach_open"
			:entry-doctype="DOCTYPE"
			:entry-name="doc?.name || ''"
			current-source-doctype="Mensuelle"
			:current-source-name="doc?.mensuelle || ''"
			@close="attach_open = false"
			@attached="on_source_attached"
			@preview="open_slide_doc"
		/>
	</div>
</template>

<style scoped>
/* ── Light Design Tokens ─────────────────────────────────────────────────── */
.entries-island {
	--et-canvas: #f5f6f8;
	--et-surface: #ffffff;
	--et-surface-alt: rgba(248, 250, 252, 0.72);
	--et-surface-head: #f8fafc;
	--et-surface-track: #f1f5f9;
	--et-surface-hover: rgba(239, 246, 255, 0.45);
	--et-border: #e2e8f0;
	--et-border-input: #d1d5db;
	--et-divider: #f1f5f9;
	--et-text: #0f172a;
	--et-text-secondary: #334155;
	--et-text-muted: #64748b;
	--et-text-faint: #94a3b8;
	--et-link: #1d4ed8;
	--et-debit: #047857;
	--et-amber: #b45309;
	--et-ok-bg: #ecfdf5;
	--et-ok-fg: #047857;
	--et-ok-bd: #a7f3d0;
	--et-warn-bg: #fffbeb;
	--et-warn-fg: #92400e;
	--et-warn-bd: #fde68a;
	--et-err-bg: #fef2f2;
	--et-err-fg: #b91c1c;
	--et-err-bd: #fecaca;
	--et-blue-bg: #eff6ff;
	--et-blue-fg: #1d4ed8;
	--et-blue-bd: #bfdbfe;
	--et-total-bg: #0f172a;
	--et-total-fg: #ffffff;
	--et-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
	--et-skeleton: #e2e8f0;

	background: var(--et-canvas);
	color: var(--et-text);
	font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
	-webkit-font-smoothing: antialiased;
}

/* ── Exact Frappe Espresso Dark Mode Tokens ──────────────────────────────── */
.entries-island.is-dark,
:global([data-theme="dark"] .entries-island) {
	--et-canvas: #171717;
	--et-surface: #1f1f1f;
	--et-surface-alt: #242424;
	--et-surface-head: #242424;
	--et-surface-track: #292929;
	--et-surface-hover: #292929;
	--et-border: #383838;
	--et-border-input: #424242;
	--et-divider: #292929;
	--et-text: #f8f8f8;
	--et-text-secondary: #d9d9d9;
	--et-text-muted: #999999;
	--et-text-faint: #7a7a7a;
	--et-link: #76bef9;
	--et-debit: #7edaa1;
	--et-amber: #fcd34d;
	--et-ok-bg: #0a3020;
	--et-ok-fg: #7edaa1;
	--et-ok-bd: #173b2c;
	--et-warn-bg: #3d2c0a;
	--et-warn-fg: #fcd34d;
	--et-warn-bd: #5c4312;
	--et-err-bg: #4c0d0d;
	--et-err-fg: #f79596;
	--et-err-bd: #6b1515;
	--et-blue-bg: #0f233d;
	--et-blue-fg: #76bef9;
	--et-blue-bd: #063465;
	--et-total-bg: #292929;
	--et-total-fg: #f8f8f8;
	--et-shadow: none;
	--et-skeleton: #292929;

	color-scheme: dark;
}

.et-card { background: var(--et-surface); border: 1px solid var(--et-border); box-shadow: var(--et-shadow); }
.et-card-bar { background: var(--et-surface-alt); border-bottom: 1px solid var(--et-border); }
.et-doc-head { border-bottom: 1px solid var(--et-divider); }
.et-grid-card { background: var(--et-surface); border: 1px solid var(--et-border); }
.et-grid-head { background: var(--et-surface-head); border-bottom: 1px solid var(--et-border); color: var(--et-text-muted); }
.et-grid-body > tr + tr { border-top: 1px solid var(--et-divider); }
.et-grid-row:hover { background: var(--et-surface-hover); }
.et-totals-bar { background: var(--et-surface); border-top: 1px solid var(--et-border); box-shadow: 0 -4px 16px rgba(15, 23, 42, 0.05); }
.et-strong { color: var(--et-text); }
.et-lbl { color: var(--et-text-muted); }
.et-faint { color: var(--et-text-faint); }
.et-link { color: var(--et-link); }
.et-debit { color: var(--et-debit); }
.dm-amber { color: var(--et-amber); }
.et-divider { background: var(--et-border); }
.et-skeleton { background: var(--et-skeleton); }
.et-segmented { background: var(--et-surface-track); border: 1px solid var(--et-border); }
.dm-progress-track { background: var(--et-surface-track); }
.dm-icon { background: var(--et-blue-bg); color: var(--et-blue-fg); border: 1px solid var(--et-blue-bd); }
.dm-kpi-box { background: var(--et-surface); border: 1px solid var(--et-border); }
.dm-kpi-total { background: var(--et-total-bg); color: var(--et-total-fg); border: 1px solid var(--et-border); }

.et-pill-neutral { background: var(--et-surface-track); border: 1px solid var(--et-border); color: var(--et-text-secondary); }
.et-badge-ok { background: var(--et-ok-bg); color: var(--et-ok-fg); border: 1px solid var(--et-ok-bd); }
.et-badge-warn { background: var(--et-warn-bg); color: var(--et-warn-fg); border: 1px solid var(--et-warn-bd); }
.dm-badge-blue { background: var(--et-blue-bg); color: var(--et-blue-fg); border: 1px solid var(--et-blue-bd); }
.et-err-box { background: var(--et-err-bg); border: 1px solid var(--et-err-bd); color: var(--et-err-fg); }

/* Tabs */
.dm-tab-btn {
	padding: 12px 10px;
	font-size: 13px;
	font-weight: 500;
	border-bottom: 2px solid transparent;
	color: var(--et-text-muted);
	white-space: nowrap;
	background: transparent;
	cursor: pointer;
	transition: color 0.15s ease, border-color 0.15s ease;
}
.dm-tab-btn:hover { color: var(--et-text); }
.dm-tab-btn.is-active {
	color: var(--et-link);
	border-bottom-color: var(--et-link);
	font-weight: 600;
}

.dm-recalc-btn {
	background: var(--et-blue-bg);
	color: var(--et-blue-fg);
	border: 1px solid var(--et-blue-bd);
	cursor: pointer;
}
.dm-btn-primary {
	background: var(--et-link);
	color: #ffffff;
	border: 0;
	cursor: pointer;
}
.entries-island.is-dark .dm-btn-primary,
:global([data-theme="dark"] .entries-island .dm-btn-primary) {
	background: #2563eb;
	color: #ffffff;
}

/* Famille Pills */
.dm-grp-pill {
	display: inline-flex;
	align-items: center;
	justify-content: center;
	padding: 2px 7px;
	font-size: 10px;
	font-weight: 700;
	border-radius: 5px;
	font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, monospace;
	letter-spacing: 0.02em;
	border: 1px solid var(--et-border);
}
.dm-gp-RS { background: #eff6ff; color: #1d4ed8; border-color: #bfdbfe; }
.dm-gp-TFP { background: #f5f3ff; color: #6d28d9; border-color: #ddd6fe; }
.dm-gp-FOPR { background: #fdf4ff; color: #a21caf; border-color: #f5d0fe; }
.dm-gp-TVA { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }
.dm-gp-DT { background: #fffbeb; color: #b45309; border-color: #fde68a; }
.dm-gp-TCL { background: #f0f9ff; color: #0369a1; border-color: #bae6fd; }
.dm-gp-AUTRE { background: var(--et-surface-track); color: var(--et-text-secondary); border-color: var(--et-border); }

.entries-island.is-dark .dm-gp-RS,
:global([data-theme="dark"] .entries-island .dm-gp-RS) { background: #0f233d; color: #76bef9; border-color: #063465; }
.entries-island.is-dark .dm-gp-TFP,
:global([data-theme="dark"] .entries-island .dm-gp-TFP) { background: #2e1f4d; color: #c4b5fd; border-color: #4c3575; }
.entries-island.is-dark .dm-gp-FOPR,
:global([data-theme="dark"] .entries-island .dm-gp-FOPR) { background: #3b1742; color: #f0abfc; border-color: #6b21a8; }
.entries-island.is-dark .dm-gp-TVA,
:global([data-theme="dark"] .entries-island .dm-gp-TVA) { background: #0a3020; color: #7edaa1; border-color: #173b2c; }
.entries-island.is-dark .dm-gp-DT,
:global([data-theme="dark"] .entries-island .dm-gp-DT) { background: #3d2c0a; color: #fcd34d; border-color: #5c4312; }
.entries-island.is-dark .dm-gp-TCL,
:global([data-theme="dark"] .entries-island .dm-gp-TCL) { background: #0b2f38; color: #67e8f9; border-color: #164e63; }

/* Buttons & Inputs */
.et-btn { height: 32px; display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 0 12px; border-radius: 8px; font-size: 12px; font-weight: 500; cursor: pointer; }
.et-btn-outline { background: var(--et-surface); border: 1px solid var(--et-border); color: var(--et-text-secondary); }
.et-btn-outline:hover { background: var(--et-surface-track); color: var(--et-text); }
.et-input { height: 36px; background: var(--et-surface); border: 1px solid var(--et-border-input); border-radius: 8px; padding: 0 11px; font-size: 13px; color: var(--et-text); }
.et-input:focus { outline: none; border-color: var(--et-link); box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12); }
.et-cell-input { background: transparent; border: 1px solid var(--et-border); color: var(--et-text); font-size: 12px; }
.et-cell-input:focus { outline: none; background: var(--et-surface); border-color: var(--et-link); }

.frappe-form-grid :deep(label),
.frappe-form-grid :deep([data-slot="label"]) {
	font-size: 11.5px !important;
	font-weight: 600 !important;
	color: var(--et-text-secondary) !important;
	margin-bottom: 5px !important;
}
.frappe-form-grid :deep(input:not([type="checkbox"])),
.frappe-form-grid :deep(select) {
	height: 36px !important;
	min-height: 36px !important;
	border-radius: 8px !important;
	border: 1px solid var(--et-border-input) !important;
	background-color: var(--et-surface) !important;
	font-size: 13px !important;
	color: var(--et-text) !important;
}
.entries-island.is-dark .frappe-form-grid :deep(input:not([type="checkbox"])),
:global([data-theme="dark"] .entries-island .frappe-form-grid input:not([type="checkbox"])),
:global([data-theme="dark"] .entries-island .frappe-form-grid select) {
	background-color: #242424 !important;
}
.frappe-form-grid :deep(input:disabled),
.frappe-form-grid :deep(select:disabled) {
	background-color: var(--et-surface-head) !important;
	color: var(--et-text-muted) !important;
	border-color: var(--et-border) !important;
	opacity: 1 !important;
}
</style>

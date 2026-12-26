// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("Axeane Bridge", {
	refresh(frm) {
		frm.disable_save();
		frm.page.set_title(__("Pont Axeane Kompta → ERPNext"));

		render_routing_rules(frm);
		render_actions_bar(frm);
		load_bridge_onboarding(frm);

		if (!frm._ab_initialized) {
			frm._ab_initialized = true;
			inspect_token(frm);
		}
	},
});

function render_routing_rules(frm) {
	const $info = $(frm.fields_dict.transaction_routing_info.wrapper);
	$info.html(`
		<div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:12px 14px; font-size:12px; color:#334155; margin-top:8px;">
			<div style="font-weight:700; margin-bottom:6px; color:#1e293b;">Règles d'affectation automatique dans les modules :</div>
			<ul style="margin:0; padding-left:18px; line-height:1.6;">
				<li><strong>Compte 401* (Fournisseur)</strong> → Matérialisé dans <code>Payable Transaction</code> (Journal AC)</li>
				<li><strong>Compte 411* (Client)</strong> → Matérialisé dans <code>Receivable Transaction</code> (Journal VT)</li>
				<li><strong>Comptes 5* / OD</strong> → Matérialisé dans <code>Treasury Transaction</code> (Journaux BQ / OD)</li>
				<li><strong>Comptes auxiliaires &amp; tiers Axeane</strong> → Crée/enrichit <code>Client</code> (411xxx) et <code>Fournisseur</code> (401xxx) via <code>comptes_api</code> (avec <code>tier_novia</code> &amp; <code>listTierComptable</code>)</li>
				<li><strong>Comptes de taxes nommés &amp; <code>taux_taxe</code></strong> → Crée/met à jour <code>Modele Taxe</code> via <code>comptes_api</code> (TVA 19%/13%/7%, RS, Timbre, FODEC, TCL — sous-comptes RS fournisseur 432xxx sans taux ignorés)</li>
				<li><strong>Comptes 532xxx &amp; modèles</strong> → Crée <code>Banque</code> (liée au journal BQ) et <code>Journal Model</code> (<code>modeleEcriture</code>)</li>
			</ul>
		</div>
	`);
}

function render_actions_bar(frm) {
	const $actions = $(frm.fields_dict.actions_html.wrapper);
	$actions.html(`
		<div id="bridge-onboarding-panel" style="background:#f0f9ff; border:1px solid #bae6fd; border-radius:6px; padding:12px 14px; font-size:12px; color:#0c4a6e; margin-top:8px;">
			<div style="font-weight:700; margin-bottom:4px;">Extension navigateur Kompta (Chrome &amp; Edge) — lecture seule Axeane</div>
			<div id="bridge-onboarding-steps" style="line-height:1.6;">Chargement des instructions d'installation de l'extension...</div>
		</div>
		<div style="display:flex; flex-wrap:wrap; gap:12px; align-items:center; margin:16px 0;">
			<button type="button" class="btn btn-default btn-sm" id="btn-inspect-jwt" style="font-weight:600;">
				<i class="fa fa-search" style="margin-right:6px;"></i>1. Analyser le JWT
			</button>
			<button type="button" class="btn btn-primary btn-sm" id="btn-run-bridge-import" style="font-weight:700; background:#2490ef; border-color:#2490ef;">
				<i class="fa fa-cloud-download" style="margin-right:6px;"></i>2. Importer TOUT (toutes entreprises du JWT)
			</button>
			<span id="bridge-spinner" style="display:none; font-size:12px; color:#64748b;">
				<i class="fa fa-spinner fa-spin" style="margin-right:6px;"></i>Importation et matérialisation en cours...
			</span>
		</div>
		<div style="margin:8px 0 4px 0; font-size:12px; color:#334155;">
			<label style="display:inline-flex; align-items:center; gap:6px; font-weight:600; cursor:pointer; margin:0;">
				<input type="checkbox" id="chk-import-all-companies" checked style="margin:0;">
				Importer toutes les entreprises, tous les exercices et toutes les données du JWT (sans exception)
			</label>
			<div style="font-size:11px; color:#64748b; margin-top:3px;">
				Entreprise, paramètres légaux, exercices, plan comptable, clients/fournisseurs, journaux, opérations de trésorerie, configuration DM, pièces justificatives (PDF) et Grand Livre.
			</div>
		</div>
	`);

	$actions.find("#btn-inspect-jwt").on("click", () => inspect_token(frm));
	$actions.find("#btn-run-bridge-import").on("click", () => run_import(frm));
}

function load_bridge_onboarding(frm) {
	frappe.call({
		method: "erpnext.custom_modules.organization.doctype.axeane_bridge.axeane_bridge.get_bridge_onboarding",
		callback(r) {
			const info = r && r.message;
			const $steps = $(frm.fields_dict.actions_html.wrapper).find("#bridge-onboarding-steps");
			if (!info || !$steps.length) return;
			const extPath = info.extension_dir_windows || info.extension_dir_wsl || "extension/";
			const steps = info.steps || [];
			$steps.html(`
				<ol style="margin:0; padding-left:18px; line-height:1.65;">
					${steps.map((s) => `<li>${frappe.utils.escape_html(s)}</li>`).join("")}
				</ol>
				<div style="margin-top:6px; font-size:11px; color:#475569;">
					Dossier extension : <code>${frappe.utils.escape_html(extPath)}</code> ·
					Chrome : <code>${frappe.utils.escape_html(info.chrome_extensions_url || "chrome://extensions")}</code> ·
					Edge : <code>${frappe.utils.escape_html(info.edge_extensions_url || "edge://extensions")}</code> ·
					Bridge local : <code>${frappe.utils.escape_html(info.bridge_url || "http://127.0.0.1:8787")}</code>
				</div>
			`);
		},
	});
}

function inspect_token(frm) {
	const jwt_token = (frm.doc.jwt_token || "").trim();
	const base_url = (frm.doc.base_url || "").trim();

	frappe.call({
		method: "erpnext.custom_modules.organization.doctype.axeane_bridge.axeane_bridge.get_cached_or_inspect_token",
		args: { jwt_token, base_url },
		freeze: true,
		freeze_message: __("Analyse du jeton Axeane..."),
		callback(r) {
			if (!r || !r.message) return;
			const res = r.message;

			// If token was auto-discovered from local secrets, populate it in the field
			if (res.token && !frm.doc.jwt_token) {
				frm.set_value("jwt_token", res.token);
			}

			render_token_status(frm, res);
			render_companies_discovery(frm, res);
		},
	});
}

function render_token_status(frm, res) {
	const $status = $(frm.fields_dict.token_status_html.wrapper);
	if (!res.has_token) {
		$status.html(`
			<div style="padding:10px; border-radius:6px; background:#fff1f2; border:1px solid #fecdd3; color:#9f1239; font-size:12px;">
				<i class="fa fa-exclamation-circle" style="margin-right:6px;"></i>${res.message || __("Aucun jeton JWT détecté. Collez votre token.")}
			</div>
		`);
		return;
	}

	const badge_bg = res.valid ? "#ecfdf5" : "#fff1f2";
	const badge_border = res.valid ? "#a7f3d0" : "#fecdd3";
	const badge_color = res.valid ? "#065f46" : "#9f1239";
	const icon = res.valid ? "fa-check-circle" : "fa-times-circle";

	$status.html(`
		<div style="padding:10px 14px; border-radius:6px; background:${badge_bg}; border:1px solid ${badge_border}; color:${badge_color}; font-size:12px;">
			<div style="font-weight:700; display:flex; align-items:center; gap:6px;">
				<i class="fa ${icon}"></i> Jeton Axeane : ${res.expires_in}
			</div>
			<div style="margin-top:4px; font-size:11px; color:#475569;">
				Utilisateur : <strong>${res.user || "Inconnu"}</strong> (Acteur ID : ${res.acteur_id || "N/A"}) · Rôles : ${res.roles?.length || 0}
			</div>
		</div>
	`);
}

function render_companies_discovery(frm, res) {
	const $discovery = $(frm.fields_dict.discovery_html.wrapper);
	const companies = res.companies || [];

	if (!companies.length) {
		$discovery.html(`
			<div style="padding:14px; background:#f8fafc; border:1px dashed #cbd5e1; border-radius:6px; font-size:12px; color:#64748b; text-align:center;">
				${__("Aucune entreprise découverte avec ce token. Vérifiez la validité du JWT.")}
			</div>
		`);
		return;
	}

	let html = `
		<div style="display:flex; flex-direction:column; gap:10px; margin-top:6px;">
			<div style="font-size:12px; font-weight:600; color:#334155;">
				Entreprises découvertes dans le JWT (${companies.length}) — l'option <strong>« Importer TOUT »</strong> inclut automatiquement toutes les entreprises et tous les exercices ci-dessous.
				Pour un import ciblé, décochez l'option « Importer toutes les entreprises » puis choisissez une entreprise et ses exercices :
			</div>
	`;

	companies.forEach((c, idx) => {
		const is_first = idx === 0;
		html += `
			<div class="company-card" style="border:1px solid #cbd5e1; border-radius:6px; padding:12px; background:#ffffff; transition:all 0.15s ease;">
				<div style="display:flex; align-items:baseline; gap:8px;">
					<input type="radio" name="selected_axeane_company" id="comp_${c.entreprise_id}" value="${c.entreprise_id}" ${is_first ? "checked" : ""}>
					<label for="comp_${c.entreprise_id}" style="font-weight:700; font-size:13px; color:#1e293b; cursor:pointer; margin:0;">
						[${c.code}] ${c.raison_sociale || c.code}
					</label>
					<span style="font-size:11px; color:#64748b;">(ID: ${c.entreprise_id}${c.mat_fiscal ? ` · MF: ${c.mat_fiscal}` : ""})</span>
				</div>
				<div class="exercices-row" id="ex_container_${c.entreprise_id}" style="margin-top:8px; margin-left:22px; display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
		`;

		let checked_one = false;
		(c.exercices || []).forEach((ex) => {
			const ex_label = ex.annee || ex.libelle;
			const is_open = !ex.closed;
			const default_checked = true;
			if (default_checked) checked_one = true;
			html += `
				<label style="display:inline-flex; align-items:center; gap:4px; font-size:11px; background:${is_open ? "#eff6ff" : "#f1f5f9"}; border:1px solid ${is_open ? "#bfdbfe" : "#cbd5e1"}; padding:3px 8px; border-radius:4px; margin:0; cursor:pointer;">
					<input type="checkbox" class="ex-check-${c.entreprise_id}" value="${ex.exercice_id}" ${default_checked ? "checked" : ""}>
					<strong>${ex_label}</strong>
					<span style="color:${is_open ? "#2563eb" : "#64748b"}; font-size:10px;">(${is_open ? "Ouvert" : "Clôturé"})</span>
				</label>
			`;
		});
		if ((c.exercices || []).length > 1) {
			html += `
				<button type="button" class="btn btn-xs btn-default btn-toggle-ex" data-eid="${c.entreprise_id}" style="font-size:10px; padding:2px 6px;">
					Tout cocher / décocher
				</button>
			`;
		}

		if (!c.exercices?.length) {
			html += `<span style="font-size:11px; color:#94a3b8;">Aucun exercice configuré</span>`;
		}

		html += `
				</div>
			</div>
		`;
	});

	html += `</div>`;
	$discovery.html(html);
	$discovery.find(".btn-toggle-ex").on("click", function () {
		const eid = $(this).data("eid");
		const boxes = $discovery.find(`.ex-check-${eid}`);
		const any_unchecked = boxes.toArray().some((b) => !b.checked);
		boxes.prop("checked", any_unchecked);
	});
}

function run_import(frm) {
	const jwt_token = (frm.doc.jwt_token || "").trim();
	const base_url = (frm.doc.base_url || "").trim();

	const import_all = Boolean(document.querySelector("#chk-import-all-companies")?.checked);
	let entreprise_id = 0;
	let selected_ex_ids = [];

	if (import_all) {
		entreprise_id = 0;
		selected_ex_ids = [];
	} else {
		const selected_company_el = document.querySelector('input[name="selected_axeane_company"]:checked');
		if (!selected_company_el) {
			frappe.msgprint({
				title: __("Sélection requise"),
				message: __("Veuillez sélectionner une entreprise à importer, ou cocher « Importer toutes les entreprises du JWT »."),
				indicator: "orange",
			});
			return;
		}

		entreprise_id = parseInt(selected_company_el.value, 10);
		const ex_boxes = document.querySelectorAll(`.ex-check-${entreprise_id}:checked`);
		selected_ex_ids = Array.from(ex_boxes).map((cb) => parseInt(cb.value, 10));

		if (!selected_ex_ids.length && frm.doc.import_transactions) {
			frappe.msgprint({
				title: __("Exercice requis"),
				message: __("Veuillez cocher au moins un exercice pour importer les transactions."),
				indicator: "orange",
			});
			return;
		}
	}

	const options = import_all
		? {
				import_master_data: 1,
				import_exercices: 1,
				import_chart_of_accounts: 1,
				create_clients_suppliers: 1,
				import_tax_models: 1,
				import_banques: 1,
				import_journal_models: 1,
				import_dm_declarations: 1,
				import_journals: 1,
				import_transactions: 1,
				import_pieces: 1,
				include_pdfs: frm.doc.include_pdfs ? 1 : 0,
				replace_existing_ledger: 1,
				dry_run: frm.doc.dry_run ? 1 : 0,
			}
		: {
				import_master_data: frm.doc.import_master_data ? 1 : 0,
				import_exercices: frm.doc.import_exercices ? 1 : 0,
				import_chart_of_accounts: frm.doc.import_chart_of_accounts ? 1 : 0,
				create_clients_suppliers: frm.doc.create_clients_suppliers ? 1 : 0,
				import_tax_models: frm.doc.import_tax_models ? 1 : 0,
				import_banques: frm.doc.import_banques ? 1 : 0,
				import_journal_models: frm.doc.import_journal_models ? 1 : 0,
				import_dm_declarations: frm.doc.import_dm_declarations ? 1 : 0,
				import_journals: frm.doc.import_journals ? 1 : 0,
				import_transactions: frm.doc.import_transactions ? 1 : 0,
				import_pieces: 1,
				include_pdfs: frm.doc.include_pdfs ? 1 : 0,
				replace_existing_ledger: frm.doc.replace_existing_ledger ? 1 : 0,
				dry_run: frm.doc.dry_run ? 1 : 0,
			};

	const $spinner = $("#bridge-spinner");
	const $btn = $("#btn-run-bridge-import");
	$spinner.show();
	$btn.prop("disabled", true);

	if (frm._ab_poll_timer) {
		clearInterval(frm._ab_poll_timer);
		frm._ab_poll_timer = null;
	}

	render_progress_box(frm, { status: "queued", pct: 2, message: __("Démarrage de la tâche d'importation...") });

	frappe.call({
		method: "erpnext.custom_modules.organization.doctype.axeane_bridge.axeane_bridge.run_bridge_import",
		args: {
			jwt_token,
			base_url,
			entreprise_id,
			exercice_ids: JSON.stringify(selected_ex_ids),
			options: JSON.stringify(options),
			all_companies: import_all ? 1 : 0,
		},
		callback(r) {
			const msg = r && r.message;
			if (!msg) {
				$spinner.hide();
				$btn.prop("disabled", false);
				return;
			}
			if (msg.queued && msg.job_id) {
				start_job_polling(frm, msg.job_id, $spinner, $btn);
			} else {
				$spinner.hide();
				$btn.prop("disabled", false);
				render_import_results(frm, msg);
			}
		},
		error() {
			$spinner.hide();
			$btn.prop("disabled", false);
			render_progress_box(frm, {
				status: "error",
				pct: 100,
				message: __("Erreur lors du lancement de l'importation (voir détails ci-dessus ou Error Log)."),
			});
		},
	});
}


function render_progress_box(frm, state) {
	const $res = $(frm.fields_dict.results_html.wrapper);
	const pct = Math.max(0, Math.min(100, parseInt(state.pct || 0, 10)));
	const is_err = state.status === "error";
	$res.html(`
		<div style="background:#ffffff; border:1px solid ${is_err ? '#fca5a5' : '#bae6fd'}; border-radius:8px; padding:16px; margin-top:12px;">
			<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
				<div style="font-weight:700; font-size:13px; color:${is_err ? '#991b1b' : '#0c4a6e'};">
					${is_err ? '<i class="fa fa-times-circle" style="margin-right:6px;"></i>Échec de l’importation' : '<i class="fa fa-spinner fa-spin" style="margin-right:6px;"></i>Importation en cours (arrière-plan)...'}
				</div>
				<span style="font-family:monospace; font-weight:700; font-size:12px; color:#0284c7;">${pct}%</span>
			</div>
			<div style="height:8px; background:#e2e8f0; border-radius:999px; overflow:hidden; margin-bottom:8px;">
				<div style="height:100%; width:${pct}%; background:${is_err ? '#ef4444' : '#2490ef'}; transition:width 0.3s ease;"></div>
			</div>
			<div style="font-size:12px; color:#475569;">${frappe.utils.escape_html(state.message || "")}</div>
			${is_err && state.error ? `<pre style="margin-top:10px; background:#fef2f2; border:1px solid #fecaca; padding:10px; border-radius:6px; font-size:11px; color:#991b1b; white-space:pre-wrap;">${frappe.utils.escape_html(state.error)}</pre>` : ""}
		</div>
	`);
}

function start_job_polling(frm, job_id, $spinner, $btn) {
	const poll = () => {
		frappe.call({
			method: "erpnext.custom_modules.organization.doctype.axeane_bridge.axeane_bridge.get_import_job_status",
			args: { job_id },
			callback(r) {
				const state = r && r.message;
				if (!state) return;
				if (state.status === "done" && state.result) {
					clearInterval(frm._ab_poll_timer);
					frm._ab_poll_timer = null;
					$spinner.hide();
					$btn.prop("disabled", false);
					render_import_results(frm, state.result);
				} else if (state.status === "error" || state.status === "unknown") {
					clearInterval(frm._ab_poll_timer);
					frm._ab_poll_timer = null;
					$spinner.hide();
					$btn.prop("disabled", false);
					render_progress_box(frm, state);
				} else {
					render_progress_box(frm, state);
				}
			},
		});
	};
	poll();
	frm._ab_poll_timer = setInterval(poll, 1500);
}

function render_import_results(frm, res) {
	const $res = $(frm.fields_dict.results_html.wrapper);
	const is_dry = Boolean(res.dry_run);
	const is_agg = Boolean(res.all_companies) || Array.isArray(res.companies);
	const totals = is_agg ? (res.totals || {}) : res;
	const company_results = is_agg ? (res.companies || []) : [];
	const has_failures = Boolean(res.companies_failed) || res.ok === false;

	let mat_vt = 0;
	let mat_ac = 0;
	let mat_bq = 0;
	let total_gl_rows = 0;

	const ledger_sources = is_agg
		? company_results.flatMap((c) => c.ledger || [])
		: (res.ledger || []);
	ledger_sources.forEach((item) => {
		total_gl_rows += item.rows_inserted || 0;
		const created = item.materialized?.created || {};
		mat_ac += created["Payable Transaction"] || 0;
		mat_vt += created["Receivable Transaction"] || 0;
		mat_bq += created["Treasury Transaction"] || 0;
	});

	const title_suffix = is_agg
		? `${res.companies_count || company_results.length} entreprise(s) · ${res.companies_ok || 0} OK · ${res.companies_failed || 0} échec(s)`
		: `Entreprise ${res.entreprise || ""}`;
	const badge_bg = has_failures ? "#fee2e2" : is_dry ? "#fef3c7" : "#dcfce7";
	const badge_color = has_failures ? "#b91c1c" : is_dry ? "#b45309" : "#15803d";
	const badge_text = has_failures ? "PARTIEL" : is_dry ? "SIMULATION" : "SUCCÈS";

	let html = `
		<div style="background:#ffffff; border:1px solid ${is_dry ? '#f59e0b' : has_failures ? '#fca5a5' : '#10b981'}; border-radius:8px; padding:16px; margin-top:12px; box-shadow:0 1px 3px rgba(0,0,0,0.06);">
			<div style="display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #f1f5f9; padding-bottom:10px; margin-bottom:12px;">
				<h4 style="margin:0; font-weight:700; color:#1e293b;">
					${is_dry ? "Rapport de Simulation (Dry Run)" : "Importation Terminée"} : ${frappe.utils.escape_html(title_suffix)}
				</h4>
				<span class="badge" style="background:${badge_bg}; color:${badge_color}; font-size:12px; padding:4px 8px;">
					${badge_text}
				</span>
			</div>

			<div style="display:grid; grid-template-columns:repeat(auto-fit, minmax(180px, 1fr)); gap:12px; margin-bottom:16px;">
				<div style="background:#f8fafc; padding:10px; border-radius:6px; border:1px solid #e2e8f0;">
					<div style="font-size:11px; color:#64748b; font-weight:600; text-transform:uppercase;">Plan Comptable</div>
					<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:2px;">${totals.accounts_inserted || 0} <span style="font-size:12px; font-weight:400; color:#64748b;">comptes</span></div>
				</div>
				<div style="background:#f8fafc; padding:10px; border-radius:6px; border:1px solid #e2e8f0;">
					<div style="font-size:11px; color:#64748b; font-weight:600; text-transform:uppercase;">Clients (411xxx)</div>
					<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:2px;">${totals.clients_created || 0} <span style="font-size:12px; font-weight:400; color:#64748b;">créés</span></div>
				</div>
				<div style="background:#f8fafc; padding:10px; border-radius:6px; border:1px solid #e2e8f0;">
					<div style="font-size:11px; color:#64748b; font-weight:600; text-transform:uppercase;">Fournisseurs (401xxx)</div>
					<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:2px;">${totals.fournisseurs_created || 0} <span style="font-size:12px; font-weight:400; color:#64748b;">créés</span></div>
				</div>
				<div style="background:#f8fafc; padding:10px; border-radius:6px; border:1px solid #e2e8f0;">
					<div style="font-size:11px; color:#64748b; font-weight:600; text-transform:uppercase;">Modèles de Taxe</div>
					<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:2px;">
						<a href="/app/modele-taxe-view" target="_blank" style="color:inherit; text-decoration:none;">
							${totals.tax_models_created || 0} <span style="font-size:12px; font-weight:400; color:#64748b;">créés · ${totals.tax_models_updated || 0} màj</span>
						</a>
					</div>
				</div>
				<div style="background:#f8fafc; padding:10px; border-radius:6px; border:1px solid #e2e8f0;">
					<div style="font-size:11px; color:#64748b; font-weight:600; text-transform:uppercase;">Banques &amp; Modèles</div>
					<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:2px;">
						<a href="/app/banque-view" target="_blank" style="color:inherit; text-decoration:none;">${totals.banques_created || 0} BQ</a>
						<span style="font-size:12px; font-weight:400; color:#64748b;"> · ${totals.journal_models_created || 0} Mod</span>
					</div>
				</div>
				<div style="background:#f8fafc; padding:10px; border-radius:6px; border:1px solid #e2e8f0;">
					<div style="font-size:11px; color:#64748b; font-weight:600; text-transform:uppercase;">Journaux &amp; Exercices</div>
					<div style="font-size:18px; font-weight:700; color:#0f172a; margin-top:2px;">${totals.journals_created || 0} Jrn · ${totals.exercices || 0} Ex</div>
				</div>
			</div>
			<div style="font-size:11px; color:#64748b; margin:-8px 0 12px 0;">
				API Axeane lues : <code>taux_taxe</code> (${totals.tax_rates_api_count || 0}) · <code>tier_novia</code> (${totals.tiers_novia_count || 0}) · <code>listTierComptable</code> (${totals.tiers_comptable_count || 0}) · DM calculées (${totals.dm_calculs_count || 0} → ${totals.dm_declarations_created || 0} importées) · Brouillons (${totals.drafts_count || 0})
			</div>

			<div style="background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:12px;">
				<div style="font-weight:700; font-size:13px; color:#1e293b; margin-bottom:8px;">
					Transactions Affectées dans les Modules (${total_gl_rows} lignes GL) :
				</div>
				<div style="display:flex; flex-wrap:wrap; gap:16px;">
					<a href="/app/payable" target="_blank" style="text-decoration:none;">
						<span style="display:inline-flex; align-items:center; gap:6px; background:#fff; border:1px solid #cbd5e1; padding:6px 12px; border-radius:4px; font-size:12px; color:#1e293b; font-weight:600;">
							<span style="color:#2563eb;">●</span> Payable Transactions : <strong>${mat_ac}</strong> <i class="fa fa-external-link" style="font-size:10px; color:#94a3b8;"></i>
						</span>
					</a>
					<a href="/app/receivable" target="_blank" style="text-decoration:none;">
						<span style="display:inline-flex; align-items:center; gap:6px; background:#fff; border:1px solid #cbd5e1; padding:6px 12px; border-radius:4px; font-size:12px; color:#1e293b; font-weight:600;">
							<span style="color:#16a34a;">●</span> Receivable Transactions : <strong>${mat_vt}</strong> <i class="fa fa-external-link" style="font-size:10px; color:#94a3b8;"></i>
						</span>
					</a>
					<a href="/app/treasury-transaction" target="_blank" style="text-decoration:none;">
						<span style="display:inline-flex; align-items:center; gap:6px; background:#fff; border:1px solid #cbd5e1; padding:6px 12px; border-radius:4px; font-size:12px; color:#1e293b; font-weight:600;">
							<span style="color:#d97706;">●</span> Treasury Transactions : <strong>${mat_bq}</strong> <i class="fa fa-external-link" style="font-size:10px; color:#94a3b8;"></i>
						</span>
					</a>
				</div>
			</div>
	`;

	if (is_agg) {
		const rows = company_results
			.map((c) => {
				const ppc = c.pieces_created || 0;
				const glc = (c.ledger || []).reduce((acc, it) => acc + (it.rows_inserted || 0), 0);
				return `<tr>
					<td style="padding:4px 8px; border-top:1px solid #e2e8f0;">${frappe.utils.escape_html(String(c.entreprise_id || ""))}</td>
					<td style="padding:4px 8px; border-top:1px solid #e2e8f0;">${c.ok ? "OK" : frappe.utils.escape_html(c.error || "Échec")}</td>
					<td style="padding:4px 8px; border-top:1px solid #e2e8f0;">${c.accounts_inserted || 0}</td>
					<td style="padding:4px 8px; border-top:1px solid #e2e8f0;">${c.pieces_created || 0}</td>
					<td style="padding:4px 8px; border-top:1px solid #e2e8f0;">${glc}</td>
				</tr>`;
			})
			.join("");
		html += `
			<div style="margin-top:12px; background:#f8fafc; border:1px solid #e2e8f0; border-radius:6px; padding:12px;">
				<div style="font-weight:700; font-size:13px; color:#1e293b; margin-bottom:6px;">Détail par entreprise</div>
				<table style="width:100%; border-collapse:collapse; font-size:11px; color:#334155;">
					<thead>
						<tr style="text-align:left; color:#64748b;">
							<th style="padding:4px 8px;">Entreprise ID</th>
							<th style="padding:4px 8px;">Statut</th>
							<th style="padding:4px 8px;">Comptes</th>
							<th style="padding:4px 8px;">Pièces</th>
							<th style="padding:4px 8px;">Lignes GL</th>
						</tr>
					</thead>
					<tbody>${rows}</tbody>
				</table>
			</div>
		`;
	}

	if (res.warnings?.length) {
		html += `
			<div style="margin-top:12px; padding:10px 12px; background:#fffbeb; border:1px solid #fef3c7; border-radius:6px; font-size:11px; color:#92400e;">
				<strong>Avertissements :</strong>
				<ul style="margin:4px 0 0 16px; padding:0;">
					${res.warnings.map((w) => `<li>${frappe.utils.escape_html(String(w))}</li>`).join("")}
				</ul>
			</div>
		`;
	}

	html += `</div>`;
	$res.html(html);
}

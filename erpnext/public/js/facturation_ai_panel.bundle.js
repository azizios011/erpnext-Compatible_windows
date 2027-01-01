// Unified floating AI & OCR Helper panel for the Facturation workspace.
// Supports three modes via one reusable shell:
//   - "extract":  Facturation list/form views (OCR Helper + Flow AI Helper)
//   - "ocr_only": Envoi Multiple staging queue (OCR Helper only)
//   - "generate": Print Format forms (Flow AI template generator)
(function () {
	"use strict";

	window.erpnext = window.erpnext || {};
	erpnext.facturation = erpnext.facturation || {};

	const API_BASE = "erpnext.custom_modules.facturation.ai_ocr_helper.";
	const PANEL_ID = "axeane-ai-ocr-panel";
	const STYLE_ID = "axeane-ai-ocr-panel-style";

	function esc(v) {
		return String(v ?? "").replace(/[&<>"']/g, (c) => ({
			"&": "&amp;",
			"<": "&lt;",
			">": "&gt;",
			'"': "&quot;",
			"'": "&#39;",
		}[c]));
	}

	function injectStyles() {
		if (document.getElementById(STYLE_ID)) return;
		const style = document.createElement("style");
		style.id = STYLE_ID;
		style.textContent = `
#${PANEL_ID} {
	position: fixed;
	right: 20px;
	bottom: 20px;
	width: 520px;
	max-width: calc(100vw - 24px);
	max-height: calc(100vh - 80px);
	display: flex;
	flex-direction: column;
	z-index: 1045;
	background: var(--card-bg, #1f1f1f);
	color: var(--text-color, #f3f4f6);
	border: 1px solid var(--border-color, #333);
	border-radius: 12px;
	box-shadow: 0 18px 50px rgba(0, 0, 0, 0.38);
	font-size: 12.5px;
	overflow: hidden;
}
#${PANEL_ID}.ao-minimized {
	width: auto;
	max-height: none;
}
#${PANEL_ID}.ao-minimized .ao-body,
#${PANEL_ID}.ao-minimized .ao-tabs {
	display: none;
}
#${PANEL_ID} .ao-header {
	display: flex;
	align-items: center;
	justify-content: space-between;
	gap: 8px;
	padding: 10px 14px;
	background: var(--subtle-fg, rgba(255,255,255,0.03));
	border-bottom: 1px solid var(--border-color, #2d2d2d);
	cursor: move;
	user-select: none;
}
#${PANEL_ID} .ao-title {
	font-weight: 600;
	font-size: 13px;
	display: flex;
	align-items: center;
	gap: 8px;
}
#${PANEL_ID} .ao-badge {
	display: inline-flex;
	align-items: center;
	padding: 2px 7px;
	border-radius: 999px;
	font-size: 10.5px;
	font-weight: 600;
	background: var(--control-bg, #2a2a2a);
	color: var(--text-muted, #9ca3af);
}
#${PANEL_ID} .ao-badge.ok { background: rgba(34, 197, 94, 0.16); color: #22c55e; }
#${PANEL_ID} .ao-badge.warn { background: rgba(245, 158, 11, 0.16); color: #f59e0b; }
#${PANEL_ID} .ao-badge.err { background: rgba(239, 68, 68, 0.16); color: #ef4444; }
#${PANEL_ID} .ao-badge.info { background: rgba(59, 130, 246, 0.16); color: #60a5fa; }
#${PANEL_ID} .ao-hbtns { display: flex; gap: 4px; }
#${PANEL_ID} .ao-icon-btn {
	border: 1px solid transparent;
	background: transparent;
	color: var(--text-muted, #9ca3af);
	border-radius: 6px;
	width: 26px;
	height: 26px;
	display: inline-flex;
	align-items: center;
	justify-content: center;
	cursor: pointer;
}
#${PANEL_ID} .ao-icon-btn:hover { background: var(--control-bg, rgba(255,255,255,0.08)); color: var(--text-color, #fff); }
#${PANEL_ID} .ao-tabs {
	display: flex;
	gap: 4px;
	padding: 8px 12px 0;
	border-bottom: 1px solid var(--border-color, #2d2d2d);
}
#${PANEL_ID} .ao-tab {
	padding: 6px 12px;
	border: 0;
	border-bottom: 2px solid transparent;
	background: transparent;
	color: var(--text-muted, #9ca3af);
	font-weight: 500;
	font-size: 12px;
	cursor: pointer;
}
#${PANEL_ID} .ao-tab.active {
	color: var(--text-color, #fff);
	border-bottom-color: var(--primary, #3b82f6);
}
#${PANEL_ID} .ao-body {
	padding: 12px 14px;
	overflow-y: auto;
	display: flex;
	flex-direction: column;
	gap: 10px;
}
#${PANEL_ID} .ao-kpis {
	display: grid;
	grid-template-columns: repeat(4, minmax(0, 1fr));
	gap: 6px;
}
#${PANEL_ID} .ao-kpi {
	padding: 7px 9px;
	border: 1px solid var(--border-color, #2e2e2e);
	border-radius: 8px;
	background: var(--subtle-fg, rgba(255,255,255,0.02));
}
#${PANEL_ID} .ao-kpi-l { font-size: 10.5px; color: var(--text-muted, #9ca3af); }
#${PANEL_ID} .ao-kpi-v { font-size: 16px; font-weight: 700; margin-top: 2px; }
#${PANEL_ID} .ao-list {
	display: flex;
	flex-direction: column;
	gap: 6px;
	max-height: 290px;
	overflow-y: auto;
}
#${PANEL_ID} .ao-row {
	border: 1px solid var(--border-color, #2e2e2e);
	border-radius: 8px;
	padding: 8px 10px;
	display: flex;
	flex-direction: column;
	gap: 4px;
	background: var(--bg-color, rgba(0,0,0,0.08));
}
#${PANEL_ID} .ao-row.mismatch { border-color: rgba(239, 68, 68, 0.55); }
#${PANEL_ID} .ao-row-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
#${PANEL_ID} .ao-row-name { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 280px; }
#${PANEL_ID} .ao-row-meta { font-size: 11px; color: var(--text-muted, #9ca3af); display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
#${PANEL_ID} .ao-field { display: flex; flex-direction: column; gap: 4px; }
#${PANEL_ID} .ao-field label { font-size: 11px; font-weight: 600; color: var(--text-muted, #9ca3af); }
#${PANEL_ID} .ao-grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
#${PANEL_ID} .ao-select, #${PANEL_ID} .ao-textarea, #${PANEL_ID} .ao-input {
	width: 100%;
	padding: 6px 8px;
	border-radius: 7px;
	border: 1px solid var(--border-color, #3a3a3a);
	background: var(--control-bg, var(--bg-color, #161616));
	color: var(--text-color, #f3f4f6);
	font-size: 12px;
}
#${PANEL_ID} .ao-textarea { min-height: 76px; resize: vertical; }
#${PANEL_ID} .ao-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }
#${PANEL_ID} .ao-chips { display: flex; flex-wrap: wrap; gap: 5px; }
#${PANEL_ID} .ao-chip {
	padding: 3px 8px;
	border-radius: 999px;
	border: 1px solid var(--border-color, #3a3a3a);
	background: transparent;
	color: var(--text-muted, #a3a3a3);
	font-size: 11px;
	cursor: pointer;
}
#${PANEL_ID} .ao-chip:hover { color: var(--text-color, #fff); border-color: var(--text-muted, #666); }
#${PANEL_ID} .ao-status-box {
	padding: 9px 11px;
	border-radius: 8px;
	border: 1px solid var(--border-color, #333);
	background: var(--subtle-fg, rgba(255,255,255,0.03));
	font-size: 12px;
}
#${PANEL_ID} .ao-empty { text-align: center; padding: 20px 10px; color: var(--text-muted, #9ca3af); }
`;
		document.head.appendChild(style);
	}

	function statusBadge(status) {
		if (status === "match") return `<span class="ao-badge ok">${__("OK")}</span>`;
		if (status === "mismatch") return `<span class="ao-badge err">${__("Mauvais type")}</span>`;
		if (status === "needs_vlm") return `<span class="ao-badge info">${__("Scan / VLM")}</span>`;
		if (status === "low_confidence") return `<span class="ao-badge warn">${__("Incertain")}</span>`;
		return `<span class="ao-badge">${esc(status || __("Sans fichier"))}</span>`;
	}

	function makeDraggable(panel, handle) {
		let startX = 0, startY = 0, origRight = 20, origBottom = 20, dragging = false;
		handle.addEventListener("mousedown", (e) => {
			if (e.target.closest("button")) return;
			dragging = true;
			startX = e.clientX;
			startY = e.clientY;
			const rect = panel.getBoundingClientRect();
			origRight = window.innerWidth - rect.right;
			origBottom = window.innerHeight - rect.bottom;
			e.preventDefault();
		});
		window.addEventListener("mousemove", (e) => {
			if (!dragging) return;
			panel.style.right = Math.max(8, origRight - (e.clientX - startX)) + "px";
			panel.style.bottom = Math.max(8, origBottom - (e.clientY - startY)) + "px";
		});
		window.addEventListener("mouseup", () => { dragging = false; });
	}

	let pollTimer = null;
	function stopPolling() {
		if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
	}

	erpnext.facturation.open_ai_ocr_panel = function (opts) {
		opts = opts || {};
		const mode = opts.mode || "extract"; // "extract" | "ocr_only" | "generate"
		const doctype = opts.doctype || "";
		const names = Array.isArray(opts.names) ? opts.names : [];
		injectStyles();
		stopPolling();

		const existing = document.getElementById(PANEL_ID);
		if (existing) existing.remove();

		const state = {
			tab: mode === "generate" ? "ai" : "ocr",
			options: { providers: [], models: [], agents: [], default_model: "", facturation_doctypes: [] },
			ocrResults: [],
			ocrSummary: null,
			runInfo: null,
			selectedProvider: "",
			selectedAgent: "",
			selectedModel: "",
		};

		const panel = document.createElement("div");
		panel.id = PANEL_ID;

		const titleLabel =
			mode === "ocr_only"
				? __("OCR Helper · {0}", [doctype || "Envoi Multiple"])
				: mode === "generate"
				? __("AI Print Format Generator")
				: __("AI & OCR Helper · {0}", [doctype]);

		panel.innerHTML = `
			<div class="ao-header">
				<div class="ao-title">
					<span>${esc(titleLabel)}</span>
					${names.length && mode === "extract" ? `<span class="ao-badge info">${names.length}</span>` : ""}
				</div>
				<div class="ao-hbtns">
					<button type="button" class="ao-icon-btn" data-act="min" title="${__("Réduire")}">–</button>
					<button type="button" class="ao-icon-btn" data-act="close" title="${__("Fermer")}">✕</button>
				</div>
			</div>
			${mode === "extract" ? `
				<div class="ao-tabs">
					<button type="button" class="ao-tab active" data-tab="ocr">${__("OCR & Vérification")}</button>
					<button type="button" class="ao-tab" data-tab="ai">${__("AI Helper (Flow)")}</button>
				</div>
			` : ""}
			<div class="ao-body"></div>
		`;
		document.body.appendChild(panel);
		makeDraggable(panel, panel.querySelector(".ao-header"));

		const body = panel.querySelector(".ao-body");

		panel.querySelector('[data-act="min"]').onclick = () => panel.classList.toggle("ao-minimized");
		panel.querySelector('[data-act="close"]').onclick = () => { stopPolling(); panel.remove(); };
		panel.querySelectorAll(".ao-tab").forEach((btn) => {
			btn.onclick = () => {
				state.tab = btn.dataset.tab;
				panel.querySelectorAll(".ao-tab").forEach((b) => b.classList.toggle("active", b === btn));
				renderBody();
			};
		});

		async function loadFlowOptions() {
			if (mode === "ocr_only") return;
			try {
				const res = await frappe.xcall(API_BASE + "get_flow_helper_options");
				state.options = res || state.options;
				const defaultAgent =
					mode === "generate"
						? "erpnext/facturation-print-formats"
						: "erpnext/facturation-vlm";
				const hasDefaultAgent = (state.options.agents || []).some((a) => a.name === defaultAgent);
				state.selectedAgent = hasDefaultAgent
					? defaultAgent
					: (state.options.agents?.[0]?.name || "");
				state.selectedModel = state.options.default_model || state.options.models?.[0]?.name || "";
				state.selectedProvider = "";
			} catch (e) {
				console.warn("flow options load failed", e);
			}
		}

		async function runOcrScan() {
			body.innerHTML = `<div class="ao-empty">${__("Analyse OCR / structure en cours…")}</div>`;
			try {
				let res;
				if (mode === "ocr_only" && typeof opts.getFiles === "function") {
					const files = await opts.getFiles();
					if (!files || !files.length) {
						body.innerHTML = `<div class="ao-empty">${__("Aucun fichier à analyser.")}</div>`;
						return;
					}
					res = await frappe.xcall(API_BASE + "classify_uploaded_files", {
						files: JSON.stringify(files),
						expected_doctype: doctype,
					});
					if (res.facturation_doctypes) state.options.facturation_doctypes = res.facturation_doctypes;
				} else {
					res = await frappe.xcall(API_BASE + "classify_facturation_records", {
						doctype,
						names: JSON.stringify(names),
					});
				}
				state.ocrResults = res?.results || [];
				state.ocrSummary = res?.summary || null;
				renderBody();
			} catch (e) {
				body.innerHTML = `<div class="ao-status-box" style="border-color:rgba(239,68,68,.5);color:#ef4444">${esc(e?.message || e)}</div>`;
			}
		}

		function renderOcrTab() {
			const s = state.ocrSummary || { total: 0, match: 0, mismatch: 0, needs_vlm: 0 };
			const rowsHtml = state.ocrResults.length
				? state.ocrResults.map((r, idx) => {
					const dtOptions = (state.options.facturation_doctypes || []).map(
						(d) => `<option value="${esc(d)}" ${(r.assigned_doctype || r.detected_doctype || r.expected_doctype) === d ? "selected" : ""}>${esc(d)}</option>`
					).join("");
					return `
						<div class="ao-row ${r.status === "mismatch" ? "mismatch" : ""}">
							<div class="ao-row-top">
								<div class="ao-row-name" title="${esc(r.file_name || r.name)}">${esc(r.mvt || r.file_name || r.name)}</div>
								<div>${statusBadge(r.status)} ${r.confidence ? `<span class="ao-badge">${r.confidence}%</span>` : ""}</div>
							</div>
							<div class="ao-row-meta">
								<span>${esc(r.message)}</span>
								${r.pages ? `<span>· ${r.pages}p</span>` : ""}
								${r.ocr_status ? `<span>· OCR: ${esc(r.ocr_status)}</span>` : ""}
							</div>
							${r.matched_clues && r.matched_clues.length ? `<div class="ao-row-meta"><span>${__("Indices")}: ${esc(r.matched_clues.join(", "))}</span></div>` : ""}
							${mode === "ocr_only" && r.status !== "no_file" ? `
								<div style="display:flex;align-items:center;gap:6px;margin-top:4px;">
									<span style="font-size:11px;color:var(--text-muted)">${__("Cible")}:</span>
									<select class="ao-select" data-assign="${idx}" style="max-width:210px;padding:3px 6px;">${dtOptions}</select>
								</div>
							` : ""}
							${mode === "extract" && r.status === "mismatch" && r.detected_doctype && r.name ? `
								<div style="display:flex;justify-content:flex-end;margin-top:3px;">
									<button type="button" class="btn btn-xs btn-default" data-move="${idx}">
										${__("Déplacer vers {0}", [r.detected_doctype])}
									</button>
								</div>
							` : ""}
						</div>
					`;
				}).join("")
				: `<div class="ao-empty">${__("Cliquez sur « Analyser » pour vérifier le type de chaque document.")}</div>`;

			const hasMismatch = (s.mismatch || 0) > 0;
			body.innerHTML = `
				<div class="ao-kpis">
					<div class="ao-kpi"><div class="ao-kpi-l">${__("Total")}</div><div class="ao-kpi-v">${s.total}</div></div>
					<div class="ao-kpi"><div class="ao-kpi-l">${__("Conformes")}</div><div class="ao-kpi-v" style="color:#22c55e">${s.match}</div></div>
					<div class="ao-kpi"><div class="ao-kpi-l">${__("Mauvais type")}</div><div class="ao-kpi-v" style="color:#ef4444">${s.mismatch}</div></div>
					<div class="ao-kpi"><div class="ao-kpi-l">${__("Scan / VLM")}</div><div class="ao-kpi-v" style="color:#60a5fa">${s.needs_vlm}</div></div>
				</div>
				<div class="ao-list">${rowsHtml}</div>
				<div class="ao-actions">
					<button type="button" class="btn btn-xs btn-default" data-act="rescan">${__("Ré-analyser")}</button>
					${mode === "ocr_only" && state.ocrResults.length && typeof opts.onApplyAssignments === "function" ? `
						<button type="button" class="btn btn-xs btn-primary" data-act="apply-ocr">
							${hasMismatch ? __("Corriger les types (sans envoyer)") : __("Confirmer les types")}
						</button>
					` : ""}
					${mode === "extract" ? `
						<button type="button" class="btn btn-xs btn-primary" data-act="goto-ai">${__("Passer à l'AI Helper →")}</button>
					` : ""}
				</div>
			`;

			body.querySelector('[data-act="rescan"]').onclick = runOcrScan;
			const gotoAi = body.querySelector('[data-act="goto-ai"]');
			if (gotoAi) {
				gotoAi.onclick = () => {
					state.tab = "ai";
					panel.querySelectorAll(".ao-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === "ai"));
					renderBody();
				};
			}
			body.querySelectorAll("[data-assign]").forEach((sel) => {
				sel.onchange = () => {
					const r = state.ocrResults[Number(sel.dataset.assign)];
					if (r) r.assigned_doctype = sel.value;
				};
			});
			const applyBtn = body.querySelector('[data-act="apply-ocr"]');
			if (applyBtn) {
				applyBtn.onclick = () => {
					const map = state.ocrResults.map((r) => ({
						uid: r.uid,
						file_url: r.file_url,
						file_name: r.file_name,
						detected_doctype: r.detected_doctype,
						target_doctype: r.assigned_doctype || r.detected_doctype || r.expected_doctype,
						status: r.status,
					}));
					opts.onApplyAssignments(map);
					stopPolling();
					panel.remove();
				};
			}
			body.querySelectorAll("[data-move]").forEach((btn) => {
				btn.onclick = async () => {
					const r = state.ocrResults[Number(btn.dataset.move)];
					if (!r) return;
					if (!confirm(__("Déplacer {0} vers {1} ?", [r.mvt || r.name, r.detected_doctype]))) return;
					btn.disabled = true;
					try {
						const out = await frappe.xcall(API_BASE + "move_facturation_document", {
							source_doctype: doctype,
							name: r.name,
							target_doctype: r.detected_doctype,
						});
						frappe.show_alert({ message: __("Déplacé vers {0} ({1})", [out.target_doctype, out.mvt || out.name]), indicator: "green" });
						r.status = "match";
						r.message = __("Déplacé vers {0}.", [out.target_doctype]);
						if (opts.onMoved) opts.onMoved(out);
						renderBody();
					} catch (e) {
						btn.disabled = false;
						frappe.msgprint(e?.message || String(e));
					}
				};
			});
		}

		function renderAiTab() {
			const filteredModels = (state.options.models || []).filter(
				(m) => !state.selectedProvider || m.provider === state.selectedProvider
			);
			const provOpts = `<option value="">${__("Tous les fournisseurs")}</option>` +
				(state.options.providers || []).map((p) => `<option value="${esc(p.name)}" ${state.selectedProvider === p.name ? "selected" : ""}>${esc(p.name)}</option>`).join("");
			const agentOpts = (state.options.agents || []).map(
				(a) => `<option value="${esc(a.name)}" ${state.selectedAgent === a.name ? "selected" : ""}>${esc(a.title || a.name)}</option>`
			).join("");
			const modelOpts = filteredModels.length
				? filteredModels.map((m) => `<option value="${esc(m.name)}" ${state.selectedModel === m.name ? "selected" : ""}>${esc(m.title)}${m.is_free ? " [FREE]" : ""}</option>`).join("")
				: `<option value="">${__("Aucun modèle activé dans Flow")}</option>`;

			const presets = mode === "generate"
				? [
					"Génère un modèle A4 professionnel conforme aux normes tunisiennes (HT, Fodec, TVA, Timbre, TTC).",
					"Corrige les erreurs de validation du template actuel.",
					"Améliore la mise en page impression (marges A4, en-tête société, tableau net).",
				]
				: [
					"Extrait uniquement les totaux HT, TVA, Timbre et TTC.",
					"Signale toute incohérence de calcul ou matricule fiscal manquant.",
				];

			const runHtml = state.runInfo ? `
				<div class="ao-status-box">
					<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:4px;">
						<span><b>${esc(state.runInfo.status || "Starting")}</b> · ${esc(state.runInfo.run_name || "")}</span>
						${state.runInfo.flow_url ? `<a href="${esc(state.runInfo.flow_url)}" target="_blank" rel="noopener">${__("Ouvrir dans Flow ↗")}</a>` : ""}
					</div>
					${state.runInfo.error ? `<div style="color:#ef4444">${esc(state.runInfo.error)}</div>` : ""}
					${state.runInfo.output ? `<div style="white-space:pre-wrap;max-height:130px;overflow-y:auto;font-size:11.5px;margin-top:4px;">${esc(state.runInfo.output)}</div>` : ""}
				</div>
			` : "";

			const ctxLine = mode === "generate" && opts.templateContext
				? `<div class="ao-row-meta"><span class="ao-badge info">${esc(opts.templateContext.category || doctype)}</span><span class="ao-badge">${esc(opts.templateContext.editor_mode || "HTML/CSS")}</span></div>`
				: `<div class="ao-row-meta"><span class="ao-badge info">${names.length} ${__("document(s) sélectionné(s)")}</span></div>`;

			body.innerHTML = `
				${ctxLine}
				<div class="ao-grid2">
					<div class="ao-field">
						<label>${__("Provider (Flow)")}</label>
						<select class="ao-select" id="ao-provider">${provOpts}</select>
					</div>
					<div class="ao-field">
						<label>${__("Agent (Flow)")}</label>
						<select class="ao-select" id="ao-agent">${agentOpts}</select>
					</div>
				</div>
				<div class="ao-field">
					<label>${__("Modèle LLM / VLM")}</label>
					<select class="ao-select" id="ao-model">${modelOpts}</select>
				</div>
				<div class="ao-field">
					<label>${mode === "generate" ? __("Instruction de génération") : __("Instructions supplémentaires (optionnel)")}</label>
					<textarea class="ao-textarea" id="ao-prompt" placeholder="${mode === "generate" ? __("Décrivez le modèle HTML/CSS ou Python souhaité…") : __("Ex: Prioriser les montants en TND avec 3 décimales…")}"></textarea>
				</div>
				<div class="ao-chips">
					${presets.map((p) => `<button type="button" class="ao-chip" data-preset="${esc(p)}">${esc(p.slice(0, 42))}${p.length > 42 ? "…" : ""}</button>`).join("")}
				</div>
				${runHtml}
				<div class="ao-actions">
					<a class="btn btn-xs btn-default" href="/flow/dashboard/models" target="_blank" rel="noopener">${__("Gérer les modèles Flow")}</a>
					<button type="button" class="btn btn-xs btn-primary" id="ao-run">
						${mode === "generate" ? __("Générer avec Flow AI") : __("Lancer l'extraction AI")}
					</button>
				</div>
			`;

			body.querySelector("#ao-provider").onchange = (e) => {
				state.selectedProvider = e.target.value;
				const next = (state.options.models || []).find((m) => !state.selectedProvider || m.provider === state.selectedProvider);
				state.selectedModel = next ? next.name : "";
				renderAiTab();
			};
			body.querySelector("#ao-agent").onchange = (e) => { state.selectedAgent = e.target.value; };
			body.querySelector("#ao-model").onchange = (e) => { state.selectedModel = e.target.value; };
			body.querySelectorAll("[data-preset]").forEach((c) => {
				c.onclick = () => { body.querySelector("#ao-prompt").value = c.dataset.preset; };
			});
			body.querySelector("#ao-run").onclick = async () => {
				const btn = body.querySelector("#ao-run");
				btn.disabled = true;
				try {
					const res = await frappe.xcall(API_BASE + "run_ai_helper", {
						mode,
						doctype,
						agent: state.selectedAgent,
						model: state.selectedModel,
						names: JSON.stringify(names),
						prompt: body.querySelector("#ao-prompt").value || "",
						template_context: JSON.stringify(opts.templateContext || {}),
					});
					if (!res.ok) {
						state.runInfo = { status: "Error", error: res.error, flow_url: res.flow_url };
						renderAiTab();
						return;
					}
					state.runInfo = res;
					renderAiTab();
					startPolling(res.run_name);
				} catch (e) {
					state.runInfo = { status: "Error", error: e?.message || String(e) };
					renderAiTab();
				}
			};
		}

		function startPolling(runName) {
			stopPolling();
			if (!runName) return;
			pollTimer = setInterval(async () => {
				try {
					const st = await frappe.xcall(API_BASE + "get_helper_run_status", { run_name: runName });
					state.runInfo = { ...(state.runInfo || {}), ...st };
					if (state.tab === "ai") renderAiTab();
					if (["Completed", "Failed", "Denied"].includes(st.status)) stopPolling();
				} catch {
					stopPolling();
				}
			}, 2500);
		}

		function renderBody() {
			if (state.tab === "ocr") renderOcrTab();
			else renderAiTab();
		}

		(async () => {
			if (mode !== "ocr_only") await loadFlowOptions();
			if (mode === "extract" || mode === "ocr_only") {
				await runOcrScan();
			} else {
				renderBody();
			}
		})();
	};
})();

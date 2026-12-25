// Axeane accounting context (dock selector) + explicit-context UX + search scope.
//
// 1. A dock utility button ("Contexte comptable") between the Search and
//    Notifications utilities, opening a frappe.ui.Dropdown with two nested
//    side lists (Entreprise / Exercice) backed by frappe.boot.axeane_context.
//    The context is EXPLICIT: nothing is auto-picked — an incomplete context
//    shows the button with an attention dot and a "choisissez…" tooltip, and
//    picking an Entreprise asks for the Exercice next.
// 2. While the context is incomplete, the gated routes (the scoped doctypes'
//    lists, the Ledger Data / Balance reports, the lettrage / entries /
//    envoi-multiple pages) carry a warning banner with a Choisir button that
//    opens the dock selector.
// 3. When frappe.boot.axeane_search_scope exists (everyone but
//    Administrator), the awesome-bar sources are filtered to the custom
//    modules' items. Display filter only — not a permission change: direct
//    URLs and the sidebar keep working.
(function () {
	"use strict";

	const CONTEXT_METHOD = "erpnext.custom_modules.organization.context";

	// ── shared state ─────────────────────────────────────────────────────────

	window.axeane = window.axeane || {};

	function context() {
		return frappe.boot.axeane_context || null;
	}

	function apply_context(ctx) {
		frappe.boot.axeane_context = ctx;
		if (ctx.has_context) pending_exercice = false;
		refresh_tooltip();
		refresh_banner();
		$(document).trigger("axeane-context-changed", ctx);
		// open lists pick up route options on re-render; the router's own
		// render() re-runs the current route in this frappe version
		if (frappe.router && typeof frappe.router.render === "function") {
			try {
				frappe.router.render();
			} catch (error) {
				console.warn("axeane-context: route re-render failed", error);
			}
		}
	}

	window.axeane.context = {
		get() {
			return context();
		},
		/** The small form headline ("MEDDEB · EX 2026"): which Entreprise
		 * and Exercice the user is writing into. Empty without a context. */
		headline() {
			const ctx = context() || {};
			return [ctx.entreprise_label, ctx.exercice_label].filter(Boolean).join(" · ");
		},
		set(entreprise, exercice) {
			return new Promise((resolve) => {
				frappe.call({
					method: CONTEXT_METHOD + ".set_context",
					args: { entreprise: entreprise || "", exercice: exercice || "" },
					callback(r) {
						const ctx = r.message;
						if (ctx) apply_context(ctx);
						resolve(ctx);
					},
				});
			});
		},
		/** Open the dock selector (the banner's Choisir button and any other
		 * caller that wants the user to pick a context now). */
		open_selector() {
			open_selector();
		},
	};

	// ── dock utility ─────────────────────────────────────────────────────────

	let context_tooltip = null;
	let dropdown = null;
	// set when an Entreprise pick left the context incomplete: the Exercice
	// row carries the "choose it now" state until both are set
	let pending_exercice = false;

	function tooltip_text() {
		const ctx = context() || {};
		const missing = [];
		if (!ctx.entreprise) missing.push(__("l'entreprise"));
		if (!ctx.exercice) missing.push(__("l'exercice"));
		if (missing.length) {
			return __("Contexte incomplet — choisissez {0}", [missing.join(" " + __("et") + " ")]);
		}
		const parts = [];
		if (ctx.entreprise_label) parts.push(ctx.entreprise_label);
		if (ctx.exercice_label) parts.push(ctx.exercice_label);
		return parts.length ? parts.join(" · ") : __("Contexte comptable");
	}

	function refresh_tooltip() {
		const $btn = $("#axeane-context-utility");
		if (!$btn.length) return;
		const ctx = context() || {};
		$btn.toggleClass("axeane-context-incomplete", !ctx.has_context);
		attach_tooltip($btn);
	}

	function inject_attention_css() {
		// the incomplete-context dot on the dock button (frappe's dock has no
		// attention state of its own)
		if (frappe.__axeane_context_css) return;
		frappe.__axeane_context_css = true;
		$(`<style>
			.axeane-context-utility { position: relative; }
			.axeane-context-utility.axeane-context-incomplete::after {
				content: "";
				position: absolute;
				top: 3px;
				right: 3px;
				width: 9px;
				height: 9px;
				border-radius: 50%;
				background: var(--bg-orange, #ffd8a8);
				border: 1px solid var(--text-color);
			}
		</style>`).appendTo("head");
	}

	function attach_tooltip($btn) {
		if (context_tooltip && context_tooltip.destroy) {
			context_tooltip.destroy();
		}
		context_tooltip = new frappe.ui.Tooltip($btn[0], {
			text: tooltip_text(),
			side: "right",
			delay: 0,
			offset: 10,
			class: "es-tooltip--plain",
		});
		return context_tooltip;
	}

	function make_utility_button(dock) {
		const $btn = $(
			`<button class="dock-item axeane-context-utility" aria-label="${__(
				"Contexte comptable"
			)}">
			<span class="dock-item-icon">${frappe.utils.icon("building", "sm")}</span>
		</button>`
		);
		dock.name_tile($btn, tooltip_text(), dock.utility_tooltips);
		// keep the tooltip text in sync with the context
		const original_tooltip = dock.utility_tooltips[dock.utility_tooltips.length - 1];
		if (original_tooltip) {
			context_tooltip = original_tooltip;
		}
		attach_tooltip($btn);
		return $btn;
	}

	function insert_utility(dock) {
		if (frappe.session.user === "Guest") return;
		const $utilities = dock.$dock && dock.$dock.find(".dock-utilities");
		if (!$utilities || !$utilities.length) return;
		if ($utilities.find(".axeane-context-utility").length) return; // already there

		const $button = make_utility_button(dock);
		const $search = $utilities.find(".navbar-modal-search-mobile");
		const $bell = $utilities.find(".sidebar-notification");
		if ($bell.length) {
			$bell.before($button); // between Search and Notifications
		} else if ($search.length) {
			$search.after($button);
		} else {
			$utilities.prepend($button);
		}

		// the Dropdown owns the trigger's click (menu-button pattern); the
		// lists reload on every open so new Entreprises/Exercices show up
		dropdown = new frappe.ui.Dropdown({
			trigger: $button,
			side: "right",
			options: () => menu_options(),
			on_open() {
				frappe.call({
					method: "erpnext.custom_modules.organization.context.get_context",
					args: {},
					callback(r) {
						if (r.message) {
							frappe.boot.axeane_context = r.message;
							dropdown && dropdown.set_options(menu_options());
							refresh_tooltip();
						}
					},
				});
			},
		});
		// a freshly inserted button carries the incomplete state right away
		refresh_tooltip();
	}

	function menu_options() {
		const ctx = context() || {};
		const entreprise_rows = (ctx.entreprises || []).map((row) => ({
			label: esc(row.label),
			icon: row.name === ctx.entreprise ? "check" : "",
			onclick() {
				select("entreprise", row.name);
			},
		}));
		if (!entreprise_rows.length) {
			entreprise_rows.push({ label: __("Aucune entreprise"), disabled: true });
		}
		const exercice_rows = (ctx.exercices || []).map((row) => ({
			label: `${esc(row.label)}${row.status === "Cloture" ? " (" + __("Cloture") + ")" : ""}`,
			icon: row.name === ctx.exercice ? "check" : "",
			onclick() {
				select("exercice", row.name);
			},
		}));
		if (!ctx.entreprise) {
			// no Entreprise chosen: the Exercice list waits for it
			exercice_rows.push({ label: __("Choisissez d'abord une entreprise"), disabled: true });
		} else if (!exercice_rows.length) {
			exercice_rows.push({ label: __("Aucun exercice"), disabled: true });
			exercice_rows.push({
				label: __("Creer un exercice"),
				icon: "plus",
				onclick() {
					frappe.new_doc("Exercice", { entreprise: ctx.entreprise || "" });
				},
			});
		}
		return [
			{
				label: `${__("Entreprise")}: ${ctx.entreprise_label || ctx.entreprise || __("Choisir...")}`,
				icon: "building",
				submenu: entreprise_rows,
			},
			{
				label: `${__("Exercice")}: ${
					pending_exercice ? __("Choisir maintenant") : ctx.exercice_label || __("Choisir...")
				}`,
				icon: "calendar",
				submenu: exercice_rows,
			},
		];
	}

	function esc(value) {
		return frappe.utils.escape_html(value === null || value === undefined ? "" : String(value));
	}

	function select(kind, name) {
		const args = kind === "entreprise" ? { entreprise: name } : { exercice: name };
		window.axeane.context
			.set(args.entreprise || "", args.exercice || "")
			.then((ctx) => {
				if (!ctx) return;
				if (kind === "entreprise" && !ctx.has_context) {
					// the picked Entreprise never carries an Exercice: ask for it now
					pending_exercice = true;
					frappe.show_alert({
						message: __("Contexte comptable: {0}. Choisissez maintenant l'exercice.", [
							ctx.entreprise_label || ctx.entreprise,
						]),
						indicator: "orange",
					});
				} else if (ctx.has_context) {
					pending_exercice = false;
					frappe.show_alert({
						message: __("Contexte comptable: {0} · {1}", [ctx.entreprise_label || ctx.entreprise, ctx.exercice_label]),
						indicator: "green",
					});
				} else {
					frappe.show_alert({
						message: __("Contexte incomplet — choisissez l'entreprise et l'exercice"),
						indicator: "orange",
					});
				}
				// the exercice list follows the freshly selected Entreprise
				if (dropdown) dropdown.set_options(menu_options());
			});
	}

	// a search input at the head of a submenu panel (MenuTree has no built-in
	// search): filter the panel's rows as the user types
	function bind_submenu_search() {
		$(document).on(
			"input",
			".axeane-submenu-search",
			frappe.utils.debounce(function () {
				const term = $(this).val().toLowerCase();
				$(this)
					.closest(".es-menu")
					.find(".es-menu__item")
					.each(function () {
						const text = $(this).text().toLowerCase();
						$(this).toggleClass("hidden", term !== "" && text.indexOf(term) === -1);
					});
			}, 150)
		);
	}

	function inject_submenu_search(menu) {
		// only our dropdown's submenu panels, and only when they carry enough
		// rows for a search to be useful
		if (this !== dropdown) return;
		const $panels = $("body").find(".es-menu");
		const $panel = $panels.last();
		if (!$panel.length || $panel.find(".axeane-submenu-search").length) return;
		if ($panel.find(".es-menu__item").length < 6) return;
		const $input = $(
			`<input type="text" class="form-control form-control-sm axeane-submenu-search"
				placeholder="${__("Rechercher...")}" style="margin: 6px 8px; width: calc(100% - 16px);">`
		);
		$panel.prepend($input);
		bind_submenu_search();
		$input.trigger("focus");
	}

	function patch_dock() {
		const Dock = frappe.ui && frappe.ui.Dock;
		if (!Dock || Dock.prototype.__axeane_context_patched) {
			// an already-rendered dock instance still needs the button once
			if (frappe.ui.sidebar && frappe.ui.sidebar.dock && frappe.ui.sidebar.dock.$dock) {
				insert_utility(frappe.ui.sidebar.dock);
			}
			return;
		}
		Dock.prototype.__axeane_context_patched = true;
		const original = Dock.prototype.render_utilities;
		Dock.prototype.render_utilities = function () {
			original.apply(this, arguments);
			// our button rides along after every re-render; insert_utility
			// refuses a second copy
			try {
				insert_utility(this);
			} catch (error) {
				console.warn("axeane-context: dock insert failed", error);
			}
		};
		// a dock may already be on screen when the bundle loads
		if (frappe.ui.sidebar && frappe.ui.sidebar.dock && frappe.ui.sidebar.dock.$dock) {
			try {
				insert_utility(frappe.ui.sidebar.dock);
			} catch (error) {
				console.warn("axeane-context: dock insert failed", error);
			}
		}
		// the submenu search input rides on every Dropdown menu open
		const Dropdown = frappe.ui.Dropdown;
		if (Dropdown && dropdown && !dropdown.__axeane_submenu_search) {
			dropdown.__axeane_submenu_search = true;
			const original_open = Dropdown.prototype.open;
			dropdown.open = function () {
				const result = original_open.apply(this, arguments);
				if (this.menu) {
					// only the nested side panels get a search input; the root
					// panel keeps its two rows tight
					const observer = new MutationObserver(() => {
						if ($("body").find(".es-menu").length > 1) {
							inject_submenu_search.call(dropdown, this.menu);
						}
					});
					observer.observe(document.body, { childList: true, subtree: true });
					setTimeout(() => observer.disconnect(), 5000);
				}
				return result;
			};
		}
	}

	// ── banner while the context is missing ─────────────────────────────────

	// the routes that show nothing useful without a context: the scoped
	// doctypes' lists, the three ledger reports and the full-page tools.
	// (Lettrage left the Page set: it is a Script Report now.)
	const BANNER_GATED_PAGES = new Set(["payable", "receivable", "envoi-multiple", "ledger_data", "ledger-data", "lettrage", "bilan"]);
	const BANNER_GATED_REPORTS = new Set(["Ledger Data", "Balance", "Lettrage"]);

	function gated_route() {
		const ctx = context() || {};
		if (ctx.has_context) return null;
		const route = frappe.get_route() || [];
		if (!route.length) return null;
		if (route[0] === "query-report" && BANNER_GATED_REPORTS.has(route[1])) {
			return route.join("/");
		}
		if (BANNER_GATED_PAGES.has(route[0])) {
			return route.join("/");
		}
		// the lists: /app/<slug of the doctype name>
		const scoped = (frappe.boot.scoped_doctypes || []).map((doctype) =>
			frappe.router.slug((doctype || "").toLowerCase())
		);
		if (route.some((segment) => scoped.includes(frappe.router.slug((segment || "").toLowerCase())))) {
			return route.join("/");
		}
		return null;
	}

	function refresh_banner() {
		const key = gated_route();
		const $banner = $(".axeane-context-banner");
		if (!key) {
			$banner.remove();
			return;
		}
		if ($banner.attr("data-route") === key) return; // already shown for this route
		$banner.remove();
		$(`<div class="axeane-context-banner alert alert-warning" data-route="${esc(key)}">
			${__("Choisissez une entreprise et un exercice dans le contexte comptable")}
			<button class="btn btn-xs btn-primary axeane-context-banner-choose">${__("Choisir")}</button>
		</div>`)
			.prependTo(".layout-main-section")
			.find(".axeane-context-banner-choose")
			.on("click", () => open_selector());
	}

	function open_selector() {
		// the dock button IS the selector: refresh its options, then open it
		const $btn = $("#axeane-context-utility");
		if (!$btn.length) return;
		if (dropdown) {
			dropdown.set_options(menu_options());
			if (!dropdown.is_open) $btn.trigger("click");
		} else {
			$btn.trigger("click");
		}
	}

	// ── search scope (client) ────────────────────────────────────────────────

	function target_of(result) {
		const route = result.route || [];
		if (["List", "Tree"].includes(route[0]) && route[1]) return ["doctypes", route[1]];
		if (route[0] === "Form" && route[1]) return ["doctypes", route[1]];
		if (route[0] === "query-report" && route[1]) return ["reports", route[1]];
		if (route[0] === "dashboard-view" && route[1]) return ["dashboards", route[1]];
		if (route[0] === "page" && route[1]) return ["pages", route[1]];
		if (route[0] === "Workspaces") return route[1] ? ["workspaces", route[1]] : null;
		if (result.type === "New" && result.match) return ["doctypes", result.match];
		return null;
	}

	function wrap_search_utils() {
		const utils = frappe.search && frappe.search.utils;
		if (!utils || utils.__axeane_scope_wrapped) return true;
		const scope = frappe.boot.axeane_search_scope;
		if (!scope) return true; // Administrator: unrestricted, nothing to do

		utils.__axeane_scope_wrapped = true;
		const allowed = (kind, name) => (scope[kind] || []).includes(name);
		const keep = (result) => {
			const target = target_of(result);
			return target ? allowed(target[0], target[1]) : false;
		};

		[
			"get_doctypes",
			"get_reports",
			"get_pages",
			"get_dashboards",
			"get_recent_pages",
			"get_frequent_links",
		].forEach((name) => {
			if (typeof utils[name] !== "function") return;
			const original = utils[name].bind(utils);
			utils[name] = function (keywords) {
				return original(keywords).filter(keep);
			};
		});

		// workspaces: the results carry the title, not the name — map titles
		// back through frappe.workspaces before filtering
		if (typeof utils.get_workspaces === "function") {
			const original_workspaces = utils.get_workspaces.bind(utils);
			utils.get_workspaces = function (keywords) {
				const title_to_name = {};
				Object.values(frappe.workspaces || {}).forEach((workspace) => {
					title_to_name[workspace.title || workspace.label || workspace.name] = workspace.name;
				});
				const open_workspace_label = __("Open {0} Workspace", ["{0}"]);
				return original_workspaces(keywords).filter((result) => {
					// label = __("Open {0} Workspace", [marked title]) — recover the
					// title, then the workspace name, from frappe.workspaces
					const title = Object.keys(title_to_name).find((title) =>
						result.label.includes(title)
					);
					const name = title ? title_to_name[title] : null;
					return name ? allowed("workspaces", name) : false;
				});
			};
		}
		return true;
	}

	function boot() {
		inject_attention_css();
		patch_dock();
		bind_submenu_search();
		// the banner follows every page render and every context change
		$(document).on("page-change", refresh_banner);
		refresh_banner();
		// the search utils land with the desk bundle; they are already there
		// when this bundle loads (app includes come last), but retry briefly
		// in case the load order changes
		if (!wrap_search_utils()) {
			let tries = 0;
			const timer = setInterval(() => {
				tries += 1;
				if (wrap_search_utils() || tries > 20) clearInterval(timer);
			}, 500);
		}
	}

	if (frappe.session && frappe.session.user !== "Guest") {
		if (document.readyState === "complete" || document.readyState === "interactive") {
			setTimeout(boot, 0);
		} else {
			document.addEventListener("DOMContentLoaded", () => boot());
		}
	}

	// ── Reusable Lettrage Panel API: window.axeane.lettrage.open({ account, on_done }) ──
	(function register_lettrage_panel_api() {
		const API = "erpnext.custom_modules.reports.lettrage_api";
		const fmt3 = (v) =>
			Number(v || 0).toLocaleString("fr-TN", {
				minimumFractionDigits: 3,
				maximumFractionDigits: 3,
			});

		function open_lettrage_panel(opts = {}) {
			let current_account = (opts.account || "").trim();
			const on_done = typeof opts.on_done === "function" ? opts.on_done : null;
			let rows = [];
			const selected = new Set();

			const d = new frappe.ui.Dialog({
				title: current_account ? `${__("Lettrage")} — ${current_account}` : __("Lettrage"),
				size: "extra-large",
				fields: [
					{
						fieldname: "account",
						fieldtype: "Link",
						options: "Chart of Account",
						label: __("Compte"),
						default: current_account,
						change() {
							const val = (d.get_value("account") || "").trim();
							if (val !== current_account) {
								current_account = val;
								selected.clear();
								d.set_title(current_account ? `${__("Lettrage")} — ${current_account}` : __("Lettrage"));
								load_lines();
							}
						},
					},
					{ fieldname: "panel_html", fieldtype: "HTML" },
				],
				primary_action_label: __("Lettrer la sélection"),
				primary_action() {
					if (selected.size < 2) {
						frappe.show_alert({ message: __("Sélectionnez au moins deux lignes à lettrer."), indicator: "orange" });
						return;
					}
					frappe.call({
						method: `${API}.letter_lines`,
						args: {
							account: current_account,
							names: JSON.stringify(Array.from(selected)),
							allow_partial: 0,
						},
						callback() {
							frappe.show_alert({ message: __("Lignes lettrées."), indicator: "green" });
							selected.clear();
							load_lines();
							if (on_done) on_done();
						},
					});
				},
			});

			d.add_custom_action(__("Délettrer"), () => {
				if (!selected.size) {
					frappe.show_alert({ message: __("Sélectionnez au moins une ligne."), indicator: "orange" });
					return;
				}
				frappe.call({
					method: `${API}.unletter`,
					args: { names: JSON.stringify(Array.from(selected)) },
					callback() {
						frappe.show_alert({ message: __("Lignes délettrées."), indicator: "green" });
						selected.clear();
						load_lines();
						if (on_done) on_done();
					},
				});
			});

			d.add_custom_action(__("Suggérer"), () => {
				if (!current_account) return;
				frappe.call({
					method: `${API}.suggest`,
					args: { account: current_account },
					callback(r) {
						const res = r && r.message;
						const list = Array.isArray(res) ? res : (res && (res.suggestions || res.candidates)) || [];
						if (!list.length) {
							frappe.show_alert({ message: __("Aucune suggestion trouvée."), indicator: "orange" });
							return;
						}
						selected.clear();
						(list[0].names || []).forEach((n) => selected.add(n));
						render_table();
						frappe.show_alert({ message: __("Suggestion chargée ({0} lignes).", [selected.size]), indicator: "blue" });
					},
				});
			});

			d.add_custom_action(__("Ouvrir page complète"), () => {
				if (current_account) frappe.route_options = { account: current_account };
				d.hide();
				frappe.set_route("lettrage");
			});

			const $wrap = d.fields_dict.panel_html.$wrapper;

			function render_table() {
				let sel_d = 0;
				let sel_c = 0;
				rows.forEach((r) => {
					if (selected.has(r.name)) {
						sel_d += Number(r.debit || 0);
						sel_c += Number(r.credit || 0);
					}
				});
				const delta = Math.round((sel_d - sel_c) * 1000) / 1000;
				const badge_color = Math.abs(delta) < 0.001 && selected.size >= 2 ? "#15803d" : "#b45309";
				const body_html = !current_account
					? `<div style="padding:24px; text-align:center; color:#64748b; font-size:13px;">${__("Choisissez un compte pour afficher ses écritures.")}</div>`
					: !rows.length
						? `<div style="padding:24px; text-align:center; color:#64748b; font-size:13px;">${__("Aucune ligne trouvée pour ce compte.")}</div>`
						: rows
								.map((r) => {
									const checked = selected.has(r.name) ? "checked" : "";
									return `<tr data-name="${esc(r.name)}" style="border-top:1px solid var(--border-color, #e2e8f0); cursor:pointer;">
										<td style="padding:6px 8px; text-align:center;"><input type="checkbox" class="ax-let-chk" data-name="${esc(r.name)}" ${checked}></td>
										<td style="padding:6px 8px; white-space:nowrap;">${esc(r.posting_date_iso || r.posting_date || "")}</td>
										<td style="padding:6px 8px; font-family:monospace;">${esc(r.journal || "")}</td>
										<td style="padding:6px 8px; font-family:monospace;">${esc(r.mvt || "")}</td>
										<td style="padding:6px 8px; max-width:280px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${esc(r.libelle || "")}</td>
										<td style="padding:6px 8px; text-align:right; font-family:monospace;">${fmt3(r.debit)}</td>
										<td style="padding:6px 8px; text-align:right; font-family:monospace;">${fmt3(r.credit)}</td>
										<td style="padding:6px 8px; text-align:center; font-family:monospace; font-weight:600;">${esc(r.lettrage || "—")}</td>
									</tr>`;
								})
								.join("");

				$wrap.html(`
					<div style="display:flex; flex-wrap:wrap; gap:12px; align-items:center; justify-content:space-between; margin:8px 0; font-size:12px;">
						<div>
							${__("Sélection")} : <strong>${selected.size}</strong> ·
							${__("Débit")} : <strong style="font-family:monospace;">${fmt3(sel_d)}</strong> ·
							${__("Crédit")} : <strong style="font-family:monospace;">${fmt3(sel_c)}</strong> ·
							${__("Écart")} : <strong style="font-family:monospace; color:${badge_color};">${fmt3(delta)}</strong>
						</div>
						<div style="color:#64748b;">${rows.length} ${__("ligne(s)")}</div>
					</div>
					<div style="max-height:420px; overflow:auto; border:1px solid var(--border-color, #e2e8f0); border-radius:6px;">
						<table style="width:100%; border-collapse:collapse; font-size:12px;">
							<thead>
								<tr style="background:var(--subtle-fg, #f8fafc); text-align:left; font-size:11px; text-transform:uppercase; color:#64748b;">
									<th style="padding:6px 8px; width:36px;"></th>
									<th style="padding:6px 8px;">${__("Date")}</th>
									<th style="padding:6px 8px;">${__("Jrn")}</th>
									<th style="padding:6px 8px;">${__("MVT")}</th>
									<th style="padding:6px 8px;">${__("Libellé")}</th>
									<th style="padding:6px 8px; text-align:right;">${__("Débit")}</th>
									<th style="padding:6px 8px; text-align:right;">${__("Crédit")}</th>
									<th style="padding:6px 8px; text-align:center;">${__("Lettrage")}</th>
								</tr>
							</thead>
							<tbody>${body_html}</tbody>
						</table>
					</div>
				`);

				$wrap.find(".ax-let-chk").on("change", function () {
					const n = $(this).data("name");
					if (this.checked) selected.add(n);
					else selected.delete(n);
					render_table();
				});
				$wrap.find("tbody tr[data-name]").on("click", function (ev) {
					if ($(ev.target).is("input")) return;
					const n = $(this).data("name");
					if (selected.has(n)) selected.delete(n);
					else selected.add(n);
					render_table();
				});
			}

			function load_lines() {
				if (!current_account) {
					rows = [];
					render_table();
					return;
				}
				$wrap.html(`<div style="padding:24px; text-align:center; color:#64748b; font-size:13px;">${__("Chargement...")}</div>`);
				frappe.call({
					method: `${API}.get_lettrage_data`,
					args: { filters: JSON.stringify({ account: current_account, page: 1, page_size: 100 }) },
					callback(r) {
						rows = (r && r.message && r.message.rows) || [];
						render_table();
					},
				});
			}

			d.show();
			load_lines();
			return d;
		}

		window.axeane = window.axeane || {};
		window.axeane.lettrage = { open: open_lettrage_panel };
	})();

})();

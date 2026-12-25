frappe.provide("erpnext.setup");
frappe.provide("erpnext.kompta_setup");

erpnext.kompta_setup.DEFAULT_COUNTRY = "Tunisia";
erpnext.kompta_setup.DEFAULT_CURRENCY = "TND";
erpnext.kompta_setup.DEFAULT_TIMEZONE = "Africa/Tunis";

erpnext.kompta_setup.build_module_picker = function (slide, initial_data) {
	const $container = slide.get_field("modules_html")?.$wrapper;
	if (!$container) return;

	$container.html(`
		<div class="kompta-modules-picker" style="margin-top: 6px;">
			<div class="d-flex align-items-center justify-content-between mb-2" style="gap: 8px; flex-wrap: wrap;">
				<input type="text" class="form-control input-sm kompta-module-search"
					placeholder="${__("Filter apps or modules...")}" style="max-width: 260px;" />
				<span class="text-muted small kompta-module-counter"></span>
			</div>
			<div class="kompta-modules-groups" style="max-height: 330px; overflow-y: auto; border: 1px solid var(--border-color); border-radius: var(--border-radius-md); padding: 10px; background: var(--card-bg);">
				<div class="text-muted small p-2">${__("Loading installed apps and modules...")}</div>
			</div>
		</div>
	`);

	const render_groups = (data) => {
		const groups = data?.groups || [];
		const $groups = $container.find(".kompta-modules-groups").empty();

		groups.forEach((group) => {
			const $card = $(`
				<div class="kompta-app-group mb-3" data-app="${frappe.utils.escape_html(group.app_name)}"
					style="border: 1px solid var(--border-color); border-radius: var(--border-radius-sm); padding: 8px 10px;">
					<div class="d-flex align-items-center justify-content-between mb-2">
						<strong class="small" style="font-size: 13px;">${frappe.utils.escape_html(group.label)}</strong>
						<div class="btn-group btn-group-xs">
							<button type="button" class="btn btn-default btn-xs kompta-select-all">${__("All")}</button>
							<button type="button" class="btn btn-default btn-xs kompta-clear-all">${__("None")}</button>
						</div>
					</div>
					<div class="row kompta-module-items" style="margin-left: -4px; margin-right: -4px;"></div>
				</div>
			`);

			const $items = $card.find(".kompta-module-items");
			(group.modules || []).forEach((mod) => {
				const checked = mod.enabled || mod.locked ? "checked" : "";
				const disabled = mod.locked ? "disabled" : "";
				const badge = mod.locked
					? ` <span class="indicator-pill gray" style="font-size: 10px; padding: 1px 6px;">${__("Core")}</span>`
					: "";
				$items.append(`
					<div class="col-sm-6 kompta-module-item mb-1" style="padding-left: 4px; padding-right: 4px;"
						data-search="${frappe.utils.escape_html((group.label + " " + mod.name + " " + mod.label).toLowerCase())}">
						<label class="d-flex align-items-center mb-0" style="gap: 6px; font-weight: normal; cursor: ${mod.locked ? "default" : "pointer"};">
							<input type="checkbox" class="kompta-module-check"
								data-module="${frappe.utils.escape_html(mod.name)}"
								data-locked="${mod.locked ? "1" : "0"}"
								${checked} ${disabled} />
							<span class="small">${frappe.utils.escape_html(mod.label)}${badge}</span>
						</label>
					</div>
				`);
			});

			$groups.append($card);
		});

		const sync_hidden_value = () => {
			const selected = [];
			$groups.find(".kompta-module-check:checked").each(function () {
				selected.push($(this).attr("data-module"));
			});
			const total = $groups.find(".kompta-module-check").length;
			$container
				.find(".kompta-module-counter")
				.text(__("{0} of {1} modules visible", [selected.length, total]));
			slide.get_field("selected_modules")?.set_value(JSON.stringify(selected));
		};

		$groups.on("change", ".kompta-module-check", sync_hidden_value);

		$groups.on("click", ".kompta-select-all", function () {
			$(this)
				.closest(".kompta-app-group")
				.find(".kompta-module-item:visible .kompta-module-check:not(:disabled)")
				.prop("checked", true);
			sync_hidden_value();
		});

		$groups.on("click", ".kompta-clear-all", function () {
			$(this)
				.closest(".kompta-app-group")
				.find(".kompta-module-item:visible .kompta-module-check:not(:disabled)")
				.prop("checked", false);
			sync_hidden_value();
		});

		$container.find(".kompta-module-search").on("input", function () {
			const q = ($(this).val() || "").trim().toLowerCase();
			$groups.find(".kompta-app-group").each(function () {
				let any_visible = false;
				$(this)
					.find(".kompta-module-item")
					.each(function () {
						const match = !q || ($(this).attr("data-search") || "").includes(q);
						$(this).toggle(match);
						if (match) any_visible = true;
					});
				$(this).toggle(any_visible);
			});
		});

		if (data?.module_profile_name && slide.get_field("module_profile_name")) {
			if (!slide.get_field("module_profile_name").get_value()) {
				slide.get_field("module_profile_name").set_value(data.module_profile_name);
			}
		}

		sync_hidden_value();
	};

	if (initial_data) {
		render_groups(initial_data);
		return;
	}

	frappe.call({
		method: "erpnext.custom_modules.organization.setup_wizard.get_available_apps_and_modules",
		callback: (r) => {
			if (r.message) {
				render_groups(r.message);
			}
		},
		error: () => {
			$container
				.find(".kompta-modules-groups")
				.html(`<div class="text-danger small p-2">${__("Could not load modules list.")}</div>`);
		},
	});
};

erpnext.kompta_setup.get_slides = function (prefill) {
	const data = prefill || {};
	return [
		{
			name: "accounting_firm",
			title: __("Set up your accounting firm"),
			help: __("Enter your cabinet details. You can update these anytime from Firm Setup."),
			fields: [
				{
					fieldname: "company_name",
					label: __("Accounting Firm Name"),
					fieldtype: "Data",
					reqd: 1,
					default: data.company_name || "",
				},
				{
					fieldname: "company_abbr",
					label: __("Abbreviation"),
					fieldtype: "Data",
					reqd: 1,
					default: data.company_abbr || "",
					description: __("Short code added to accounts (max 10 characters)."),
				},
				{ fieldtype: "Column Break" },
				{
					fieldname: "matricule_fiscal",
					label: __("Matricule Fiscal"),
					fieldtype: "Data",
					default: data.matricule_fiscal || "",
				},
				{
					fieldname: "firm_email",
					label: __("Firm Email"),
					fieldtype: "Data",
					options: "Email",
					default: data.firm_email || "",
				},
				{ fieldtype: "Section Break" },
				{
					fieldname: "firm_phone",
					label: __("Phone"),
					fieldtype: "Data",
					default: data.firm_phone || "",
				},
				{
					fieldname: "firm_city",
					label: __("City"),
					fieldtype: "Data",
					default: data.firm_city || "",
				},
				{ fieldtype: "Column Break" },
				{
					fieldname: "firm_address",
					label: __("Address"),
					fieldtype: "Data",
					default: data.firm_address || "",
				},
				{ fieldtype: "Section Break" },
				{
					fieldname: "chart_of_accounts",
					label: __("Chart of Accounts"),
					fieldtype: "Select",
					options: "",
				},
				{
					fieldname: "fy_start_date",
					label: __("Financial Year Begins On"),
					fieldtype: "Date",
					reqd: 1,
					default: data.fy_start_date || "",
				},
				{
					fieldname: "fy_end_date",
					label: __("End Date"),
					fieldtype: "Date",
					reqd: 1,
					hidden: 1,
					default: data.fy_end_date || "",
				},
			],

			onload: function (slide) {
				this.bind_events(slide);
			},

			before_show: function () {
				this.load_chart_of_accounts(this);
				this.set_fy_dates(this);
			},

			validate: function () {
				const start = this.values.fy_start_date;
				const end = this.values.fy_end_date;
				if (!start || !end || start === "Invalid date" || end === "Invalid date" || start > end) {
					frappe.msgprint(__("Please enter a valid financial year start date."));
					return false;
				}
				if ((this.values.company_name || "").trim().toLowerCase() === "company") {
					frappe.msgprint(__("Please enter your accounting firm name instead of Company."));
					return false;
				}
				if (!this.values.company_abbr || this.values.company_abbr.length > 10) {
					frappe.msgprint(__("Abbreviation is required and must be 10 characters or less."));
					return false;
				}
				return true;
			},

			set_fy_dates: function (slide) {
				if (slide.get_field("fy_start_date").get_value() && slide.get_field("fy_end_date").get_value()) {
					return;
				}
				const year = moment(new Date()).year();
				slide.get_field("fy_start_date").set_value(`${year}-01-01`);
				slide.get_field("fy_end_date").set_value(`${year}-12-31`);
			},

			load_chart_of_accounts: function (slide) {
				const country =
					data.country ||
					frappe.wizard?.values?.country ||
					frappe.defaults.get_default("country") ||
					erpnext.kompta_setup.DEFAULT_COUNTRY;

				frappe.call({
					method: "erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts.get_charts_for_country",
					args: { country: country, with_standard: true },
					callback: (r) => {
						if (r.message?.length) {
							const $input = slide.get_input("chart_of_accounts");
							$input.empty().add_options(r.message);
							if (!slide.get_field("chart_of_accounts").get_value()) {
								slide.get_field("chart_of_accounts").set_value(r.message[0]);
							}
						}
					},
				});
			},

			bind_events: function (slide) {
				slide.get_input("fy_start_date").on("change", function () {
					const start_date = slide.form.fields_dict.fy_start_date.get_value();
					if (!start_date) return;
					const end_date = frappe.datetime.add_days(frappe.datetime.add_months(start_date, 12), -1);
					slide.form.fields_dict.fy_end_date.set_value(end_date);
				});

				slide.get_input("company_name").on("input", function () {
					const val = ($(this).val() || "").trim();
					const abbr = val
						.split(/\s+/)
						.map((p) => (p ? p[0] : ""))
						.join("")
						.slice(0, 10)
						.toUpperCase();
					if (abbr && !slide.get_input("company_abbr").data("user-edited")) {
						slide.get_field("company_abbr").set_value(abbr);
					}
				});

				slide.get_input("company_abbr").on("change", function () {
					$(this).data("user-edited", true);
					let abbr = ($(this).val() || "").trim().toUpperCase();
					if (abbr.length > 10) {
						frappe.msgprint(__("Abbreviation cannot exceed 10 characters."));
						abbr = abbr.slice(0, 10);
					}
					slide.get_field("company_abbr").set_value(abbr);
				});
			},
		},
		{
			name: "firm_modules",
			title: __("Choose apps & modules"),
			help: __("Define which apps and modules your accounting firm can see. Saved as a reusable Module Profile."),
			fields: [
				{
					fieldname: "module_profile_name",
					label: __("Module Profile Name"),
					fieldtype: "Data",
					reqd: 1,
					default: data.modules_data?.module_profile_name || "Accounting Firm",
				},
				{
					fieldname: "apply_profile_to_users",
					label: __("Apply this profile to existing non-Administrator users"),
					fieldtype: "Check",
					default: 0,
				},
				{
					fieldname: "modules_html",
					fieldtype: "HTML",
				},
				{
					fieldname: "selected_modules",
					fieldtype: "Small Text",
					hidden: 1,
				},
			],

			onload: function (slide) {
				erpnext.kompta_setup.build_module_picker(slide, data.modules_data || null);
			},

			validate: function () {
				try {
					const selected = JSON.parse(this.values.selected_modules || "[]");
					if (!Array.isArray(selected) || !selected.length) {
						frappe.msgprint(__("Please keep at least one module enabled."));
						return false;
					}
				} catch (e) {
					return false;
				}
				return true;
			},
		},
	];
};

// Hook into Frappe's built-in first-setup wizard (/desk/setup-wizard) only when present.
if (frappe.pages?.["setup-wizard"]) {
	frappe.pages["setup-wizard"].on_page_load = function (wrapper) {
		if (frappe.sys_defaults.company) {
			frappe.set_route("desk");
			return;
		}
	};
}

if (frappe.setup?.on) {
	frappe.setup.on("before_load", function () {
		if (
			frappe.boot.setup_wizard_completed_apps?.length &&
			frappe.boot.setup_wizard_completed_apps.includes("erpnext")
		) {
			return;
		}

		// Pre-fill Tunisia defaults on the Frappe welcome slide if empty.
		const welcome_slide = (frappe.setup.slides || []).find((s) => s.name === "welcome");
		if (welcome_slide?.fields) {
			welcome_slide.fields.forEach((f) => {
				if (f.fieldname === "country" && !f.default) f.default = erpnext.kompta_setup.DEFAULT_COUNTRY;
				if (f.fieldname === "currency" && !f.default) f.default = erpnext.kompta_setup.DEFAULT_CURRENCY;
				if (f.fieldname === "timezone" && !f.default) f.default = erpnext.kompta_setup.DEFAULT_TIMEZONE;
			});
		}

		// Replace default ERPNext persona/organization slides with Accounting Firm + Modules.
		erpnext.kompta_setup.get_slides().forEach((slide) => frappe.setup.add_slide(slide));
	});
}

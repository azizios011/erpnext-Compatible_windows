frappe.pages["firm-setup"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Accounting Firm Setup Wizard"),
		single_column: true,
	});

	const $body = $(
		`<div class="firm-setup-container py-5" style="max-width: 760px; margin: 0 auto;"></div>`
	).appendTo(page.body);

	const mount_wizard = (state) => {
		$body.empty();
		const slides = erpnext.kompta_setup.get_slides(state);

		class FirmSetupWizard extends frappe.ui.Slides {
			constructor(args) {
				super(args);
				this.make_complete_btn();
			}

			make_complete_btn() {
				if (!this.$complete_btn || !this.$complete_btn.length) {
					this.$complete_btn = $(
						`<button type="button" class="btn btn-primary btn-sm complete-btn" style="display:none;">${__(
							"Save Firm Setup"
						)}</button>`
					);
					const $container = this.$next_btn?.parent() || this.$wrapper.find(".slide-footer");
					if ($container.length) {
						$container.append(this.$complete_btn);
					}
				}
				this.$complete_btn.off("click").on("click", () => this.action_on_complete());
			}

			show_hide_prev_next(id) {
				super.show_hide_prev_next(id);
				this.make_complete_btn();
				if (id + 1 === this.slides.length) {
					this.$next_btn.hide();
					this.$complete_btn.show();
				} else {
					this.$next_btn.show();
					this.$complete_btn.hide();
				}
			}

			action_on_complete() {
				// Validate and capture the active slide before submitting all values.
				if (this.current_slide && !this.current_slide.set_values(true)) {
					return;
				}
				this.update_values();
				const values = this.get_values();
				if (!values) return;

				frappe.call({
					method: "erpnext.custom_modules.organization.setup_wizard.apply_firm_setup",
					args: { args: values },
					freeze: true,
					freeze_message: __("Saving accounting firm and module visibility..."),
					callback: (r) => {
						if (r.message?.status === "ok") {
							frappe.show_alert({
								message: __(
									"Saved firm {0} — {1} visible / {2} hidden modules (Profile: {3})",
									[
										r.message.company,
										r.message.allowed_count,
										r.message.blocked_count,
										r.message.module_profile,
									]
								),
								indicator: "green",
							});
							frappe.set_route("Form", "Module Profile", r.message.module_profile);
						}
					},
				});
			}
		}

		const wizard = new FirmSetupWizard({
			parent: $body,
			slides: slides,
			unidirectional: 0,
			done_state: 0,
		});
		wizard.show_slide(0);
	};

	const load = () => {
		frappe.require("/assets/erpnext/js/kompta_setup_wizard.js", () => {
			frappe.call({
				method: "erpnext.custom_modules.organization.setup_wizard.get_firm_setup_state",
				freeze: true,
				callback: (r) => {
					mount_wizard(r.message || {});
				},
			});
		});
	};

	page.set_secondary_action(__("Reload"), load);
	load();
};

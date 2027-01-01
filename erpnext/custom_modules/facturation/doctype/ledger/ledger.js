frappe.ui.form.on("Ledger", {
	refresh(frm) {
		if (!frm.is_new() && frm.doc.attachment) {
			frm.add_custom_button(__("Validate vs Current Ledger"), () => {
				frappe.call({
					method: "erpnext.custom_modules.facturation.doctype.ledger.ledger.validate_against_current_ledger",
					args: { name: frm.doc.name },
					freeze: true,
					callback(r) {
						if (r.message) {
							frm.reload_doc();
							const ok = Boolean(r.message.matches_current);
							frappe.show_alert({
								message: ok ? __("Matches current ledger.") : __("Differences found vs current ledger."),
								indicator: ok ? "green" : "orange",
							});
						}
					},
				});
			});
			frm.add_custom_button(__("Import to Ledger"), () => {
				frappe.confirm(__("Import this document into Ecriture Comptable?"), () => {
					frappe.call({
						method: "erpnext.custom_modules.facturation.doctype.ledger.ledger.import_to_ledger",
						args: { name: frm.doc.name, replace: 0, create_journals: 1 },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({ message: __("Imported to ledger."), indicator: "green" });
							}
						},
					});
				});
			});
		}
	},
});

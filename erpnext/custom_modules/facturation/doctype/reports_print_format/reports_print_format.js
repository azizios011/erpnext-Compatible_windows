// Reports Print Format form: the shared Facturation layer (erpnext.facturation.print_format_form,
// facturation_entry.bundle.js) adds the Validate / Preview buttons and the
// sidebar prompt dropdown.
frappe.ui.form.on("Reports Print Format", {
	refresh(frm) {
		if (erpnext.facturation && erpnext.facturation.print_format_form) {
			erpnext.facturation.print_format_form(frm);
		}
	},
});

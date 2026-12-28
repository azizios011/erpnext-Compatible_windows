# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Axeane search scope.

For everyone except Administrator the awesome bar and the global search
only SHOW items belonging to the modules enabled for the user in HRMS
(SF Employee / AR Employee / BR Employee module_access checkboxes), or
erpnext's custom modules as fallback when no HRMS Employee record exists.
This is a display filter, not a permission change: direct URLs and the
sidebar keep working — every underlying query stays permission-checked by
frappe itself.
"""

import frappe

# kinds the search modal knows about
KINDS = ("doctypes", "reports", "pages", "workspaces", "dashboards")

HRMS_EMPLOYEE_SCOPES = (
	("SF User", "SF Employee", "SF Module Access"),
	("AR User", "AR Employee", "AR Module Access"),
	("BR User", "BR Employee", "BR Module Access"),
)


def custom_module_names() -> set[str]:
	"""The Axeane custom module labels, derived from the
	custom_modules/<folder> layout (mirrors frappe.modules.utils's own
	discovery)."""
	from erpnext.custom_modules.setup import get_custom_module_names

	return set(get_custom_module_names())


def _user_blocked_modules(user: str) -> set[str]:
	try:
		return set(frappe.get_all("Block Module", filters={"parent": user, "parenttype": "User"}, pluck="module"))
	except Exception:
		return set()


def _hrms_allowed_modules_for_user(user: str) -> tuple[bool, set[str]]:
	"""Return (has_employee_record, enabled_modules) across HRMS Employee DocTypes."""
	user_email = (frappe.db.get_value("User", user, "email") or "").strip().lower()
	candidates = {user}
	if user_email:
		candidates.add(user_email)

	has_employee = False
	enabled_modules: set[str] = set()

	for user_dt, emp_dt, access_dt in HRMS_EMPLOYEE_SCOPES:
		if not (frappe.db.exists("DocType", emp_dt) and frappe.db.exists("DocType", access_dt)):
			continue

		ws_candidates = set(candidates)
		if frappe.db.exists("DocType", user_dt):
			ws_candidates.update(
				frappe.get_all(user_dt, filters={"frappe_user_id": user}, pluck="name")
			)
			if user_email:
				ws_candidates.update(
					frappe.get_all(user_dt, filters={"email": user_email}, pluck="name")
				)

		emp_names = frappe.get_all(
			emp_dt,
			filters={"workspace_user": ("in", list(ws_candidates)), "status": "Active"},
			pluck="name",
		)
		if not emp_names:
			continue

		has_employee = True
		enabled_modules.update(
			frappe.get_all(
				access_dt,
				filters={"parent": ("in", emp_names), "parenttype": emp_dt, "enabled": 1},
				pluck="module_name",
			)
		)

	return has_employee, enabled_modules


def sidebar_linked_entities(modules: set[str]) -> dict[str, set[str]]:
	"""Entities reachable from the allowed modules' Sidebars."""
	out = {kind: set() for kind in KINDS}
	if not modules:
		return out
	sidebars = frappe.get_all("Sidebar", filters={"module": ("in", modules)}, pluck="name")
	if not sidebars:
		sidebars = frappe.get_all("Sidebar", filters={"name": ("in", modules)}, pluck="name")
	if not sidebars:
		return out
	items = frappe.get_all(
		"Sidebar Item",
		filters={"parent": ("in", sidebars), "parenttype": "Sidebar"},
		fields=["type", "link_type", "link_to"],
	)
	kind_by_link_type = {"DocType": "doctypes", "Report": "reports", "Page": "pages", "Workspace": "workspaces"}
	for item in items:
		if item.type != "Link" or not item.link_to:
			continue
		kind = kind_by_link_type.get(item.link_type)
		if kind:
			out[kind].add(item.link_to)
	return out


def _module_entities(modules: set[str]) -> dict[str, set[str]]:
	out = {kind: set() for kind in KINDS}
	if not modules:
		return out
	out["doctypes"] = set(
		frappe.get_all("DocType", filters={"module": ("in", modules)}, pluck="name")
	)
	out["reports"] = set(
		frappe.get_all("Report", filters={"module": ("in", modules)}, pluck="name")
	)
	out["pages"] = set(frappe.get_all("Page", filters={"module": ("in", modules)}, pluck="name"))
	out["workspaces"] = set(
		frappe.get_all("Workspace", filters={"module": ("in", modules)}, pluck="name")
	)
	out["dashboards"] = set(
		frappe.get_all("Dashboard", filters={"module": ("in", modules)}, pluck="name")
	)
	return out


def get_scope() -> dict[str, list[str]] | None:
	"""The search allowlist for the current user; None = unrestricted
	(Administrator, or an error computing the scope must not blind the
	user entirely)."""
	user = frappe.session.user
	if user == "Administrator":
		return None
	try:
		blocked = _user_blocked_modules(user)
		has_employee, hrms_modules = _hrms_allowed_modules_for_user(user)
		if has_employee:
			modules = hrms_modules - blocked
		else:
			modules = custom_module_names() - blocked

		scope = _module_entities(modules)
		linked = sidebar_linked_entities(modules)
		for kind in KINDS:
			scope[kind] |= linked[kind]
		return {kind: sorted(names) for kind, names in scope.items()}
	except Exception:
		frappe.log_error("axeane search scope failed", frappe.get_traceback())
		return None


def boot_scope(bootinfo: frappe._dict) -> None:
	"""extend_bootinfo entry — ships the scope for the client filters."""
	scope = get_scope()
	if scope is not None:
		bootinfo.axeane_search_scope = scope


@frappe.whitelist()
def global_search_search(text: str = "", start: int = 0, limit: int = 20, doctype: str = "") -> list:
	"""override_whitelisted_methods target for frappe.utils.global_search.search.

	Thin wrapper: calls the original (its own permission checks stay in
	charge) and drops the rows whose doctype is outside the user's scope.
	Display filter only — not a permission change."""
	from frappe.utils import global_search as original_module

	results = original_module.search(text, start=start, limit=limit, doctype=doctype)
	scope = get_scope()
	if scope is None:
		return results
	if isinstance(results, list):
		return [row for row in results if row.get("doctype") in scope["doctypes"]]
	return results

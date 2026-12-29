# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

import json

import frappe
from frappe import _
from frappe.utils import cint, getdate

from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import (
	get_charts_for_country,
)
from erpnext.setup.setup_wizard.operations import install_fixtures as fixtures

DEFAULT_COUNTRY = "Tunisia"
DEFAULT_CURRENCY = "TND"
DEFAULT_TIMEZONE = "Africa/Tunis"
DEFAULT_MODULE_PROFILE_NAME = "Accounting Firm"

# Core Frappe modules kept enabled so users are never locked out of login/desk.
CORE_REQUIRED_MODULES = ("Core", "Desk", "System", "Users")

# Axeane Kompta custom modules displayed as their own top group in the wizard.
AXEANE_CUSTOM_MODULES = (
	"Organization",
	"Facturation",
	"Entries",
	"Bank Reconciliation",
	"Reports",
	"Axeane Settings",
)

# Default enabled modules on first setup (user can toggle any non-core module).
DEFAULT_ENABLED_MODULES = set(CORE_REQUIRED_MODULES) | set(AXEANE_CUSTOM_MODULES) | {
	"Accounts",
	"Contacts",
	"Custom",
	"Data",
	"Email",
	"Geo",
	"Integrations",
	"Print Designer",
	"Printing",
	"Setup",
	"Tunisian Univer Engine",
	"Workflow",
	# HRMS custom role/admin workspaces
	"System Framework",
	"Drive Roles",
	"Books Roles",
	"Accounting Roles",
	"Human Resources",
	"Sales Support Portal",
	"Buying Stock Logistics",
	"Manufacturing Projects Quality",
}

FIRM_DEFAULT_KEYS = {
	"matricule_fiscal": "kompta_firm_matricule_fiscal",
	"firm_phone": "kompta_firm_phone",
	"firm_email": "kompta_firm_email",
	"firm_address": "kompta_firm_address",
	"firm_city": "kompta_firm_city",
	"module_profile": "kompta_firm_module_profile",
	"allowed_modules": "kompta_firm_allowed_modules",
}


def get_setup_stages(args=None):  # nosemgrep
	"""Replacement for erpnext.setup.setup_wizard.setup_wizard.get_setup_stages.

	Note: Frappe executes stages inside a single transaction and commits after all
	stages succeed, so task functions must not call frappe.db.commit().
	"""
	return [
		{
			"status": _("Setting up accounting basics"),
			"fail_msg": _("We couldn't set up the accounting basics"),
			"tasks": [
				{
					"fn": stage_fixtures,
					"args": args,
					"fail_msg": _("We couldn't set up the accounting basics"),
				}
			],
		},
		{
			"status": _("Creating your accounting firm"),
			"fail_msg": _("We couldn't create your accounting firm"),
			"tasks": [
				{
					"fn": setup_company,
					"args": args,
					"fail_msg": _("We couldn't create your accounting firm"),
				}
			],
		},
		{
			"status": _("Applying accounting defaults"),
			"fail_msg": _("We couldn't apply the accounting defaults"),
			"tasks": [
				{
					"fn": setup_defaults,
					"args": args,
					"fail_msg": _("We couldn't apply the accounting defaults"),
				}
			],
		},
		{
			"status": _("Applying firm module visibility"),
			"fail_msg": _("We couldn't configure firm module visibility"),
			"tasks": [
				{
					"fn": setup_firm_visibility,
					"args": args,
					"fail_msg": _("We couldn't configure firm module visibility"),
				}
			],
		},
	]


def _normalize_args(args):
	data = frappe._dict(args or {})
	if not data.get("country"):
		data.country = frappe.db.get_single_value("System Settings", "country") or DEFAULT_COUNTRY
	if not data.get("currency"):
		data.currency = frappe.db.get_single_value("System Settings", "currency") or DEFAULT_CURRENCY
	if not data.get("time_zone"):
		data.time_zone = frappe.db.get_single_value("System Settings", "time_zone") or DEFAULT_TIMEZONE
	if not data.get("fy_start_date") or not data.get("fy_end_date"):
		year = getdate().year
		data.fy_start_date = data.get("fy_start_date") or f"{year}-01-01"
		data.fy_end_date = data.get("fy_end_date") or f"{year}-12-31"
	if not data.get("chart_of_accounts"):
		charts = get_charts_for_country(data.country, with_standard=True) or ["Standard"]
		data.chart_of_accounts = charts[0]
	if data.get("company_name") and not data.get("company_abbr"):
		parts = [p[0] for p in str(data.company_name).split() if p]
		data.company_abbr = "".join(parts)[:10].upper() or "FIRM"
	return data


def _parse_selected_modules(raw_modules):
	if raw_modules is None:
		return None
	if isinstance(raw_modules, str):
		text = raw_modules.strip()
		if not text:
			return []
		parsed = json.loads(text)
	else:
		parsed = list(raw_modules)
	if not isinstance(parsed, list):
		frappe.throw(_("Invalid modules selection."))
	return [str(m) for m in parsed if m]


def _get_all_module_defs():
	return frappe.get_all(
		"Module Def",
		fields=["name", "app_name"],
		order_by="app_name asc, name asc",
		limit_page_length=0,
	)


def _save_firm_defaults(data, allowed_modules=None, profile_name=None):
	for arg_key, default_key in FIRM_DEFAULT_KEYS.items():
		if arg_key == "allowed_modules":
			if allowed_modules is not None:
				frappe.db.set_default(default_key, json.dumps(sorted(set(allowed_modules))))
		elif arg_key == "module_profile":
			if profile_name:
				frappe.db.set_default(default_key, profile_name)
		elif arg_key in data and data.get(arg_key) is not None:
			frappe.db.set_default(default_key, str(data.get(arg_key)).strip())


def _update_company_firm_fields(company_name, data):
	if not company_name or not frappe.db.exists("Company", company_name):
		return
	updates = {}
	if data.get("matricule_fiscal") is not None:
		updates["tax_id"] = str(data.get("matricule_fiscal")).strip()
	if data.get("firm_phone") is not None:
		updates["phone_no"] = str(data.get("firm_phone")).strip()
	if data.get("firm_email") is not None:
		updates["email"] = str(data.get("firm_email")).strip()
	if updates:
		frappe.db.set_value("Company", company_name, updates, update_modified=True)


def _sync_module_profile(allowed_modules, profile_name=DEFAULT_MODULE_PROFILE_NAME, apply_to_users=False):
	all_modules = [m["name"] for m in _get_all_module_defs()]
	valid_modules = set(all_modules)

	allowed_set = {m for m in allowed_modules if m in valid_modules}
	# Always preserve core modules so users are never locked out.
	allowed_set |= (set(CORE_REQUIRED_MODULES) & valid_modules)

	blocked_modules = sorted(valid_modules - allowed_set)

	if frappe.db.exists("Module Profile", profile_name):
		profile = frappe.get_doc("Module Profile", profile_name)
	else:
		profile = frappe.new_doc("Module Profile")
		profile.module_profile_name = profile_name

	profile.set("block_modules", [{"module": m} for m in blocked_modules])
	profile.save(ignore_permissions=True)

	if apply_to_users:
		system_users = frappe.get_all(
			"User",
			filters={
				"user_type": "System User",
				"enabled": 1,
				"name": ("not in", list(frappe.STANDARD_USERS)),
			},
			pluck="name",
		)
		for username in system_users:
			user_doc = frappe.get_doc("User", username)
			if user_doc.module_profile != profile.name:
				user_doc.module_profile = profile.name
				user_doc.save(ignore_permissions=True)

	return profile.name, sorted(allowed_set), blocked_modules


def stage_fixtures(args):  # nosemgrep
	data = _normalize_args(args)
	fixtures.install(data.country)


def setup_company(args):  # nosemgrep
	data = _normalize_args(args)
	fixtures.install_company(data)
	_update_company_firm_fields(data.get("company_name"), data)


def setup_defaults(args):  # nosemgrep
	data = _normalize_args(args)
	fixtures.install_defaults(data)


def setup_firm_visibility(args):  # nosemgrep
	data = _normalize_args(args)
	selected = _parse_selected_modules(data.get("selected_modules"))
	if selected is None:
		selected = sorted(DEFAULT_ENABLED_MODULES)

	profile_name = (data.get("module_profile_name") or DEFAULT_MODULE_PROFILE_NAME).strip()
	apply_to_users = bool(cint(data.get("apply_profile_to_users", 0)))

	saved_profile, allowed_modules, _blocked = _sync_module_profile(
		allowed_modules=selected,
		profile_name=profile_name,
		apply_to_users=apply_to_users,
	)
	_save_firm_defaults(data, allowed_modules=allowed_modules, profile_name=saved_profile)


def setup_complete(args=None):  # nosemgrep
	"""Programmatic entry point matching erpnext.setup.setup_wizard.setup_wizard.setup_complete."""
	stage_fixtures(args)
	setup_company(args)
	setup_defaults(args)
	setup_firm_visibility(args)


def _get_saved_allowed_modules(all_module_names):
	raw = frappe.db.get_default(FIRM_DEFAULT_KEYS["allowed_modules"])
	if raw:
		try:
			parsed = json.loads(raw)
			if isinstance(parsed, list):
				return [m for m in parsed if m in all_module_names]
		except ValueError:
			pass

	profile_name = frappe.db.get_default(FIRM_DEFAULT_KEYS["module_profile"]) or DEFAULT_MODULE_PROFILE_NAME
	if frappe.db.exists("Module Profile", profile_name):
		blocked = {
			row.module
			for row in frappe.get_all(
				"Block Module",
				filters={"parent": profile_name, "parenttype": "Module Profile"},
				fields=["module"],
			)
		}
		return sorted(set(all_module_names) - blocked)

	return sorted(DEFAULT_ENABLED_MODULES & set(all_module_names))


@frappe.whitelist()
def get_available_apps_and_modules():
	"""Return installed apps and their Module Def entries grouped for the wizard."""
	frappe.only_for("System Manager")

	module_defs = _get_all_module_defs()
	all_module_names = {m["name"] for m in module_defs}
	allowed_modules = set(_get_saved_allowed_modules(all_module_names))

	app_labels = {
		"axeane_kompta": _("Axeane Kompta (Custom Modules)"),
		"erpnext": _("ERPNext"),
		"frappe": _("Frappe Framework"),
		"print_designer": _("Print Designer"),
	}

	groups_map = {}
	for row in module_defs:
		mod_name = row["name"]
		app_name = row["app_name"] or "other"
		group_key = "axeane_kompta" if mod_name in AXEANE_CUSTOM_MODULES else app_name

		if group_key not in groups_map:
			groups_map[group_key] = {
				"app_name": group_key,
				"label": app_labels.get(group_key, group_key.replace("_", " ").title()),
				"modules": [],
			}

		groups_map[group_key]["modules"].append(
			{
				"name": mod_name,
				"label": _(mod_name),
				"source_app": app_name,
				"enabled": (mod_name in allowed_modules) or (mod_name in CORE_REQUIRED_MODULES),
				"locked": mod_name in CORE_REQUIRED_MODULES,
			}
		)

	order = ["axeane_kompta", "erpnext", "print_designer", "frappe"]
	groups = []
	for key in order:
		if key in groups_map:
			groups.append(groups_map.pop(key))
	for key in sorted(groups_map.keys()):
		groups.append(groups_map[key])

	return {
		"groups": groups,
		"core_required_modules": list(CORE_REQUIRED_MODULES),
		"allowed_modules": sorted(allowed_modules | (set(CORE_REQUIRED_MODULES) & all_module_names)),
		"module_profile_name": frappe.db.get_default(FIRM_DEFAULT_KEYS["module_profile"])
		or DEFAULT_MODULE_PROFILE_NAME,
	}


@frappe.whitelist()
def get_firm_setup_state():
	"""Return current accounting firm details and module visibility for re-running the wizard anytime."""
	frappe.only_for("System Manager")

	default_company = frappe.db.get_default("company")
	company_doc = None
	if default_company and frappe.db.exists("Company", default_company):
		company_doc = frappe.db.get_value(
			"Company",
			default_company,
			["name", "company_name", "abbr", "country", "default_currency", "tax_id", "phone_no", "email"],
			as_dict=True,
		)
	else:
		companies = frappe.get_all(
			"Company",
			fields=["name", "company_name", "abbr", "country", "default_currency", "tax_id", "phone_no", "email"],
			limit_page_length=1,
		)
		if companies:
			company_doc = companies[0]

	country = (
		(company_doc.country if company_doc else None)
		or frappe.db.get_single_value("System Settings", "country")
		or DEFAULT_COUNTRY
	)
	currency = (
		(company_doc.default_currency if company_doc else None)
		or frappe.db.get_single_value("System Settings", "currency")
		or DEFAULT_CURRENCY
	)
	year = getdate().year

	return {
		"setup_complete": bool(frappe.is_setup_complete()),
		"country": country,
		"currency": currency,
		"company_name": company_doc.company_name if company_doc else "",
		"company_abbr": company_doc.abbr if company_doc else "",
		"matricule_fiscal": frappe.db.get_default(FIRM_DEFAULT_KEYS["matricule_fiscal"])
		or (company_doc.tax_id if company_doc else "")
		or "",
		"firm_phone": frappe.db.get_default(FIRM_DEFAULT_KEYS["firm_phone"])
		or (company_doc.phone_no if company_doc else "")
		or "",
		"firm_email": frappe.db.get_default(FIRM_DEFAULT_KEYS["firm_email"])
		or (company_doc.email if company_doc else "")
		or "",
		"firm_address": frappe.db.get_default(FIRM_DEFAULT_KEYS["firm_address"]) or "",
		"firm_city": frappe.db.get_default(FIRM_DEFAULT_KEYS["firm_city"]) or "",
		"fy_start_date": f"{year}-01-01",
		"fy_end_date": f"{year}-12-31",
		"modules_data": get_available_apps_and_modules(),
	}


@frappe.whitelist(methods=["POST"])
def apply_firm_setup(args):
	"""Re-runnable endpoint used by /desk/firm-setup to create or update the accounting firm & module profile."""
	frappe.only_for("System Manager")

	if isinstance(args, str):
		args = json.loads(args)
	data = _normalize_args(args)

	company_name = (data.get("company_name") or "").strip()
	company_abbr = (data.get("company_abbr") or "").strip()[:10]
	if not company_name:
		frappe.throw(_("Accounting Firm Name is required."))
	if not company_abbr:
		frappe.throw(_("Firm Abbreviation is required."))

	data.company_name = company_name
	data.company_abbr = company_abbr

	if not frappe.db.exists("Company", company_name):
		if not frappe.db.exists(
			"Fiscal Year",
			{"year_start_date": data.fy_start_date, "year_end_date": data.fy_end_date},
		):
			fixtures.install_company(data)
		else:
			frappe.get_doc(
				{
					"doctype": "Company",
					"company_name": company_name,
					"enable_perpetual_inventory": 1,
					"abbr": company_abbr,
					"default_currency": data.currency,
					"country": data.country,
					"create_chart_of_accounts_based_on": "Standard Template",
					"chart_of_accounts": data.chart_of_accounts,
				}
			).insert(ignore_permissions=True)

	_update_company_firm_fields(company_name, data)
	frappe.db.set_default("company", company_name)

	selected = _parse_selected_modules(data.get("selected_modules"))
	if selected is None:
		selected = sorted(DEFAULT_ENABLED_MODULES)

	profile_name = (data.get("module_profile_name") or DEFAULT_MODULE_PROFILE_NAME).strip()
	apply_to_users = bool(cint(data.get("apply_profile_to_users", 0)))

	saved_profile, allowed_modules, blocked_modules = _sync_module_profile(
		allowed_modules=selected,
		profile_name=profile_name,
		apply_to_users=apply_to_users,
	)
	_save_firm_defaults(data, allowed_modules=allowed_modules, profile_name=saved_profile)
	frappe.clear_cache()

	return {
		"status": "ok",
		"company": company_name,
		"module_profile": saved_profile,
		"allowed_count": len(allowed_modules),
		"blocked_count": len(blocked_modules),
	}

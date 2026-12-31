# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

"""API for the Exercice and Master Data Frappe UI islands under Organization."""

from __future__ import annotations

import json
from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate

from erpnext.custom_modules.organization.context import get_context
from erpnext.custom_modules.organization.doctype.convention_collective.convention_collective import (
	HEURES_PAR_JOUR,
)
from erpnext.custom_modules.organization.doctype.exercice.exercice import default_dates
from erpnext.custom_modules.organization.importing import IMPORT_ROLES


def _parse_payload(payload: str | dict) -> frappe._dict:
	if isinstance(payload, str):
		payload = json.loads(payload)
	if not isinstance(payload, dict):
		frappe.throw(_("Payload invalide."))
	return frappe._dict(payload)


def _can_import() -> bool:
	if frappe.session.user == "Administrator":
		return True
	return bool(set(frappe.get_roles(frappe.session.user)) & set(IMPORT_ROLES))


def _dt_perms(doctype: str) -> dict:
	return {
		"can_create": bool(frappe.has_permission(doctype, "create")),
		"can_write": bool(frappe.has_permission(doctype, "write")),
		"can_delete": bool(frappe.has_permission(doctype, "delete")),
		"can_import": _can_import(),
	}


# ── Exercice ──────────────────────────────────────────────────────────────────


@frappe.whitelist()
def get_exercice_context() -> dict:
	if not frappe.has_permission("Exercice", "read"):
		frappe.throw(_("Accès refusé aux exercices."), frappe.PermissionError)

	entreprises = frappe.get_list(
		"Entreprise",
		fields=["name", "code", "raison_sociale"],
		order_by="code asc",
		limit_page_length=0,
	)
	ctx = get_context() or {}
	return {
		"entreprises": entreprises,
		"active_entreprise": ctx.get("entreprise") or "",
		"permissions": _dt_perms("Exercice"),
	}


@frappe.whitelist()
def get_exercice_default_dates(entreprise: str, annee: int) -> dict:
	if not frappe.has_permission("Exercice", "read"):
		frappe.throw(_("Accès refusé aux exercices."), frappe.PermissionError)
	if not entreprise or not frappe.db.exists("Entreprise", entreprise):
		frappe.throw(_("Entreprise introuvable."))
	frappe.has_permission("Entreprise", "read", doc=entreprise, throw=True)
	yr = cint(annee) or date.today().year
	d_debut, d_fin = default_dates(entreprise, yr)
	return {
		"date_debut": d_debut.isoformat(),
		"date_fin": d_fin.isoformat(),
		"libelle": f"EX {yr}",
	}


@frappe.whitelist()
def list_exercices(
	search: str = "",
	entreprise: str = "all",
	status: str = "all",
) -> dict:
	if not frappe.has_permission("Exercice", "read"):
		frappe.throw(_("Accès refusé aux exercices."), frappe.PermissionError)

	filters: dict = {}
	if entreprise and entreprise != "all":
		filters["entreprise"] = entreprise
	if status in ("Ouvert", "Cloture"):
		filters["status"] = status

	all_rows = frappe.get_list(
		"Exercice",
		fields=["name", "entreprise", "annee", "libelle", "date_debut", "date_fin", "status"],
		order_by="date_debut desc, annee desc",
		limit_page_length=0,
	)

	ent_filter = entreprise if (entreprise and entreprise != "all") else None
	scoped_for_stats = [r for r in all_rows if not ent_filter or r.entreprise == ent_filter]

	q = (search or "").strip().lower()
	rows = []
	for r in scoped_for_stats:
		if status in ("Ouvert", "Cloture") and r.status != status:
			continue
		if q:
			hay = f"{r.name} {r.entreprise} {r.annee} {r.libelle or ''}".lower()
			if q not in hay:
				continue
		rows.append(
			{
				"name": r.name,
				"entreprise": r.entreprise,
				"annee": cint(r.annee),
				"libelle": r.libelle or f"EX {cint(r.annee)}",
				"date_debut": str(r.date_debut) if r.date_debut else "",
				"date_fin": str(r.date_fin) if r.date_fin else "",
				"status": r.status or "Ouvert",
			}
		)

	ent_names = {r.entreprise for r in all_rows if r.entreprise}
	ent_titles = {}
	if ent_names:
		for e in frappe.get_all(
			"Entreprise",
			filters={"name": ("in", list(ent_names))},
			fields=["name", "raison_sociale"],
		):
			ent_titles[e.name] = e.raison_sociale or e.name
	for r in rows:
		r["entreprise_label"] = ent_titles.get(r["entreprise"], r["entreprise"])

	ouvert_count = sum(1 for r in scoped_for_stats if (r.status or "Ouvert") == "Ouvert")
	cloture_count = sum(1 for r in scoped_for_stats if r.status == "Cloture")

	return {
		"rows": rows,
		"stats": {
			"total": len(scoped_for_stats),
			"ouvert": ouvert_count,
			"cloture": cloture_count,
			"entreprises": len({r.entreprise for r in scoped_for_stats if r.entreprise}),
		},
		"permissions": _dt_perms("Exercice"),
	}


@frappe.whitelist()
def get_exercice(name: str) -> dict:
	doc = frappe.get_doc("Exercice", name)
	doc.check_permission("read")
	raison = frappe.db.get_value("Entreprise", doc.entreprise, "raison_sociale") or doc.entreprise
	return {
		"doc": {
			"name": doc.name,
			"entreprise": doc.entreprise,
			"entreprise_label": raison,
			"annee": cint(doc.annee),
			"libelle": doc.libelle or f"EX {cint(doc.annee)}",
			"date_debut": str(doc.date_debut) if doc.date_debut else "",
			"date_fin": str(doc.date_fin) if doc.date_fin else "",
			"status": doc.status or "Ouvert",
		},
		"permissions": {
			"can_write": bool(doc.has_permission("write")),
			"can_delete": bool(doc.has_permission("delete")) and doc.status != "Cloture",
		},
	}


@frappe.whitelist(methods=["POST"])
def save_exercice(payload: str | dict, record_name: str | None = None) -> dict:
	data = _parse_payload(payload)
	status = cstr(data.get("status") or "Ouvert").strip()
	if status not in ("Ouvert", "Cloture"):
		frappe.throw(_("Statut invalide: {0}").format(status))

	date_debut = cstr(data.get("date_debut")).strip()
	date_fin = cstr(data.get("date_fin")).strip()
	if not date_debut or not date_fin:
		frappe.throw(_("Les dates de début et de fin sont obligatoires."))

	if not record_name:
		entreprise = cstr(data.get("entreprise")).strip()
		annee = cint(data.get("annee"))
		if not entreprise:
			frappe.throw(_("L'entreprise est obligatoire."))
		if annee <= 0:
			frappe.throw(_("L'année est obligatoire."))
		doc = frappe.get_doc(
			{
				"doctype": "Exercice",
				"entreprise": entreprise,
				"annee": annee,
				"date_debut": getdate(date_debut),
				"date_fin": getdate(date_fin),
				"status": status,
			}
		)
		doc.insert()
		return {"status": "ok", "name": doc.name}

	doc = frappe.get_doc("Exercice", record_name)
	doc.check_permission("write")
	doc.date_debut = getdate(date_debut)
	doc.date_fin = getdate(date_fin)
	doc.status = status
	doc.save()
	return {"status": "ok", "name": doc.name}


@frappe.whitelist(methods=["POST"])
def delete_exercice(name: str) -> dict:
	frappe.delete_doc("Exercice", name)
	return {"status": "ok"}


# ── Master Data (Forme Juridique, Convention Collective, Activite, Operation Tresorerie) ──

MASTER_DATA_DOCTYPES = {
	"Forme Juridique": {
		"fields": ["name", "forme_juridique_name", "code"],
		"order_by": "forme_juridique_name asc",
		"autoname_field": "forme_juridique_name",
	},
	"Convention Collective": {
		"fields": ["name", "code", "libelle", "nombre_jours", "nombre_heures", "droit_conge"],
		"order_by": "code asc",
		"autoname_field": "code",
	},
	"Activite": {
		"fields": ["name", "code", "libelle"],
		"order_by": "code asc",
		"autoname_field": "code",
	},
	"Operation Tresorerie": {
		"fields": ["name", "libelle", "categorie", "type_plan", "visible", "ordre"],
		"order_by": "categorie asc, ordre asc, libelle asc",
		"autoname_field": None,
	},
}


def _check_master_doctype(doctype: str) -> dict:
	cfg = MASTER_DATA_DOCTYPES.get(doctype)
	if not cfg:
		frappe.throw(_("DocType non supporté: {0}").format(doctype))
	return cfg


@frappe.whitelist()
def list_master_data(
	doctype: str,
	search: str = "",
	type_plan: str = "all",
	categorie: str = "all",
	visible: str = "all",
) -> dict:
	cfg = _check_master_doctype(doctype)
	if not frappe.has_permission(doctype, "read"):
		frappe.throw(_("Accès refusé à {0}.").format(doctype), frappe.PermissionError)

	all_rows = frappe.get_list(
		doctype,
		fields=cfg["fields"],
		order_by=cfg["order_by"],
		limit_page_length=0,
	)

	q = (search or "").strip().lower()
	stats: dict = {"total": len(all_rows)}

	if doctype == "Operation Tresorerie":
		tp_filter = type_plan if type_plan in ("Societe", "Personne Physique") else None
		tp_rows = [r for r in all_rows if not tp_filter or r.type_plan == tp_filter]
		stats = {
			"total": len(tp_rows),
			"Exploitation": sum(1 for r in tp_rows if r.categorie == "Exploitation"),
			"Investissement": sum(1 for r in tp_rows if r.categorie == "Investissement"),
			"Financement": sum(1 for r in tp_rows if r.categorie == "Financement"),
			"visible": sum(1 for r in tp_rows if cint(r.visible) == 1),
			"hidden": sum(1 for r in tp_rows if cint(r.visible) == 0),
		}
		rows = []
		for r in tp_rows:
			if categorie in ("Exploitation", "Investissement", "Financement") and r.categorie != categorie:
				continue
			if visible == "visible" and cint(r.visible) != 1:
				continue
			if visible == "hidden" and cint(r.visible) != 0:
				continue
			if q and q not in f"{r.name} {r.libelle or ''} {r.categorie or ''}".lower():
				continue
			rows.append(
				{
					"name": r.name,
					"libelle": r.libelle or "",
					"categorie": r.categorie or "Exploitation",
					"type_plan": r.type_plan or "Societe",
					"visible": cint(r.visible),
					"ordre": cint(r.ordre),
				}
			)
	else:
		rows = []
		for r in all_rows:
			if q:
				hay = " ".join(cstr(r.get(f) or "") for f in cfg["fields"]).lower()
				if q not in hay:
					continue
			row_dict = {f: r.get(f) for f in cfg["fields"]}
			if doctype == "Convention Collective":
				row_dict["nombre_jours"] = flt(r.get("nombre_jours"))
				row_dict["nombre_heures"] = flt(r.get("nombre_heures"))
				row_dict["droit_conge"] = flt(r.get("droit_conge"))
			rows.append(row_dict)

	return {
		"rows": rows,
		"stats": stats,
		"permissions": _dt_perms(doctype),
	}


@frappe.whitelist()
def get_master_data_record(doctype: str, name: str) -> dict:
	cfg = _check_master_doctype(doctype)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("read")
	out = {f: doc.get(f) for f in cfg["fields"]}
	if doctype == "Operation Tresorerie":
		out["visible"] = cint(doc.visible)
		out["ordre"] = cint(doc.ordre)
	elif doctype == "Convention Collective":
		out["nombre_jours"] = flt(doc.nombre_jours)
		out["nombre_heures"] = flt(doc.nombre_heures)
		out["droit_conge"] = flt(doc.droit_conge)
	return {
		"doc": out,
		"permissions": {
			"can_write": bool(doc.has_permission("write")),
			"can_delete": bool(doc.has_permission("delete")),
		},
	}


@frappe.whitelist(methods=["POST"])
def save_master_data_record(doctype: str, payload: str | dict, record_name: str | None = None) -> dict:
	cfg = _check_master_doctype(doctype)
	data = _parse_payload(payload)

	fields_data: dict = {}
	if doctype == "Forme Juridique":
		fj_name = cstr(data.get("forme_juridique_name")).strip()
		if not fj_name:
			frappe.throw(_("Le nom de la forme juridique est obligatoire."))
		fields_data = {
			"forme_juridique_name": fj_name,
			"code": cstr(data.get("code")).strip(),
		}
	elif doctype == "Convention Collective":
		code = cstr(data.get("code")).strip()
		libelle = cstr(data.get("libelle")).strip()
		if not code:
			frappe.throw(_("Le code est obligatoire."))
		if not libelle:
			frappe.throw(_("Le libellé est obligatoire."))
		jours = flt(data.get("nombre_jours"))
		droit = flt(data.get("droit_conge"))
		fields_data = {
			"code": code,
			"libelle": libelle,
			"nombre_jours": jours,
			"nombre_heures": jours * HEURES_PAR_JOUR,
			"droit_conge": droit,
		}
	elif doctype == "Activite":
		code = cstr(data.get("code")).strip()
		libelle = cstr(data.get("libelle")).strip()
		if not code:
			frappe.throw(_("Le code est obligatoire."))
		if not libelle:
			frappe.throw(_("Le libellé est obligatoire."))
		fields_data = {"code": code, "libelle": libelle}
	elif doctype == "Operation Tresorerie":
		libelle = cstr(data.get("libelle")).strip()
		categorie = cstr(data.get("categorie") or "Exploitation").strip()
		type_plan = cstr(data.get("type_plan") or "Societe").strip()
		if not libelle:
			frappe.throw(_("Le libellé est obligatoire."))
		if categorie not in ("Exploitation", "Investissement", "Financement"):
			frappe.throw(_("Catégorie invalide: {0}").format(categorie))
		if type_plan not in ("Societe", "Personne Physique"):
			frappe.throw(_("Type de plan invalide: {0}").format(type_plan))
		fields_data = {
			"libelle": libelle,
			"categorie": categorie,
			"type_plan": type_plan,
			"visible": cint(data.get("visible", 1)),
			"ordre": cint(data.get("ordre", 0)),
		}

	autoname_field = cfg["autoname_field"]

	if not record_name:
		if autoname_field:
			target_name = fields_data[autoname_field]
			if frappe.db.exists(doctype, target_name):
				frappe.throw(_("{0} « {1} » existe déjà.").format(_(doctype), frappe.bold(target_name)))
		doc = frappe.get_doc({"doctype": doctype, **fields_data})
		doc.insert()
		return {"status": "ok", "name": doc.name}

	doc = frappe.get_doc(doctype, record_name)
	doc.check_permission("write")

	if autoname_field:
		new_name = fields_data[autoname_field]
		if new_name != doc.name:
			if frappe.db.exists(doctype, new_name):
				frappe.throw(_("{0} « {1} » existe déjà.").format(_(doctype), frappe.bold(new_name)))
			frappe.rename_doc(doctype, doc.name, new_name, merge=False)
			doc = frappe.get_doc(doctype, new_name)

	for k, v in fields_data.items():
		doc.set(k, v)
	doc.save()
	return {"status": "ok", "name": doc.name}


@frappe.whitelist(methods=["POST"])
def delete_master_data_record(doctype: str, name: str) -> dict:
	_check_master_doctype(doctype)
	frappe.delete_doc(doctype, name)
	return {"status": "ok"}

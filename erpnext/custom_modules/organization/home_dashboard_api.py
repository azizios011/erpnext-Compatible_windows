# Copyright (c) 2026, Axeane Kompta and Contributors
# License: GNU General Public License v3. See license.txt

from typing import Any

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.custom_modules.organization.context import get_context

FACTURATION_STATUSES = ("Pending", "Processed", "Rejected")
ENTRY_STATUSES = ("Brouillon", "Comptabilise")
DECLARATION_STATUSES = ("Brouillon", "Cloture", "Depose")

FACTURATION_GROUPS = [
	{
		"key": "payable",
		"label": "Payable",
		"docs": [
			{"doctype": "Facture Achat", "label": "Facture Achat", "route": "/desk/facture-achat-view", "amount_field": "total_ttc", "amount_label": "TTC"},
			{"doctype": "RS Achat", "label": "RS Achat", "route": "/desk/rs-achat-view", "amount_field": "total_retenue", "amount_label": "RS"},
			{"doctype": "Releve Achat", "label": "Releve Achat", "route": "/desk/releve-achat-view", "amount_field": "total_ttc", "amount_label": "TTC"},
			{"doctype": "Lettre de Change", "label": "Lettre de Change", "route": "/desk/lettre-de-change-view", "amount_field": None, "amount_label": None},
		],
	},
	{
		"key": "receivable",
		"label": "Receivable",
		"docs": [
			{"doctype": "Facture Vente", "label": "Facture Vente", "route": "/desk/facture-vente-view", "amount_field": "total_ttc", "amount_label": "TTC"},
			{"doctype": "RS Vente", "label": "RS Vente", "route": "/desk/rs-vente-view", "amount_field": "total_retenue", "amount_label": "RS"},
			{"doctype": "Releve Vente", "label": "Releve Vente", "route": "/desk/releve-vente-view", "amount_field": "total_ttc", "amount_label": "TTC"},
		],
	},
	{
		"key": "treasury",
		"label": "Treasury",
		"docs": [
			{"doctype": "Releve Bancaire", "label": "Releve Bancaire", "route": "/desk/releve-bancaire-view", "amount_field": "total_debit", "amount_label": "Debit"},
			{"doctype": "Remise de Cheque", "label": "Remise de Cheque", "route": "/desk/remise-de-cheque-view", "amount_field": None, "amount_label": None},
			{"doctype": "Versement Espece", "label": "Versement Espece", "route": "/desk/versement-espece-view", "amount_field": None, "amount_label": None},
		],
	},
	{
		"key": "declaration",
		"label": "Declaration",
		"docs": [
			{"doctype": "Mensuelle", "label": "Mensuelle", "route": "/desk/mensuelle-view", "amount_field": None, "amount_label": None},
		],
	},
]

ENTRY_TYPES = [
	{"doctype": "Payable Transaction", "label": "Payable Transaction", "route": "/desk/payable", "amount_field": "total_debit", "statuses": ENTRY_STATUSES},
	{"doctype": "Receivable Transaction", "label": "Receivable Transaction", "route": "/desk/receivable", "amount_field": "total_debit", "statuses": ENTRY_STATUSES},
	{"doctype": "Treasury Transaction", "label": "Treasury Transaction", "route": "/desk/treasury", "amount_field": "total_debit", "statuses": ENTRY_STATUSES},
	{"doctype": "Declaration Transaction", "label": "Declaration Transaction", "route": "/desk/declaration", "amount_field": "total_rs", "statuses": DECLARATION_STATUSES},
]


def _blocked_modules() -> set[str]:
	try:
		return set(frappe.get_user().get_blocked_modules() or [])
	except Exception:
		return set()


def _ctx_where(has_ent: bool, has_ex: bool, entreprise: str, exercice: str, params: list[Any]) -> str:
	clauses = []
	if has_ent and entreprise:
		clauses.append("entreprise = %s")
		params.append(entreprise)
	if has_ex and exercice:
		clauses.append("exercice = %s")
		params.append(exercice)
	return (" WHERE " + " AND ".join(clauses)) if clauses else ""


def _status_stats(
	doctype: str,
	statuses: tuple[str, ...],
	amount_field: str | None,
	entreprise: str,
	exercice: str,
	has_ent: bool = True,
	has_ex: bool = True,
) -> dict[str, Any]:
	if not frappe.db.exists("DocType", doctype):
		return {"total": 0, "amount": 0.0, "by_status": {s: 0 for s in statuses}}

	table = f"`tab{doctype}`"
	params: list[Any] = []
	where = _ctx_where(has_ent, has_ex, entreprise, exercice, params)
	sum_expr = f"COALESCE(SUM(`{amount_field}`), 0)" if amount_field else "0"

	rows = frappe.db.sql(
		f"SELECT COALESCE(status, '') AS st, COUNT(*) AS cnt, {sum_expr} AS amt FROM {table}{where} GROUP BY COALESCE(status, '')",
		tuple(params),
		as_dict=True,
	)

	by_status = {s: 0 for s in statuses}
	total = 0
	amount = 0.0
	for row in rows:
		cnt = int(row.cnt or 0)
		total += cnt
		amount += flt(row.amt)
		if row.st in by_status:
			by_status[row.st] += cnt

	return {"total": total, "amount": round(amount, 3), "by_status": by_status}


def _simple_count(doctype: str, entreprise: str = "", exercice: str = "", has_ent: bool = False, has_ex: bool = False) -> int:
	if not frappe.db.exists("DocType", doctype):
		return 0
	filters: dict[str, Any] = {}
	if has_ent and entreprise:
		filters["entreprise"] = entreprise
	if has_ex and exercice:
		filters["exercice"] = exercice
	return int(frappe.db.count(doctype, filters=filters))


def _ecriture_stats(entreprise: str, exercice: str) -> dict[str, Any]:
	if not frappe.db.exists("DocType", "Ecriture Comptable"):
		return {"total": 0, "debit": 0.0, "credit": 0.0, "lettre": 0, "non_lettre": 0}
	params: list[Any] = []
	where = _ctx_where(True, True, entreprise, exercice, params)
	row = frappe.db.sql(
		f"""
		SELECT
			COUNT(*) AS total,
			COALESCE(SUM(debit), 0) AS debit,
			COALESCE(SUM(credit), 0) AS credit,
			SUM(CASE WHEN COALESCE(lettrage, '') != '' THEN 1 ELSE 0 END) AS lettre
		FROM `tabEcriture Comptable`{where}
		""",
		tuple(params),
		as_dict=True,
	)
	r = row[0] if row else frappe._dict()
	total = int(r.total or 0)
	lettre = int(r.lettre or 0)
	return {
		"total": total,
		"debit": round(flt(r.debit), 3),
		"credit": round(flt(r.credit), 3),
		"lettre": lettre,
		"non_lettre": max(0, total - lettre),
	}


def _solde_initial_stats(entreprise: str, exercice: str) -> dict[str, Any]:
	if not frappe.db.exists("DocType", "Solde Initial Banque"):
		return {"total": 0, "amount": 0.0}
	params: list[Any] = []
	where = _ctx_where(True, True, entreprise, exercice, params)
	row = frappe.db.sql(
		f"SELECT COUNT(*) AS total, COALESCE(SUM(solde_initial), 0) AS amount FROM `tabSolde Initial Banque`{where}",
		tuple(params),
		as_dict=True,
	)
	r = row[0] if row else frappe._dict()
	return {"total": int(r.total or 0), "amount": round(flt(r.amount), 3)}


def _build_facturation(entreprise: str, exercice: str) -> dict[str, Any]:
	groups = []
	total = pending = processed = rejected = 0
	for g in FACTURATION_GROUPS:
		docs = []
		g_total = g_pending = g_processed = g_rejected = 0
		for spec in g["docs"]:
			st = _status_stats(spec["doctype"], FACTURATION_STATUSES, spec["amount_field"], entreprise, exercice)
			p = st["by_status"]["Pending"]
			pr = st["by_status"]["Processed"]
			rj = st["by_status"]["Rejected"]
			docs.append(
				{
					"doctype": spec["doctype"],
					"label": _(spec["label"]),
					"route": spec["route"],
					"total": st["total"],
					"pending": p,
					"processed": pr,
					"rejected": rj,
					"amount": st["amount"],
					"amount_label": spec["amount_label"],
				}
			)
			g_total += st["total"]
			g_pending += p
			g_processed += pr
			g_rejected += rj
		groups.append(
			{
				"key": g["key"],
				"label": _(g["label"]),
				"total": g_total,
				"pending": g_pending,
				"processed": g_processed,
				"rejected": g_rejected,
				"docs": docs,
			}
		)
		total += g_total
		pending += g_pending
		processed += g_processed
		rejected += g_rejected

	return {
		"module": "Facturation",
		"title": _("Facturation"),
		"route": "/desk/facturation",
		"total": total,
		"pending": pending,
		"processed": processed,
		"rejected": rejected,
		"groups": groups,
		"quick_links": [
			{"label": _("Envoi Multiple"), "route": "/desk/envoi-multiple"},
			{"label": _("Payable Print Format"), "route": "/desk/payable-print-format"},
			{"label": _("Receivable Print Format"), "route": "/desk/receivable-print-format"},
			{"label": _("Treasury Print Format"), "route": "/desk/treasury-print-format"},
			{"label": _("Declaration Print Format"), "route": "/desk/declaration-print-format"},
		{"label": _("Reports Print Format"), "route": "/desk/reports-print-format"},
		],
	}


def _build_entries(entreprise: str, exercice: str, ecriture: dict[str, Any]) -> dict[str, Any]:
	items = []
	total = draft = posted = 0
	for spec in ENTRY_TYPES:
		st = _status_stats(spec["doctype"], spec["statuses"], spec["amount_field"], entreprise, exercice)
		d = st["by_status"].get("Brouillon", 0)
		p = st["by_status"].get("Comptabilise", 0) + st["by_status"].get("Cloture", 0) + st["by_status"].get("Depose", 0)
		items.append(
			{
				"doctype": spec["doctype"],
				"label": _(spec["label"]),
				"route": spec["route"],
				"total": st["total"],
				"draft": d,
				"posted": p,
				"amount": st["amount"],
				"by_status": st["by_status"],
			}
		)
		total += st["total"]
		draft += d
		posted += p

	return {
		"module": "Entries",
		"title": _("Entries"),
		"route": "/desk/entries",
		"total": total,
		"draft": draft,
		"posted": posted,
		"ecritures": ecriture,
		"items": items,
	}


def _build_bank(entreprise: str, exercice: str) -> dict[str, Any]:
	releve = _status_stats("Releve Bancaire", FACTURATION_STATUSES, "total_debit", entreprise, exercice)
	treasury = _status_stats("Treasury Transaction", ENTRY_STATUSES, "total_debit", entreprise, exercice)
	solde_init = _solde_initial_stats(entreprise, exercice)
	banques = _simple_count("Banque")

	return {
		"module": "Bank Reconciliation",
		"title": _("Bank Reconciliation"),
		"route": "/desk/bank-reconciliation",
		"releve_total": releve["total"],
		"releve_pending": releve["by_status"]["Pending"],
		"releve_processed": releve["by_status"]["Processed"],
		"treasury_total": treasury["total"],
		"treasury_draft": treasury["by_status"]["Brouillon"],
		"solde_initial_count": solde_init["total"],
		"solde_initial_amount": solde_init["amount"],
		"banques_count": banques,
		"links": [
			{"label": _("Rapprochement Manuel"), "route": "/desk/rapprochement-manuel", "desc": _("Manual bank statement matching")},
			{"label": _("Solde Initial Banque"), "route": "/desk/solde-initial-banque", "desc": _("Opening balances per bank account")},
			{"label": _("Bank Reconciliation Tool"), "route": "/desk/bank-reconciliation-tool", "desc": _("Automated clearance tool")},
			{"label": _("Bank Transaction Rule"), "route": "/desk/bank-transaction-rule", "desc": _("Auto-categorization rules")},
		],
	}


def _build_reports(entreprise: str, exercice: str, ecriture: dict[str, Any]) -> dict[str, Any]:
	lettrage = _status_stats("Lettrage Groupe", ("Lettre", "Partiel", "Delettre"), None, entreprise, exercice)
	decl = _status_stats("Declaration Transaction", DECLARATION_STATUSES, "total_rs", entreprise, exercice)

	return {
		"module": "Reports",
		"title": _("Reports"),
		"route": "/desk/reports",
		"ecritures_total": ecriture["total"],
		"ecritures_lettre": ecriture["lettre"],
		"ecritures_non_lettre": ecriture["non_lettre"],
		"lettrage_groups": lettrage["total"],
		"lettrage_by_status": lettrage["by_status"],
		"declarations_total": decl["total"],
		"declarations_depose": decl["by_status"].get("Depose", 0),
		"links": [
			{"label": _("Ledger Data"), "route": "/desk/ledger-data", "group": _("General")},
			{"label": _("Bilan"), "route": "/desk/bilan", "group": _("General")},
			{"label": _("Etat de Resultat"), "route": "/desk/etat-de-resultat", "group": _("General")},
			{"label": _("Journaux"), "route": "/desk/journaux", "group": _("General")},
			{"label": _("Lettrage"), "route": "/desk/lettrage", "group": _("General")},
			{"label": _("Bank Reconciliation Statement"), "route": "/desk/query-report/Bank Reconciliation Statement", "group": _("Bank")},
			{"label": _("Bank Clearance Summary"), "route": "/desk/query-report/Bank Clearance Summary", "group": _("Bank")},
			{"label": _("Mensuelle"), "route": "/desk/declaration-mensuelle", "group": _("Declaration")},
		],
	}


def _build_organization(entreprise: str) -> dict[str, Any]:
	ent_stats = _status_stats("Entreprise", ("En creation", "Creee"), None, "", "", has_ent=False, has_ex=False)
	ex_stats = _status_stats("Exercice", ("Ouvert", "Cloture"), None, entreprise, "", has_ent=True, has_ex=False)

	metrics = [
		{"label": _("Entreprises"), "count": ent_stats["total"], "route": "/desk/entreprise-view"},
		{"label": _("Exercices"), "count": ex_stats["total"], "route": "/desk/exercice-view"},
		{"label": _("Clients"), "count": _simple_count("Client"), "route": "/desk/client-view"},
		{"label": _("Suppliers"), "count": _simple_count("Fournisseur"), "route": "/desk/fournisseur-view"},
		{"label": _("Banks"), "count": _simple_count("Banque"), "route": "/desk/banque-view"},
		{"label": _("Modele de Taxe"), "count": _simple_count("Modele Taxe"), "route": "/desk/modele-taxe-view"},
		{"label": _("Chart of Account"), "count": _simple_count("Chart of Account", entreprise=entreprise, has_ent=True), "route": "/desk/plan-comptable"},
		{"label": _("Journal"), "count": _simple_count("Journal"), "route": "/desk/journal-view"},
		{"label": _("Journal Model"), "count": _simple_count("Journal Model"), "route": "/desk/journal-model-view"},
	]

	return {
		"module": "Organization",
		"title": _("Organization"),
		"route": "/desk/organization",
		"entreprises_total": ent_stats["total"],
		"entreprises_creee": ent_stats["by_status"]["Creee"],
		"exercices_total": ex_stats["total"],
		"exercices_ouvert": ex_stats["by_status"]["Ouvert"],
		"metrics": metrics,
		"tools": [
			{"label": _("Axeane Bridge (JWT)"), "route": "/desk/axeane-bridge-view"},
			{"label": _("Suppression des Ecritures"), "route": "/desk/suppression-ecritures-view"},
			{"label": _("Import Configuration"), "route": "/desk/import-configuration"},
			{"label": _("Forme Juridique"), "route": "/desk/forme-juridique-view"},
			{"label": _("Convention Collective"), "route": "/desk/convention-collective-view"},
			{"label": _("Activités"), "route": "/desk/activite-view"},
			{"label": _("Operations de Tresorerie"), "route": "/desk/operation-tresorerie-view"},
			{"label": _("Familles de declaration"), "route": "/desk/famille-declaration"},
			{"label": _("Rubriques de declaration"), "route": "/desk/rubrique-declaration"},
		],
	}


@frappe.whitelist()
def get_home_dashboard() -> dict[str, Any]:
	"""Return aggregated live dashboards for all visible ERPNext custom modules."""
	ctx = get_context()
	entreprise = ctx.get("entreprise") or ""
	exercice = ctx.get("exercice") or ""
	blocked = _blocked_modules()

	ecriture = _ecriture_stats(entreprise, exercice) if ({"Entries", "Reports"} - blocked) else {"total": 0, "debit": 0.0, "credit": 0.0, "lettre": 0, "non_lettre": 0}

	modules: list[dict[str, Any]] = []
	if "Facturation" not in blocked:
		modules.append(_build_facturation(entreprise, exercice))
	if "Entries" not in blocked:
		modules.append(_build_entries(entreprise, exercice, ecriture))
	if "Bank Reconciliation" not in blocked:
		modules.append(_build_bank(entreprise, exercice))
	if "Reports" not in blocked:
		modules.append(_build_reports(entreprise, exercice, ecriture))
	if "Organization" not in blocked:
		modules.append(_build_organization(entreprise))

	return {
		"context": {
			"has_context": bool(ctx.get("has_context")),
			"entreprise": entreprise,
			"entreprise_label": ctx.get("entreprise_label") or "",
			"exercice": exercice,
			"exercice_label": ctx.get("exercice_label") or "",
		},
		"modules": modules,
	}

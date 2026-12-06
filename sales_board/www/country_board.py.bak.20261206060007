import json
import urllib.parse

import frappe
from frappe.utils import flt, get_first_day, getdate, today

from sales_board.utils.data import (aggregate, check_access, fetch_orders, fetch_spend, finish, pct,
	reporting_currency, settings, won_statuses)

SHADES = ["#4A2D5C", "#7E5A94", "#A98CBC", "#8E7A9C", "#C6A8D6", "#D9CBE3", "#E8DEEE"]


def crm_link(country, date_field, fd, td, statuses=None):
	"""A CRM Order list filtered the same way the bar was built, so a click lands on the orders behind it."""
	f = {date_field: ["between", [str(fd), str(td)]]}
	if country and country != "Not captured":
		f["country"] = country
	if statuses:
		f["status"] = ["in", list(statuses)]
	parts = []
	for k, v in f.items():
		val = json.dumps(v) if isinstance(v, list) else str(v)
		parts.append(f"{k}={urllib.parse.quote(val)}")
	return "/app/crm-order?" + "&".join(parts)


def workspace_link():
	"""Route back to the Sales Board workspace, whatever it ended up being named."""
	for flt in ({"label": "Sales Board"}, {"name": "Sales Board"}, {"module": "Sales Board", "public": 1}):
		ws = frappe.db.get_value("Workspace", flt, "name")
		if ws:
			return "/app/" + ws.strip().lower().replace(" ", "-")
	return None


def get_context(context):
	"""Country performance at a glance: volume, value and the two delivery rates."""
	check_access()
	context.no_cache = 1
	f = frappe._dict(frappe.form_dict)

	companies = [c.name for c in frappe.get_all("Company", fields=["name"], order_by="name")]
	company = f.get("company") or frappe.defaults.get_user_default("Company") or (companies[0] if companies else None)
	fd = getdate(f.get("from_date") or get_first_day(getdate(today())))
	td = getdate(f.get("to_date") or today())
	if fd > td:
		fd, td = td, fd

	s = settings()
	cur = reporting_currency(company, s)
	cohort, revenue = fetch_orders(company, fd, td, None, s)
	rows = aggregate(cohort, revenue, key=lambda r: r.country_label, label=lambda r: r.country_label,
		attr=lambda r: r.get("local_currency") or cur)

	total_rev = sum(r.rev_value for r in revenue)
	spend, local = {}, {}
	for e in fetch_spend(fd, td):
		spend[e.country_label] = spend.get(e.country_label, 0.0) + flt(e.amount_spent)
	for r in revenue:
		lc = r.get("local_currency")
		if lc and lc != cur:
			local.setdefault(r.country_label, {})
			local[r.country_label][lc] = local[r.country_label].get(lc, 0.0) + flt(r.get("local_total"))

	looked = 0
	for r in cohort:
		if r.get("fx_source") in ("lookup", "missing"):
			looked += 1

	won = won_statuses(s)
	for x in rows:
		x.spend = spend.get(x.key, 0.0)
		x.link_generated = crm_link(x.key, "order_date", fd, td)
		x.link_delivered = crm_link(x.key, "actual_delivery_date", fd, td, won)
		finish(x, total_rev)
		x.delivery_actual = pct(x.deliveries, x.valid)
		x.delivery_ordered = x.conversion
		x.local = ", ".join(f"{c} {v:,.0f}" for c, v in sorted((local.get(x.key) or {}).items()))
	rows.sort(key=lambda x: -x.revenue)
	for i, x in enumerate(rows):
		x.shade = SHADES[i % len(SHADES)]

	tot = frappe._dict(
		valid=sum(x.valid for x in rows), orders=sum(x.orders for x in rows),
		delivered=sum(x.delivered for x in rows), deliveries=sum(x.deliveries for x in rows),
		units=sum(x.units for x in rows), revenue=sum(x.revenue for x in rows),
		spend=sum(x.spend for x in rows), open_value=sum(x.open_value for x in rows))
	tot.delivery_actual = pct(tot.deliveries, tot.valid)
	tot.delivery_ordered = pct(tot.delivered, tot.valid)
	tot.aov = tot.revenue / tot.deliveries if tot.deliveries else 0

	max_rev = max([x.revenue for x in rows] or [0]) or 1
	max_ord = max([max(x.valid, x.deliveries) for x in rows] or [0]) or 1
	for x in rows:
		x.w_rev = round(x.revenue / max_rev * 100, 1)
		x.w_gen = round(x.valid / max_ord * 100, 1)
		x.w_del = round(x.deliveries / max_ord * 100, 1)

	# revenue share as a donut: cumulative arc offsets on a circumference of 100
	seg, run = [], 0.0
	for x in rows:
		share = (x.revenue / tot.revenue * 100) if tot.revenue else 0
		seg.append(frappe._dict(label=x.label, shade=x.shade, share=share, offset=run))
		run += share

	context.update(dict(rows=rows, tot=tot, seg=seg, cur=cur, company=company, companies=companies,
		from_date=fd, to_date=td, looked=looked, single=len(rows) < 2, back_url=workspace_link(),
		symbol=frappe.db.get_value("Currency", cur, "symbol") or cur))

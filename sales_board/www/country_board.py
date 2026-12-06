import json
import urllib.parse

import frappe
from frappe.utils import add_days, date_diff, flt, get_first_day, getdate, today

from sales_board.utils.data import (UNASSIGNED, aggregate, check_access, fetch_orders, fetch_spend, finish,
	pct, reporting_currency, settings, won_statuses)

SHADES = ["#4A2D5C", "#7E5A94", "#A98CBC", "#8E7A9C", "#C6A8D6", "#D9CBE3", "#E8DEEE"]

# the order value waterfall, outermost cost first
COST_PARTS = (
	("discount_per", "Discounts", "#E0D6E8"),
	("fee_per", "Agent fee", "#C9B9D5"),
	("other_per", "Other deductions", "#B6A2C4"),
	("acq_per", "Acquisition", "#8E7A9C"),
)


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
	for flt_ in ({"label": "Sales Board"}, {"name": "Sales Board"}, {"module": "Sales Board", "public": 1}):
		ws = frappe.db.get_value("Workspace", flt_, "name")
		if ws:
			return "/app/" + ws.strip().lower().replace(" ", "-")
	return None


def change(now, before):
	"""Percentage change, or None when there is nothing to compare against."""
	if before in (None, 0):
		return None
	return (flt(now) - flt(before)) / abs(flt(before)) * 100.0


def points(now, before):
	"""Movement in percentage points, for figures that are already percentages."""
	if before is None:
		return None
	return flt(now) - flt(before)


def extras(revenue):
	"""Per country figures that are not in the standard aggregate: order-to-delivery days and agent spread."""
	out = {}
	for r in revenue:
		x = out.setdefault(r.country_label, frappe._dict(days=0, n=0, agents={}, deliveries=0))
		x.deliveries += 1
		if r.actual_delivery_date and r.order_day:
			d = date_diff(getdate(r.actual_delivery_date), r.order_day)
			if d >= 0:
				x.days += d
				x.n += 1
		x.agents[r.agent_label] = x.agents.get(r.agent_label, 0) + 1
	for x in out.values():
		x.days_order = round(x.days / x.n, 1) if x.n else None
		named = {a: n for a, n in x.agents.items() if a != UNASSIGNED}
		x.agents_active = len(named)
		if named:
			top = max(named, key=named.get)
			x.top_agent, x.top_agent_share = top, pct(named[top], x.deliveries)
		else:
			x.top_agent, x.top_agent_share = None, None
	return out


def period(company, fd, td, s, cur, won):
	"""Everything the page needs for one date window, so the prior period runs through the same code."""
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

	ex = extras(revenue)
	for x in rows:
		x.spend = spend.get(x.key, 0.0)
		finish(x, total_rev)
		x.link_generated = crm_link(x.key, "order_date", fd, td)
		x.link_delivered = crm_link(x.key, "actual_delivery_date", fd, td, won)
		x.delivery_actual = pct(x.deliveries, x.valid)
		x.delivery_ordered = x.conversion
		x.local = ", ".join(f"{c} {v:,.0f}" for c, v in sorted((local.get(x.key) or {}).items()))

		e = ex.get(x.key) or frappe._dict()
		x.days_order = e.get("days_order")
		x.days_dispatch = x.avg_days
		x.agents_active = e.get("agents_active") or 0
		x.top_agent = e.get("top_agent")
		x.top_agent_share = e.get("top_agent_share")

		# where each order's value goes, per delivered order, before product cost
		n = x.deliveries or 0
		x.gross_per = x.gross / n if n else 0.0
		x.discount_per = x.discount / n if n else 0.0
		x.fee_per = x.fees / n if n else 0.0
		x.other_per = x.other_exp / n if n else 0.0
		x.acq_per = flt(x.cpa)
		x.contribution_per = x.gross_per - x.discount_per - x.fee_per - x.other_per - x.acq_per
		x.contribution_total = x.contribution_per * n
		x.contribution_margin = pct(x.contribution_per, x.gross_per)
		x.cpa_gap = (flt(x.cpa) - flt(x.cpl)) if (x.cpa and x.cpl) else None

		# cash actually in hand against revenue recognised
		x.collected = x.net_collected
		x.collected_pct = pct(x.net_collected, x.revenue)

	rows.sort(key=lambda x: -x.revenue)

	tot = frappe._dict(valid=0, orders=0, delivered=0, deliveries=0, units=0, revenue=0.0, gross=0.0,
		spend=0.0, open_value=0.0, fees=0.0, discount=0.0, other_exp=0.0, net_collected=0.0,
		outstanding_value=0.0, days=0.0, days_n=0)
	for x in rows:
		for f in ("valid", "orders", "delivered", "deliveries", "units", "revenue", "gross", "spend",
			"open_value", "fees", "discount", "other_exp", "net_collected", "outstanding_value"):
			tot[f] += flt(x[f])
		if x.days_order is not None:
			tot.days += x.days_order * x.deliveries
			tot.days_n += x.deliveries
	tot.delivery_actual = pct(tot.deliveries, tot.valid)
	tot.delivery_ordered = pct(tot.delivered, tot.valid)
	tot.aov = tot.revenue / tot.deliveries if tot.deliveries else 0
	tot.cpl = tot.spend / tot.valid if tot.spend and tot.valid else None
	tot.cpa = tot.spend / tot.delivered if tot.spend and tot.delivered else None
	tot.cpa_gap = (tot.cpa - tot.cpl) if (tot.cpa and tot.cpl) else None
	tot.days_order = round(tot.days / tot.days_n, 1) if tot.days_n else None
	tot.collected = tot.net_collected
	tot.collected_pct = pct(tot.net_collected, tot.revenue)
	n = tot.deliveries or 0
	tot.gross_per = tot.gross / n if n else 0.0
	tot.contribution_per = ((tot.gross - tot.discount - tot.fees - tot.other_exp - tot.spend) / n) if n else 0.0
	tot.contribution_total = tot.contribution_per * n
	tot.contribution_margin = pct(tot.contribution_per, tot.gross_per)
	return rows, tot, total_rev


def get_context(context):
	"""Country performance at a glance: volume, value, delivery, unit economics and cash."""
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
	won = won_statuses(s)
	rows, tot, total_rev = period(company, fd, td, s, cur, won)

	# the same number of days immediately before this window
	span = date_diff(td, fd) + 1
	ptd = add_days(fd, -1)
	pfd = add_days(ptd, -(span - 1))
	# the comparison doubles the work, so it can be switched off on a very large window
	compare = str(f.get("compare", "1")) != "0"
	if compare:
		prows, ptot, _ = period(company, pfd, ptd, s, cur, won)
	else:
		prows, ptot = [], frappe._dict()
	prev = {x.key: x for x in prows}

	for x in rows:
		p = prev.get(x.key) if compare else None
		x.prev = p
		x.d_revenue = change(x.revenue, p.revenue) if p else None
		x.d_deliveries = change(x.deliveries, p.deliveries) if p else None
		x.d_delivery_actual = points(x.delivery_actual, p.delivery_actual) if p else None
		x.d_contribution = change(x.contribution_per, p.contribution_per) if p else None
		x.d_cpa = change(x.cpa, p.cpa) if (p and x.cpa and p.cpa) else None
		x.d_days = (x.days_order - p.days_order) if (p and x.days_order is not None
			and p.days_order is not None) else None
		x.new_market = 1 if (compare and not p) else 0

	for fld in ("valid", "deliveries", "units", "revenue", "contribution_per"):
		tot["d_" + fld] = change(tot[fld], ptot.get(fld)) if compare else None
	tot.d_delivery_actual = points(tot.delivery_actual, ptot.get("delivery_actual")) if compare else None
	tot.d_delivery_ordered = points(tot.delivery_ordered, ptot.get("delivery_ordered")) if compare else None
	tot.d_contribution = tot.d_contribution_per

	for i, x in enumerate(rows):
		x.shade = SHADES[i % len(SHADES)]

	max_rev = max([x.revenue for x in rows] or [0]) or 1
	max_ord = max([max(x.valid, x.deliveries) for x in rows] or [0]) or 1
	max_days = max([x.days_order or 0 for x in rows] or [0]) or 1
	for x in rows:
		x.w_rev = round(x.revenue / max_rev * 100, 1)
		x.w_gen = round(x.valid / max_ord * 100, 1)
		x.w_del = round(x.deliveries / max_ord * 100, 1)
		x.w_days = round((x.days_order or 0) / max_days * 100, 1)
		# the waterfall: each cost as a share of the order's gross value
		base = x.gross_per or 1
		x.parts, used = [], 0.0
		for field, label, colour in COST_PARTS:
			w = max(min(flt(x[field]) / base * 100.0, 100.0 - used), 0.0)
			used += w
			x.parts.append(frappe._dict(label=label, colour=colour, w=round(w, 2), value=flt(x[field])))
		x.w_contribution = round(max(100.0 - used, 0.0), 2)
		x.negative = 1 if x.contribution_per < 0 else 0

	seg, run = [], 0.0
	for x in rows:
		share = (x.revenue / tot.revenue * 100) if tot.revenue else 0
		seg.append(frappe._dict(label=x.label, shade=x.shade, share=share, offset=run))
		run += share

	context.update(dict(rows=rows, tot=tot, seg=seg, cur=cur, company=company, companies=companies,
		from_date=fd, to_date=td, prev_from=pfd, prev_to=ptd, single=len(rows) < 2, compare=compare,
		back_url=workspace_link(), cost_parts=COST_PARTS,
		symbol=frappe.db.get_value("Currency", cur, "symbol") or cur))

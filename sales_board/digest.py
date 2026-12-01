"""Daily, weekly and monthly Sales Board emails for MDs and brand managers.

Every figure comes from the same data layer as the Sales Board reports (utils/data.py), so the emails and
the reports always agree:
  Sales            revenue recognised: orders delivered in the period (net of discounts if set)
  Genuine orders   orders placed in the period, duplicates excluded
  Delivery rate    delivered / genuine for orders placed in the window shown
  Ad spend         Marketing Spend in the period (all companies on the site; brand via the product)
Brand is the CRM Order brand, else the brand linked to the order's cost centre, else the cost centre's
name, else the brand of the product.

Nothing is sent until "Send Sales Board emails" is ticked in Sales Board Settings.

Preview without sending:
  bench --site <site> execute sales_board.digest.preview --kwargs "{'kind': 'Daily'}"
"""
import frappe
from frappe.utils import (add_days, add_months, cint, date_diff, flt, get_first_day, get_last_day, get_url,
	get_url_to_form, getdate, now_datetime)

from sales_board import digest_html as H
from sales_board.utils.data import (OPEN_STAGES, UNASSIGNED, aggregate, fetch_orders, fetch_spend, marketer_name, mkey,
	pct, pkey, settings, summary, total_row)

SUBSCRIBER = "Sales Board Email Subscriber"
NO_BRAND = "No brand"
KINDS = ("Daily", "Weekly", "Monthly")
LAST_SENT = {"Daily": "digest_last_daily", "Weekly": "digest_last_weekly", "Monthly": "digest_last_monthly"}
AGE_BUCKETS = [(0, 2, "0 to 2 days"), (3, 7, "3 to 7 days"), (8, 30, "8 to 30 days"), (31, 10 ** 6, "Over 30 days")]


# ---------------------------------------------------------------- brands

def brand_maps():
	m = frappe._dict(cc={}, cc_name={}, prod={})
	if frappe.db.exists("DocType", "Brand") and frappe.db.has_column("Brand", "custom_cost_center"):
		for b in frappe.db.sql("""select name, custom_cost_center from `tabBrand`
			where ifnull(custom_cost_center, '') != ''""", as_dict=True):
			m.cc[b.custom_cost_center] = b.name
	for c in frappe.db.sql("select name, cost_center_name from `tabCost Center` where is_group = 0", as_dict=True):
		m.cc_name[c.name] = c.cost_center_name or c.name
	if frappe.db.exists("DocType", "Product") and frappe.db.has_column("Product", "brand"):
		for p in frappe.db.sql("select name, brand from `tabProduct` where ifnull(brand, '') != ''", as_dict=True):
			m.prod[pkey(p.name)] = p.brand
	return m


def brand_of(r, m):
	cc = r.get("cost_center")
	return (r.get("brand") or m.cc.get(cc) or m.cc_name.get(cc) or m.prod.get(pkey(r.get("requested_category")))
		or NO_BRAND)


def tag(rows, m, brands=None):
	for r in rows:
		r.brand_label = brand_of(r, m)
	return [r for r in rows if r.brand_label in brands] if brands else rows


def tag_spend(rows, m, brands=None):
	for e in rows:
		e.brand_label = m.prod.get(pkey(e.product_category)) or NO_BRAND
	return [e for e in rows if e.brand_label in brands] if brands else rows


# ---------------------------------------------------------------- loading

def load(company, fd, td, s, m, brands=None):
	cohort, revenue = fetch_orders(company, fd, td, None, s)
	cohort, revenue = tag(cohort, m, brands), tag(revenue, m, brands)
	spend = tag_spend(fetch_spend(fd, td), m, brands)
	sm = summary(cohort, revenue)
	tot = total_row(aggregate(cohort, revenue, key=lambda r: "all", label=lambda r: "All"), sm.revenue)
	p = frappe._dict(fd=getdate(fd), td=getdate(td), cohort=cohort, revenue=revenue, spend=spend, sm=sm, tot=tot,
		spend_total=sum(flt(e.amount_spent) for e in spend))
	cos = flt(s.cost_of_sales_pct) / 100.0
	p.cogs = sm.revenue * cos
	p.left = sm.revenue - p.cogs - tot.fees - tot.other_exp - p.spend_total
	return p


def recent(company, asof, s, m, brands=None):
	"""The last 90 days: open pipeline, cash not yet remitted and the rolling delivery rate."""
	cohort, revenue = fetch_orders(company, add_days(asof, -89), asof, None, s)
	return frappe._dict(cohort=tag(cohort, m, brands), revenue=tag(revenue, m, brands))


def rate_between(cohort, fd, td):
	rows = [r for r in cohort if r.valid and r.order_day and fd <= r.order_day <= td]
	return pct(sum(r.won for r in rows), len(rows))


def matured(asof):
	"""Orders placed 1 to 3 weeks before asof: old enough to have mostly resolved, so periods compare fairly."""
	return add_days(asof, -20), add_days(asof, -7)


def success_by(rec, asof, key):
	"""Delivery success (delivered / dispatched) per key, for matured orders."""
	fd, td = matured(asof)
	out = {}
	for r in rec.cohort:
		if not r.valid or not r.dispatched or not r.order_day or not (fd <= r.order_day <= td):
			continue
		g = out.setdefault(key(r), [0, 0])
		g[0] += r.won
		g[1] += 1
	return {k: pct(a, b) for k, (a, b) in out.items()}


def unremitted(rec, asof, grace=2):
	"""Agents holding cash for orders delivered more than `grace` days ago."""
	cutoff = add_days(asof, -grace)
	out = {}
	for r in rec.revenue:
		if r.coll_state != "Not collected" or not r.recog_date or r.recog_date > getdate(cutoff):
			continue
		g = out.setdefault(r.agent, frappe._dict(key=r.agent, label=r.agent_label, value=0.0, orders=0, oldest=0))
		g.value += r.order_total
		g.orders += 1
		g.oldest = max(g.oldest, date_diff(asof, r.recog_date))
	return sorted(out.values(), key=lambda g: -g.value)


def pipeline(rec, asof):
	out = [frappe._dict(label=l, lo=lo, hi=hi, orders=0, value=0.0) for lo, hi, l in AGE_BUCKETS]
	for r in rec.cohort:
		if not r.valid or r.stage not in OPEN_STAGES or not r.order_day:
			continue
		age = date_diff(asof, r.order_day)
		for b in out:
			if b.lo <= age <= b.hi:
				b.orders += 1
				b.value += r.order_total
				break
	return out


def stock_cover(company, s):
	"""Units on hand and days of stock per product name (matched to Item code or Item name)."""
	from sales_board.utils.inventory import item_names, sales_rate
	days = cint(s.get("cover_lookback_days") or 30)
	qty = {r.item_code: flt(r.qty) for r in frappe.db.sql("""select b.item_code, sum(b.actual_qty) as qty
		from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse
		where w.company = %s and ifnull(w.warehouse_type, '') != 'Transit' group by b.item_code""", company, as_dict=True)}
	daily = {}
	for (item, _wh), (units, _cost) in sales_rate(company, getdate(now_datetime()), days).items():
		daily[item] = daily.get(item, 0) + units
	names = item_names(list(set(qty) | set(daily)))
	out = {}
	for item in set(qty) | set(daily):
		q, d = qty.get(item, 0), daily.get(item, 0)
		val = frappe._dict(qty=q, daily=d, days=(q / d if d > 0 else None))
		for k in {pkey(item), pkey(names.get(item))}:
			if k and k not in out:
				out[k] = val
	return out


# ---------------------------------------------------------------- shared pieces

def fmt_date(d, fmt="%a %d %b"):
	d = getdate(d)
	return d.strftime(fmt.replace("%d", str(d.day)))


def spend_by(spend, key):
	out = {}
	for e in spend:
		k = key(e)
		out[k] = out.get(k, 0) + flt(e.amount_spent)
	return out


def tiles(cur, prev, rate_now, rate_prev, rate_label, kind, owed=()):
	sm, psm = cur.sm, prev.sm
	cpd = cur.spend_total / sm.deliveries if sm.deliveries else 0
	pcpd = prev.spend_total / psm.deliveries if psm.deliveries else 0
	out = [
		dict(label="Sales", value=H.money(sm.revenue), **_chg(sm.revenue, psm.revenue)),
		dict(label="Orders delivered", value=H.num(sm.deliveries), **_chg(sm.deliveries, psm.deliveries)),
		dict(label="Genuine orders in", value=H.num(sm.valid), **_chg(sm.valid, psm.valid)),
		dict(label=rate_label, value=H.pct_text(rate_now), **(_chg(rate_now, rate_prev, points=True)
			if rate_prev is not None else {"note": "rises as open orders close", "colour": H.MUTED})),
	]
	if kind == "Daily":
		out += [dict(label="Ad spend", value=H.money(cur.spend_total),
				note=(f"{H.money(cpd, False)} per delivery" if cpd else "none logged"),
				colour=H.MUTED if cur.spend_total else H.BAD),
			dict(label="Cash held by agents", value=H.money(sum(g.value for g in owed)),
				note=(f"over 2 days, {len(owed)} agent{'s' if len(owed) != 1 else ''}" if owed else "all remitted"),
				colour=H.BAD if owed else H.GOOD)]
	elif kind == "Weekly":
		out += [dict(label="Ad spend", value=H.money(cur.spend_total), **_chg(cur.spend_total, prev.spend_total, False)),
			dict(label="Cost per delivery", value=H.money(cpd, False) if cpd else "n/a", **_chg(cpd, pcpd, False))]
	else:
		out += [dict(label="Ad spend", value=H.money(cur.spend_total), **_chg(cur.spend_total, prev.spend_total, False)),
			dict(label="Left after delivery and ads", value=H.money(cur.left), **_chg(cur.left, prev.left))]
	return out


def _chg(cur, prev, good_when_up=True, points=False):
	t, c = H.change(cur, prev, good_when_up, points)
	return {"note": t or "", "colour": c}


def attention_items(cur, rec_unremitted, cover, products, stuck, rate_now, rate_prev, missing_spend, s):
	items = []
	if rec_unremitted:
		g = rec_unremitted[0]
		more = len(rec_unremitted) - 1
		items.append(f"<b>{H.e(g.label)}</b> has held {H.e(H.money(g.value, False))} for {g.orders} delivered "
			f"order{'s' if g.orders != 1 else ''}, the oldest {g.oldest} days ago."
			+ (f" {more} other agent{'s' if more != 1 else ''} also owe cash." if more > 0 else ""))
	low = []
	for x in products:
		c = cover.get(pkey(x.key))
		if c and c.days is not None and c.days < flt(s.get("understock_days") or 5) and x.revenue > 0:
			low.append((x, c))
	if low:
		x, c = sorted(low, key=lambda t: -t[0].revenue)[0]
		items.append(f"<b>{H.e(x.label)}</b> has {c.days:.0f} days of stock left ({H.e(H.num(c.qty))} units)."
			+ (f" {len(low) - 1} more product{'s' if len(low) > 2 else ''} below {cint(s.get('understock_days') or 5)} days."
				if len(low) > 1 else ""))
	if missing_spend:
		items.append(f"<b>{len(missing_spend)} media buyer{'s' if len(missing_spend) != 1 else ''}</b> had orders but "
			f"logged no ad spend ({H.e(', '.join(missing_spend[:3]))}), so cost per order is understated.")
	if stuck and stuck.orders:
		items.append(f"<b>{H.e(H.num(stuck.orders))} genuine orders</b> worth {H.e(H.money(stuck.value))} have waited "
			f"more than 7 days without being delivered or cancelled.")
	if rate_prev is not None and rate_now < rate_prev - 3:
		items.append(f"<b>Delivery rate fell</b> to {H.pct_text(rate_now)} from {H.pct_text(rate_prev)}.")
	return items[:3]


def data_health(company, asof, rec, s, m, brands):
	"""Score out of 100 and the reasons points were lost."""
	reasons, score = [], 100
	week = [r for r in rec.cohort if r.order_day and r.order_day >= getdate(add_days(asof, -6))]
	spend = tag_spend(fetch_spend(add_days(asof, -6), asof), m, brands)
	days_with_orders = {r.order_day for r in week}
	days_with_spend = {getdate(e.spend_date) for e in spend}
	missing = len([d for d in days_with_orders if d not in days_with_spend])
	if missing:
		score -= min(28, 4 * missing)
		reasons.append(f"no ad spend logged on {missing} of the last 7 days")
	dup = pct(sum(1 - r.valid for r in week), len(week))
	if dup >= 5:
		score -= min(20, int(dup / 2))
		reasons.append(f"{dup:.0f}% of last week's orders were duplicates")
	delivered = [r for r in rec.revenue if r.recog_date and r.recog_date >= getdate(add_days(asof, -6))]
	no_date = pct(sum(cint(r.missing_delivery_date) for r in delivered), len(delivered))
	if no_date >= 5:
		score -= min(15, int(no_date / 2))
		reasons.append(f"{no_date:.0f}% of deliveries have no delivery date")
	valid = [r for r in rec.cohort if r.valid]
	old_open = pct(sum(1 for r in valid if r.stage in OPEN_STAGES and date_diff(asof, r.order_day) > 30), len(valid))
	if old_open >= 2:
		score -= min(20, int(old_open))
		reasons.append(f"{old_open:.0f}% of orders are open after 30 days")
	month_rev = sum(r.order_total for r in rec.revenue if r.recog_date and r.recog_date >= getdate(add_days(asof, -29)))
	owed = sum(g.value for g in unremitted(rec, asof))
	owed_pct = pct(owed, month_rev)
	if owed_pct >= 2:
		score -= min(20, int(owed_pct * 2))
		reasons.append(f"{H.money(owed)} delivered but not remitted after 2 days")
	return max(score, 0), reasons


# ---------------------------------------------------------------- tables

def brand_block(cur, prev, accent, monthly=False, success=None):
	rows = aggregate(cur.cohort, cur.revenue, key=lambda r: r.brand_label, label=lambda r: r.brand_label)
	if len(rows) < 2:
		return ""
	prev_rev = {x.key: x.revenue for x in aggregate(prev.cohort, prev.revenue, key=lambda r: r.brand_label,
		label=lambda r: r.brand_label)}
	spend = spend_by(cur.spend, lambda e: e.brand_label)
	rows.sort(key=lambda x: -x.revenue)
	total = sum(x.revenue for x in rows) or 1
	shades = [accent, H.PALE, "#D9CBE3", "#8E7A9C", "#E8DEEE"]
	colour = {x.key: shades[i % len(shades)] for i, x in enumerate(rows)}
	bar = H.split_bar([(x.revenue / total * 100, colour[x.key]) for x in rows])
	cos = 1 - (flt(settings().cost_of_sales_pct) / 100.0)
	body = []
	for x in rows:
		sp = spend.get(x.key, 0)
		t, c = H.change(x.revenue, prev_rev.get(x.key, 0))
		if monthly:
			left = x.revenue * cos - x.fees - x.other_exp - sp
			body.append([{"text": x.label, "swatch": colour[x.key]}, H.money(x.revenue), {"text": t or "", "colour": c},
				H.money(sp), f"{x.revenue / sp:.1f}x" if sp else "n/a", H.money(left)])
		else:
			body.append([{"text": x.label, "swatch": colour[x.key]}, H.money(x.revenue), {"text": t or "", "colour": c},
				H.num(x.deliveries), H.pct_text((success or {}).get(x.key, 0)), H.money(sp)])
	heads = (["Brand", "Sales", "Change", "Ad spend", "Sales per ₦1 of ads", "Left after delivery and ads"] if monthly
		else ["Brand", "Sales", "Change", "Delivered", "Delivery success", "Ad spend"])
	note = "Ad spend is matched to a brand through the product it was logged against." if any(
		k == NO_BRAND for k in spend) else None
	if not monthly:
		note = ((note + " ") if note else "") + "Delivery success is for orders 1 to 3 weeks old."
	return H.table("By brand", None, heads, body, note=note, shaded=True, pre=bar)


def product_block(cur, prev, cover, m, kind, limit=8):
	rows = aggregate(cur.cohort, cur.revenue, key=lambda r: r.requested_category or "Not captured",
		label=lambda r: r.requested_category or "Not captured")
	rows = [x for x in rows if x.revenue or x.deliveries]
	prev_rev = {x.key: x.revenue for x in aggregate(prev.cohort, prev.revenue,
		key=lambda r: r.requested_category or "Not captured", label=lambda r: r.requested_category or "Not captured")}
	rows.sort(key=lambda x: -x.revenue)
	total = sum(x.revenue for x in rows) or 1
	spend = spend_by(cur.spend, lambda e: pkey(e.product_category))
	shown, rest = rows[:limit], rows[limit:]
	body, under = [], flt(settings().get("understock_days") or 5)
	for x in shown:
		t, c = H.change(x.revenue, prev_rev.get(x.key, 0))
		brand = m.prod.get(pkey(x.key))
		cv = cover.get(pkey(x.key))
		days = ({"text": "n/a"} if not cv or cv.days is None else
			{"text": f"{cv.days:.0f}", "colour": H.BAD if cv.days < under else None, "bold": cv.days < under})
		name = {"text": x.label, "sub": brand} if brand else x.label
		if kind == "Monthly":
			sp = spend.get(pkey(x.key), 0)
			body.append([name, H.money(x.revenue), f"{x.revenue / total * 100:.0f}%", {"text": t or "", "colour": c},
				H.num(x.units), f"{x.revenue / sp:.1f}x" if sp else "n/a"])
		elif kind == "Weekly":
			body.append([name, H.money(x.revenue), {"text": t or "", "colour": c}, H.num(x.units), days])
		else:
			body.append([name, H.num(x.units), H.money(x.revenue), {"text": t or "", "colour": c}])
	if rest:
		r_rev = sum(x.revenue for x in rest)
		r_prev = sum(prev_rev.get(x.key, 0) for x in rest)
		t, c = H.change(r_rev, r_prev)
		units = sum(x.units for x in rest)
		other = {"text": f"{len(rest)} other products"}
		if kind == "Monthly":
			body.append([other, H.money(r_rev), f"{r_rev / total * 100:.0f}%", {"text": t or "", "colour": c}, H.num(units), ""])
		elif kind == "Weekly":
			body.append([other, H.money(r_rev), {"text": t or "", "colour": c}, H.num(units), ""])
		else:
			body.append([other, H.num(units), H.money(r_rev), {"text": t or "", "colour": c}])
	if kind == "Monthly":
		return H.table("Product performance", None, ["Product", "Sales", "Share", "Change", "Units",
			"Sales per ₦1 of ads"], body, note="Sales per ₦1 of ads uses ad spend logged against each product.")
	if kind == "Weekly":
		return H.table("Product performance", None, ["Product", "Sales", "Change", "Units", "Days of stock"], body,
			note="Days of stock = units on hand ÷ average daily sales over the last "
				f"{cint(settings().get('cover_lookback_days') or 30)} days.")
	return H.table("Products", None, ["Product", "Units", "Sales", "Change"], body)


def closer_block(cur, kind, s):
	rows = [x for x in aggregate(cur.cohort, cur.revenue, key=lambda r: r.credit_closer, label=lambda r: r.credit_closer_label)
		if x.key not in (UNASSIGNED, None, "")]
	if kind == "Daily":
		rows.sort(key=lambda x: (-x.deliveries, -x.upsell_value))
		body = [[x.label, H.num(x.deliveries), H.money(x.revenue), H.money(x.upsell_value, False)] for x in rows[:5]]
		return H.table("Top closers yesterday", None, ["Closer", "Delivered", "Sales", "Upsell"], body)
	need = max(10, cint(s.min_closer_orders or 100) // (4 if kind == "Weekly" else 1))
	eligible = [x for x in rows if x.valid >= need]
	rows.sort(key=lambda x: (-x.deliveries, -x.conversion))
	body = [[x.label, H.num(x.deliveries), H.pct_text(x.conversion), H.money(x.upsell_value, False)] for x in rows[:5]]
	if eligible:
		low = min(eligible, key=lambda x: x.conversion)
		if low.key not in {x.key for x in rows[:5]}:
			body.append([{"text": f"Lowest: {low.label}", "colour": H.BAD}, H.num(low.deliveries),
				{"text": H.pct_text(low.conversion), "colour": H.BAD}, H.money(low.upsell_value, False)])
	title = "Closers of the week" if kind == "Weekly" else "Closers of the month"
	return H.table(title, None, ["Closer", "Delivered", "Conversion", "Upsell"], body,
		note=f"Conversion = delivered ÷ genuine orders they handled. Lowest is among closers with {need}+ orders.")


def agent_block(cur, owed, kind, success=None):
	rows = [x for x in aggregate(cur.cohort, cur.revenue, key=lambda r: r.agent, label=lambda r: r.agent_label)
		if x.key not in (UNASSIGNED, None, "")]
	owed_by = {g.key: g for g in owed}
	rows.sort(key=lambda x: -x.deliveries)
	shown = rows[:5]
	keys = {x.key for x in shown}
	for g in owed[:2]:
		if g.key not in keys:
			x = next((r for r in rows if r.key == g.key), None)
			if x:
				shown.append(x)
	body = []
	for x in shown:
		g = owed_by.get(x.key)
		cash = ({"text": f"{H.money(g.value, False)} ({g.oldest}d)", "colour": H.BAD, "bold": True} if g else "₦0")
		name = {"text": x.label, "colour": H.BAD} if g else x.label
		body.append([name, H.num(x.deliveries), H.pct_text((success or {}).get(x.key, 0)), cash])
	title = "Delivery agents" if kind == "Daily" else ("Delivery agents of the week" if kind == "Weekly"
		else "Delivery agents of the month")
	return H.table(title, None, ["Agent", "Delivered", "Delivery success", "Unremitted"], body,
		note="Delivery success = delivered ÷ dispatched, for orders 1 to 3 weeks old. Unremitted = cash for orders "
			"delivered more than 2 days ago and not yet remitted, with the oldest in days.")


def marketer_block(cur, kind):
	rows = aggregate(cur.cohort, cur.revenue, key=lambda r: mkey(r.marketer), label=lambda r: r.marketer_label)
	spend = spend_by(cur.spend, lambda e: mkey(e.digital_marketer))
	labels = {x.key: x.label for x in rows}
	for k in spend:
		if k not in labels:
			labels[k] = marketer_name(k)
	by = {x.key: x for x in rows}
	keys = [k for k in set(by) | set(spend) if k not in (mkey(UNASSIGNED), "")]
	keys.sort(key=lambda k: -(spend.get(k, 0) + (by[k].delivered_value if k in by else 0)))
	body, missing = [], []
	for k in keys[:6]:
		x, sp = by.get(k), spend.get(k, 0)
		valid = x.valid if x else 0
		if valid and not sp:
			missing.append(labels[k])
		sp_cell = H.money(sp, False) if sp else {"text": "not logged" if valid else "₦0", "colour": H.BAD if valid else None}
		if kind == "Daily":
			body.append([labels[k], sp_cell, H.num(valid), H.money(sp / valid, False) if sp and valid else "n/a"])
		else:
			d = x.delivered if x else 0
			body.append([labels[k], sp_cell, H.num(valid), H.num(d), H.money(sp / d, False) if sp and d else "n/a"])
	for k in keys[6:]:
		x = by.get(k)
		if x and x.valid and not spend.get(k):
			missing.append(labels[k])
	heads = (["Media buyer", "Ad spend", "Genuine leads", "Cost per lead"] if kind == "Daily"
		else ["Media buyer", "Ad spend", "Genuine leads", "Delivered", "Cost per delivery"])
	note = None if kind == "Daily" else ("Delivered counts this period's leads that have been delivered so far; "
		"it rises as open orders convert.")
	return H.table("Media buyers", None, heads, body, note=note), missing


# ---------------------------------------------------------------- the three emails

def scope_label(company, brands):
	return ", ".join(brands) if brands else company


def build(kind, company, asof=None, brands=None, settings_url="#"):
	"""Return (subject, html_body, attachments) for one company and brand filter."""
	s = settings()
	m = brand_maps()
	brands = tuple(brands or ())
	today_ = getdate(asof) if asof else getdate(now_datetime())
	accent = s.get("digest_accent") or "#4A2D5C"
	label = scope_label(company, brands)
	if kind == "Daily":
		td = add_days(today_, -1)
		fd, pfd, ptd = td, add_days(td, -7), add_days(td, -7)
	elif kind == "Weekly":
		td = add_days(today_, -(today_.weekday() + 1))
		fd, pfd, ptd = add_days(td, -6), add_days(td, -13), add_days(td, -7)
	else:
		td = add_days(get_first_day(today_), -1)
		fd = get_first_day(td)
		pfd, ptd = get_first_day(add_months(fd, -1)), add_days(fd, -1)
	cur, prev = load(company, fd, td, s, m, brands), load(company, pfd, ptd, s, m, brands)
	rec = recent(company, td, s, m, brands)
	owed = unremitted(rec, td)
	cover = stock_cover(company, s)
	pipe = pipeline(rec, td)
	stuck = frappe._dict(orders=sum(b.orders for b in pipe if b.lo >= 8), value=sum(b.value for b in pipe if b.lo >= 8))
	if kind == "Monthly":
		rate_now, rate_prev = rate_between(cur.cohort, fd, td), None
		rate_label = f"Delivery rate, {fd.strftime('%B')}'s orders"
	else:
		mf, mt = matured(td)
		rate_now = rate_between(rec.cohort, mf, mt)
		rate_prev = rate_between(rec.cohort, add_days(mf, -7 if kind == "Daily" else -14),
			add_days(mt, -7 if kind == "Daily" else -14))
		rate_label = "Delivery rate, orders 1 to 3 weeks old"
	products = aggregate(cur.cohort, cur.revenue, key=lambda r: r.requested_category or "Not captured",
		label=lambda r: r.requested_category or "Not captured")
	mk_block, missing = marketer_block(cur, kind)
	bsucc = success_by(rec, td, lambda r: r.brand_label)
	asucc = success_by(rec, td, lambda r: r.agent)
	blocks = [H.tiles(tiles(cur, prev, rate_now, rate_prev, rate_label, kind, owed)),
		H.attention(attention_items(cur, owed, cover, products, stuck, rate_now, rate_prev, missing, s))]
	sm = cur.sm
	if kind == "Daily":
		mtd_from = get_first_day(td)
		mtd = load(company, mtd_from, td, s, m, brands)
		lm_from = get_first_day(add_months(mtd_from, -1))
		lm_to = min(add_days(lm_from, td.day - 1), get_last_day(lm_from))
		lm = load(company, lm_from, lm_to, s, m, brands)
		t, _c = H.change(mtd.sm.revenue, lm.sm.revenue)
		intro = f"{H.money(mtd.sm.revenue)} sold" + (f", {t.replace('▲', 'up').replace('▼', 'down')} on "
			f"{lm_from.strftime('%B')} at the same point." if t and "%" in t else ".")
		blocks.append(H.compare_bars(f"{td.strftime('%B')} so far", H.e(intro), [
			(td.strftime("%B"), mtd.sm.revenue, H.money(mtd.sm.revenue), True),
			(lm_from.strftime("%B"), lm.sm.revenue, H.money(lm.sm.revenue), False)], accent))
		blocks += [brand_block(cur, prev, accent, success=bsucc), product_block(cur, prev, cover, m, kind), closer_block(cur, kind, s),
			agent_block(cur, owed, kind, asucc), mk_block]
		headline = f"Yesterday you sold {H.money(sm.revenue)} from {H.num(sm.deliveries)} deliveries"
		sub = f"{fmt_date(td, '%A %d %B %Y')}, compared with {fmt_date(pfd, '%A %d %B')}"
		subject = f"{label}, {fmt_date(td)}: {H.money(sm.revenue)} from {H.num(sm.deliveries)} deliveries"
	elif kind == "Weekly":
		by_day = {}
		for r in cur.revenue:
			if r.recog_date:
				by_day[r.recog_date] = by_day.get(r.recog_date, 0) + r.rev_value
		days = [add_days(fd, i) for i in range(7)]
		best = max(days, key=lambda d: by_day.get(d, 0))
		worst = min(days, key=lambda d: by_day.get(d, 0))
		blocks.append(H.column_bars("Sales by day", H.e(f"Best day {best.strftime('%A')}, weakest {worst.strftime('%A')}."),
			[(d.strftime("%a"), by_day.get(d, 0), H.money(by_day.get(d, 0)), d == best) for d in days], accent))
		blocks.append(brand_block(cur, prev, accent, success=bsucc))
		total_open = sum(b.orders for b in pipe)
		blocks.append(H.table("Where orders are stuck", H.e(
			f"{H.num(total_open)} genuine orders from the last 90 days are not yet delivered or cancelled. "
			f"{H.num(stuck.orders)} of them are over a week old."), ["Waiting", "Orders", "Value"],
			[[{"text": b.label, "colour": H.BAD if b.lo > 30 else None}, H.num(b.orders), H.money(b.value)] for b in pipe]))
		blocks += [closer_block(cur, kind, s), agent_block(cur, owed, kind, asucc), product_block(cur, prev, cover, m, kind), mk_block]
		t, _c = H.change(sm.revenue, prev.sm.revenue)
		headline = f"{H.money(sm.revenue)} sold this week" + (f", {t.replace('▲', 'up').replace('▼', 'down')}" if t and "%" in t
			else "")
		sub = f"{fmt_date(fd, '%A %d %B')} to {fmt_date(td, '%A %d %B %Y')}, compared with the week before"
		subject = f"{label}, week of {fmt_date(fd, '%d %b')} to {fmt_date(td, '%d %b')}: {H.money(sm.revenue)} sales"
	else:
		trend = []
		for i in range(5, -1, -1):
			mf = get_first_day(add_months(fd, -i))
			trend.append((mf, cur.sm.revenue if i == 0 else load(company, mf, get_last_day(mf), s, m, brands).sm.revenue))
		best = max(trend, key=lambda t: t[1])
		blocks.append(H.column_bars("Six month trend", H.e(f"Best month of the six: {best[0].strftime('%B')}."),
			[(mf.strftime("%b"), v, H.money(v), mf == fd) for mf, v in trend], accent))
		cos_pct = flt(s.cost_of_sales_pct)
		money_rows = [
			["Sales", H.money(sm.revenue), H.money(prev.sm.revenue)],
			[f"Cost of goods (at {cos_pct:.0f}% of sales)", H.money(cur.cogs), H.money(prev.cogs)],
			["Delivery fees and charges", H.money(cur.tot.fees + cur.tot.other_exp), H.money(prev.tot.fees + prev.tot.other_exp)],
			["Ad spend", H.money(cur.spend_total), H.money(prev.spend_total)],
			[{"text": "Left after delivery and ads", "bold": True}, {"text": H.money(cur.left), "bold": True},
				{"text": H.money(prev.left), "bold": True}],
		]
		blocks.append(H.table("Where the money went", None, ["", fd.strftime("%B"), pfd.strftime("%B")], money_rows,
			note="Salaries, rent and other overheads are not in this view."))
		blocks += [brand_block(cur, prev, accent, monthly=True), product_block(cur, prev, cover, m, kind)]
		c = cur.cohort
		orders, valid = len(c), sum(r.valid for r in c)
		lost = sum(1 for r in c if r.stage in ("Failed after dispatch", "Lost before dispatch", "Reversed after delivery"))
		still = sum(1 for r in c if r.stage in OPEN_STAGES)
		blocks.append(H.table("Order funnel", H.e(f"Orders placed in {fd.strftime('%B')} and where they stand today."),
			["", "Orders", "Share"], [
				["Logged in the CRM", H.num(orders), "100%"],
				["Duplicates", H.num(orders - valid), f"{pct(orders - valid, orders):.0f}%"],
				["Genuine", H.num(valid), f"{pct(valid, orders):.0f}%"],
				["Delivered", H.num(sm.delivered), f"{pct(sm.delivered, valid):.0f}% of genuine"],
				["Cancelled, rejected or returned", H.num(lost), f"{pct(lost, valid):.0f}% of genuine"],
				[{"text": "Still open", "colour": H.BAD}, H.num(still),
					{"text": f"{pct(still, valid):.0f}% of genuine", "colour": H.BAD, "bold": True}]], shaded=True))
		blocks += [closer_block(cur, kind, s), agent_block(cur, owed, kind, asucc), mk_block]
		stars = stars_of(cur, s)
		if stars:
			blocks.append(H.cards(f"Stars of {fd.strftime('%B')}", stars))
		headline = f"{fd.strftime('%B')}: {H.money(sm.revenue)} in sales and {H.money(cur.left)} left after delivery and ads"
		sub = f"{fmt_date(fd, '%d %B')} to {fmt_date(td, '%d %B %Y')}, compared with {pfd.strftime('%B')}"
		subject = f"{label}, {fd.strftime('%B %Y')}: {H.money(sm.revenue)} sales"
	attachments = []
	if kind == "Monthly" and not brands:
		att = pack_attachment(company, fd)
		if att:
			attachments.append(att)
			blocks.append(H.attachment(att["fname"], "Full monthly pack: every Sales Board and Inventory Board report."))
	blocks.append(H.button("Open Sales Board", get_url("/app/sales-board"), accent))
	score, reasons = data_health(company, td, rec, s, m, brands)
	blocks.append(H.health(score, reasons, get_url("/app/sales-board-settings")))
	hour = cint(s.get("digest_hour") or 7)
	footer = (f"You receive this as a Sales Board subscriber for {company}"
		f"{' (' + ', '.join(brands) + ')' if brands else ', all brands'}. Daily at {hour}:00, weekly on Mondays, "
		f"monthly on day {cint(s.snapshot_day or 3)}.")
	html = H.render(dict(subject_line=subject, accent=accent, preheader=headline, header=(
		f"{kind} report, {label}", headline, sub), blocks=[b for b in blocks if b], footer=footer, settings_url=settings_url))
	return subject, html, attachments


def stars_of(cur, s):
	out = []
	closers = [x for x in aggregate(cur.cohort, cur.revenue, key=lambda r: r.credit_closer,
		label=lambda r: r.credit_closer_label) if x.key not in (UNASSIGNED, None, "")]
	if closers:
		x = max(closers, key=lambda x: x.deliveries)
		out.append(("Closer", x.label, f"{H.num(x.deliveries)} delivered, {x.conversion:.0f}% conversion"))
	agents = [x for x in aggregate(cur.cohort, cur.revenue, key=lambda r: r.agent, label=lambda r: r.agent_label)
		if x.key not in (UNASSIGNED, None, "") and x.dispatched >= cint(s.min_agent_orders or 50)]
	if agents:
		x = max(agents, key=lambda x: x.success)
		out.append(("Delivery agent", x.label, f"{x.success:.0f}% delivery success"))
	rows = aggregate(cur.cohort, cur.revenue, key=lambda r: mkey(r.marketer), label=lambda r: r.marketer_label)
	spend = spend_by(cur.spend, lambda e: mkey(e.digital_marketer))
	best = [(spend[x.key] / x.delivered, x) for x in rows if spend.get(x.key) and x.delivered >= 10]
	if best:
		cpd, x = min(best, key=lambda t: t[0])
		out.append(("Media buyer", x.label, f"{H.money(cpd, False)} per delivery"))
	return out


def pack_attachment(company, period_start):
	name = frappe.db.get_value("Sales Board Pack", {"company": company, "period_start": period_start}, "pack_file")
	if not name:
		return None
	f = frappe.db.get_value("File", {"file_url": name}, "name")
	if not f:
		return None
	doc = frappe.get_doc("File", f)
	return {"fname": doc.file_name, "fcontent": doc.get_content()}


# ---------------------------------------------------------------- sending

def companies_with_orders():
	return [c for c in frappe.get_all("Company", pluck="name") if frappe.db.count("CRM Order", {"company": c})]


def sender():
	s = settings()
	acc = frappe.db.get_value("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "email_id")
	name = s.get("digest_sender_name") or "Sales Board"
	return f"{name} <{acc}>" if acc else None


def subscriber_brands(name):
	return tuple(sorted(frappe.get_all("Sales Board Subscriber Brand",
		filters={"parent": name, "parenttype": SUBSCRIBER}, pluck="brand")))


def send_kind(kind, asof=None, users=None):
	"""Send one kind of email to every subscriber who wants it (or only to `users`)."""
	filters = {"enabled": 1, kind.lower(): 1}
	if users:
		filters = {"user": ["in", list(users)]}
	subs = frappe.get_all(SUBSCRIBER, filters=filters, fields=["name", "user", "company"])
	if not subs:
		return 0
	all_companies = companies_with_orders()
	built, sent, frm = {}, 0, sender()
	for sub in subs:
		email = frappe.db.get_value("User", {"name": sub.user, "enabled": 1}, "email")
		if not email:
			continue
		brands = subscriber_brands(sub.name)
		for company in ([sub.company] if sub.company else all_companies):
			key = (company, brands)
			try:
				if key not in built:
					built[key] = build(kind, company, asof, brands)
				subject, html, att = built[key]
				html = html.replace('href="#"', f'href="{get_url_to_form(SUBSCRIBER, sub.name)}"')
				frappe.sendmail(recipients=[email], sender=frm, subject=subject, message=html, attachments=att or None,
					reference_doctype=SUBSCRIBER, reference_name=sub.name, add_unsubscribe_link=0,
					now=bool(users))
				sent += 1
			except Exception:
				frappe.log_error(title=f"Sales Board {kind} email: {company} / {sub.user}")
	return sent


def hourly():
	"""Scheduler: sends each email once, at or after the configured hour."""
	if not frappe.db.exists("DocType", "CRM Order"):
		return
	s = settings()
	if not cint(s.get("digest_enabled")):
		return
	now = now_datetime()
	if now.hour < cint(s.get("digest_hour") or 7):
		return
	d = getdate(now)
	due = ["Daily"]
	if d.weekday() == 0:
		due.append("Weekly")
	if d.day == cint(s.snapshot_day or 3):
		due.append("Monthly")
	for kind in due:
		field = LAST_SENT[kind]
		if str(frappe.db.get_single_value("Sales Board Settings", field) or "") == str(d):
			continue
		frappe.db.set_single_value("Sales Board Settings", field, d)
		frappe.db.commit()
		send_kind(kind, d)
		frappe.db.commit()


@frappe.whitelist()
def send_test(kind="Daily", user=None):
	"""Send one email now to yourself (or to `user`), using their subscription's brand filter if they have one."""
	frappe.only_for(["Management", "System Manager"])
	if kind not in KINDS:
		frappe.throw("Kind must be Daily, Weekly or Monthly.")
	user = user or frappe.session.user
	if not frappe.db.exists(SUBSCRIBER, {"user": user}):
		frappe.get_doc({"doctype": SUBSCRIBER, "user": user, "enabled": 0}).insert(ignore_permissions=True)
	n = send_kind(kind, users=[user])
	return f"{n} {kind.lower()} email(s) sent to {frappe.db.get_value('User', user, 'email')}"


def preview(kind="Daily", company=None, brand=None, asof=None, path=None):
	"""Write an email to a file to look at it without sending.

	bench --site <site> execute sales_board.digest.preview --kwargs "{'kind': 'Weekly'}"
	"""
	company = company or (companies_with_orders() or [None])[0]
	subject, html, att = build(kind, company, asof, (brand,) if brand else None)
	path = path or f"/tmp/sales_board_{kind.lower()}.html"
	with open(path, "w") as fh:
		fh.write(H.wrap_page(subject, html))
	return f"{subject}\nSaved to {path}" + (f" (with {att[0]['fname']})" if att else "")

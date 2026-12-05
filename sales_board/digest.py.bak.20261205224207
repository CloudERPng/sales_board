"""Daily, weekly and monthly Sales Board emails for MDs and brand managers.

Every figure comes from the same data layer as the Sales Board reports (utils/data.py), so the emails and
the reports always agree:
  Sales            revenue recognised: orders delivered in the period (net of discounts if set)
  Genuine orders   orders placed in the period, duplicates excluded
  Delivery rate    delivered / genuine for orders placed in the window shown
  Ad spend         Marketing Spend in the period (all companies on the site; brand via the product)
Brand is the CRM Order brand, else the brand linked to the order's cost centre, else the cost centre's
name, else the brand of the product. Country is the CRM Order country, else the company's country.
Money is converted into one reporting currency (Sales Board Settings, default the first company's currency):
the order's own conversion rate when it converts into that currency, else the site's Currency Exchange rate.
A subscriber with no company gets one email covering every company and country.

Nothing is sent until "Send Sales Board emails" is ticked in Sales Board Settings.

Preview without sending (kind: Daily, Weekly, Monthly or Stock):
  bench --site <site> execute sales_board.digest.preview --kwargs "{'kind': 'Daily'}"
"""
import frappe
from frappe.utils import (add_days, add_months, cint, date_diff, flt, get_first_day, get_last_day, get_url,
	get_url_to_form, getdate, now_datetime)

from sales_board import digest_html as H
from sales_board.utils.data import (OPEN_STAGES, UNASSIGNED, aggregate, fetch_orders, marketer_name, mkey, pct, pkey,
	settings, summary, total_row)

SUBSCRIBER = "Sales Board Email Subscriber"
NO_BRAND = "No brand"
KINDS = ("Daily", "Weekly", "Monthly", "Stock")
LAST_SENT = {"Daily": "digest_last_daily", "Weekly": "digest_last_weekly", "Monthly": "digest_last_monthly",
	"Stock": "digest_last_stock"}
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


def make_scope(companies, brands=None, countries=None, s=None):
	"""Everything a build needs to know about who the email covers and in which currency."""
	s = s or settings()
	info = {c.name: c for c in frappe.get_all("Company", filters={"name": ["in", list(companies)]},
		fields=["name", "country", "default_currency"])}
	cur = s.get("digest_currency") or (info.get(companies[0]) or frappe._dict()).default_currency or "NGN"
	sc = frappe._dict(companies=list(companies), brands=tuple(brands or ()), countries=tuple(countries or ()),
		info=info, cur=cur, maps=brand_maps(), rates={}, missing_rates=set())
	sc.symbol = frappe.db.get_value("Currency", cur, "symbol") or cur
	H.set_currency(sc.symbol, cur)
	return sc


def fx(sc, from_cur, on_date):
	"""Rate from `from_cur` into the reporting currency, cached by month."""
	if not from_cur or from_cur == sc.cur:
		return 1.0
	d = getdate(on_date or now_datetime())
	key = (from_cur, d.year, d.month)
	if key not in sc.rates:
		rate = 0.0
		try:
			from erpnext.setup.utils import get_exchange_rate
			rate = flt(get_exchange_rate(from_cur, sc.cur, d))
		except Exception:
			rate = 0.0
		if not rate:
			rate = flt(frappe.db.get_value("Currency Exchange", {"from_currency": from_cur, "to_currency": sc.cur},
				"exchange_rate", order_by="date desc"))
		if not rate:
			sc.missing_rates.add(from_cur)
			rate = 1.0
		sc.rates[key] = rate
	return sc.rates[key]


MONEY_FIELDS = ("order_total", "rev_value", "upsell_value", "cross_sell_value", "fee", "discount", "other_exp",
	"net_collected")


def tag(rows, sc):
	"""Brand, country and currency conversion for each order; then the subscriber's brand and country filter."""
	out = []
	for r in rows:
		r.brand_label = brand_of(r, sc.maps)
		comp = sc.info.get(r.company) or frappe._dict()
		r.country_label = r.get("country") or comp.country or "Not captured"
		cur = r.get("currency") or comp.default_currency or sc.cur
		if cur == sc.cur:
			rate = 1.0
		elif r.get("default_currency") == sc.cur and flt(r.get("conversion_rate")) > 0:
			rate = flt(r.conversion_rate)
		else:
			rate = fx(sc, cur, r.order_day)
		r.local_currency, r.local_total = cur, flt(r.order_total)
		if rate != 1.0:
			for f in MONEY_FIELDS:
				if r.get(f):
					r[f] = flt(r[f]) * rate
		if sc.brands and r.brand_label not in sc.brands:
			continue
		if sc.countries and r.country_label not in sc.countries:
			continue
		out.append(r)
	return out


def spend_rows(fd, td, sc):
	"""Marketing Spend with brand (via product) and country. Amounts are entered in naira."""
	if not frappe.db.exists("DocType", "Marketing Spend"):
		return []
	country = "country" if frappe.db.has_column("Marketing Spend", "country") else "NULL as country"
	rows = frappe.db.sql(f"""select spend_date, digital_marketer, product_category, amount_spent, {country}
		from `tabMarketing Spend` where spend_date between %(fd)s and %(td)s""",
		{"fd": getdate(fd), "td": getdate(td)}, as_dict=True)
	out = []
	for e in rows:
		e.brand_label = sc.maps.prod.get(pkey(e.product_category)) or NO_BRAND
		e.country_label = e.country or "Not captured"
		e.amount_spent = flt(e.amount_spent) * fx(sc, "NGN", e.spend_date)
		if sc.brands and e.brand_label not in sc.brands:
			continue
		if sc.countries and e.country_label not in sc.countries:
			continue
		out.append(e)
	return out


def orders(sc, fd, td, s):
	cohort, revenue = [], []
	for c in sc.companies:
		co, rv = fetch_orders(c, fd, td, None, s)
		cohort += tag(co, sc)
		revenue += tag(rv, sc)
	return cohort, revenue


# ---------------------------------------------------------------- loading

def load(sc, fd, td, s):
	cohort, revenue = orders(sc, fd, td, s)
	spend = spend_rows(fd, td, sc)
	sm = summary(cohort, revenue)
	tot = total_row(aggregate(cohort, revenue, key=lambda r: "all", label=lambda r: "All"), sm.revenue)
	p = frappe._dict(fd=getdate(fd), td=getdate(td), cohort=cohort, revenue=revenue, spend=spend, sm=sm, tot=tot,
		spend_total=sum(flt(e.amount_spent) for e in spend))
	cos = flt(s.cost_of_sales_pct) / 100.0
	p.cogs = sm.revenue * cos
	p.left = sm.revenue - p.cogs - tot.fees - tot.other_exp - p.spend_total
	return p


def recent(sc, asof, s):
	"""The last 90 days: open pipeline, cash not yet remitted and the rolling delivery rate."""
	cohort, revenue = orders(sc, add_days(asof, -89), asof, s)
	return frappe._dict(cohort=cohort, revenue=revenue)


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


def stock_cover(sc, s):
	"""Units on hand and days of stock per product name (matched to Item code or Item name), all companies in scope."""
	from sales_board.utils.inventory import item_names, sales_rate
	days = cint(s.get("cover_lookback_days") or 30)
	qty, daily = {}, {}
	for company in sc.companies:
		for r in frappe.db.sql("""select b.item_code, sum(b.actual_qty) as qty
			from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse
			where w.company = %s and ifnull(w.warehouse_type, '') != 'Transit' group by b.item_code""", company, as_dict=True):
			qty[r.item_code] = qty.get(r.item_code, 0) + flt(r.qty)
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


def data_health(sc, asof, rec, s):
	"""Score out of 100 and the reasons points were lost."""
	reasons, score = [], 100
	week = [r for r in rec.cohort if r.order_day and r.order_day >= getdate(add_days(asof, -6))]
	spend = spend_rows(add_days(asof, -6), asof, sc)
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


def country_block(cur, prev, accent, success=None, monthly=False):
	rows = aggregate(cur.cohort, cur.revenue, key=lambda r: r.country_label, label=lambda r: r.country_label)
	if len(rows) < 2:
		return ""
	prev_rev = {x.key: x.revenue for x in aggregate(prev.cohort, prev.revenue, key=lambda r: r.country_label,
		label=lambda r: r.country_label)}
	local = {}
	for r in cur.revenue:
		if r.local_currency:
			k = (r.country_label, r.local_currency)
			local[k] = local.get(k, 0) + r.local_total
	spend = spend_by(cur.spend, lambda e: e.country_label)
	rows.sort(key=lambda x: -x.revenue)
	total = sum(x.revenue for x in rows) or 1
	shades = [accent, H.PALE, "#D9CBE3", "#8E7A9C", "#E8DEEE"]
	colour = {x.key: shades[i % len(shades)] for i, x in enumerate(rows)}
	bar = H.split_bar([(x.revenue / total * 100, colour[x.key]) for x in rows])
	body = []
	for x in rows:
		t, c = H.change(x.revenue, prev_rev.get(x.key, 0))
		subs = [f"{cur_} {v:,.0f}" for (cn, cur_), v in local.items() if cn == x.key and cur_ != H.CURRENCY_CODE]
		name = {"text": x.label, "swatch": colour[x.key], "sub": ("local: " + ", ".join(subs)) if subs else None}
		body.append([name, H.money(x.revenue), f"{x.revenue / total * 100:.0f}%", {"text": t or "", "colour": c},
			H.num(x.deliveries), H.pct_text((success or {}).get(x.key, 0)), H.money(spend.get(x.key, 0))])
	untagged = sum(v for k, v in spend.items() if k not in {x.key for x in rows})
	if untagged:
		body.append([{"text": "Ad spend with no country", "colour": H.MUTED}, "", "", "", "", "", H.money(untagged)])
	body.append([{"text": "All countries", "bold": True}, {"text": H.money(total), "bold": True}, "100%", "",
		{"text": H.num(sum(x.deliveries for x in rows)), "bold": True}, "",
		{"text": H.money(sum(spend.values())), "bold": True}])
	return H.table("By country", None, ["Country", "Sales", "Share", "Change", "Delivered", "Delivery success",
		"Ad spend"], body, shaded=True, pre=bar,
		note=f"All amounts in {H.CURRENCY_CODE}; local-currency sales shown under each country. Delivery success is for "
			"orders 1 to 3 weeks old.")


def product_block(cur, prev, cover, sc, kind, limit=8):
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
		brand = sc.maps.prod.get(pkey(x.key))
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

def scope_label(sc):
	base = sc.companies[0] if len(sc.companies) == 1 else "All companies"
	extra = list(sc.countries) + list(sc.brands)
	return ", ".join(extra) if extra else base


def build(kind, companies, asof=None, brands=None, countries=None, settings_url="#"):
	"""Return (subject, html_body, attachments) for the companies and brand/country filter given."""
	s = settings()
	if isinstance(companies, str):
		companies = [companies]
	sc = make_scope(companies, brands, countries, s)
	if kind == "Stock":
		return build_stock(sc, asof, s, settings_url)
	brands = sc.brands
	today_ = getdate(asof) if asof else getdate(now_datetime())
	accent = s.get("digest_accent") or "#4A2D5C"
	label = scope_label(sc)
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
	cur, prev = load(sc, fd, td, s), load(sc, pfd, ptd, s)
	rec = recent(sc, td, s)
	owed = unremitted(rec, td)
	cover = stock_cover(sc, s)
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
	csucc = success_by(rec, td, lambda r: r.country_label)
	asucc = success_by(rec, td, lambda r: r.agent)
	blocks = [H.tiles(tiles(cur, prev, rate_now, rate_prev, rate_label, kind, owed)),
		H.attention(attention_items(cur, owed, cover, products, stuck, rate_now, rate_prev, missing, s))]
	sm = cur.sm
	if kind == "Daily":
		mtd_from = get_first_day(td)
		mtd = load(sc, mtd_from, td, s)
		lm_from = get_first_day(add_months(mtd_from, -1))
		lm_to = min(add_days(lm_from, td.day - 1), get_last_day(lm_from))
		lm = load(sc, lm_from, lm_to, s)
		t, _c = H.change(mtd.sm.revenue, lm.sm.revenue)
		intro = f"{H.money(mtd.sm.revenue)} sold" + (f", {t.replace('▲', 'up').replace('▼', 'down')} on "
			f"{lm_from.strftime('%B')} at the same point." if t and "%" in t else ".")
		blocks.append(H.compare_bars(f"{td.strftime('%B')} so far", H.e(intro), [
			(td.strftime("%B"), mtd.sm.revenue, H.money(mtd.sm.revenue), True),
			(lm_from.strftime("%B"), lm.sm.revenue, H.money(lm.sm.revenue), False)], accent))
		blocks += [country_block(cur, prev, accent, csucc), brand_block(cur, prev, accent, success=bsucc), product_block(cur, prev, cover, sc, kind), closer_block(cur, kind, s),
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
		blocks += [country_block(cur, prev, accent, csucc), brand_block(cur, prev, accent, success=bsucc)]
		total_open = sum(b.orders for b in pipe)
		blocks.append(H.table("Where orders are stuck", H.e(
			f"{H.num(total_open)} genuine orders from the last 90 days are not yet delivered or cancelled. "
			f"{H.num(stuck.orders)} of them are over a week old."), ["Waiting", "Orders", "Value"],
			[[{"text": b.label, "colour": H.BAD if b.lo > 30 else None}, H.num(b.orders), H.money(b.value)] for b in pipe]))
		blocks += [closer_block(cur, kind, s), agent_block(cur, owed, kind, asucc), product_block(cur, prev, cover, sc, kind), mk_block]
		t, _c = H.change(sm.revenue, prev.sm.revenue)
		headline = f"{H.money(sm.revenue)} sold this week" + (f", {t.replace('▲', 'up').replace('▼', 'down')}" if t and "%" in t
			else "")
		sub = f"{fmt_date(fd, '%A %d %B')} to {fmt_date(td, '%A %d %B %Y')}, compared with the week before"
		subject = f"{label}, week of {fmt_date(fd, '%d %b')} to {fmt_date(td, '%d %b')}: {H.money(sm.revenue)} sales"
	else:
		trend = []
		for i in range(5, -1, -1):
			mf = get_first_day(add_months(fd, -i))
			trend.append((mf, cur.sm.revenue if i == 0 else load(sc, mf, get_last_day(mf), s).sm.revenue))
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
		blocks += [country_block(cur, prev, accent, csucc), brand_block(cur, prev, accent, monthly=True), product_block(cur, prev, cover, sc, kind)]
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
	if kind == "Monthly" and not sc.brands and not sc.countries:
		for company in sc.companies:
			att = pack_attachment(company, fd)
			if att:
				attachments.append(att)
				blocks.append(H.attachment(att["fname"], f"Full monthly pack for {company}: every Sales Board and "
					"Inventory Board report."))
	blocks.append(H.button("Open Sales Board", get_url("/app/sales-board"), accent))
	score, reasons = data_health(sc, td, rec, s)
	blocks.append(H.health(score, reasons, get_url("/app/sales-board-settings")))
	hour = cint(s.get("digest_hour") or 7)
	footer = (f"You receive this as a Sales Board subscriber for {scope_text(sc)}. Daily at {hour}:00, weekly on "
		f"Mondays, monthly on day {cint(s.snapshot_day or 3)}. Amounts in {sc.cur}.")
	if sc.missing_rates:
		blocks.insert(2, H.notice(f"No exchange rate into {sc.cur} was found for {', '.join(sorted(sc.missing_rates))}, so "
			"those amounts are shown unconverted. Add a Currency Exchange record to fix this."))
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


# ---------------------------------------------------------------- stock email

STATUS_ORDER = ["Stock-out", "Understocked", "Healthy", "Overstocked", "Slow", "Idle", "No stock"]
STATUS_COLOUR = {"Stock-out": H.BAD, "Understocked": H.BAD, "Overstocked": "#9A6B12", "Slow": "#9A6B12", "Idle": H.BAD}


def stock_rows(sc, asof, s):
	"""Per item and location: qty, value (reporting currency), daily sales, cover and status, for every company."""
	from sales_board.sales_board.report.days_of_cover.days_of_cover import rows_for
	from sales_board.utils.inventory import balances, item_names, locations
	out, prev, transit, lookback = [], {}, {}, 30
	for company in sc.companies:
		comp = sc.info.get(company) or frappe._dict()
		rate = fx(sc, comp.default_currency or sc.cur, asof)
		rows, lookback = rows_for(frappe._dict(company=company, as_of=asof), s)
		for r in rows:
			r.company, r.country = company, comp.country or "Not captured"
			r.value = flt(r.value) * rate
			out.append(r)
		locs = locations(company, s)
		for (item, wh), b in balances(company, add_days(asof, -7)).items():
			p = prev.setdefault(item, [0.0, 0.0])
			p[0] += b.qty
			p[1] += b.value * rate
		for r in frappe.db.sql("""select b.item_code, b.warehouse, b.actual_qty as qty, b.stock_value as value
			from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse
			where w.company = %s and w.warehouse_type = 'Transit' and b.actual_qty != 0""", company, as_dict=True):
			if (locs.get(r.warehouse) or frappe._dict()).type == "Transit":
				t = transit.setdefault(r.item_code, [0.0, 0.0])
				t[0] += flt(r.qty)
				t[1] += flt(r.value) * rate
	if sc.countries:
		out = [r for r in out if r.country in sc.countries]
	item_brand = {}
	if sc.brands:
		for i in frappe.get_all("Item", filters={"name": ["in", list({r.item for r in out} or [""])]},
			fields=["name", "item_name", "brand"]):
			item_brand[i.name] = i.brand or sc.maps.prod.get(pkey(i.item_name)) or sc.maps.prod.get(pkey(i.name)) or NO_BRAND
		out = [r for r in out if item_brand.get(r.item) in sc.brands]
		keep = {r.item for r in out}
		prev = {k: v for k, v in prev.items() if k in keep}
		transit = {k: v for k, v in transit.items() if k in keep}
	names = item_names(list({r.item for r in out} | set(transit)))
	return out, prev, transit, names, lookback


def selling_prices(items, sc):
	pl = frappe.db.get_single_value("Selling Settings", "selling_price_list")
	if not pl or not items:
		return {}
	cur = frappe.db.get_value("Price List", pl, "currency") or sc.cur
	rate = fx(sc, cur, now_datetime())
	out = {}
	for r in frappe.db.sql("""select item_code, price_list_rate from `tabItem Price`
		where price_list = %(pl)s and selling = 1 and item_code in %(items)s
		order by ifnull(valid_from, '2000-01-01') asc""", {"pl": pl, "items": tuple(items)}, as_dict=True):
		out[r.item_code] = flt(r.price_list_rate) * rate
	return out


def build_stock(sc, asof, s, settings_url="#"):
	asof = getdate(asof) if asof else getdate(now_datetime())
	accent = s.get("digest_accent") or "#4A2D5C"
	rows, prev, transit, names, lookback = stock_rows(sc, asof, s)
	under, over, idle = flt(s.understock_days or 5), flt(s.overstock_days or 45), cint(s.idle_days or 30)
	from sales_board.utils.inventory import cover_status
	items = {}
	for r in rows:
		x = items.setdefault(r.item, frappe._dict(item=r.item, name=names.get(r.item) or r.item, qty=0.0, value=0.0,
			daily=0.0, agent_qty=0.0, agent_value=0.0, hq_qty=0.0, neg=0, since=None, locations=0, out_at=0))
		x.qty += r.qty
		x.value += r.value
		x.daily += r.daily or 0
		if r.type == "Agent":
			x.agent_qty += r.qty
			x.agent_value += r.value
		elif r.type == "HQ":
			x.hq_qty += r.qty
		if r.qty < 0:
			x.neg += 1
		if r.qty > 0:
			x.locations += 1
		if r.status == "Stock-out":
			x.out_at += 1
		if r.since is not None:
			x.since = r.since if x.since is None else min(x.since, r.since)
	for k, (q, v) in transit.items():
		x = items.setdefault(k, frappe._dict(item=k, name=names.get(k) or k, qty=0.0, value=0.0, daily=0.0, agent_qty=0.0,
			agent_value=0.0, hq_qty=0.0, neg=0, since=None, locations=0, out_at=0))
		x.transit_qty, x.transit_value = q, v
	prices = selling_prices(list(items), sc)
	for x in items.values():
		x.transit_qty, x.transit_value = x.get("transit_qty") or 0.0, x.get("transit_value") or 0.0
		x.status, x.cover = cover_status(x.qty, x.daily, s, x.since)
		pq, pv = prev.get(x.item, [0.0, 0.0])
		x.prev_qty, x.prev_value = pq, pv
		x.retail = x.qty * prices[x.item] if x.item in prices and x.qty > 0 else None
	lst = [x for x in items.values() if x.qty or x.daily or x.transit_qty]
	tot_qty = sum(x.qty for x in lst)
	tot_val = sum(x.value for x in lst)
	tot_transit = sum(x.transit_value for x in lst)
	prev_val = sum(x.prev_value for x in lst)
	daily_val = sum((x.value / x.qty) * x.daily for x in lst if x.qty > 0 and x.daily > 0)
	retail = [x for x in lst if x.qty > 0]
	priced = [x for x in retail if x.retail is not None]
	retail_val = sum(x.retail for x in priced) if priced and len(priced) >= 0.6 * len(retail) else None
	outs = [x for x in lst if x.status == "Stock-out"]
	low = [x for x in lst if x.status == "Understocked"]
	dead = [x for x in lst if x.status in ("Idle", "Slow") and x.qty > 0]
	dead_val = sum(x.value for x in dead)
	overs = [x for x in lst if x.status == "Overstocked"]
	over_val = sum(x.value - (x.value / x.qty) * x.daily * over for x in overs if x.qty > 0)
	neg_rows = [r for r in rows if r.qty < 0]
	t_change, t_col = H.change(tot_val, prev_val)
	tiles_ = [
		dict(label="Units on hand", value=H.num(tot_qty), **_chg(tot_qty, sum(x.prev_qty for x in lst))),
		dict(label="Value at cost", value=H.money(tot_val), note=t_change or "", colour=t_col),
		(dict(label="Value at selling price", value=H.money(retail_val), note=f"{len(priced)} of {len(retail)} items priced",
			colour=H.MUTED) if retail_val is not None else
			dict(label="Days of stock overall", value=f"{tot_val / daily_val:.0f}" if daily_val else "n/a",
				note=f"at the last {lookback} days' sales", colour=H.MUTED)),
		dict(label="Out of stock", value=H.num(len(outs)), note="items still selling", colour=H.BAD if outs else H.GOOD),
		dict(label=f"Under {under:.0f} days", value=H.num(len(low)), note="items", colour=H.BAD if low else H.GOOD),
		dict(label="Not selling", value=H.money(dead_val), note=f"{len(dead)} items, {pct(dead_val, tot_val):.0f}% of value",
			colour=H.BAD if dead_val else H.GOOD),
	]
	att = []
	for x in sorted(outs, key=lambda x: -x.daily)[:1]:
		att.append(f"<b>{H.e(x.name)}</b> is out of stock while selling about {x.daily:.1f} a day.")
	if low:
		x = min(low, key=lambda x: x.cover or 0)
		att.append(f"<b>{H.e(x.name)}</b> has {x.cover:.0f} days left ({H.e(H.num(x.qty))} units)"
			+ (f"; {len(low) - 1} more item{'s' if len(low) > 2 else ''} under {under:.0f} days." if len(low) > 1 else "."))
	if dead_val:
		att.append(f"<b>{H.e(H.money(dead_val))}</b> of stock has not sold in over {idle} days or sells very slowly "
			f"({pct(dead_val, tot_val):.0f}% of all stock).")
	if neg_rows:
		att.append(f"<b>{len(neg_rows)} item-location{'s' if len(neg_rows) != 1 else ''}</b> show negative stock, so the "
			"figures there cannot be trusted until counted.")
	if over_val > 0:
		att.append(f"About <b>{H.e(H.money(over_val))}</b> is held beyond {over:.0f} days of sales in overstocked items.")
	blocks = [H.tiles(tiles_), H.attention(att[:4])]
	# by country
	by_c = {}
	for r in rows:
		c = by_c.setdefault(r.country, [0.0, 0.0, 0.0])
		c[0] += r.qty
		c[1] += r.value
		c[2] += r.value if r.type == "Agent" else 0
	if len(by_c) > 1:
		blocks.append(H.table("By country", None, ["Country", "Units", "Value at cost", "Share", "With agents"],
			[[k, H.num(v[0]), H.money(v[1]), f"{pct(v[1], tot_val):.0f}%", f"{pct(v[2], v[1]):.0f}%"]
				for k, v in sorted(by_c.items(), key=lambda t: -t[1][1])], shaded=True))
	# where the stock is
	by_t = {}
	for r in rows:
		t = by_t.setdefault(r.type, [0.0, 0.0, 0])
		t[0] += r.qty
		t[1] += r.value
		t[2] += 1 if r.qty > 0 else 0
	if tot_transit:
		by_t["Transit"] = [sum(x.transit_qty for x in lst), tot_transit, 0]
	label_t = {"HQ": "Head office stores", "Agent": "With delivery agents", "Transit": "In transit", "Other": "Other stores"}
	blocks.append(H.compare_bars("Where the stock is", H.e(
		f"{pct((by_t.get('Agent') or [0, 0])[1], tot_val + tot_transit):.0f}% of stock value sits with delivery agents."),
		[(label_t.get(k, k), v[1], H.money(v[1]), k == "Agent") for k, v in sorted(by_t.items(), key=lambda t: -t[1][1])],
		accent))
	# every item
	lst.sort(key=lambda x: (STATUS_ORDER.index(x.status) if x.status in STATUS_ORDER else 9, -x.value))
	cap = 80
	body = []
	for x in lst[:cap]:
		dq = x.qty - x.prev_qty
		body.append([{"text": x.name, "sub": x.item if x.item != x.name else None}, H.num(x.qty), H.money(x.value),
			f"{x.daily:.1f}" if x.daily else "0", f"{x.cover:.0f}" if x.cover is not None else "n/a",
			{"text": x.status, "colour": STATUS_COLOUR.get(x.status), "bold": x.status in ("Stock-out", "Understocked")},
			{"text": (f"+{dq:,.0f}" if dq > 0 else f"{dq:,.0f}") if dq else "0"}])
	blocks.append(H.table("Every stock item", H.e(f"{len(lst)} items, worst first. Days of stock = units on hand ÷ "
		f"average daily sales over the last {lookback} days."), ["Item", "Units", "Value", "Sold/day", "Days",
		"Status", "Week"], body, note=(f"Showing the first {cap}; the full list is in Inventory Board > Days of Cover."
			if len(lst) > cap else "Week = change in units since the same day last week.")))
	# idle stock with agents
	idle_loc = {}
	for r in rows:
		if r.type == "Agent" and r.qty > 0 and r.status in ("Idle", "Slow"):
			g = idle_loc.setdefault(r.location, [0.0, 0.0, None])
			g[0] += r.qty
			g[1] += r.value
			g[2] = r.since if g[2] is None or (r.since is not None and r.since < g[2]) else g[2]
	if idle_loc:
		top = sorted(idle_loc.items(), key=lambda t: -t[1][1])[:8]
		blocks.append(H.table("Stock sitting with agents", H.e("Agent locations holding stock that has not sold recently."),
			["Agent", "Units", "Value", "Last sale"], [[k, H.num(v[0]), H.money(v[1]),
				f"{v[2]} days ago" if v[2] is not None else "never"] for k, v in top], shaded=True))
	# suggested moves
	try:
		from sales_board.sales_board.report.days_of_cover.days_of_cover import rebalance
		moves = [m for m in rebalance(rows, s)["data"] if m.get("from_state") is not None][:6]
	except Exception:
		moves = []
	if moves:
		blocks.append(H.table("Suggested stock moves", H.e("From agents with spare or idle stock to those running out, "
			"same zone first."), ["Item", "From", "To", "Units"], [[m.item_name or m.item, m.from_location, m.to_location,
				H.num(m.qty)] for m in moves]))
	if neg_rows:
		neg_rows.sort(key=lambda r: r.qty)
		blocks.append(H.table("Negative stock", H.e("Sold or moved out before the stock was received in the system."),
			["Item", "Location", "Units"], [[r.item_name or r.item, r.location, {"text": H.num(r.qty), "colour": H.BAD}]
				for r in neg_rows[:8]], note=(f"{len(neg_rows) - 8} more not shown." if len(neg_rows) > 8 else None)))
	if sc.missing_rates:
		blocks.insert(2, H.notice(f"No exchange rate into {sc.cur} was found for {', '.join(sorted(sc.missing_rates))}, so "
			"those amounts are shown unconverted."))
	blocks.append(H.button("Open Inventory Board", get_url("/app/sales-board"), accent))
	label = scope_label(sc)
	headline = f"{H.num(tot_qty)} units worth {H.money(tot_val)} at cost"
	sub = f"Stock as at {fmt_date(asof, '%A %d %B %Y')}, compared with a week earlier"
	subject = f"{label}, stock {fmt_date(asof, '%d %b')}: {H.money(tot_val)}, {len(outs)} out of stock"
	freq = "every day" if (s.get("stock_email_frequency") or "").startswith("Daily") else "every Monday"
	footer = f"Stock report for {scope_text(sc)}, sent {freq}. Values at cost in {sc.cur}."
	html = H.render(dict(subject_line=subject, accent=accent, preheader=headline,
		header=(f"Stock report, {label}", headline, sub), blocks=[b for b in blocks if b], footer=footer,
		settings_url=settings_url))
	return subject, html, []


def scope_text(sc):
	base = sc.companies[0] if len(sc.companies) == 1 else ", ".join(sc.companies)
	bits = []
	if sc.countries:
		bits.append(", ".join(sc.countries))
	bits.append(", ".join(sc.brands) if sc.brands else "all brands")
	return f"{base} ({'; '.join(bits)})"


# ---------------------------------------------------------------- sending

def companies_with_orders():
	return [c for c in frappe.get_all("Company", pluck="name") if frappe.db.count("CRM Order", {"company": c})]


def sender():
	s = settings()
	acc = frappe.db.get_value("Email Account", {"default_outgoing": 1, "enable_outgoing": 1}, "email_id")
	name = s.get("digest_sender_name") or "Sales Board"
	return f"{name} <{acc}>" if acc else None


def subscriber_filter(name, child, field):
	return tuple(sorted(frappe.get_all(child, filters={"parent": name, "parenttype": SUBSCRIBER}, pluck=field)))


def send_kind(kind, asof=None, users=None):
	"""Send one kind of email to every subscriber who wants it (or only to `users`)."""
	filters = {"enabled": 1, kind.lower(): 1}
	if users:
		filters = {"user": ["in", list(users)]}
	subs = frappe.get_all(SUBSCRIBER, filters=filters, fields=["name", "user", "company"])
	if not subs:
		return 0
	all_companies = tuple(companies_with_orders()) if kind != "Stock" else tuple(frappe.get_all("Company", pluck="name"))
	built, sent, frm = {}, 0, sender()
	for sub in subs:
		email = frappe.db.get_value("User", {"name": sub.user, "enabled": 1}, "email")
		if not email:
			continue
		brands = subscriber_filter(sub.name, "Sales Board Subscriber Brand", "brand")
		countries = (subscriber_filter(sub.name, "Sales Board Subscriber Country", "country")
			if frappe.db.exists("DocType", "Sales Board Subscriber Country") else ())
		companies = (sub.company,) if sub.company else all_companies
		key = (companies, brands, countries)
		try:
			if key not in built:
				built[key] = build(kind, list(companies), asof, brands, countries)
			subject, html, att = built[key]
			html = html.replace('href="#"', f'href="{get_url_to_form(SUBSCRIBER, sub.name)}"')
			frappe.sendmail(recipients=[email], sender=frm, subject=subject, message=html, attachments=att or None,
				reference_doctype=SUBSCRIBER, reference_name=sub.name, add_unsubscribe_link=0, now=bool(users))
			sent += 1
		except Exception:
			frappe.log_error(title=f"Sales Board {kind} email: {sub.user}")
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
	if d.weekday() == 0 or (s.get("stock_email_frequency") or "").startswith("Daily"):
		due.append("Stock")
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
	"""Send one email now to yourself (or to `user`), using their subscription's brand and country filter."""
	frappe.only_for(["Management", "System Manager"])
	if kind not in KINDS:
		frappe.throw("Kind must be Daily, Weekly, Monthly or Stock.")
	user = user or frappe.session.user
	if not frappe.db.exists(SUBSCRIBER, {"user": user}):
		frappe.get_doc({"doctype": SUBSCRIBER, "user": user, "enabled": 0}).insert(ignore_permissions=True)
	n = send_kind(kind, users=[user])
	return f"{n} {kind.lower()} email(s) sent to {frappe.db.get_value('User', user, 'email')}"


def preview(kind="Daily", company=None, brand=None, country=None, asof=None, path=None):
	"""Write an email to a file to look at it without sending. No company = all companies.

	bench --site <site> execute sales_board.digest.preview --kwargs "{'kind': 'Stock'}"
	"""
	companies = [company] if company else (companies_with_orders() if kind != "Stock" else
		frappe.get_all("Company", pluck="name"))
	subject, html, att = build(kind, companies, asof, (brand,) if brand else None, (country,) if country else None)
	path = path or f"/tmp/sales_board_{kind.lower()}.html"
	with open(path, "w") as fh:
		fh.write(H.wrap_page(subject, html))
	return f"{subject}\nSaved to {path}" + (f" (with {len(att)} attachment(s))" if att else "")

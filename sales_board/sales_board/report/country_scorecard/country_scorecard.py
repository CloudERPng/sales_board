from frappe.utils import flt

from sales_board.utils.data import (col, aggregate, fetch_orders, fetch_spend, finish, kpis, reporting_currency,
	settings, spend_note, summary, total_row)
from sales_board.utils.runner import run

REPORT = "Country Scorecard"
FIELDS = ["label", "main_attr", "orders", "valid", "dispatched", "delivered", "conversion", "success",
	"open", "open_value", "revenue", "share", "deliveries", "aov", "spend", "cpa", "roas", "looked_up"]


def execute(filters=None):
	return run(REPORT, filters, build)


def build(f):
	s = settings()
	cur = reporting_currency(f.company, s)
	cohort, revenue = fetch_orders(f.company, f.from_date, f.to_date, None, s, f.get("country"))
	rows = aggregate(cohort, revenue, key=lambda r: r.country_label, label=lambda r: r.country_label,
		attr=lambda r: r.get("local_currency") or cur)
	spend, looked = {}, {}
	for e in fetch_spend(f.from_date, f.to_date, f.get("country")):
		spend[e.country_label] = spend.get(e.country_label, 0.0) + flt(e.amount_spent)
	for r in cohort:
		if r.get("fx_source") in ("lookup", "missing"):
			looked[r.country_label] = looked.get(r.country_label, 0) + 1
	total_rev = sum(r.rev_value for r in revenue)
	for x in rows:
		x.spend = spend.get(x.key, 0.0)
		x.looked_up = looked.get(x.key, 0)
		finish(x, total_rev)
	rows.sort(key=lambda x: -x.revenue)
	t = total_row(rows, total_rev, label="All countries")
	t.looked_up = sum(x.looked_up for x in rows)
	t.main_attr = cur
	rows.append(t)
	data = [{k: x.get(k) for k in FIELDS + ["bold"]} for x in rows]
	untagged = sum(v for k, v in spend.items() if k not in {x.key for x in rows})
	columns = [
		col("Country", "label", width=160), col("Local Currency", "main_attr", width=110),
		col("Orders", "orders", "Int", 85), col("Genuine Orders", "valid", "Int", 110),
		col("Dispatched", "dispatched", "Int", 95), col("Delivered", "delivered", "Int", 90),
		col("Conversion %", "conversion", "Percent", 105), col("Delivery Success %", "success", "Percent", 125),
		col("Still Open", "open", "Int", 90), col("Open Value", "open_value", "Currency", 130),
		col(f"Revenue ({cur})", "revenue", "Currency", 150), col("Share %", "share", "Percent", 90),
		col("Deliveries", "deliveries", "Int", 95), col("Avg Order Value", "aov", "Currency", 125),
		col("Ad Spend", "spend", "Currency", 125), col("Cost per Delivered Order", "cpa", "Currency", 155),
		col("ROAS", "roas", "Float", 85), col("Orders at a Looked-up Rate", "looked_up", "Int", 165),
	]
	msg = [f"All money is stated in {cur}. Local Currency is the currency the orders were taken in."]
	msg.append("Conversion uses the rate stamped on each order. Where a foreign order carries no rate, the site's "
		"Currency Exchange rate for that order's date is used instead and the order is counted in the last column; "
		"those orders should have their rate corrected at source.")
	if untagged:
		msg.append(f"{untagged:,.0f} of ad spend has no country and is excluded from the rows above.")
	note = spend_note(f)
	if note:
		msg.append(note)
	return {"columns": columns, "data": data, "report_summary": kpis(summary(cohort, revenue)),
		"message": " ".join(msg)}

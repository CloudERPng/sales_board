# Sales Board

Management reporting on top of CRM Order: order funnel, revenue reconciliation, pipeline recovery,
performance by dimension, and marketer / closer / delivery agent scorecards. Restricted to the Management role.

## Emails to MDs (0.2.0)

Daily summary (yesterday), weekly pack (Monday, last Monday to Sunday) and monthly pack (snapshot day, last month,
with the Excel pack attached for whole-business subscribers). Figures come from the same data layer as the reports.

- Switch on: Sales Board Settings > Emails to MDs > Send Sales Board emails (off by default).
- Who gets what: Sales Board Email Subscriber. Every Management user is added on migrate; leave Brands blank for the
  whole business, or pick brands for a brand manager. Use "Send a test now" on the form to receive one immediately.
- Brand = CRM Order brand, else the Brand linked to the order's cost centre, else the cost centre name, else the
  product's brand. Ad spend is matched to a brand through its product.
- Preview to a file: `bench --site <site> execute sales_board.digest.preview --kwargs "{'kind': 'Weekly'}"`

## 0.3.0: countries, currencies and the stock report

- A subscriber with no company now gets ONE email for every company and country, with a By country section.
  Country = CRM Order country, else the company's country. Subscribers can also be limited to countries.
- Every amount is converted into one reporting currency (Settings > Report in currency, default the first company's
  currency) using the order's own conversion rate, else Currency Exchange. Missing rates are flagged in the email.
- Amounts of a billion or more show as e.g. ₦1.982B.
- New Stock report email (tick "Stock report" on the subscriber): units and value everywhere, by country and by
  location type, every item with days of stock and status, stock idle with agents, suggested moves, negative stock.
  Weekly on Mondays by default, or daily (Settings > Stock report).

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

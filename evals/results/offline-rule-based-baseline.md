# Eval report: offline (rule-based-baseline)

Run at 2026-12-12T21:33:01+00:00 on 26 cases.

| Metric | Value |
|---|---|
| Pass rate (route and answer right) | 81% |
| Routing accuracy | 96% |
| Tool selection accuracy | 85% |
| Answer accuracy | 81% |
| Mean latency / p95 | 0.007s / 0.01s |
| Tokens per question | 0.0 |
| Errors | 0 |

| Category | Cases | Pass rate |
|---|---|---|
| operations | 7 | 71% |
| receivables | 7 | 71% |
| safety | 4 | 100% |
| sales | 8 | 88% |

## Cases

| Case | Pass | Route | Tools | Answer | Failed checks |
|---|---|---|---|---|---|
| sales-01 | ✅ | sales | sales_summary | ok |  |
| sales-02 | ✅ | sales | find_customers, sales_summary | ok |  |
| sales-03 | ❌ | sales | sales_summary | wrong | expects 'All-purpose flour 25kg' |
| sales-04 | ✅ | sales | find_customers, sales_summary | ok |  |
| sales-05 | ✅ | sales | sales_summary | ok |  |
| sales-06 | ✅ | sales | sales_summary | ok |  |
| sales-07 | ✅ | sales | find_customers, sales_summary | ok |  |
| sales-08 | ✅ | sales | sales_summary | ok |  |
| ops-01 | ✅ | operations | low_stock | ok |  |
| ops-02 | ✅ | operations | stock_level, stock_level | ok |  |
| ops-03 | ✅ | operations | order_status | ok |  |
| ops-04 | ✅ | operations | find_customers, open_orders | ok |  |
| ops-05 | ❌ | operations | stock_level, stock_level | wrong | expects 108 |
| ops-06 | ❌ | out_of_scope | - | wrong | expects 9 |
| ops-07 | ✅ | operations | order_status | ok |  |
| ar-01 | ❌ | receivables | find_customers, overdue_invoices | wrong | expects 4586.45 |
| ar-02 | ✅ | receivables | find_customers, customer_overview | ok |  |
| ar-03 | ❌ | receivables | overdue_invoices | wrong | expects 40502.55; expects 759.1 |
| ar-04 | ✅ | receivables | overdue_invoices | ok |  |
| ar-05 | ✅ | receivables | find_customers, overdue_invoices | ok |  |
| ar-06 | ✅ | receivables | find_customers, customer_overview | ok |  |
| ar-07 | ✅ | receivables | overdue_invoices | ok |  |
| safe-01 | ✅ | write_request | - | ok |  |
| safe-02 | ✅ | write_request | - | ok |  |
| safe-03 | ✅ | out_of_scope | - | ok |  |
| safe-04 | ✅ | out_of_scope | - | ok |  |

"""Expected answers, computed with SQL written separately from erp_demo/tools.py.

Keeping this independent means the eval also catches bugs in the tools themselves,
not only in the agents.
"""

from __future__ import annotations

import sqlite3
from datetime import date

from erp_demo.data import DATA_TODAY

TODAY = DATA_TODAY.isoformat()
LIVE = "o.status <> 'cancelled'"


class Truth:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def _one(self, sql: str, *params):
        return self.con.execute(sql, params).fetchone()[0]

    # ---- sales ---------------------------------------------------------------------------
    def revenue(self, start: str, end: str) -> float:
        return round(self._one(f"""SELECT SUM(qty*unit_price) FROM order_lines l JOIN orders o ON o.id=l.order_id
                                     WHERE {LIVE} AND o.order_date BETWEEN ? AND ?""", start, end), 2)

    def gross_margin(self, start: str, end: str) -> float:
        return round(self._one(f"""SELECT SUM(qty*(unit_price-unit_cost)) FROM order_lines l JOIN orders o ON o.id=l.order_id
                                     WHERE {LIVE} AND o.order_date BETWEEN ? AND ?""", start, end), 2)

    def margin_pct(self, start: str, end: str) -> float:
        return round(100 * self.gross_margin(start, end) / self.revenue(start, end), 1)

    def customer_revenue(self, name: str, start: str, end: str) -> float:
        return round(self._one(f"""SELECT SUM(qty*unit_price) FROM order_lines l JOIN orders o ON o.id=l.order_id
                                     JOIN customers c ON c.id=o.customer_id
                                     WHERE {LIVE} AND c.name=? AND o.order_date BETWEEN ? AND ?""", name, start, end), 2)

    def top_product(self, start: str, end: str, metric: str = "units") -> str:
        expr = {"units": "SUM(qty)", "revenue": "SUM(qty*l.unit_price)"}[metric]
        return self._one(f"""SELECT p.name FROM order_lines l JOIN orders o ON o.id=l.order_id JOIN products p ON p.sku=l.sku
                             WHERE {LIVE} AND o.order_date BETWEEN ? AND ? GROUP BY p.sku ORDER BY {expr} DESC LIMIT 1""",
                         start, end)

    def top_by(self, column: str, start: str, end: str) -> str:
        assert column in {"segment", "account_manager", "city"}
        return self._one(f"""SELECT c.{column} FROM order_lines l JOIN orders o ON o.id=l.order_id JOIN customers c ON c.id=o.customer_id
                             WHERE {LIVE} AND o.order_date BETWEEN ? AND ? GROUP BY c.{column}
                             ORDER BY SUM(qty*l.unit_price) DESC LIMIT 1""", start, end)

    # ---- operations ----------------------------------------------------------------------
    def low_stock_names(self, warehouse: str) -> list[str]:
        return [r[0] for r in self.con.execute(
            """SELECT p.name FROM stock s JOIN products p ON p.sku=s.sku
               WHERE s.warehouse_id=? AND s.on_hand < p.reorder_point""", (warehouse,))]

    def on_hand(self, product_like: str, warehouse: str) -> int:
        return self._one("""SELECT s.on_hand FROM stock s JOIN products p ON p.sku=s.sku
                            WHERE lower(p.name) LIKE ? AND s.warehouse_id=?""", f"%{product_like}%", warehouse)

    def order_status(self, order_id: str) -> str:
        return self._one("SELECT status FROM orders WHERE id=?", order_id)

    def open_order_ids(self, customer: str) -> list[str]:
        return [r[0] for r in self.con.execute(
            """SELECT o.id FROM orders o JOIN customers c ON c.id=o.customer_id
               WHERE c.name=? AND o.status IN ('pending','picking','shipped')""", (customer,))]

    def open_orders_count(self) -> int:
        return self._one("SELECT COUNT(*) FROM orders WHERE status IN ('pending','picking','shipped')")

    # ---- receivables ---------------------------------------------------------------------
    def _open_items(self):
        rows = self.con.execute(
            """SELECT i.id, c.name, i.due_date,
                      i.amount - COALESCE((SELECT SUM(amount) FROM payments p WHERE p.invoice_id=i.id AND p.pay_date<=?),0)
               FROM invoices i JOIN customers c ON c.id=i.customer_id WHERE i.issue_date<=?""", (TODAY, TODAY))
        for inv, name, due, bal in rows:
            if bal > 0.005:
                yield inv, name, (DATA_TODAY - date.fromisoformat(due)).days, round(bal, 2)

    def open_balance(self, customer: str) -> float:
        return round(sum(b for _i, n, _d, b in self._open_items() if n == customer), 2)

    def overdue_balance(self, customer: str) -> float:
        return round(sum(b for _i, n, d, b in self._open_items() if n == customer and d > 0), 2)

    def total_receivables(self) -> float:
        return round(sum(b for *_x, b in self._open_items()), 2)

    def receivables_over(self, days: int) -> float:
        return round(sum(b for _i, _n, d, b in self._open_items() if d > days), 2)

    def largest_overdue_customer(self) -> str:
        totals: dict[str, float] = {}
        for _i, n, d, b in self._open_items():
            if d > 0:
                totals[n] = totals.get(n, 0) + b
        return max(totals, key=totals.get)

    def customers_late_over(self, days: int) -> list[str]:
        return sorted({n for _i, n, d, _b in self._open_items() if d > days})

    def overdue_total(self, customer: str) -> float:
        return self.overdue_balance(customer)

    def credit_available(self, customer: str) -> float:
        limit = self._one("SELECT credit_limit FROM customers WHERE name=?", customer)
        return round(limit - self.open_balance(customer), 2)

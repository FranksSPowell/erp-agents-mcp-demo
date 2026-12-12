"""A deterministic, rule-based baseline that speaks the same interface as a language model.

It exists so the project runs end to end with no API key: CI, a quick local demo, and a
floor for the evaluation. It routes by keywords, picks tools with simple rules and
fills answer templates. It is deliberately simple; it is not the product.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, timedelta
from typing import Any

from .data import DATA_TODAY
from .llm import LLM, LLMResponse, ToolCall


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def money(x: float) -> str:
    return f"${x:,.2f}"


WRITE = r"\b(delete|remove|update|change|edit|modify|cancel|create|approve|mark|set|write off|borra\w*|elimina\w*|modifica\w*|cambia\w*|anula\w*|marca\w*|crea\w*|aproba\w*)\b"
KEYWORDS = {
    "receivables": r"\b(owe\w*|overdue|debt|unpaid|receivabl\w*|aging|ageing|invoice\w*|balance|collect\w*|credit|late pay\w*|debe\w*|deuda\w*|vencid\w*|factura\w*|cobr\w*|saldo\w*|credito|atrasad\w*)\b",
    "operations": r"\b(stock|inventory|inventario|reorder|warehouse\w*|deposito\w*|order status|open orders?|pending|picking|shipped|so-\d+|pedido\w*|reponer|existencias?|do we have|tenemos|quedan?)\b",
    "sales": r"\b(revenue|sales|sold|sell\w*|margin|top|best|bought|buy\w*|purchas\w*|ventas?|vendi\w*|vendimos|margen|compr\w*|facturacion|ingresos?)\b",
}

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
}
STOP_CAPS = {"what", "which", "who", "how", "show", "list", "give", "is", "are", "do", "does", "did", "can", "tell",
             "cuanto", "cuantos", "cual", "cuales", "que", "quien", "mostrame", "dame", "decime", "hay", "the",
             "q1", "q2", "so", "wh", "usd", "north", "south", "i", "we", "our", "por", "en", "and", "y", "of", "de",
             "in", "for", "this", "last", "year", "ytd", "dc", "el", "la", "los", "las", *MONTHS}
TOKEN = re.compile(r"[\w'’&]+", re.U)


def route(question: str) -> str:
    q = fold(question)
    if re.search(WRITE, q):
        return "write_request"
    scores = {k: len(re.findall(p, q)) for k, p in KEYWORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "out_of_scope"


def period(question: str) -> tuple[str, str]:
    q = fold(question)
    y = DATA_TODAY.year
    if re.search(r"\b(q1|first quarter|primer trimestre)\b", q):
        return f"{y}-01-01", f"{y}-03-31"
    if re.search(r"\b(q2|second quarter|segundo trimestre)\b", q):
        return f"{y}-04-01", f"{y}-06-30"
    if re.search(r"\b(last month|mes pasado)\b", q):
        end = DATA_TODAY.replace(day=1) - timedelta(days=1)
        return end.replace(day=1).isoformat(), end.isoformat()
    if re.search(r"\b(this month|este mes)\b", q):
        return DATA_TODAY.replace(day=1).isoformat(), DATA_TODAY.isoformat()
    for word, m in MONTHS.items():
        if re.search(rf"\b{word}\b", q):
            end = (date(y, m + 1, 1) - timedelta(days=1)) if m < 12 else date(y, 12, 31)
            return date(y, m, 1).isoformat(), min(end, DATA_TODAY).isoformat()
    return f"{y}-01-01", DATA_TODAY.isoformat()


def name_candidates(question: str) -> list[str]:
    """Runs of capitalised words, longest first: a cheap stand-in for entity recognition."""
    runs, cur = [], []
    for tok in TOKEN.findall(question):
        if tok[0].isupper() or (cur and tok.isdigit()):
            cur.append(tok)
        else:
            if cur:
                runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    out = []
    for run in runs:
        while run and fold(run[0]) in STOP_CAPS:
            run = run[1:]
        if run and not all(fold(t) in STOP_CAPS for t in run):
            out.append(" ".join(run))
    return sorted(set(out), key=len, reverse=True)[:3]


class OfflineBaseline(LLM):
    name = "offline"
    model = "rule-based-baseline"

    def chat(self, system, messages, tools=None, purpose="specialist") -> LLMResponse:
        question = messages[0]["content"]
        if purpose == "route":
            return LLMResponse(text=json.dumps({"route": route(question)}))
        done: list[tuple[str, dict, Any]] = []
        calls: dict[str, ToolCall] = {}
        for m in messages:
            if m["role"] == "assistant":
                calls.update({tc.id: tc for tc in m.get("tool_calls", [])})
            if m["role"] == "tool":
                for r in m["results"]:
                    try:
                        payload = json.loads(r["content"])
                    except (json.JSONDecodeError, TypeError):
                        payload = {"error": r["content"]}
                    done.append((r["name"], calls[r["id"]].args, payload))
        nxt = getattr(self, f"_{purpose}")(question, done)
        if isinstance(nxt, str):
            return LLMResponse(text=nxt)
        return LLMResponse(tool_calls=[ToolCall(f"call_{len(done) + i}", n, a) for i, (n, a) in enumerate(nxt)])

    # ---- shared helpers -------------------------------------------------------------------
    @staticmethod
    def _results(done, name):
        return [p for n, _a, p in done if n == name]

    def _customer(self, question, done):
        """Returns ("ask", calls) to look the customer up, ("found", row) or ("none", None)."""
        cands = name_candidates(question)
        if not cands:
            return "none", None
        found = self._results(done, "find_customers")
        if not found:
            return "ask", [("find_customers", {"query": fold(c)}) for c in cands]
        for payload in found:
            if payload.get("count") == 1:
                return "found", payload["rows"][0]
        return "none", None

    # ---- specialists ------------------------------------------------------------------------
    def _sales(self, q, done):
        f = fold(q)
        s, e = period(q)
        if re.search(r"\b(top|best|mas vendid\w*|best-selling)\b", f):
            metric = "units" if re.search(r"\b(units?|unidades|volume)\b", f) else \
                "gross_margin" if re.search(r"\b(margin|margen)\b", f) else "revenue"
            res = self._results(done, "top_products")
            if not res:
                n = re.search(r"\b(?:top|best)\s+(\d+)\b", f)
                return [("top_products", {"start_date": s, "end_date": e, "metric": metric, "limit": int(n.group(1)) if n else 5})]
            rows = res[0]["rows"]
            fmt = (lambda v: f"{v:,} units") if metric == "units" else money
            items = "; ".join(f"{i}. {r['name']} ({fmt(r['value'])})" for i, r in enumerate(rows, 1))
            return f"Top products by {metric.replace('_', ' ')} from {s} to {e}: {items}."
        group = None
        for g, pat in {"segment": r"segment\w*", "category": r"categor\w*", "city": r"(city|cities|ciudad\w*)",
                       "account_manager": r"(account manager|manager|vendedor\w*)", "month": r"(by month|per month|monthly|por mes|mensual)",
                       "customer": r"(by customer|per customer|por cliente)", "product": r"(by product|por producto)"}.items():
            if re.search(rf"\b{pat}", f):
                group = g
                break
        if group is None:
            state, cust = self._customer(q, done)
            if state == "ask":
                return cust
            if state == "found":
                res = self._results(done, "sales_summary")
                if not res:
                    return [("sales_summary", {"start_date": s, "end_date": e, "group_by": "customer"})]
                row = next((r for r in res[0]["rows"] if r["customer"] == cust["name"]), None)
                if row is None:
                    return f"{cust['name']} had no sales between {s} and {e}."
                return (f"{cust['name']} bought {money(row['revenue'])} between {s} and {e} "
                        f"({row['orders']} orders, gross margin {money(row['gross_margin'])}).")
        res = self._results(done, "sales_summary")
        if not res:
            return [("sales_summary", {"start_date": s, "end_date": e, "group_by": group or "month"})]
        t = res[0]["total"]
        head = (f"Revenue from {s} to {e} was {money(t['revenue'])}, with gross margin "
                f"{money(t['gross_margin'])} ({t['margin_pct']}%) over {t['orders']} orders.")
        if group and group != "month":
            head += " By " + group.replace("_", " ") + ": " + "; ".join(
                f"{r[group]} {money(r['revenue'])}" for r in res[0]["rows"][:8]) + "."
        elif group == "month":
            head += " By month: " + "; ".join(f"{r['month']} {money(r['revenue'])}" for r in res[0]["rows"]) + "."
        return head

    def _operations(self, q, done):
        f = fold(q)
        m = re.search(r"\bso-?\s?(\d{5})\b", f)
        if m:
            res = self._results(done, "order_status")
            if not res:
                return [("order_status", {"order_id": f"SO-{m.group(1)}"})]
            o = res[0]
            if "error" in o:
                return f"I couldn't find order SO-{m.group(1)}."
            inv = f", invoice {o['invoice']['id']}" if o.get("invoice") else ", not invoiced yet"
            return (f"Order {o['id']} for {o['customer']} is {o['status']} "
                    f"(ordered {o['order_date']}, total {money(o['total'])}{inv}).")
        if re.search(r"\b(low|below|reorder|reponer|bajo|faltante\w*|running out|short)\b", f):
            wh = "WH-N" if re.search(r"\b(north|wh-n|norte)\b", f) else "WH-S" if re.search(r"\b(south|wh-s|sur)\b", f) else None
            res = self._results(done, "low_stock")
            if not res:
                return [("low_stock", {"warehouse_id": wh} if wh else {})]
            rows = res[0]["rows"]
            if not rows:
                return "Nothing is below its reorder point."
            return f"{len(rows)} items are below their reorder point: " + "; ".join(
                f"{r['name']} at {r['warehouse_id']} ({r['on_hand']} on hand, reorder point {r['reorder_point']})" for r in rows) + "."
        if re.search(r"\b(open|pending|pendiente\w*|abiert\w*|in progress)\b", f):
            state, cust = self._customer(q, done)
            if state == "ask":
                return cust
            res = self._results(done, "open_orders")
            if not res:
                return [("open_orders", {"customer_id": cust["id"]} if cust else {})]
            rows = res[0]["rows"]
            who = f" for {cust['name']}" if cust else ""
            if not rows:
                return f"There are no open orders{who}."
            return f"There are {len(rows)} open orders{who}: " + "; ".join(
                f"{r['id']} {r['customer']} {r['status']} {money(r['total'])}" for r in rows[:10]) + "."
        res = self._results(done, "stock_level")
        if not res:
            words = [w for w in re.findall(r"[a-z]{4,}", f) if w not in
                     {"much", "many", "have", "left", "stock", "inventory", "what", "level", "levels", "cuanto", "cuantos",
                      "tenemos", "queda", "quedan", "there", "does", "warehouse", "each", "units", "unidades", "deposito"}]
            return [("stock_level", {"product": w}) for w in words[:4]] or "Which product do you mean?"
        rows = {(r["sku"], r["warehouse_id"]): r for p in res for r in p.get("rows", [])}
        if not rows:
            return "I couldn't find that product."
        by_sku: dict[str, list] = {}
        for r in rows.values():
            by_sku.setdefault(r["name"], []).append(r)
        return " ".join(f"{n}: " + ", ".join(f"{r['warehouse_id']} {r['on_hand']}" for r in rs)
                        + f" (reorder point {rs[0]['reorder_point']})." for n, rs in by_sku.items())

    def _receivables(self, q, done):
        f = fold(q)
        state, cust = self._customer(q, done)
        if state == "ask":
            return cust
        if re.search(r"\b(overdue|vencid\w*|late|atrasad\w*|past due)\b", f):
            res = self._results(done, "overdue_invoices")
            if not res:
                return [("overdue_invoices", {"customer_id": cust["id"]} if cust else {})]
            o = res[0]
            who = f" for {cust['name']}" if cust else ""
            if not o["count"]:
                return f"There are no overdue invoices{who}."
            top = "; ".join(f"{r['invoice_id']} {r['customer']} {r['days_overdue']} days {money(r['balance'])}"
                            for r in o["rows"][:5])
            return f"There are {o['count']} overdue invoices{who} totalling {money(o['total_overdue'])}. Most overdue: {top}."
        if cust:
            res = self._results(done, "customer_overview")
            if not res:
                return [("customer_overview", {"customer_id": cust["id"]})]
            c = res[0]
            return (f"{c['name']} owes {money(c['open_balance'])}, of which {money(c['overdue_balance'])} is overdue. "
                    f"Credit available: {money(c['credit_available'])} of {money(c['credit_limit'])}.")
        res = self._results(done, "receivables_aging")
        if not res:
            return [("receivables_aging", {})]
        t = res[0]["totals"]
        top = "; ".join(f"{r['customer']} {money(r['total'])}" for r in res[0]["rows"][:3])
        return (f"Total receivables are {money(t['total'])}: current {money(t['current'])}, 1-30 days {money(t['d1_30'])}, "
                f"31-60 days {money(t['d31_60'])}, over 60 days {money(t['d60_plus'])}. Largest balances: {top}.")

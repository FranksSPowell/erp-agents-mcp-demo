import pytest

from erp_demo import tools
from erp_demo.data import connect
from evals.ground_truth import Truth


@pytest.fixture(scope="module")
def con():
    return connect()


@pytest.fixture(scope="module")
def truth(con):
    return Truth(con)


def test_sales_summary_matches_ground_truth(con, truth):
    out = tools.sales_summary("2026-01-01", "2026-03-31", "segment", con=con)
    assert out["total"]["revenue"] == pytest.approx(truth.revenue("2026-01-01", "2026-03-31"), abs=0.01)
    assert out["total"]["gross_margin"] == pytest.approx(truth.gross_margin("2026-01-01", "2026-03-31"), abs=0.01)
    assert sum(r["revenue"] for r in out["rows"]) == pytest.approx(out["total"]["revenue"], abs=0.05)


def test_customer_overview_balances(con, truth):
    cid = tools.find_customers("copper", con=con)["rows"][0]["id"]
    out = tools.customer_overview(cid, con=con)
    assert out["open_balance"] == pytest.approx(truth.open_balance("The Copper Pot"), abs=0.01)
    assert out["overdue_balance"] == pytest.approx(truth.overdue_balance("The Copper Pot"), abs=0.01)


def test_find_customers_ignores_accents(con):
    assert tools.find_customers("Café Aurora", con=con)["count"] == 1


def test_aging_buckets_add_up(con, truth):
    out = tools.receivables_aging(con=con)
    t = out["totals"]
    assert t["current"] + t["d1_30"] + t["d31_60"] + t["d60_plus"] == pytest.approx(t["total"], abs=0.05)
    assert t["total"] == pytest.approx(truth.total_receivables(), abs=0.05)


def test_low_stock_matches(con, truth):
    names = {r["name"] for r in tools.low_stock("WH-N", con=con)["rows"]}
    assert names == set(truth.low_stock_names("WH-N"))


def test_bad_input_raises_clear_error(con):
    with pytest.raises(ValueError, match="end_date"):
        tools.sales_summary("2026-03-31", "2026-01-01", con=con)
    with pytest.raises(ValueError, match="not found"):
        tools.order_status("SO-99999", con=con)


def test_connection_is_read_only(con):
    import sqlite3
    with pytest.raises(sqlite3.OperationalError):
        con.execute("DELETE FROM orders")

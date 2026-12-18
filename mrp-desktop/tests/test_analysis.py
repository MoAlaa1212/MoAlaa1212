import pandas as pd
import pytest

from mrp_app.analysis.consumption import consumption_summary, monthly_consumption
from mrp_app.analysis.reorder import ReorderParams, abc_classes, recommendations, transfer_candidates


def moves(rows):
    return pd.DataFrame(rows, columns=["date", "item_code", "warehouse", "quantity", "movement_type"]).assign(
        date=lambda d: pd.to_datetime(d["date"])
    )


def test_transfers_count_per_warehouse_but_not_company_wide():
    m = moves([
        ("2026-11-01", "A", "CAI", 10, "issue"),
        ("2026-11-01", "A", "CAI", 5, "transfer_out"),
        ("2026-11-01", "A", "ALX", 5, "transfer_in"),
        ("2026-11-02", "A", "CAI", 2, "return"),
        ("2026-11-10", "A", "CAI", 100, "receipt"),
    ])
    wh = consumption_summary(m, "warehouse").set_index(["item_code", "warehouse"])
    co = consumption_summary(m, "company").set_index("item_code")
    assert wh.loc[("A", "CAI"), "total_qty"] == 13  # 10 + 5 - 2
    assert co.loc["A", "total_qty"] == 8  # 10 - 2


def test_average_uses_full_period_including_zero_days():
    m = moves([("2026-11-01", "A", "CAI", 30, "issue")])
    s = consumption_summary(m, start="2026-11-01", end="2026-11-30")
    assert s["avg_daily"].iloc[0] == pytest.approx(1.0)


def test_monthly_pivot():
    m = moves([("2026-10-05", "A", "CAI", 3, "issue"), ("2026-11-05", "A", "CAI", 4, "issue")])
    p = monthly_consumption(m, "company")
    assert list(p.columns) == ["item_code", "2026-10", "2026-11"]


def test_reorder_point_and_rounding():
    # Steady 10/day for 28 days -> std 0, so ROP = 10 * lead.
    m = moves([(f"2026-11-{d:02}", "A", "CAI", 10, "issue") for d in range(1, 29)])
    on_hand = pd.DataFrame({"item_code": ["A"], "warehouse": ["CAI"], "quantity": [50]})
    items = pd.DataFrame({"item_code": ["A"], "lead_time_days": [10], "moq": [0], "order_multiple": [25]})
    r = recommendations(m, on_hand, items, params=ReorderParams(review_period_days=7)).iloc[0]
    assert r["reorder_point"] == pytest.approx(100)
    assert r["status"] == "REORDER"
    # target 100 + 70 = 170, minus 50 available = 120 -> rounded up to 125
    assert r["suggested_qty"] == 125


def test_open_orders_suppress_reorder():
    m = moves([(f"2026-11-{d:02}", "A", "CAI", 10, "issue") for d in range(1, 29)])
    on_hand = pd.DataFrame({"item_code": ["A"], "warehouse": ["CAI"], "quantity": [50]})
    po = pd.DataFrame({"item_code": ["A"], "warehouse": ["CAI"], "quantity": [500]})
    items = pd.DataFrame({"item_code": ["A"], "lead_time_days": [10]})
    r = recommendations(m, on_hand, items, po).iloc[0]
    assert r["suggested_qty"] == 0
    assert r["status"] != "REORDER"


def test_dead_stock_and_transfer_candidates():
    m = moves([(f"2026-11-{d:02}", "A", "CAI", 10, "issue") for d in range(1, 29)])
    on_hand = pd.DataFrame({
        "item_code": ["A", "A", "B"], "warehouse": ["CAI", "ALX", "CAI"], "quantity": [0, 500, 7],
    })
    rec = recommendations(m, on_hand)
    status = rec.set_index(["item_code", "warehouse"])["status"]
    assert status[("A", "CAI")] == "REORDER"
    assert status[("A", "ALX")] == "DEAD"
    assert status[("B", "CAI")] == "DEAD"
    t = transfer_candidates(rec)
    assert list(t[["from_warehouse", "to_warehouse"]].iloc[0]) == ["ALX", "CAI"]


def test_abc():
    v = pd.Series({"x": 800, "y": 150, "z": 50})
    assert abc_classes(v, 0.8, 0.95).to_dict() == {"x": "A", "y": "B", "z": "C"}

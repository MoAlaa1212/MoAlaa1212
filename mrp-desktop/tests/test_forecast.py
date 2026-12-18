import numpy as np
import pandas as pd
import pytest

from mrp_app.analysis.forecast import ForecastParams, forecast_items, monthly_series
from mrp_app.analysis.reorder import ReorderParams, recommendations


def daily_moves(monthly: dict[str, float], item="A", wh="W"):
    """One issue per month on the 15th, plus a closing movement so months are complete."""
    rows = [(pd.Timestamp(m) + pd.Timedelta(days=14), item, wh, q, "issue") for m, q in monthly.items()]
    last = pd.Timestamp(list(monthly)[-1]) + pd.offsets.MonthEnd(0)
    rows.append((last, item, wh, 1, "receipt"))
    return pd.DataFrame(rows, columns=["date", "item_code", "warehouse", "quantity", "movement_type"])


def test_seasonal_item_peaks_in_its_season():
    months = pd.date_range("2024-01-01", periods=36, freq="MS")
    # Base 100, December triple, July half.
    q = {m.strftime("%Y-%m-%d"): 100 * (3.0 if m.month == 12 else 0.5 if m.month == 7 else 1.0) for m in months}
    s, monthly = forecast_items(daily_moves(q), params=ForecastParams(horizon=12))
    r = s.iloc[0]
    assert r["method"] == "SEASONAL"
    fc = monthly.set_index("month")["forecast"]
    assert fc[pd.Timestamp("2027-12-01")] > 2.2 * fc[pd.Timestamp("2027-03-01")]
    assert fc[pd.Timestamp("2027-07-01")] < 0.7 * fc[pd.Timestamp("2027-03-01")]
    assert r["accuracy"] > 0.9


def test_trend_item_keeps_growing_but_damped():
    months = pd.date_range("2026-01-01", periods=10, freq="MS")
    q = {m.strftime("%Y-%m-%d"): 100 + 20 * i for i, m in enumerate(months)}
    s, monthly = forecast_items(daily_moves(q))
    r = s.iloc[0]
    assert r["method"] == "TREND"
    assert r["next_month"] > 260  # last actual was 280, trend +20/month
    assert r["trend_pct_month"] > 0
    fc = monthly["forecast"].to_numpy()
    steps = np.diff(fc)
    assert (steps > 0).all() and steps[-1] < steps[0]  # damped


def test_short_history_uses_average():
    q = {"2026-09-01": 30, "2026-10-01": 60, "2026-11-01": 90}
    r = forecast_items(daily_moves(q))[0].iloc[0]
    assert r["method"] == "AVERAGE"
    assert r["next_month"] == pytest.approx((30 + 2 * 60 + 3 * 90) / 6)


def test_incomplete_last_month_is_left_out():
    m = pd.DataFrame(
        [(pd.Timestamp("2026-10-15"), "A", "W", 100, "issue"), (pd.Timestamp("2026-11-03"), "A", "W", 5, "issue")],
        columns=["date", "item_code", "warehouse", "quantity", "movement_type"],
    )
    wide, _ = monthly_series(m)
    assert list(wide.columns) == [pd.Timestamp("2026-10-01")]


def test_reorder_uses_forecast_demand():
    months = pd.date_range("2026-01-01", periods=10, freq="MS")
    q = {m.strftime("%Y-%m-%d"): 100 + 50 * i for i, m in enumerate(months)}  # strongly rising
    mv = daily_moves(q)
    oh = pd.DataFrame({"item_code": ["A"], "warehouse": ["W"], "quantity": [300]})
    fc_wh, _ = forecast_items(mv, "warehouse")
    with_fc = recommendations(mv, oh, forecast=fc_wh).iloc[0]
    without = recommendations(mv, oh, forecast=fc_wh, params=ReorderParams(use_forecast=False)).iloc[0]
    assert with_fc["demand_basis"] == "forecast" and without["demand_basis"] == "history"
    assert with_fc["reorder_point"] > without["reorder_point"]

"""Reorder recommendations from consumption, stock on hand and open orders.

For each item (per warehouse, or company-wide):

    safety_stock   = z(service_level) * sqrt(L * std_daily^2 + avg_daily^2 * std_lead^2)
                     (std_lead: spread of measured supplier lead time, 0 if unknown)
    reorder_point  = avg_daily * lead_time_days + safety_stock
    available      = on_hand + on_order
    target_stock   = reorder_point + avg_daily * review_period_days
    suggested_qty  = target_stock - available, if available <= reorder_point,
                     raised to MOQ and rounded up to the order multiple

Status: REORDER (at/below reorder point), WATCH (within one review period of it),
OK, OVERSTOCK (more cover than overstock_days), DEAD (stock but no demand).
ABC class ranks items by consumption value (qty * unit_cost; qty if no cost).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist

import numpy as np
import pandas as pd

from mrp_app.analysis.consumption import Level, consumption_summary, keys_for


@dataclass
class ReorderParams:
    default_lead_time_days: float = 30.0
    default_service_level: float = 0.95
    review_period_days: float = 7.0
    overstock_days: float = 180.0
    abc_a_share: float = 0.80
    abc_b_share: float = 0.95
    use_forecast: bool = True  # plan on forecast demand instead of the historical average
    demand_window_days: int = 365  # history used for the demand rate (0 = all of it)


def z_value(service_level: float) -> float:
    service_level = min(max(float(service_level), 0.5), 0.9999)
    return NormalDist().inv_cdf(service_level)


def _round_order(qty: float, moq: float, multiple: float) -> float:
    if qty <= 0:
        return 0.0
    if moq and moq > 0:
        qty = max(qty, moq)
    if multiple and multiple > 0:
        return float(math.ceil(qty / multiple - 1e-9) * multiple)
    return float(math.ceil(qty - 1e-9))


def abc_classes(values: pd.Series, a_share: float, b_share: float) -> pd.Series:
    """Classify by cumulative share of total value, largest first."""
    total = values.sum()
    if total <= 0:
        return pd.Series("C", index=values.index)
    order = values.sort_values(ascending=False)
    # Share of value held by items ranked *before* each item decides its class,
    # so the single biggest item is always A.
    before = (order.cumsum() - order) / total
    cls = np.where(before < a_share, "A", np.where(before < b_share, "B", "C"))
    return pd.Series(cls, index=order.index).reindex(values.index)


def recommendations(
    movements: pd.DataFrame,
    on_hand: pd.DataFrame,
    items: pd.DataFrame | None = None,
    open_orders: pd.DataFrame | None = None,
    level: Level = "warehouse",
    params: ReorderParams | None = None,
    start=None,
    end=None,
    forecast: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """`forecast` (from analysis.forecast.forecast_items) supplies forward-looking daily
    demand; when given and params.use_forecast is on, it replaces the historical average
    for reorder point, order quantity and cover. Variability still comes from history."""
    params = params or ReorderParams()
    keys = keys_for(level)

    cons = consumption_summary(movements, level=level, start=start, end=end)
    stock = on_hand.groupby(keys, as_index=False)["quantity"].sum().rename(columns={"quantity": "on_hand"})
    if open_orders is not None and not open_orders.empty:
        po = open_orders.groupby(keys, as_index=False)["quantity"].sum().rename(columns={"quantity": "on_order"})
    else:
        po = pd.DataFrame(columns=keys + ["on_order"])

    df = cons.merge(stock, on=keys, how="outer").merge(po, on=keys, how="left")
    for col in ("total_qty", "avg_daily", "std_daily", "on_hand", "on_order"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

    item_cols = ["item_code", "description", "unit_cost", "lead_time_days", "lead_time_std", "moq",
                 "order_multiple", "service_level"]
    if items is not None and not items.empty:
        df = df.merge(items[[c for c in item_cols if c in items.columns]], on="item_code", how="left")
    for col in item_cols[1:]:
        if col not in df.columns:
            df[col] = np.nan

    df["forecast_daily"] = np.nan
    if forecast is not None and not forecast.empty and params.use_forecast:
        fc = forecast[keys + ["forecast_daily", "method"]]
        fc = fc[fc["method"].isin(["TREND", "SEASONAL", "AVERAGE"])]
        df = df.drop(columns="forecast_daily").merge(fc.drop(columns="method"), on=keys, how="left")
    use_fc = df["forecast_daily"].notna() & (df["avg_daily"] > 0)
    d = df["forecast_daily"].where(use_fc, df["avg_daily"]).fillna(0.0)
    df["planning_daily"] = d
    df["demand_basis"] = np.where(use_fc, "forecast", np.where(df["avg_daily"] > 0, "history", ""))

    lead = df["lead_time_days"].fillna(params.default_lead_time_days)
    service = df["service_level"].fillna(params.default_service_level)
    z = service.map(z_value)

    lead_std = df["lead_time_std"].fillna(0.0)
    df["lead_time_days"] = lead
    df["safety_stock"] = z * np.sqrt(lead * df["std_daily"] ** 2 + d ** 2 * lead_std ** 2)
    df["reorder_point"] = d * lead + df["safety_stock"]
    df["available"] = df["on_hand"] + df["on_order"]
    df["days_of_cover"] = np.where(d > 0, df["on_hand"] / d.replace(0, np.nan), np.inf)
    target = df["reorder_point"] + d * params.review_period_days
    raw_qty = np.where(df["available"] <= df["reorder_point"], target - df["available"], 0.0)
    df["suggested_qty"] = [
        _round_order(q, m, mult) if a > 0 else 0.0
        for q, m, mult, a in zip(raw_qty, df["moq"].fillna(0), df["order_multiple"].fillna(0), d)
    ]

    watch_level = df["reorder_point"] + d * params.review_period_days
    conditions = [
        (d <= 0) & (df["on_hand"] > 0),
        (d > 0) & (df["available"] <= df["reorder_point"]),
        (d > 0) & (df["available"] <= watch_level),
        (d > 0) & (df["days_of_cover"] > params.overstock_days),
    ]
    df["status"] = np.select(conditions, ["DEAD", "REORDER", "WATCH", "OVERSTOCK"], default="OK")

    value = df["total_qty"] * df["unit_cost"].fillna(1.0)
    df["consumption_value"] = value
    df["abc"] = abc_classes(value, params.abc_a_share, params.abc_b_share)

    priority = {"REORDER": 0, "WATCH": 1, "DEAD": 2, "OVERSTOCK": 3, "OK": 4}
    df = df.sort_values(
        by=["status", "abc", "consumption_value"],
        key=lambda s: s.map(priority) if s.name == "status" else s,
        ascending=[True, True, False],
    )
    cols = keys + [
        "description", "status", "abc", "on_hand", "on_order", "available",
        "avg_daily", "forecast_daily", "demand_basis", "std_daily", "days_of_cover", "lead_time_days", "safety_stock",
        "reorder_point", "suggested_qty", "total_qty", "consumption_value",
    ]
    return df[cols].reset_index(drop=True)


def transfer_candidates(per_warehouse: pd.DataFrame) -> pd.DataFrame:
    """Items needing reorder in one warehouse while another holds excess.

    Suggests moving stock internally before buying more.
    """
    need = per_warehouse[per_warehouse["status"] == "REORDER"]
    excess = per_warehouse[per_warehouse["status"].isin(["OVERSTOCK", "DEAD"])]
    if need.empty or excess.empty:
        return pd.DataFrame(columns=["item_code", "from_warehouse", "to_warehouse", "excess_on_hand", "needed_qty"])
    pairs = need.merge(excess, on="item_code", suffixes=("_to", "_from"))
    return pd.DataFrame(
        {
            "item_code": pairs["item_code"],
            "from_warehouse": pairs["warehouse_from"],
            "to_warehouse": pairs["warehouse_to"],
            "excess_on_hand": pairs["on_hand_from"],
            "needed_qty": pairs["suggested_qty_to"],
        }
    )

"""Consumption (demand) per warehouse and company-wide.

Definitions
-----------
Warehouse demand = issues + transfers out - returns, at that warehouse.
Company demand   = issues - returns, across all warehouses. Internal transfers are
                   excluded because they move stock without consuming it.

Variability is measured on weekly buckets (zero-demand weeks included) and scaled to
a daily standard deviation, which the reorder calculation uses for safety stock.
"""

from __future__ import annotations

import math
from typing import Literal

import pandas as pd

from mrp_app.domain.schema import COMPANY_DEMAND_TYPES, WAREHOUSE_DEMAND_TYPES, MovementType

Level = Literal["warehouse", "company"]

SUMMARY_COLUMNS = [
    "total_qty",
    "avg_daily",
    "std_daily",
    "avg_monthly",
    "weeks_with_demand",
    "last_demand_date",
]


def _period(movements: pd.DataFrame, start, end) -> tuple[pd.Timestamp, pd.Timestamp]:
    start = pd.Timestamp(start) if start is not None else movements["date"].min()
    end = pd.Timestamp(end) if end is not None else movements["date"].max()
    return start.normalize(), end.normalize()


def demand_lines(movements: pd.DataFrame, level: Level = "warehouse") -> pd.DataFrame:
    """Movements that count as demand, with returns as negative quantities."""
    types = WAREHOUSE_DEMAND_TYPES if level == "warehouse" else COMPANY_DEMAND_TYPES
    wanted = {t.value for t in types} | {MovementType.RETURN.value}
    df = movements[movements["movement_type"].isin(wanted)].copy()
    df["demand"] = df["quantity"].astype(float).where(
        df["movement_type"] != MovementType.RETURN.value, -df["quantity"].astype(float)
    )
    return df


def keys_for(level: Level) -> list[str]:
    return ["item_code", "warehouse"] if level == "warehouse" else ["item_code"]


def consumption_summary(
    movements: pd.DataFrame,
    level: Level = "warehouse",
    start=None,
    end=None,
) -> pd.DataFrame:
    """One row per item (and warehouse at warehouse level) with demand statistics."""
    keys = keys_for(level)
    if movements.empty:
        return pd.DataFrame(columns=keys + SUMMARY_COLUMNS)

    start, end = _period(movements, start, end)
    days = max((end - start).days + 1, 1)
    df = demand_lines(movements, level)
    df = df[(df["date"] >= start) & (df["date"] <= end + pd.Timedelta(days=1) - pd.Timedelta(seconds=1))]
    if df.empty:
        return pd.DataFrame(columns=keys + SUMMARY_COLUMNS)

    # Weekly buckets over the full period so weeks with no demand count as zero.
    n_weeks = max(math.ceil(days / 7), 1)
    df["week"] = ((df["date"] - start).dt.days // 7).clip(upper=n_weeks - 1)
    weekly = df.groupby(keys + ["week"])["demand"].sum().unstack("week", fill_value=0.0)
    weekly = weekly.reindex(columns=range(n_weeks), fill_value=0.0)

    out = pd.DataFrame(index=weekly.index)
    out["total_qty"] = weekly.sum(axis=1)
    out["avg_daily"] = out["total_qty"] / days
    out["std_daily"] = (weekly.std(axis=1, ddof=1).fillna(0.0) / math.sqrt(7)) if n_weeks > 1 else 0.0
    out["avg_monthly"] = out["avg_daily"] * 30.4375
    out["weeks_with_demand"] = (weekly > 0).sum(axis=1)
    out["last_demand_date"] = df[df["demand"] > 0].groupby(keys)["date"].max()
    return out.reset_index()


def monthly_consumption(movements: pd.DataFrame, level: Level = "warehouse") -> pd.DataFrame:
    """Pivot: rows = item (+warehouse), columns = YYYY-MM, values = demand."""
    keys = keys_for(level)
    df = demand_lines(movements, level)
    if df.empty:
        return pd.DataFrame(columns=keys)
    df["month"] = df["date"].dt.to_period("M").astype(str)
    pivot = df.pivot_table(index=keys, columns="month", values="demand", aggfunc="sum", fill_value=0)
    pivot.columns.name = None
    return pivot.reset_index()


# ---------------------------------------------------------------------------------
# Who consumed it: cost center, department, work order, sales order, customer.
DIMENSIONS = {
    "cost_center": "Cost center",
    "department": "Requesting department",
    "work_order": "Work order",
    "sales_order": "Sales order",
    "customer": "Customer",
}
NOT_SET = "(not set)"


def available_dimensions(movements: pd.DataFrame) -> list[str]:
    """Dimensions the movement log actually fills in for some demand lines."""
    if movements.empty:
        return []
    d = demand_lines(movements, "company")
    return [k for k in DIMENSIONS if k in d.columns and d[k].notna().any()]


def _dimension_lines(movements: pd.DataFrame, dim: str, unit_cost: pd.Series | None) -> pd.DataFrame:
    d = demand_lines(movements, "company")
    if dim not in d.columns:
        d[dim] = None
    d["group"] = d[dim].astype("string").str.strip().replace("", pd.NA).fillna(NOT_SET).astype(str)
    cost = d["item_code"].map(unit_cost) if unit_cost is not None and len(unit_cost) else pd.Series(float("nan"), index=d.index)
    d["value"] = d["demand"] * cost.astype(float).fillna(0.0)
    d["month"] = d["date"].dt.to_period("M").astype(str)
    return d


def consumption_by(movements: pd.DataFrame, dim: str, unit_cost: pd.Series | None = None) -> dict[str, pd.DataFrame]:
    """Company-wide consumption (issues - returns) grouped by `dim`.

    Returns summary (one row per group), items (group x item) and monthly (value per
    group and month)."""
    empty = {"summary": pd.DataFrame(columns=["group", "lines", "items", "total_qty", "value", "share",
                                              "avg_monthly_value", "top_item", "last_date"]),
             "items": pd.DataFrame(columns=["group", "item_code", "lines", "total_qty", "value", "share_of_group"]),
             "monthly": pd.DataFrame(columns=["group"])}
    if movements.empty:
        return empty
    d = _dimension_lines(movements, dim, unit_cost)
    if d.empty:
        return empty
    months = max(d["month"].nunique(), 1)
    by_item = d.groupby(["group", "item_code"], as_index=False).agg(
        lines=("demand", "size"), total_qty=("demand", "sum"), value=("value", "sum"))
    has_value = by_item["value"].abs().sum() > 0
    weight = "value" if has_value else "total_qty"
    group_total = by_item.groupby("group")[weight].transform("sum")
    by_item["share_of_group"] = (by_item[weight] / group_total.where(group_total != 0)).fillna(0.0)
    by_item = by_item.sort_values(["group", weight], ascending=[True, False]).reset_index(drop=True)

    top = by_item.loc[by_item.groupby("group")[weight].idxmax(), ["group", "item_code"]].set_index("group")["item_code"]
    s = d.groupby("group").agg(lines=("demand", "size"), items=("item_code", "nunique"),
                               total_qty=("demand", "sum"), value=("value", "sum"), last_date=("date", "max"))
    total = s[weight].sum()
    s["share"] = s[weight] / total if total else 0.0
    s["avg_monthly_value"] = s["value"] / months
    s["top_item"] = top.reindex(s.index)
    s = s.sort_values(weight, ascending=False).reset_index()
    monthly = d.pivot_table(index="group", columns="month", values="value" if has_value else "demand",
                            aggfunc="sum", fill_value=0.0)
    monthly = monthly.reindex(s["group"]).reset_index()
    monthly.columns.name = None
    return {"summary": s[empty["summary"].columns], "items": by_item[empty["items"].columns], "monthly": monthly}

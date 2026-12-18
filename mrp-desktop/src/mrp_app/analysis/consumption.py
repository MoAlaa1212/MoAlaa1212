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

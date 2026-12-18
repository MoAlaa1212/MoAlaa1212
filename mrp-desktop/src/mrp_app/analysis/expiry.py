"""Batch (lot) stock, expiry status and FEFO checks.

Batch stock comes from the WMS snapshot when it has lots, else from the movement log
(net quantity per item, warehouse and lot). Expiry dates come from the WMS rows or, when
missing there, from movement rows of the same lot.

Status by days to expiry (from `as_of`, normally today):
    EXPIRED  < 0        CRITICAL <= critical_days     WARNING <= warning_days
    OK       later      NO EXPIRY  no date known

Value at risk (FEFO): batches of an item in a warehouse are used oldest expiry first at
the warehouse's daily demand. What can't be used before its expiry date is at risk:
    usable_i  = min(qty_i, max(0, demand_per_day * days_to_expiry_i - qty of earlier batches))
    at_risk_i = qty_i - usable_i          (all of it once expired)

FEFO violations (movement log with lots): an issue of a lot while a lot of the same item
and warehouse with an earlier expiry was still in stock, and issues of an expired lot.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from mrp_app.domain.schema import STOCK_SIGN, MovementType

BATCH_COLUMNS = [
    "item_code", "warehouse", "lot", "quantity", "expiry_date", "production_date", "days_to_expiry",
    "expiry_status", "fefo_rank", "usable_qty", "at_risk_qty", "at_risk_value", "source",
]
VIOLATION_COLUMNS = [
    "date", "item_code", "warehouse", "issue", "lot", "expiry_date", "quantity", "older_lot",
    "older_expiry", "reference",
]
STATUS_ORDER = ["EXPIRED", "CRITICAL", "WARNING", "OK", "NO EXPIRY"]


@dataclass
class ExpiryParams:
    critical_days: int = 30
    warning_days: int = 90


def _lot(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip().replace("", pd.NA)


def _lot_dates(movements: pd.DataFrame | None) -> pd.DataFrame:
    """Expiry and production date per item + lot from the movement log."""
    cols = ["item_code", "lot", "m_expiry", "m_production"]
    if movements is None or movements.empty or "lot" not in movements:
        return pd.DataFrame(columns=cols)
    m = movements.assign(lot=_lot(movements["lot"])).dropna(subset=["lot"])
    if m.empty:
        return pd.DataFrame(columns=cols)
    for c in ("expiry_date", "production_date"):
        if c not in m:
            m[c] = pd.NaT
    return m.groupby(["item_code", "lot"], as_index=False).agg(
        m_expiry=("expiry_date", "max"), m_production=("production_date", "min")
    )


def batch_stock(
    movements: pd.DataFrame | None,
    wms_stock: pd.DataFrame | None,
) -> pd.DataFrame:
    """Current stock per item, warehouse and lot, with expiry and production dates."""
    dates = _lot_dates(movements)
    out = pd.DataFrame(columns=["item_code", "warehouse", "lot", "quantity", "expiry_date", "production_date", "source"])
    if wms_stock is not None and not wms_stock.empty and "lot" in wms_stock and _lot(wms_stock["lot"]).notna().any():
        w = wms_stock.assign(lot=_lot(wms_stock["lot"]).fillna("(no lot)"))
        if "expiry_date" not in w:
            w["expiry_date"] = pd.NaT
        out = w.groupby(["item_code", "warehouse", "lot"], as_index=False).agg(
            quantity=("quantity", "sum"), expiry_date=("expiry_date", "min")
        )
        out["production_date"] = pd.NaT
        out["source"] = "WMS"
    elif movements is not None and not movements.empty and "lot" in movements:
        m = movements.assign(lot=_lot(movements["lot"])).dropna(subset=["lot"])
        if not m.empty:
            sign = m["movement_type"].map(STOCK_SIGN).fillna(0)
            m = m.assign(net=m["quantity"] * sign)
            out = m.groupby(["item_code", "warehouse", "lot"], as_index=False).agg(quantity=("net", "sum"))
            out = out[out["quantity"] > 1e-9]
            out["expiry_date"] = pd.NaT
            out["production_date"] = pd.NaT
            out["source"] = "movements"
    if out.empty:
        return out
    out = out.merge(dates, on=["item_code", "lot"], how="left")
    for col, src in (("expiry_date", "m_expiry"), ("production_date", "m_production")):
        out[col] = pd.to_datetime(out[col], errors="coerce").fillna(pd.to_datetime(out[src], errors="coerce"))
    return out.drop(columns=["m_expiry", "m_production"]).reset_index(drop=True)


def expiry_analysis(
    batches: pd.DataFrame,
    daily_demand: pd.DataFrame | None,
    items: pd.DataFrame | None,
    as_of: pd.Timestamp,
    params: ExpiryParams | None = None,
) -> pd.DataFrame:
    """Add expiry status, FEFO order and value at risk to batch stock.

    `daily_demand`: item_code, warehouse, planning_daily (or avg_daily)."""
    params = params or ExpiryParams()
    if batches.empty:
        return pd.DataFrame(columns=BATCH_COLUMNS)
    df = batches.copy()
    as_of = pd.Timestamp(as_of).normalize()
    df["expiry_date"] = pd.to_datetime(df["expiry_date"], errors="coerce")
    df["days_to_expiry"] = (df["expiry_date"] - as_of).dt.days
    dte = df["days_to_expiry"]
    df["expiry_status"] = np.select(
        [dte.isna(), dte < 0, dte <= params.critical_days, dte <= params.warning_days],
        ["NO EXPIRY", "EXPIRED", "CRITICAL", "WARNING"], default="OK",
    )
    demand_col = None
    if daily_demand is not None and not daily_demand.empty:
        demand_col = "planning_daily" if "planning_daily" in daily_demand else "avg_daily"
        df = df.merge(daily_demand[["item_code", "warehouse", demand_col]].rename(columns={demand_col: "_d"}),
                      on=["item_code", "warehouse"], how="left")
    else:
        df["_d"] = 0.0
    df["_d"] = df["_d"].fillna(0.0)

    df = df.sort_values(["item_code", "warehouse", "expiry_date"], na_position="last").reset_index(drop=True)
    df["fefo_rank"] = df.groupby(["item_code", "warehouse"]).cumcount() + 1
    # Expired batches can't be used, so they don't take up any of the demand.
    live = df["quantity"].where(df["days_to_expiry"].isna() | (df["days_to_expiry"] >= 0), 0.0)
    earlier = live.groupby([df["item_code"], df["warehouse"]]).cumsum() - live
    can_use = (df["_d"] * df["days_to_expiry"].clip(lower=0) - earlier).clip(lower=0)
    usable = np.minimum(df["quantity"], can_use)
    usable = usable.where(df["days_to_expiry"].notna(), df["quantity"])  # no expiry: never at risk
    usable = usable.where(df["days_to_expiry"].isna() | (df["days_to_expiry"] >= 0), 0.0)
    df["usable_qty"] = usable
    df["at_risk_qty"] = (df["quantity"] - usable).clip(lower=0)
    cost = (
        items.set_index("item_code")["unit_cost"]
        if items is not None and not items.empty and "unit_cost" in items else pd.Series(dtype=float)
    )
    df["at_risk_value"] = df["at_risk_qty"] * df["item_code"].map(cost).fillna(0.0)
    rank = {s: i for i, s in enumerate(STATUS_ORDER)}
    df = df.sort_values(["expiry_status", "days_to_expiry"], key=lambda s: s.map(rank) if s.name == "expiry_status" else s)
    return df[BATCH_COLUMNS].reset_index(drop=True)


def fefo_violations(movements: pd.DataFrame | None, batches: pd.DataFrame) -> pd.DataFrame:
    """Issues that broke first-expired-first-out, and issues of expired lots."""
    if movements is None or movements.empty or "lot" not in movements:
        return pd.DataFrame(columns=VIOLATION_COLUMNS)
    m = movements.assign(lot=_lot(movements["lot"])).dropna(subset=["lot"])
    if m.empty:
        return pd.DataFrame(columns=VIOLATION_COLUMNS)
    dates = _lot_dates(movements).rename(columns={"m_expiry": "expiry_date"})[["item_code", "lot", "expiry_date"]]
    if not batches.empty:
        extra = batches.dropna(subset=["expiry_date"])[["item_code", "lot", "expiry_date"]]
        dates = pd.concat([dates.dropna(subset=["expiry_date"]), extra]).drop_duplicates(["item_code", "lot"])
    m = m.drop(columns=[c for c in ("expiry_date",) if c in m]).merge(dates, on=["item_code", "lot"], how="left")
    m["net"] = m["quantity"] * m["movement_type"].map(STOCK_SIGN).fillna(0)
    has_receipts = set(map(tuple, m[m["net"] > 0][["item_code", "warehouse", "lot"]].values.tolist()))
    in_stock_now = (
        set(map(tuple, batches[batches["quantity"] > 0][["item_code", "warehouse", "lot"]].values.tolist()))
        if not batches.empty else set()
    )
    issues = m["movement_type"].isin([MovementType.ISSUE.value, MovementType.TRANSFER_OUT.value])
    rows = []
    for (item, wh), g in m.groupby(["item_code", "warehouse"]):
        g = g.sort_values("date")
        lots = dates[dates["item_code"] == item].set_index("lot")["expiry_date"].dropna()
        if not batches.empty:
            here = batches[(batches["item_code"] == item) & (batches["warehouse"] == wh)]
            lots = lots[lots.index.isin(set(here["lot"]) | set(g["lot"]))]
        balance = g.pivot_table(index="date", columns="lot", values="net", aggfunc="sum").fillna(0).cumsum()
        for _, r in g[issues.reindex(g.index, fill_value=False)].iterrows():
            ref = r.get("reference")
            if pd.notna(r["expiry_date"]) and r["date"] > r["expiry_date"]:
                rows.append([r["date"], item, wh, "EXPIRED LOT ISSUED", r["lot"], r["expiry_date"], r["quantity"],
                             None, pd.NaT, ref])
                continue
            if pd.isna(r["expiry_date"]):
                continue
            older = lots[(lots < r["expiry_date"]) & (lots.index != r["lot"]) & (lots >= r["date"])]
            for lot, exp in older.sort_values().items():
                if (item, wh, lot) in has_receipts:
                    before = balance.loc[balance.index < r["date"], lot] if lot in balance else pd.Series(dtype=float)
                    available = bool(len(before)) and before.iloc[-1] > 1e-9
                else:
                    available = (item, wh, lot) in in_stock_now
                if available:
                    rows.append([r["date"], item, wh, "NOT FEFO", r["lot"], r["expiry_date"], r["quantity"],
                                 lot, exp, ref])
                    break
    out = pd.DataFrame(rows, columns=VIOLATION_COLUMNS)
    return out.sort_values("date", ascending=False).reset_index(drop=True)

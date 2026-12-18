"""Supplier lead time measured from purchase orders and receipts.

A PO line's lead time is the days from its order date to its first receipt. The
receipt date comes from the PO export when it has one; otherwise from receipts in the
movement log that carry the same PO number and item.

Per PO line:   lead_days = first_receipt - order_date
               delay_days = first_receipt - due_date   (late when > grace_days)
Per item / supplier / item+supplier: lines, average, median, P90 and spread of lead
time, on-time %, average delay and fill rate (received / ordered).

The measured average replaces the item master lead time in replenishment once an item
has `min_samples` received lines, and its spread (std) is added to safety stock:
    safety_stock = z * sqrt(L * std_daily^2 + avg_daily^2 * std_lead^2)
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from mrp_app.domain.schema import MovementType

LINE_COLUMNS = [
    "po_number", "item_code", "supplier", "warehouse", "order_date", "due_date", "first_receipt",
    "last_receipt", "ordered_qty", "received_qty", "lead_days", "delay_days", "on_time", "status",
]
STAT_COLUMNS = [
    "po_lines", "received_lines", "avg_lead_days", "median_lead_days", "p90_lead_days", "std_lead_days",
    "min_lead_days", "max_lead_days", "on_time_pct", "avg_delay_days", "fill_rate", "last_order_date",
]


@dataclass
class LeadTimeParams:
    use_measured: bool = True  # plan on measured lead time when there are enough receipts
    min_samples: int = 3  # received PO lines needed before the measured value is used
    grace_days: int = 0  # a receipt this many days after the due date still counts as on time


def _key(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip().str.upper()


def po_lines(
    purchase_orders: pd.DataFrame | None,
    movements: pd.DataFrame | None,
    as_of: pd.Timestamp | None = None,
    params: LeadTimeParams | None = None,
) -> pd.DataFrame:
    """One row per PO line with its receipt dates, lead time and delay."""
    params = params or LeadTimeParams()
    if purchase_orders is None or purchase_orders.empty:
        return pd.DataFrame(columns=LINE_COLUMNS)
    po = purchase_orders.copy()
    for col in ("supplier", "warehouse", "quantity", "due_date", "receipt_date", "received_qty"):
        if col not in po.columns:
            po[col] = np.nan
    po["order_date"] = pd.to_datetime(po["order_date"], errors="coerce")
    po["due_date"] = pd.to_datetime(po["due_date"], errors="coerce")
    po["receipt_date"] = pd.to_datetime(po["receipt_date"], errors="coerce")
    po = po.dropna(subset=["order_date"])
    po["_po"] = _key(po["po_number"])
    po["_item"] = po["item_code"].astype(str)

    # Several rows of the same PO line (split deliveries) collapse to one line.
    lines = po.groupby(["_po", "_item"], as_index=False).agg(
        po_number=("po_number", "first"), item_code=("item_code", "first"),
        supplier=("supplier", "first"), warehouse=("warehouse", "first"),
        order_date=("order_date", "min"), due_date=("due_date", "min"),
        first_receipt=("receipt_date", "min"), last_receipt=("receipt_date", "max"),
        ordered_qty=("quantity", "sum"), received_qty=("received_qty", "sum"),
    )
    lines["ordered_qty"] = lines["ordered_qty"].where(lines["ordered_qty"] > 0)
    lines["received_qty"] = lines["received_qty"].where(lines["received_qty"] > 0)

    # Receipts from the movement log, matched by PO number and item.
    if movements is not None and not movements.empty and "po_number" in movements.columns:
        m = movements[
            (movements["movement_type"] == MovementType.RECEIPT.value)
            & movements["po_number"].notna() & (movements["quantity"] > 0)
        ]
        if not m.empty:
            m = m.assign(_po=_key(m["po_number"]), _item=m["item_code"].astype(str))
            if "supplier" not in m.columns:
                m["supplier"] = np.nan
            rec = m.groupby(["_po", "_item"], as_index=False).agg(
                m_first=("date", "min"), m_last=("date", "max"), m_qty=("quantity", "sum"),
                m_supplier=("supplier", "first"),
            )
            lines = lines.merge(rec, on=["_po", "_item"], how="left")
            lines["first_receipt"] = lines["first_receipt"].fillna(lines["m_first"])
            lines["last_receipt"] = lines["last_receipt"].fillna(lines["m_last"])
            lines["received_qty"] = lines["received_qty"].fillna(lines["m_qty"])
            lines["supplier"] = lines["supplier"].fillna(lines["m_supplier"])
            lines = lines.drop(columns=["m_first", "m_last", "m_qty", "m_supplier"])

    lines["lead_days"] = (lines["first_receipt"] - lines["order_date"]).dt.days
    lines.loc[lines["lead_days"] < 0, "lead_days"] = np.nan  # receipt before order: bad data
    lines["delay_days"] = (lines["first_receipt"] - lines["due_date"]).dt.days
    lines["on_time"] = np.where(
        lines["delay_days"].notna(), lines["delay_days"] <= params.grace_days, np.nan
    ).astype(object)
    as_of = (as_of or pd.Timestamp.today()).normalize()
    received = lines["first_receipt"].notna()
    full = received & (lines["ordered_qty"].isna() | (lines["received_qty"] >= lines["ordered_qty"] - 1e-9))
    late_open = ~received & lines["due_date"].notna() & (lines["due_date"] < as_of)
    lines["status"] = np.select(
        [full, received, late_open], ["RECEIVED", "PARTIAL", "LATE"], default="OPEN"
    )
    lines["supplier"] = lines["supplier"].fillna("(no supplier)")
    return lines[LINE_COLUMNS].sort_values(["order_date", "po_number"], ascending=[False, True]).reset_index(drop=True)


def lead_time_stats(lines: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Lead time statistics grouped by `by` (e.g. ["item_code"], ["supplier"])."""
    if lines.empty:
        return pd.DataFrame(columns=by + STAT_COLUMNS)
    rows = []
    for key, g in lines.groupby(by, dropna=False):
        lead = g["lead_days"].dropna()
        on_time = g["on_time"].dropna()
        ordered = g["ordered_qty"].sum()
        rows.append({
            **dict(zip(by, key if isinstance(key, tuple) else (key,))),
            "po_lines": len(g),
            "received_lines": int(lead.size),
            "avg_lead_days": lead.mean() if lead.size else np.nan,
            "median_lead_days": lead.median() if lead.size else np.nan,
            "p90_lead_days": lead.quantile(0.9) if lead.size else np.nan,
            "std_lead_days": lead.std(ddof=1) if lead.size > 1 else (0.0 if lead.size else np.nan),
            "min_lead_days": lead.min() if lead.size else np.nan,
            "max_lead_days": lead.max() if lead.size else np.nan,
            "on_time_pct": float(on_time.astype(bool).mean()) if on_time.size else np.nan,
            "avg_delay_days": g["delay_days"].dropna().mean() if g["delay_days"].notna().any() else np.nan,
            "fill_rate": float(g["received_qty"].sum() / ordered) if ordered > 0 else np.nan,
            "last_order_date": g["order_date"].max(),
        })
    out = pd.DataFrame(rows)
    return out.sort_values(["received_lines", "po_lines"], ascending=False).reset_index(drop=True)


def planning_lead_times(
    item_stats: pd.DataFrame, items: pd.DataFrame | None, default_days: float, params: LeadTimeParams
) -> pd.DataFrame:
    """Lead time each item is planned on: measured when there are enough receipts,
    otherwise the item master value, otherwise the default.

    Returns item_code, lead_time_days, lead_time_std, lead_time_source, master_lead_days."""
    codes = set(item_stats.get("item_code", [])) | set(items.get("item_code", []) if items is not None else [])
    df = pd.DataFrame({"item_code": sorted(codes, key=str)})
    master = (
        items.set_index("item_code")["lead_time_days"]
        if items is not None and not items.empty and "lead_time_days" in items else pd.Series(dtype=float)
    )
    df["master_lead_days"] = df["item_code"].map(master)
    st = item_stats.set_index("item_code") if not item_stats.empty else pd.DataFrame(columns=STAT_COLUMNS)
    measured = df["item_code"].map(st["avg_lead_days"]) if "avg_lead_days" in st else np.nan
    samples = df["item_code"].map(st["received_lines"]).fillna(0) if "received_lines" in st else 0
    spread = df["item_code"].map(st["std_lead_days"]) if "std_lead_days" in st else np.nan
    use = params.use_measured & (pd.Series(samples, index=df.index) >= params.min_samples) & pd.Series(measured, index=df.index).notna()
    df["lead_time_days"] = np.where(use, measured, df["master_lead_days"].fillna(default_days))
    df["lead_time_std"] = np.where(use, pd.Series(spread, index=df.index).fillna(0.0), 0.0)
    df["lead_time_source"] = np.where(use, "measured", np.where(df["master_lead_days"].notna(), "item master", "default"))
    df["measured_lead_days"] = measured
    df["measured_samples"] = samples
    return df

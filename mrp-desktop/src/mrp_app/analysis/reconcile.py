"""WMS vs ERP stock reconciliation.

Both sides are summed to item + warehouse and matched with a full outer join, so every
line that exists on either side appears once with a gap type:

    MATCH           quantities agree within tolerance
    QTY_DIFF        both sides have the line but the quantities differ
    MISSING_IN_WMS  ERP shows stock, WMS has no such item in that warehouse
    MISSING_IN_ERP  WMS holds stock the ERP doesn't know about in that warehouse
    UOM_MISMATCH    WMS unit of measure differs from the ERP item master
    NOT_IN_MASTER   item code is not in the ERP item master at all

A line can have more than one issue; `gap_type` holds the most important one and
`issues` lists all of them.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

GAP_ORDER = ["NOT_IN_MASTER", "MISSING_IN_ERP", "MISSING_IN_WMS", "UOM_MISMATCH", "QTY_DIFF", "MATCH"]

COLUMNS = [
    "item_code", "warehouse", "gap_type", "description", "erp_qty", "wms_qty", "difference",
    "difference_pct", "difference_value", "unit_cost", "wms_locations", "issues",
]


@dataclass
class ReconcileParams:
    abs_tolerance: float = 0.0  # quantity differences up to this are a match
    pct_tolerance: float = 0.0  # ... or up to this share of the ERP quantity (0.01 = 1 %)


def reconcile(
    erp_on_hand: pd.DataFrame,
    wms_stock: pd.DataFrame,
    items: pd.DataFrame | None = None,
    params: ReconcileParams | None = None,
) -> pd.DataFrame:
    params = params or ReconcileParams()
    keys = ["item_code", "warehouse"]
    if wms_stock is None or wms_stock.empty:
        return pd.DataFrame(columns=COLUMNS)

    erp = erp_on_hand.groupby(keys, as_index=False)["quantity"].sum().rename(columns={"quantity": "erp_qty"})
    wms = wms_stock.copy()
    if "location" not in wms.columns:
        wms["location"] = None
    agg = {"wms_qty": ("quantity", "sum"), "wms_locations": ("location", lambda s: s.dropna().nunique())}
    if "uom" in wms.columns:
        agg["wms_uom"] = ("uom", lambda s: ", ".join(sorted({str(u) for u in s.dropna()})))
    wms = wms.groupby(keys, as_index=False).agg(**agg)

    df = erp.merge(wms, on=keys, how="outer", indicator=True)
    df["erp_qty"] = df["erp_qty"].fillna(0.0)
    df["wms_qty"] = df["wms_qty"].fillna(0.0)
    df["wms_locations"] = df["wms_locations"].fillna(0).astype(int)

    has_master = items is not None and not items.empty
    master = items.set_index("item_code") if has_master else pd.DataFrame()
    df["description"] = df["item_code"].map(master["description"]) if "description" in master else None
    df["unit_cost"] = df["item_code"].map(master["unit_cost"]) if "unit_cost" in master else np.nan

    df["difference"] = df["wms_qty"] - df["erp_qty"]
    df["difference_pct"] = df["difference"] / df["erp_qty"].replace(0, np.nan)
    df["difference_value"] = df["difference"] * df["unit_cost"]

    tolerance = np.maximum(params.abs_tolerance, params.pct_tolerance * df["erp_qty"].abs())
    issues: list[list[str]] = [[] for _ in range(len(df))]

    def flag(mask: pd.Series, name: str) -> None:
        for i in np.flatnonzero(mask.to_numpy()):
            issues[i].append(name)

    if has_master:
        flag(~df["item_code"].isin(master.index), "NOT_IN_MASTER")
    flag((df["_merge"] == "right_only") & (df["wms_qty"] != 0), "MISSING_IN_ERP")
    flag((df["_merge"] == "left_only") & (df["erp_qty"] != 0), "MISSING_IN_WMS")
    if has_master and "uom" in master and "wms_uom" in df:
        erp_uom = df["item_code"].map(master["uom"]).fillna("").astype(str).str.upper()
        wms_uom = df["wms_uom"].fillna("").astype(str).str.upper()
        flag((erp_uom != "") & (wms_uom != "") & (erp_uom != wms_uom), "UOM_MISMATCH")
    flag((df["_merge"] == "both") & (df["difference"].abs() > tolerance + 1e-9), "QTY_DIFF")

    rank = {g: i for i, g in enumerate(GAP_ORDER)}
    df["issues"] = [", ".join(sorted(i, key=rank.get)) for i in issues]
    df["gap_type"] = [min(i, key=rank.get) if i else "MATCH" for i in issues]
    df = df.sort_values(
        ["gap_type", "difference_value", "difference"],
        key=lambda s: s.map(rank) if s.name == "gap_type" else -s.abs(),
    )
    return df[COLUMNS].reset_index(drop=True)


def reconcile_summary(rec: pd.DataFrame) -> pd.DataFrame:
    """Count and value of lines per gap type."""
    if rec.empty:
        return pd.DataFrame(columns=["gap_type", "lines", "abs_qty", "abs_value"])
    out = rec.groupby("gap_type").agg(
        lines=("item_code", "size"),
        abs_qty=("difference", lambda s: s.abs().sum()),
        abs_value=("difference_value", lambda s: s.abs().sum()),
    )
    return out.reindex([g for g in GAP_ORDER if g in out.index]).reset_index()

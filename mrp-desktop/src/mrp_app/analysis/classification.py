"""Inventory-control classification per item: movement class, XYZ, turnover.

Movement class (FSN-style, decided in this order):
    NO STOCK    no stock and never any demand (nothing to manage)
    DEAD        no demand for `dead_days` or more (stock on hand, or never consumed)
                or, with no stock left, no demand for `dead_days` (item has gone dead)
    NON-MOVING  stock on hand and no demand for `non_moving_days` or more
    FAST        used regularly (demand in at least `fast_min_months` of the last 12
                months) and, when there is stock, annual turnover >= `fast_turnover`
    SLOW        everything else that has demand

An item with no stock is never FAST just because it has no stock to turn over: one
issue a year is SLOW whatever the stock.

XYZ (demand variability, coefficient of variation of weekly demand):
    X <= xyz_x_cv  steady,  Y <= xyz_y_cv  variable,  Z above that  erratic.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class ClassParams:
    fast_turnover: float = 6.0  # turns per year (about 2 months of cover)
    non_moving_days: int = 90
    dead_days: int = 180
    fast_min_months: int = 4  # months with demand, out of the last 12
    xyz_x_cv: float = 0.5
    xyz_y_cv: float = 1.0


def movement_class(
    on_hand: pd.Series,
    turnover: pd.Series,
    days_since_demand: pd.Series,
    params: ClassParams,
    months_active: pd.Series | None = None,
) -> pd.Series:
    idle = days_since_demand.astype(float).fillna(np.inf)
    active = months_active.fillna(0) if months_active is not None else pd.Series(12, index=on_hand.index)
    stock = on_hand > 0
    regular = active >= params.fast_min_months
    conditions = [
        ~stock & np.isinf(idle),
        idle >= params.dead_days,
        stock & (idle >= params.non_moving_days),
        regular & (~stock | (turnover >= params.fast_turnover)),
    ]
    return pd.Series(
        np.select(conditions, ["NO STOCK", "DEAD", "NON-MOVING", "FAST"], default="SLOW"),
        index=on_hand.index,
    )


def xyz_class(avg_daily: pd.Series, std_daily: pd.Series, params: ClassParams) -> pd.Series:
    # Weekly CV = (std_daily * sqrt 7) / (avg_daily * 7)
    cv = (std_daily * np.sqrt(7)) / (avg_daily * 7).replace(0, np.nan)
    cls = np.where(cv <= params.xyz_x_cv, "X", np.where(cv <= params.xyz_y_cv, "Y", "Z"))
    return pd.Series(np.where(cv.isna(), "", cls), index=avg_daily.index)

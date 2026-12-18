"""Inventory-control classification per item: movement class, XYZ, turnover.

Movement class (FSN-style, decided in this order):
    DEAD        stock on hand and no demand for `dead_days` or more (or never)
    NON-MOVING  stock on hand and no demand for `non_moving_days` or more
    FAST        annual turnover >= `fast_turnover` (consumption / stock on hand)
    SLOW        everything else that has demand
    NO STOCK    no stock and no demand in the period (nothing to manage)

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
    xyz_x_cv: float = 0.5
    xyz_y_cv: float = 1.0


def movement_class(
    on_hand: pd.Series,
    turnover: pd.Series,
    days_since_demand: pd.Series,
    params: ClassParams,
) -> pd.Series:
    idle = days_since_demand.fillna(np.inf)
    conditions = [
        (on_hand > 0) & (idle >= params.dead_days),
        (on_hand > 0) & (idle >= params.non_moving_days),
        (on_hand <= 0) & np.isinf(idle),
        turnover >= params.fast_turnover,
    ]
    return pd.Series(
        np.select(conditions, ["DEAD", "NON-MOVING", "NO STOCK", "FAST"], default="SLOW"),
        index=on_hand.index,
    )


def xyz_class(avg_daily: pd.Series, std_daily: pd.Series, params: ClassParams) -> pd.Series:
    # Weekly CV = (std_daily * sqrt 7) / (avg_daily * 7)
    cv = (std_daily * np.sqrt(7)) / (avg_daily * 7).replace(0, np.nan)
    cls = np.where(cv <= params.xyz_x_cv, "X", np.where(cv <= params.xyz_y_cv, "Y", "Z"))
    return pd.Series(np.where(cv.isna(), "", cls), index=avg_daily.index)

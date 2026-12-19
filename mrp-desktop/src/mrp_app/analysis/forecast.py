"""Monthly demand forecasting per item with trend and seasonality.

Method chosen per item from how much history it has:

    >= 24 months   Holt-Winters style: seasonal indices + damped trend (SEASONAL)
    >=  6 months   Holt's damped linear trend (TREND)
    >=  1 month    weighted moving average of the last 3 months (AVERAGE)

Smoothing parameters are picked per item from a small grid by the lowest one-step-ahead
error on its own history. Accuracy is reported as 100 % − WAPE of those one-step
forecasts (weighted absolute percentage error), so items with lumpy demand show low
accuracy instead of hiding it.

Months with no demand count as zero. The last month is left out when it is incomplete
(the data stops before its end), so a half month doesn't look like a drop.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

import numpy as np
import pandas as pd

from mrp_app.analysis.consumption import Level, demand_lines, keys_for

ALPHAS = (0.2, 0.4, 0.6)
BETAS = (0.05, 0.15, 0.3)
PHI = 0.9  # trend damping: the trend fades instead of running away


@dataclass
class ForecastParams:
    horizon: int = 6  # months ahead
    min_seasonal_months: int = 24
    min_trend_months: int = 6


def monthly_series(movements: pd.DataFrame, level: Level = "company") -> tuple[pd.DataFrame, pd.Timestamp]:
    """Demand per item (and warehouse) per calendar month, zero-filled.

    Returns (wide frame: rows = keys, columns = month start Timestamps, last_month_complete_end).
    """
    keys = keys_for(level)
    df = demand_lines(movements, level)
    if df.empty:
        return pd.DataFrame(), pd.NaT
    last_date = movements["date"].max().normalize()
    df["month"] = df["date"].dt.to_period("M").dt.to_timestamp()
    wide = df.pivot_table(index=keys, columns="month", values="demand", aggfunc="sum", fill_value=0.0)
    months = pd.date_range(movements["date"].min().to_period("M").to_timestamp(), last_date.to_period("M").to_timestamp(), freq="MS")
    wide = wide.reindex(columns=months, fill_value=0.0)
    month_end = last_date + pd.offsets.MonthEnd(0)
    if last_date < month_end and wide.shape[1] > 1:
        wide = wide.iloc[:, :-1]  # incomplete last month
    return wide.clip(lower=0), last_date


def _holt(y: np.ndarray, alpha: float, beta: float, phi: float = PHI) -> tuple[np.ndarray, float, float]:
    """Damped Holt. Returns (one-step fitted values, final level, final trend)."""
    level, trend = y[0], (y[min(3, len(y) - 1)] - y[0]) / max(min(3, len(y) - 1), 1)
    fitted = np.empty_like(y)
    for t, v in enumerate(y):
        fitted[t] = level + phi * trend
        new_level = alpha * v + (1 - alpha) * (level + phi * trend)
        trend = beta * (new_level - level) + (1 - beta) * phi * trend
        level = new_level
    return fitted, level, trend


def _project(level: float, trend: float, horizon: int, phi: float = PHI) -> np.ndarray:
    damp = np.cumsum(phi ** np.arange(1, horizon + 1))
    return level + trend * damp


def _seasonal_indices(y: np.ndarray, months: pd.DatetimeIndex) -> np.ndarray:
    """Multiplicative index per calendar month (mean 1), from ratio to a 12-month average."""
    s = pd.Series(y, index=months)
    base = s.rolling(12, center=True, min_periods=12).mean()
    ratio = (s / base.replace(0, np.nan)).dropna()
    idx = ratio.groupby(ratio.index.month).mean().reindex(range(1, 13)).fillna(1.0)
    idx = idx.clip(0.2, 5.0)
    return (idx / idx.mean()).to_numpy()


def _wape(actual: np.ndarray, fitted: np.ndarray, skip: int) -> float:
    a, f = actual[skip:], fitted[skip:]
    denom = np.abs(a).sum()
    return float(np.abs(a - f).sum() / denom) if denom > 0 else np.nan


def forecast_one(y: np.ndarray, months: pd.DatetimeIndex, params: ForecastParams) -> dict:
    n = len(y)
    future = pd.date_range(months[-1] + pd.offsets.MonthBegin(1), periods=params.horizon, freq="MS")
    if n == 0 or y.sum() <= 0:
        return {"method": "NO DEMAND", "forecast": np.zeros(params.horizon), "future": future,
                "wape": np.nan, "trend_pct": 0.0, "seasonal": False}

    if n < params.min_trend_months:
        w = np.arange(1, min(3, n) + 1, dtype=float)
        avg = float(np.dot(y[-len(w):], w) / w.sum())
        fitted = pd.Series(y).shift(1).rolling(3, min_periods=1).mean().fillna(y[0]).to_numpy()
        return {"method": "AVERAGE", "forecast": np.full(params.horizon, avg), "future": future,
                "wape": _wape(y, fitted, 1), "trend_pct": 0.0, "seasonal": False}

    seasonal = n >= params.min_seasonal_months
    idx = _seasonal_indices(y, months) if seasonal else np.ones(12)
    hist_idx = idx[months.month - 1]
    deseason = y / hist_idx

    best = None
    for a, b in product(ALPHAS, BETAS):
        fitted, level, trend = _holt(deseason, a, b)
        err = _wape(y, fitted * hist_idx, 3)
        if best is None or (np.nan_to_num(err, nan=9e9) < np.nan_to_num(best[0], nan=9e9)):
            best = (err, level, trend)
    err, level, trend = best
    fc = _project(level, trend, params.horizon) * idx[future.month - 1]
    trend_pct = float(trend / level) if level > 0 else 0.0
    return {"method": "SEASONAL" if seasonal else "TREND", "forecast": np.clip(fc, 0, None), "future": future,
            "wape": err, "trend_pct": trend_pct, "seasonal": seasonal}


def forecast_items(
    movements: pd.DataFrame, level: Level = "company", params: ForecastParams | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Forecast every item.

    Returns (summary, monthly):
      summary: keys, method, history_months, avg_month, next_month, next_3_months,
               forecast_daily (average per day over the horizon), trend_pct_month,
               seasonal, accuracy
      monthly: keys, month, forecast (long format, for charts and export)
    """
    params = params or ForecastParams()
    keys = keys_for(level)
    wide, _ = monthly_series(movements, level)
    cols = keys + ["method", "history_months", "avg_month", "next_month", "next_3_months",
                   "forecast_daily", "trend_pct_month", "seasonal", "accuracy"]
    if wide.empty:
        return pd.DataFrame(columns=cols), pd.DataFrame(columns=keys + ["month", "forecast"])
    months = pd.DatetimeIndex(wide.columns)
    rows, monthly = [], []
    for key, values in wide.iterrows():
        y = values.to_numpy(dtype=float)
        # History starts at the item's first demand.
        first = int(np.argmax(y > 0)) if (y > 0).any() else len(y)
        y_i, m_i = y[first:], months[first:]
        r = forecast_one(y_i, m_i if len(m_i) else months[-1:], params)
        key = key if isinstance(key, tuple) else (key,)
        days = (r["future"][-1] + pd.offsets.MonthEnd(0) - r["future"][0]).days + 1
        rows.append(dict(zip(keys, key)) | {
            "method": r["method"],
            "history_months": len(y_i),
            "avg_month": float(y_i.mean()) if len(y_i) else 0.0,
            "next_month": float(r["forecast"][0]),
            "next_3_months": float(r["forecast"][:3].sum()),
            "forecast_daily": float(r["forecast"].sum() / days),
            "trend_pct_month": r["trend_pct"],
            "seasonal": r["seasonal"],
            "accuracy": (1 - r["wape"]) if r["wape"] == r["wape"] else np.nan,
        })
        for m, v in zip(r["future"], r["forecast"]):
            monthly.append(dict(zip(keys, key)) | {"month": m, "forecast": float(v)})
    summary = pd.DataFrame(rows, columns=cols)
    summary["accuracy"] = summary["accuracy"].clip(lower=0)
    return summary, pd.DataFrame(monthly)

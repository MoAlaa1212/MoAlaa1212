"""Read-only Qt table model over a pandas DataFrame."""

from __future__ import annotations

import math

import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor, QFont

from mrp_app.i18n import tr
from mrp_app.ui.style import CLASS_COLORS, GAP_COLORS, GOLD, MUTED, ROW_ALERT, STATUS_COLORS

BADGE_COLUMNS = {
    "status": STATUS_COLORS,
    "reorder_status": STATUS_COLORS,
    "expiry_status": STATUS_COLORS,
    "issue": STATUS_COLORS,
    "movement_class": CLASS_COLORS,
    "gap_type": GAP_COLORS,
    "abc": {"A": GOLD, "B": "#B39DDB", "C": MUTED},
}
ROW_TINT = {"REORDER": QColor(ROW_ALERT)}
HEADER_OVERRIDES = {
    "abc": "ABC", "xyz": "XYZ", "uom": "UoM", "moq": "MOQ", "erp_qty": "ERP qty",
    "wms_qty": "WMS qty", "wms_gap_lines": "WMS gaps", "wms_gap_qty": "WMS gap qty",
    "wms_locations": "WMS bins", "difference_pct": "Difference %",
    "trend_pct_month": "Trend / month", "forecast_accuracy": "Forecast accuracy",
    "forecast_next_month": "Forecast next month", "forecast_next_3_months": "Forecast 3 months",
    "on_time_pct": "On time", "p90_lead_days": "P90 lead days", "po_lines": "PO lines",
    "po_receipts": "PO receipts", "po_number": "PO number", "fefo_rank": "FEFO order",
    "change_pct": "vs year before", "months_active": "Months used", "avg_per_month": "Avg / month",
    "consumption_12m": "Consumption 12 months", "avg_monthly_12m": "Avg / month (12 m)",
    "months_active_12m": "Months used (12 m)", "consumption_ytd": "Consumption YTD",
    "consumption_prev_ytd": "Same period last year", "max_stock": "Max stock",
    "stockout_date": "Runs out on", "planning_daily": "Planning demand / day", "in_master": "In item master",
}
PERCENT_COLUMNS = {"difference_pct", "trend_pct_month", "change_pct"}
SHARE_COLUMNS = {"accuracy", "forecast_accuracy", "on_time_pct", "fill_rate", "share", "share_of_group"}
BOLD = QFont()
BOLD.setBold(True)


# Columns whose values are codes the app writes (statuses, methods): shown translated.
TRANSLATED_VALUES = {"table_name", "method", "forecast_method", "lead_time_source", "demand_basis", "movement_class"}


def header_label(name: str) -> str:
    return tr(HEADER_OVERRIDES.get(name, name.replace("_", " ").capitalize()))


class DataFrameModel(QAbstractTableModel):
    def __init__(self, df: pd.DataFrame | None = None, parent=None):
        super().__init__(parent)
        self._df = df if df is not None else pd.DataFrame()
        self._status_col: str | None = None

    def set_frame(self, df: pd.DataFrame) -> None:
        self.beginResetModel()
        self._df = df.reset_index(drop=True)
        self._status_col = next((c for c in ("status", "reorder_status") if c in self._df.columns), None)
        self.endResetModel()

    def frame(self) -> pd.DataFrame:
        return self._df

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802 (Qt API)
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._df.columns)

    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        col = self._df.columns[index.column()]
        value = self._df.iat[index.row(), index.column()]
        if role == Qt.DisplayRole:
            if isinstance(value, str) and (col in BADGE_COLUMNS or col in TRANSLATED_VALUES):
                return tr(value)
            return self._format(value, col)
        if role == Qt.UserRole:  # raw value, used for sorting
            if isinstance(value, pd.Timestamp):
                return value.timestamp()
            if value is None or (not isinstance(value, str) and pd.isna(value)):
                return None
            return value
        if role == Qt.TextAlignmentRole and isinstance(value, (int, float)) and col not in BADGE_COLUMNS:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if col in BADGE_COLUMNS and isinstance(value, str):
            if role == Qt.ForegroundRole and value in BADGE_COLUMNS[col]:
                return QColor(BADGE_COLUMNS[col][value])
            if role == Qt.FontRole:
                return BOLD
        if role == Qt.BackgroundRole and self._status_col:
            return ROW_TINT.get(self._df.at[index.row(), self._status_col])
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return header_label(str(self._df.columns[section]))
        return None

    @staticmethod
    def _format(value, col: str = "") -> str:
        if value is None or value is pd.NaT or (isinstance(value, float) and math.isnan(value)):
            return ""
        if isinstance(value, pd.Timestamp):
            return value.strftime("%Y-%m-%d")
        if isinstance(value, float):
            if math.isinf(value):
                return "∞"
            if col in PERCENT_COLUMNS:
                return f"{value:+.1%}"
            if col in SHARE_COLUMNS:
                return f"{value:.0%}"
            if value == int(value) or abs(value) >= 100:
                return f"{value:,.0f}"
            return f"{value:,.2f}"
        return str(value)

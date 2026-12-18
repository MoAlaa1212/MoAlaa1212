"""Read-only Qt table model over a pandas DataFrame."""

from __future__ import annotations

import math

import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor

STATUS_COLORS = {
    "REORDER": QColor("#f8d7da"),
    "WATCH": QColor("#fff3cd"),
    "OVERSTOCK": QColor("#d1ecf1"),
    "DEAD": QColor("#e2e3e5"),
}

HEADER_OVERRIDES = {"abc": "ABC", "uom": "UoM", "moq": "MOQ"}


class DataFrameModel(QAbstractTableModel):
    def __init__(self, df: pd.DataFrame | None = None, parent=None):
        super().__init__(parent)
        self._df = df if df is not None else pd.DataFrame()

    def set_frame(self, df: pd.DataFrame) -> None:
        self.beginResetModel()
        self._df = df.reset_index(drop=True)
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
        value = self._df.iat[index.row(), index.column()]
        if role == Qt.DisplayRole:
            return self._format(value)
        if role == Qt.UserRole:  # raw value, used for sorting
            if isinstance(value, pd.Timestamp):
                return value.timestamp()
            return value if not pd.isna(value) else None
        if role == Qt.TextAlignmentRole and isinstance(value, (int, float)):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.BackgroundRole and "status" in self._df.columns:
            return STATUS_COLORS.get(self._df.at[index.row(), "status"])
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            name = str(self._df.columns[section])
            return HEADER_OVERRIDES.get(name, name.replace("_", " ").capitalize())
        return str(section + 1)

    @staticmethod
    def _format(value) -> str:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return ""
        if isinstance(value, pd.Timestamp):
            return value.strftime("%Y-%m-%d")
        if isinstance(value, float):
            if math.isinf(value):
                return "∞"
            return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.2f}"
        return str(value)

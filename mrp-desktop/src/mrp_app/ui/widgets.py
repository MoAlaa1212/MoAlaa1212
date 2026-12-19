"""Reusable widgets: KPI cards, searchable tables, simple bar charts."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCharts import QBarCategoryAxis, QBarSet, QChart, QChartView, QStackedBarSeries, QValueAxis
from PySide6.QtCore import QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mrp_app.i18n import tr
from mrp_app.ui.style import ACCENT, BORDER, GOLD, IVORY, MUTED
from mrp_app.ui.table_model import DataFrameModel, header_label


def money(v: float) -> str:
    if v != v:  # NaN
        return "–"
    if abs(v) >= 1_000_000:
        return f"{v / 1_000_000:,.2f} M"
    if abs(v) >= 10_000:
        return f"{v / 1_000:,.1f} K"
    return f"{v:,.0f}"


def page_header(title: str, subtitle: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 6)
    lay.setSpacing(2)
    eyebrow = QLabel(tr("RETHINKING  ·  MRP ANALYZER"))
    eyebrow.setObjectName("PageEyebrow")
    lay.addWidget(eyebrow)
    t = QLabel(tr(title))
    t.setObjectName("PageTitle")
    s = QLabel(tr(subtitle))
    s.setObjectName("PageSubtitle")
    s.setWordWrap(True)
    lay.addWidget(t)
    lay.addWidget(s)
    return w


def section_title(text: str) -> QLabel:
    lbl = QLabel(tr(text))
    lbl.setObjectName("SectionTitle")
    return lbl


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 12, 16, 12)


class KpiCard(Card):
    clicked = Signal()

    def __init__(self, title: str, accent: str = ACCENT, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"#Card {{ border-left: 3px solid {accent}; }}")
        self.title = QLabel(tr(title).upper())
        self.title.setObjectName("CardTitle")
        self.value = QLabel("–")
        self.value.setObjectName("CardValue")
        self.note = QLabel("")
        self.note.setObjectName("CardNote")
        for w in (self.title, self.value, self.note):
            self.body.addWidget(w)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(170)

    def set(self, value: str, note: str = "") -> None:
        self.value.setText(tr(value))
        self.note.setText(tr(note))

    def mouseReleaseEvent(self, event):  # noqa: N802
        self.clicked.emit()
        super().mouseReleaseEvent(event)


class _Filter(QSortFilterProxyModel):
    """Text search across all columns plus exact-match filters on chosen columns."""

    def __init__(self):
        super().__init__()
        self.text = ""
        self.exact: dict[int, str] = {}

    def filterAcceptsRow(self, row, parent):  # noqa: N802
        model = self.sourceModel()
        for col, wanted in self.exact.items():
            # Compare raw values: the shown text may be translated.
            if wanted and str(model.index(row, col, parent).data(Qt.UserRole)) != wanted:
                return False
        if not self.text:
            return True
        needle = self.text.lower()
        return any(
            needle in str(model.index(row, c, parent).data(Qt.DisplayRole)).lower()
            for c in range(model.columnCount())
        )


class DataTable(QWidget):
    """Table with a search box and optional drop-down filters.

    Double-clicking a row emits `item_activated(item_code)` when the table has an
    item_code column: that is how every page links to the Item 360 view.
    """

    item_activated = Signal(str)

    def __init__(self, filters: tuple[str, ...] = (), search: bool = True, parent=None):
        super().__init__(parent)
        self.model = DataFrameModel()
        self.proxy = _Filter()
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.UserRole)
        self.view = QTableView()
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(-1, Qt.AscendingOrder)  # keep engine order until clicked
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.verticalHeader().setVisible(False)
        self.view.verticalHeader().setDefaultSectionSize(30)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.setShowGrid(False)
        self.view.doubleClicked.connect(self._activated)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._text_changed)
        self.search.setMaximumWidth(320)
        if search:
            bar.addWidget(self.search)
        self.filter_boxes: dict[str, QComboBox] = {}
        for name in filters:
            box = QComboBox()
            box.setMinimumWidth(140)
            box.currentIndexChanged.connect(self._apply_filters)
            self.filter_boxes[name] = box
            bar.addWidget(box)
        bar.addStretch()
        self.count = QLabel()
        self.count.setObjectName("CardNote")
        bar.addWidget(self.count)
        lay.addLayout(bar)
        lay.addWidget(self.view)

    def set_frame(self, df: pd.DataFrame) -> None:
        self.model.set_frame(df)
        for name, box in self.filter_boxes.items():
            current = box.currentData()
            box.blockSignals(True)
            box.clear()
            box.addItem(tr(f"{header_label(name)}: all"), "")
            if name in df.columns:
                for v in [v for v in df[name].dropna().unique() if str(v)]:
                    box.addItem(tr(str(v)), str(v))
            idx = box.findData(current)
            box.setCurrentIndex(idx if idx >= 0 else 0)
            box.blockSignals(False)
        self._apply_filters()
        self.view.resizeColumnsToContents()
        for c in range(self.model.columnCount()):
            self.view.setColumnWidth(c, min(max(self.view.columnWidth(c) + 12, 70), 260))

    def set_filter(self, column: str, value: str) -> None:
        box = self.filter_boxes.get(column)
        if box is not None:
            idx = box.findData(value)
            box.setCurrentIndex(idx if idx >= 0 else 0)

    def frame(self) -> pd.DataFrame:
        """The rows currently visible (after search and filters)."""
        df = self.model.frame()
        rows = [self.proxy.mapToSource(self.proxy.index(r, 0)).row() for r in range(self.proxy.rowCount())]
        return df.iloc[rows] if len(df) else df

    def _text_changed(self, text: str) -> None:
        self.proxy.text = text.strip()
        self.proxy.invalidate()
        self._update_count()

    def _apply_filters(self) -> None:
        cols = list(self.model.frame().columns)
        self.proxy.exact = {
            cols.index(name): box.currentData() or ""
            for name, box in self.filter_boxes.items()
            if name in cols
        }
        self.proxy.invalidate()
        self._update_count()

    def _update_count(self) -> None:
        self.count.setText(tr(f"{self.proxy.rowCount():,} of {self.model.rowCount():,} rows"))

    def _activated(self, index) -> None:
        df = self.model.frame()
        if "item_code" in df.columns:
            row = self.proxy.mapToSource(index).row()
            self.item_activated.emit(str(df.iloc[row]["item_code"]))


class BarChart(QChartView):
    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setRenderHint(QPainter.Antialiasing)
        self.setMinimumHeight(200)
        self.setStyleSheet("background: transparent;")
        self._new_chart()

    def _new_chart(self) -> QChart:
        # A fresh chart per update: reusing one leaves stale axes drawn underneath.
        chart = QChart()
        chart.legend().hide()
        chart.setBackgroundVisible(False)
        chart.setPlotAreaBackgroundVisible(False)
        chart.layout().setContentsMargins(0, 0, 0, 0)
        chart.setBackgroundRoundness(0)
        old = self.chart()
        self.setChart(chart)
        if old is not None and old is not chart:
            old.deleteLater()
        return chart

    def set_data(self, labels: list[str], values: list[float], colors: list[str] | None = None) -> None:
        chart = self._new_chart()
        if not values:
            return
        # A stacked series with one set per colour gives each bar its own colour
        # while keeping full-width bars.
        series = QStackedBarSeries()
        colors = colors or [ACCENT] * len(values)
        groups: dict[str, list[float]] = {}
        for i, c in enumerate(colors):
            groups.setdefault(c, [0.0] * len(values))[i] = float(values[i])
        for c, vals in groups.items():
            s = QBarSet("")
            s.append(vals)
            s.setColor(QColor(c))
            s.setBorderColor(QColor(c))
            series.append(s)
        series.setBarWidth(0.65)
        chart.addSeries(series)
        x = QBarCategoryAxis()
        x.append(labels)
        y = QValueAxis()
        y.setRange(0, max(list(values) + [1]) * 1.1)
        y.applyNiceNumbers()
        y.setLabelFormat("%.0f")
        for axis in (x, y):
            axis.setLabelsColor(QColor(MUTED))
            axis.setLinePenColor(QColor(BORDER))
            axis.setGridLineColor(QColor(BORDER))
        x.setGridLineVisible(False)
        if len(labels) > 8:  # many months: smaller, slanted labels so none are cut to "..."
            f = x.labelsFont()
            f.setPointSizeF(7)
            x.setLabelsFont(f)
        if len(labels) > 14:
            x.setLabelsAngle(-45)
        chart.addAxis(x, Qt.AlignBottom)
        chart.addAxis(y, Qt.AlignLeft)
        series.attachAxis(x)
        series.attachAxis(y)

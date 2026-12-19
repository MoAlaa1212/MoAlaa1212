"""The app's pages. Each page shows one module and links to Item 360 by item code."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mrp_app.analysis.consumption import DIMENSIONS, NOT_SET
from mrp_app.i18n import tr
from mrp_app.analysis.engine import MOVEMENT_CLASSES, Analysis, Settings
from mrp_app.analysis.reconcile import GAP_ORDER
from mrp_app.ui.style import CLASS_COLORS, GAP_COLORS, GOLD, MUTED, STATUS_COLORS
from mrp_app.ui.widgets import BarChart, Card, DataTable, KpiCard, money, page_header, section_title

LEVELS = {"Per warehouse": "warehouse", "Company-wide": "company"}
CHART_GAP_LABELS = {
    "MATCH": "Match", "QTY_DIFF": "Qty", "UOM_MISMATCH": "UoM",
    "MISSING_IN_WMS": "No WMS", "MISSING_IN_ERP": "No ERP", "NOT_IN_MASTER": "No master",
}
GAP_LABELS = {
    "MATCH": "Matched",
    "QTY_DIFF": "Quantity differs",
    "UOM_MISMATCH": "Unit mismatch",
    "MISSING_IN_WMS": "Missing in WMS",
    "MISSING_IN_ERP": "Missing in ERP",
    "NOT_IN_MASTER": "Not in item master",
}


def item_label(code, desc, brand=None) -> str:
    """"CODE  ·  Name  ·  Brand" for pickers and search."""
    parts = [str(code)] + [x.strip() for x in (desc, brand) if isinstance(x, str) and x.strip()]
    return "  ·  ".join(parts)


def contains_completer(combo: QComboBox) -> None:
    """Typing any part of the code, name or brand lists matching items."""
    c = QCompleter(combo.model(), combo)
    c.setCaseSensitivity(Qt.CaseInsensitive)
    c.setFilterMode(Qt.MatchContains)
    c.setCompletionMode(QCompleter.PopupCompletion)
    combo.setCompleter(c)


class Page(QWidget):
    """Base page: title, subtitle, content area. Emits `open_item` to go to Item 360."""

    open_item = Signal(str)
    navigate = Signal(str, dict)  # page key, filters

    title = ""
    subtitle = ""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(28, 20, 28, 20)
        self.lay.setSpacing(12)
        self.lay.addWidget(page_header(self.title, self.subtitle))
        self.analysis: Analysis | None = None

    def table(self, filters: tuple[str, ...] = ()) -> DataTable:
        t = DataTable(filters)
        t.item_activated.connect(self.open_item)
        return t

    def update_analysis(self, analysis: Analysis) -> None:
        self.analysis = analysis

    def export_frames(self) -> dict[str, pd.DataFrame]:
        return {}

    def apply_filters(self, filters: dict) -> None:
        pass


# ---------------------------------------------------------------------------------
class DashboardPage(Page):
    title = "Dashboard"
    subtitle = "Inventory health at a glance. Click a card to see the items behind it."

    def __init__(self, parent=None):
        super().__init__(parent)
        grid = QGridLayout()
        grid.setSpacing(12)
        self.cards = {
            "value": KpiCard("STOCK VALUE", GOLD),
            "reorder": KpiCard("LINES TO REORDER", STATUS_COLORS["REORDER"]),
            "transfer": KpiCard("TRANSFER BEFORE BUYING", "#56CCF2"),
            "fast": KpiCard("FAST-MOVING STOCK", CLASS_COLORS["FAST"]),
            "slow": KpiCard("SLOW-MOVING STOCK", CLASS_COLORS["SLOW"]),
            "idle": KpiCard("NON-MOVING + DEAD STOCK", CLASS_COLORS["DEAD"]),
            "gaps": KpiCard("WMS VS ERP GAPS", GAP_COLORS["MISSING_IN_ERP"]),
            "match": KpiCard("WMS MATCH RATE", GAP_COLORS["MATCH"]),
        }
        targets = {
            "value": ("items", {}),
            "reorder": ("replenishment", {"status": "REORDER"}),
            "transfer": ("replenishment", {}),
            "fast": ("health", {"movement_class": "FAST"}),
            "slow": ("health", {"movement_class": "SLOW"}),
            "idle": ("health", {"movement_class": "DEAD"}),
            "gaps": ("wms", {}),
            "match": ("wms", {}),
        }
        for i, (key, card) in enumerate(self.cards.items()):
            grid.addWidget(card, i // 4, i % 4)
            page, filt = targets[key]
            card.clicked.connect(lambda p=page, f=filt: self.navigate.emit(p, f))
        self.lay.addLayout(grid)

        charts = QHBoxLayout()
        c1, c2 = Card(), Card()
        c1.body.addWidget(section_title("Stock value by movement class"))
        self.class_chart = BarChart()
        c1.body.addWidget(self.class_chart)
        c2.body.addWidget(section_title("WMS vs ERP lines by result"))
        self.gap_chart = BarChart()
        c2.body.addWidget(self.gap_chart)
        for c in (c1, c2):
            c.setMaximumHeight(260)
            charts.addWidget(c)
        self.lay.addLayout(charts)

        self.lay.addWidget(section_title("Action list: reorder now (double-click an item for its full picture)"))
        self.actions = self.table()
        self.lay.addWidget(self.actions, 1)

    def update_analysis(self, a: Analysis) -> None:
        super().update_analysis(a)
        k = a.kpis()
        self.cards["value"].set(money(k["stock_value"]), f"{k['items']:,} items")
        self.cards["reorder"].set(f"{k['reorder_lines']:,}", "item × warehouse at or below reorder point")
        self.cards["transfer"].set(f"{k['transfer_lines']:,}", "short in one warehouse, excess in another")
        self.cards["fast"].set(money(k["fast_value"]))
        self.cards["slow"].set(money(k["slow_value"]))
        self.cards["idle"].set(
            money(k["non_moving_value"] + k["dead_value"]),
            f"non-moving {money(k['non_moving_value'])} · dead {money(k['dead_value'])}",
        )
        self.cards["gaps"].set(f"{k['wms_gap_lines']:,}", f"lines · value {money(k['wms_gap_value'])}")
        rate = k["wms_match_rate"]
        self.cards["match"].set("–" if math.isnan(rate) else f"{rate:.0%}", "import a WMS snapshot" if math.isnan(rate) else "of item × warehouse lines")

        cs = a.class_summary()
        self.class_chart.set_data(
            [tr(c) if tr(c) != c else c.title() for c in cs["movement_class"]], list(cs["stock_value"]),
            [CLASS_COLORS.get(c, "#888") for c in cs["movement_class"]],
        )
        rs = a.recon_summary
        if rs.empty:
            self.gap_chart.set_data([], [])
        else:
            self.gap_chart.set_data(
                [tr(CHART_GAP_LABELS.get(g, g)) for g in rs["gap_type"]], list(rs["lines"]),
                [GAP_COLORS.get(g, "#888") for g in rs["gap_type"]],
            )
        rec = a.rec_warehouse
        self.actions.set_frame(
            rec[rec["status"] == "REORDER"][
                ["item_code", "warehouse", "description", "abc", "on_hand", "on_order",
                 "reorder_point", "suggested_qty", "days_of_cover"]
            ]
        )

    def export_frames(self):
        return {"Reorder now": self.actions.frame()}


# ---------------------------------------------------------------------------------
class ItemsPage(Page):
    title = "Items"
    subtitle = ("Every item with its movement class, ABC/XYZ, lead time, cover, reorder status and "
                "WMS gaps in one row. Double-click an item for Item 360.")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = self.table(("movement_class", "abc", "xyz", "reorder_status", "category", "brand"))
        self.lay.addWidget(self.items, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        self.items.set_frame(a.item_profile)

    def apply_filters(self, filters):
        for k, v in filters.items():
            self.items.set_filter(k, v)

    def export_frames(self):
        return {"Items": self.items.frame()}


# ---------------------------------------------------------------------------------
class Item360Page(Page):
    title = "Item 360"
    subtitle = "One item across every module: stock, consumption, classes, planning, suppliers and WMS."

    def __init__(self, parent=None):
        super().__init__(parent)
        top = QHBoxLayout()
        self.picker = QComboBox()
        self.picker.setEditable(True)
        self.picker.setInsertPolicy(QComboBox.NoInsert)
        self.picker.setMinimumWidth(520)
        self.picker.lineEdit().setPlaceholderText("Type a code, name or brand")
        contains_completer(self.picker)
        self.picker.activated.connect(lambda _i: self.show_item(self.picker.currentData()))
        self.picker.completer().activated[str].connect(self._picked)
        top.addWidget(QLabel("Item:"))
        top.addWidget(self.picker)
        top.addStretch()
        self.lay.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        body = QVBoxLayout(inner)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(10)

        self.name = QLabel()
        self.name.setObjectName("SectionTitle")
        self.name.setWordWrap(True)
        body.addWidget(self.name)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {GOLD};")
        body.addWidget(self.note)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards = {
            "on_hand": KpiCard("Current stock"),
            "value": KpiCard("Stock value"),
            "consumption": KpiCard("Consumption, last 12 months"),
            "last": KpiCard("Last movement"),
            "class": KpiCard("Movement class"),
            "rop": KpiCard("Reorder point"),
            "forecast": KpiCard("Forecast"),
            "cover": KpiCard("Days of cover"),
            "lead": KpiCard("Lead time"),
            "reorder": KpiCard("Replenishment"),
            "turnover": KpiCard("Turnover"),
            "wms": KpiCard("WMS vs ERP"),
        }
        for i, c in enumerate(self.cards.values()):
            grid.addWidget(c, i // 4, i % 4)
        body.addLayout(grid)

        chart_card = Card()
        chart_card.body.addWidget(section_title("Monthly consumption, last 18 months (gold) and forecast (grey)"))
        self.chart = BarChart()
        self.chart.setMinimumHeight(230)
        chart_card.body.addWidget(self.chart)
        body.addWidget(chart_card)

        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(360)
        self.month_year = self.table()
        self.by_year = self.table()
        self.brands = self.table(("brand", "warehouse"))
        self.wh = self.table()
        self.moves = self.table(("warehouse", "movement_type"))
        self.pos = self.table()
        self.po_hist = self.table(("supplier", "status"))
        self.batch_tab = self.table(("warehouse", "expiry_status"))
        self.wms = self.table()
        self.transfers = self.table()
        for w, label in ((self.month_year, "Consumption by month"), (self.by_year, "By year"),
                         (self.brands, "Stock by brand"), (self.wh, "By warehouse"), (self.moves, "Movements"),
                         (self.pos, "Open POs"), (self.po_hist, "PO history"), (self.batch_tab, "Batches"),
                         (self.wms, "WMS vs ERP"), (self.transfers, "Transfers")):
            self.tabs.addTab(w, label)
        body.addWidget(self.tabs, 1)
        scroll.setWidget(inner)
        self.lay.addWidget(scroll, 1)

        for key, tab in (("on_hand", self.brands), ("value", self.brands), ("consumption", self.month_year),
                         ("last", self.moves), ("rop", self.wh), ("reorder", self.wh), ("cover", self.wh),
                         ("lead", self.po_hist), ("wms", self.wms), ("forecast", self.by_year)):
            self.cards[key].clicked.connect(lambda t=tab: self.tabs.setCurrentWidget(t))
        self.current: str | None = None

    def update_analysis(self, a):
        super().update_analysis(a)
        p = a.item_profile
        self.picker.blockSignals(True)
        self.picker.clear()
        for code, desc, brand in zip(p["item_code"], p["description"], p["brands"]):
            self.picker.addItem(item_label(code, desc, brand), code)
        self.picker.blockSignals(False)
        if self.current not in set(p["item_code"]):
            self.current = p["item_code"].iloc[0] if len(p) else None
        if self.current:
            self.show_item(self.current)

    def _picked(self, label: str) -> None:
        i = self.picker.findText(label)
        if i >= 0:
            self.show_item(self.picker.itemData(i))

    @staticmethod
    def _num(v) -> float | None:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return f if f == f else None

    def show_item(self, code: str | None) -> None:
        if not code or self.analysis is None:
            return
        self.current = code
        self.picker.setCurrentIndex(max(self.picker.findData(code), 0))
        a = self.analysis
        d = a.item_detail(code)
        p = d["profile"]
        if p is None:
            return
        num = self._num

        def text(v) -> str:
            return v if isinstance(v, str) and v.strip() else ""

        desc, brand, cat, uom = text(p["description"]), text(p["brand"]), text(p["category"]), text(p["uom"])
        brands = d["brands"]
        stocked = [b for b in brands["brand"].unique() if b != "(no brand)"] if not brands.empty else []
        if stocked:
            brand = ", ".join(stocked[:4]) + (" …" if len(stocked) > 4 else "")
        parts = [x for x in (brand, cat, uom) if x]
        self.name.setText(f"{code} — {desc or tr('(no name)')}" + ("   ·   " + "  ·  ".join(parts) if parts else ""))
        if not p["in_master"]:
            msg = tr("Not in the item master") + (": " + tr("name taken from the stock or movement files") if desc else "")
            if d.get("closest_master"):
                msg += f" · {tr('closest code in the master')}: {d['closest_master']}"
            self.note.setText(msg)
            self.note.show()
        else:
            self.note.hide()

        n_brands = brands["brand"].nunique() if not brands.empty else 0
        self.cards["on_hand"].set(
            f"{p['on_hand']:,.0f} {uom}",
            f"on order {p['on_order']:,.0f} · {p['warehouses']} warehouse(s) · {n_brands} brand(s)")
        cost = num(p["unit_cost"])
        self.cards["value"].set(money(p["stock_value"]), f"unit cost {cost:,.2f}" if cost is not None else "no unit cost")

        c12, ytd, prev = p["consumption_12m"], p["consumption_ytd"], p["consumption_prev_ytd"]
        yoy = f" ({(ytd - prev) / prev:+.0%} vs last year)" if prev > 0 else ""
        self.cards["consumption"].set(
            f"{c12:,.0f} {uom}",
            f"avg {p['avg_monthly_12m']:,.1f}/month · {a.as_of.year} to date {ytd:,.0f}{yoy}")

        if pd.notna(p["last_movement_date"]):
            mtype = tr(str(p["last_movement_type"]).replace("_", " ").title())
            rec = f" · last receipt {p['last_receipt_date']:%Y-%m-%d}" if pd.notna(p["last_receipt_date"]) else ""
            self.cards["last"].set(f"{p['last_movement_date']:%Y-%m-%d}",
                                   f"{mtype} {num(p['last_movement_qty']) or 0:,.0f} · "
                                   + (f"{int(p['days_since_movement'])} days ago" if p["days_since_movement"] else "latest")
                                   + rec)
        else:
            self.cards["last"].set("–", "no movements imported")

        cls = p["movement_class"]
        self.cards["class"].set(cls, f"used in {int(p['months_active_12m'])} of last 12 months · "
                                     f"ABC {p['abc']} · XYZ {p['xyz'] or '–'}")
        self.cards["class"].value.setStyleSheet(f"color: {CLASS_COLORS.get(cls, GOLD)}")

        self.cards["rop"].set(f"{p['reorder_point']:,.0f}",
                              f"safety stock {p['safety_stock']:,.0f} · min {p['reorder_point']:,.0f} / "
                              f"max {p['max_stock']:,.0f}")
        n1, n3 = num(p.get("forecast_next_month")), num(p.get("forecast_next_3_months"))
        method = text(p.get("forecast_method"))
        acc = num(p.get("forecast_accuracy"))
        if n1 is not None:
            note = f"next 3 months {n3 or 0:,.0f} · {method.lower()}" + (f" · accuracy {acc:.0%}" if acc is not None else "")
            self.cards["forecast"].set(f"{n1:,.0f} / month", note)
        else:
            self.cards["forecast"].set(f"{p['avg_monthly_12m']:,.0f} / month", "from last 12 months' average")

        cover = p["days_of_cover"]
        so = p["stockout_date"]
        self.cards["cover"].set(
            "∞" if math.isinf(cover) else f"{cover:,.0f} days",
            f"runs out ≈ {so:%Y-%m-%d}" if pd.notna(so) else ("no stock" if p["on_hand"] <= 0 else "no demand"))

        src = p.get("lead_time_source", "")
        if src == "measured":
            lead_note = f"measured from {int(p['po_receipts'])} receipts"
            if num(p.get("on_time_pct")) is not None:
                lead_note += f" · on time {p['on_time_pct']:.0%}"
        else:
            lead_note = {"item master": "from the item master", "default": "default (no data)"}.get(src, "")
        supplier = text(p.get("main_supplier"))
        self.cards["lead"].set(f"{p['lead_time_days']:,.0f} days", lead_note + (f" · {supplier}" if supplier else ""))
        self.cards["reorder"].set(p["reorder_status"] or "–",
                                  f"suggested {p['suggested_qty']:,.0f}" if p["suggested_qty"] else "no order needed")
        self.cards["reorder"].value.setStyleSheet(f"color: {STATUS_COLORS.get(p['reorder_status'], GOLD)}")
        turn = p["turnover"]
        self.cards["turnover"].set("–" if not np.isfinite(turn) or turn == 0 else f"{turn:,.1f}×/yr",
                                   f"demand {p['planning_daily']:,.2f}/day used for planning")
        self.cards["wms"].set(f"{p['wms_gap_lines']} gap(s)" if p["wms_gap_lines"] else "Matched",
                              f"net difference {p['wms_gap_qty']:+,.0f}" if p["wms_gap_lines"] else "")

        self._chart(d)
        self.month_year.set_frame(d["month_year"])
        self.by_year.set_frame(d["by_year"])
        self.brands.set_frame(brands)
        self.wh.set_frame(d["warehouses"])
        self.moves.set_frame(d["movements"])
        self.pos.set_frame(d["open_orders"])
        self.po_hist.set_frame(d["po_lines"])
        self.batch_tab.set_frame(d["batches"])
        self.wms.set_frame(d["wms"])
        self.transfers.set_frame(d["transfers"])

    def _chart(self, d) -> None:
        monthly = d["monthly"]
        end = self.analysis.as_of.to_period("M")
        hist = pd.Series({pd.Period(str(m), "M"): float(v) for m, v in monthly.items()}, dtype=float)
        mv = self.analysis.movements
        first = mv["date"].min().to_period("M") if not mv.empty else end
        months = pd.period_range(max(end - 17, first), end, freq="M")
        hist = hist.reindex(months, fill_value=0.0)
        labels = [m.strftime("%b %y") for m in hist.index]
        values = [float(v) for v in hist.values]
        colors = [GOLD] * len(values)
        for m, v in d.get("forecast", pd.Series(dtype=float)).items():
            labels.append(pd.Period(str(m), "M").strftime("%b %y"))
            values.append(float(v))
            colors.append(MUTED)
        self.chart.set_data(labels, values, colors)

    def export_frames(self):
        return {"Consumption by month": self.month_year.frame(), "By year": self.by_year.frame(),
                "Stock by brand": self.brands.frame(), "By warehouse": self.wh.frame(),
                "Movements": self.moves.frame(), "WMS vs ERP": self.wms.frame()}


# ---------------------------------------------------------------------------------
class ForecastPage(Page):
    title = "Forecast"
    subtitle = ("Demand forecast per item from its monthly history: seasonal when there are two years of data, "
                "trend when demand is rising or falling, otherwise the average. Reorder points plan on this "
                "forecast (switch it off in Settings). Double-click an item for Item 360.")

    METHOD_INFO = {
        "SEASONAL": "repeats a yearly pattern",
        "TREND": "rising or falling",
        "AVERAGE": "steady",
        "NO DEMAND": "no recent demand",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards = {
            "next": KpiCard("Forecast demand, next month"),
            "next3": KpiCard("Next 3 months"),
            "rising": KpiCard("Items trending up"),
            "falling": KpiCard("Items trending down"),
        }
        for i, c in enumerate(self.cards.values()):
            grid.addWidget(c, 0, i)
        self.lay.addLayout(grid)
        row = QHBoxLayout()
        self.level = QComboBox()
        self.level.addItems(LEVELS)
        self.level.setCurrentText("Company-wide")
        self.level.currentIndexChanged.connect(self._refresh)
        row.addWidget(QLabel("Level:"))
        row.addWidget(self.level)
        row.addStretch()
        self.lay.addLayout(row)
        self.fc = self.table(("method", "warehouse"))
        self.lay.addWidget(self.fc, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        fc = a.forecast_company
        if fc.empty:
            for c in self.cards.values():
                c.set("–", "no movements imported")
        else:
            value = fc["next_month"]
            cost = a.items.set_index("item_code")["unit_cost"] if "unit_cost" in a.items else pd.Series(dtype=float)
            unit_cost = fc["item_code"].map(cost).fillna(0.0) if not cost.empty else 0.0
            self.cards["next"].set(f"{value.sum():,.0f} units", f"value {money(float((value * unit_cost).sum()))}")
            self.cards["next3"].set(f"{fc['next_3_months'].sum():,.0f} units",
                                    f"value {money(float((fc['next_3_months'] * unit_cost).sum()))}")
            up = int((fc["trend_pct_month"] >= 0.02).sum())
            down = int((fc["trend_pct_month"] <= -0.02).sum())
            self.cards["rising"].set(str(up), "demand growing ≥ 2% a month")
            self.cards["falling"].set(str(down), "demand shrinking ≥ 2% a month")
        self._refresh()

    def _refresh(self):
        if not self.analysis:
            return
        lvl = list(LEVELS.values())[self.level.currentIndex()]
        df = self.analysis.forecast_warehouse if lvl == "warehouse" else self.analysis.forecast_company
        self.fc.set_frame(df.drop(columns=["seasonal"], errors="ignore"))

    def export_frames(self):
        return {"Forecast": self.fc.frame()}


# ---------------------------------------------------------------------------------
class ReplenishmentPage(Page):
    title = "Replenishment"
    subtitle = ("Reorder points, safety stock and suggested order quantities (MOQ and multiples applied). "
                "Check transfers before buying.")

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout()
        self.level = QComboBox()
        self.level.addItems(LEVELS)
        self.level.currentIndexChanged.connect(self._refresh)
        row.addWidget(QLabel("Level:"))
        row.addWidget(self.level)
        row.addStretch()
        self.lay.addLayout(row)
        split = QSplitter(Qt.Vertical)
        self.rec = self.table(("status", "abc", "warehouse"))
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(section_title("Transfer before buying"))
        self.transfers = self.table()
        bl.addWidget(self.transfers)
        split.addWidget(self.rec)
        split.addWidget(box)
        split.setSizes([600, 220])
        self.lay.addWidget(split, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        self._refresh()

    def _refresh(self):
        if not self.analysis:
            return
        lvl = list(LEVELS.values())[self.level.currentIndex()]
        self.rec.set_frame(self.analysis.rec_warehouse if lvl == "warehouse" else self.analysis.rec_company)
        self.transfers.set_frame(self.analysis.transfers)

    def apply_filters(self, filters):
        self.level.setCurrentIndex(0)
        for k, v in filters.items():
            self.rec.set_filter(k, v)

    def export_frames(self):
        return {"Replenishment": self.rec.frame(), "Transfers": self.transfers.frame()}


# ---------------------------------------------------------------------------------
class SuppliersPage(Page):
    title = "Suppliers & lead time"
    subtitle = ("Real lead time from purchase order dates to receipts, on-time delivery and late open POs. "
                "Once an item has enough receipts, replenishment plans on its measured lead time and adds "
                "its spread to safety stock. Import 'Purchase order lines' on the Data page.")

    def __init__(self, parent=None):
        super().__init__(parent)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards = {
            "lead": KpiCard("Average lead time"),
            "on_time": KpiCard("On-time delivery"),
            "late": KpiCard("Late open PO lines"),
            "measured": KpiCard("Items on measured lead time"),
        }
        for i, c in enumerate(self.cards.values()):
            grid.addWidget(c, 0, i)
        self.lay.addLayout(grid)
        self.tabs = QTabWidget()
        self.suppliers = self.table()
        self.items = self.table(("supplier",))
        self.lines = self.table(("supplier", "status"))
        self.tabs.addTab(self.suppliers, "Supplier scorecard")
        self.tabs.addTab(self.items, "Lead time by item")
        self.tabs.addTab(self.lines, "PO lines")
        self.lay.addWidget(self.tabs, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        lines = a.po_lines
        lead = lines["lead_days"].dropna()
        if lead.empty:
            self.cards["lead"].set("–", "no received PO lines yet")
        else:
            self.cards["lead"].set(f"{lead.mean():,.1f} days", f"P90 {lead.quantile(0.9):,.0f} days · {lead.size} receipts")
        ot = lines["on_time"].dropna()
        self.cards["on_time"].set(f"{ot.astype(bool).mean():.0%}" if ot.size else "–",
                                  f"of {ot.size} lines with a due date" if ot.size else "needs due dates on POs")
        late = int((lines["status"] == "LATE").sum())
        self.cards["late"].set(str(late), "past due, nothing received")
        self.cards["late"].value.setStyleSheet(f"color: {STATUS_COLORS.get('REORDER', GOLD)}" if late else "")
        plan = a.lead_plan
        n = int((plan["lead_time_source"] == "measured").sum()) if not plan.empty else 0
        self.cards["measured"].set(str(n), f"min {a.settings.lead_time.min_samples} receipts each")
        self.suppliers.set_frame(a.lead_suppliers)
        self.items.set_frame(a.lead_item_suppliers)
        self.lines.set_frame(lines)

    def apply_filters(self, filters):
        self.tabs.setCurrentWidget(self.lines)
        for k, v in filters.items():
            self.lines.set_filter(k, v)

    def export_frames(self):
        return {"Suppliers": self.suppliers.frame(), "Lead time by item": self.items.frame(),
                "PO lines": self.lines.frame()}


# ---------------------------------------------------------------------------------
class ExpiryPage(Page):
    title = "Expiry & batches"
    subtitle = ("Stock per batch with its expiry date, used first-expired-first-out at each warehouse's demand. "
                "Value at risk is what won't be used before it expires. FEFO alerts list issues taken from a "
                "newer batch while an older one was still in stock. Thresholds are on Settings.")

    def __init__(self, parent=None):
        super().__init__(parent)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.cards = {
            "expired": KpiCard("Expired stock"),
            "critical": KpiCard("Expiring soon"),
            "risk": KpiCard("Value at risk (FEFO)"),
            "fefo": KpiCard("FEFO alerts"),
        }
        for i, c in enumerate(self.cards.values()):
            grid.addWidget(c, 0, i)
        self.lay.addLayout(grid)
        self.tabs = QTabWidget()
        self.batches = self.table(("expiry_status", "warehouse", "source"))
        self.risk = self.table(("expiry_status", "warehouse"))
        self.fefo = self.table(("issue", "warehouse"))
        self.tabs.addTab(self.batches, "Batches")
        self.tabs.addTab(self.risk, "At risk")
        self.tabs.addTab(self.fefo, "FEFO alerts")
        self.lay.addWidget(self.tabs, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        b = a.batches
        k = a.kpis()
        red = f"color: {STATUS_COLORS['REORDER']}"
        if b.empty:
            for c in self.cards.values():
                c.set("–", "import WMS stock with lots, or a movement log with batches")
        else:
            exp = b[b["expiry_status"] == "EXPIRED"]
            soon = b[b["expiry_status"] == "CRITICAL"]
            self.cards["expired"].set(money(k["expired_value"]), f"{len(exp)} batch(es), {exp['quantity'].sum():,.0f} units")
            self.cards["expired"].value.setStyleSheet(red if len(exp) else "")
            self.cards["critical"].set(f"{len(soon)} batch(es)",
                                       f"within {a.settings.expiry.critical_days} days · {soon['quantity'].sum():,.0f} units")
            self.cards["risk"].set(money(k["at_risk_value"]), "won't be used before expiry at current demand")
            self.cards["fefo"].set(str(k["fefo_violations"]), "issues that skipped an older batch")
            self.cards["fefo"].value.setStyleSheet(red if k["fefo_violations"] else "")
        self.batches.set_frame(b)
        self.risk.set_frame(b[b["at_risk_qty"] > 0] if not b.empty else b)
        self.fefo.set_frame(a.fefo)

    def export_frames(self):
        return {"Batches": self.batches.frame(), "At risk": self.risk.frame(), "FEFO alerts": self.fefo.frame()}


# ---------------------------------------------------------------------------------
class HealthPage(Page):
    title = "Stock health"
    subtitle = ("Fast, slow, non-moving and dead stock with the value tied up in each. "
                "Thresholds are on the Settings page.")

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout()
        self.cards = {c: KpiCard(c.title(), CLASS_COLORS[c]) for c in MOVEMENT_CLASSES if c != "NO STOCK"}
        for c, card in self.cards.items():
            card.clicked.connect(lambda cls=c: self.table_.set_filter("movement_class", cls))
            row.addWidget(card)
        self.lay.addLayout(row)
        self.table_ = self.table(("movement_class", "abc", "category"))
        self.lay.addWidget(self.table_, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        cs = a.class_summary().set_index("movement_class")
        total = max(cs["stock_value"].sum(), 1e-9) if not cs.empty else 1
        for c, card in self.cards.items():
            v = cs["stock_value"].get(c, 0.0) if not cs.empty else 0.0
            n = int(cs["items"].get(c, 0)) if not cs.empty else 0
            card.set(money(v), f"{n} items · {v / total:.0%} of value")
        cols = ["item_code", "description", "category", "movement_class", "abc", "xyz", "on_hand",
                "stock_value", "avg_daily", "turnover", "days_of_cover", "last_demand_date",
                "days_since_demand", "lead_time_days", "reorder_status"]
        df = a.item_profile[a.item_profile["movement_class"] != "NO STOCK"][cols]
        self.table_.set_frame(df.sort_values("stock_value", ascending=False))

    def apply_filters(self, filters):
        for k, v in filters.items():
            self.table_.set_filter(k, v)

    def export_frames(self):
        return {"Stock health": self.table_.frame()}


# ---------------------------------------------------------------------------------
class ConsumptionPage(Page):
    title = "Consumption"
    subtitle = ("Demand per warehouse (issues + transfers out − returns) and company-wide "
                "(issues − returns; internal transfers excluded), and who consumed it: cost center, "
                "department, work order, sales order or customer.")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabs = QTabWidget()
        # By item
        item_tab = QWidget()
        il = QVBoxLayout(item_tab)
        il.setContentsMargins(0, 8, 0, 0)
        row = QHBoxLayout()
        self.level = QComboBox()
        self.level.addItems(LEVELS)
        self.level.currentIndexChanged.connect(self._refresh)
        row.addWidget(QLabel("Level:"))
        row.addWidget(self.level)
        row.addStretch()
        il.addLayout(row)
        split = QSplitter(Qt.Vertical)
        self.summary = self.table(("warehouse",))
        self.monthly = self.table(("warehouse",))
        split.addWidget(self.summary)
        split.addWidget(self.monthly)
        il.addWidget(split, 1)
        self.tabs.addTab(item_tab, "By item")

        # By cost center / order / customer
        dim_tab = QWidget()
        dl = QVBoxLayout(dim_tab)
        dl.setContentsMargins(0, 8, 0, 0)
        row = QHBoxLayout()
        self.dim = QComboBox()
        self.dim.currentIndexChanged.connect(self._refresh_dim)
        row.addWidget(QLabel("Group by:"))
        row.addWidget(self.dim)
        self.dim_note = QLabel()
        self.dim_note.setObjectName("PageSubtitle")
        row.addWidget(self.dim_note)
        row.addStretch()
        dl.addLayout(row)
        top = QSplitter(Qt.Horizontal)
        chart_card = Card()
        self.dim_title = section_title("Top 10 by consumption value")
        chart_card.body.addWidget(self.dim_title)
        self.dim_chart = BarChart()
        chart_card.body.addWidget(self.dim_chart)
        self.dim_summary = self.table()
        self.dim_summary.view.doubleClicked.connect(self._drill)
        top.addWidget(chart_card)
        top.addWidget(self.dim_summary)
        top.setSizes([420, 780])
        split = QSplitter(Qt.Vertical)
        split.addWidget(top)
        bottom = QTabWidget()
        self.dim_items = self.table(("group",))
        self.dim_monthly = self.table()
        bottom.addTab(self.dim_items, "Items per group (double-click a group above)")
        bottom.addTab(self.dim_monthly, "Month by month")
        split.addWidget(bottom)
        split.setSizes([380, 320])
        dl.addWidget(split, 1)
        self.tabs.addTab(dim_tab, "By cost center / order")
        self.lay.addWidget(self.tabs, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        self._refresh()
        current = self.dim.currentData()
        self.dim.blockSignals(True)
        self.dim.clear()
        for k in a.dimensions:
            self.dim.addItem(tr(DIMENSIONS[k]), k)
        self.dim.blockSignals(False)
        if current in a.dimensions:
            self.dim.setCurrentIndex(a.dimensions.index(current))
        self._refresh_dim()

    def _refresh(self):
        if not self.analysis:
            return
        wh = list(LEVELS.values())[self.level.currentIndex()] == "warehouse"
        a = self.analysis
        self.summary.set_frame(a.cons_warehouse if wh else a.cons_company)
        self.monthly.set_frame(a.monthly_warehouse if wh else a.monthly_company)

    def _refresh_dim(self):
        if not self.analysis:
            return
        dim = self.dim.currentData()
        if not dim:
            self.dim_note.setText("The movement log has no cost center, department, work order, sales order or "
                                  "customer columns. Map them when importing movements.")
            for t in (self.dim_summary, self.dim_items, self.dim_monthly):
                t.set_frame(pd.DataFrame())
            self.dim_chart.set_data([], [])
            return
        self.dim_note.setText("")
        r = self.analysis.consumption_by(dim)
        label = DIMENSIONS[dim]
        self.dim_summary.set_frame(r["summary"].rename(columns={"group": tr(label)}))
        self.dim_items.set_frame(r["items"])
        self.dim_monthly.set_frame(r["monthly"].rename(columns={"group": tr(label)}))
        top = r["summary"][r["summary"]["group"] != NOT_SET].head(10)
        weight = "value" if top["value"].abs().sum() > 0 else "total_qty"
        self.dim_title.setText(tr(f"Top 10 {label.lower()}s by consumption {'value' if weight == 'value' else 'quantity'}"))
        self.dim_chart.set_data([str(g)[:10] for g in top["group"]], [float(v) for v in top[weight]])

    def _drill(self, index):
        df = self.dim_summary.model.frame()
        if df.empty:
            return
        row = self.dim_summary.proxy.mapToSource(index).row()
        self.dim_items.set_filter("group", str(df.iloc[row, 0]))

    def export_frames(self):
        out = {"Consumption": self.summary.frame(), "Monthly": self.monthly.frame()}
        if self.dim.currentData():
            out.update({"By " + DIMENSIONS[self.dim.currentData()]: self.dim_summary.frame(),
                        "Items per group": self.dim_items.frame()})
        return out


# ---------------------------------------------------------------------------------
class WmsPage(Page):
    title = "WMS vs ERP"
    subtitle = ("Stock in the warehouse management system matched against ERP stock, by item and "
                "warehouse. Every line that differs is listed with its gap type and value.")

    tolerance_changed = Signal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout()
        self.cards = {g: KpiCard(GAP_LABELS[g], GAP_COLORS[g]) for g in GAP_ORDER}
        for g, card in self.cards.items():
            card.setMinimumWidth(130)
            card.clicked.connect(lambda gap=g: self.table_.set_filter("gap_type", gap))
            row.addWidget(card)
        self.lay.addLayout(row)

        tol = QHBoxLayout()
        self.abs_tol = QDoubleSpinBox()
        self.abs_tol.setRange(0, 1e6)
        self.pct_tol = QDoubleSpinBox()
        self.pct_tol.setRange(0, 100)
        self.pct_tol.setSuffix(" %")
        apply = QPushButton("Apply tolerance")
        apply.clicked.connect(lambda: self.tolerance_changed.emit(self.abs_tol.value(), self.pct_tol.value() / 100))
        tol.addWidget(QLabel("Treat as matched if difference ≤"))
        tol.addWidget(self.abs_tol)
        tol.addWidget(QLabel("units or ≤"))
        tol.addWidget(self.pct_tol)
        tol.addWidget(apply)
        tol.addStretch()
        self.empty_hint = QLabel("No WMS snapshot imported yet. Use Data → Import as “WMS stock”.")
        self.empty_hint.setObjectName("PageSubtitle")
        tol.addWidget(self.empty_hint)
        self.lay.addLayout(tol)

        self.table_ = self.table(("gap_type", "warehouse"))
        self.lay.addWidget(self.table_, 1)

    def update_analysis(self, a):
        super().update_analysis(a)
        s = a.recon_summary.set_index("gap_type") if not a.recon_summary.empty else pd.DataFrame()
        for g, card in self.cards.items():
            n = int(s["lines"].get(g, 0)) if not s.empty else 0
            v = float(s["abs_value"].get(g, 0.0)) if not s.empty else 0.0
            card.set(f"{n:,}", f"value {money(v)}" if g != "MATCH" and v else "")
        self.abs_tol.setValue(a.settings.reconcile.abs_tolerance)
        self.pct_tol.setValue(a.settings.reconcile.pct_tolerance * 100)
        self.empty_hint.setVisible(a.recon.empty)
        self.table_.set_frame(a.recon)

    def apply_filters(self, filters):
        for k, v in filters.items():
            self.table_.set_filter(k, v)

    def export_frames(self):
        return {"WMS vs ERP": self.table_.frame(), "Summary": self.analysis.recon_summary if self.analysis else pd.DataFrame()}


# ---------------------------------------------------------------------------------
class DataPage(Page):
    title = "Data"
    subtitle = ("Import exports from your ERP and WMS (CSV or Excel). Column names are matched by the "
                "mapping profile. The ERP itself is never changed.")

    import_requested = Signal(str)
    profile_requested = Signal()
    delete_imports = Signal(list)  # import ids
    clear_requested = Signal(str)  # table name, or "" for everything
    trim_requested = Signal(object)  # remove movements before this date

    TABLE_LABELS = {
        "movements": "Stock movements (item ledger)",
        "on_hand": "ERP stock on hand",
        "items": "Item master",
        "open_orders": "Open purchase orders",
        "purchase_orders": "Purchase order lines (history)",
        "wms_stock": "WMS stock (bins / lots)",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout()
        self.kind = QComboBox()
        for k, label in self.TABLE_LABELS.items():
            self.kind.addItem(label, k)
        btn = QPushButton("Import files…")
        btn.setObjectName("Primary")
        btn.clicked.connect(lambda: self.import_requested.emit(self.kind.currentData()))
        prof = QPushButton("Load mapping profile…")
        prof.clicked.connect(self.profile_requested)
        row.addWidget(QLabel("Import as:"))
        row.addWidget(self.kind)
        row.addWidget(btn)
        row.addWidget(prof)
        row.addStretch()
        self.lay.addLayout(row)
        self.counts = QHBoxLayout()
        self.count_cards = {k: KpiCard(v.split(" (")[0]) for k, v in self.TABLE_LABELS.items()}
        for c in self.count_cards.values():
            self.counts.addWidget(c)
        self.lay.addLayout(self.counts)
        self.info = QLabel()
        self.info.setObjectName("PageSubtitle")
        self.lay.addWidget(self.info)
        self.lay.addWidget(section_title("Import history"))
        self.batches = self.table(("data", "status"))
        self.batches.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.lay.addWidget(self.batches, 1)

        from PySide6.QtCore import QDate  # noqa: PLC0415
        from PySide6.QtWidgets import QDateEdit  # noqa: PLC0415

        manage = Card()
        manage.body.addWidget(section_title("Remove old data"))
        note = QLabel("A backup of the local database is taken first. Removed files can be imported again.")
        note.setObjectName("CardNote")
        manage.body.addWidget(note)
        r1 = QHBoxLayout()
        self.del_btn = QPushButton("Delete selected imports")
        self.del_btn.clicked.connect(self._delete_selected)
        r1.addWidget(self.del_btn)
        r1.addSpacing(18)
        r1.addWidget(QLabel("Remove movements before"))
        self.before = QDateEdit(QDate.currentDate().addYears(-2))
        self.before.setCalendarPopup(True)
        self.before.setDisplayFormat("yyyy-MM-dd")
        r1.addWidget(self.before)
        trim = QPushButton("Remove")
        trim.clicked.connect(lambda: self.trim_requested.emit(self.before.date().toPython()))
        r1.addWidget(trim)
        r1.addSpacing(18)
        self.clear_kind = QComboBox()
        for k, label in self.TABLE_LABELS.items():
            self.clear_kind.addItem(label, k)
        r1.addWidget(self.clear_kind)
        clear = QPushButton("Clear this data")
        clear.clicked.connect(lambda: self.clear_requested.emit(self.clear_kind.currentData()))
        r1.addWidget(clear)
        r1.addStretch()
        wipe = QPushButton("Clear everything")
        wipe.setObjectName("Danger")
        wipe.clicked.connect(lambda: self.clear_requested.emit(""))
        r1.addWidget(wipe)
        manage.body.addLayout(r1)
        self.lay.addWidget(manage)

    def selected_import_ids(self) -> list[int]:
        df = self.batches.model.frame()
        if df.empty:
            return []
        rows = {self.batches.proxy.mapToSource(i).row() for i in self.batches.view.selectionModel().selectedRows()}
        return [int(df.iloc[r]["id"]) for r in sorted(rows)]

    def _delete_selected(self):
        ids = self.selected_import_ids()
        if ids:
            self.delete_imports.emit(ids)

    def set_state(self, counts: dict[str, int], batches: pd.DataFrame, info: str) -> None:
        for k, card in self.count_cards.items():
            card.set(f"{counts.get(k, 0):,}", "rows")
        from pathlib import Path  # noqa: PLC0415

        if not batches.empty:
            batches = pd.DataFrame({
                "id": batches["id"],
                "data": batches["table_name"].map(lambda t: tr(self.TABLE_LABELS.get(t, t))),
                "file": batches["source_file"].map(lambda p: Path(str(p)).name),
                "imported_at": batches["imported_at"].astype(str).str.replace("T", " "),
                "rows_imported": batches["rows_imported"], "rows_in_use": batches["rows_in_use"],
                "status": batches["status"], "folder": batches["source_file"].map(lambda p: str(Path(str(p)).parent)),
            })
        self.batches.set_frame(batches)
        self.info.setText(info)

    def export_frames(self):
        return {"Imports": self.batches.frame()}


# ---------------------------------------------------------------------------------
class ReportsPage(Page):
    title = "Reports"
    subtitle = ("The inventory control pack: an Excel workbook with every list, and a PDF summary to "
                "share. Run it now, or schedule it with Windows Task Scheduler (it runs while you are "
                "signed in, even with the app closed).")

    def __init__(self, book_path, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QTime  # noqa: PLC0415
        from PySide6.QtWidgets import QLineEdit, QTimeEdit  # noqa: PLC0415

        from mrp_app.reports.schedule import FREQUENCIES, WEEKDAYS, ScheduleBook  # noqa: PLC0415

        self.book = ScheduleBook.load(book_path)
        split = QSplitter(Qt.Horizontal)
        form_card = Card()
        form_card.body.addWidget(section_title("Report"))
        form = QFormLayout()
        self.name = QLineEdit("Weekly inventory pack")
        self.company = QLineEdit()
        self.company.setPlaceholderText("shown on the report (optional)")
        self.freq = QComboBox()
        for k, v in FREQUENCIES.items():
            self.freq.addItem(v, k)
        self.freq.setCurrentIndex(1)
        self.weekday = QComboBox()
        self.weekday.addItems([d.title() for d in WEEKDAYS])
        self.weekday.setCurrentIndex(6)
        self.day = QSpinBox()
        self.day.setRange(1, 28)
        self.time = QTimeEdit(QTime(7, 0))
        self.time.setDisplayFormat("HH:mm")
        folder_row = QHBoxLayout()
        from pathlib import Path  # noqa: PLC0415

        self.folder = QLineEdit(str(Path.home() / "Documents" / "MRP reports"))
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse)
        folder_row.addWidget(self.folder)
        folder_row.addWidget(browse)
        self.excel = QCheckBox("Excel workbook (every list)")
        self.excel.setChecked(True)
        self.pdf = QCheckBox("PDF summary")
        self.pdf.setChecked(True)
        self.keep = QSpinBox()
        self.keep.setRange(1, 520)
        self.keep.setValue(12)
        form.addRow("Name", self.name)
        form.addRow("Company", self.company)
        form.addRow("Repeat", self.freq)
        form.addRow("Weekday", self.weekday)
        form.addRow("Day of month", self.day)
        form.addRow("Time", self.time)
        form.addRow("Save to folder", folder_row)
        form.addRow("", self.excel)
        form.addRow("", self.pdf)
        form.addRow("Keep newest", self.keep)
        form_card.body.addLayout(form)
        buttons = QHBoxLayout()
        self.run_btn = QPushButton("Run now")
        self.run_btn.clicked.connect(self.run_now)
        self.save_btn = QPushButton("Save and schedule")
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self.save_schedule)
        self.del_btn = QPushButton("Delete schedule")
        self.del_btn.clicked.connect(self.delete_schedule)
        for b in (self.run_btn, self.save_btn, self.del_btn):
            buttons.addWidget(b)
        form_card.body.addLayout(buttons)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setObjectName("PageSubtitle")
        form_card.body.addWidget(self.message)
        form_card.body.addStretch()
        self.freq.currentIndexChanged.connect(self._freq_changed)
        self._freq_changed()

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(section_title("Scheduled reports (click one to edit)"))
        self.list = self.table()
        self.list.view.clicked.connect(self._pick)
        rl.addWidget(self.list, 1)
        split.addWidget(form_card)
        split.addWidget(right)
        split.setSizes([460, 700])
        self.lay.addWidget(split, 1)
        self._refresh_list()

    def _freq_changed(self):
        f = self.freq.currentData()
        self.weekday.setEnabled(f == "weekly")
        self.day.setEnabled(f == "monthly")

    def _browse(self):
        from PySide6.QtWidgets import QFileDialog  # noqa: PLC0415

        d = QFileDialog.getExistingDirectory(self, "Save reports to", self.folder.text())
        if d:
            self.folder.setText(d)

    def _schedule(self):
        from mrp_app.reports.schedule import WEEKDAYS, ReportSchedule  # noqa: PLC0415

        old = self.book.get(self.name.text().strip())
        return ReportSchedule(
            name=self.name.text().strip() or "Report", folder=self.folder.text().strip(),
            frequency=self.freq.currentData(), time=self.time.time().toString("HH:mm"),
            weekday=WEEKDAYS[self.weekday.currentIndex()], day=self.day.value(),
            excel=self.excel.isChecked(), pdf=self.pdf.isChecked(), keep=self.keep.value(),
            company=self.company.text().strip(),
            last_run=old.last_run if old else "", last_result=old.last_result if old else "",
        )

    def _refresh_list(self):
        from mrp_app.reports.schedule import frame_of  # noqa: PLC0415

        self.list.set_frame(frame_of(self.book))

    def _pick(self, index):
        from PySide6.QtCore import QTime  # noqa: PLC0415

        from mrp_app.reports.schedule import WEEKDAYS  # noqa: PLC0415

        row = self.list.proxy.mapToSource(index).row()
        s = self.book.schedules[row] if row < len(self.book.schedules) else None
        if s is None:
            return
        self.name.setText(s.name)
        self.company.setText(s.company)
        self.freq.setCurrentIndex(max(self.freq.findData(s.frequency), 0))
        self.weekday.setCurrentIndex(WEEKDAYS.index(s.weekday) if s.weekday in WEEKDAYS else 6)
        self.day.setValue(s.day)
        self.time.setTime(QTime.fromString(s.time, "HH:mm"))
        self.folder.setText(s.folder)
        self.excel.setChecked(s.excel)
        self.pdf.setChecked(s.pdf)
        self.keep.setValue(s.keep)

    def run_now(self) -> list:
        from mrp_app.reports.schedule import run_report  # noqa: PLC0415

        s = self._schedule()
        if not (s.excel or s.pdf):
            self.message.setText("Pick Excel, PDF or both.")
            return []
        if self.analysis is None:
            self.message.setText("Nothing to report yet: import data first.")
            return []
        try:
            paths = run_report(s, self.analysis)
        except Exception as exc:  # noqa: BLE001
            self.message.setText(f"Could not write the report: {exc}")
            return []
        self.message.setText("Saved " + " and ".join(p.name for p in paths) + f" in {s.folder}")
        return paths

    def save_schedule(self) -> None:
        from mrp_app.reports.schedule import register_task  # noqa: PLC0415

        s = self._schedule()
        if not (s.excel or s.pdf):
            self.message.setText("Pick Excel, PDF or both.")
            return
        self.book.upsert(s)
        ok, msg = register_task(s)
        self.message.setText(f"Scheduled {s.describe()}." if ok else f"Saved, but not scheduled: {msg}")
        self._refresh_list()

    def delete_schedule(self) -> None:
        from mrp_app.reports.schedule import unregister_task  # noqa: PLC0415

        name = self.name.text().strip()
        if self.book.get(name) is None:
            self.message.setText(f"No schedule named '{name}'.")
            return
        unregister_task(name)
        self.book.remove(name)
        self.message.setText(f"Deleted '{name}' and its scheduled task.")
        self._refresh_list()

    def update_analysis(self, a):
        super().update_analysis(a)
        self.book = type(self.book).load(self.book.path)  # pick up results of scheduled runs
        self._refresh_list()


# ---------------------------------------------------------------------------------
class SettingsPage(Page):
    title = "Settings"
    subtitle = ("Defaults used when the item master has no value. Item-level lead time, service level, "
                "MOQ and order multiple always win.")

    changed = Signal()

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        cols = QGridLayout(inner)
        cols.setSpacing(12)
        self.inputs: list[tuple[object, str, QDoubleSpinBox | QSpinBox, float]] = []

        def group(title: str, target, specs):
            card = Card()
            card.body.addWidget(section_title(title))
            form = QFormLayout()
            for name, label, lo, hi, step, decimals, scale in specs:
                box = QSpinBox() if decimals is None else QDoubleSpinBox()
                box.setRange(lo, hi)
                box.setSingleStep(step)
                if decimals is not None:
                    box.setDecimals(decimals)
                box.setValue(getattr(target, name) * scale)
                self.inputs.append((target, name, box, scale))
                form.addRow(label, box)
            card.body.addLayout(form)
            card.body.addStretch()
            n = cols.count()
            cols.addWidget(card, n // 2, n % 2)
            return card

        group("Replenishment", settings.reorder, [
            ("default_lead_time_days", "Default lead time (days)", 0, 365, 1, 0, 1),
            ("default_service_level", "Default service level (%)", 50, 99.9, 0.5, 1, 100),
            ("review_period_days", "Review period (days)", 0, 90, 1, 0, 1),
            ("overstock_days", "Overstock above (days of cover)", 1, 3650, 10, 0, 1),
            ("demand_window_days", "Demand rate from the last (days, 0 = all)", 0, 3650, 30, None, 1),
        ])
        group("Movement classes", settings.classes, [
            ("fast_min_months", "Fast if used in at least (of last 12 months)", 1, 12, 1, None, 1),
            ("fast_turnover", "and turnover ≥ (×/year)", 0.5, 100, 0.5, 1, 1),
            ("non_moving_days", "Non-moving after (days without demand)", 1, 3650, 10, None, 1),
            ("dead_days", "Dead after (days without demand)", 1, 3650, 10, None, 1),
            ("xyz_x_cv", "X (steady) if CV ≤", 0.05, 5, 0.05, 2, 1),
            ("xyz_y_cv", "Y (variable) if CV ≤", 0.05, 10, 0.05, 2, 1),
        ])
        forecast_card = group("Forecast", settings.forecast, [
            ("horizon", "Forecast horizon (months)", 1, 24, 1, None, 1),
            ("min_trend_months", "Trend needs at least (months)", 3, 36, 1, None, 1),
            ("min_seasonal_months", "Seasonality needs at least (months)", 13, 60, 1, None, 1),
        ])
        lead_card = group("Supplier lead time", settings.lead_time, [
            ("min_samples", "Use measured lead time after (receipts)", 1, 50, 1, None, 1),
            ("grace_days", "On time if late by at most (days)", 0, 30, 1, None, 1),
        ])
        group("Expiry", settings.expiry, [
            ("critical_days", "Expiring soon within (days)", 1, 365, 5, None, 1),
            ("warning_days", "Warning within (days)", 1, 730, 10, None, 1),
        ])
        self.use_measured = QCheckBox("Plan on measured supplier lead time")
        self.use_measured.setChecked(settings.lead_time.use_measured)
        lead_card.body.insertWidget(1, self.use_measured)
        self.use_forecast = QCheckBox("Plan reorder points on the forecast")
        self.use_forecast.setChecked(settings.reorder.use_forecast)
        forecast_card.body.insertWidget(1, self.use_forecast)
        scroll.setWidget(inner)
        self.lay.addWidget(scroll, 1)
        apply = QPushButton("Apply and recalculate")
        apply.setObjectName("Primary")
        apply.clicked.connect(self._apply)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(apply)
        self.lay.addLayout(row)

    def _apply(self):
        for target, name, box, scale in self.inputs:
            value = box.value() / scale
            setattr(target, name, int(value) if isinstance(box, QSpinBox) else value)
        self.settings.reorder.use_forecast = self.use_forecast.isChecked()
        self.settings.lead_time.use_measured = self.use_measured.isChecked()
        self.changed.emit()

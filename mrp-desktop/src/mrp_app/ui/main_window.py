"""Main window: import ERP exports, view consumption, view reorder recommendations."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mrp_app import __version__
from mrp_app.analysis.consumption import consumption_summary, monthly_consumption
from mrp_app.analysis.reorder import ReorderParams, recommendations, transfer_candidates
from mrp_app.importing.importer import ImportError_, import_file
from mrp_app.importing.mapping import MappingProfile
from mrp_app.storage.db import AlreadyImported, Store
from mrp_app.ui.table_model import DataFrameModel

APP_NAME = "MRP Analyzer"
TABLE_LABELS = {
    "movements": "Stock movements (item ledger)",
    "on_hand": "Stock on hand (snapshot)",
    "items": "Item master",
    "open_orders": "Open purchase orders",
}
LEVELS = {"Per warehouse": "warehouse", "Company-wide": "company"}


def default_workspace() -> Path:
    base = Path.home() / "Documents" / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base / "workspace.db"


def bundled_path(*parts: str) -> Path:
    """Resolve files shipped next to the code, also inside a PyInstaller bundle."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    return root.joinpath(*parts)


def make_table() -> tuple[QTableView, DataFrameModel]:
    model = DataFrameModel()
    proxy = QSortFilterProxyModel()
    proxy.setSourceModel(model)
    proxy.setSortRole(Qt.UserRole)
    view = QTableView()
    view.setModel(proxy)
    view.setSortingEnabled(True)
    view.sortByColumn(-1, Qt.AscendingOrder)  # keep the engine's priority order until clicked
    view.setAlternatingRowColors(True)
    view.horizontalHeader().setStretchLastSection(True)
    return view, model


class MainWindow(QMainWindow):
    def __init__(self, store: Store, profile: MappingProfile):
        super().__init__()
        self.store = store
        self.profile = profile
        self.params = ReorderParams()
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1280, 800)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_data_tab(), "Data")
        self.tabs.addTab(self._build_consumption_tab(), "Consumption")
        self.tabs.addTab(self._build_reorder_tab(), "Recommendations")
        self.tabs.addTab(self._build_settings_tab(), "Settings")
        self.setCentralWidget(self.tabs)
        self._build_menu()
        self.refresh()

    # ---- layout -----------------------------------------------------------------
    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        for text, slot in (
            ("Open workspace…", self.open_workspace),
            ("Load mapping profile…", self.load_profile),
            ("Import ERP export…", self.import_dialog),
            ("Export current view to Excel…", self.export_view),
        ):
            act = QAction(text, self)
            act.triggered.connect(slot)
            file_menu.addAction(act)

    def _build_data_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.import_table = QComboBox()
        for key, label in TABLE_LABELS.items():
            self.import_table.addItem(label, key)
        btn = QPushButton("Import file…")
        btn.clicked.connect(self.import_dialog)
        self.profile_label = QLabel()
        row.addWidget(QLabel("Import as:"))
        row.addWidget(self.import_table)
        row.addWidget(btn)
        row.addStretch()
        row.addWidget(self.profile_label)
        lay.addLayout(row)
        self.counts_label = QLabel()
        lay.addWidget(self.counts_label)
        self.batches_view, self.batches_model = make_table()
        lay.addWidget(self.batches_view)
        return w

    def _build_consumption_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.cons_level = QComboBox()
        self.cons_level.addItems(LEVELS)
        self.cons_level.currentIndexChanged.connect(self.refresh_consumption)
        row.addWidget(QLabel("Level:"))
        row.addWidget(self.cons_level)
        row.addStretch()
        lay.addLayout(row)
        split = QSplitter(Qt.Vertical)
        self.cons_view, self.cons_model = make_table()
        self.month_view, self.month_model = make_table()
        split.addWidget(self.cons_view)
        split.addWidget(self.month_view)
        lay.addWidget(split)
        return w

    def _build_reorder_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.rec_level = QComboBox()
        self.rec_level.addItems(LEVELS)
        self.rec_level.currentIndexChanged.connect(self.refresh_recommendations)
        self.rec_status = QComboBox()
        self.rec_status.addItems(["All", "REORDER", "WATCH", "OVERSTOCK", "DEAD", "OK"])
        self.rec_status.currentIndexChanged.connect(self.refresh_recommendations)
        row.addWidget(QLabel("Level:"))
        row.addWidget(self.rec_level)
        row.addWidget(QLabel("Status:"))
        row.addWidget(self.rec_status)
        row.addStretch()
        lay.addLayout(row)
        split = QSplitter(Qt.Vertical)
        self.rec_view, self.rec_model = make_table()
        self.transfer_view, self.transfer_model = make_table()
        box = QWidget()
        box_lay = QVBoxLayout(box)
        box_lay.setContentsMargins(0, 0, 0, 0)
        box_lay.addWidget(QLabel("Transfer before buying (excess in one warehouse, shortage in another):"))
        box_lay.addWidget(self.transfer_view)
        split.addWidget(self.rec_view)
        split.addWidget(box)
        lay.addWidget(split)
        return w

    def _build_settings_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.param_inputs: dict[str, QDoubleSpinBox] = {}
        specs = {
            "default_lead_time_days": ("Default lead time (days)", 0, 365, 1, 0),
            "default_service_level": ("Default service level", 0.5, 0.999, 0.01, 3),
            "review_period_days": ("Review period (days)", 0, 90, 1, 0),
            "overstock_days": ("Overstock above (days of cover)", 1, 3650, 10, 0),
        }
        for name, (label, lo, hi, step, decimals) in specs.items():
            box = QDoubleSpinBox()
            box.setRange(lo, hi)
            box.setSingleStep(step)
            box.setDecimals(decimals)
            box.setValue(getattr(self.params, name))
            box.valueChanged.connect(self._params_changed)
            self.param_inputs[name] = box
            form.addRow(label, box)
        form.addRow(QLabel("Item-level lead time, MOQ, order multiple and service level from the "
                           "item master override these defaults."))
        return w

    # ---- actions ----------------------------------------------------------------
    def _params_changed(self) -> None:
        for name, box in self.param_inputs.items():
            setattr(self.params, name, box.value())
        self.refresh_recommendations()

    def import_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import ERP export", "", "ERP exports (*.csv *.txt *.xlsx *.xlsm *.xls)"
        )
        table = self.import_table.currentData()
        messages = []
        for p in paths:
            try:
                result = import_file(p, table, self.profile)
                self.store.save(result)
                messages.append(f"{Path(p).name}: {result.rows_imported}/{result.rows_read} rows imported")
                messages.extend(f"   ⚠ {e}" for e in result.errors)
            except (ImportError_, AlreadyImported) as exc:
                messages.append(f"{Path(p).name}: {exc}")
        if messages:
            QMessageBox.information(self, "Import", "\n".join(messages))
            self.refresh()

    def open_workspace(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Open or create workspace", str(default_workspace()), "Workspace (*.db)",
            options=QFileDialog.DontConfirmOverwrite,
        )
        if path:
            self.store.close()
            self.store = Store(path)
            self.refresh()

    def load_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Mapping profile", "", "Profile (*.json)")
        if path:
            self.profile = MappingProfile.load(path)
            self.refresh()

    def export_view(self) -> None:
        current = self.tabs.currentIndex()
        frames = {
            0: {"Imports": self.batches_model.frame()},
            1: {"Consumption": self.cons_model.frame(), "Monthly": self.month_model.frame()},
            2: {"Recommendations": self.rec_model.frame(), "Transfers": self.transfer_model.frame()},
        }.get(current)
        if not frames:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export to Excel", "", "Excel (*.xlsx)")
        if path:
            with pd.ExcelWriter(path) as xw:
                for sheet, df in frames.items():
                    df.replace([float("inf")], None).to_excel(xw, sheet_name=sheet, index=False)

    # ---- refresh ----------------------------------------------------------------
    def refresh(self) -> None:
        self.profile_label.setText(f"Mapping profile: {self.profile.name}")
        self.batches_model.set_frame(self.store.batches())
        counts = {t: len(self.store.load(t)) for t in TABLE_LABELS}
        self.counts_label.setText(
            " · ".join(f"{TABLE_LABELS[t].split(' (')[0]}: {n:,}" for t, n in counts.items())
            + f"   —   workspace: {self.store.path}"
        )
        self.refresh_consumption()
        self.refresh_recommendations()

    def refresh_consumption(self) -> None:
        movements = self.store.load("movements")
        level = LEVELS[self.cons_level.currentText()]
        self.cons_model.set_frame(consumption_summary(movements, level))
        self.month_model.set_frame(monthly_consumption(movements, level))

    def refresh_recommendations(self) -> None:
        movements = self.store.load("movements")
        level = LEVELS[self.rec_level.currentText()]
        rec = recommendations(
            movements,
            self.store.load("on_hand"),
            self.store.load("items"),
            self.store.load("open_orders"),
            level=level,
            params=self.params,
        )
        per_wh = rec if level == "warehouse" else recommendations(
            movements, self.store.load("on_hand"), self.store.load("items"),
            self.store.load("open_orders"), level="warehouse", params=self.params,
        )
        self.transfer_model.set_frame(transfer_candidates(per_wh))
        status = self.rec_status.currentText()
        self.rec_model.set_frame(rec if status == "All" else rec[rec["status"] == status])


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    profile_path = bundled_path("mapping_profiles", "default.json")
    profile = MappingProfile.load(profile_path) if profile_path.exists() else MappingProfile("built-in")
    window = MainWindow(Store(default_workspace()), profile)
    window.show()
    return app.exec()

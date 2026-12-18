"""Main window: sidebar navigation, global item search, pages linked through Item 360."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QCompleter,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mrp_app import __version__
from mrp_app.analysis.engine import Analysis, Settings
from mrp_app.importing.importer import ImportError_, import_file
from mrp_app.importing.mapping import MappingProfile
from mrp_app.storage.db import AlreadyImported, Store
from mrp_app.ui import pages as P
from mrp_app.ui.style import QSS

APP_NAME = "MRP Analyzer"
TABLES = ("movements", "on_hand", "items", "open_orders", "wms_stock")

NAV = [
    ("dashboard", "Dashboard", "\U0001F4CA"),
    ("items", "Items", "\U0001F4E6"),
    ("item360", "Item 360", "\U0001F50D"),
    ("replenishment", "Replenishment", "\U0001F6D2"),
    ("health", "Stock health", "\U0001F321"),
    ("consumption", "Consumption", "\U0001F4C8"),
    ("wms", "WMS vs ERP", "\U0001F504"),
    ("data", "Data", "\U0001F4E5"),
    ("settings", "Settings", "\u2699"),
]


def default_workspace() -> Path:
    base = Path.home() / "Documents" / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base / "workspace.db"


def bundled_path(*parts: str) -> Path:
    """Resolve files shipped next to the code, also inside a PyInstaller bundle."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    return root.joinpath(*parts)


class MainWindow(QMainWindow):
    def __init__(self, store: Store, profile: MappingProfile, settings: Settings | None = None):
        super().__init__()
        self.store = store
        self.profile = profile
        self.settings = settings or Settings()
        self.analysis: Analysis | None = None
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1440, 900)

        # Sidebar
        side = QWidget()
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(0)
        title = QLabel(APP_NAME)
        title.setObjectName("AppTitle")
        side_lay.addWidget(title)
        self.nav = QListWidget()
        self.nav.setObjectName("Sidebar")
        self.nav.setFixedWidth(210)
        for key, label, icon in NAV:
            it = QListWidgetItem(f"{icon}   {label}")
            it.setData(Qt.UserRole, key)
            self.nav.addItem(it)
        side_lay.addWidget(self.nav)

        # Pages
        self.pages: dict[str, P.Page] = {
            "dashboard": P.DashboardPage(),
            "items": P.ItemsPage(),
            "item360": P.Item360Page(),
            "replenishment": P.ReplenishmentPage(),
            "health": P.HealthPage(),
            "consumption": P.ConsumptionPage(),
            "wms": P.WmsPage(),
            "data": P.DataPage(),
            "settings": P.SettingsPage(self.settings),
        }
        self.stack = QStackedWidget()
        for key, _, _ in NAV:
            page = self.pages[key]
            page.open_item.connect(self.open_item)
            page.navigate.connect(self.go)
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)

        self.pages["data"].import_requested.connect(self.import_dialog)
        self.pages["data"].profile_requested.connect(self.load_profile)
        self.pages["settings"].changed.connect(self.recalculate)
        self.pages["wms"].tolerance_changed.connect(self._set_tolerance)

        # Top bar with global item search
        content = QWidget()
        content.setObjectName("Content")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 10, 0, 0)
        top = QHBoxLayout()
        top.setContentsMargins(28, 0, 28, 0)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find item by code or description  (Ctrl+F)")
        self.search.setMinimumWidth(380)
        self.search.returnPressed.connect(self._search_submit)
        top.addWidget(self.search)
        cl.addLayout(top)
        cl.addWidget(self.stack, 1)

        root = QWidget()
        rl = QHBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(side)
        rl.addWidget(content, 1)
        self.setCentralWidget(root)
        self._build_menu()
        self.nav.setCurrentRow(0)
        self.refresh()

    # ---- menu -------------------------------------------------------------------
    def _build_menu(self) -> None:
        m = self.menuBar().addMenu("&File")
        for text, slot, key in (
            ("Open workspace…", self.open_workspace, QKeySequence.Open),
            ("Load mapping profile…", self.load_profile, None),
            ("Export this page to Excel…", self.export_view, QKeySequence("Ctrl+E")),
            ("Quit", self.close, QKeySequence.Quit),
        ):
            act = QAction(text, self)
            if key:
                act.setShortcut(key)
            act.triggered.connect(slot)
            m.addAction(act)
        find = QAction(self)
        find.setShortcut(QKeySequence.Find)
        find.triggered.connect(lambda: (self.search.setFocus(), self.search.selectAll()))
        self.addAction(find)

    # ---- navigation -------------------------------------------------------------
    def go(self, key: str, filters: dict | None = None) -> None:
        idx = [k for k, _, _ in NAV].index(key)
        self.nav.setCurrentRow(idx)
        self.pages[key].apply_filters(filters or {})

    def open_item(self, code: str) -> None:
        self.go("item360")
        self.pages["item360"].show_item(code)

    def _search_submit(self) -> None:
        text = self.search.text().strip()
        if not text or self.analysis is None:
            return
        code = text.split("  ·  ")[0].strip()
        p = self.analysis.item_profile
        exact = p[p["item_code"].str.upper() == code.upper()]
        if exact.empty:
            hits = p[p["item_code"].str.contains(text, case=False, regex=False)
                     | p["description"].fillna("").astype(str).str.contains(text, case=False, regex=False)]
            if hits.empty:
                self.statusBar().showMessage(f"No item matches “{text}”", 4000)
                return
            exact = hits
        self.open_item(exact["item_code"].iloc[0])

    # ---- data -------------------------------------------------------------------
    def import_dialog(self, table: str) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import export", "", "ERP / WMS exports (*.csv *.txt *.xlsx *.xlsm *.xls)"
        )
        messages = []
        for p in paths:
            try:
                result = import_file(p, table, self.profile)
                self.store.save(result)
                messages.append(f"{Path(p).name}: {result.rows_imported:,} of {result.rows_read:,} rows imported")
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
        page = self.stack.currentWidget()
        frames = page.export_frames() if isinstance(page, P.Page) else {}
        if not frames:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export to Excel", f"{page.title}.xlsx", "Excel (*.xlsx)")
        if path:
            with pd.ExcelWriter(path) as xw:
                for sheet, df in frames.items():
                    df.replace([float("inf"), float("-inf")], None).to_excel(xw, sheet_name=sheet[:31], index=False)
            self.statusBar().showMessage(f"Exported to {path}", 5000)

    def _set_tolerance(self, abs_tol: float, pct_tol: float) -> None:
        self.settings.reconcile.abs_tolerance = abs_tol
        self.settings.reconcile.pct_tolerance = pct_tol
        self.recalculate()

    # ---- refresh ----------------------------------------------------------------
    def refresh(self) -> None:
        self.frames = {t: self.store.load(t) for t in TABLES}
        counts = {t: len(df) for t, df in self.frames.items()}
        self.pages["data"].set_state(
            counts, self.store.batches(),
            f"Workspace: {self.store.path}    ·    Mapping profile: {self.profile.name}",
        )
        self.recalculate()

    def recalculate(self) -> None:
        f = self.frames
        self.analysis = Analysis(
            f["movements"], f["on_hand"], f["items"], f["open_orders"], f["wms_stock"], self.settings
        )
        for key, page in self.pages.items():
            if key != "data":
                page.update_analysis(self.analysis)
        p = self.analysis.item_profile
        names = [f"{c}  ·  {d}" if isinstance(d, str) else c for c, d in zip(p["item_code"], p["description"])]
        completer = QCompleter(names, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.activated.connect(lambda _t: self._search_submit())
        self.search.setCompleter(completer)
        self.statusBar().showMessage(
            f"{len(p):,} items · data up to {self.analysis.as_of:%Y-%m-%d} · workspace {self.store.path}"
        )


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    profile_path = bundled_path("mapping_profiles", "default.json")
    profile = MappingProfile.load(profile_path) if profile_path.exists() else MappingProfile("built-in")
    window = MainWindow(Store(default_workspace()), profile)
    window.show()
    return app.exec()

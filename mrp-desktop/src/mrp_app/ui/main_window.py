"""Main window: sidebar navigation, global item search, pages linked through Item 360."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPixmap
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
    QDialog,
    QMessageBox,
    QProgressBar,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mrp_app import __version__
from mrp_app.analysis.engine import Analysis, Settings
from mrp_app.i18n import LANGUAGES, is_rtl, language, load_language, save_language, set_language, tr, translate_tree
from mrp_app.importing.importer import ImportError_, MappingNeeded, import_file, preview_file
from mrp_app.importing.mapping import MappingProfile
from mrp_app.storage.db import AlreadyImported, Store
from mrp_app.ui import pages as P
from mrp_app.ui.mapping_dialog import MappingDialog
from mrp_app.ui.style import QSS, RTL_QSS
from mrp_app.ui.worker import Background

APP_NAME = "MRP"
TABLES = ("movements", "on_hand", "items", "open_orders", "wms_stock", "purchase_orders")

NAV = [
    ("dashboard", "Dashboard", "\U0001F4CA"),
    ("items", "Items", "\U0001F4E6"),
    ("item360", "Item 360", "\U0001F50D"),
    ("forecast", "Forecast", "\U0001F52E"),
    ("replenishment", "Replenishment", "\U0001F6D2"),
    ("suppliers", "Suppliers & lead time", "\U0001F69A"),
    ("health", "Stock health", "\U0001F321"),
    ("expiry", "Expiry & batches", "\u231B"),
    ("consumption", "Consumption", "\U0001F4C8"),
    ("wms", "WMS vs ERP", "\U0001F504"),
    ("reports", "Reports", "\U0001F5A8"),
    ("data", "Data", "\U0001F4E5"),
    ("settings", "Settings", "\u2699"),
]


def app_dir() -> Path:
    """Where the app keeps its database, settings, backups and log.

    Windows: %LOCALAPPDATA%\\MRP. Data from older versions in Documents\\MRP Analyzer
    is moved here on first start.
    """
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "MRP"
    else:
        base = Path.home() / ".local" / "share" / "MRP"
    base.mkdir(parents=True, exist_ok=True)
    legacy = Path.home() / "Documents" / "MRP Analyzer"
    if legacy.is_dir() and not (base / "workspace.db").exists():
        for name in ("workspace.db", "mapping_profile.json"):
            if (legacy / name).exists():
                try:
                    shutil.copy2(legacy / name, base / name)
                except OSError:
                    pass
    return base


def default_workspace() -> Path:
    return app_dir() / "workspace.db"


def settings_path() -> Path:
    return app_dir() / "settings.json"


def database_config_path() -> Path:
    return app_dir() / "database.json"


def backup_dir() -> Path:
    return app_dir() / "backups"


def user_profile_path() -> Path:
    return app_dir() / "mapping_profile.json"


def log_path() -> Path:
    return app_dir() / "mrp-analyzer.log"


def log_error(context: str) -> None:
    import traceback
    from datetime import datetime

    try:
        with open(log_path(), "a", encoding="utf-8") as fh:
            fh.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {context}\n{traceback.format_exc()}")
    except OSError:
        pass


def asset(name: str) -> Path:
    return Path(__file__).resolve().parent / "assets" / name


def bundled_path(*parts: str) -> Path:
    """Resolve files shipped next to the code, also inside a PyInstaller bundle."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
    return root.joinpath(*parts)


class MainWindow(QMainWindow):
    def __init__(
        self, store: Store, profile: MappingProfile, settings: Settings | None = None, background: bool = True
    ):
        super().__init__()
        self.background = Background(enabled=background, parent=self)
        self.frames = {t: pd.DataFrame() for t in TABLES}
        self.store = store
        self.profile = profile
        self.settings = settings or Settings()
        self.analysis: Analysis | None = None
        self.setWindowTitle("ReThinking MRP")
        self.resize(1440, 900)

        self.setWindowIcon(QIcon(str(asset("emblem.png"))))

        # Sidebar: ReThinking emblem and name, then navigation
        side = QWidget()
        side.setObjectName("SidePanel")
        side.setFixedWidth(232)
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(0, 18, 0, 0)
        side_lay.setSpacing(0)
        brand = QHBoxLayout()
        brand.setContentsMargins(18, 0, 12, 14)
        brand.setSpacing(10)
        emblem = QLabel()
        emblem.setPixmap(QPixmap(str(asset("emblem.png"))).scaled(46, 46, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand.addWidget(emblem)
        names = QVBoxLayout()
        names.setSpacing(0)
        bname = QLabel("ReThinking")
        bname.setObjectName("BrandName")
        btag = QLabel("MRP ANALYZER")
        btag.setObjectName("BrandTag")
        names.addWidget(bname)
        names.addWidget(btag)
        brand.addLayout(names)
        brand.addStretch()
        side_lay.addLayout(brand)
        self.nav = QListWidget()
        self.nav.setObjectName("Sidebar")
        for key, label, icon in NAV:
            it = QListWidgetItem(tr(label))
            it.setData(Qt.UserRole, key)
            self.nav.addItem(it)
        side_lay.addWidget(self.nav, 1)
        footer = QLabel(f"v{__version__}  ·  reads ERP exports, never writes")
        footer.setObjectName("SideFooter")
        footer.setWordWrap(True)
        side_lay.addWidget(footer)

        # Pages
        self.pages: dict[str, P.Page] = {
            "dashboard": P.DashboardPage(),
            "items": P.ItemsPage(),
            "item360": P.Item360Page(),
            "forecast": P.ForecastPage(),
            "replenishment": P.ReplenishmentPage(),
            "suppliers": P.SuppliersPage(),
            "health": P.HealthPage(),
            "expiry": P.ExpiryPage(),
            "consumption": P.ConsumptionPage(),
            "wms": P.WmsPage(),
            "reports": P.ReportsPage(app_dir() / "reports.json"),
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
        self.pages["data"].delete_imports.connect(self.delete_imports)
        self.pages["data"].clear_requested.connect(self.clear_data)
        self.pages["data"].trim_requested.connect(self.trim_movements)
        self.pages["settings"].changed.connect(self.recalculate)
        self.pages["wms"].tolerance_changed.connect(self._set_tolerance)

        # Top bar with global item search
        content = QWidget()
        content.setObjectName("Content")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        rule = QWidget()
        rule.setObjectName("GoldRule")
        cl.addWidget(rule)
        cl.addSpacing(12)
        top = QHBoxLayout()
        top.setContentsMargins(28, 0, 28, 0)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find item by code, name or brand  (Ctrl+F)")
        self.search.setMinimumWidth(380)
        self.search.returnPressed.connect(self._search_submit)
        top.addWidget(self.search)
        cl.addLayout(top)
        cl.addWidget(self.stack, 1)

        root = QWidget()
        root.setObjectName("Content")
        rl = QHBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(side)
        rl.addWidget(content, 1)
        self.setCentralWidget(root)
        self._build_menu()
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)  # indeterminate
        self.busy.setMaximumWidth(160)
        self.busy.setMaximumHeight(10)
        self.busy.setTextVisible(False)
        self.busy.hide()
        self.busy_label = QLabel()
        self.statusBar().addPermanentWidget(self.busy_label)
        self.statusBar().addPermanentWidget(self.busy)
        self.background.busy_changed.connect(self._set_busy)
        translate_tree(self)
        self.nav.setCurrentRow(0)
        self.refresh()

    def _set_busy(self, busy: bool, label: str) -> None:
        self.busy.setVisible(busy)
        self.busy_label.setText(label if busy else "")
        self.pages["data"].setEnabled(not busy)

    def closeEvent(self, event):  # noqa: N802
        self.background.wait(30000)  # let a running import finish writing
        super().closeEvent(event)

    # ---- menu -------------------------------------------------------------------
    def _build_menu(self) -> None:
        m = self.menuBar().addMenu("&File")
        for text, slot, key in (
            ("Open workspace…", self.open_workspace, QKeySequence.Open),
            ("Database connection…", self.database_dialog, None),
            ("Load mapping profile…", self.load_profile, None),
            ("Export this page to Excel…", self.export_view, QKeySequence("Ctrl+E")),
            ("Quit", self.close, QKeySequence.Quit),
        ):
            act = QAction(text, self)
            if key:
                act.setShortcut(key)
            act.triggered.connect(slot)
            m.addAction(act)
        lang = self.menuBar().addMenu("Language")
        for code, name in LANGUAGES.items():
            act = QAction(name, self)
            act.setCheckable(True)
            act.setChecked(code == language())
            act.triggered.connect(lambda _=False, c=code: self.set_language(c))
            lang.addAction(act)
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
            words = text.split()  # every word must appear in the code, name or brand
            hay = (p["item_code"].astype(str) + " " + p["description"].fillna("").astype(str) + " "
                   + p["brands"].fillna("").astype(str))
            hits = p[[all(w.lower() in h.lower() for w in words) for h in hay]]
            if hits.empty:
                self.statusBar().showMessage(f"No item matches “{text}”", 4000)
                return
            exact = hits
        self.open_item(exact["item_code"].iloc[0])

    # ---- data -------------------------------------------------------------------
    def import_dialog(self, table: str) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Import export", "", "ERP / WMS exports (*.csv *.txt *.tsv *.xlsx *.xlsm *.xls);;All files (*)"
        )
        if not paths:
            return
        # Column matching needs the window, so it happens here; reading the files and
        # writing the database run in the background.
        try:
            mapping = self._confirm_mapping(Path(paths[0]), table)
        except (ImportError_, OSError) as exc:
            QMessageBox.warning(self, "Import", f"✖ {exc}")
            return
        except Exception as exc:
            log_error(f"Preview of {paths[0]} failed")
            QMessageBox.warning(self, "Import", f"✖ {Path(paths[0]).name}: {type(exc).__name__}: {exc}\nDetails saved to {log_path()}")
            return
        if mapping is None:
            return
        profile, store = self.profile, self.store

        def work() -> list[str]:
            messages: list[str] = []
            try:
                store.backup(backup_dir())
            except Exception:
                log_error("Backup before import failed")
            for p in paths:
                name = Path(p).name
                try:
                    result = import_file(p, table, profile, mapping=mapping)
                    store.save(result)
                    messages.append(f"✔ {name}: {result.rows_imported:,} of {result.rows_read:,} rows imported")
                    messages.extend(f"      ⚠ {e}" for e in result.errors)
                except MappingNeeded as exc:
                    messages.append(f"✖ {exc} Its columns differ from the first file: import it on its own.")
                except (ImportError_, AlreadyImported) as exc:
                    messages.append(f"✖ {exc}")
                except Exception as exc:  # never fail silently
                    log_error(f"Import of {p} as {table} failed")
                    messages.append(f"✖ {name}: {type(exc).__name__}: {exc}\n      Details saved to {log_path()}")
            return messages

        def done(messages: list[str]) -> None:
            QMessageBox.information(self, "Import", "\n".join(messages))
            self.refresh()

        self.background.run(work, done, self._job_failed, f"Importing {len(paths)} file(s)…")

    def _job_failed(self, message: str, details: str) -> None:
        try:
            with open(log_path(), "a", encoding="utf-8") as fh:
                fh.write("\n" + details)
        except OSError:
            pass
        QMessageBox.warning(self, APP_NAME, f"{message}\n\nDetails saved to {log_path()}")

    def _confirm_mapping(self, path: Path, table: str, preview=None):
        """Show the column-matching dialog; returns the chosen mapping or None."""
        preview = preview or preview_file(path, table, self.profile)
        dlg = MappingDialog(path, table, preview, self.profile.tables.get(table), self)
        if dlg.exec() != MappingDialog.Accepted:
            return None
        mapping = dlg.mapping()
        if dlg.remember.isChecked():
            old = self.profile.tables.get(table)
            if old is not None:
                mapping.movement_types = {**old.movement_types, **mapping.movement_types}
            self.profile.tables[table] = mapping
            if self.profile.name in ("Generic ERP export", "built-in"):
                self.profile.name = "My ERP"
            try:
                self.profile.save(user_profile_path())
            except OSError:
                log_error("Saving mapping profile failed")
        return mapping

    def open_workspace(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Open or create workspace", str(default_workspace()), "Workspace (*.db)",
            options=QFileDialog.DontConfirmOverwrite,
        )
        if path:
            self.store.close()
            self.store = Store(path)
            self.refresh()

    # ---- removing data -----------------------------------------------------------
    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, APP_NAME, tr(text), QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def _remove(self, label: str, action) -> None:
        """Back up, run `action(store)` in the background, then reload."""
        store = self.store

        def work():
            try:
                store.backup(backup_dir())
            except Exception:
                log_error("Backup before removing data failed")
            return action(store)

        def done(n):
            self.statusBar().showMessage(tr(f"Removed {n:,} rows"), 8000)
            self.refresh()

        self.background.run(work, done, self._job_failed, label)

    def delete_imports(self, ids: list) -> None:
        b = self.pages["data"].batches.model.frame()
        names = b[b["id"].isin(ids)]["file"].astype(str).tolist()
        shown = "\n".join(names[:10]) + ("\n…" if len(names) > 10 else "")
        if self._confirm(f"Delete {len(ids)} import(s) and the rows they brought in?\n\n{shown}"):
            self._remove("Deleting imports…", lambda s: s.delete_batches(ids))

    def clear_data(self, table: str) -> None:
        if not table:
            if self._confirm("Clear everything: all imported data and the import history?"):
                self._remove("Clearing…", lambda s: s.clear_all())
            return
        label = P.DataPage.TABLE_LABELS.get(table, table)
        if self._confirm(f"Remove all '{label}' data and its import history?"):
            self._remove("Clearing…", lambda s: s.clear_table(table))

    def trim_movements(self, day) -> None:
        if self._confirm(f"Remove stock movements dated before {day:%Y-%m-%d}?"):
            self._remove("Removing old movements…", lambda s: s.delete_movements_before(day))

    def set_language(self, code: str) -> None:
        save_language(settings_path(), code)
        for act in self.menuBar().actions():
            if act.menu() and act.menu().title() in ("Language", tr("Language")):
                for a in act.menu().actions():
                    a.setChecked(a.text() == LANGUAGES[code])
        if code != language():
            QMessageBox.information(self, APP_NAME, "Restart MRP to change the language.\n"
                                    "أعد تشغيل MRP لتغيير اللغة.")

    def database_dialog(self) -> None:
        from mrp_app.storage.connection import DatabaseConfig, open_store  # noqa: PLC0415
        from mrp_app.ui.database_dialog import DatabaseDialog, server_is_empty  # noqa: PLC0415

        dlg = DatabaseDialog(DatabaseConfig.load(database_config_path()), self)
        if dlg.exec() != QDialog.Accepted:
            return
        cfg = dlg.config
        try:
            new = open_store(cfg, default_workspace(), dlg.password)
        except Exception as exc:  # noqa: BLE001
            log_error("Opening database failed")
            QMessageBox.warning(self, APP_NAME, f"Could not open the database:\n{exc}")
            return
        if dlg.copy_local and cfg.kind == "sqlserver" and self.store.kind == "sqlite":
            if server_is_empty(new):
                rows = self.store.copy_to(new)
                self.statusBar().showMessage(f"Copied {sum(rows.values()):,} rows to the server", 8000)
            else:
                QMessageBox.information(self, APP_NAME, "The server already has data, so nothing was copied. "
                                        "Your local file is unchanged.")
        cfg.save(database_config_path())
        self.background.wait(30000)
        self.store.close()
        self.store = new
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
        """Reload everything from the database and recalculate, in the background."""
        store, settings = self.store, self.settings

        def work():
            frames = {t: store.load(t) for t in TABLES}
            return frames, store.batches(), self._analyse(frames, settings)

        def done(res):
            self.frames, batches, analysis = res
            counts = {t: len(df) for t, df in self.frames.items()}
            self.pages["data"].set_state(
                counts, batches,
                f"Database: {self.store.path}    ·    Mapping profile: {self.profile.name}",
            )
            self._apply(analysis)

        self.background.run(work, done, self._job_failed, "Loading data…")

    @staticmethod
    def _analyse(frames, settings) -> Analysis:
        f = frames
        return Analysis(f["movements"], f["on_hand"], f["items"], f["open_orders"], f["wms_stock"], settings,
                        purchase_orders=f["purchase_orders"])

    def recalculate(self) -> None:
        frames, settings = self.frames, self.settings
        self.background.run(lambda: self._analyse(frames, settings), self._apply, self._job_failed, "Recalculating…")

    def _apply(self, analysis: Analysis) -> None:
        self.analysis = analysis
        for key, page in self.pages.items():
            if key != "data":
                page.update_analysis(self.analysis)
        p = self.analysis.item_profile
        names = [P.item_label(c, d, b) for c, d, b in zip(p["item_code"], p["description"], p["brands"])]
        completer = QCompleter(names, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.activated.connect(lambda _t: self._search_submit())
        self.search.setCompleter(completer)
        self.statusBar().showMessage(
            tr(f"{len(p):,} items · data up to {self.analysis.as_of:%Y-%m-%d} · workspace {self.store.path}")
        )


def run(argv: list[str]) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(asset("emblem.png"))))
    if sys.platform == "win32":
        # Own taskbar identity, so Windows shows the ReThinking icon, not Python's.
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ReThinking.MRPAnalyzer")
        except (AttributeError, OSError):
            pass
    app.setStyle("Fusion")
    set_language(load_language(settings_path()))
    app.setStyleSheet(QSS + (RTL_QSS if is_rtl() else ""))
    if is_rtl():
        app.setLayoutDirection(Qt.RightToLeft)
    def excepthook(exc_type, exc, tb):
        import traceback

        with open(log_path(), "a", encoding="utf-8") as fh:
            fh.write("".join(traceback.format_exception(exc_type, exc, tb)))
        QMessageBox.critical(None, APP_NAME, f"Something went wrong: {exc}\n\nDetails saved to {log_path()}")

    sys.excepthook = excepthook
    profile = MappingProfile("built-in", thousands=",")
    for candidate in (user_profile_path(), bundled_path("mapping_profiles", "default.json")):
        try:
            if candidate.exists():
                profile = MappingProfile.load(candidate)
                break
        except (OSError, ValueError):
            log_error(f"Could not read mapping profile {candidate}")
    from mrp_app.storage.connection import DatabaseConfig, open_store  # noqa: PLC0415

    cfg = DatabaseConfig.load(database_config_path())
    try:
        store = open_store(cfg, default_workspace())
    except Exception as exc:  # noqa: BLE001
        log_error("Opening the shared database failed")
        QMessageBox.warning(None, APP_NAME, f"Could not reach {cfg.label}:\n{str(exc).splitlines()[0][:300]}\n\n"
                            "Opening the local file instead. Use File > Database connection to retry.")
        store = Store(default_workspace())
    window = MainWindow(store, profile)
    window.show()
    return app.exec()

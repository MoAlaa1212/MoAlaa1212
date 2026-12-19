"""Builds the main window offscreen with sample data and walks every page."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from mrp_app.importing.importer import import_file  # noqa: E402
from mrp_app.storage.db import Store  # noqa: E402
from mrp_app.ui.main_window import NAV, MainWindow  # noqa: E402


@pytest.fixture
def window(profile, sample_dir):
    app = QApplication.instance() or QApplication([])
    store = Store()
    for table in ("items", "movements", "on_hand", "open_orders", "wms_stock", "purchase_orders"):
        store.save(import_file(sample_dir / f"{table}.csv", table, profile))
    win = MainWindow(store, profile, background=False)
    yield win
    win.close()
    app.processEvents()


def test_every_page_renders(window):
    for key, _, _ in NAV:
        window.go(key)
        assert window.stack.currentWidget() is window.pages[key]
    assert window.pages["replenishment"].rec.model.rowCount() > 0
    assert window.pages["wms"].table_.model.rowCount() > 0
    assert window.pages["forecast"].fc.model.rowCount() > 0
    assert window.pages["suppliers"].suppliers.model.rowCount() == 3
    assert window.pages["expiry"].fefo.model.rowCount() > 0
    cons = window.pages["consumption"]
    assert cons.dim.count() == 5 and cons.dim_summary.model.rowCount() == 3
    cons._drill(cons.dim_summary.proxy.index(0, 0))
    assert cons.dim_items.proxy.rowCount() == 2


def test_forecast_settings_toggle(window):
    page = window.pages["settings"]
    page.use_forecast.setChecked(False)
    page._apply()
    assert window.settings.reorder.use_forecast is False
    page.use_forecast.setChecked(True)
    page._apply()
    assert window.settings.reorder.use_forecast is True


def test_item_links_open_item_360(window):
    window.pages["items"].items.item_activated.emit("SP-3003")
    assert window.stack.currentWidget() is window.pages["item360"]
    assert window.pages["item360"].cards["class"].value.text() == "NON-MOVING"
    assert window.pages["item360"].wms.model.rowCount() == 2


def test_dashboard_card_filters_target_page(window):
    window.go("wms", {"gap_type": "QTY_DIFF"})
    assert window.pages["wms"].table_.proxy.rowCount() == 2


def test_global_search(window):
    window.search.setText("v-belt")
    window._search_submit()
    assert window.pages["item360"].current == "SP-3002"


def test_import_flow_with_column_dialog(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    import mrp_app.ui.main_window as mw
    from mrp_app.ui.mapping_dialog import MappingDialog

    f = tmp_path / "odoo_stock.txt"
    f.write_text(
        "Location\tProduct Code\tProduct/Name\tBrand\tUnit\tInventoried Quantity\n"
        "CAI/Stock\tRM-1001\tSteel\tX\tSHT\t77\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(mw, "user_profile_path", lambda: tmp_path / "profile.json")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([str(f)], "")))
    shown = {}
    monkeypatch.setattr(MappingDialog, "exec", lambda self: (shown.setdefault("guess", self.mapping()), MappingDialog.Accepted)[1])
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: shown.setdefault("msg", a[2])))

    window.import_dialog("on_hand")
    assert shown["guess"].columns["item_code"] == "Product Code"
    assert "1 of 1 rows imported" in shown["msg"], shown["msg"]
    oh = window.store.load("on_hand")
    assert oh.set_index(["item_code", "warehouse"]).loc[("RM-1001", "CAI"), "quantity"] == 77
    assert (tmp_path / "profile.json").exists()


def test_unexpected_error_is_reported_not_silent(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    import mrp_app.ui.main_window as mw

    monkeypatch.setattr(mw, "log_path", lambda: tmp_path / "log.txt")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(lambda *a, **k: ([str(tmp_path / "nope.csv")], "")))
    shown = {}
    for name in ("information", "warning"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: shown.setdefault("msg", a[2])))
    window.import_dialog("on_hand")
    assert "nope.csv" in shown["msg"] and "✖" in shown["msg"]


def test_background_import_and_backup(profile, sample_dir, tmp_path, monkeypatch):
    """Real background mode: the import runs on a worker thread, the database is
    backed up first, and the window is updated when the job finishes."""
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    import mrp_app.ui.main_window as mw
    from mrp_app.ui.mapping_dialog import MappingDialog

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw, "backup_dir", lambda: tmp_path / "backups")
    monkeypatch.setattr(mw, "user_profile_path", lambda: tmp_path / "profile.json")
    store = Store(tmp_path / "workspace.db")
    win = MainWindow(store, profile, background=True)
    win.background.wait()
    app.processEvents()
    monkeypatch.setattr(QFileDialog, "getOpenFileNames",
                        staticmethod(lambda *a, **k: ([str(sample_dir / "on_hand.csv")], "")))
    monkeypatch.setattr(MappingDialog, "exec", lambda self: MappingDialog.Accepted)
    shown = {}
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: shown.setdefault("msg", a[2])))
    win.import_dialog("on_hand")
    for _ in range(200):
        win.background.wait(100)
        app.processEvents()
        if "msg" in shown and win.frames["on_hand"].shape[0]:
            break
    assert "rows imported" in shown["msg"]
    assert len(win.frames["on_hand"]) == 13  # RM-1001 in CAI under two brands
    assert list((tmp_path / "backups").glob("workspace-*.db"))
    win.close()
    store.close()
    # Saved on disk: a new connection sees the data.
    assert len(Store(tmp_path / "workspace.db").load("on_hand")) == 13


def test_database_dialog_needs_server(window):
    from mrp_app.storage.connection import DatabaseConfig
    from mrp_app.ui.database_dialog import DatabaseDialog

    dlg = DatabaseDialog(DatabaseConfig())
    assert dlg.local.isChecked() and not dlg.fields.isEnabled()
    dlg.server.setChecked(True)
    assert dlg.fields.isEnabled()
    assert dlg.test() is False and "server" in dlg.result.text()


def test_reports_page_run_now(window, tmp_path):
    page = window.pages["reports"]
    page.folder.setText(str(tmp_path))
    page.pdf.setChecked(False)
    paths = page.run_now()
    assert len(paths) == 1 and paths[0].suffix == ".xlsx" and paths[0].exists()


def test_every_page_with_only_movements_and_stock(profile, sample_dir):
    """A user who has imported just the two basic exports: nothing may crash."""
    app = QApplication.instance() or QApplication([])
    store = Store()
    for table in ("movements", "on_hand"):
        store.save(import_file(sample_dir / f"{table}.csv", table, profile))
    win = MainWindow(store, profile, background=False)
    for key, _, _ in NAV:
        win.go(key)
    win.open_item("RM-1001")
    assert win.pages["item360"].current == "RM-1001"
    win.close()
    app.processEvents()


def test_empty_workspace_opens(profile):
    app = QApplication.instance() or QApplication([])
    win = MainWindow(Store(), profile, background=False)
    for key, _, _ in NAV:
        win.go(key)
    win.close()
    app.processEvents()


def test_data_page_delete_selected_import(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    page = window.pages["data"]
    df = page.batches.model.frame()
    row = int(df.index[df["data"] == "WMS stock (bins / lots)"][0])
    page.batches.view.selectRow(page.batches.proxy.mapFromSource(page.batches.model.index(row, 0)).row())
    ids = page.selected_import_ids()
    assert len(ids) == 1
    window.delete_imports(ids)
    assert window.store.counts()["wms_stock"] == 0
    assert window.pages["wms"].table_.model.rowCount() == 0
    window.clear_data("")
    assert sum(window.store.counts().values()) == 0


def test_search_by_name_or_brand_and_item_360_shows_both(window):
    window.search.setText("arcelor steel")  # brand + part of the name, any case
    window._search_submit()
    page = window.pages["item360"]
    assert page.current == "RM-1001"
    assert "Steel sheet 2mm" in page.name.text() and "ArcelorMittal" in page.name.text()
    assert "Ezz Steel" in page.picker.currentText()
    assert page.picker.completer().filterMode() == Qt.MatchContains
    rec = window.analysis.rec_warehouse
    assert {"description", "brand"} <= set(rec.columns) and list(rec.columns).index("brand") <= 4

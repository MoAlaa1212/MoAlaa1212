"""Builds the main window offscreen with sample data and walks every page."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtWidgets import QApplication  # noqa: E402

from mrp_app.importing.importer import import_file  # noqa: E402
from mrp_app.storage.db import Store  # noqa: E402
from mrp_app.ui.main_window import NAV, MainWindow  # noqa: E402


@pytest.fixture
def window(profile, sample_dir):
    app = QApplication.instance() or QApplication([])
    store = Store()
    for table in ("items", "movements", "on_hand", "open_orders", "wms_stock"):
        store.save(import_file(sample_dir / f"{table}.csv", table, profile))
    win = MainWindow(store, profile)
    yield win
    win.close()
    app.processEvents()


def test_every_page_renders(window):
    for key, _, _ in NAV:
        window.go(key)
        assert window.stack.currentWidget() is window.pages[key]
    assert window.pages["replenishment"].rec.model.rowCount() > 0
    assert window.pages["wms"].table_.model.rowCount() > 0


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

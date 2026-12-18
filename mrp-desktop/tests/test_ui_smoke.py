"""Builds the main window offscreen with sample data loaded (no clicks)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtWidgets import QApplication  # noqa: E402

from mrp_app.importing.importer import import_file  # noqa: E402
from mrp_app.storage.db import Store  # noqa: E402
from mrp_app.ui.main_window import MainWindow  # noqa: E402


def test_main_window_shows_recommendations(profile, sample_dir):
    app = QApplication.instance() or QApplication([])
    store = Store()
    for table in ("items", "movements", "on_hand", "open_orders"):
        store.save(import_file(sample_dir / f"{table}.csv", table, profile))
    win = MainWindow(store, profile)
    assert win.rec_model.rowCount() > 0
    assert win.transfer_model.rowCount() > 0
    win.rec_level.setCurrentIndex(1)  # company-wide
    assert "warehouse" not in win.rec_model.frame().columns
    win.close()
    app.processEvents()

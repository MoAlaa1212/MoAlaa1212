import pytest

from mrp_app import i18n
from mrp_app.i18n import set_language, tr


@pytest.fixture
def arabic():
    set_language("ar")
    yield
    set_language("en")


def test_english_is_unchanged():
    set_language("en")
    assert tr("Dashboard") == "Dashboard" and tr("Status: all") == "Status: all"


def test_arabic_words_filters_and_notes(arabic):
    assert tr("Dashboard") == "لوحة المتابعة"
    assert tr("REORDER") == "أعد الطلب"
    assert tr("Status: all") == "الحالة: الكل"
    assert tr("on order 100 · 2 warehouse(s)") == "تحت الطلب 100 · 2 مخزن"
    assert tr("1,234 of 5,000 rows") == "1,234 من 5,000 سطر"
    assert tr("monthly ≈ 247 · turnover 22.8×/yr") == "شهرياً ≈ 247 · الدوران 22.8 مرة/سنة"
    assert tr("RM-1001") == "RM-1001"  # data is never translated


def test_every_header_and_status_has_arabic(arabic):
    from mrp_app.ui.style import STATUS_COLORS
    from mrp_app.ui.table_model import header_label

    for status in STATUS_COLORS:
        assert tr(status) != status, status
    for col in ("item_code", "on_hand", "reorder_point", "expiry_status", "avg_lead_days", "difference_value"):
        assert header_label(col) != col.replace("_", " ").capitalize(), col


def test_language_saved(tmp_path):
    p = tmp_path / "settings.json"
    assert i18n.load_language(p) == "en"
    i18n.save_language(p, "ar")
    assert i18n.load_language(p) == "ar"


def test_window_in_arabic_keeps_filters_working(arabic, profile, sample_dir):
    from PySide6.QtWidgets import QApplication

    from mrp_app.importing.importer import import_file
    from mrp_app.storage.db import Store
    from mrp_app.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    store = Store()
    for t in ("items", "movements", "on_hand", "wms_stock"):
        store.save(import_file(sample_dir / f"{t}.csv", t, profile))
    w = MainWindow(store, profile, background=False)
    assert w.nav.item(0).text() == "لوحة المتابعة"
    rep = w.pages["replenishment"]
    rep.level.setCurrentIndex(1)  # company-wide, by position not by (translated) text
    rep.rec.set_filter("status", "REORDER")
    assert rep.rec.proxy.rowCount() > 0
    assert rep.rec.proxy.index(0, rep.rec.model.frame().columns.get_loc("status")).data() == "أعد الطلب"
    w.close()
    app.processEvents()

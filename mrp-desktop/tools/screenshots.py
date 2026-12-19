"""Render every page with the sample data to docs/screens/*.png (offscreen)."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from mrp_app.importing.importer import import_file  # noqa: E402
from mrp_app.importing.mapping import MappingProfile  # noqa: E402
from mrp_app.storage.db import Store  # noqa: E402
from mrp_app.ui.main_window import NAV, MainWindow  # noqa: E402
from mrp_app.ui.style import QSS, RTL_QSS  # noqa: E402

app = QApplication([])
if os.environ.get("MRP_LANG") == "ar":  # Arabic, right to left: saved as <page>-ar.png
    from PySide6.QtCore import Qt

    from mrp_app.i18n import set_language

    set_language("ar")
    app.setLayoutDirection(Qt.RightToLeft)
SUFFIX = "-ar" if os.environ.get("MRP_LANG") == "ar" else ""
app.setStyle("Fusion")
app.setStyleSheet(QSS + (RTL_QSS if SUFFIX else ""))
profile = MappingProfile.load(ROOT / "mapping_profiles" / "default.json")
store = Store()
for t in ("items", "movements", "on_hand", "open_orders", "wms_stock", "purchase_orders"):
    r = import_file(ROOT / "sample_data" / f"{t}.csv", t, profile)
    r.source = f"sample_data/{t}.csv"
    store.save(r)
win = MainWindow(store, profile, background=False)
win.resize(1440, 900)
win.show()
out = ROOT / "docs" / "screens"
out.mkdir(parents=True, exist_ok=True)
only = sys.argv[1:]
for key, _, _ in NAV:
    if only and key not in only:
        continue
    win.go(key)
    if key == "item360":
        win.open_item("RM-1001")
    app.processEvents()
    win.grab().save(str(out / f"{key}{SUFFIX}.png"))
    if key == "item360":  # lower half: consumption by month / year, stock by brand
        from PySide6.QtWidgets import QScrollArea

        page = win.pages["item360"]
        area = page.findChild(QScrollArea)
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
        for i, name in ((0, "item360_months"), (2, "item360_brands")):
            page.tabs.setCurrentIndex(i)
            app.processEvents()
            win.grab().save(str(out / f"{name}{SUFFIX}.png"))
        page.tabs.setCurrentIndex(0)
        area.verticalScrollBar().setValue(0)
    if key == "consumption":
        page = win.pages["consumption"]
        page.tabs.setCurrentIndex(1)
        app.processEvents()
        win.grab().save(str(out / f"consumption_by{SUFFIX}.png"))
        page.tabs.setCurrentIndex(0)
print("saved to", out)

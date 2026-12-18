"""Headless runs, used by Windows Task Scheduler: `MRP.exe --report "Weekly pack"`."""

from __future__ import annotations

from datetime import datetime


def run_scheduled_report(name: str) -> int:
    from PySide6.QtGui import QGuiApplication  # noqa: PLC0415 (PDF drawing needs it)

    from mrp_app.reports.schedule import ScheduleBook, analysis_from_store, run_report  # noqa: PLC0415
    from mrp_app.storage.connection import DatabaseConfig, open_store  # noqa: PLC0415
    from mrp_app.ui.main_window import (  # noqa: PLC0415
        app_dir,
        database_config_path,
        default_workspace,
        log_error,
    )

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 - keep alive
    book = ScheduleBook.load(app_dir() / "reports.json")
    s = book.get(name)
    if s is None:
        log_error(f"Scheduled report '{name}' not found in reports.json")
        return 2
    try:
        store = open_store(DatabaseConfig.load(database_config_path()), default_workspace())
        try:
            paths = run_report(s, analysis_from_store(store))
        finally:
            store.close()
        s.last_result = "OK: " + ", ".join(p.name for p in paths)
        code = 0
    except Exception as exc:  # noqa: BLE001 - recorded for the Reports page
        log_error(f"Scheduled report '{name}' failed")
        s.last_result = f"Failed: {str(exc).splitlines()[0][:200]}"
        code = 1
    s.last_run = f"{datetime.now():%Y-%m-%d %H:%M}"
    book.upsert(s)
    return code

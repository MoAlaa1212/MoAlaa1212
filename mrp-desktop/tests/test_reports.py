from datetime import datetime

import pandas as pd
import pytest
from openpyxl import load_workbook

from mrp_app.analysis.engine import Analysis
from mrp_app.importing.importer import import_file
from mrp_app.reports import build_excel, build_pdf, report_frames
from mrp_app.reports.schedule import (
    ReportSchedule,
    ScheduleBook,
    analysis_from_store,
    run_report,
    schtasks_create_args,
)
from mrp_app.storage.db import Store

TABLES = ("items", "movements", "on_hand", "open_orders", "wms_stock", "purchase_orders")


@pytest.fixture
def analysis(profile, sample_dir):
    store = Store()
    for t in TABLES:
        store.save(import_file(sample_dir / f"{t}.csv", t, profile))
    return analysis_from_store(store)


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    # A full QApplication: other test files open windows in the same process.
    return QApplication.instance() or QApplication([])


def test_frames_cover_every_section(analysis):
    f = report_frames(analysis)
    assert len(f["Reorder now"]) > 0 and (f["Reorder now"]["status"] == "REORDER").all()
    assert len(f["Late POs"]) == 2 and len(f["FEFO alerts"]) > 0 and len(f["WMS gaps"]) > 0
    assert f["WMS gaps"]["difference_value"].abs().dropna().is_monotonic_decreasing


def test_excel_has_summary_and_formatted_sheets(analysis, tmp_path):
    p = build_excel(analysis, tmp_path / "r.xlsx", "Demo Co")
    wb = load_workbook(p)
    assert wb.sheetnames[0] == "Summary" and "Reorder now" in wb.sheetnames and "By cost center" in wb.sheetnames
    assert "Demo Co" in wb["Summary"]["A1"].value
    ws = wb["Reorder now"]
    assert ws["A1"].value == "Item code" and ws["A1"].fill.fgColor.rgb.endswith("E1AB46")
    assert ws.freeze_panes == "A2"


def test_pdf_is_written(analysis, tmp_path, qapp):
    p = build_pdf(analysis, tmp_path / "r.pdf")
    data = p.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 5000


def test_run_report_names_and_prunes(analysis, tmp_path, qapp):
    s = ReportSchedule(name="Weekly: pack", folder=str(tmp_path), keep=2)
    for day in (1, 2, 3):
        run_report(s, analysis, now=datetime(2026, 12, day, 7, 0))
    xlsx = sorted(x.name for x in tmp_path.glob("*.xlsx"))
    assert xlsx == ["Weekly- pack 2026-12-02 0700.xlsx", "Weekly- pack 2026-12-03 0700.xlsx"]
    assert len(list(tmp_path.glob("*.pdf"))) == 2


def test_schedule_book_and_task_arguments(tmp_path):
    book = ScheduleBook.load(tmp_path / "reports.json")
    book.upsert(ReportSchedule(name="Weekly", folder="C:/r", frequency="weekly", weekday="SUN", time="07:30"))
    book.upsert(ReportSchedule(name="weekly", folder="C:/x", frequency="monthly", day=5))  # same name: replaced
    again = ScheduleBook.load(tmp_path / "reports.json")
    assert len(again.schedules) == 1 and again.get("WEEKLY").folder == "C:/x"
    args = schtasks_create_args(again.schedules[0])
    assert args[:5] == ["schtasks", "/Create", "/F", "/TN", "ReThinking MRP\\weekly"]
    assert args[-4:] == ["/SC", "MONTHLY", "/D", "5"] and "--report" in args[6]
    daily = schtasks_create_args(ReportSchedule(name="D", folder=".", frequency="daily", time="06:00"))
    assert daily[-2:] == ["/SC", "DAILY"] and "06:00" in daily


def test_cli_runs_a_saved_schedule(monkeypatch, tmp_path, profile, sample_dir, qapp):
    import mrp_app.ui.main_window as mw
    from mrp_app.cli import run_scheduled_report

    monkeypatch.setattr(mw, "app_dir", lambda: tmp_path)
    store = Store(tmp_path / "workspace.db")
    for t in TABLES:
        store.save(import_file(sample_dir / f"{t}.csv", t, profile))
    store.close()
    out = tmp_path / "out"
    book = ScheduleBook.load(tmp_path / "reports.json")
    book.upsert(ReportSchedule(name="Nightly", folder=str(out), pdf=False))
    assert run_scheduled_report("Nightly") == 0
    assert len(list(out.glob("Nightly *.xlsx"))) == 1
    s = ScheduleBook.load(tmp_path / "reports.json").get("Nightly")
    assert s.last_result.startswith("OK") and s.last_run
    assert run_scheduled_report("Missing") == 2


@pytest.mark.parametrize("tables", [(), ("movements", "on_hand")])
def test_pack_with_little_data(tables, profile, sample_dir, tmp_path, qapp):
    store = Store()
    for t in tables:
        store.save(import_file(sample_dir / f"{t}.csv", t, profile))
    a = analysis_from_store(store)
    assert build_excel(a, tmp_path / "r.xlsx").exists()
    assert build_pdf(a, tmp_path / "r.pdf").exists()

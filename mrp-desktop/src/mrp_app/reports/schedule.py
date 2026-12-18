"""Scheduled report runs through Windows Task Scheduler.

Each schedule is saved in reports.json in the app folder and registered as a task
"ReThinking MRP\\<name>" that starts `MRP.exe --report "<name>"`. That run opens the same
database the app uses, builds the report pack into the chosen folder and exits; it runs
while the user is signed in, so no password is stored with the task.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import pandas as pd

from mrp_app.analysis.engine import Analysis, Settings
from mrp_app.reports.builder import build_excel, build_pdf

TASK_FOLDER = "ReThinking MRP"
FREQUENCIES = {"daily": "Every day", "weekly": "Every week", "monthly": "Every month"}
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]
TABLES = ("movements", "on_hand", "items", "open_orders", "wms_stock", "purchase_orders")


@dataclass
class ReportSchedule:
    name: str
    folder: str
    frequency: str = "weekly"
    time: str = "07:00"
    weekday: str = "SUN"
    day: int = 1
    excel: bool = True
    pdf: bool = True
    keep: int = 12  # newest reports kept per format; older ones are deleted
    company: str = ""
    last_run: str = ""
    last_result: str = ""

    def describe(self) -> str:
        when = {"daily": "daily", "weekly": f"every {self.weekday.title()}", "monthly": f"monthly on day {self.day}"}
        return f"{when.get(self.frequency, self.frequency)} at {self.time}"


@dataclass
class ScheduleBook:
    path: Path
    schedules: list[ReportSchedule] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> "ScheduleBook":
        try:
            raw = json.loads(Path(path).read_text(encoding="utf-8"))
            items = [ReportSchedule(**{k: v for k, v in r.items() if k in ReportSchedule.__dataclass_fields__})
                     for r in raw]
        except (OSError, ValueError, TypeError):
            items = []
        return cls(Path(path), items)

    def save(self) -> None:
        self.path.write_text(json.dumps([asdict(s) for s in self.schedules], indent=2, ensure_ascii=False),
                             encoding="utf-8")

    def get(self, name: str) -> ReportSchedule | None:
        return next((s for s in self.schedules if s.name.lower() == name.lower()), None)

    def upsert(self, s: ReportSchedule) -> None:
        self.schedules = [x for x in self.schedules if x.name.lower() != s.name.lower()] + [s]
        self.save()

    def remove(self, name: str) -> None:
        self.schedules = [x for x in self.schedules if x.name.lower() != name.lower()]
        self.save()


# ---------------------------------------------------------------------------------
def safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", name).strip() or "Report"


def launch_command(name: str) -> str:
    """Command line Task Scheduler runs: the packaged exe, or python -m mrp_app."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --report "{name}"'
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else exe
    return f'"{exe}" -m mrp_app --report "{name}"'


def schtasks_create_args(s: ReportSchedule) -> list[str]:
    args = ["schtasks", "/Create", "/F", "/TN", f"{TASK_FOLDER}\\{safe_name(s.name)}",
            "/TR", launch_command(s.name), "/ST", s.time]
    if s.frequency == "daily":
        args += ["/SC", "DAILY"]
    elif s.frequency == "weekly":
        args += ["/SC", "WEEKLY", "/D", s.weekday]
    else:
        args += ["/SC", "MONTHLY", "/D", str(int(s.day))]
    return args


def register_task(s: ReportSchedule) -> tuple[bool, str]:
    """Create or replace the Windows scheduled task. Returns (ok, message)."""
    if sys.platform != "win32":
        return False, "Scheduling needs Windows Task Scheduler; use Run now on this computer."
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(schtasks_create_args(s), capture_output=True, text=True, creationflags=flags)
    return r.returncode == 0, (r.stdout or r.stderr).strip()


def unregister_task(name: str) -> None:
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", f"{TASK_FOLDER}\\{safe_name(name)}"],
                       capture_output=True, text=True, creationflags=flags)


# ---------------------------------------------------------------------------------
def analysis_from_store(store, settings: Settings | None = None) -> Analysis:
    f = {t: store.load(t) for t in TABLES}
    return Analysis(f["movements"], f["on_hand"], f["items"], f["open_orders"], f["wms_stock"],
                    settings or Settings(), purchase_orders=f["purchase_orders"])


def run_report(s: ReportSchedule, analysis: Analysis, now: datetime | None = None) -> list[Path]:
    """Write the pack into s.folder as '<name> YYYY-MM-DD HHMM.xlsx/.pdf'; prune old ones."""
    now = now or datetime.now()
    folder = Path(s.folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{safe_name(s.name)} {now:%Y-%m-%d %H%M}"
    written = []
    if s.excel:
        written.append(build_excel(analysis, folder / f"{stem}.xlsx", s.company))
    if s.pdf:
        written.append(build_pdf(analysis, folder / f"{stem}.pdf", s.company))
    for ext in ("xlsx", "pdf"):
        old = sorted(folder.glob(f"{safe_name(s.name)} ????-??-?? ????.{ext}"))[:-max(int(s.keep), 1)]
        for f in old:
            try:
                f.unlink()
            except OSError:
                pass
    return written


def frame_of(book: ScheduleBook) -> pd.DataFrame:
    rows = [{"name": s.name, "when": s.describe(), "formats": " + ".join(
        x for x, on in (("Excel", s.excel), ("PDF", s.pdf)) if on), "folder": s.folder,
        "last_run": s.last_run, "last_result": s.last_result} for s in book.schedules]
    return pd.DataFrame(rows, columns=["name", "when", "formats", "folder", "last_run", "last_result"])

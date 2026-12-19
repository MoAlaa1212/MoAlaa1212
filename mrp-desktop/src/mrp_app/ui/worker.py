"""Run database and analysis work off the UI thread so the window never freezes."""

from __future__ import annotations

import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str, str)  # message, traceback


class _Job(QRunnable):
    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # reported back to the UI thread
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}", traceback.format_exc())
        else:
            self.signals.done.emit(result)


class Background(QObject):
    """One job at a time, in order. `busy_changed` drives the progress indicator.

    With `enabled=False` jobs run immediately on the calling thread (tests, scripts).
    """

    busy_changed = Signal(bool, str)

    def __init__(self, enabled: bool = True, parent=None):
        super().__init__(parent)
        self.enabled = enabled
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self._pending = 0
        self._jobs: set[_Job] = set()

    def run(
        self,
        fn: Callable[[], Any],
        on_done: Callable[[Any], None],
        on_error: Callable[[str, str], None],
        label: str = "Working…",
    ) -> None:
        if not self.enabled:
            try:
                result = fn()
            except Exception as exc:
                on_error(f"{type(exc).__name__}: {exc}", traceback.format_exc())
            else:
                on_done(result)
            return
        job = _Job(fn)
        job.setAutoDelete(False)
        self._jobs.add(job)

        def finish(handler, *args):
            self._jobs.discard(job)
            self._pending -= 1
            if self._pending == 0:
                self.busy_changed.emit(False, "")
            handler(*args)

        job.signals.done.connect(lambda r: finish(on_done, r))
        job.signals.failed.connect(lambda m, t: finish(on_error, m, t))
        self._pending += 1
        self.busy_changed.emit(True, label)
        self.pool.start(job)

    def wait(self, msecs: int = 60000) -> bool:
        return self.pool.waitForDone(msecs)

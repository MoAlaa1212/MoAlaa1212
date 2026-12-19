"""Entry point: `python -m mrp_app` or the packaged MRP.exe.

`--report "<name>"` builds that scheduled report pack without opening a window
(Windows Task Scheduler starts the app this way)."""

import sys


def main() -> int:
    if "--report" in sys.argv:
        i = sys.argv.index("--report")
        name = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        from mrp_app.cli import run_scheduled_report

        return run_scheduled_report(name)
    from mrp_app.ui.main_window import run

    return run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())

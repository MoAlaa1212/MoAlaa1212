"""Entry point: `python -m mrp_app` or the packaged mrp-app.exe."""

import sys


def main() -> int:
    from mrp_app.ui.main_window import run

    return run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())

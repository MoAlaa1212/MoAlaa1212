"""Build the Windows app folder with PyInstaller.

Run on Windows from the mrp-desktop folder:
    python packaging/build_exe.py
Output: dist/MRP Analyzer/MRP Analyzer.exe (zip the folder to distribute).
"""

import os
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parents[1]
sep = os.pathsep  # ";" on Windows, ":" elsewhere

PyInstaller.__main__.run([
    str(ROOT / "src" / "mrp_app" / "__main__.py"),
    "--name", "MRP",
    "--windowed",
    "--icon", str(ROOT / "src" / "mrp_app" / "ui" / "assets" / "emblem.ico"),
    "--noconfirm",
    "--paths", str(ROOT / "src"),
    # pandas loads Excel readers lazily, so PyInstaller can't see them.
    "--hidden-import", "openpyxl",
    "--hidden-import", "xlrd",
    "--collect-submodules", "openpyxl",
    # SQL Server workspace: the dialect is picked from the URL at run time.
    "--hidden-import", "pyodbc",
    "--hidden-import", "sqlalchemy.dialects.mssql.pyodbc",
    "--hidden-import", "sqlalchemy.dialects.sqlite.pysqlite",
    "--add-data", f"{ROOT / 'mapping_profiles'}{sep}mapping_profiles",
    "--add-data", f"{ROOT / 'src' / 'mrp_app' / 'ui' / 'assets'}{sep}mrp_app/ui/assets",
    "--add-data", f"{ROOT / 'sample_data'}{sep}sample_data",
    "--distpath", str(ROOT / "dist"),
    "--workpath", str(ROOT / "build"),
    "--specpath", str(ROOT / "build"),
])

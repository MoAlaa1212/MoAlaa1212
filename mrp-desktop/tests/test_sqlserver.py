"""SQL Server support. No server runs in CI, so the shared code path is exercised on
SQLite through SQLAlchemy, and the SQL Server side is checked by compiling its DDL."""

import pandas as pd
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateTable

from mrp_app.importing.importer import import_file
from mrp_app.storage import db as dbmod
from mrp_app.storage.connection import DatabaseConfig, open_store
from mrp_app.storage.db import TABLE_DEFS, Store, import_batches, sqlserver_url


def test_tables_compile_for_sql_server_with_unicode_text():
    for table in [import_batches, *TABLE_DEFS.values()]:
        ddl = str(CreateTable(table).compile(dialect=mssql.dialect()))
        assert "CREATE TABLE" in ddl
    items = str(CreateTable(TABLE_DEFS["items"]).compile(dialect=mssql.dialect()))
    assert "NVARCHAR" in items  # Arabic descriptions survive
    mv = str(CreateTable(TABLE_DEFS["movements"]).compile(dialect=mssql.dialect()))
    assert "IDENTITY" in mv


def test_sqlserver_url_windows_and_sql_login(monkeypatch):
    monkeypatch.setattr(dbmod, "best_odbc_driver", lambda: "ODBC Driver 18 for SQL Server")
    u = sqlserver_url(r"SRV01\SQLEXPRESS", "MRP")
    assert u.drivername == "mssql+pyodbc" and u.query["Trusted_Connection"] == "yes"
    assert u.query["driver"] == "ODBC Driver 18 for SQL Server" and u.username is None
    u = sqlserver_url("10.0.0.5,1433", "MRP", "mrp_user", "s3cret", encrypt=True)
    assert "Trusted_Connection" not in u.query and u.username == "mrp_user" and u.query["Encrypt"] == "yes"


def test_best_odbc_driver_prefers_newest(monkeypatch):
    import sys
    import types

    fake = types.SimpleNamespace(drivers=lambda: ["SQL Server", "ODBC Driver 17 for SQL Server",
                                                  "ODBC Driver 18 for SQL Server"])
    monkeypatch.setitem(sys.modules, "pyodbc", fake)
    assert dbmod.best_odbc_driver() == "ODBC Driver 18 for SQL Server"
    monkeypatch.setitem(sys.modules, "pyodbc", types.SimpleNamespace(drivers=lambda: ["SQL Server"]))
    assert dbmod.best_odbc_driver() == "SQL Server"


def test_url_store_and_copy_local_to_server(tmp_path, profile, sample_dir):
    local = Store(tmp_path / "local.db")
    for t in ("items", "movements", "on_hand", "purchase_orders"):
        local.save(import_file(sample_dir / f"{t}.csv", t, profile))
    shared = Store(url=f"sqlite:///{tmp_path / 'shared.db'}")  # stands in for the server
    assert shared.batches().empty
    rows = local.copy_to(shared)
    assert rows["movements"] == len(local.load("movements")) and rows["import_batches"] == 4
    pd.testing.assert_frame_equal(shared.load("items"), local.load("items"))
    # Same file again is still refused on the shared copy (hashes copied too).
    import pytest

    with pytest.raises(dbmod.AlreadyImported):
        shared.save(import_file(sample_dir / "movements.csv", "movements", profile))
    assert shared.backup(tmp_path / "b") is None or shared.kind == "other"


def test_items_upsert_keeps_columns_the_new_export_lacks(profile):
    s = Store()
    from mrp_app.importing.importer import ImportResult

    def res(df, h):
        return ImportResult(table="items", source="x", file_hash=h, rows_read=len(df), data=df)

    s.save(res(pd.DataFrame({"item_code": ["A"], "description": ["Old"], "lead_time_days": [21.0]}), "1"))
    s.save(res(pd.DataFrame({"item_code": ["A", "B"], "description": ["New", "Bee"]}), "2"))
    items = s.load("items").set_index("item_code")
    assert items.loc["A", "description"] == "New" and items.loc["A", "lead_time_days"] == 21
    assert pd.isna(items.loc["B", "lead_time_days"])


def test_config_roundtrip_and_local_default(tmp_path):
    p = tmp_path / "database.json"
    c = DatabaseConfig(kind="sqlserver", server="SRV", database="MRP", user="u")
    c.save(p)
    back = DatabaseConfig.load(p)
    assert back.kind == "sqlserver" and back.server == "SRV" and back.label == "SQL Server SRV/MRP"
    assert DatabaseConfig.load(tmp_path / "missing.json").kind == "local"
    store = open_store(DatabaseConfig(), tmp_path / "w.db")
    assert store.kind == "sqlite"

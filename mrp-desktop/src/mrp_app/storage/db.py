"""Workspace database for imported data: a local SQLite file, or a shared SQL Server.

The ERP stays the system of record: this database only holds copies of exports so
analyses can run over long history without re-importing every time. The same code
runs on both databases through SQLAlchemy; only the connection differs.

Load rules per table:
  - movements:   appended; a file already imported (same SHA-256) is skipped.
  - items:       upserted by item_code (newer export wins for the columns it has).
  - on_hand:     replaced: each import is the current stock snapshot.
  - open_orders: replaced: each import is the current open PO list.
  - wms_stock:   replaced: each import is the current WMS stock snapshot.
  - purchase_orders: upserted by PO number + item (a newer export of the same PO wins).

Databases from older versions are upgraded on open: missing columns are added.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import (
    Column,
    Float,
    Integer,
    MetaData,
    Table,
    UniqueConstraint,
    Unicode,
    UnicodeText,
    bindparam,
    create_engine,
    delete,
    event,
    func,
    inspect,
    insert,
    select,
    text,
)
from sqlalchemy.engine import URL, Engine

from mrp_app.domain.schema import DATE_COLUMNS, STORED_MOVEMENT_COLUMNS, TABLES
from mrp_app.importing.importer import ImportResult

NUMERIC = {"quantity", "unit_cost", "lead_time_days", "moq", "order_multiple", "service_level", "received_qty"}
KEYS = {"item_code", "warehouse", "po_number", "lot", "location", "table_name", "file_hash"}


def _col(name: str, **kw) -> Column:
    """Column type by name: numbers as float, keys as indexable Unicode(100), dates as
    'YYYY-MM-DD' text, the rest as Unicode text (Arabic safe on SQL Server: NVARCHAR)."""
    if name in NUMERIC:
        return Column(name, Float, **kw)
    if name in KEYS:
        return Column(name, Unicode(100), **kw)
    if name in DATE_COLUMNS:
        return Column(name, Unicode(10), **kw)
    return Column(name, Unicode(255), **kw)


metadata = MetaData()
import_batches = Table(
    "import_batches", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    _col("table_name", nullable=False),
    Column("source_file", UnicodeText, nullable=False),
    _col("file_hash", nullable=False),
    Column("rows_read", Integer, nullable=False),
    Column("rows_imported", Integer, nullable=False),
    Column("imported_at", Unicode(19), nullable=False),
    UniqueConstraint("table_name", "file_hash"),
)
TABLE_DEFS: dict[str, Table] = {
    "items": Table("items", metadata, _col("item_code", primary_key=True),
                   *[_col(c) for c in TABLES["items"].columns if c != "item_code"], Column("batch_id", Integer)),
    "movements": Table(
        "movements", metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("batch_id", Integer),
        *[_col(c, nullable=c in STORED_MOVEMENT_COLUMNS[5:]) for c in STORED_MOVEMENT_COLUMNS],
    ),
    # One row per item + warehouse + brand: the same code can be stocked under several brands.
    "on_hand": Table("on_hand", metadata, _col("item_code", nullable=False), _col("warehouse", nullable=False),
                     _col("quantity", nullable=False),
                     *[_col(c) for c in TABLES["on_hand"].columns if c not in ("item_code", "warehouse", "quantity")],
                     Column("batch_id", Integer)),
    "wms_stock": Table("wms_stock", metadata, *[_col(c) for c in TABLES["wms_stock"].columns],
                       Column("batch_id", Integer)),
    "open_orders": Table("open_orders", metadata, *[_col(c) for c in TABLES["open_orders"].columns],
                         Column("batch_id", Integer)),
    "purchase_orders": Table("purchase_orders", metadata, *[_col(c) for c in TABLES["purchase_orders"].columns],
                             Column("batch_id", Integer)),
}


class AlreadyImported(Exception):
    pass


def sqlserver_url(server: str, database: str, user: str = "", password: str = "",
                  driver: str | None = None, encrypt: bool = False) -> URL:
    """SQLAlchemy URL for SQL Server over ODBC. No user: Windows sign-in (trusted)."""
    query = {"driver": driver or best_odbc_driver(), "TrustServerCertificate": "yes",
             "Encrypt": "yes" if encrypt else "no"}
    if not user:
        query["Trusted_Connection"] = "yes"
    return URL.create("mssql+pyodbc", username=user or None, password=password or None,
                      host=server, database=database, query=query)


def best_odbc_driver() -> str:
    """Newest 'ODBC Driver NN for SQL Server' installed; Windows always has 'SQL Server'."""
    try:
        import pyodbc  # noqa: PLC0415 (optional: only needed for SQL Server)

        names = pyodbc.drivers()
    except Exception:  # pragma: no cover - pyodbc missing
        names = []
    modern = sorted((d for d in names if d.startswith("ODBC Driver") and "SQL Server" in d),
                    key=lambda d: int("".join(ch for ch in d if ch.isdigit()) or 0))
    return modern[-1] if modern else "SQL Server"


class Store:
    """Workspace database. Safe to use from the app's background worker thread: all
    work goes through one lock, so only one operation runs at a time in this app.

    Store(path)          local SQLite file (":memory:" for tests)
    Store(url=...)       any SQLAlchemy URL, e.g. sqlserver_url(...) for a shared server
    """

    def __init__(self, path: str | Path = ":memory:", url: str | URL | None = None):
        self.lock = threading.RLock()
        if url is not None:
            self.kind = "sqlserver" if str(getattr(url, "drivername", url)).startswith("mssql") else "other"
            self.engine: Engine = create_engine(url, fast_executemany=True, pool_pre_ping=True) \
                if self.kind == "sqlserver" else create_engine(url)
            u = url if isinstance(url, URL) else None
            self.path = f"{u.host}/{u.database}" if u is not None else str(url)
        else:
            self.kind = "sqlite"
            self.path = str(path)
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
                self.engine = create_engine(f"sqlite:///{self.path}", connect_args={"check_same_thread": False,
                                                                                     "timeout": 30})

                @event.listens_for(self.engine, "connect")
                def _pragmas(dbapi_conn, _rec):  # crash-safe, readers don't block
                    dbapi_conn.execute("PRAGMA journal_mode=WAL")
                    dbapi_conn.execute("PRAGMA synchronous=NORMAL")
            else:
                from sqlalchemy.pool import StaticPool  # noqa: PLC0415

                self.engine = create_engine("sqlite://", poolclass=StaticPool,
                                            connect_args={"check_same_thread": False})
        with self.lock:
            metadata.create_all(self.engine)
            self._upgrade()

    # ------------------------------------------------------------------------------
    def _upgrade(self) -> None:
        """Add columns that newer versions store to a database made by an older one."""
        insp = inspect(self.engine)
        if "on_hand" in insp.get_table_names() and "brand" not in {c["name"] for c in insp.get_columns("on_hand")}:
            # 0.5 keyed stock on item + warehouse; rebuild it so brands get their own rows.
            with self.engine.begin() as conn:
                old = pd.read_sql_query(text("SELECT * FROM on_hand"), conn)
                conn.execute(text("DROP TABLE on_hand"))
                TABLE_DEFS["on_hand"].create(conn)
                self._insert(conn, TABLE_DEFS["on_hand"], old[[c for c in old.columns if c in TABLE_DEFS["on_hand"].c]])
            insp = inspect(self.engine)
        with self.engine.begin() as conn:
            for name, table in TABLE_DEFS.items():
                have = {c["name"] for c in insp.get_columns(name)}
                for col in table.columns:
                    if col.name not in have:
                        kind = col.type.compile(dialect=self.engine.dialect)
                        conn.execute(text(f"ALTER TABLE {name} ADD {col.name} {kind}"))

    def close(self) -> None:
        with self.lock:
            self.engine.dispose()

    def backup(self, folder: str | Path, keep: int = 10) -> Path | None:
        """Local file: copy it to folder/workspace-YYYYmmdd-HHMMSS.db, keep the newest
        `keep`. A shared server is backed up by its own SQL Server maintenance plan."""
        if self.kind != "sqlite" or self.path == ":memory:":
            return None
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"workspace-{datetime.now():%Y%m%d-%H%M%S}.db"
        with self.lock, sqlite3.connect(target) as dst:
            raw = self.engine.raw_connection()
            try:
                raw.driver_connection.backup(dst)
            finally:
                raw.close()
        for f in sorted(folder.glob("workspace-*.db"))[:-keep]:
            try:
                f.unlink()
            except OSError:
                pass
        return target

    # ------------------------------------------------------------------------------
    def save(self, result: ImportResult) -> int:
        """Persist an import in one transaction (all or nothing). Returns the batch id."""
        with self.lock, self.engine.begin() as conn:
            return self._save(conn, result)

    def _save(self, conn, result: ImportResult) -> int:
        b = import_batches
        exists = conn.execute(
            select(b.c.id).where(b.c.table_name == result.table, b.c.file_hash == result.file_hash)
        ).first()
        if exists and result.table == "movements":
            raise AlreadyImported(f"{Path(result.source).name} was already imported.")
        if exists:
            conn.execute(delete(b).where(b.c.id == exists[0]))
        batch_id = conn.execute(insert(b).values(
            table_name=result.table, source_file=result.source, file_hash=result.file_hash,
            rows_read=result.rows_read, rows_imported=result.rows_imported,
            imported_at=datetime.now().isoformat(timespec="seconds"),
        )).inserted_primary_key[0]

        df = result.data.copy()
        for col in DATE_COLUMNS:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col]).dt.strftime("%Y-%m-%d")
        table = TABLE_DEFS[result.table]

        if result.table == "movements":
            df = df[[c for c in STORED_MOVEMENT_COLUMNS if c in df.columns]].copy()
            df["batch_id"] = batch_id
            self._insert(conn, table, df)
        elif result.table == "items":
            cols = [c for c in TABLES["items"].columns if c in df.columns]
            df = df[cols].drop_duplicates("item_code", keep="last")
            existing = pd.read_sql_query(select(table), conn).drop(columns=["batch_id"])
            existing = existing[existing["item_code"].isin(set(df["item_code"]))].set_index("item_code")
            merged = df.set_index("item_code")
            keep = [c for c in existing.columns if c not in merged.columns]
            if keep:  # columns this export doesn't have keep their earlier values
                merged = merged.join(existing[keep], how="left")
            self._delete_keys(conn, table, ["item_code"], df[["item_code"]])
            self._insert(conn, table, merged.reset_index().assign(batch_id=batch_id))
        elif result.table == "purchase_orders":
            cols = [c for c in TABLES["purchase_orders"].columns if c in df.columns]
            self._delete_keys(conn, table, ["po_number", "item_code"],
                              df[["po_number", "item_code"]].drop_duplicates())
            self._insert(conn, table, df[cols].assign(batch_id=batch_id))
        else:  # on_hand / open_orders / wms_stock are snapshots
            conn.execute(delete(table))
            if result.table == "on_hand":
                keys = ["item_code", "warehouse"] + (["brand"] if "brand" in df.columns else [])
                if "brand" in df.columns:
                    df["brand"] = df["brand"].fillna("")
                df = df.groupby(keys, as_index=False).agg(
                    {c: ("sum" if c == "quantity" else "first") for c in df.columns if c not in keys}
                )
                if "brand" in df.columns:
                    df["brand"] = df["brand"].replace("", None)
            df = df.assign(batch_id=batch_id)
            self._insert(conn, table, df[[c for c in df.columns if c in table.c]])
        return int(batch_id)

    @staticmethod
    def _records(df: pd.DataFrame) -> list[dict]:
        return df.astype(object).where(df.notna(), None).to_dict("records")

    def _insert(self, conn, table: Table, df: pd.DataFrame) -> None:
        if not df.empty:
            conn.execute(insert(table), self._records(df))

    def _delete_keys(self, conn, table: Table, keys: list[str], df: pd.DataFrame) -> None:
        if df.empty:
            return
        stmt = delete(table).where(*[table.c[k] == bindparam(f"k_{k}") for k in keys])
        conn.execute(stmt, [{f"k_{k}": r[k] for k in keys} for r in self._records(df)])

    # ------------------------------------------------------------------------------
    def load(self, table: str) -> pd.DataFrame:
        if table not in TABLES:
            raise ValueError(table)
        t = TABLE_DEFS[table]
        cols = STORED_MOVEMENT_COLUMNS if table == "movements" else TABLES[table].columns
        with self.lock, self.engine.connect() as conn:
            df = pd.read_sql_query(select(*[t.c[c] for c in cols]), conn)
        for col in DATE_COLUMNS:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col])
        return df

    def batches(self) -> pd.DataFrame:
        """Every import, newest first, with how many of its rows are still in use
        (a newer snapshot replaces the older one; deleting old movements shrinks it)."""
        b = import_batches
        with self.lock, self.engine.connect() as conn:
            df = pd.read_sql_query(
                select(b.c.id, b.c.table_name, b.c.source_file, b.c.rows_read, b.c.rows_imported, b.c.imported_at)
                .order_by(b.c.id.desc()), conn)
            in_use: dict[int, int] = {}
            for table in TABLE_DEFS.values():
                rows = conn.execute(
                    select(table.c.batch_id, func.count()).where(table.c.batch_id.is_not(None))
                    .group_by(table.c.batch_id)).all()
                for bid, n in rows:
                    in_use[int(bid)] = in_use.get(int(bid), 0) + int(n)
            latest = df.groupby("table_name")["id"].max() if not df.empty else pd.Series(dtype=int)
            legacy = {name: conn.execute(select(func.count()).select_from(t).where(t.c.batch_id.is_(None))).scalar()
                      for name, t in TABLE_DEFS.items()}
        df["rows_in_use"] = df["id"].map(in_use).fillna(0).astype(int)
        # Rows saved by versions before 0.5.1 have no import id: count them on the newest import.
        for name, n in legacy.items():
            if n and name in latest.index:
                df.loc[df["id"] == latest[name], "rows_in_use"] += int(n)
        df["status"] = df["rows_in_use"].map(lambda n: "in use" if n else "replaced / empty")
        cols = ["id", "table_name", "source_file", "imported_at", "rows_imported", "rows_in_use", "status", "rows_read"]
        return df[cols]

    def counts(self) -> dict[str, int]:
        with self.lock, self.engine.connect() as conn:
            return {name: int(conn.execute(select(func.count()).select_from(t)).scalar())
                    for name, t in TABLE_DEFS.items()}

    def delete_batches(self, ids: list[int]) -> int:
        """Remove imports and the rows they brought in. Returns rows removed.
        Removing a file also lets it be imported again."""
        removed = 0
        b = import_batches
        with self.lock, self.engine.begin() as conn:
            info = dict(conn.execute(select(b.c.id, b.c.table_name).where(b.c.id.in_(list(ids)))).all())
            for bid, name in info.items():
                table = TABLE_DEFS[name]
                removed += conn.execute(delete(table).where(table.c.batch_id == bid)).rowcount or 0
                newest = conn.execute(select(func.max(b.c.id)).where(b.c.table_name == name)).scalar()
                if bid == newest:  # rows from before 0.5.1 belong to the newest import
                    removed += conn.execute(delete(table).where(table.c.batch_id.is_(None))).rowcount or 0
                conn.execute(delete(b).where(b.c.id == bid))
        return removed

    def clear_table(self, name: str) -> int:
        """Remove all data of one kind and its import history."""
        table = TABLE_DEFS[name]
        with self.lock, self.engine.begin() as conn:
            n = conn.execute(delete(table)).rowcount or 0
            conn.execute(delete(import_batches).where(import_batches.c.table_name == name))
        return n

    def delete_movements_before(self, day) -> int:
        """Remove stock movements dated before `day` (kept: that day and later).
        Imports left with no rows are removed from the history."""
        t = TABLE_DEFS["movements"]
        cutoff = pd.Timestamp(day).strftime("%Y-%m-%d")
        b = import_batches
        with self.lock, self.engine.begin() as conn:
            n = conn.execute(delete(t).where(t.c.date < cutoff)).rowcount or 0
            used = {r[0] for r in conn.execute(select(t.c.batch_id).distinct()).all()}
            empty = [bid for (bid,) in conn.execute(select(b.c.id).where(b.c.table_name == "movements")).all()
                     if bid not in used]
            if empty and None not in used:
                conn.execute(delete(b).where(b.c.id.in_(empty)))
        return n

    def clear_all(self) -> int:
        with self.lock, self.engine.begin() as conn:
            n = sum(conn.execute(delete(t)).rowcount or 0 for t in TABLE_DEFS.values())
            conn.execute(delete(import_batches))
        return n

    def copy_to(self, other: "Store") -> dict[str, int]:
        """Copy every table into another (empty) workspace, e.g. local file -> SQL Server.
        Returns rows copied per table."""
        out: dict[str, int] = {}
        with self.lock, self.engine.connect() as src, other.lock, other.engine.begin() as dst:
            for name, table in [("import_batches", import_batches), *TABLE_DEFS.items()]:
                df = pd.read_sql_query(select(table), src)
                dst.execute(delete(table))
                if not df.empty:
                    dst.execute(insert(table), self._records(df))
                out[name] = len(df)
        return out

"""Local SQLite store for imported data.

One .db file per company/workspace, kept next to the user's documents. The ERP stays
the system of record: this database only holds copies of exports so analyses can run
over long history without re-importing every time.

Load rules per table:
  - movements:   appended; a file already imported (same SHA-256) is skipped.
  - items:       upserted by item_code (newer export wins).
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

from mrp_app.domain.schema import DATE_COLUMNS, STORED_MOVEMENT_COLUMNS, TABLES
from mrp_app.importing.importer import ImportResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name TEXT NOT NULL,
    source_file TEXT NOT NULL,
    file_hash TEXT NOT NULL,
    rows_read INTEGER NOT NULL,
    rows_imported INTEGER NOT NULL,
    imported_at TEXT NOT NULL,
    UNIQUE (table_name, file_hash)
);
CREATE TABLE IF NOT EXISTS items (
    item_code TEXT PRIMARY KEY,
    description TEXT, uom TEXT, category TEXT,
    unit_cost REAL, lead_time_days REAL, moq REAL, order_multiple REAL, service_level REAL
);
CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER REFERENCES import_batches(id),
    date TEXT NOT NULL,
    item_code TEXT NOT NULL,
    warehouse TEXT NOT NULL,
    quantity REAL NOT NULL,
    movement_type TEXT NOT NULL,
    reference TEXT,
    po_number TEXT, supplier TEXT, lot TEXT, production_date TEXT, expiry_date TEXT,
    cost_center TEXT, department TEXT, work_order TEXT, sales_order TEXT, customer TEXT
);
CREATE INDEX IF NOT EXISTS ix_movements_item_wh_date ON movements(item_code, warehouse, date);
CREATE TABLE IF NOT EXISTS on_hand (
    item_code TEXT NOT NULL, warehouse TEXT NOT NULL, quantity REAL NOT NULL,
    snapshot_date TEXT,
    PRIMARY KEY (item_code, warehouse)
);
CREATE TABLE IF NOT EXISTS wms_stock (
    item_code TEXT NOT NULL, warehouse TEXT NOT NULL, quantity REAL NOT NULL,
    location TEXT, lot TEXT, uom TEXT, snapshot_date TEXT, expiry_date TEXT
);
CREATE TABLE IF NOT EXISTS open_orders (
    item_code TEXT NOT NULL, warehouse TEXT NOT NULL, quantity REAL NOT NULL,
    due_date TEXT, reference TEXT, supplier TEXT, order_date TEXT
);
CREATE TABLE IF NOT EXISTS purchase_orders (
    po_number TEXT NOT NULL, item_code TEXT NOT NULL, order_date TEXT NOT NULL,
    supplier TEXT, warehouse TEXT, quantity REAL, due_date TEXT, receipt_date TEXT, received_qty REAL
);
CREATE INDEX IF NOT EXISTS ix_po_lines ON purchase_orders(po_number, item_code);
"""

NUMERIC = {"quantity", "unit_cost", "lead_time_days", "moq", "order_multiple", "service_level", "received_qty"}


class AlreadyImported(Exception):
    pass


class Store:
    """SQLite workspace. Safe to use from the app's background worker thread:
    one connection, guarded by a lock, so only one operation runs at a time."""

    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        self.lock = threading.RLock()
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        if self.path != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")  # crash-safe, readers don't block
            self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self._upgrade()

    def _upgrade(self) -> None:
        """Add columns that newer versions store to a database made by an older one."""
        for table, spec in TABLES.items():
            wanted = STORED_MOVEMENT_COLUMNS if table == "movements" else spec.columns
            have = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for col in wanted:
                if col not in have:
                    kind = "REAL" if col in NUMERIC else "TEXT"
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
        self.conn.commit()

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    def backup(self, folder: str | Path, keep: int = 10) -> Path | None:
        """Copy the workspace to folder/workspace-YYYYmmdd-HHMMSS.db; keep the newest `keep`."""
        if self.path == ":memory:":
            return None
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"workspace-{datetime.now():%Y%m%d-%H%M%S}.db"
        with self.lock, sqlite3.connect(target) as dst:
            self.conn.backup(dst)
        old = sorted(folder.glob("workspace-*.db"))[:-keep]
        for f in old:
            try:
                f.unlink()
            except OSError:
                pass
        return target

    def save(self, result: ImportResult) -> int:
        """Persist an import in one transaction. Returns the batch id."""
        with self.lock:
            try:
                return self._save(result)
            except Exception:
                self.conn.rollback()
                raise

    def _save(self, result: ImportResult) -> int:
        cur = self.conn.cursor()
        exists = cur.execute(
            "SELECT id FROM import_batches WHERE table_name=? AND file_hash=?",
            (result.table, result.file_hash),
        ).fetchone()
        if exists and result.table == "movements":
            raise AlreadyImported(f"{Path(result.source).name} was already imported.")

        cur.execute(
            "INSERT OR REPLACE INTO import_batches "
            "(table_name, source_file, file_hash, rows_read, rows_imported, imported_at) "
            "VALUES (?,?,?,?,?,?)",
            (
                result.table,
                result.source,
                result.file_hash,
                result.rows_read,
                result.rows_imported,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        batch_id = cur.lastrowid
        df = result.data.copy()
        for col in DATE_COLUMNS:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col]).dt.strftime("%Y-%m-%d")

        if result.table == "movements":
            df = df[[c for c in STORED_MOVEMENT_COLUMNS if c in df.columns]].copy()
            df["batch_id"] = batch_id
            df.to_sql("movements", self.conn, if_exists="append", index=False)
        elif result.table == "items":
            cols = [c for c in TABLES["items"].columns if c in df.columns]
            placeholders = ",".join("?" * len(cols))
            updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != "item_code")
            sql = (
                f"INSERT INTO items ({','.join(cols)}) VALUES ({placeholders}) "
                f"ON CONFLICT(item_code) DO UPDATE SET {updates}"
                if updates
                else f"INSERT OR IGNORE INTO items ({','.join(cols)}) VALUES ({placeholders})"
            )
            cur.executemany(sql, df[cols].astype(object).where(df[cols].notna(), None).values.tolist())
        elif result.table == "purchase_orders":
            cols = [c for c in TABLES["purchase_orders"].columns if c in df.columns]
            keys = df[["po_number", "item_code"]].drop_duplicates().values.tolist()
            cur.executemany("DELETE FROM purchase_orders WHERE po_number=? AND item_code=?", keys)
            df[cols].to_sql("purchase_orders", self.conn, if_exists="append", index=False)
        else:  # on_hand / open_orders / wms_stock are snapshots
            cur.execute(f"DELETE FROM {result.table}")
            if result.table == "on_hand":
                df = df.groupby(["item_code", "warehouse"], as_index=False).agg(
                    {c: ("sum" if c == "quantity" else "max") for c in df.columns
                     if c not in ("item_code", "warehouse")}
                )
            df.to_sql(result.table, self.conn, if_exists="append", index=False)
        self.conn.commit()
        return batch_id

    def load(self, table: str) -> pd.DataFrame:
        if table not in TABLES:
            raise ValueError(table)
        with self.lock:
            return self._load(table)

    def _load(self, table: str) -> pd.DataFrame:
        cols = ",".join(STORED_MOVEMENT_COLUMNS if table == "movements" else TABLES[table].columns)
        df = pd.read_sql_query(f"SELECT {cols} FROM {table}", self.conn)
        for col in DATE_COLUMNS:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col])
        return df

    def batches(self) -> pd.DataFrame:
        with self.lock:
            return pd.read_sql_query(
                "SELECT id, table_name, source_file, rows_read, rows_imported, imported_at "
                "FROM import_batches ORDER BY id DESC",
                self.conn,
            )

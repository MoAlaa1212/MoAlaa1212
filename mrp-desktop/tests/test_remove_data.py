import sqlite3

import pandas as pd

from mrp_app.importing.importer import import_file
from mrp_app.storage.db import Store

T = ("items", "movements", "on_hand", "open_orders", "wms_stock", "purchase_orders")


def _store(profile, sample_dir):
    s = Store()
    for t in T:
        s.save(import_file(sample_dir / f"{t}.csv", t, profile))
    return s


def test_history_shows_rows_in_use_and_replaced_snapshots(profile, sample_dir):
    s = _store(profile, sample_dir)
    again = import_file(sample_dir / "on_hand.csv", "on_hand", profile)
    again.file_hash = "newer"
    s.save(again)
    b = s.batches()
    oh = b[b["table_name"] == "on_hand"].sort_values("id")
    assert list(oh["status"]) == ["replaced / empty", "in use"]
    assert b.set_index("table_name").loc["movements", "rows_in_use"] == len(s.load("movements"))


def test_delete_import_removes_its_rows_and_allows_reimport(profile, sample_dir):
    s = _store(profile, sample_dir)
    mid = int(s.batches().set_index("table_name").loc["movements", "id"])
    n = len(s.load("movements"))
    assert s.delete_batches([mid]) == n
    assert s.load("movements").empty and "movements" not in set(s.batches()["table_name"])
    s.save(import_file(sample_dir / "movements.csv", "movements", profile))  # no "already imported"
    assert len(s.load("movements")) == n


def test_clear_table_trim_and_clear_all(profile, sample_dir):
    s = _store(profile, sample_dir)
    assert s.clear_table("wms_stock") > 0 and s.counts()["wms_stock"] == 0
    assert "wms_stock" not in set(s.batches()["table_name"])
    before = len(s.load("movements"))
    removed = s.delete_movements_before("2026-09-01")
    m = s.load("movements")
    assert removed > 0 and len(m) == before - removed and m["date"].min() >= pd.Timestamp("2026-09-01")
    assert s.clear_all() > 0 and sum(s.counts().values()) == 0 and s.batches().empty


def test_rows_from_old_version_go_with_newest_import(tmp_path, profile, sample_dir):
    path = tmp_path / "old.db"
    s = Store(path)
    s.save(import_file(sample_dir / "on_hand.csv", "on_hand", profile))
    s.close()
    with sqlite3.connect(path) as c:  # as if saved by 0.5.0: no import id on the rows
        c.execute("UPDATE on_hand SET batch_id = NULL")
    s = Store(path)
    b = s.batches()
    assert b["rows_in_use"].iloc[0] == len(s.load("on_hand"))
    assert s.delete_batches([int(b["id"].iloc[0])]) > 0 and s.load("on_hand").empty
    s.close()

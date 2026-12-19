import sqlite3

import pandas as pd
import pytest

from mrp_app.analysis.engine import Analysis
from mrp_app.analysis.lead_time import LeadTimeParams, lead_time_stats, planning_lead_times, po_lines
from mrp_app.importing.importer import import_file
from mrp_app.storage.db import Store

T = pd.Timestamp


def _po(rows):
    return pd.DataFrame(rows, columns=["po_number", "item_code", "supplier", "order_date", "due_date", "quantity"])


def _receipts(rows):
    return pd.DataFrame(
        [{"date": T(d), "item_code": i, "warehouse": "CAI", "quantity": q, "movement_type": "receipt",
          "po_number": po} for po, i, d, q in rows]
    )


def test_receipts_from_movement_log_give_lead_time_and_delay():
    po = _po([
        ["PO-1", "A", "Acme", T("2026-01-01"), T("2026-01-11"), 100],
        ["po-2 ", "A", "Acme", T("2026-02-01"), T("2026-02-11"), 100],  # matched despite case/space
        ["PO-3", "A", "Acme", T("2026-03-01"), T("2026-03-11"), 100],  # nothing received, past due
    ])
    mv = _receipts([("PO-1", "A", "2026-01-09", 100), ("PO-2", "A", "2026-02-15", 60), ("PO-2", "A", "2026-02-20", 40)])
    lines = po_lines(po, mv, as_of=T("2026-04-01")).set_index("po_number")
    assert lines.loc["PO-1", "lead_days"] == 8 and lines.loc["PO-1", "on_time"]
    assert lines.loc["po-2 ", "lead_days"] == 14 and lines.loc["po-2 ", "delay_days"] == 4
    assert not lines.loc["po-2 ", "on_time"]
    assert lines.loc["po-2 ", "status"] == "RECEIVED" and lines.loc["po-2 ", "received_qty"] == 100
    assert lines.loc["PO-3", "status"] == "LATE"

    st = lead_time_stats(po_lines(po, mv, as_of=T("2026-04-01")), ["supplier"]).iloc[0]
    assert st["po_lines"] == 3 and st["received_lines"] == 2
    assert st["avg_lead_days"] == 11 and st["on_time_pct"] == 0.5


def test_receipt_date_in_po_export_wins_and_grace_days():
    po = _po([["PO-1", "A", "Acme", T("2026-01-01"), T("2026-01-10"), 10]])
    po["receipt_date"] = T("2026-01-12")
    lines = po_lines(po, None, params=LeadTimeParams(grace_days=2))
    assert lines["lead_days"].iloc[0] == 11 and bool(lines["on_time"].iloc[0])


def test_measured_lead_time_replaces_master_after_enough_receipts():
    stats = pd.DataFrame({"item_code": ["A", "B"], "avg_lead_days": [40.0, 9.0], "std_lead_days": [5.0, 1.0],
                          "received_lines": [3, 1]})
    items = pd.DataFrame({"item_code": ["A", "B", "C"], "lead_time_days": [21.0, 10.0, None]})
    plan = planning_lead_times(stats, items, 30, LeadTimeParams(min_samples=3)).set_index("item_code")
    assert plan.loc["A", "lead_time_days"] == 40 and plan.loc["A", "lead_time_source"] == "measured"
    assert plan.loc["B", "lead_time_days"] == 10 and plan.loc["B", "lead_time_source"] == "item master"
    assert plan.loc["C", "lead_time_days"] == 30 and plan.loc["C", "lead_time_source"] == "default"
    off = planning_lead_times(stats, items, 30, LeadTimeParams(use_measured=False)).set_index("item_code")
    assert off.loc["A", "lead_time_days"] == 21


def test_sample_data_plans_on_measured_lead_time(profile, sample_dir):
    t = {name: import_file(sample_dir / f"{name}.csv", name, profile).data
         for name in ("items", "movements", "on_hand", "open_orders", "wms_stock", "purchase_orders")}
    assert t["movements"]["po_number"].notna().sum() > 0
    a = Analysis(t["movements"], t["on_hand"], t["items"], t["open_orders"], t["wms_stock"],
                 purchase_orders=t["purchase_orders"])
    p = a.item_profile.set_index("item_code")
    assert p.loc["SP-3001", "lead_time_source"] == "measured"
    assert p.loc["SP-3001", "lead_time_days"] > 30  # Euro Parts delivers late
    assert p.loc["SP-3001", "main_supplier"] == "Euro Parts GmbH"
    sup = a.lead_suppliers.set_index("supplier")
    assert sup.loc["Euro Parts GmbH", "on_time_pct"] < sup.loc["Nile Pack", "on_time_pct"]
    assert (a.po_lines["status"] == "LATE").any()

    # Lead time spread raises safety stock compared with planning on the item master.
    off = Analysis(t["movements"], t["on_hand"], t["items"], t["open_orders"], t["wms_stock"],
                   purchase_orders=t["purchase_orders"])
    off.settings.lead_time.use_measured = False
    off._run()
    ss_on = a.rec_company.set_index("item_code").loc["SP-3001", "safety_stock"]
    ss_off = off.rec_company.set_index("item_code").loc["SP-3001", "safety_stock"]
    assert ss_on > ss_off


def test_purchase_orders_import_and_store(profile, sample_dir):
    r = import_file(sample_dir / "purchase_orders.csv", "purchase_orders", profile)
    assert {"po_number", "supplier", "order_date", "item_code", "quantity", "received_qty", "due_date"} <= set(r.data)
    store = Store()
    store.save(r)
    again = import_file(sample_dir / "purchase_orders.csv", "purchase_orders", profile)
    again.file_hash = "different"
    store.save(again)  # same PO lines again: replaced, not doubled
    assert len(store.load("purchase_orders")) == len(r.data)
    assert pd.api.types.is_datetime64_any_dtype(store.load("purchase_orders")["order_date"])


def test_old_database_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE movements (id INTEGER PRIMARY KEY, batch_id INTEGER, date TEXT, item_code TEXT, "
                  "warehouse TEXT, quantity REAL, movement_type TEXT, reference TEXT)")
        c.execute("INSERT INTO movements (date,item_code,warehouse,quantity,movement_type) "
                  "VALUES ('2026-01-01','A','CAI',5,'issue')")
    store = Store(path)
    m = store.load("movements")
    assert len(m) == 1 and "po_number" in m.columns and "expiry_date" in m.columns
    store.close()


@pytest.mark.parametrize("headers", [
    ["Order Reference", "Vendor", "Order Date", "Product", "Quantity", "Received Qty", "Expected Arrival"],
    ["PO No", "Supplier", "PO Date", "Item Code", "Qty", "Receipt Date"],
])
def test_po_export_columns_are_guessed(headers):
    from mrp_app.importing.autodetect import guess_mapping

    g = guess_mapping(headers, "purchase_orders")
    assert {"po_number", "item_code", "order_date", "supplier"} <= set(g)

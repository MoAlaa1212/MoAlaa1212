import pandas as pd

from mrp_app.analysis.engine import Analysis
from mrp_app.analysis.expiry import ExpiryParams, batch_stock, expiry_analysis, fefo_violations
from mrp_app.importing.importer import import_file

T = pd.Timestamp


def _wms(rows):
    return pd.DataFrame(rows, columns=["item_code", "warehouse", "lot", "quantity", "expiry_date"])


def test_status_and_fefo_value_at_risk():
    b = batch_stock(None, _wms([
        ["A", "CAI", "L1", 10, T("2026-01-05")],   # expired
        ["A", "CAI", "L2", 50, T("2026-01-20")],   # 10 days left at 2/day: 20 usable, 30 at risk
        ["A", "CAI", "L3", 50, T("2026-06-01")],   # plenty of time
        ["B", "CAI", "X", 5, pd.NaT],
    ]))
    demand = pd.DataFrame({"item_code": ["A"], "warehouse": ["CAI"], "planning_daily": [2.0]})
    items = pd.DataFrame({"item_code": ["A"], "unit_cost": [3.0]})
    r = expiry_analysis(b, demand, items, T("2026-01-10"), ExpiryParams(critical_days=30, warning_days=90))
    r = r.set_index("lot")
    assert r.loc["L1", "expiry_status"] == "EXPIRED" and r.loc["L1", "at_risk_qty"] == 10
    assert r.loc["L2", "expiry_status"] == "CRITICAL"
    assert r.loc["L2", "usable_qty"] == 20 and r.loc["L2", "at_risk_qty"] == 30 and r.loc["L2", "at_risk_value"] == 90
    assert r.loc["L3", "expiry_status"] == "OK" and r.loc["L3", "at_risk_qty"] == 0
    assert r.loc["X", "expiry_status"] == "NO EXPIRY" and r.loc["X", "at_risk_qty"] == 0


def test_batch_stock_from_movement_log_and_fefo_violation():
    mv = pd.DataFrame([
        [T("2026-01-01"), "A", "CAI", 10, "receipt", "OLD", T("2026-03-01")],
        [T("2026-01-02"), "A", "CAI", 10, "receipt", "NEW", T("2026-09-01")],
        [T("2026-01-05"), "A", "CAI", 4, "issue", "NEW", pd.NaT],    # OLD still in stock: not FEFO
        [T("2026-01-06"), "A", "CAI", 10, "issue", "OLD", pd.NaT],
        [T("2026-01-07"), "A", "CAI", 2, "issue", "NEW", pd.NaT],    # OLD gone: fine
        [T("2026-03-05"), "A", "CAI", 1, "issue", "OLD", pd.NaT],    # after expiry
    ], columns=["date", "item_code", "warehouse", "quantity", "movement_type", "lot", "expiry_date"])
    b = batch_stock(mv, None).set_index("lot")
    assert b.loc["NEW", "quantity"] == 4 and b.loc["NEW", "expiry_date"] == T("2026-09-01")
    assert "OLD" not in b.index  # fully used (negative after the late issue)
    v = fefo_violations(mv, batch_stock(mv, None))
    assert sorted(v["issue"]) == ["EXPIRED LOT ISSUED", "NOT FEFO"]
    nf = v[v["issue"] == "NOT FEFO"].iloc[0]
    assert nf["lot"] == "NEW" and nf["older_lot"] == "OLD" and nf["date"] == T("2026-01-05")


def test_sample_data_expiry(profile, sample_dir):
    t = {n: import_file(sample_dir / f"{n}.csv", n, profile).data
         for n in ("items", "movements", "on_hand", "open_orders", "wms_stock", "purchase_orders")}
    assert t["wms_stock"]["expiry_date"].notna().any()
    a = Analysis(t["movements"], t["on_hand"], t["items"], t["open_orders"], t["wms_stock"],
                 purchase_orders=t["purchase_orders"])
    b = a.batches.set_index(["item_code", "warehouse", "lot"])
    assert b.loc[("SP-3003", "CAI", "S2501"), "expiry_status"] == "EXPIRED"
    assert (a.fefo["older_lot"] == "L2605").all() and len(a.fefo) > 0
    assert a.kpis()["at_risk_value"] > 0
    assert a.item_profile.set_index("item_code").loc["SP-3003", "expired_qty"] == 24


def test_adjustment_keeps_its_sign(tmp_path, profile):
    f = tmp_path / "m.csv"
    f.write_text("Posting Date,Item No,Location,Quantity,Entry Type\n"
                 "01/06/2026,A,CAI,-3,Negative Adjmt.\n01/06/2026,A,CAI,5,Sale\n", encoding="utf-8")
    r = import_file(f, "movements", profile)
    assert list(r.data["quantity"]) == [-3, 5]

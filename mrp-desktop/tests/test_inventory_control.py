import pandas as pd

from mrp_app.analysis.classification import ClassParams, movement_class, xyz_class
from mrp_app.analysis.engine import Analysis
from mrp_app.analysis.reconcile import ReconcileParams, reconcile
from mrp_app.importing.importer import import_file


def test_movement_classes():
    on_hand = pd.Series([100, 100, 100, 100, 0])
    turnover = pd.Series([10.0, 2.0, 0.5, 0.0, 0.0])
    idle = pd.Series([1, 5, 120, None, None])
    got = movement_class(on_hand, turnover, idle, ClassParams()).tolist()
    assert got == ["FAST", "SLOW", "NON-MOVING", "DEAD", "NO STOCK"]


def test_xyz():
    avg = pd.Series([10.0, 10.0, 10.0, 0.0])
    std = pd.Series([1.0, 20.0, 40.0, 0.0])
    assert xyz_class(avg, std, ClassParams()).tolist() == ["X", "Y", "Z", ""]


def _df(rows, cols):
    return pd.DataFrame(rows, columns=cols)


def test_reconcile_gap_types():
    erp = _df([("A", "W1", 10), ("B", "W1", 5), ("C", "W1", 7), ("D", "W1", 3)], ["item_code", "warehouse", "quantity"])
    wms = _df(
        [("A", "W1", "B1", 6, "PCS"), ("A", "W1", "B2", 4, "PCS"),  # match across 2 bins
         ("B", "W1", "B3", 4, "PCS"),                               # qty diff
         ("D", "W1", "B4", 3, "BOX"),                               # uom mismatch
         ("E", "W1", "B5", 2, "PCS"),                               # not in master / missing in ERP
         ("A", "W2", "B6", 1, "PCS")],                              # missing in ERP
        ["item_code", "warehouse", "location", "quantity", "uom"],
    )
    items = _df([(c, "PCS", 2.0) for c in "ABCD"], ["item_code", "uom", "unit_cost"])
    r = reconcile(erp, wms, items).set_index(["item_code", "warehouse"])
    assert r.loc[("A", "W1"), "gap_type"] == "MATCH"
    assert r.loc[("A", "W1"), "wms_locations"] == 2
    assert r.loc[("B", "W1"), "gap_type"] == "QTY_DIFF"
    assert r.loc[("B", "W1"), "difference_value"] == -2.0
    assert r.loc[("C", "W1"), "gap_type"] == "MISSING_IN_WMS"
    assert r.loc[("D", "W1"), "gap_type"] == "UOM_MISMATCH"
    assert r.loc[("E", "W1"), "gap_type"] == "NOT_IN_MASTER"
    assert "MISSING_IN_ERP" in r.loc[("E", "W1"), "issues"]
    assert r.loc[("A", "W2"), "gap_type"] == "MISSING_IN_ERP"


def test_reconcile_tolerance():
    erp = _df([("A", "W1", 1000)], ["item_code", "warehouse", "quantity"])
    wms = _df([("A", "W1", 995)], ["item_code", "warehouse", "quantity"])
    assert reconcile(erp, wms).iloc[0]["gap_type"] == "QTY_DIFF"
    assert reconcile(erp, wms, params=ReconcileParams(pct_tolerance=0.01)).iloc[0]["gap_type"] == "MATCH"


def test_engine_links_sample_data(profile, sample_dir):
    t = {n: import_file(sample_dir / f"{n}.csv", n, profile).data
         for n in ("movements", "on_hand", "items", "open_orders", "wms_stock")}
    a = Analysis(t["movements"], t["on_hand"], t["items"], t["open_orders"], t["wms_stock"])
    p = a.item_profile.set_index("item_code")
    assert p.loc["SP-3002", "movement_class"] == "DEAD"
    assert p.loc["SP-3003", "movement_class"] == "NON-MOVING"
    assert p.loc["RM-1001", "lead_time_days"] == 21
    assert p.loc["RM-1001", "wms_gap_lines"] == 1  # ALX 40 vs 38, after alias WH-ALEX -> ALX
    assert "RM-9999" in p.index  # WMS-only item still visible
    k = a.kpis()
    assert k["wms_gap_lines"] == 6 and k["reorder_lines"] > 0
    d = a.item_detail("RM-1001")
    assert len(d["warehouses"]) == 2 and len(d["monthly"]) == 6

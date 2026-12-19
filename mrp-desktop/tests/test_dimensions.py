import pandas as pd

from mrp_app.analysis.consumption import NOT_SET, available_dimensions, consumption_by
from mrp_app.analysis.engine import Analysis
from mrp_app.importing.importer import import_file

T = pd.Timestamp


def test_consumption_by_cost_center_with_value_and_returns():
    mv = pd.DataFrame([
        [T("2026-01-03"), "A", "CAI", 10, "issue", "CC1", "WO-1"],
        [T("2026-01-04"), "B", "CAI", 5, "issue", "CC1", "WO-2"],
        [T("2026-02-01"), "A", "CAI", 2, "return", "CC1", "WO-1"],
        [T("2026-02-02"), "A", "CAI", 4, "issue", "CC2", None],
        [T("2026-02-03"), "A", "CAI", 7, "issue", None, None],
        [T("2026-02-04"), "A", "CAI", 50, "receipt", "CC1", None],      # not demand
        [T("2026-02-04"), "A", "ALX", 50, "transfer_out", "CC1", None],  # internal: not demand
    ], columns=["date", "item_code", "warehouse", "quantity", "movement_type", "cost_center", "work_order"])
    assert available_dimensions(mv) == ["cost_center", "work_order"]
    cost = pd.Series({"A": 2.0, "B": 10.0})
    r = consumption_by(mv, "cost_center", cost)
    s = r["summary"].set_index("group")
    assert s.loc["CC1", "total_qty"] == 13 and s.loc["CC1", "value"] == 66  # (10-2)*2 + 5*10
    assert s.loc["CC1", "top_item"] == "B"
    assert s.loc[NOT_SET, "total_qty"] == 7
    assert abs(s["share"].sum() - 1) < 1e-9
    assert list(r["summary"]["group"])[0] == "CC1"  # largest value first
    m = r["monthly"].set_index("group")
    assert m.loc["CC1", "2026-02"] == -4  # the return
    wo = consumption_by(mv, "work_order", cost)["items"]
    assert wo[(wo["group"] == "WO-1")]["total_qty"].iloc[0] == 8


def test_sample_data_has_every_dimension(profile, sample_dir):
    t = {n: import_file(sample_dir / f"{n}.csv", n, profile).data
         for n in ("items", "movements", "on_hand")}
    a = Analysis(t["movements"], t["on_hand"], t["items"])
    assert a.dimensions == ["cost_center", "department", "work_order", "sales_order", "customer"]
    s = a.consumption_by("cost_center")["summary"]
    assert s["group"].iloc[0] == "CC-100 Production"
    cust = a.consumption_by("customer")["summary"]
    assert set(cust["group"]) >= {"Cairo Foods", "Delta Retail"}

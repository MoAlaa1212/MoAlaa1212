import sqlite3

import pandas as pd

from mrp_app.analysis.engine import Analysis
from mrp_app.domain.codes import clean_codes
from mrp_app.importing.importer import import_file
from mrp_app.storage.db import Store


def test_codes_are_written_the_same_way_everywhere():
    raw = pd.Series([" 01-02-0101 ", "[01-02-0101] Bolt M8", "1234.0", "٠١-٠٢", "ab-12", "a\u00a0 b", "", None])
    assert list(clean_codes(raw)) == ["01-02-0101", "01-02-0101", "1234", "01-02", "AB-12", "A B", None, None]


def _moves(rows):
    return pd.DataFrame(rows, columns=["date", "item_code", "warehouse", "quantity", "movement_type"]).assign(
        date=lambda d: pd.to_datetime(d["date"]))


def test_one_issue_a_year_with_no_stock_is_not_fast():
    m = _moves([
        ("2026-01-25", "RARE", "WH", 30, "issue"),
        *[(f"2026-{mo:02d}-10", "REG", "WH", 10, "issue") for mo in range(1, 13)],
        ("2026-12-10", "NEW", "WH", 5, "issue"),
    ])
    oh = pd.DataFrame({"item_code": ["REG"], "warehouse": ["WH"], "quantity": [5.0]})
    p = Analysis(m, oh).item_profile.set_index("item_code")
    assert p.loc["RARE", "movement_class"] == "DEAD"  # 319 days without demand
    assert p.loc["NEW", "movement_class"] == "SLOW"   # used once, recently
    assert p.loc["REG", "movement_class"] == "FAST"
    assert p.loc["REG", "months_active_12m"] == 12
    assert p.loc["RARE", "last_movement_type"] == "issue" and p.loc["RARE", "last_movement_qty"] == 30


def test_item_missing_from_master_takes_name_and_brand_from_stock_file():
    m = _moves([("2026-06-01", "01-02-0101", "WH", 3, "issue")])
    oh = pd.DataFrame({"item_code": ["01-02-0101", "01-02-0101"], "warehouse": ["WH", "WH"],
                       "quantity": [4.0, 6.0], "brand": ["ACME", "BOSCH"], "description": ["Bolt M8", "Bolt M8"]})
    items = pd.DataFrame({"item_code": ["01-02-0110"], "description": ["Nut"]})
    a = Analysis(m, oh, items)
    p = a.item_profile.set_index("item_code").loc["01-02-0101"]
    assert not p["in_master"] and p["description"] == "Bolt M8" and p["on_hand"] == 10
    d = a.item_detail("01-02-0101")
    assert d["closest_master"] == "01-02-0110"
    b = d["brands"].set_index("brand")
    assert b.loc["BOSCH", "quantity"] == 6 and abs(b.loc["ACME", "share"] - 0.4) < 1e-9


def test_consumption_by_year_and_month_and_planning_on_last_12_months():
    rows = [(f"{y}-{mo:02d}-15", "X", "WH", q, "issue")
            for y, q in ((2024, 100), (2025, 10), (2026, 20)) for mo in range(1, 13)]
    a = Analysis(_moves(rows), pd.DataFrame({"item_code": ["X"], "warehouse": ["WH"], "quantity": [50.0]}))
    d = a.item_detail("X")
    by_year = d["by_year"].set_index("year")
    assert by_year.loc[2026, "consumption"] == 240 and by_year.loc[2026, "months_active"] == 12
    assert abs(by_year.loc[2026, "change_pct"] - 1.0) < 1e-9  # 240 vs 120
    my = d["month_year"]
    assert list(my.columns) == ["month", "2026", "2025", "2024"] and my.iloc[-1]["2024"] == 1200
    p = a.item_profile.set_index("item_code").loc["X"]
    assert p["consumption_12m"] == 240
    # 2024's big year doesn't inflate the planning rate: about 240 a year, not 1,560 / 3
    assert abs(p["avg_daily"] * 365 - 240) < 15


def test_stock_keeps_one_row_per_brand_and_old_databases_upgrade(tmp_path, profile):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:  # stock table as 0.5 made it
        c.execute("CREATE TABLE on_hand (item_code VARCHAR(100), warehouse VARCHAR(100), quantity FLOAT NOT NULL,"
                  " snapshot_date VARCHAR(10), batch_id INTEGER, PRIMARY KEY (item_code, warehouse))")
        c.execute("INSERT INTO on_hand VALUES ('A', 'WH', 5, NULL, NULL)")
    s = Store(path)
    assert s.load("on_hand")["quantity"].sum() == 5
    csv = tmp_path / "stock.csv"
    csv.write_text("Location,Product Code,Product/Name,Brand,Unit,Inventoried Quantity\n"
                   "WH/Stock,A,Bolt,ACME,PCS,4\nWH/Stock,A,Bolt,BOSCH,PCS,6\nWH/Stock,A,Bolt,BOSCH,PCS,1\n",
                   encoding="utf-8")
    s.save(import_file(csv, "on_hand", profile))
    oh = s.load("on_hand").set_index("brand")
    assert oh.loc["BOSCH", "quantity"] == 7 and oh.loc["ACME", "quantity"] == 4
    assert oh.loc["ACME", "description"] == "Bolt"

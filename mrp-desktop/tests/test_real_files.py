"""Layouts seen in real ERP/WMS exports."""

import pandas as pd
import pytest

from mrp_app.importing.importer import MappingNeeded, import_file, preview_file
from mrp_app.importing.mapping import MappingProfile, TableMapping

ODOO_STOCK = (
    "Location\tProduct Code\tProduct/Name\tBrand\tUnit\tInventoried Quantity\n"
    "WH/Stock\tA100\tBolt M8\tACME\tUnits\t1,250\n"
    "WH/Stock/Shelf 2\tA100\tBolt M8\tACME\tUnits\t50\n"
    "ALX/Stock\tB200\tNut M8\tACME\tUnits\t300.5\n"
)


@pytest.fixture
def empty_profile():
    return MappingProfile("empty", thousands=",")


@pytest.mark.parametrize("table", ["on_hand", "wms_stock"])
def test_odoo_stock_export_tab_separated(tmp_path, empty_profile, table):
    f = tmp_path / "stock.txt"
    f.write_text(ODOO_STOCK, encoding="utf-8")
    r = import_file(f, table, empty_profile)
    assert r.errors == []
    assert list(r.data["item_code"]) == ["A100", "A100", "B200"]
    assert list(r.data["warehouse"]) == ["WH", "WH", "ALX"]
    assert list(r.data["quantity"]) == [1250, 50, 300.5]
    if table == "wms_stock":
        assert r.data["location"].iloc[1] == "WH/Stock/Shelf 2"


def test_title_rows_above_header_in_excel(tmp_path, empty_profile):
    f = tmp_path / "report.xlsx"
    body = pd.DataFrame({"Product Code": ["A1", "B2"], "Location": ["WH/Stock", "WH/Stock"], "Inventoried Quantity": [5, 7]})
    with pd.ExcelWriter(f) as xw:
        pd.DataFrame([["Stock report"], ["Printed 18/12/2026"]]).to_excel(xw, index=False, header=False)
        body.to_excel(xw, index=False, startrow=3)
    r = import_file(f, "on_hand", empty_profile)
    assert r.rows_imported == 2 and list(r.data["quantity"]) == [5, 7]


def test_excel_date_cells_keep_month_and_day(tmp_path, empty_profile):
    f = tmp_path / "moves.xlsx"
    pd.DataFrame({
        "Date": pd.to_datetime(["2026-06-01", "2026-11-30"]),
        "Item": ["A", "A"], "Warehouse": ["W", "W"], "Qty": [1, 2], "Type": ["Sale", "Sale"],
    }).to_excel(f, index=False)
    r = import_file(f, "movements", empty_profile)
    assert [d.strftime("%Y-%m-%d") for d in r.data["date"]] == ["2026-06-01", "2026-11-30"]


def test_excel_serial_and_dayfirst_text_dates(tmp_path, empty_profile):
    f = tmp_path / "m.csv"
    f.write_text("Date,Item,Warehouse,Qty,Type\n46174,A,W,1,Sale\n05/11/2026,A,W,1,Sale\n", encoding="utf-8")
    r = import_file(f, "movements", empty_profile)
    assert [d.strftime("%Y-%m-%d") for d in r.data["date"]] == ["2026-06-01", "2026-11-05"]


def test_odoo_moves_from_to_locations(tmp_path, empty_profile):
    f = tmp_path / "moves.csv"
    f.write_text(
        "Date,Reference,Product Code,From,To,Quantity Done\n"
        "2026-11-01,WH/OUT/0001,A,WH/Stock,Partner Locations/Customers,5\n"
        "2026-11-02,WH/IN/0001,A,Partner Locations/Vendors,WH/Stock,100\n"
        "2026-11-03,WH/INT/0001,A,WH/Stock,ALX/Stock,10\n"
        "2026-11-04,WH/MO/0001,A,WH/Stock,Virtual Locations/Production,3\n"
        "2026-11-05,WH/INT/0002,A,WH/Stock,WH/Stock/Shelf 1,4\n"
    )
    r = import_file(f, "movements", empty_profile)
    got = list(zip(r.data["warehouse"], r.data["movement_type"], r.data["quantity"]))
    assert got == [
        ("WH", "issue", 5), ("WH", "receipt", 100), ("WH", "transfer_out", 10),
        ("ALX", "transfer_in", 10), ("WH", "issue", 3),
    ]
    assert "1 rows skipped" in r.errors[0]


def test_unknown_layout_asks_for_mapping_then_imports(tmp_path, empty_profile):
    f = tmp_path / "odd.csv"
    f.write_text("Col A,Col B,Col C\nX1,S1,4\n", encoding="utf-8")
    with pytest.raises(MappingNeeded) as exc:
        import_file(f, "on_hand", empty_profile)
    assert set(exc.value.preview.missing_required) == {"item_code", "warehouse", "quantity"}
    m = TableMapping(columns={"item_code": "Col A", "warehouse": "Col B", "quantity": "Col C"})
    r = import_file(f, "on_hand", empty_profile, mapping=m)
    assert r.rows_imported == 1


def test_preview_guesses_movement_codes(tmp_path, empty_profile):
    f = tmp_path / "m.csv"
    f.write_text("Date,Item,Warehouse,Qty,Type\n01/11/2026,A,W,1,صرف\n01/11/2026,A,W,1,Purchase\n01/11/2026,A,W,1,ZZ\n", encoding="utf-8")
    p = preview_file(f, "movements", empty_profile)
    assert p.movement_codes == {"صرف": "issue", "Purchase": "receipt", "ZZ": None}


def test_odoo_item_master_with_cost_and_repeated_rows(tmp_path, empty_profile):
    from mrp_app.storage.db import Store

    f = tmp_path / "items.txt"
    f.write_text(
        "Product Code\tProduct\tLocation\tBrand\tInventoried Quantity\tUnit of Measure\tProduct/Cost\tValue\tCategory\n"
        "A100\tBolt M8\tWH/Stock\tACME\t10\tUnits\tEGP 1,250.50\t12505\tHardware\n"
        "A100\tBolt M8\tALX/Stock\tACME\t5\tUnits\tEGP 1,250.50\t6252.5\tHardware\n"
        "B200\tNut M8\tWH/Stock\tACME\t3\tUnits\t(2.5)\t-7.5\tHardware\n",
        encoding="utf-8",
    )
    r = import_file(f, "items", empty_profile)
    assert r.columns_used["item_code"] == "Product Code"
    assert r.columns_used["description"] == "Product"
    store = Store()
    store.save(r)
    items = store.load("items").set_index("item_code")
    assert len(items) == 2
    assert items.loc["A100", "unit_cost"] == 1250.5
    assert items.loc["A100", "category"] == "Hardware"
    assert items.loc["B200", "unit_cost"] == -2.5


BILINGUAL_HEADERS = [
    "WH\nالمخزن", "Location\nموقع التخزين", "Date\nالتاريخ", "Doc. No.\nرقم الاذن", "ERP MVT No.\nرقم اذن السيستيم",
    "Mvt type\nنوع الحركة", "Code\nكود الصنف", "Item Description Name\nأسم الصنف", "Brand\nالبراند", "UOM\nالوحدة",
    "Add\nالمضاف", "Issue\nالمنصرف", "Balance Qty.\nالرصيد المتبقي", "Request Dep.\nالقسم الطالب",
    "Cost Center\nمراكز التكلفة", "WO\nامر العمل", "SO\nأمر البيع", "Customer\nالعميل", "PO.\nأمر التوريد",
    "Supplier\nالمورد", "Shipment Batch Number\nرقم الباتش للشحنة", "Production Date\nتاريخ الانتاج ",
    "Expire Date\nتاريخ انتهاء الصلاحية", "Balance", "W/H Keeper\nأمين المخزن", "Product Type", "Notes",
]


def test_bilingual_transaction_log_with_add_and_issue_columns(tmp_path, empty_profile):
    def row(wh, date, mvt, code, add, issue):
        r = {h: "" for h in BILINGUAL_HEADERS}
        r.update({"WH\nالمخزن": wh, "Location\nموقع التخزين": f"{wh}-A-01", "Date\nالتاريخ": pd.Timestamp(date),
                  "Doc. No.\nرقم الاذن": "D1", "Mvt type\nنوع الحركة": mvt, "Code\nكود الصنف": code,
                  "Add\nالمضاف": add, "Issue\nالمنصرف": issue, "Balance Qty.\nالرصيد المتبقي": 999,
                  "Production Date\nتاريخ الانتاج ": pd.Timestamp("2025-01-01"), "Balance": 999})
        return r

    f = tmp_path / "log.xlsx"
    pd.DataFrame([
        row("CAI", "2026-06-01", "استلام مورد", "A1", 100, None),
        row("CAI", "2026-06-02", "صرف انتاج", "A1", None, 30),
        row("CAI", "2026-06-03", "تحويل مخزني", "A1", None, 20),
        row("ALX", "2026-06-03", "تحويل مخزني", "A1", 20, None),
        row("CAI", "2026-06-04", "XYZ", "A1", None, 5),  # unknown code -> by sign
    ], columns=BILINGUAL_HEADERS).to_excel(f, index=False)

    p = preview_file(f, "movements", empty_profile)
    assert p.missing_required == []
    g = p.guessed
    assert (g["warehouse"], g["item_code"], g["qty_in"], g["qty_out"], g["date"]) == (
        "WH\nالمخزن", "Code\nكود الصنف", "Add\nالمضاف", "Issue\nالمنصرف", "Date\nالتاريخ")
    assert "quantity" not in g

    r = import_file(f, "movements", empty_profile)
    got = list(zip(r.data["warehouse"], r.data["movement_type"], r.data["quantity"]))
    assert got == [("CAI", "receipt", 100), ("CAI", "issue", 30), ("CAI", "transfer_out", 20),
                   ("ALX", "transfer_in", 20), ("CAI", "issue", 5)]
    assert r.data["date"].iloc[0].strftime("%Y-%m-%d") == "2026-06-01"
    assert r.data["reference"].iloc[0] == "D1"


def test_bilingual_log_detail_columns_are_detected(empty_profile):
    from mrp_app.importing.autodetect import guess_mapping

    g = guess_mapping(BILINGUAL_HEADERS, "movements")
    want = {
        "po_number": "PO.\nأمر التوريد", "supplier": "Supplier\nالمورد", "customer": "Customer\nالعميل",
        "cost_center": "Cost Center\nمراكز التكلفة", "department": "Request Dep.\nالقسم الطالب",
        "work_order": "WO\nامر العمل", "sales_order": "SO\nأمر البيع",
        "lot": "Shipment Batch Number\nرقم الباتش للشحنة", "expiry_date": "Expire Date\nتاريخ انتهاء الصلاحية",
        "production_date": "Production Date\nتاريخ الانتاج ",
    }
    for canon, header in want.items():
        assert g.get(canon) == header, canon

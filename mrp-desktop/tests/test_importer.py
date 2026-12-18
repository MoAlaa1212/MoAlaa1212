import pytest

from mrp_app.importing.importer import ImportError_, import_file
from mrp_app.importing.mapping import MappingProfile
from mrp_app.storage.db import AlreadyImported, Store


def test_sample_movements_import_cleanly(profile, sample_dir):
    r = import_file(sample_dir / "movements.csv", "movements", profile)
    assert r.errors == []
    assert r.rows_imported == r.rows_read
    assert set(r.data["movement_type"]) <= {"issue", "receipt", "transfer_out", "transfer_in"}
    assert (r.data["quantity"] > 0).all()


def test_semicolon_decimal_comma_and_arabic_encoding(tmp_path):
    f = tmp_path / "moves.csv"
    f.write_bytes(
        "التاريخ;الصنف;المخزن;الكمية;النوع\n"
        "05/11/2026;A1;القاهرة;-2,5;\n"
        "06/11/2026;A1;القاهرة;10;\n".encode("cp1256")
    )
    profile = MappingProfile.from_dict({
        "decimal": ",",
        "tables": {"movements": {
            "columns": {"date": "التاريخ", "item_code": "الصنف", "warehouse": "المخزن",
                        "quantity": "الكمية", "movement_type": "النوع"},
            "signed_quantities": True,
        }},
    })
    r = import_file(f, "movements", profile)
    assert list(r.data["movement_type"]) == ["issue", "receipt"]
    assert list(r.data["quantity"]) == [2.5, 10.0]
    assert r.data["date"].iloc[0].month == 11  # day-first parsing


def test_missing_required_column_is_reported(tmp_path, profile):
    f = tmp_path / "bad.csv"
    f.write_text("Item No,Quantity\nA,1\n", encoding="utf-8")
    with pytest.raises(ImportError_, match="warehouse"):
        import_file(f, "movements", profile)


def test_unmapped_movement_types_are_dropped_and_reported(tmp_path, profile):
    f = tmp_path / "m.csv"
    f.write_text(
        "Posting Date,Item No,Location,Quantity,Entry Type\n"
        "01/11/2026,A,CAI,5,Sale\n01/11/2026,A,CAI,5,Mystery\n"
    )
    r = import_file(f, "movements", profile)
    assert r.rows_imported == 1
    assert "Mystery" in r.errors[0]


def test_excel_import(tmp_path, profile):
    import pandas as pd

    f = tmp_path / "oh.xlsx"
    pd.DataFrame({"Item No": ["A"], "Location": ["CAI"], "Inventory": ["1,200"]}).to_excel(f, index=False)
    r = import_file(f, "on_hand", profile)
    assert r.data["quantity"].iloc[0] == 1200


def test_same_movements_file_is_not_imported_twice(profile, sample_dir):
    store = Store()
    r = import_file(sample_dir / "movements.csv", "movements", profile)
    store.save(r)
    with pytest.raises(AlreadyImported):
        store.save(r)
    assert len(store.load("movements")) == r.rows_imported


def test_on_hand_import_replaces_snapshot(profile, sample_dir):
    store = Store()
    r = import_file(sample_dir / "on_hand.csv", "on_hand", profile)
    store.save(r)
    store.save(r)
    assert len(store.load("on_hand")) == r.rows_imported

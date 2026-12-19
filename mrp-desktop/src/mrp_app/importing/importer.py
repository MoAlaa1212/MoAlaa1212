"""Read ERP exports (CSV or Excel) and turn them into canonical DataFrames.

The importer never fails a whole file because of a few bad rows: rows that cannot be
parsed are dropped and reported in ImportResult.errors so the user can fix the
export or the mapping profile.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from mrp_app.domain.codes import clean_codes
from mrp_app.domain.schema import DATE_COLUMNS as SCHEMA_DATE_COLUMNS
from mrp_app.domain.schema import TABLES, MovementType
from mrp_app.importing.autodetect import (
    FROM_LOCATION,
    TO_LOCATION,
    find_column,
    find_header_row,
    guess_mapping,
    guess_movement_type,
    location_kind,
    normalise,
    warehouse_of,
)
from mrp_app.importing.mapping import MappingProfile, TableMapping

# Encodings tried in order for CSV. cp1256 covers Arabic exports from older
# Windows-based ERPs; cp1252 covers Western European ones.
CSV_ENCODINGS = ("utf-8-sig", "cp1256", "cp1252")

NUMERIC_COLUMNS = {
    "quantity",
    "unit_cost",
    "lead_time_days",
    "moq",
    "order_multiple",
    "service_level",
    "qty_in",
    "qty_out",
    "received_qty",
}
DATE_COLUMNS = set(SCHEMA_DATE_COLUMNS)


class ImportError_(Exception):
    """Raised when a file cannot be imported at all (missing columns, unreadable)."""


@dataclass
class ImportResult:
    table: str
    data: pd.DataFrame
    source: str
    file_hash: str
    rows_read: int
    errors: list[str] = field(default_factory=list)
    columns_used: dict[str, str] = field(default_factory=dict)

    @property
    def rows_imported(self) -> int:
        return len(self.data)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_grid(path: Path, profile: MappingProfile) -> pd.DataFrame:
    """Read the whole sheet/file as strings with no header row assumed."""
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls"):
        try:
            return pd.read_excel(path, sheet_name=profile.sheet or 0, dtype=str, header=None)
        except PermissionError as exc:
            raise ImportError_(f"{path.name} is open in another program (close it in Excel and try again).") from exc
        except ImportError as exc:  # e.g. xlrd missing for .xls
            raise ImportError_(f"Cannot read {suffix} files: {exc}. Save the file as .xlsx or .csv.") from exc
        except ValueError as exc:
            raise ImportError_(f"Cannot read {path.name}: {exc}") from exc
    if suffix in (".csv", ".txt", ".tsv"):
        last_err: Exception | None = None
        for enc in CSV_ENCODINGS:
            try:
                # sep=None sniffs comma / semicolon / tab.
                return pd.read_csv(
                    path, sep=None, engine="python", dtype=str, encoding=enc, header=None,
                    skip_blank_lines=True, on_bad_lines="skip",
                )
            except UnicodeDecodeError as exc:
                last_err = exc
            except PermissionError as exc:
                raise ImportError_(f"{path.name} is open in another program; close it and try again.") from exc
        raise ImportError_(f"Could not decode {path.name}: {last_err}")
    raise ImportError_(f"Unsupported file type: {path.suffix}. Use .csv, .xlsx or .xls.")


def read_raw(path: Path, profile: MappingProfile, table: str | None = None) -> pd.DataFrame:
    """Read a CSV or Excel file into a DataFrame of strings.

    Finds the header row even when the report starts with title lines, and gives
    blank or duplicate headers unique names.
    """
    grid = _read_grid(Path(path), profile).dropna(how="all")
    if grid.empty:
        raise ImportError_(f"{Path(path).name} is empty.")
    grid = grid.reset_index(drop=True)
    preset = profile.tables.get(table).columns if table and table in profile.tables else None
    hdr = find_header_row(grid, table, preset) if table else 0
    headers, seen = [], {}
    for i, h in enumerate(grid.iloc[hdr].tolist()):
        name = str(h).strip() if h is not None and str(h).strip() not in ("", "nan") else f"Column {i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name} ({seen[name]})"
        else:
            seen[name] = 1
        headers.append(name)
    df = grid.iloc[hdr + 1:].copy()
    df.columns = headers
    return df.dropna(how="all").reset_index(drop=True)


ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def _to_number(series: pd.Series, profile: MappingProfile) -> pd.Series:
    """Parse numbers like '1,250', 'EGP 45.50', '45.50 ج.م', '(12)', '٣٠٠'."""
    s = series.astype("string").str.strip().str.translate(ARABIC_DIGITS)
    negative = s.str.match(r"^\(.*\)$").fillna(False).astype(bool) | s.str.endswith("-").fillna(False).astype(bool)
    if profile.thousands:
        s = s.str.replace(profile.thousands, "", regex=False)
    if profile.decimal != ".":
        s = s.str.replace(profile.decimal, ".", regex=False)
    s = s.str.replace(r"[^0-9.\-eE+]", "", regex=True).str.replace(r"^[eE+]+|[eE+]+$", "", regex=True)
    num = pd.to_numeric(s.replace("", pd.NA), errors="coerce")
    return num.where(~negative, -num.abs())


def _to_date(series: pd.Series, profile: MappingProfile) -> pd.Series:
    """Parse dates without day/month mix-ups.

    ISO strings (what Excel date cells become, e.g. 2026-06-01 00:00:00) are parsed as
    year-month-day; Excel serial numbers (e.g. 46174) from the 1899-12-30 origin; the
    rest with the profile's format, or day-first.
    """
    s = series.astype("string").str.strip()
    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    iso = s.str.match(r"^\d{4}-\d{1,2}-\d{1,2}").fillna(False).astype(bool)
    serial = s.str.fullmatch(r"\d{5}(\.\d+)?").fillna(False).astype(bool)
    rest = ~iso & ~serial & s.notna()
    if iso.any():
        out[iso] = pd.to_datetime(s[iso].str.slice(0, 10), format="%Y-%m-%d", errors="coerce")
    if serial.any():
        out[serial] = pd.to_datetime(s[serial].astype(float), unit="D", origin="1899-12-30", errors="coerce").dt.normalize()
    if rest.any():
        if profile.date_format:
            out[rest] = pd.to_datetime(s[rest], format=profile.date_format, errors="coerce")
        else:
            out[rest] = pd.to_datetime(s[rest], dayfirst=profile.dayfirst, errors="coerce", format="mixed")
    return out


def _normalise_movements(
    df: pd.DataFrame, mapping: TableMapping, errors: list[str], signed: bool = False
) -> pd.DataFrame:
    """Map movement codes to types. With signed quantities (negative = out), a code
    that is unknown or a plain "transfer" is decided by the sign."""
    valid = {m.value for m in MovementType}
    codes = {str(k).strip().lower(): v for k, v in mapping.movement_types.items()}

    if "movement_type" in df.columns:
        raw = df["movement_type"].map(lambda c: str(c).strip().lower() if c is not None else None)
        mapped = raw.map(lambda c: codes.get(c, c if c in valid else guess_movement_type(c)) if c else None)
        ignored = mapped == "ignore"
        mapped = mapped.where(~ignored, None)
    else:
        mapped = pd.Series([None] * len(df), index=df.index, dtype=object)
        ignored = pd.Series(False, index=df.index)

    if signed:
        out = df["quantity"] < 0
        transfer = mapped == "transfer"
        mapped = mapped.where(~transfer, np.where(out, MovementType.TRANSFER_OUT.value, MovementType.TRANSFER_IN.value))
        by_sign = pd.Series(np.where(out, MovementType.ISSUE.value, MovementType.RECEIPT.value), index=df.index)
        mapped = mapped.where(mapped.notna() | ignored, by_sign)
    else:
        mapped = mapped.where(mapped != "transfer", None)

    unknown = mapped.isna() & ~ignored
    if unknown.any():
        bad = sorted(df.loc[unknown, "movement_type"].astype(str).unique()) if "movement_type" in df else []
        errors.append(
            f"{int(unknown.sum())} rows skipped: movement types not recognised {bad[:10]}. "
            "Pick a type for them in the Match columns window."
        )
    if ignored.any():
        errors.append(f"{int(ignored.sum())} rows ignored as you chose.")
    df["movement_type"] = mapped
    df = df[mapped.notna()].copy()
    # The type says the direction, so quantities are stored positive. Adjustments keep
    # their sign (+ found, - written off) because the type alone doesn't say which.
    adj = df["movement_type"] == MovementType.ADJUSTMENT.value
    df["quantity"] = df["quantity"].abs().where(~adj, df["quantity"])
    return df


def _moves_from_locations(df: pd.DataFrame, errors: list[str]) -> pd.DataFrame:
    """Turn From/To location moves into canonical movement rows.

    internal -> customer      issue at the source warehouse
    internal -> production    issue (consumption)
    vendor/production -> internal   receipt
    customer -> internal      return
    adjustment either way     adjustment
    internal -> internal      transfer_out + transfer_in when warehouses differ, else skipped
    """
    rows = []
    skipped = 0
    for rec in df.to_dict("records"):
        src, dst = rec.pop("_from"), rec.pop("_to")
        ks, kd = location_kind(src), location_kind(dst)
        ws, wd = warehouse_of(src), warehouse_of(dst)
        if ks == "internal" and kd == "internal":
            if ws == wd:
                skipped += 1
                continue
            rows.append({**rec, "warehouse": ws, "movement_type": MovementType.TRANSFER_OUT.value})
            rows.append({**rec, "warehouse": wd, "movement_type": MovementType.TRANSFER_IN.value})
        elif ks == "internal":
            # Return to vendor, scrap and count losses reduce stock but are not demand.
            t = {"customer": MovementType.ISSUE, "production": MovementType.ISSUE}.get(kd, MovementType.ADJUSTMENT)
            rows.append({**rec, "warehouse": ws, "movement_type": t.value})
        elif kd == "internal":
            t = {"vendor": MovementType.RECEIPT, "production": MovementType.RECEIPT, "customer": MovementType.RETURN}.get(ks, MovementType.ADJUSTMENT)
            rows.append({**rec, "warehouse": wd, "movement_type": t.value})
        else:
            skipped += 1
    if skipped:
        errors.append(f"{skipped} rows skipped: moves inside one warehouse or between two outside locations.")
    cols = [c for c in df.columns if c not in ("_from", "_to")] + ["warehouse", "movement_type"]
    return pd.DataFrame(rows, columns=list(dict.fromkeys(cols)))


def _structure(headers: list[str], table: str, mapping: TableMapping, explicit: bool = False):
    """Decide which file column feeds each field, and how warehouse/type are derived.

    Returns (columns, from_to, derive_wh, missing_required).
    """
    spec = TABLES[table]
    # Confirmed choices from the mapping dialog are used as they are; otherwise guess.
    columns = {} if explicit else guess_mapping(headers, table, mapping.columns)
    if mapping.columns:
        # Explicit choices win over guesses when the header exists in this file.
        present = {normalise(h): h for h in headers}
        for canon, src in mapping.columns.items():
            if src and normalise(src) in present:
                columns[canon] = present[normalise(src)]
    # Odoo-style move exports: no type column, but From / To locations.
    from_to = None
    if table == "movements" and "movement_type" not in columns and not mapping.signed_quantities:
        used = set(columns.values())
        src_col = find_column(headers, FROM_LOCATION, used)
        dst_col = find_column(headers, TO_LOCATION, used | {src_col})
        if src_col and dst_col:
            from_to = (src_col, dst_col)
            columns.pop("warehouse", None)
    # Warehouse can come from a location path such as "WH/Stock/Shelf 1".
    derive_wh = "warehouse" not in columns and "location" in columns and from_to is None
    if derive_wh and "location" not in spec.columns:
        derive_wh = False
    if "warehouse" not in columns and "location" not in spec.columns and from_to is None:
        loc = find_column(headers, ["location", "bin", "الموقع"], set(columns.values()))
        if loc:
            columns["warehouse"] = loc  # values are reduced to the warehouse part below

    in_out = table == "movements" and ("qty_in" in columns or "qty_out" in columns)
    if in_out:
        columns.pop("quantity", None)
    missing = [
        c for c in spec.required
        if c not in columns
        and not (c == "movement_type" and (mapping.signed_quantities or from_to or in_out))
        and not (c == "warehouse" and (derive_wh or from_to))
        and not (c == "quantity" and in_out)
    ]
    return columns, from_to, derive_wh, missing


@dataclass
class FilePreview:
    """What the column-mapping dialog needs to show for one file."""

    headers: list[str]
    sample: pd.DataFrame
    guessed: dict[str, str]  # canonical -> header
    missing_required: list[str]
    movement_codes: dict[str, str | None] = field(default_factory=dict)  # code -> guessed type
    notes: list[str] = field(default_factory=list)


class MappingNeeded(ImportError_):
    def __init__(self, path: Path, preview: FilePreview):
        self.path = path
        self.preview = preview
        names = ", ".join(preview.missing_required)
        super().__init__(f"{path.name}: could not find columns for {names}.")


def _effective_mapping(profile: MappingProfile, table: str) -> TableMapping:
    return profile.tables.get(table) or TableMapping(columns={})


def preview_file(path: str | Path, table: str, profile: MappingProfile, rows: int = 8) -> FilePreview:
    path = Path(path)
    raw = read_raw(path, profile, table)
    mapping = _effective_mapping(profile, table)
    guessed, from_to, derive_wh, missing = _structure(list(raw.columns), table, mapping)
    notes = []
    if from_to:
        notes.append(f"Movement type and warehouse come from the “{from_to[0]}” and “{from_to[1]}” location columns.")
    if derive_wh or ("warehouse" in guessed and "/" in " ".join(raw[guessed["warehouse"]].dropna().astype(str).head(20))):
        notes.append("Warehouse is the part of the location before the first “/” (WH/Stock → WH).")
    codes: dict[str, str | None] = {}
    if table == "movements" and "movement_type" in guessed:
        known = {str(k).strip().lower(): v for k, v in mapping.movement_types.items()}
        vals = raw[guessed["movement_type"]].dropna().astype(str).str.strip()
        for code in vals.value_counts().index[:60]:
            codes[code] = known.get(code.lower()) or guess_movement_type(code)
    return FilePreview(list(raw.columns), raw.head(rows), guessed, missing, codes, notes)


def import_file(
    path: str | Path,
    table: str,
    profile: MappingProfile,
    mapping: TableMapping | None = None,
) -> ImportResult:
    """Import one ERP/WMS export into the named canonical table.

    Columns come from `mapping` if given, else the profile, filled in by name guessing.
    Raises MappingNeeded when required columns still can't be found.
    """
    path = Path(path)
    if table not in TABLES:
        raise ImportError_(f"Unknown table '{table}'. Expected one of {sorted(TABLES)}.")
    spec = TABLES[table]
    explicit = mapping is not None
    mapping = mapping or _effective_mapping(profile, table)

    raw = read_raw(path, profile, table)
    rows_read = len(raw)

    columns, from_to, derive_wh, missing = _structure(list(raw.columns), table, mapping, explicit)
    if missing:
        raise MappingNeeded(path, preview_file(path, table, profile))

    rename = {src: canon for canon, src in columns.items() if canon in spec.columns}
    df = raw[list(rename)].rename(columns=rename)
    if derive_wh:
        df["warehouse"] = df["location"]
    if from_to:
        df["_from"] = raw[from_to[0]].values
        df["_to"] = raw[from_to[1]].values
    errors: list[str] = []

    for col in df.columns:
        if col in NUMERIC_COLUMNS:
            df[col] = _to_number(df[col], profile)
        elif col in DATE_COLUMNS:
            df[col] = _to_date(df[col], profile)
        else:
            # Codes read from Excel number cells come back as "1234.0": drop the ".0".
            df[col] = (df[col].astype("string").str.strip().str.replace(r"^(\d+)\.0$", r"\1", regex=True)
                       .replace("", pd.NA).astype(object))
            df[col] = df[col].where(df[col].notna(), None)

    if "item_code" in df.columns:
        df["item_code"] = clean_codes(df["item_code"])

    in_out = "qty_in" in df.columns or "qty_out" in df.columns
    if in_out:
        q_in = df["qty_in"].fillna(0.0) if "qty_in" in df.columns else 0.0
        q_out = df["qty_out"].fillna(0.0) if "qty_out" in df.columns else 0.0
        df["quantity"] = q_in - q_out
        zero = df["quantity"] == 0
        if zero.any():
            errors.append(f"{int(zero.sum())} rows skipped: no quantity added or issued.")
            df = df[~zero].copy()
        df = df.drop(columns=[c for c in ("qty_in", "qty_out") if c in df.columns])

    required_present = [c for c in spec.required if c in df.columns]
    if table == "movements" and (mapping.signed_quantities or from_to or in_out):
        required_present = [c for c in required_present if c != "movement_type"]
    bad = df[required_present].isna().any(axis=1)
    if bad.any():
        examples = ", ".join(
            f"{c} ({int(df.loc[bad, c].isna().sum())})" for c in required_present if df.loc[bad, c].isna().any()
        )
        errors.append(f"{int(bad.sum())} rows skipped: empty or unreadable values in {examples}.")
        df = df[~bad].copy()

    if from_to:
        df = _moves_from_locations(df, errors)
    if "warehouse" in df.columns:
        df["warehouse"] = df["warehouse"].map(warehouse_of)
    if "warehouse" in df.columns and profile.warehouse_aliases:
        aliases = {str(k).strip().upper(): v for k, v in profile.warehouse_aliases.items()}
        df["warehouse"] = df["warehouse"].map(lambda w: aliases.get(str(w).upper(), w))

    if table == "movements" and not from_to:
        df = _normalise_movements(df, mapping, errors, signed=mapping.signed_quantities or in_out)
    elif from_to:
        df["quantity"] = df["quantity"].abs()

    if df.empty and rows_read:
        raise ImportError_(
            f"{path.name}: none of the {rows_read:,} rows could be read. " + " ".join(errors)
        )

    return ImportResult(
        table=table,
        data=df.reset_index(drop=True),
        source=str(path),
        file_hash=file_sha256(path),
        rows_read=rows_read,
        errors=errors,
        columns_used=columns,
    )

"""Read ERP exports (CSV or Excel) and turn them into canonical DataFrames.

The importer never fails a whole file because of a few bad rows: rows that cannot be
parsed are dropped and reported in ImportResult.errors so the user can fix the
export or the mapping profile.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from mrp_app.domain.schema import TABLES, MovementType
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
}
DATE_COLUMNS = {"date", "snapshot_date", "due_date"}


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

    @property
    def rows_imported(self) -> int:
        return len(self.data)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_raw(path: Path, profile: MappingProfile) -> pd.DataFrame:
    """Read a CSV or Excel file into a DataFrame of strings, headers stripped."""
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(path, sheet_name=profile.sheet, dtype=str)
    elif suffix in (".csv", ".txt", ".tsv"):
        last_err: Exception | None = None
        for enc in CSV_ENCODINGS:
            try:
                # sep=None sniffs comma / semicolon / tab.
                df = pd.read_csv(path, sep=None, engine="python", dtype=str, encoding=enc)
                break
            except UnicodeDecodeError as exc:
                last_err = exc
        else:
            raise ImportError_(f"Could not decode {path.name}: {last_err}")
    else:
        raise ImportError_(f"Unsupported file type: {path.suffix}")
    df.columns = [str(c).strip() for c in df.columns]
    return df.dropna(how="all")


def _to_number(series: pd.Series, profile: MappingProfile) -> pd.Series:
    s = series.astype(str).str.strip()
    if profile.thousands:
        s = s.str.replace(profile.thousands, "", regex=False)
    if profile.decimal != ".":
        s = s.str.replace(profile.decimal, ".", regex=False)
    return pd.to_numeric(s, errors="coerce")


def _to_date(series: pd.Series, profile: MappingProfile) -> pd.Series:
    if profile.date_format:
        return pd.to_datetime(series, format=profile.date_format, errors="coerce")
    return pd.to_datetime(series, dayfirst=profile.dayfirst, errors="coerce")


def _normalise_movements(df: pd.DataFrame, mapping: TableMapping, errors: list[str]) -> pd.DataFrame:
    valid = {m.value for m in MovementType}
    codes = {str(k).strip().lower(): v for k, v in mapping.movement_types.items()}

    if "movement_type" in df.columns:
        raw = df["movement_type"].map(lambda c: str(c).strip().lower() if c is not None else None)
        mapped = raw.map(lambda c: codes.get(c, c if c in valid else None) if c else None)
    else:
        mapped = pd.Series([None] * len(df), index=df.index)

    if mapping.signed_quantities:
        # Fill unknown types from the sign, then store all quantities as positive.
        sign_type = df["quantity"].apply(
            lambda q: MovementType.ISSUE.value if q < 0 else MovementType.RECEIPT.value
        )
        mapped = mapped.where(mapped.notna(), sign_type)
        df["quantity"] = df["quantity"].abs()

    unknown = mapped.isna()
    if unknown.any():
        bad = sorted(df.loc[unknown, "movement_type"].astype(str).unique()) if "movement_type" in df else []
        errors.append(
            f"{int(unknown.sum())} rows have unmapped movement types {bad[:10]}; "
            "add them to the profile's movement_types."
        )
    df["movement_type"] = mapped
    df = df[~unknown].copy()
    df["quantity"] = df["quantity"].abs()
    return df


def import_file(path: str | Path, table: str, profile: MappingProfile) -> ImportResult:
    """Import one ERP export into the named canonical table."""
    path = Path(path)
    if table not in TABLES:
        raise ImportError_(f"Unknown table '{table}'. Expected one of {sorted(TABLES)}.")
    spec = TABLES[table]
    mapping = profile.tables.get(table) or TableMapping(columns={c: c for c in spec.columns})

    raw = read_raw(path, profile)
    rows_read = len(raw)

    # Canonical -> source header, matched case-insensitively.
    headers = {c.lower(): c for c in raw.columns}
    rename: dict[str, str] = {}
    missing: list[str] = []
    for canon in spec.columns:
        src = mapping.columns.get(canon, canon)
        actual = headers.get(str(src).strip().lower())
        if actual is not None:
            rename[actual] = canon
        elif canon in spec.required and not (
            canon == "movement_type" and mapping.signed_quantities
        ):
            missing.append(f"{canon} (expected column '{src}')")
    if missing:
        raise ImportError_(f"{path.name}: missing required columns: {', '.join(missing)}")

    df = raw[list(rename)].rename(columns=rename)
    errors: list[str] = []

    for col in df.columns:
        if col in NUMERIC_COLUMNS:
            df[col] = _to_number(df[col], profile)
        elif col in DATE_COLUMNS:
            df[col] = _to_date(df[col], profile)
        else:
            df[col] = df[col].astype("string").str.strip().replace("", pd.NA).astype(object)
            df[col] = df[col].where(df[col].notna(), None)

    required_present = [c for c in spec.required if c in df.columns]
    if table == "movements" and mapping.signed_quantities:
        required_present = [c for c in required_present if c != "movement_type"]
    bad = df[required_present].isna().any(axis=1)
    if bad.any():
        errors.append(f"{int(bad.sum())} rows dropped: empty or unparseable required values.")
        df = df[~bad].copy()

    if "warehouse" in df.columns and profile.warehouse_aliases:
        aliases = {str(k).strip().upper(): v for k, v in profile.warehouse_aliases.items()}
        df["warehouse"] = df["warehouse"].map(lambda w: aliases.get(str(w).upper(), w))

    if table == "movements":
        df = _normalise_movements(df, mapping, errors)

    return ImportResult(
        table=table,
        data=df.reset_index(drop=True),
        source=str(path),
        file_hash=file_sha256(path),
        rows_read=rows_read,
        errors=errors,
    )

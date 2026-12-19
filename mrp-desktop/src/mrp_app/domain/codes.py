"""Item codes written the same way in every file, so stock, movements, the item master
and the WMS link up even when one export writes a code differently.

    " 01-02-0101 "            -> "01-02-0101"   (spaces, non-breaking spaces)
    "[01-02-0101] Bolt M8"     -> "01-02-0101"   (Odoo-style display name)
    "1234.0"                   -> "1234"         (Excel number cell)
    "٠١-٠٢-٠١٠١"               -> "01-02-0101"   (Arabic digits)
    "ab-12"                    -> "AB-12"        (letter case)
"""

from __future__ import annotations

import pandas as pd

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def clean_codes(series: pd.Series) -> pd.Series:
    s = series.astype("string")
    s = s.str.translate(ARABIC_DIGITS).str.replace("\u00a0", " ", regex=False).str.strip()
    bracket = s.str.extract(r"^\[([^\]]+)\]", expand=False)
    s = bracket.fillna(s)
    s = (s.str.replace(r"\s+", " ", regex=True).str.strip()
         .str.replace(r"^(\d+)\.0+$", r"\1", regex=True).str.upper())
    s = s.replace("", pd.NA)
    return s.astype(object).where(s.notna(), None)

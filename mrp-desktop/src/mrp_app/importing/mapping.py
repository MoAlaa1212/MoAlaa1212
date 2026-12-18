"""Mapping profiles: how one ERP's export columns map onto the canonical tables.

A profile is a JSON file, one per ERP/report layout, so a new export format is a
config change rather than a code change. See mapping_profiles/default.json.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TableMapping:
    # canonical column -> ERP column header
    columns: dict[str, str]
    # ERP movement code -> canonical MovementType value (movements table only)
    movement_types: dict[str, str] = field(default_factory=dict)
    # If True, issues arrive as negative quantities and receipts as positive,
    # and movement_type may be missing; sign decides issue vs receipt.
    signed_quantities: bool = False


@dataclass
class MappingProfile:
    name: str
    date_format: str | None = None  # e.g. "%d/%m/%Y"; None = let pandas infer
    dayfirst: bool = True
    decimal: str = "."
    thousands: str | None = None
    sheet: str | int | None = 0  # Excel sheet name or index
    tables: dict[str, TableMapping] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "MappingProfile":
        tables = {
            name: TableMapping(
                columns=t.get("columns", {}),
                movement_types=t.get("movement_types", {}),
                signed_quantities=t.get("signed_quantities", False),
            )
            for name, t in data.get("tables", {}).items()
        }
        return cls(
            name=data.get("name", "unnamed"),
            date_format=data.get("date_format"),
            dayfirst=data.get("dayfirst", True),
            decimal=data.get("decimal", "."),
            thousands=data.get("thousands"),
            sheet=data.get("sheet", 0),
            tables=tables,
        )

    @classmethod
    def load(cls, path: str | Path) -> "MappingProfile":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

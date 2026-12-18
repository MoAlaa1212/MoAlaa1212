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
    # Source warehouse code -> canonical code, e.g. WMS "WH-CAIRO" -> ERP "CAI".
    # Applied to every table, so ERP and WMS files line up for matching.
    warehouse_aliases: dict[str, str] = field(default_factory=dict)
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
            warehouse_aliases=data.get("warehouse_aliases", {}),
            tables=tables,
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "date_format": self.date_format,
            "dayfirst": self.dayfirst,
            "decimal": self.decimal,
            "thousands": self.thousands,
            "sheet": self.sheet,
            "warehouse_aliases": self.warehouse_aliases,
            "tables": {
                name: {
                    "columns": t.columns,
                    "movement_types": t.movement_types,
                    "signed_quantities": t.signed_quantities,
                }
                for name, t in self.tables.items()
            },
        }

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path: str | Path) -> "MappingProfile":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

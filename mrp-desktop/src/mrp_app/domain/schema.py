"""Canonical data shapes the whole app works with.

Every ERP export is mapped onto these tables on import, so the analysis code never
has to know which ERP produced the file. Tables are passed around as pandas
DataFrames whose columns match the lists below.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class MovementType(str, Enum):
    """Normalised stock movement types. ERP codes are mapped onto these on import."""

    ISSUE = "issue"  # consumed: sales, production issue, internal use
    RECEIPT = "receipt"  # purchase receipt, production output
    TRANSFER_OUT = "transfer_out"  # left this warehouse for another of ours
    TRANSFER_IN = "transfer_in"  # arrived from another of ours
    ADJUSTMENT = "adjustment"  # stock count corrections, write-offs
    RETURN = "return"  # customer return (reduces consumption)


# Movement types that count as demand.
#  - Per warehouse, a transfer out is demand on that warehouse (it had to supply it).
#  - Company-wide, transfers net to zero, so only real issues (minus returns) count.
WAREHOUSE_DEMAND_TYPES = {MovementType.ISSUE, MovementType.TRANSFER_OUT}
COMPANY_DEMAND_TYPES = {MovementType.ISSUE}


@dataclass(frozen=True)
class TableSpec:
    name: str
    required: tuple[str, ...]
    optional: tuple[str, ...] = field(default_factory=tuple)

    @property
    def columns(self) -> tuple[str, ...]:
        return self.required + self.optional


ITEMS = TableSpec(
    "items",
    required=("item_code",),
    optional=(
        "description",
        "brand",
        "uom",
        "category",
        "unit_cost",
        "lead_time_days",
        "moq",
        "order_multiple",
        "service_level",
    ),
)

MOVEMENTS = TableSpec(
    "movements",
    required=("date", "item_code", "warehouse", "quantity", "movement_type"),
    # qty_in / qty_out: logs with separate "Add" and "Issue" columns instead of one
    # quantity. They are turned into quantity + movement type on import, not stored.
    # The rest link a movement to its purchase order, batch and who used it; they feed
    # lead time, expiry (FEFO) and cost-center analysis when the export has them.
    optional=(
        "reference", "qty_in", "qty_out", "description", "brand",
        "po_number", "supplier", "lot", "production_date", "expiry_date",
        "cost_center", "department", "work_order", "sales_order", "customer",
    ),
)
MOVEMENT_DETAIL_COLUMNS = (
    "po_number", "supplier", "lot", "production_date", "expiry_date",
    "cost_center", "department", "work_order", "sales_order", "customer",
)
STORED_MOVEMENT_COLUMNS = (
    "date", "item_code", "warehouse", "quantity", "movement_type", "reference",
) + MOVEMENT_DETAIL_COLUMNS + ("description", "brand")

ON_HAND = TableSpec(
    "on_hand",
    required=("item_code", "warehouse", "quantity"),
    optional=("snapshot_date", "brand", "description", "uom"),
)

OPEN_ORDERS = TableSpec(
    "open_orders",
    required=("item_code", "warehouse", "quantity"),
    optional=("due_date", "reference", "supplier", "order_date"),
)

# Purchase order lines, open and closed, for supplier lead time. The receipt date can
# come from this export or from receipts in the movement log carrying the PO number.
PURCHASE_ORDERS = TableSpec(
    "purchase_orders",
    required=("po_number", "item_code", "order_date"),
    optional=("supplier", "warehouse", "quantity", "due_date", "receipt_date", "received_qty"),
)

# Stock as the warehouse management system sees it, for WMS vs ERP reconciliation.
# Bin/lot level rows are allowed; they are summed to item + warehouse for matching.
WMS_STOCK = TableSpec(
    "wms_stock",
    required=("item_code", "warehouse", "quantity"),
    optional=("location", "lot", "uom", "snapshot_date", "expiry_date", "brand", "description"),
)

TABLES: dict[str, TableSpec] = {
    t.name: t for t in (ITEMS, MOVEMENTS, ON_HAND, OPEN_ORDERS, WMS_STOCK, PURCHASE_ORDERS)
}

# Signed effect of each movement type on stock (adjustments carry their own sign).
STOCK_SIGN = {
    MovementType.RECEIPT.value: 1, MovementType.TRANSFER_IN.value: 1, MovementType.RETURN.value: 1,
    MovementType.ISSUE.value: -1, MovementType.TRANSFER_OUT.value: -1, MovementType.ADJUSTMENT.value: 1,
}

# Columns that hold dates, in any table.
DATE_COLUMNS = (
    "date", "snapshot_date", "due_date", "order_date", "receipt_date", "production_date", "expiry_date",
)

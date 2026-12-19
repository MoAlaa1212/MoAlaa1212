# Architecture

## Goal

A Windows desktop tool that sits **next to** the ERP, not in place of it. The ERP stays
the system of record. This app reads its exports, works out how fast each item is
consumed per warehouse and across the company, and says what to reorder, what to move
between warehouses, and what is sitting idle. It never writes back to the ERP.

## Stack

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.12 | Strong data tooling; analysts can read and adjust the formulas |
| Data engine | pandas | Handles messy ERP CSV/Excel exports and group-by maths well |
| Desktop UI | PySide6 (Qt 6, LGPL) | Native-looking Windows UI with fast tables for 100k+ rows |
| Local store | SQLite (one `.db` file per workspace) | No server to install; copy the file to back it up |
| Excel | openpyxl | Read `.xlsx` exports, write `.xlsx` reports |
| Packaging | PyInstaller + Inno Setup | `MRP-Setup.exe` installs `MRP.exe` with desktop/Start menu shortcuts; no Python needed |
| Background work | Qt thread pool, one job at a time | Imports and recalculation run off the UI thread; SQLite in WAL mode, backup before each import |
| CI | GitHub Actions on `windows-latest` | Runs tests and builds the `.exe` on every change |

Alternative considered: C# / .NET with WPF. It gives a smaller native binary, but the
analysis layer (consumption statistics, reorder maths, flexible imports) is quicker to
build and change in pandas. The layers below are kept UI-free, so the UI could be
swapped later without touching the engine.

## Layers

```
src/mrp_app/
  domain/schema.py        canonical tables + movement types (the contract)
  importing/mapping.py    mapping profiles: ERP column names -> canonical columns
  importing/importer.py   read CSV/Excel, clean, validate, report bad rows
  storage/db.py           SQLite workspace: load rules per table, import history
  analysis/consumption.py demand per warehouse and company-wide
  analysis/reorder.py     safety stock, reorder point, order qty, status, ABC, transfers
  analysis/classification.py  fast / slow / non-moving / dead, XYZ
  analysis/reconcile.py   WMS vs ERP matching and gap types
  analysis/engine.py      runs everything once and links results by item (Item 360)
  ui/                     PySide6 window; pages read from the engine only
```

Analysis functions take and return DataFrames and have no UI or database dependency,
so they are unit-tested directly.

## Data model (canonical)

| Table | Key columns | Load rule |
|---|---|---|
| `movements` | date, item_code, warehouse, quantity, movement_type, reference; optional po_number, supplier, lot, production_date, expiry_date, cost_center, department, work_order, sales_order, customer | Appended. A file already imported (same SHA-256) is refused, so nothing double-counts |
| `on_hand` | item_code, warehouse, quantity, snapshot_date | Replaced on each import (current snapshot) |
| `items` | item_code, description, uom, category, unit_cost, lead_time_days, moq, order_multiple, service_level | Upserted by item_code |
| `open_orders` | item_code, warehouse, quantity, due_date, reference, supplier, order_date | Replaced on each import |
| `purchase_orders` | po_number, item_code, order_date, supplier, warehouse, quantity, due_date, receipt_date, received_qty | Upserted by PO number + item |
| `wms_stock` | item_code, warehouse, quantity, location, lot, uom, snapshot_date | Replaced on each import |
| `import_batches` | file, hash, rows read / imported, time | Audit trail of every import |

A database made by an older version gets the new columns added when it is opened.

`storage/db.py` talks to the database through SQLAlchemy Core, so the same code runs
on the local SQLite file and on a shared SQL Server (`mssql+pyodbc`). Text is Unicode
(NVARCHAR on SQL Server), dates are stored as `YYYY-MM-DD`, and every import is one
transaction. The choice of database is kept in `database.json` next to the local file
(`storage/connection.py`).

Movement types: `issue`, `receipt`, `transfer_out`, `transfer_in`, `adjustment`, `return`.

## Import approach

Each ERP report layout gets a **mapping profile** (JSON, see
`mapping_profiles/default.json`) that names:

- which export column holds each canonical field (matched case-insensitively),
- how the ERP's movement codes map to the movement types above,
- date format / day-first, decimal and thousands separators, Excel sheet,
- `signed_quantities` for ERPs that export issues as negative numbers without a type.

CSV encoding and delimiter are detected automatically (UTF-8, Arabic Windows-1256,
Western Windows-1252; comma, semicolon or tab). Rows that can't be parsed are dropped
and counted in the import report instead of failing the whole file. Unknown movement
codes are listed so they can be added to the profile.

## Calculations

**Consumption**
- Per warehouse: issues + transfers out − returns (a transfer out is demand that
  warehouse had to supply).
- Company-wide: issues − returns (internal transfers cancel out).
- Average daily demand = total over the period ÷ calendar days in the period.
- Variability: weekly buckets including zero weeks, scaled to a daily standard deviation.

**Reorder** (per warehouse or company-wide)
- Safety stock = z(service level) × σ_daily × √lead time
- Reorder point = avg daily × lead time + safety stock
- Available = on hand + open purchase orders
- If available ≤ reorder point: order up to reorder point + one review period of
  demand, raised to MOQ and rounded up to the order multiple.
- Status: `REORDER`, `WATCH` (within one review period of the reorder point),
  `OVERSTOCK` (cover above the threshold), `DEAD` (stock, no demand), `OK`.
- ABC by consumption value (qty × unit cost): A = first 80 %, B = next 15 %, C = rest.
- Transfer candidates: an item at `REORDER` in one warehouse while another holds it
  as `OVERSTOCK` or `DEAD`.

Item-level lead time, service level, MOQ and order multiple come from the item master;
the Settings tab holds the defaults for items that don't have them.

**Movement class** (company-wide per item, first rule that applies)
- NO STOCK: no stock and never any demand.
- DEAD: no demand for 180+ days (with or without stock; stock with no demand ever too)
- NON-MOVING: stock on hand, no demand for 90+ days
- FAST: demand in at least 4 of the last 12 months and, when there is stock, annual
  turnover (annual demand ÷ stock on hand) ≥ 6. No stock never makes an item FAST.
- SLOW: everything else with demand.
- Demand rate for planning: last `demand_window_days` (365) ending at the newest movement.
- XYZ: coefficient of variation of weekly demand, X ≤ 0.5, Y ≤ 1.0, Z above.

**WMS vs ERP reconciliation**
- Both sides summed to item + warehouse (WMS bins and lots added up), full outer join.
- Gap types, most important first: NOT_IN_MASTER, MISSING_IN_ERP, MISSING_IN_WMS,
  UOM_MISMATCH, QTY_DIFF; otherwise MATCH. All issues on a line are listed too.
- Tolerance: a difference up to N units or P % of the ERP quantity counts as a match.
- Difference value = (WMS − ERP) × unit cost from the item master.

**Demand forecast** (`analysis/forecast.py`)
- Monthly company-wide (and per warehouse) demand; an unfinished last month is left out.
- 24+ months: multiplicative seasonal indices plus damped trend (SEASONAL).
  6+ months: damped Holt trend, φ = 0.9, smoothing chosen by lowest one-step error (TREND).
  Fewer: the average (AVERAGE). No demand in the last 6 months: NO DEMAND.
- Accuracy = 1 − WAPE of one-step-ahead fits on the history.
- Replenishment plans on the forecast daily demand over the horizon (Settings can switch
  it off); demand variability for safety stock still comes from history.

**Supplier lead time** (`analysis/lead_time.py`)
- Per PO line: lead time = first receipt − order date; delay = first receipt − due date.
  Receipt date from the PO export, or else from receipts in the movement log with the same
  PO number and item (case and spaces ignored).
- Status: RECEIVED (full), PARTIAL, LATE (nothing received, past due), OPEN.
- Per supplier, item and item + supplier: lines, average, median, P90, spread, on-time %
  (within grace days), average delay, fill rate.
- Once an item has 3+ received lines (Settings), its measured average replaces the
  item master lead time and safety stock becomes
  z × √(L × σ_demand² + d² × σ_lead²).

**Consumption by cost center / order** (`consumption.consumption_by`)
- Company demand lines (issues − returns) grouped by cost center, department, work
  order, sales order or customer, when the movement log has those columns. Lines
  without a value are grouped as "(not set)".
- Value = quantity × item master unit cost (quantity is used when there are no costs).

**Expiry and FEFO** (`analysis/expiry.py`)
- Batch stock from the WMS snapshot when it has lots, else net movements per lot.
  Expiry date from the WMS row, else from movement rows of the same lot.
- Status by days to expiry (from today): EXPIRED < 0, CRITICAL ≤ 30, WARNING ≤ 90, OK.
- Value at risk: batches used oldest expiry first at the warehouse's daily demand;
  usable = min(qty, demand × days left − earlier batches); the rest is at risk.
- FEFO alerts: an issue from a lot while an older-expiry lot of the same item and
  warehouse was in stock (running balance from the log, or current stock if the log
  has no receipts for it), and issues of a lot after its expiry date.

## Linking

`analysis/engine.py` builds one `Analysis` from the workspace and settings. Every
page reads from it, and `item_profile` holds one row per item joining master data,
stock, demand, cover, turnover, lead time, movement class, ABC/XYZ, reorder status and
WMS gaps. `item_detail(code)` returns all of that item's rows from every module, which
is what Item 360 shows.

## Next steps (not in this scaffold)

- Mapping-profile editor in the UI (preview the file, pick columns from dropdowns).
- Date-range filters and saved views.
- Bin-level WMS comparison (needs bin-level ERP stock).
- BOM explosion for manufactured items (true MRP: finished-goods demand → components).
- Signed installer (MSIX or Inno Setup) and auto-update.

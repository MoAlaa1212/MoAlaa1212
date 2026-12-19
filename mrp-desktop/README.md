# ReThinking MRP Analyzer: inventory and reorder analysis next to your ERP

A Windows desktop app that reads exports from your ERP (CSV or Excel), works out how
much of each item is consumed per warehouse and across the whole company, and
recommends what to reorder, what to move between warehouses, and what stock is idle.

It does **not** replace the ERP and never writes to it. You export, it analyses.

The look follows the ReThinking brand guide (`branding/brand-guide.webp`): champagne
gold `#E1AB46` on Midnight `#09090A`, Charcoal cards, Warm ivory text, Arial, and the
gold emblem in the sidebar, window and `.exe` icon.

![Dashboard](docs/screens/dashboard.png)

## What it does

Every module is linked by item. Double-click an item anywhere, or search it with
Ctrl+F, to open **Item 360**: current stock with its split by brand and warehouse,
value, consumption for the last 12 months and this year against last year, the last
movement and last receipt, Fast / Slow / Dead class, reorder point with safety stock
and min / max, forecast, days of cover and run-out date, lead time and main supplier,
turnover, replenishment status and WMS gaps. Tabs below show consumption by month
(one column per year) and by year, stock by brand, movements, POs, batches and transfers.
An item missing from the item master still shows its name and brand from the stock or
movement files, with the closest code in the master.

| Page | What you get |
|---|---|
| Dashboard | Stock value, reorder lines, transfers, fast / slow / non-moving / dead value, WMS gaps and match rate. Cards open the items behind them |
| Items | One row per item linking every metric, filterable by movement class, ABC, XYZ, reorder status, category |
| Item 360 | Everything about one item ([screenshot](docs/screens/item360.png)) |
| Replenishment | Safety stock, reorder point, suggested order qty per warehouse or company-wide, plus transfer-before-buying |
| Stock health | Fast, slow, non-moving and dead stock with the value tied up in each ([screenshot](docs/screens/health.png)) |
| Consumption | Demand per warehouse and company-wide, monthly table |
| Consumption by cost center / order | Who consumed it: cost center, requesting department, work order, sales order or customer, with value, share, top item, month by month, and the items behind each group ([screenshot](docs/screens/consumption_by.png)) |
| WMS vs ERP | Matches WMS stock (bins/lots) to ERP stock and lists every gap: quantity differences, missing in WMS, missing in ERP, unit mismatches, items not in the item master ([screenshot](docs/screens/wms.png)) |
| Forecast | Next-month and 3-month demand per item: seasonal with 2+ years of history, damped trend, or average; with forecast accuracy. Reorder points plan on it ([screenshot](docs/screens/forecast.png)) |
| Suppliers & lead time | Real lead time from PO order dates to receipts, supplier on-time %, fill rate, late open POs; measured lead time and its spread feed safety stock ([screenshot](docs/screens/suppliers.png)) |
| Expiry & batches | Stock per batch with expiry status (expired, expiring soon, warning), value at risk when batches are used first-expired-first-out at current demand, and FEFO alerts for issues taken from a newer batch ([screenshot](docs/screens/expiry.png)) |
| Reports | The inventory control pack as an Excel workbook (every list) and a PDF summary; run now or schedule daily, weekly or monthly with Windows Task Scheduler ([screenshot](docs/screens/reports.png)) |
| Data / Settings | Imports with history; thresholds for reorder, movement classes and tolerances |

Details:

- **Import** stock movements, stock on hand, the item master, open purchase orders
  and a WMS stock snapshot from CSV or Excel. Column names and movement codes are mapped per ERP with a small
  JSON profile, so a new export layout doesn't need code changes. Arabic (Windows-1256)
  and semicolon/decimal-comma files are handled.
- **Consumption** per item and warehouse, and company-wide (internal transfers are
  excluded at company level), with daily/monthly averages, variability and a
  month-by-month table.
- **Recommendations** per warehouse or company-wide: safety stock, reorder point,
  suggested order quantity (respecting MOQ and order multiples), days of cover, ABC
  class, and a status of REORDER / WATCH / OVERSTOCK / DEAD / OK.
- **Transfer before buying**: flags items short in one warehouse while another holds excess.
- **Movement classes**: FAST (used in at least 4 of the last 12 months and, with stock,
  turnover ≥ 6×/year), SLOW, NON-MOVING (no demand for 90 days), DEAD (no demand for
  180 days), and XYZ demand variability. Planning uses the last 12 months' consumption
  (editable), so old years don't dilute the rate. Item codes are cleaned the same way in
  every file (spaces, `[code] name`, `1234.0`, Arabic digits, letter case). All thresholds are
  editable on Settings.
- **WMS vs ERP**: WMS site codes are translated with `warehouse_aliases` in the mapping
  profile, bins and lots are summed per item and warehouse, and a tolerance (units or %)
  decides what counts as matched. Each gap carries its value at unit cost.
- **Export** any page to Excel (Ctrl+E).

How each number is calculated is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Install (Windows)

**Installer (recommended):** download `MRP-Setup` from the latest
[MRP desktop app workflow run](../../actions/workflows/mrp-desktop.yml), unzip it and run
`MRP-Setup.exe`. It installs for your user (no admin rights), puts an **MRP** shortcut
with the ReThinking emblem on the desktop and in the Start menu, and adds an uninstaller
under *Settings → Apps*. `MRP-portable` is the same app as a folder, run `MRP.exe` directly.

**From source** (Python 3.11+):

```powershell
cd mrp-desktop
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
python -m mrp_app
```

Build it yourself: `python packaging\build_exe.py` (app folder in `dist\MRP\`), then
`iscc packaging\installer.iss` with [Inno Setup 6](https://jrsoftware.org/isinfo.php)
(`dist\MRP-Setup.exe`).

## Where your data is saved

Everything you import is stored in a SQLite database at
`%LOCALAPPDATA%\MRP\workspace.db`, saved as each import finishes. Imports and
recalculations run in the background, so the window stays responsive. Before every
import the database is copied to `%LOCALAPPDATA%\MRP\backups\` (the newest 10 are kept).
Column choices are in `mapping_profile.json` and errors in `mrp-analyzer.log` in the same
folder. Uninstalling or updating the app keeps this folder. Data from older versions in
`Documents\MRP Analyzer` is moved over on first start. *File → Open workspace…* opens or
creates another database file, for example one per company.

### Removing old data

The *Data* page lists every import with how many of its rows are still in use (a newer
stock snapshot replaces the older one). Under *Remove old data* you can delete selected
imports with the rows they brought in (select several with Ctrl or Shift; the file can then
be imported again), remove stock movements before a date, clear one kind of data, or
clear everything. Each asks first, and the local database is backed up before the change.

### Arabic

*Language → العربية* switches the whole interface to Arabic, right to left (menus,
pages, cards, column headers and statuses), after a restart. Item codes, descriptions and
other data are shown as imported. Reports stay in English for now.
([screenshot](docs/screens/dashboard-ar.png))

### Scheduled reports

On the *Reports* page, name a report, choose how often and when, a folder, and Excel,
PDF or both, then *Save and schedule*. The app registers a task in Windows Task
Scheduler under *ReThinking MRP* that runs `MRP.exe --report "<name>"` while you are
signed in, even with the app closed. Each run saves `<name> YYYY-MM-DD HHMM.xlsx/.pdf`,
keeps the newest ones you chose, and shows its result on the Reports page. Point the
folder at OneDrive or a shared drive to share the reports automatically. Scheduled runs
use the default Settings thresholds.

### Shared SQL Server (several users)

*File → Database connection…* switches the app to a SQL Server database so everyone
imports into, and analyses, the same data. Enter the server (`SERVER\SQLEXPRESS` or
`10.0.0.5,1433`) and database name; leave the login empty to use Windows sign-in, or
enter a SQL login (the password can be remembered, encrypted for your Windows user).
*Test connection* checks it first. On first use the app creates its tables, so the login
needs rights to create tables in that database (`db_owner`, or `db_ddladmin` plus
read/write). Tick *Copy my local data to the server* to move your existing imports up
(only when the server is still empty). The app uses the newest Microsoft ODBC Driver for
SQL Server it finds, or the `SQL Server` driver built into Windows. If the server can't be
reached at start-up, the app opens the local file and says so. Back up the server
database with SQL Server's own maintenance plan.

## Try it with the sample data

1. Start the app.
2. On the **Data** tab, pick *Item master* and import `sample_data\items.csv`. Repeat for
   *Stock movements* (`movements.csv`), *ERP stock on hand* (`on_hand.csv`), *Open purchase
   orders* (`open_orders.csv`) and *WMS stock* (`wms_stock.csv`).
3. Start on the **Dashboard** and click through. The sample has deliberate WMS gaps, a
   dead item (SP-3002) and a non-moving item (SP-3003).

## Connecting your ERP's exports

Pick what the file contains on the **Data** page and choose the file. A **Match
columns** window shows the first rows and the column picked for each field. Columns
are recognised by common names in English and Arabic (for example *Product Code*,
*Item No*, *رقم الصنف*; *Inventoried Quantity*, *الكمية*), so usually you only check and
click **Import**. Your choices are remembered for next time.

What the importer handles:

- CSV, tab-separated text, `.xlsx` and `.xls`; title rows above the header row.
- Locations such as `WH/Stock/Shelf 1`: the warehouse is the part before the first `/`
  (Odoo style). The full location is kept as the WMS bin.
- Movement exports with **From** / **To** location columns and no type column: sales,
  receipts, consumption, transfers between warehouses, returns and adjustments are
  worked out from the locations.
- Movement codes: guessed from common words (Sale, Purchase, Transfer, صرف, استلام, …)
  and shown in the window so you can correct them.
- Excel date cells, Excel serial dates and day-first text dates; numbers with
  thousands separators, currency text (`EGP 1,250.50`), `(12)` negatives, Arabic digits.

If something can't be read, the import message says which rows and why, and any
unexpected error is written to `%LOCALAPPDATA%\MRP\mrp-analyzer.log`.

| Export you need | Minimum columns |
|---|---|
| Stock movements / moves history, 6–12 months | date, item, quantity, and either a movement type or From/To locations |
| Stock on hand by location (today) | item, warehouse or location, quantity |
| Item master with cost (optional, improves results) | item, description, unit cost; optional category, unit, lead time, MOQ |
| Open purchase orders (optional) | item, warehouse, outstanding quantity |
| Purchase order lines, open and closed (optional, for lead time) | PO number, item, order date; optional supplier, quantity, due date, receipt date, received qty. Without a receipt date, receipts in the movement log with the same PO number are used |
| WMS stock on hand, same day as the ERP snapshot | item, warehouse or location, quantity; optional bin, lot, unit, expiry date |

## Development

```bash
pip install -e ".[dev]"
python -m pytest            # engine + import tests, plus an offscreen UI smoke test
python tools/make_sample_data.py   # regenerate sample_data/
python tools/screenshots.py        # re-render docs/screens/ (offscreen)
```

```
mrp-desktop/
  src/mrp_app/        app code (domain, importing, storage, analysis, ui)
  tests/              pytest suite
  mapping_profiles/   ERP column mappings (JSON)
  sample_data/        demo ERP exports
  packaging/          PyInstaller build script
  docs/               architecture and screenshots
```

CI (`.github/workflows/mrp-desktop.yml`) runs the tests and builds the Windows app on
`windows-latest` for every change under `mrp-desktop/`.

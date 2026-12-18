# MRP Analyzer: inventory and reorder analysis next to your ERP

A Windows desktop app that reads exports from your ERP (CSV or Excel), works out how
much of each item is consumed per warehouse and across the whole company, and
recommends what to reorder, what to move between warehouses, and what stock is idle.

It does **not** replace the ERP and never writes to it. You export, it analyses.

![Recommendations tab](docs/recommendations.png)

## What it does

- **Import** stock movements, stock on hand, the item master and open purchase orders
  from CSV or Excel. Column names and movement codes are mapped per ERP with a small
  JSON profile, so a new export layout doesn't need code changes. Arabic (Windows-1256)
  and semicolon/decimal-comma files are handled.
- **Consumption** per item and warehouse, and company-wide (internal transfers are
  excluded at company level), with daily/monthly averages, variability and a
  month-by-month table.
- **Recommendations** per warehouse or company-wide: safety stock, reorder point,
  suggested order quantity (respecting MOQ and order multiples), days of cover, ABC
  class, and a status of REORDER / WATCH / OVERSTOCK / DEAD / OK.
- **Transfer before buying**: flags items short in one warehouse while another holds excess.
- **Export** any view to Excel.

How each number is calculated is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Install (Windows)

**From a build:** download the `mrp-analyzer-windows` artifact from the latest
[MRP desktop app workflow run](../../actions/workflows/mrp-desktop.yml), unzip it, and run
`MRP Analyzer.exe`. No Python needed.

**From source** (Python 3.11+):

```powershell
cd mrp-desktop
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
python -m mrp_app
```

Build the `.exe` yourself with `python packaging\build_exe.py` (output in `dist\MRP Analyzer\`).

## Try it with the sample data

1. Start the app. Your workspace is created at `Documents\MRP Analyzer\workspace.db`.
2. On the **Data** tab, pick *Item master* and import `sample_data\items.csv`. Repeat for
   *Stock movements* (`movements.csv`), *Stock on hand* (`on_hand.csv`) and *Open purchase
   orders* (`open_orders.csv`).
3. Open **Consumption** and **Recommendations**. Switch between *Per warehouse* and
   *Company-wide*. Change defaults (lead time, service level, review period) on **Settings**.

## Connecting your ERP's exports

Copy `mapping_profiles/default.json`, rename it after your ERP, and change the right-hand
side of each `columns` entry to the column headers your export uses. Add your ERP's
movement codes under `movement_types`, mapping each to one of:
`issue`, `receipt`, `transfer_out`, `transfer_in`, `adjustment`, `return`.
Load it with **File → Load mapping profile…**.

| Export you need from the ERP | Minimum columns |
|---|---|
| Stock movements / item ledger entries, for 6–12 months | date, item, warehouse, quantity, movement type |
| Stock on hand by warehouse (today) | item, warehouse, quantity |
| Item master (optional, improves results) | item, description, unit cost, lead time, MOQ, order multiple |
| Open purchase orders (optional) | item, warehouse, outstanding quantity |

If your ERP exports issues as negative quantities without a type column, set
`"signed_quantities": true` for `movements`.

## Development

```bash
pip install -e ".[dev]"
python -m pytest            # engine + import tests, plus an offscreen UI smoke test
python tools/make_sample_data.py   # regenerate sample_data/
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

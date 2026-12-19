"""Build the report pack from an Analysis."""

from __future__ import annotations

import html
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from mrp_app.analysis.engine import Analysis

GOLD = "#E1AB46"
INK = "#09090A"
HEADER_FILL = "E1AB46"

# Sheet name -> (title shown in the PDF, rows shown in the PDF)
REPORT_SECTIONS = {
    "Reorder now": ("Reorder now (per warehouse)", 20),
    "Transfers first": ("Transfer before buying", 15),
    "Late POs": ("Late purchase order lines", 15),
    "Suppliers": ("Supplier scorecard", 15),
    "Expiry": ("Expired and expiring batches", 15),
    "FEFO alerts": ("FEFO alerts", 10),
    "WMS gaps": ("WMS vs ERP gaps (largest value first)", 15),
    "Stock health": ("Stock health by movement class", 10),
    "Slow and dead": ("Slow, non-moving and dead stock (largest value first)", 15),
    "Forecast": ("Demand forecast", 15),
    "By cost center": ("Consumption by cost center", 10),
}

PDF_COLUMNS = {
    "Reorder now": ["item_code", "warehouse", "description", "on_hand", "on_order", "reorder_point", "suggested_qty"],
    "Transfers first": ["item_code", "from_warehouse", "to_warehouse", "excess_on_hand", "needed_qty"],
    "Late POs": ["po_number", "item_code", "supplier", "order_date", "due_date", "ordered_qty"],
    "Suppliers": ["supplier", "po_lines", "avg_lead_days", "p90_lead_days", "on_time_pct", "fill_rate"],
    "Expiry": ["item_code", "warehouse", "lot", "quantity", "expiry_date", "days_to_expiry", "expiry_status",
               "at_risk_value"],
    "FEFO alerts": ["date", "item_code", "warehouse", "issue", "lot", "older_lot", "quantity"],
    "WMS gaps": ["item_code", "warehouse", "gap_type", "erp_qty", "wms_qty", "difference", "difference_value"],
    "Stock health": ["movement_class", "items", "stock_value"],
    "Slow and dead": ["item_code", "description", "movement_class", "on_hand", "stock_value", "days_since_demand"],
    "Forecast": ["item_code", "method", "avg_month", "next_month", "next_3_months", "trend_pct_month", "accuracy"],
    "By cost center": ["group", "lines", "items", "total_qty", "value", "share"],
}
PERCENT = {"on_time_pct", "fill_rate", "accuracy", "share"}
SIGNED_PERCENT = {"trend_pct_month"}


def report_frames(a: Analysis) -> dict[str, pd.DataFrame]:
    """Every section of the pack as a DataFrame, keyed by sheet name."""
    rec = a.rec_warehouse
    gaps = a.recon[a.recon["gap_type"] != "MATCH"] if not a.recon.empty else a.recon
    if not gaps.empty:
        gaps = gaps.reindex(gaps["difference_value"].abs().sort_values(ascending=False).index)
    p = a.item_profile
    slow = p[p["movement_class"].isin(["SLOW", "NON-MOVING", "DEAD"]) & (p["stock_value"] > 0)]
    batches = a.batches
    expiry = batches[batches["expiry_status"].isin(["EXPIRED", "CRITICAL", "WARNING"])] if not batches.empty else batches
    frames = {
        "Reorder now": rec[rec["status"] == "REORDER"],
        "Transfers first": a.transfers,
        "Late POs": a.po_lines[a.po_lines["status"] == "LATE"],
        "Suppliers": a.lead_suppliers,
        "Expiry": expiry,
        "FEFO alerts": a.fefo,
        "WMS gaps": gaps,
        "Stock health": a.class_summary(),
        "Slow and dead": slow.sort_values("stock_value", ascending=False),
        "Forecast": a.forecast_company.sort_values("next_month", ascending=False)
        if not a.forecast_company.empty else a.forecast_company,
        "By cost center": a.consumption_by("cost_center")["summary"] if "cost_center" in a.dimensions
        else pd.DataFrame(),
    }
    return {k: v.reset_index(drop=True) for k, v in frames.items()}


def kpi_rows(a: Analysis) -> list[tuple[str, str]]:
    k = a.kpis()
    lead = a.po_lines["lead_days"].dropna()
    on_time = a.po_lines["on_time"].dropna()
    rows = [
        ("Items", f"{k['items']:,}"),
        ("Stock value", _money(k["stock_value"])),
        ("Lines to reorder", f"{k['reorder_lines']:,}"),
        ("Transfers before buying", f"{k['transfer_lines']:,}"),
        ("Slow / non-moving / dead value",
         f"{_money(k['slow_value'])} / {_money(k['non_moving_value'])} / {_money(k['dead_value'])}"),
        ("Expired stock value", _money(k["expired_value"])),
        ("Value at risk of expiry", _money(k["at_risk_value"])),
        ("FEFO alerts", f"{k['fefo_violations']:,}"),
        ("WMS vs ERP gap lines (value)", f"{k['wms_gap_lines']:,} ({_money(k['wms_gap_value'])})"),
    ]
    if lead.size:
        rows.append(("Average supplier lead time", f"{lead.mean():,.1f} days"))
    if on_time.size:
        rows.append(("On-time delivery", f"{on_time.astype(bool).mean():.0%}"))
    return rows


def _money(v: float) -> str:
    if v != v:
        return "–"
    return f"{v:,.0f}"


def _label(col: str) -> str:
    from mrp_app.ui.table_model import header_label  # noqa: PLC0415 (no Qt widgets needed)

    return header_label(col)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    out = df.replace([np.inf, -np.inf], np.nan).copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.date
    return out


# ---------------------------------------------------------------------------------
def build_excel(a: Analysis, path: str | Path, company: str = "") -> Path:
    """Workbook: Summary sheet with the KPIs, then one formatted sheet per section."""
    from openpyxl.styles import Alignment, Font, PatternFill  # noqa: PLC0415
    from openpyxl.utils import get_column_letter  # noqa: PLC0415

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = report_frames(a)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        summary = pd.DataFrame(kpi_rows(a), columns=["Measure", "Value"])
        summary.to_excel(xw, sheet_name="Summary", index=False, startrow=3)
        ws = xw.sheets["Summary"]
        ws["A1"] = f"{company + ' · ' if company else ''}Inventory control report"
        ws["A1"].font = Font(bold=True, size=14)
        ws["A2"] = f"Data up to {a.as_of:%Y-%m-%d} · generated {datetime.now():%Y-%m-%d %H:%M}"
        for name, df in frames.items():
            df = _clean(df)
            df.columns = [_label(c) for c in df.columns]
            df.to_excel(xw, sheet_name=name[:31], index=False)
        fill = PatternFill("solid", fgColor=HEADER_FILL)
        for ws in xw.book.worksheets:
            header_row = 4 if ws.title == "Summary" else 1
            for cell in ws[header_row]:
                if cell.value is not None:
                    cell.fill = fill
                    cell.font = Font(bold=True, color="09090A")
                    cell.alignment = Alignment(vertical="center")
            ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
            for i, col in enumerate(ws.iter_cols(min_row=header_row, max_row=min(ws.max_row, 200)), start=1):
                width = max((len(str(c.value)) for c in col if c.value is not None), default=8)
                ws.column_dimensions[get_column_letter(i)].width = min(max(10, width + 2), 50)
                for c in col[1:]:
                    if isinstance(c.value, float):
                        c.number_format = "#,##0.00" if abs(c.value) < 100 else "#,##0"
    return path


# ---------------------------------------------------------------------------------
def _fmt(col: str, v) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v))):
        return ""
    if isinstance(v, (pd.Timestamp, datetime)):
        return f"{v:%Y-%m-%d}" if not pd.isna(v) else ""
    if isinstance(v, (int, np.integer)):
        return f"{v:,}"
    if isinstance(v, (float, np.floating)):
        if math.isinf(v):
            return "∞"
        if col in PERCENT:
            return f"{v:.0%}"
        if col in SIGNED_PERCENT:
            return f"{v:+.1%}"
        return f"{v:,.0f}" if abs(v) >= 100 or v == int(v) else f"{v:,.2f}"
    return html.escape(str(v))


def report_html(a: Analysis, company: str = "") -> str:
    frames = report_frames(a)
    parts = [f"""
<html><head><style>
body {{ font-family: Arial; font-size: 8.5pt; color: {INK}; }}
h1 {{ font-size: 16pt; margin: 0; }}
h2 {{ font-size: 11pt; margin-top: 14px; margin-bottom: 4px; color: {INK};
      border-bottom: 2px solid {GOLD}; }}
.eyebrow {{ color: {GOLD}; font-weight: bold; letter-spacing: 2px; font-size: 8pt; }}
.muted {{ color: #6b6760; }}
table {{ border-collapse: collapse; width: 100%; }}
th {{ background: {GOLD}; color: {INK}; text-align: left; padding: 3px 5px; }}
td {{ padding: 2px 5px; border-bottom: 1px solid #e6e1d6; }}
td.n {{ text-align: right; }}
</style></head><body>
<div class="eyebrow">RETHINKING · MRP</div>
<h1>{html.escape(company + ' · ' if company else '')}Inventory control report</h1>
<div class="muted">Data up to {a.as_of:%Y-%m-%d} · generated {datetime.now():%Y-%m-%d %H:%M}</div>
<h2>Summary</h2><table width='60%' cellspacing='0'>"""]
    for k, v in kpi_rows(a):
        parts.append(f"<tr><td>{html.escape(k)}</td><td class='n'><b>{html.escape(v)}</b></td></tr>")
    parts.append("</table>")
    for name, df in frames.items():
        title, limit = REPORT_SECTIONS[name]
        if df.empty:
            continue
        cols = [c for c in PDF_COLUMNS[name] if c in df.columns]
        more = f" <span class='muted'>(top {limit} of {len(df):,}; all in the Excel file)</span>" if len(df) > limit else ""
        parts.append(f"<h2>{html.escape(title)}{more}</h2><table width='100%' cellspacing='0'><tr>")
        parts += [f"<th>{html.escape(_label(c))}</th>" for c in cols]
        parts.append("</tr>")
        for _, r in df.head(limit).iterrows():
            parts.append("<tr>" + "".join(
                f"<td class='{'n' if isinstance(r[c], (int, float, np.integer, np.floating)) else ''}'>"
                f"{_fmt(c, r[c])}</td>" for c in cols) + "</tr>")
        parts.append("</table>")
    parts.append("</body></html>")
    return "".join(parts)


def build_pdf(a: Analysis, path: str | Path, company: str = "") -> Path:
    """A4 PDF summary, drawn with Qt (needs a QGuiApplication, which the CLI creates)."""
    from PySide6.QtCore import QMarginsF, QSizeF  # noqa: PLC0415
    from PySide6.QtGui import QGuiApplication, QPageLayout, QPageSize, QPdfWriter, QTextDocument  # noqa: PLC0415

    if QGuiApplication.instance() is None:
        raise RuntimeError("build_pdf needs a running QGuiApplication")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = QPdfWriter(str(path))
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(12, 12, 12, 12),
                                     QPageLayout.Millimeter))
    writer.setResolution(110)
    writer.setTitle("Inventory control report")
    writer.setCreator("ReThinking MRP")
    doc = QTextDocument()
    doc.setHtml(report_html(a, company))
    rect = writer.pageLayout().paintRectPixels(writer.resolution())
    doc.setPageSize(QSizeF(rect.width(), rect.height()))
    doc.print_(writer)
    return path

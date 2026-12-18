"""Inventory control report pack: an Excel workbook and a one-file PDF summary.

Built from one Analysis, so the numbers match the app's pages. Used by the Reports page
("Run now") and by scheduled runs (`MRP.exe --report NAME`, from Windows Task Scheduler).
"""

from mrp_app.reports.builder import REPORT_SECTIONS, build_excel, build_pdf, report_frames

__all__ = ["REPORT_SECTIONS", "build_excel", "build_pdf", "report_frames"]

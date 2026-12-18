"""Windows 11 (Fluent-like) look: light surfaces, rounded cards, one accent colour."""

ACCENT = "#0f6cbd"
TEXT = "#1b1b1b"
MUTED = "#616161"

CLASS_COLORS = {
    "FAST": "#107c10",
    "SLOW": "#ca5010",
    "NON-MOVING": "#8764b8",
    "DEAD": "#a4262c",
    "NO STOCK": "#8a8886",
}

GAP_COLORS = {
    "MATCH": "#107c10",
    "QTY_DIFF": "#ca5010",
    "UOM_MISMATCH": "#986f0b",
    "MISSING_IN_WMS": "#a4262c",
    "MISSING_IN_ERP": "#8764b8",
    "NOT_IN_MASTER": "#5c2e91",
}

QSS = f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI", "Noto Sans", sans-serif; font-size: 10pt; color: {TEXT}; }}
QMainWindow, #Content {{ background: #f3f3f3; }}

#Sidebar {{ background: #ebebeb; border: none; padding: 8px 6px; }}
#Sidebar::item {{ height: 36px; padding-left: 10px; border-radius: 6px; margin: 1px 2px; }}
#Sidebar::item:hover {{ background: #e0e0e0; }}
#Sidebar::item:selected {{ background: #ffffff; color: {ACCENT}; font-weight: 600; border-left: 3px solid {ACCENT}; }}
#AppTitle {{ font-size: 13pt; font-weight: 600; padding: 14px 12px 6px 14px; background: #ebebeb; }}

#PageTitle {{ font-size: 20pt; font-weight: 600; }}
#PageSubtitle {{ color: {MUTED}; }}

#Card {{ background: #ffffff; border: 1px solid #e5e5e5; border-radius: 8px; }}
#CardTitle {{ color: {MUTED}; font-size: 9pt; }}
#CardValue {{ font-size: 18pt; font-weight: 600; }}
#CardNote {{ color: {MUTED}; font-size: 8.5pt; }}
#SectionTitle {{ font-size: 11.5pt; font-weight: 600; padding-top: 6px; }}

QTableView {{
    background: #ffffff; alternate-background-color: #fafafa; border: 1px solid #e5e5e5;
    border-radius: 8px; gridline-color: #f0f0f0; selection-background-color: #cfe4fa;
    selection-color: {TEXT};
}}
QHeaderView::section {{
    background: #ffffff; border: none; border-bottom: 1px solid #e5e5e5;
    padding: 6px 8px; font-weight: 600; color: {MUTED};
}}
QTableCornerButton::section {{ background: #ffffff; border: none; }}

QPushButton {{
    background: #ffffff; border: 1px solid #d1d1d1; border-radius: 6px; padding: 6px 14px;
}}
QPushButton:hover {{ background: #f5f5f5; }}
QPushButton#Primary {{ background: {ACCENT}; color: white; border: 1px solid {ACCENT}; }}
QPushButton#Primary:hover {{ background: #115ea3; }}

QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background: #ffffff; border: 1px solid #d1d1d1; border-bottom: 2px solid #8a8a8a;
    border-radius: 6px; padding: 5px 8px; min-height: 20px;
}}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{ border-bottom: 2px solid {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}

QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 8px 14px; border: none; color: {MUTED}; }}
QTabBar::tab:selected {{ color: {TEXT}; font-weight: 600; border-bottom: 2px solid {ACCENT}; }}

QSplitter::handle {{ background: transparent; }}
QScrollArea {{ border: none; background: transparent; }}
QStatusBar {{ background: #ebebeb; color: {MUTED}; }}
QToolTip {{ background: #ffffff; border: 1px solid #d1d1d1; padding: 4px; }}
"""

"""ReThinking brand look: champagne gold on a deep black field.

Palette and type follow branding/brand-guide.webp in this repository:
Midnight #09090A, Champagne gold #E1AB46, Warm ivory #F8F6F0, Charcoal #222225,
Arial Bold for headlines and Arial Regular for supporting text.
"""

MIDNIGHT = "#09090A"
GOLD = "#E1AB46"
IVORY = "#F8F6F0"
CHARCOAL = "#222225"

SURFACE = "#141416"  # cards and tables, between Midnight and Charcoal
SURFACE_ALT = "#18181B"
BORDER = "#2C2C30"
MUTED = "#A9A59C"  # ivory at reduced contrast for secondary text
GOLD_DARK = "#B8862F"
GOLD_SOFT = "#2A2213"  # gold tint on black, for selections

ACCENT = GOLD
TEXT = IVORY

# Status colours tuned for a black background; gold stays the brand accent.
CLASS_COLORS = {
    "FAST": "#6FCF97",
    "SLOW": GOLD,
    "NON-MOVING": "#B39DDB",
    "DEAD": "#EB5757",
    "NO STOCK": "#7A7770",
}

GAP_COLORS = {
    "MATCH": "#6FCF97",
    "QTY_DIFF": GOLD,
    "UOM_MISMATCH": "#F2C94C",
    "MISSING_IN_WMS": "#EB5757",
    "MISSING_IN_ERP": "#B39DDB",
    "NOT_IN_MASTER": "#BB6BD9",
}

STATUS_COLORS = {
    "REORDER": "#EB5757",
    "WATCH": GOLD,
    "OVERSTOCK": "#56CCF2",
    "DEAD": "#EB5757",
    "OK": "#6FCF97",
    # purchase order lines
    "LATE": "#EB5757",
    "PARTIAL": GOLD,
    "RECEIVED": "#6FCF97",
    "OPEN": "#56CCF2",
    # batches / FEFO
    "EXPIRED": "#EB5757",
    "CRITICAL": "#F2994A",
    "WARNING": GOLD,
    "NO EXPIRY": MUTED,
    "NOT FEFO": "#F2994A",
    "EXPIRED LOT ISSUED": "#EB5757",
}

ROW_ALERT = "#231314"  # faint red tint on black for REORDER rows

QSS = f"""
* {{ font-family: Arial, "Liberation Sans", "Segoe UI", sans-serif; font-size: 10pt; color: {IVORY}; }}
QMainWindow, QDialog, #Content {{ background: {MIDNIGHT}; }}
QWidget {{ background: transparent; }}
QMainWindow > QWidget, QDialog {{ background: {MIDNIGHT}; }}

/* Top gold rule, as on the brand guide */
#GoldRule {{ background: {GOLD}; min-height: 4px; max-height: 4px; }}

#SidePanel {{ background: {MIDNIGHT}; border-right: 1px solid {BORDER}; }}
#Sidebar {{ background: transparent; border: none; padding: 8px 8px; outline: 0; }}
#Sidebar::item {{ height: 38px; padding-left: 12px; border-radius: 8px; margin: 2px 0; color: {MUTED}; }}
#Sidebar::item:hover {{ background: {CHARCOAL}; color: {IVORY}; }}
#Sidebar::item:selected {{ background: {GOLD_SOFT}; color: {GOLD}; font-weight: bold; border-left: 3px solid {GOLD}; }}
#BrandName {{ font-size: 15pt; font-weight: bold; color: {IVORY}; }}
#BrandTag {{ font-size: 8pt; font-weight: bold; color: {GOLD}; letter-spacing: 2px; }}
#SideFooter {{ color: {MUTED}; font-size: 8pt; padding: 10px 16px; }}

#PageTitle {{ font-size: 22pt; font-weight: bold; color: {IVORY}; }}
#PageEyebrow {{ font-size: 8.5pt; font-weight: bold; color: {GOLD}; letter-spacing: 2px; }}
#PageSubtitle {{ color: {MUTED}; }}

#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
#Card:hover {{ border: 1px solid {GOLD_DARK}; }}
#CardTitle {{ color: {MUTED}; font-size: 8.5pt; font-weight: bold; letter-spacing: 1px; }}
#CardValue {{ font-size: 20pt; font-weight: bold; color: {IVORY}; }}
#CardNote {{ color: {MUTED}; font-size: 8.5pt; }}
#SectionTitle {{ font-size: 11.5pt; font-weight: bold; color: {IVORY}; padding-top: 6px; }}

QTableView {{
    background: {SURFACE}; alternate-background-color: {SURFACE_ALT}; border: 1px solid {BORDER};
    border-radius: 10px; gridline-color: {BORDER}; selection-background-color: {GOLD_SOFT};
    selection-color: {IVORY};
}}
QTableView::item {{ padding: 0 6px; border: none; }}
QTableView::item:selected {{ border-top: 1px solid {GOLD_DARK}; border-bottom: 1px solid {GOLD_DARK}; }}
QHeaderView {{ background: {SURFACE}; }}
QHeaderView::section {{
    background: {SURFACE}; border: none; border-bottom: 1px solid {GOLD_DARK};
    padding: 8px 8px; font-weight: bold; color: {GOLD};
}}
QTableCornerButton::section {{ background: {SURFACE}; border: none; }}

QPushButton {{
    background: {CHARCOAL}; color: {IVORY}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 16px;
}}
QPushButton:hover {{ border: 1px solid {GOLD}; }}
QPushButton#Primary {{ background: {GOLD}; color: {MIDNIGHT}; border: 1px solid {GOLD}; font-weight: bold; }}
QPushButton#Primary:hover {{ background: #ECBD63; }}

QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background: {SURFACE}; color: {IVORY}; border: 1px solid {BORDER}; border-radius: 8px;
    padding: 6px 10px; min-height: 20px; selection-background-color: {GOLD}; selection-color: {MIDNIGHT};
}}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {{ border: 1px solid {GOLD}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE}; color: {IVORY}; border: 1px solid {BORDER};
    selection-background-color: {GOLD_SOFT}; selection-color: {GOLD}; outline: 0;
}}
QCheckBox {{ color: {IVORY}; spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {MUTED}; border-radius: 4px; background: {SURFACE}; }}
QCheckBox::indicator:checked {{ background: {GOLD}; border: 1px solid {GOLD}; }}

QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; padding: 8px 16px; border: none; color: {MUTED}; }}
QTabBar::tab:selected {{ color: {GOLD}; font-weight: bold; border-bottom: 2px solid {GOLD}; }}
QTabBar::tab:hover {{ color: {IVORY}; }}

QMenuBar {{ background: {MIDNIGHT}; color: {IVORY}; }}
QMenuBar::item:selected {{ background: {CHARCOAL}; color: {GOLD}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {GOLD_SOFT}; color: {GOLD}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {CHARCOAL}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {GOLD_DARK}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: transparent; }}
QScrollArea {{ border: none; background: transparent; }}
QStatusBar {{ background: {MIDNIGHT}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QToolTip {{ background: {CHARCOAL}; color: {IVORY}; border: 1px solid {GOLD_DARK}; padding: 4px; }}
QMessageBox {{ background: {MIDNIGHT}; }}
QCompleter, QListView {{ background: {SURFACE}; color: {IVORY}; }}
"""

DANGER_QSS = """
QPushButton#Danger { color: #EB5757; border: 1px solid #EB5757; }
QPushButton#Danger:hover { background: #2a1515; }
"""
QSS += DANGER_QSS

# Arabic: letter spacing breaks the joined letters, so it is switched off.
RTL_QSS = """
#BrandTag, #PageEyebrow, #CardTitle { letter-spacing: 0px; }
#CardTitle { font-size: 9pt; }
"""

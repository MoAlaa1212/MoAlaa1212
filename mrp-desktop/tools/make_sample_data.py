"""Generate the demo ERP exports in sample_data/ (deterministic)."""

import csv
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "sample_data"
rng = random.Random(42)

ITEMS = [
    # code, description, uom, category, cost, lead, moq, multiple, base daily demand per wh
    ("RM-1001", "Steel sheet 2mm", "SHT", "Raw material", 45.0, 21, 50, 10, 6.0),
    ("RM-1002", "Aluminium rod 10mm", "M", "Raw material", 12.5, 14, 100, 50, 15.0),
    ("PK-2001", "Carton box large", "PCS", "Packaging", 1.8, 7, 500, 100, 40.0),
    ("PK-2002", "Stretch film roll", "ROLL", "Packaging", 9.0, 10, 20, 1, 2.0),
    ("SP-3001", "Bearing 6204", "PCS", "Spare part", 3.2, 30, 0, 0, 0.6),
    ("SP-3002", "V-belt A42", "PCS", "Spare part", 7.5, 30, 0, 0, 0.0),  # dead stock
    ("SP-3003", "Seal kit pump P-20", "SET", "Spare part", 55.0, 45, 0, 0, 1.0),  # stopped in June
]
STOPPED = {"SP-3003": date(2026, 6, 20)}
WAREHOUSES = {"CAI": 1.0, "ALX": 0.6}
START, END = date(2026, 6, 1), date(2026, 11, 30)


def w(name, header, rows):
    with open(OUT / name, "w", newline="", encoding="utf-8") as fh:
        cw = csv.writer(fh)
        cw.writerow(header)
        cw.writerows(rows)


w("items.csv", ["Item No", "Description", "UoM", "Category", "Unit Cost", "Lead Time Days", "MOQ", "Order Multiple"],
  [i[:8] for i in ITEMS])

SUPPLIERS = {"RM": "Delta Steel Co.", "PK": "Nile Pack", "SP": "Euro Parts GmbH"}
po_rng = random.Random(7)  # separate stream so movement quantities stay the same
po_lines, po_no = [], 7001
moves, doc = [], 1
d = START
while d <= END:
    for code, *_rest in ITEMS:
        base = _rest[-1]
        for wh, f in WAREHOUSES.items():
            if code in STOPPED and d > STOPPED[code]:
                continue
            if base and d.weekday() < 6 and rng.random() < 0.8:
                q = max(1, round(rng.gauss(base * f / 0.8, base * f * 0.4)))
                moves.append([d.strftime("%d/%m/%Y"), code, wh, q, "Sale" if code.startswith("PK") else "Consumption", f"D{doc:06}"])
                doc += 1
    if d.weekday() == 0:
        for code, *_r in ITEMS[:3]:
            moves.append([d.strftime("%d/%m/%Y"), code, "CAI", 30, "Transfer Out", f"T{doc:06}"])
            moves.append([d.strftime("%d/%m/%Y"), code, "ALX", 30, "Transfer In", f"T{doc:06}"])
            doc += 1
    if d.day == 1:
        for code, _desc, _uom, _cat, _cost, lead, *_r in ITEMS:
            po = f"PO-{po_no}"
            po_no += 1
            # Euro Parts runs late; the others are close to the item master lead time.
            actual = lead + (po_rng.randint(3, 12) if code.startswith("SP") else po_rng.randint(-2, 3))
            ordered = d - timedelta(days=actual)
            po_lines.append([po, SUPPLIERS[code[:2]], ordered.strftime("%d/%m/%Y"), code, 400, 400,
                             (ordered + timedelta(days=lead)).strftime("%d/%m/%Y"), "CAI"])
            moves.append([d.strftime("%d/%m/%Y"), code, "CAI", 400, "Purchase", f"P{doc:06}", po])
            doc += 1
    d += timedelta(days=1)
moves = [m if len(m) == 7 else m + [""] for m in moves]
# Batches: stretch film issued in Cairo in November came from lot L2609, although the
# older lot L2605 (expires sooner) was still on the shelf: FEFO violations to find.
for m in moves:
    m += ["", ""]
    if m[1] == "PK-2002" and m[2] == "CAI" and m[4] == "Sale" and m[0].endswith("/11/2026"):
        m[7], m[8] = "L2609", "30/06/2027"
# Who used it: production and maintenance cost centers with work orders, customers
# with sales orders. Separate random stream so quantities stay the same.
dim_rng = random.Random(11)
CUSTOMERS = ["Cairo Foods", "Delta Retail", "Alex Trading", "Red Sea Hotels"]
for m in moves:
    m += ["", "", "", "", ""]
    if m[4] == "Consumption":
        month = int(m[0][3:5])
        if m[1].startswith("SP"):
            m[9], m[10], m[11] = "CC-200 Maintenance", "Maintenance", f"WO-M{month:02}{dim_rng.randint(1, 3)}"
        else:
            m[9], m[10], m[11] = "CC-100 Production", "Production", f"WO-P{month:02}{dim_rng.randint(1, 4)}"
    elif m[4] == "Sale":
        m[9], m[10] = "CC-300 Sales", "Sales"
        m[13] = dim_rng.choice(CUSTOMERS)
        m[12] = f"SO-{m[0][3:5]}{CUSTOMERS.index(m[13]) + 1}"
w("movements.csv", ["Posting Date", "Item No", "Location", "Quantity", "Entry Type", "Document No", "PO No",
                    "Lot", "Expiry Date", "Cost Center", "Request Dep.", "WO", "SO", "Customer"], moves)

w("on_hand.csv", ["Item No", "Location", "Brand", "Inventory", "As Of"], [
    ["RM-1001", "CAI", "Ezz Steel", 60, "30/11/2026"], ["RM-1001", "CAI", "ArcelorMittal", 30, "30/11/2026"],
    ["RM-1001", "ALX", "Ezz Steel", 40, "30/11/2026"],
    ["RM-1002", "CAI", "Egyptalum", 1200, "30/11/2026"], ["RM-1002", "ALX", "Egyptalum", 150, "30/11/2026"],
    ["PK-2001", "CAI", "Nile Pack", 350, "30/11/2026"], ["PK-2001", "ALX", "Nile Pack", 9000, "30/11/2026"],
    ["PK-2002", "CAI", "Nile Pack", 25, "30/11/2026"], ["PK-2002", "ALX", "Nile Pack", 30, "30/11/2026"],
    ["SP-3001", "CAI", "Bosch", 400, "30/11/2026"], ["SP-3001", "ALX", "SKF", 6, "30/11/2026"],
    ["SP-3002", "CAI", "Bosch", 35, "30/11/2026"], ["SP-3003", "CAI", "Bosch", 60, "30/11/2026"],
])

# WMS snapshot: bin-level, its own site codes (mapped by warehouse_aliases), with
# deliberate gaps against the ERP stock above.
WMS = [
    ["RM-1001", "WH-CAIRO", "A-01-01", "L2611", "SHT", 60, "30/11/2026"],
    ["RM-1001", "WH-CAIRO", "A-01-02", "L2611", "SHT", 30, "30/11/2026"],   # 90 = match
    ["RM-1001", "WH-ALEX", "B-02-01", "L2610", "SHT", 38, "30/11/2026"],    # ERP 40
    ["RM-1002", "WH-CAIRO", "A-03-01", "", "M", 1200, "30/11/2026"],
    ["RM-1002", "WH-ALEX", "B-01-04", "", "M", 150, "30/11/2026"],
    ["PK-2001", "WH-CAIRO", "C-01-01", "", "PCS", 350, "30/11/2026"],
    ["PK-2001", "WH-ALEX", "C-05-01", "", "PCS", 5000, "30/11/2026"],
    ["PK-2001", "WH-ALEX", "C-05-02", "", "PCS", 3950, "30/11/2026"],     # 8,950 vs ERP 9,000
    ["PK-2002", "WH-CAIRO", "D-01-01", "L2605", "ROLL", 10, "30/11/2026", "20/12/2026"],
    ["PK-2002", "WH-CAIRO", "D-01-02", "L2609", "ROLL", 15, "30/11/2026", "30/06/2027"],
    ["PK-2002", "WH-ALEX", "D-02-01", "", "ROLL", 30, "30/11/2026"],
    ["SP-3001", "WH-CAIRO", "E-01-01", "", "PCS", 400, "30/11/2026"],
    ["SP-3001", "WH-ALEX", "E-02-01", "", "BOX", 6, "30/11/2026"],        # unit mismatch
    # SP-3002 (35 in ERP, CAI) is missing in the WMS
    ["SP-3003", "WH-CAIRO", "E-03-01", "S2501", "SET", 20, "30/11/2026", "15/11/2026"],  # expired
    ["SP-3003", "WH-CAIRO", "E-03-02", "S2602", "SET", 40, "30/11/2026", "01/03/2027"],  # slow: at risk
    ["SP-3003", "WH-ALEX", "E-04-01", "S2501", "SET", 4, "30/11/2026", "15/11/2026"],    # not in ERP at ALX
    ["RM-9999", "WH-CAIRO", "Z-99-99", "", "PCS", 12, "30/11/2026"],      # unknown item
]
w("wms_stock.csv", ["SKU", "Site", "Bin", "Lot", "UoM", "Qty On Hand", "Snapshot Date", "Expiry Date"],
  [r if len(r) == 8 else r + [""] for r in WMS])
w("open_orders.csv", ["Item No", "Location", "Outstanding Qty", "Expected Receipt Date", "PO No", "Vendor"], [
    ["RM-1001", "CAI", 100, "15/12/2026", "PO-7781", "Delta Steel Co."],
])
# PO lines (Odoo-style purchase line export): no receipt date, so receipts are matched
# from the movement log by PO number. Plus one open PO that is already late.
po_lines.append(["PO-7781", "Delta Steel Co.", "20/11/2026", "RM-1001", 100, 0, "15/12/2026", "CAI"])
po_lines.append(["PO-7702", "Euro Parts GmbH", "01/10/2026", "SP-3001", 50, 0, "31/10/2026", "CAI"])
w("purchase_orders.csv", ["Order Reference", "Vendor", "Order Date", "Product", "Quantity", "Received Qty",
                          "Expected Arrival", "Warehouse"], po_lines)
print("written to", OUT)

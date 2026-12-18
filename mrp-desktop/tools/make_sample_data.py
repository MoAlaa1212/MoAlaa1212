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
]
WAREHOUSES = {"CAI": 1.0, "ALX": 0.6}
START, END = date(2026, 6, 1), date(2026, 11, 30)


def w(name, header, rows):
    with open(OUT / name, "w", newline="", encoding="utf-8") as fh:
        cw = csv.writer(fh)
        cw.writerow(header)
        cw.writerows(rows)


w("items.csv", ["Item No", "Description", "UoM", "Category", "Unit Cost", "Lead Time Days", "MOQ", "Order Multiple"],
  [i[:8] for i in ITEMS])

moves, doc = [], 1
d = START
while d <= END:
    for code, *_rest in ITEMS:
        base = _rest[-1]
        for wh, f in WAREHOUSES.items():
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
        for code, *_r in ITEMS:
            moves.append([d.strftime("%d/%m/%Y"), code, "CAI", 400, "Purchase", f"P{doc:06}"])
            doc += 1
    d += timedelta(days=1)
w("movements.csv", ["Posting Date", "Item No", "Location", "Quantity", "Entry Type", "Document No"], moves)

w("on_hand.csv", ["Item No", "Location", "Inventory", "As Of"], [
    ["RM-1001", "CAI", 90, "30/11/2026"], ["RM-1001", "ALX", 40, "30/11/2026"],
    ["RM-1002", "CAI", 1200, "30/11/2026"], ["RM-1002", "ALX", 150, "30/11/2026"],
    ["PK-2001", "CAI", 350, "30/11/2026"], ["PK-2001", "ALX", 9000, "30/11/2026"],
    ["PK-2002", "CAI", 25, "30/11/2026"], ["PK-2002", "ALX", 30, "30/11/2026"],
    ["SP-3001", "CAI", 400, "30/11/2026"], ["SP-3001", "ALX", 6, "30/11/2026"],
    ["SP-3002", "CAI", 35, "30/11/2026"],
])
w("open_orders.csv", ["Item No", "Location", "Outstanding Qty", "Expected Receipt Date", "PO No"], [
    ["RM-1001", "CAI", 100, "15/12/2026", "PO-7781"],
])
print("written to", OUT)

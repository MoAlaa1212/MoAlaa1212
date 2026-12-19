"""Guess column mappings, header rows and movement types from real ERP/WMS files.

ERP exports rarely match a fixed layout: headers differ per ERP and language, reports
often start with title rows, and movement codes vary. These helpers make a best guess
that the user then confirms in the column-mapping dialog.
"""

from __future__ import annotations

import re
import unicodedata

import pandas as pd

from mrp_app.domain.schema import TABLES, MovementType

# Canonical column -> words that commonly name it in ERP/WMS exports (English + Arabic).
SYNONYMS: dict[str, list[str]] = {
    "item_code": [
        "item code", "item no", "item number", "itemcode", "item id", "product code", "internal reference",
        "product internal reference", "default code", "sku", "material number", "part number", "part no",
        "stock code", "كود الصنف", "رقم الصنف", "رمز الصنف", "رقم المادة",
        "code", "item", "material", "product", "part", "article", "no", "كود", "الصنف",
    ],
    "description": [
        "description", "item description", "item description name", "item name", "product name",
        "product display name", "name", "product", "material description",
        "desc", "item description name", "اسم الصنف", "أسم الصنف", "الوصف", "وصف الصنف", "البيان",
    ],
    "warehouse": [
        "warehouse", "warehouse code", "wh", "whse", "w h", "site", "store", "plant", "branch", "depot",
        "المخزن", "المستودع", "كود المخزن", "الفرع",
        "storage location", "location code", "location", "الموقع",
    ],
    "quantity": [
        "quantity", "qty", "qty on hand", "quantity on hand", "on hand", "inventoried quantity",
        "quantity done", "available quantity", "inventory", "stock", "remaining quantity",
        "outstanding qty", "outstanding quantity", "qty to receive", "balance", "done", "amount",
        "الكمية", "الكمية المتاحة", "كمية", "الرصيد", "رصيد",
    ],
    "qty_in": ["add", "added", "in", "qty in", "quantity in", "receipt qty", "received", "receipts", "المضاف", "وارد", "الوارد", "اضافة", "إضافة"],
    "qty_out": ["issue", "issued", "out", "qty out", "quantity out", "issue qty", "issues", "المنصرف", "صادر", "الصادر", "منصرف"],
    "date": [
        "date", "posting date", "document date", "transaction date", "trans date", "movement date",
        "entry date", "التاريخ", "تاريخ الحركة", "تاريخ", "تاريخ الترحيل",
    ],
    "movement_type": [
        "entry type", "movement type", "mvt type", "move type", "transaction type", "trans type", "type", "doc type",
        "document type", "source type", "نوع الحركة", "النوع", "نوع المستند",
    ],
    "reference": [
        "document no", "document number", "doc no", "رقم الاذن", "رقم الإذن", "reference", "ref", "voucher", "voucher no",
        "رقم المستند", "المرجع", "رقم السند",
    ],
    "unit_cost": ["unit cost", "product cost", "cost", "standard cost", "average cost", "avg cost", "price", "unit price", "التكلفة", "سعر التكلفة", "متوسط التكلفة"],
    "lead_time_days": ["lead time", "lead time days", "lead time calculation", "delivery time", "مدة التوريد", "زمن التوريد"],
    "moq": ["moq", "minimum order", "minimum order quantity", "min order qty", "الحد الأدنى للطلب"],
    "order_multiple": ["order multiple", "order multiple qty", "pack size", "rounding", "مضاعف الطلب"],
    "service_level": ["service level", "مستوى الخدمة"],
    "uom": ["uom", "unit", "unit of measure", "base unit of measure", "unit code", "الوحدة", "وحدة القياس"],
    "brand": ["brand", "brand name", "make", "manufacturer", "maker", "البراند", "الماركة", "العلامة التجارية", "الشركة المصنعة"],
    "category": ["category", "item category", "group", "item group", "product group", "family", "الفئة", "المجموعة", "التصنيف"],
    "snapshot_date": ["as of", "as of date", "snapshot date", "stock date", "count date", "date"],
    "due_date": ["expected receipt date", "due date", "delivery date", "promised date", "expected date", "expected arrival",
                 "scheduled date", "date planned", "planned date", "تاريخ الاستلام المتوقع", "تاريخ التسليم"],
    "location": ["bin", "bin code", "location", "slot", "موقع التخزين", "storage bin", "rack", "الرف", "الموقع"],
    "po_number": [
        "po number", "po no", "po num", "po", "purchase order", "purchase order no", "order reference",
        "po reference", "source document", "أمر التوريد", "امر التوريد", "رقم أمر الشراء", "أمر الشراء", "امر الشراء",
    ],
    "supplier": ["supplier", "vendor", "supplier name", "vendor name", "partner", "المورد", "اسم المورد"],
    "customer": ["customer", "client", "customer name", "العميل", "اسم العميل"],
    "cost_center": ["cost center", "cost centre", "cost center code", "مراكز التكلفة", "مركز التكلفة"],
    "department": ["request dep", "request dept", "requesting department", "request department", "department",
                   "القسم الطالب", "القسم", "الإدارة"],
    "work_order": ["wo", "wo no", "work order", "production order", "manufacturing order", "mo",
                   "امر العمل", "أمر العمل", "أمر الشغل", "امر الشغل", "أمر الإنتاج"],
    "sales_order": ["so", "so no", "sales order", "sale order", "أمر البيع", "امر البيع"],
    "production_date": ["production date", "manufacturing date", "mfg date", "manufacture date",
                        "تاريخ الانتاج", "تاريخ الإنتاج"],
    "expiry_date": ["expire date", "expiry date", "expiration date", "exp date", "best before", "use by",
                    "removal date", "تاريخ انتهاء الصلاحية", "تاريخ الصلاحية", "تاريخ الانتهاء"],
    "order_date": ["order date", "po date", "date order", "order deadline", "creation date", "confirmation date",
                   "تاريخ الطلب", "تاريخ أمر التوريد", "تاريخ أمر الشراء"],
    "receipt_date": ["receipt date", "received date", "date received", "effective date", "date done", "arrival date",
                     "actual receipt date", "تاريخ الاستلام", "تاريخ الوصول"],
    "received_qty": ["received qty", "qty received", "received quantity", "quantity received", "الكمية المستلمة"],
    "lot": ["lot", "lot no", "batch", "batch no", "shipment batch number", "رقم الباتش للشحنة", "serial", "التشغيلة", "رقم التشغيلة", "الدفعة"],
}

# Source/destination location columns (Odoo-style move exports have no movement type).
FROM_LOCATION = ["from", "source location", "location from", "from location", "من", "من موقع", "الموقع المصدر"]
TO_LOCATION = ["to", "destination location", "location to", "to location", "dest location", "إلى", "الى", "الموقع الوجهة"]

# Location names that are outside the company's own stock (Odoo virtual/partner locations).
EXTERNAL_LOCATION_WORDS = {
    "customer": "customer", "customers": "customer", "vendor": "vendor", "vendors": "vendor",
    "supplier": "vendor", "suppliers": "vendor", "production": "production",
    "inventory adjustment": "adjustment", "inventory loss": "adjustment", "scrap": "adjustment",
    "virtual": "adjustment", "partner": "partner", "transit": "transit",
}


def find_column(headers: list[str], synonyms: list[str], exclude: set[str] = frozenset()) -> str | None:
    for syn in synonyms:
        for h in headers:
            if h not in exclude and normalise(syn) in header_variants(h):
                return h
    return None


def location_kind(name: object) -> str:
    """'internal' for the company's own stock locations, else customer/vendor/production/adjustment."""
    n = normalise(name)
    if not n or n == "nan":
        return "unknown"
    for word, kind in EXTERNAL_LOCATION_WORDS.items():
        if n.startswith(word) or f" {word}" in f" {n}":
            if kind == "partner":
                return "customer" if "customer" in n else "vendor" if ("vendor" in n or "supplier" in n) else "adjustment"
            return kind
    return "internal"


def warehouse_of(location: object) -> str:
    """'WH/Stock/Shelf 1' -> 'WH'. Locations without '/' are returned unchanged."""
    s = str(location).strip()
    return s.split("/")[0].strip() if "/" in s else s


# Words that must not be used for a field in a given table (e.g. a running balance
# column in a movement log is not the movement quantity).
EXCLUDE: dict[str, dict[str, set[str]]] = {
    "movements": {"quantity": {"balance", "balance qty", "الرصيد", "الرصيد المتبقي", "رصيد"}},
}


def header_variants(header: object) -> list[str]:
    """Normalised forms of a header: whole text and each line (bilingual headers)."""
    lines = [normalise(x) for x in re.split(r"[\r\n]+", str(header)) if x.strip()]
    whole = normalise(header)
    return [whole] + [ln for ln in lines if ln != whole]


# Keywords that decide a movement code's type (checked in this order).
MOVEMENT_KEYWORDS: list[tuple[str, list[str]]] = [
    (MovementType.RETURN.value, ["sales return", "return", "مرتجع", "مردود"]),
    (MovementType.TRANSFER_OUT.value, ["transfer out", "trf out", "transfer shipment", "issue transfer", "تحويل صادر", "تحويل من"]),
    (MovementType.TRANSFER_IN.value, ["transfer in", "trf in", "transfer receipt", "receipt transfer", "تحويل وارد", "تحويل الى", "تحويل إلى"]),
    (MovementType.ADJUSTMENT.value, ["adjust", "adjmt", "count", "write off", "scrap", "تسوية", "جرد", "إهلاك", "هالك"]),
    ("transfer", ["transfer", "تحويل", "نقل"]),  # direction decided by the quantity sign
    (MovementType.ISSUE.value, ["sale", "sales", "consum", "issue", "shipment", "delivery", "dispatch", "goods issue", "صرف", "مبيعات", "بيع", "استهلاك"]),
    (MovementType.RECEIPT.value, ["purchase", "receipt", "receive", "grn", "output", "production", "goods receipt", "استلام", "شراء", "مشتريات", "توريد", "وارد", "انتاج", "إنتاج"]),
]


def normalise(text: object) -> str:
    s = unicodedata.normalize("NFKC", str(text)).strip().lower()
    s = re.sub(r"[_\-./#:()\[\]]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def guess_mapping(headers: list[str], table: str, preset: dict[str, str] | None = None) -> dict[str, str]:
    """Return canonical column -> file header for every column we can match."""
    spec = TABLES[table]
    variants = {h: header_variants(h) for h in headers}
    used: set[str] = set()
    out: dict[str, str] = {}
    excluded = EXCLUDE.get(table, {})

    def take(canon: str, h: str) -> None:
        out[canon] = h
        used.add(h)

    # 1. Columns named exactly as the preset/profile or canonical name.
    for canon in spec.columns:
        for cand in ((preset or {}).get(canon), canon):
            if not cand:
                continue
            hit = next((h for h in headers if h not in used and normalise(cand) in variants[h]), None)
            if hit:
                take(canon, hit)
                break
    # 2. Exact synonym matches (whole header or one of its lines), 3. synonym contained.
    for exact in (True, False):
        for canon in spec.columns:
            if canon in out:
                continue
            bad = {normalise(w) for w in excluded.get(canon, set())}
            # Synonyms are listed most specific first ("Product Code" before "Product").
            for syn in SYNONYMS.get(canon, []):
                sn = normalise(syn)
                hit = None
                for h in headers:
                    if h in used or any(v in bad for v in variants[h]):
                        continue
                    if exact and sn in variants[h]:
                        hit = h
                    elif not exact and len(sn) > 3 and any(sn in v for v in variants[h]):
                        hit = h
                    if hit:
                        break
                if hit:
                    take(canon, hit)
                    break
    return out


def header_score(values: list[object], table: str) -> int:
    """How many cells in a row look like column headers for this table."""
    words = {normalise(s) for c in TABLES[table].columns for s in SYNONYMS.get(c, []) + [c]}
    cells = [header_variants(v) for v in values if isinstance(v, str) and v.strip()]
    return sum(1 for c in cells if any(x in words for x in c))


def find_header_row(raw: pd.DataFrame, table: str, preset: dict[str, str] | None = None, scan: int = 30) -> int:
    """Index of the row that holds the column headers (reports often have title rows first)."""
    preset_words = {normalise(v) for v in (preset or {}).values()}
    best, best_score = 0, -1
    for i in range(min(scan, len(raw))):
        row = raw.iloc[i].tolist()
        filled = [v for v in row if isinstance(v, str) and v.strip()]
        if len(filled) < 2:
            continue
        score = header_score(row, table) * 2 + sum(1 for v in filled if normalise(v) in preset_words) * 3
        if score > best_score:
            best, best_score = i, score
    return best


def guess_movement_type(code: object) -> str | None:
    c = normalise(code)
    if not c or c == "nan":
        return None
    if c in {m.value for m in MovementType}:
        return c
    for mtype, words in MOVEMENT_KEYWORDS:
        if any(normalise(w) in c for w in words):
            return mtype
    return None

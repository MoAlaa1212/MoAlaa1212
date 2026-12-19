"""Interface language: English (default) or Arabic, right to left.

`tr(text)` returns the Arabic for an English interface string when Arabic is on, and
the text unchanged otherwise or when there is no translation. Notes built from numbers
("on order 100 · 2 warehouse(s)") are matched by the patterns at the end. Data (item
codes, descriptions, warehouse names) is never translated.

The choice is saved in settings.json in the app folder and applied at start-up.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

LANGUAGES = {"en": "English", "ar": "العربية"}
_lang = "en"


def set_language(code: str) -> None:
    global _lang
    _lang = code if code in LANGUAGES else "en"


def language() -> str:
    return _lang


def is_rtl() -> bool:
    return _lang == "ar"


def load_language(path: Path) -> str:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("language", "en")
    except (OSError, ValueError, AttributeError):
        return "en"


def save_language(path: Path, code: str) -> None:
    data = {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    data["language"] = code
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def tr(text: str) -> str:
    if _lang != "ar" or not isinstance(text, str) or not text:
        return text
    hit = AR.get(text) or AR.get(text.strip())
    if hit:
        return hit
    # "Status: all" style filter labels
    if text.endswith(": all"):
        return f"{tr(text[:-5])}: الكل"
    for pattern, template in PATTERNS:
        m = pattern.fullmatch(text)
        if m:
            return template.format(*[tr(g) if g and not _numeric(g) else g for g in m.groups()])
    if " · " in text:  # notes joined with a middle dot: translate each part
        parts = text.split(" · ")
        out = [tr(p) for p in parts]
        if out != parts:
            return " · ".join(out)
    return text


def _numeric(s: str) -> bool:
    return bool(re.fullmatch(r"[-+0-9.,%×∞ KM]+", s))


AR: dict[str, str] = {
    # --- navigation and pages ---
    "Dashboard": "لوحة المتابعة", "Items": "الأصناف", "Item 360": "الصنف 360", "Forecast": "التنبؤ بالطلب",
    "Replenishment": "إعادة الطلب", "Suppliers & lead time": "الموردون ومدة التوريد",
    "Stock health": "صحة المخزون", "Expiry & batches": "الصلاحية والتشغيلات", "Consumption": "الاستهلاك",
    "WMS vs ERP": "مطابقة WMS مع ERP", "Reports": "التقارير", "Data": "البيانات", "Settings": "الإعدادات",
    "RETHINKING  ·  MRP ANALYZER": "ريثينكينج  ·  محلل MRP", "MRP ANALYZER": "محلل MRP",
    "v0.5.1  ·  reads ERP exports, never writes": "v0.5.1  ·  يقرأ ملفات ERP ولا يكتب فيها",
    "Find item by code or description  (Ctrl+F)": "ابحث عن صنف بالكود أو الوصف  (Ctrl+F)",
    "Search…": "بحث…",
    # subtitles
    "Inventory health at a glance. Click a card to see the items behind it.":
        "صحة المخزون في لمحة. اضغط على أي بطاقة لعرض الأصناف وراءها.",
    "Every item with its movement class, ABC/XYZ, lead time, cover, reorder status and WMS gaps in one row. "
    "Double-click an item for Item 360.":
        "كل صنف في سطر واحد: فئة الحركة وABC/XYZ ومدة التوريد والتغطية وحالة إعادة الطلب وفروقات WMS. "
        "انقر مرتين على الصنف لفتح الصنف 360.",
    "One item across every module: stock, demand, lead time, classes, replenishment and WMS.":
        "صنف واحد عبر كل الوحدات: المخزون والطلب ومدة التوريد والفئات وإعادة الطلب وWMS.",
    "Demand forecast per item from its monthly history: seasonal when there are two years of data, trend when "
    "demand is rising or falling, otherwise the average. Reorder points plan on this forecast (switch it off in "
    "Settings). Double-click an item for Item 360.":
        "تنبؤ الطلب لكل صنف من تاريخه الشهري: موسمي عند توفر سنتين من البيانات، واتجاه عند صعود أو هبوط الطلب، "
        "وإلا المتوسط. نقاط إعادة الطلب تُحسب على هذا التنبؤ (يمكن إيقافه من الإعدادات). انقر مرتين على الصنف لفتح الصنف 360.",
    "Reorder points, safety stock and suggested order quantities (MOQ and multiples applied). Check transfers "
    "before buying.":
        "نقاط إعادة الطلب ومخزون الأمان والكميات المقترحة (مع الحد الأدنى ومضاعفات الطلب). راجع التحويلات قبل الشراء.",
    "Real lead time from purchase order dates to receipts, on-time delivery and late open POs. Once an item has "
    "enough receipts, replenishment plans on its measured lead time and adds its spread to safety stock. Import "
    "'Purchase order lines' on the Data page.":
        "مدة التوريد الفعلية من تاريخ أمر الشراء حتى الاستلام، والالتزام بالمواعيد، وأوامر الشراء المتأخرة. عند توفر "
        "استلامات كافية للصنف تُستخدم مدته المقاسة وتشتتها في مخزون الأمان. استورد \"سطور أوامر الشراء\" من صفحة البيانات.",
    "Fast, slow, non-moving and dead stock with the value tied up in each. Thresholds are on the Settings page.":
        "المخزون سريع وبطيء الحركة والراكد والميت مع القيمة المحبوسة في كل منها. الحدود في صفحة الإعدادات.",
    "Stock per batch with its expiry date, used first-expired-first-out at each warehouse's demand. Value at risk "
    "is what won't be used before it expires. FEFO alerts list issues taken from a newer batch while an older one "
    "was still in stock. Thresholds are on Settings.":
        "المخزون لكل تشغيلة بتاريخ صلاحيتها، يُصرف الأقرب انتهاءً أولاً حسب طلب كل مخزن. القيمة المعرضة للخطر هي ما لن "
        "يُستخدم قبل انتهاء صلاحيته. تنبيهات FEFO تعرض الصرف من تشغيلة أحدث مع وجود تشغيلة أقدم. الحدود في الإعدادات.",
    "Demand per warehouse (issues + transfers out − returns) and company-wide (issues − returns; internal "
    "transfers excluded), and who consumed it: cost center, department, work order, sales order or customer.":
        "الطلب لكل مخزن (المنصرف + التحويلات الصادرة − المرتجعات) وعلى مستوى الشركة (المنصرف − المرتجعات، بدون "
        "التحويلات الداخلية)، ومن استهلكه: مركز التكلفة أو القسم أو أمر العمل أو أمر البيع أو العميل.",
    "Stock in the warehouse management system matched against ERP stock, by item and warehouse. Every line that "
    "differs is listed with its gap type and value.":
        "مخزون نظام إدارة المستودعات مطابقاً مع مخزون ERP لكل صنف ومخزن. كل سطر مختلف يظهر بنوع الفرق وقيمته.",
    "The inventory control pack: an Excel workbook with every list, and a PDF summary to share. Run it now, or "
    "schedule it with Windows Task Scheduler (it runs while you are signed in, even with the app closed).":
        "حزمة رقابة المخزون: ملف Excel بكل القوائم وملخص PDF للمشاركة. شغّلها الآن أو جدولها عبر مُجدول مهام ويندوز "
        "(تعمل أثناء تسجيل دخولك حتى والتطبيق مغلق).",
    "Import exports from your ERP and WMS (CSV or Excel). Column names are matched by the mapping profile. The ERP "
    "itself is never changed.":
        "استورد ملفات التصدير من ERP وWMS (CSV أو Excel). تتم مطابقة الأعمدة بملف الربط. لا يتم تعديل ERP أبداً.",
    "Defaults used when the item master has no value. Item-level lead time, service level, MOQ and order multiple "
    "always win.":
        "القيم الافتراضية عند عدم وجود قيمة في بيانات الصنف. قيم الصنف لمدة التوريد ومستوى الخدمة والحد الأدنى ومضاعف الطلب لها الأولوية.",
    # --- cards ---
    "LINES TO REORDER": "سطور تحتاج إعادة طلب", "TRANSFER BEFORE BUYING": "تحويل قبل الشراء",
    "STOCK VALUE": "قيمة المخزون", "Stock value": "قيمة المخزون", "FAST-MOVING STOCK": "مخزون سريع الحركة",
    "SLOW-MOVING STOCK": "مخزون بطيء الحركة", "NON-MOVING + DEAD STOCK": "مخزون راكد + ميت",
    "WMS MATCH RATE": "نسبة مطابقة WMS", "WMS VS ERP GAPS": "فروقات WMS مع ERP",
    "On hand (all warehouses)": "الرصيد (كل المخازن)", "Average demand / day": "متوسط الطلب / يوم",
    "Days of cover": "أيام التغطية", "Lead time": "مدة التوريد", "Movement class": "فئة الحركة",
    "Forecast demand, next month": "الطلب المتوقع الشهر القادم", "Next 3 months": "الأشهر الثلاثة القادمة",
    "Items trending up": "أصناف طلبها في صعود", "Items trending down": "أصناف طلبها في هبوط",
    "Average lead time": "متوسط مدة التوريد", "On-time delivery": "التسليم في الموعد",
    "Late open PO lines": "سطور أوامر شراء متأخرة", "Items on measured lead time": "أصناف بمدة توريد مقاسة",
    "Expired stock": "مخزون منتهي الصلاحية", "Expiring soon": "قريب الانتهاء",
    "Value at risk (FEFO)": "القيمة المعرضة للخطر (FEFO)", "FEFO alerts": "تنبيهات FEFO",
    "Fast": "سريع", "Slow": "بطيء", "Non-Moving": "راكد", "Dead": "ميت",
    "ERP STOCK ON HAND": "رصيد ERP", "ITEM MASTER": "بيانات الأصناف", "STOCK MOVEMENTS": "حركات المخزون",
    "OPEN PURCHASE ORDERS": "أوامر الشراء المفتوحة", "PURCHASE ORDER LINES": "سطور أوامر الشراء",
    "WMS STOCK": "مخزون WMS", "Stock movements": "حركات المخزون", "ERP stock on hand": "رصيد ERP",
    "Item master": "بيانات الأصناف", "Open purchase orders": "أوامر الشراء المفتوحة",
    "Purchase order lines": "سطور أوامر الشراء", "WMS stock": "مخزون WMS",
    "Stock movements (item ledger)": "حركات المخزون (دفتر الصنف)",
    "Purchase order lines (history)": "سطور أوامر الشراء (التاريخ)", "WMS stock (bins / lots)": "مخزون WMS (مواقع / تشغيلات)",
    # --- labels, buttons, tabs ---
    "Level:": "المستوى:", "Item:": "الصنف:", "Group by:": "التجميع حسب:", "Import as:": "استيراد كـ:",
    "Per warehouse": "لكل مخزن", "Company-wide": "على مستوى الشركة",
    "Import files…": "استيراد ملفات…", "Load mapping profile…": "تحميل ملف الربط…", "Import history": "سجل الاستيراد",
    "Apply and recalculate": "تطبيق وإعادة الحساب", "Apply tolerance": "تطبيق السماحية",
    "Treat as matched if difference ≤": "اعتبره مطابقاً إذا كان الفرق ≤", "units or ≤": "وحدة أو ≤",
    "By warehouse": "حسب المخزن", "Movements": "الحركات", "Open POs": "أوامر الشراء المفتوحة", "PO history": "تاريخ أوامر الشراء",
    "Batches": "التشغيلات", "Transfers": "التحويلات", "At risk": "معرض للخطر", "By item": "حسب الصنف",
    "By cost center / order": "حسب مركز التكلفة / الأمر", "Month by month": "شهر بشهر",
    "Items per group (double-click a group above)": "الأصناف لكل مجموعة (انقر مرتين على مجموعة بالأعلى)",
    "Supplier scorecard": "تقييم الموردين", "Lead time by item": "مدة التوريد لكل صنف", "PO lines": "سطور أوامر الشراء",
    "Transfer before buying": "تحويل قبل الشراء",
    "Action list: reorder now (double-click an item for its full picture)":
        "قائمة العمل: أعد الطلب الآن (انقر مرتين على الصنف لعرض الصورة كاملة)",
    "Stock value by movement class": "قيمة المخزون حسب فئة الحركة", "WMS vs ERP lines by result": "سطور المطابقة حسب النتيجة",
    "Monthly consumption (gold) and forecast (grey)": "الاستهلاك الشهري (ذهبي) والتنبؤ (رمادي)",
    "No WMS snapshot imported yet. Use Data → Import as “WMS stock”.":
        "لم يتم استيراد مخزون WMS بعد. استخدم البيانات ← استيراد كـ \"مخزون WMS\".",
    "Movement classes": "فئات الحركة", "Supplier lead time": "مدة توريد الموردين", "Expiry": "الصلاحية",
    "Default lead time (days)": "مدة التوريد الافتراضية (أيام)", "Default service level (%)": "مستوى الخدمة الافتراضي (%)",
    "Review period (days)": "فترة المراجعة (أيام)", "Overstock above (days of cover)": "زيادة مخزون فوق (أيام تغطية)",
    "Fast if turnover ≥ (×/year)": "سريع إذا كان الدوران ≥ (مرة/سنة)",
    "Non-moving after (days without demand)": "راكد بعد (أيام بدون طلب)", "Dead after (days without demand)": "ميت بعد (أيام بدون طلب)",
    "X (steady) if CV ≤": "X (مستقر) إذا كان معامل الاختلاف ≤", "Y (variable) if CV ≤": "Y (متغير) إذا كان معامل الاختلاف ≤",
    "Forecast horizon (months)": "أفق التنبؤ (أشهر)", "Trend needs at least (months)": "الاتجاه يحتاج على الأقل (أشهر)",
    "Seasonality needs at least (months)": "الموسمية تحتاج على الأقل (أشهر)",
    "Plan reorder points on the forecast": "احسب نقاط إعادة الطلب على التنبؤ",
    "Plan on measured supplier lead time": "استخدم مدة التوريد المقاسة للمورد",
    "Use measured lead time after (receipts)": "استخدم المدة المقاسة بعد (استلامات)",
    "On time if late by at most (days)": "في الموعد إذا تأخر بحد أقصى (أيام)",
    "Expiring soon within (days)": "قريب الانتهاء خلال (أيام)", "Warning within (days)": "تحذير خلال (أيام)",
    "Report": "التقرير", "Name": "الاسم", "Company": "الشركة", "Repeat": "التكرار", "Weekday": "يوم الأسبوع",
    "Day of month": "يوم الشهر", "Time": "الوقت", "Save to folder": "حفظ في المجلد", "Browse": "استعراض",
    "Excel workbook (every list)": "ملف Excel (كل القوائم)", "PDF summary": "ملخص PDF", "Keep newest": "الاحتفاظ بأحدث",
    "Run now": "تشغيل الآن", "Save and schedule": "حفظ وجدولة", "Delete schedule": "حذف الجدولة",
    "Scheduled reports (click one to edit)": "التقارير المجدولة (اضغط على تقرير لتعديله)",
    "shown on the report (optional)": "يظهر على التقرير (اختياري)",
    "Every day": "كل يوم", "Every week": "كل أسبوع", "Every month": "كل شهر",
    "Mon": "الاثنين", "Tue": "الثلاثاء", "Wed": "الأربعاء", "Thu": "الخميس", "Fri": "الجمعة", "Sat": "السبت", "Sun": "الأحد",
    "Cost center": "مركز التكلفة", "Requesting department": "القسم الطالب", "Work order": "أمر العمل",
    "Sales order": "أمر البيع", "Customer": "العميل",
    "&File": "&ملف", "Open workspace…": "فتح مساحة عمل…", "Database connection…": "الاتصال بقاعدة البيانات…",
    "Export this page to Excel…": "تصدير هذه الصفحة إلى Excel…", "Quit": "خروج", "Language": "اللغة",
    "rows": "سطر",
    # --- status values (badges) ---
    "REORDER": "أعد الطلب", "WATCH": "راقب", "OVERSTOCK": "زيادة مخزون", "DEAD": "ميت", "OK": "سليم",
    "FAST": "سريع", "SLOW": "بطيء", "NON-MOVING": "راكد", "NO STOCK": "لا مخزون",
    "MATCH": "مطابق", "MATCHED": "مطابق", "Matched": "مطابق", "QTY_DIFF": "فرق كمية", "UOM_MISMATCH": "اختلاف وحدة",
    "MISSING_IN_WMS": "غير موجود في WMS", "MISSING_IN_ERP": "غير موجود في ERP", "NOT_IN_MASTER": "ليس في بيانات الأصناف",
    "QUANTITY DIFFERS": "الكمية مختلفة", "UNIT MISMATCH": "اختلاف الوحدة", "MISSING IN WMS": "غير موجود في WMS",
    "MISSING IN ERP": "غير موجود في ERP", "NOT IN ITEM MASTER": "ليس في بيانات الأصناف",
    "LATE": "متأخر", "PARTIAL": "جزئي", "RECEIVED": "مستلم", "OPEN": "مفتوح",
    "EXPIRED": "منتهي", "CRITICAL": "حرج", "WARNING": "تحذير", "NO EXPIRY": "بدون صلاحية",
    "NOT FEFO": "مخالفة FEFO", "EXPIRED LOT ISSUED": "صرف تشغيلة منتهية",
    "TREND": "اتجاه", "SEASONAL": "موسمي", "AVERAGE": "متوسط", "NO DEMAND": "لا طلب",
    "measured": "مقاسة", "item master": "بيانات الصنف", "default": "افتراضي", "forecast": "تنبؤ", "history": "تاريخي",
    # --- column headers ---
    "Item code": "كود الصنف", "Description": "الوصف", "Category": "الفئة", "Warehouse": "المخزن", "Warehouses": "المخازن",
    "Quantity": "الكمية", "On hand": "الرصيد", "On order": "تحت الطلب", "Available": "المتاح", "Status": "الحالة",
    "Reorder status": "حالة إعادة الطلب", "ABC": "ABC", "XYZ": "XYZ", "UoM": "الوحدة", "MOQ": "الحد الأدنى للطلب",
    "Order multiple": "مضاعف الطلب", "Service level": "مستوى الخدمة", "Unit cost": "تكلفة الوحدة",
    "Avg daily": "متوسط يومي", "Std daily": "انحراف يومي", "Avg monthly": "متوسط شهري", "Avg month": "متوسط الشهر",
    "Total qty": "إجمالي الكمية", "Turnover": "معدل الدوران", "Lead time days": "مدة التوريد (أيام)",
    "Lead time source": "مصدر مدة التوريد", "Lead time std": "انحراف مدة التوريد", "Safety stock": "مخزون الأمان",
    "Reorder point": "نقطة إعادة الطلب", "Suggested qty": "الكمية المقترحة", "Consumption value": "قيمة الاستهلاك",
    "Last demand date": "آخر تاريخ طلب", "Days since demand": "أيام منذ آخر طلب", "Weeks with demand": "أسابيع بها طلب",
    "Forecast daily": "التنبؤ اليومي", "Demand basis": "أساس الطلب", "Forecast next month": "تنبؤ الشهر القادم",
    "Forecast 3 months": "تنبؤ 3 أشهر", "Forecast method": "طريقة التنبؤ", "Forecast accuracy": "دقة التنبؤ",
    "Trend / month": "الاتجاه / شهر", "Method": "الطريقة", "History months": "أشهر التاريخ", "Next month": "الشهر القادم",
    "Accuracy": "الدقة", "Seasonal": "موسمي", "Month": "الشهر",
    "Measured lead days": "المدة المقاسة (أيام)", "P90 lead days": "مدة P90 (أيام)", "On time": "في الموعد",
    "PO receipts": "استلامات أوامر الشراء", "Main supplier": "المورد الرئيسي", "Supplier": "المورد",
    "PO number": "رقم أمر الشراء", "Order date": "تاريخ الطلب", "Due date": "تاريخ الاستحقاق",
    "First receipt": "أول استلام", "Last receipt": "آخر استلام", "Ordered qty": "الكمية المطلوبة",
    "Received qty": "الكمية المستلمة", "Lead days": "مدة التوريد (أيام)", "Delay days": "أيام التأخير",
    "Received lines": "سطور مستلمة", "Avg lead days": "متوسط المدة (أيام)", "Median lead days": "وسيط المدة (أيام)",
    "Std lead days": "انحراف المدة (أيام)", "Min lead days": "أقل مدة (أيام)", "Max lead days": "أعلى مدة (أيام)",
    "Avg delay days": "متوسط التأخير (أيام)", "Fill rate": "نسبة التوريد", "Last order date": "آخر تاريخ طلب شراء",
    "Master lead days": "مدة بيانات الصنف (أيام)", "Measured samples": "عدد القياسات",
    "Lot": "التشغيلة", "Expiry date": "تاريخ الانتهاء", "Production date": "تاريخ الإنتاج",
    "Days to expiry": "أيام حتى الانتهاء", "Expiry status": "حالة الصلاحية", "FEFO order": "ترتيب FEFO",
    "Usable qty": "الكمية القابلة للاستخدام", "At risk qty": "الكمية المعرضة للخطر", "At risk value": "القيمة المعرضة للخطر",
    "Source": "المصدر", "Nearest expiry": "أقرب انتهاء", "Expired qty": "الكمية المنتهية",
    "Older lot": "التشغيلة الأقدم", "Older expiry": "انتهاء الأقدم", "Issue": "المشكلة", "Date": "التاريخ",
    "Reference": "المرجع", "Group": "المجموعة", "Lines": "السطور", "Value": "القيمة", "Share": "النسبة",
    "Avg monthly value": "متوسط القيمة الشهرية", "Top item": "أعلى صنف", "Last date": "آخر تاريخ",
    "Share of group": "النسبة من المجموعة", "Department": "القسم",
    "ERP qty": "كمية ERP", "WMS qty": "كمية WMS", "Difference": "الفرق", "Difference %": "الفرق %",
    "Difference value": "قيمة الفرق", "Gap type": "نوع الفرق", "WMS bins": "مواقع WMS", "Issues": "المشكلات",
    "WMS gaps": "فروقات WMS", "WMS gap qty": "كمية فروقات WMS", "Location": "الموقع", "Snapshot date": "تاريخ اللقطة",
    "From warehouse": "من مخزن", "To warehouse": "إلى مخزن", "Excess on hand": "الفائض", "Needed qty": "الكمية المطلوبة",
    "Movement type": "نوع الحركة", "Table name": "الجدول", "Source file": "الملف", "Rows read": "سطور مقروءة",
    "Rows imported": "سطور مستوردة", "Imported at": "وقت الاستيراد", "Id": "الرقم", "Abs qty": "الكمية المطلقة",
    "Abs value": "القيمة المطلقة", "Items count": "عدد الأصناف", "When": "الموعد", "Formats": "الصيغ",
    "Folder": "المجلد", "Last run": "آخر تشغيل", "Last result": "آخر نتيجة",
    # --- notes ---
    "no order needed": "لا حاجة لطلب", "past due, nothing received": "تجاوز الموعد ولم يُستلم شيء",
    "issues that skipped an older batch": "صرف تخطى تشغيلة أقدم",
    "won't be used before expiry at current demand": "لن يُستخدم قبل الانتهاء بالطلب الحالي",
    "item × warehouse at or below reorder point": "صنف × مخزن عند نقطة إعادة الطلب أو أقل",
    "short in one warehouse, excess in another": "نقص في مخزن وفائض في آخر",
    "of item × warehouse lines": "من سطور صنف × مخزن", "demand growing ≥ 2% a month": "الطلب يزيد ≥ 2% شهرياً",
    "demand shrinking ≥ 2% a month": "الطلب يقل ≥ 2% شهرياً", "no demand in period": "لا طلب في الفترة",
    "no unit cost": "لا توجد تكلفة", "from the item master": "من بيانات الصنف", "default (no data)": "افتراضي (لا بيانات)",
    "no received PO lines yet": "لا توجد استلامات بعد", "needs due dates on POs": "يحتاج تواريخ استحقاق لأوامر الشراء",
    "no movements imported": "لم يتم استيراد حركات",
    "Remove old data": "حذف البيانات القديمة", "Delete selected imports": "حذف الملفات المحددة",
    "Remove movements before": "حذف الحركات قبل", "Remove": "حذف", "Clear this data": "مسح هذه البيانات",
    "Clear everything": "مسح كل شيء", "Rows in use": "سطور مستخدمة", "File": "الملف", "Imported at": "وقت الاستيراد", "Rows imported": "سطور مستوردة", "in use": "مستخدم",
    "replaced / empty": "مستبدل / فارغ",
    "A backup of the local database is taken first. Removed files can be imported again.":
        "تُؤخذ نسخة احتياطية من قاعدة البيانات المحلية أولاً. يمكن استيراد الملفات المحذوفة مرة أخرى.",
    "Clear everything: all imported data and the import history?": "مسح كل شيء: كل البيانات المستوردة وسجل الاستيراد؟",
    "No master": "ليس بالبيانات", "No ERP": "ليس في ERP", "No WMS": "ليس في WMS", "UoM ": "الوحدة",
    "Qty": "الكمية", "Match": "مطابق", "No Stock": "لا مخزون", "Non-moving": "راكد",
    "Current stock": "المخزون الحالي", "Consumption, last 12 months": "الاستهلاك، آخر 12 شهر",
    "Last movement": "آخر حركة", "Reorder point": "نقطة إعادة الطلب", "Turnover": "معدل الدوران",
    "Consumption by month": "الاستهلاك الشهري", "By year": "حسب السنة", "Stock by brand": "المخزون حسب البراند",
    "Monthly consumption, last 18 months (gold) and forecast (grey)":
        "الاستهلاك الشهري، آخر 18 شهر (ذهبي) والتنبؤ (رمادي)",
    "One item across every module: stock, consumption, classes, planning, suppliers and WMS.":
        "صنف واحد عبر كل الوحدات: المخزون والاستهلاك والفئات والتخطيط والموردين و WMS.",
    "Not in the item master": "غير موجود في بيانات الأصناف",
    "name taken from the stock or movement files": "الاسم مأخوذ من ملفات المخزون أو الحركات",
    "closest code in the master": "أقرب كود في بيانات الأصناف", "(no name)": "(بدون اسم)",
    "from last 12 months' average": "من متوسط آخر 12 شهر", "no stock": "لا مخزون", "no demand": "لا طلب",
    "Brand": "البراند", "Brands": "البراندات", "Year": "السنة", "Month": "الشهر", "Consumption": "الاستهلاك", "Months used": "أشهر الاستخدام",
    "Avg / month": "المتوسط / شهر", "vs year before": "مقارنة بالسنة السابقة", "Share": "النسبة",
    "Total": "الإجمالي", "Max stock": "الحد الأقصى", "Runs out on": "ينفد في",
    "Demand rate from the last (days, 0 = all)": "معدل الطلب من آخر (يوم، 0 = الكل)",
    "Fast if used in at least (of last 12 months)": "سريع إذا استُخدم في (من آخر 12 شهر) على الأقل",
    "and turnover ≥ (×/year)": "ومعدل الدوران ≥ (مرة/سنة)",
    "Receipt": "استلام", "Issue": "صرف", "Transfer In": "تحويل وارد", "Transfer Out": "تحويل صادر",
    "Find item by code, name or brand  (Ctrl+F)": "ابحث عن صنف بالكود أو الاسم أو البراند  (Ctrl+F)",
    "Type a code, name or brand": "اكتب كود أو اسم أو براند",
    "Adjustment": "تسوية", "Return": "مرتجع", "latest": "الأحدث",
}

# Notes with numbers. Groups that aren't numbers are translated too.
PATTERNS = [(re.compile(p), t) for p, t in [
    (r"on order (.+) · (\d+) warehouse\(s\) · (\d+) brand\(s\)", "تحت الطلب {0} · {1} مخزن · {2} براند"),
    (r"avg (.+)/month", "المتوسط {0}/شهر"),
    (r"(\d{4}) to date (.+) \((.+) vs last year\)", "{0} حتى الآن {1} ({2} مقارنة بالعام الماضي)"),
    (r"(\d{4}) to date (.+)", "{0} حتى الآن {1}"),
    (r"(\d+) days ago", "منذ {0} يوم"),
    (r"last receipt (.+)", "آخر استلام {0}"),
    (r"used in (\d+) of last 12 months", "مستخدم في {0} من آخر 12 شهر"),
    (r"safety stock (.+)", "مخزون الأمان {0}"),
    (r"min (.+) / max (.+)", "الحد الأدنى {0} / الأقصى {1}"),
    (r"next 3 months (.+)", "الأشهر الثلاثة القادمة {0}"),
    (r"accuracy (.+)", "الدقة {0}"),
    (r"runs out ≈ (.+)", "ينفد ≈ {0}"),
    (r"demand (.+)/day used for planning", "الطلب {0}/يوم للتخطيط"),
    (r"(Receipt|Issue|Transfer In|Transfer Out|Adjustment|Return) (.+)", "{0} {1}"),
    (r"on order (.+) · (\d+) warehouse\(s\)", "تحت الطلب {0} · {1} مخزن"),
    (r"unit cost (.+)", "تكلفة الوحدة {0}"),
    (r"monthly ≈ (.+) · turnover (.+)×/yr", "شهرياً ≈ {0} · الدوران {1} مرة/سنة"),
    (r"forecast next month (.+) \((.+)\)", "تنبؤ الشهر القادم {0} ({1})"),
    (r"monthly ≈ (.+)", "شهرياً ≈ {0}"),
    (r"turnover (.+)×/yr", "الدوران {0} مرة/سنة"),
    (r"last demand (.+)", "آخر طلب {0}"),
    (r"reorder point (.+)", "نقطة إعادة الطلب {0}"),
    (r"measured from (\d+) receipts", "مقاسة من {0} استلام"),
    (r"on time (.+)", "في الموعد {0}"),
    (r"ABC (.) · XYZ (.+)", "ABC {0} · XYZ {1}"),
    (r"suggested (.+)", "مقترح {0}"),
    (r"(\d+) gap\(s\)", "{0} فرق"),
    (r"net difference (.+)", "صافي الفرق {0}"),
    (r"value (.+)", "القيمة {0}"),
    (r"(\d+) batch\(es\), (.+) units", "{0} تشغيلة، {1} وحدة"),
    (r"(\d+) batch\(es\)", "{0} تشغيلة"),
    (r"(.+) units", "{0} وحدة"),
    (r"within (\d+) days", "خلال {0} يوم"),
    (r"(.+) days", "{0} يوم"),
    (r"P90 (.+) days", "P90 {0} يوم"),
    (r"(\d+) receipts", "{0} استلام"),
    (r"of (\d+) lines with a due date", "من {0} سطر له تاريخ استحقاق"),
    (r"min (\d+) receipts each", "{0} استلامات على الأقل لكل صنف"),
    (r"lines · value (.+)", "سطور · القيمة {0}"),
    (r"non-moving (.+) · dead (.+)", "راكد {0} · ميت {1}"),
    (r"(\d+) items · (.+)% of stock value", "{0} صنف · {1}% من قيمة المخزون"),
    (r"([\d,]+) of ([\d,]+) rows", "{0} من {1} سطر"),
    (r"([\d,]+) items", "{0} صنف"),
    (r"Removed ([\d,]+) rows", "تم حذف {0} سطر"),
    (r"data up to (.+)", "البيانات حتى {0}"),
    (r"workspace (.+)", "مساحة العمل {0}"),
    (r"Top 10 (.+) by consumption (value|quantity)", "أعلى 10 حسب {1} الاستهلاك"),
    (r"(.+) / month", "{0} / شهر"),
    (r"([-+0-9.,]+)×/yr", "{0} مرة/سنة"),
]]
AR.setdefault("value", "قيمة")
AR.setdefault("quantity", "كمية")


def translate_tree(root) -> None:
    """Translate the static texts of a widget and its children (labels, buttons, tabs,
    drop-downs, placeholders, menus). Safe to call more than once."""
    if _lang == "en":
        return
    from PySide6.QtWidgets import (  # noqa: PLC0415
        QAbstractButton,
        QComboBox,
        QGroupBox,
        QLabel,
        QLineEdit,
        QMenu,
        QTabWidget,
    )

    widgets = [root, *root.findChildren(QLabel), *root.findChildren(QAbstractButton)]
    for w in widgets:
        if isinstance(w, (QLabel, QAbstractButton)) and w.text():
            w.setText(tr(w.text()))
    for w in root.findChildren(QLineEdit):
        if w.placeholderText():
            w.setPlaceholderText(tr(w.placeholderText()))
    for w in root.findChildren(QTabWidget):
        for i in range(w.count()):
            w.setTabText(i, tr(w.tabText(i)))
    for w in root.findChildren(QComboBox):
        if w.property("no_tr"):  # lists of file columns: data, not interface text
            continue
        for i in range(w.count()):
            w.setItemText(i, tr(w.itemText(i)))
    for w in root.findChildren(QGroupBox):
        w.setTitle(tr(w.title()))
    for m in root.findChildren(QMenu):
        m.setTitle(tr(m.title()))
        for a in m.actions():
            a.setText(tr(a.text()))

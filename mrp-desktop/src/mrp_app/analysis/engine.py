"""One place that runs every analysis and links the results by item.

The UI asks the engine for results instead of calling analysis functions directly, so
all pages show the same numbers and every page can jump to one item's full picture
(`item_detail`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from mrp_app.analysis.classification import ClassParams, movement_class, xyz_class
from mrp_app.analysis.consumption import (
    available_dimensions,
    demand_lines,
    consumption_by,
    consumption_summary,
    monthly_consumption,
)
from mrp_app.analysis.expiry import ExpiryParams, batch_stock, expiry_analysis, fefo_violations
from mrp_app.analysis.forecast import ForecastParams, forecast_items
from mrp_app.analysis.lead_time import LeadTimeParams, lead_time_stats, planning_lead_times, po_lines
from mrp_app.analysis.reconcile import ReconcileParams, reconcile, reconcile_summary
from mrp_app.analysis.reorder import ReorderParams, recommendations, transfer_candidates
from mrp_app.domain.codes import clean_codes

MOVEMENT_CLASSES = ["FAST", "SLOW", "NON-MOVING", "DEAD", "NO STOCK"]


@dataclass
class Settings:
    reorder: ReorderParams = field(default_factory=ReorderParams)
    classes: ClassParams = field(default_factory=ClassParams)
    reconcile: ReconcileParams = field(default_factory=ReconcileParams)
    forecast: ForecastParams = field(default_factory=ForecastParams)
    lead_time: LeadTimeParams = field(default_factory=LeadTimeParams)
    expiry: ExpiryParams = field(default_factory=ExpiryParams)


def _frame(df: pd.DataFrame | None, cols: list[str]) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    if "item_code" in df.columns:  # data saved before codes were cleaned on import
        df = df.assign(item_code=clean_codes(df["item_code"]))
        df = df[df["item_code"].notna()]
    return df


def _first_text(df: pd.DataFrame, col: str) -> pd.Series:
    """Most common non-empty value of `col` per item."""
    if df.empty or col not in df.columns:
        return pd.Series(dtype=object)
    d = df[["item_code", col]].dropna()
    d = d[d[col].astype(str).str.strip() != ""]
    if d.empty:
        return pd.Series(dtype=object)
    return d.groupby("item_code")[col].agg(lambda s: s.value_counts().index[0])


class Analysis:
    def __init__(
        self,
        movements: pd.DataFrame,
        on_hand: pd.DataFrame,
        items: pd.DataFrame | None = None,
        open_orders: pd.DataFrame | None = None,
        wms_stock: pd.DataFrame | None = None,
        settings: Settings | None = None,
        purchase_orders: pd.DataFrame | None = None,
    ):
        self.settings = settings or Settings()
        self.movements = _frame(movements, ["date", "item_code", "warehouse", "quantity", "movement_type"])
        self.on_hand = _frame(on_hand, ["item_code", "warehouse", "quantity"])
        self.items = _frame(items, ["item_code"]).drop_duplicates("item_code", keep="last")
        self.open_orders = _frame(open_orders, ["item_code", "warehouse", "quantity"])
        self.wms_stock = _frame(wms_stock, ["item_code", "warehouse", "quantity"])
        self.purchase_orders = _frame(purchase_orders, ["po_number", "item_code", "order_date"])
        self.as_of = (
            self.movements["date"].max() if not self.movements.empty else pd.Timestamp.today()
        ).normalize()
        # Planning demand comes from the last `demand_window_days` (a year by default),
        # or the whole history when it is shorter, so old years don't dilute the rate.
        window = int(self.settings.reorder.demand_window_days or 0)
        first = self.movements["date"].min().normalize() if not self.movements.empty else self.as_of
        self.demand_start = max(first, self.as_of - pd.Timedelta(days=window - 1)) if window > 0 else first
        self._run()

    # ------------------------------------------------------------------------------
    def _run(self) -> None:
        s = self.settings
        self.po_lines = po_lines(self.purchase_orders, self.movements, pd.Timestamp.today(), s.lead_time)
        self.lead_items = lead_time_stats(self.po_lines, ["item_code"])
        self.lead_suppliers = lead_time_stats(self.po_lines, ["supplier"])
        self.lead_item_suppliers = lead_time_stats(self.po_lines, ["item_code", "supplier"])
        self.lead_plan = planning_lead_times(self.lead_items, self.items, s.reorder.default_lead_time_days, s.lead_time)
        plan_items = self._planning_items()
        common = dict(
            movements=self.movements, on_hand=self.on_hand, items=plan_items,
            open_orders=self.open_orders, params=s.reorder, start=self.demand_start, end=self.as_of,
        )
        self.forecast_company, self.forecast_monthly = forecast_items(self.movements, "company", s.forecast)
        self.forecast_warehouse, _ = forecast_items(self.movements, "warehouse", s.forecast)
        self.rec_warehouse = recommendations(level="warehouse", forecast=self.forecast_warehouse, **common)
        self.rec_company = recommendations(level="company", forecast=self.forecast_company, **common)
        self.transfers = transfer_candidates(self.rec_warehouse)
        self.cons_warehouse = consumption_summary(self.movements, "warehouse")
        self.cons_company = consumption_summary(self.movements, "company")
        self.monthly_warehouse = monthly_consumption(self.movements, "warehouse")
        self.monthly_company = monthly_consumption(self.movements, "company")
        self.dimensions = available_dimensions(self.movements)
        self._by_dimension: dict[str, dict[str, pd.DataFrame]] = {}
        demand = self.rec_warehouse[["item_code", "warehouse"]].assign(
            planning_daily=self.rec_warehouse["forecast_daily"].fillna(self.rec_warehouse["avg_daily"]))
        self.batches = expiry_analysis(batch_stock(self.movements, self.wms_stock), demand, self.items,
                                       pd.Timestamp.today(), s.expiry)
        self.fefo = fefo_violations(self.movements, self.batches)
        self.recon = reconcile(self.on_hand, self.wms_stock, self.items, s.reconcile)
        self.recon_summary = reconcile_summary(self.recon)
        self.item_profile = self._item_profile()
        self._label_tables()

    def _label_tables(self) -> None:
        """Every item list shows the same name and brand as Item 360, master or not."""
        names = self.item_profile.set_index("item_code")
        for attr in ("rec_warehouse", "rec_company", "recon", "cons_warehouse", "cons_company", "batches"):
            df = getattr(self, attr)
            if df is None or df.empty or "item_code" not in df.columns:
                continue
            df = df.copy()
            desc = df["item_code"].map(names["description"])
            df["description"] = df["description"].where(df["description"].notna(), desc) if "description" in df else desc
            brand = df["item_code"].map(names["brand"])
            df = df.drop(columns=["brand"], errors="ignore")
            df.insert(df.columns.get_loc("description") + 1, "brand", brand)
            if list(df.columns).index("description") > 2:  # keep name next to the code
                cols = [c for c in df.columns if c not in ("description", "brand")]
                at = cols.index("item_code") + 1 + (1 if "warehouse" in cols[:3] else 0)
                df = df[cols[:at] + ["description", "brand"] + cols[at:]]
            setattr(self, attr, df)

    def _planning_items(self) -> pd.DataFrame:
        """Item master with the lead time replenishment should plan on."""
        items = self.items.copy()
        if self.lead_plan.empty:
            return items
        plan = self.lead_plan.set_index("item_code")
        if items.empty:
            items = pd.DataFrame({"item_code": plan.index})
        codes = items["item_code"]
        measured = codes.map(plan["lead_time_source"]).eq("measured")
        master = items["lead_time_days"] if "lead_time_days" in items else pd.Series(np.nan, index=items.index)
        items["lead_time_days"] = np.where(measured, codes.map(plan["lead_time_days"]), master)
        items["lead_time_std"] = np.where(measured, codes.map(plan["lead_time_std"]), 0.0)
        return items

    def _item_profile(self) -> pd.DataFrame:
        """One row per item linking master data, stock, demand, classes and gaps."""
        rec = self.rec_company.set_index("item_code")
        cons = self.cons_company.set_index("item_code") if not self.cons_company.empty else pd.DataFrame()
        codes = pd.Index(
            sorted(set(rec.index) | set(self.items.get("item_code", [])) | set(self.wms_stock.get("item_code", []))
                   | set(self.movements.get("item_code", [])))
        )
        df = pd.DataFrame(index=codes)
        df.index.name = "item_code"
        master = self.items.set_index("item_code") if not self.items.empty else pd.DataFrame()
        for col in ("description", "brand", "category", "uom", "unit_cost", "lead_time_days", "moq"):
            df[col] = master[col].reindex(codes) if col in master else np.nan
        df["in_master"] = codes.isin(master.index)
        # Every brand the item is stocked or sold under, for search and labels.
        pairs = pd.concat([f[["item_code", "brand"]] for f in (self.items, self.on_hand, self.wms_stock, self.movements)
                           if "brand" in f.columns], ignore_index=True) if any(
            "brand" in f.columns for f in (self.items, self.on_hand, self.wms_stock, self.movements)) else pd.DataFrame()
        if not pairs.empty:
            pairs = pairs.dropna()
            pairs = pairs[pairs["brand"].astype(str).str.strip() != ""]
            df["brands"] = pairs.groupby("item_code")["brand"].agg(
                lambda s: ", ".join(s.astype(str).str.strip().value_counts().index)).reindex(codes)
        else:
            df["brands"] = None
        # Name, brand and unit from the stock, WMS or movement files when the master lacks them.
        for col in ("description", "brand", "uom"):
            for src in (self.on_hand, self.wms_stock, self.movements):
                fill = _first_text(src, col)
                if not fill.empty:
                    df[col] = df[col].where(df[col].notna(), fill.reindex(codes))
        df["lead_time_days"] = pd.to_numeric(df["lead_time_days"], errors="coerce").astype(float).fillna(
            self.settings.reorder.default_lead_time_days)
        plan = self.lead_plan.set_index("item_code") if not self.lead_plan.empty else pd.DataFrame()
        df["lead_time_source"] = plan["lead_time_source"].reindex(codes).fillna("default") if "lead_time_source" in plan else "default"
        measured = df["lead_time_source"].eq("measured")
        if measured.any():
            df.loc[measured, "lead_time_days"] = plan["lead_time_days"].reindex(codes)[measured]
        li = self.lead_items.set_index("item_code") if not self.lead_items.empty else pd.DataFrame()
        for src, dst in (("avg_lead_days", "measured_lead_days"), ("p90_lead_days", "p90_lead_days"),
                         ("on_time_pct", "on_time_pct"), ("received_lines", "po_receipts")):
            df[dst] = li[src].reindex(codes) if src in li else np.nan
        main_supplier = (
            self.po_lines.groupby("item_code")["supplier"].agg(lambda s: s.value_counts().index[0])
            if not self.po_lines.empty else pd.Series(dtype=object)
        )
        df["main_supplier"] = main_supplier.reindex(codes)

        for col in ("on_hand", "on_order", "avg_daily", "std_daily", "safety_stock", "reorder_point",
                    "suggested_qty", "total_qty"):
            df[col] = rec[col].reindex(codes).fillna(0.0) if col in rec else 0.0
        df["reorder_status"] = rec["status"].reindex(codes).fillna("")
        df["abc"] = rec["abc"].reindex(codes).fillna("C")
        df["warehouses"] = self.on_hand[self.on_hand["quantity"] != 0].groupby("item_code")["warehouse"].nunique().reindex(codes).fillna(0).astype(int)
        df["stock_value"] = df["on_hand"] * df["unit_cost"].fillna(0.0)
        df["days_of_cover"] = np.where(df["avg_daily"] > 0, df["on_hand"] / df["avg_daily"].replace(0, np.nan), np.inf)
        df["turnover"] = np.where(df["on_hand"] > 0, df["avg_daily"] * 365 / df["on_hand"].replace(0, np.nan), np.inf)
        df["turnover"] = df["turnover"].where(df["avg_daily"] > 0, 0.0)
        last = cons["last_demand_date"].reindex(codes) if "last_demand_date" in cons else pd.Series(pd.NaT, index=codes)
        df["last_demand_date"] = pd.to_datetime(last)
        df["days_since_demand"] = (self.as_of - df["last_demand_date"]).dt.days

        # Actual consumption: last 12 months, this year to date and the same days last year.
        d = demand_lines(self.movements, "company") if not self.movements.empty else pd.DataFrame(
            columns=["item_code", "date", "demand"])
        d = d.assign(date=pd.to_datetime(d["date"]), demand=pd.to_numeric(d["demand"]).astype(float))
        year_ago = self.as_of - pd.DateOffset(years=1)
        last12 = d[(d["date"] > year_ago) & (d["date"] <= self.as_of + pd.Timedelta(days=1))]
        df["consumption_12m"] = last12.groupby("item_code")["demand"].sum().reindex(codes).fillna(0.0)
        df["months_active_12m"] = (
            last12[last12["demand"] > 0].assign(m=last12["date"].dt.to_period("M"))
            .groupby("item_code")["m"].nunique().reindex(codes).fillna(0).astype(int)
        )
        jan1 = pd.Timestamp(year=self.as_of.year, month=1, day=1)
        ytd = d[(d["date"] >= jan1) & (d["date"] <= self.as_of + pd.Timedelta(days=1))]
        prev = d[(d["date"] >= jan1 - pd.DateOffset(years=1)) & (d["date"] <= year_ago + pd.Timedelta(days=1))]
        df["consumption_ytd"] = ytd.groupby("item_code")["demand"].sum().reindex(codes).fillna(0.0)
        df["consumption_prev_ytd"] = prev.groupby("item_code")["demand"].sum().reindex(codes).fillna(0.0)
        df["avg_monthly_12m"] = df["consumption_12m"] / 12

        m = self.movements
        if not m.empty:
            last = m.sort_values("date").groupby("item_code").tail(1).set_index("item_code")
            df["last_movement_date"] = pd.to_datetime(last["date"].reindex(codes))
            df["last_movement_type"] = last["movement_type"].reindex(codes)
            df["last_movement_qty"] = last["quantity"].reindex(codes)
            receipts = m[m["movement_type"] == "receipt"]
            df["last_receipt_date"] = pd.to_datetime(receipts.groupby("item_code")["date"].max().reindex(codes))
        else:
            df["last_movement_date"] = pd.Series(pd.NaT, index=codes, dtype="datetime64[ns]")
            df["last_receipt_date"] = df["last_movement_date"]
            df["last_movement_type"], df["last_movement_qty"] = None, np.nan
        df["days_since_movement"] = (self.as_of - df["last_movement_date"]).dt.days

        planning = rec["forecast_daily"].where(rec["demand_basis"] == "forecast", rec["avg_daily"]) if not rec.empty else pd.Series(dtype=float)
        df["planning_daily"] = planning.reindex(codes).fillna(0.0).astype(float)
        df["max_stock"] = df["reorder_point"] + df["planning_daily"] * self.settings.reorder.review_period_days
        cover_days = (df["on_hand"].astype(float) / df["planning_daily"].replace(0, np.nan)).astype(float)
        df["stockout_date"] = pd.to_datetime(
            [self.as_of + pd.Timedelta(days=float(c)) if np.isfinite(c) and c < 3650 else pd.NaT for c in cover_days])

        df["movement_class"] = movement_class(df["on_hand"], df["turnover"], df["days_since_demand"],
                                              self.settings.classes, df["months_active_12m"])
        df["xyz"] = xyz_class(df["avg_daily"], df["std_daily"], self.settings.classes)

        fc = self.forecast_company.set_index("item_code") if not self.forecast_company.empty else pd.DataFrame()
        for src, dst in (("method", "forecast_method"), ("next_month", "forecast_next_month"),
                         ("next_3_months", "forecast_next_3_months"), ("trend_pct_month", "trend_pct_month"),
                         ("accuracy", "forecast_accuracy")):
            df[dst] = fc[src].reindex(codes) if src in fc else np.nan

        b = self.batches
        if not b.empty:
            df["nearest_expiry"] = b[b["quantity"] > 0].groupby("item_code")["expiry_date"].min().reindex(codes)
            df["expired_qty"] = b[b["expiry_status"] == "EXPIRED"].groupby("item_code")["quantity"].sum().reindex(codes).fillna(0.0)
            df["at_risk_value"] = b.groupby("item_code")["at_risk_value"].sum().reindex(codes).fillna(0.0)
        else:
            df["nearest_expiry"], df["expired_qty"], df["at_risk_value"] = pd.NaT, 0.0, 0.0

        gaps = self.recon[self.recon["gap_type"] != "MATCH"] if not self.recon.empty else self.recon
        df["wms_gap_lines"] = gaps.groupby("item_code").size().reindex(codes).fillna(0).astype(int) if not gaps.empty else 0
        df["wms_gap_qty"] = gaps.groupby("item_code")["difference"].sum().reindex(codes).fillna(0.0) if not gaps.empty else 0.0

        order = [
            "description", "brand", "brands", "category", "in_master", "movement_class", "abc", "xyz", "reorder_status",
            "on_hand", "on_order", "stock_value", "avg_daily", "forecast_next_month", "forecast_next_3_months",
            "trend_pct_month", "forecast_method", "forecast_accuracy", "days_of_cover", "turnover",
            "lead_time_days", "lead_time_source", "measured_lead_days", "p90_lead_days", "on_time_pct",
            "po_receipts", "main_supplier", "reorder_point", "suggested_qty", "last_demand_date",
            "days_since_demand", "warehouses", "nearest_expiry", "expired_qty", "at_risk_value",
            "wms_gap_lines", "wms_gap_qty",
            "unit_cost", "uom", "moq", "total_qty",
            "consumption_12m", "avg_monthly_12m", "months_active_12m", "consumption_ytd", "consumption_prev_ytd",
            "last_movement_date", "last_movement_type", "last_movement_qty", "days_since_movement",
            "last_receipt_date", "safety_stock", "planning_daily", "max_stock", "stockout_date",
        ]
        return df[order].reset_index()

    # ------------------------------------------------------------------------------
    def kpis(self) -> dict[str, float]:
        p = self.item_profile
        by_class = p.groupby("movement_class")["stock_value"].sum()
        gaps = self.recon[self.recon["gap_type"] != "MATCH"] if not self.recon.empty else self.recon
        return {
            "items": len(p),
            "stock_value": float(p["stock_value"].sum()),
            "reorder_lines": int((self.rec_warehouse["status"] == "REORDER").sum()),
            "transfer_lines": len(self.transfers),
            "fast_value": float(by_class.get("FAST", 0.0)),
            "slow_value": float(by_class.get("SLOW", 0.0)),
            "non_moving_value": float(by_class.get("NON-MOVING", 0.0)),
            "dead_value": float(by_class.get("DEAD", 0.0)),
            "wms_gap_lines": len(gaps),
            "wms_gap_value": float(gaps["difference_value"].abs().sum()) if not gaps.empty else 0.0,
            "expired_value": float((self.batches["quantity"] * self.batches["item_code"].map(self._unit_cost())
                                    ).where(self.batches["expiry_status"] == "EXPIRED", 0).sum()) if not self.batches.empty else 0.0,
            "at_risk_value": float(self.batches["at_risk_value"].sum()) if not self.batches.empty else 0.0,
            "fefo_violations": len(self.fefo),
            "wms_match_rate": float((self.recon["gap_type"] == "MATCH").mean()) if not self.recon.empty else float("nan"),
        }

    def consumption_by(self, dim: str) -> dict[str, pd.DataFrame]:
        """Consumption by cost center / department / work order / sales order / customer."""
        if dim not in self._by_dimension:
            self._by_dimension[dim] = consumption_by(self.movements, dim, self._unit_cost())
        return self._by_dimension[dim]

    def _unit_cost(self) -> pd.Series:
        if self.items.empty or "unit_cost" not in self.items:
            return pd.Series(dtype=float)
        return self.items.set_index("item_code")["unit_cost"].fillna(0.0)

    def class_summary(self) -> pd.DataFrame:
        p = self.item_profile
        out = p.groupby("movement_class").agg(items=("item_code", "size"), stock_value=("stock_value", "sum"))
        return out.reindex([c for c in MOVEMENT_CLASSES if c in out.index]).reset_index()

    def item_detail(self, item_code: str) -> dict[str, pd.DataFrame | pd.Series | None]:
        """Everything known about one item, from every module."""
        p = self.item_profile
        row = p[p["item_code"] == item_code]
        m = self.movements[self.movements["item_code"] == item_code].sort_values("date", ascending=False)
        monthly = self.monthly_company[self.monthly_company["item_code"] == item_code] if not self.monthly_company.empty else pd.DataFrame()
        series = monthly.drop(columns="item_code").iloc[0] if not monthly.empty else pd.Series(dtype=float)
        fm = self.forecast_monthly
        fseries = (
            fm[fm["item_code"] == item_code].set_index("month")["forecast"]
            if not fm.empty else pd.Series(dtype=float)
        )
        return {
            "brands": self._stock_by_brand(item_code),
            "by_year": self._consumption_by_year(item_code),
            "month_year": self._month_year(item_code),
            "closest_master": self._closest_master(item_code, row),
            "forecast": fseries,
            "profile": row.iloc[0] if not row.empty else None,
            "warehouses": self.rec_warehouse[self.rec_warehouse["item_code"] == item_code],
            "monthly": series,
            "movements": m.head(200),
            "open_orders": self.open_orders[self.open_orders["item_code"] == item_code],
            "po_lines": self.po_lines[self.po_lines["item_code"] == item_code],
            "batches": self.batches[self.batches["item_code"] == item_code],
            "fefo": self.fefo[self.fefo["item_code"] == item_code],
            "suppliers": self.lead_item_suppliers[self.lead_item_suppliers["item_code"] == item_code],
            "wms": self.recon[self.recon["item_code"] == item_code] if not self.recon.empty else self.recon,
            "transfers": self.transfers[self.transfers["item_code"] == item_code],
        }

    # ------------------------------------------------------------------------------
    def _stock_by_brand(self, item_code: str) -> pd.DataFrame:
        cols = ["brand", "warehouse", "quantity", "value", "share"]
        oh = self.on_hand[self.on_hand["item_code"] == item_code]
        if oh.empty:
            return pd.DataFrame(columns=cols)
        oh = oh.assign(brand=oh["brand"].fillna("(no brand)") if "brand" in oh else "(no brand)")
        out = oh.groupby(["brand", "warehouse"], as_index=False)["quantity"].sum()
        out = out[out["quantity"] != 0]
        cost = self._unit_cost().get(item_code, np.nan)
        out["value"] = out["quantity"] * (cost if cost == cost else 0.0)
        total = out["quantity"].sum()
        out["share"] = out["quantity"] / total if total else np.nan
        return out.sort_values("quantity", ascending=False)[cols].reset_index(drop=True)

    def _item_demand(self, item_code: str) -> pd.DataFrame:
        if self.movements.empty:
            return pd.DataFrame(columns=["date", "demand"])
        d = demand_lines(self.movements[self.movements["item_code"] == item_code], "company")
        return d[["date", "demand"]]

    def _consumption_by_year(self, item_code: str) -> pd.DataFrame:
        """Year, quantity, months used, average per month, change vs the year before.
        The current year is to date, compared with the same days of last year."""
        cols = ["year", "consumption", "months_active", "avg_per_month", "value", "change_pct"]
        d = self._item_demand(item_code)
        if d.empty:
            return pd.DataFrame(columns=cols)
        d = d.assign(year=d["date"].dt.year, m=d["date"].dt.month)
        out = d.groupby("year").agg(consumption=("demand", "sum"),
                                    months_active=("m", lambda s: s[d.loc[s.index, "demand"] > 0].nunique()))
        months_in = pd.Series({y: (self.as_of.month if y == self.as_of.year else 12) for y in out.index})
        first = d["date"].min()
        months_in.loc[first.year] = min(months_in.loc[first.year], 13 - first.month)
        out["avg_per_month"] = out["consumption"] / months_in.clip(lower=1)
        cost = self._unit_cost().get(item_code, np.nan)
        out["value"] = out["consumption"] * (cost if cost == cost else np.nan)
        prev = out["consumption"].shift(1)
        cy = self.as_of.year
        if cy in out.index and cy - 1 in out.index:  # like for like: same days last year
            same = d[(d["year"] == cy - 1) & (d["date"] <= self.as_of - pd.DateOffset(years=1))]["demand"].sum()
            prev.loc[cy] = same
        out["change_pct"] = (out["consumption"] - prev) / prev.where(prev > 0)
        return out.reset_index().sort_values("year", ascending=False)[cols].reset_index(drop=True)

    def _month_year(self, item_code: str) -> pd.DataFrame:
        """Consumption pivot: one row per month (Jan..Dec), one column per year, plus a total row."""
        d = self._item_demand(item_code)
        months = [pd.Timestamp(2000, i, 1).strftime("%b") for i in range(1, 13)]
        if d.empty:
            return pd.DataFrame({"month": months})
        p = d.assign(year=d["date"].dt.year.astype(str), mo=d["date"].dt.month).pivot_table(
            index="mo", columns="year", values="demand", aggfunc="sum", fill_value=0.0)
        p = p.reindex(range(1, 13), fill_value=0.0)
        p = p[sorted(p.columns, reverse=True)]
        p.columns.name = None
        p.insert(0, "month", months)
        total = {"month": "Total", **{c: p[c].sum() for c in p.columns if c != "month"}}
        return pd.concat([p, pd.DataFrame([total])], ignore_index=True)

    def _closest_master(self, item_code: str, row: pd.DataFrame) -> str | None:
        """For a code missing from the item master, the most similar master code."""
        if self.items.empty or row.empty or bool(row["in_master"].iloc[0]):
            return None
        import difflib
        hit = difflib.get_close_matches(item_code, self.items["item_code"].astype(str).tolist(), n=1, cutoff=0.75)
        return hit[0] if hit else None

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
    consumption_by,
    consumption_summary,
    monthly_consumption,
)
from mrp_app.analysis.expiry import ExpiryParams, batch_stock, expiry_analysis, fefo_violations
from mrp_app.analysis.forecast import ForecastParams, forecast_items
from mrp_app.analysis.lead_time import LeadTimeParams, lead_time_stats, planning_lead_times, po_lines
from mrp_app.analysis.reconcile import ReconcileParams, reconcile, reconcile_summary
from mrp_app.analysis.reorder import ReorderParams, recommendations, transfer_candidates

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
    return df if df is not None and not df.empty else pd.DataFrame(columns=cols)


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
        self.items = _frame(items, ["item_code"])
        self.open_orders = _frame(open_orders, ["item_code", "warehouse", "quantity"])
        self.wms_stock = _frame(wms_stock, ["item_code", "warehouse", "quantity"])
        self.purchase_orders = _frame(purchase_orders, ["po_number", "item_code", "order_date"])
        self.as_of = (
            self.movements["date"].max() if not self.movements.empty else pd.Timestamp.today()
        ).normalize()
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
            open_orders=self.open_orders, params=s.reorder,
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
            sorted(set(rec.index) | set(self.items.get("item_code", [])) | set(self.wms_stock.get("item_code", [])))
        )
        df = pd.DataFrame(index=codes)
        df.index.name = "item_code"
        master = self.items.set_index("item_code") if not self.items.empty else pd.DataFrame()
        for col in ("description", "category", "uom", "unit_cost", "lead_time_days", "moq"):
            df[col] = master[col].reindex(codes) if col in master else np.nan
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

        for col in ("on_hand", "on_order", "avg_daily", "std_daily", "reorder_point", "suggested_qty", "total_qty"):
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
        df["movement_class"] = movement_class(df["on_hand"], df["turnover"], df["days_since_demand"], self.settings.classes)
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
            "description", "category", "movement_class", "abc", "xyz", "reorder_status",
            "on_hand", "on_order", "stock_value", "avg_daily", "forecast_next_month", "forecast_next_3_months",
            "trend_pct_month", "forecast_method", "forecast_accuracy", "days_of_cover", "turnover",
            "lead_time_days", "lead_time_source", "measured_lead_days", "p90_lead_days", "on_time_pct",
            "po_receipts", "main_supplier", "reorder_point", "suggested_qty", "last_demand_date",
            "days_since_demand", "warehouses", "nearest_expiry", "expired_qty", "at_risk_value",
            "wms_gap_lines", "wms_gap_qty",
            "unit_cost", "uom", "moq", "total_qty",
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

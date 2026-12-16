from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SalesCurrencyMetric(BaseModel):
    currency: str
    gross_sales: Decimal
    discounts: Decimal
    refunds: Decimal
    net_sales: Decimal
    units_sold: int
    orders_count: int


class SalesAnalyticsResponse(BaseModel):
    start_date: date
    end_date: date
    definition: str
    metrics_by_currency: list[SalesCurrencyMetric]


class ProfitCurrencyMetric(BaseModel):
    currency: str
    refunds: Decimal
    net_sales: Decimal
    cost_of_goods_sold: Decimal
    cost_of_goods_reversed: Decimal
    gross_profit: Decimal
    gross_margin_pct: Decimal | None
    operating_expenses: Decimal
    operating_profit: Decimal
    units_sold: int
    orders_count: int


class ExpenseCategoryMetric(BaseModel):
    currency: str
    category: str
    amount: Decimal


class ProfitAnalyticsResponse(BaseModel):
    start_date: date
    end_date: date
    definition: str
    metrics_by_currency: list[ProfitCurrencyMetric]
    expenses_by_category: list[ExpenseCategoryMetric]


class ProfitTrendPoint(BaseModel):
    date: date
    currency: str
    refunds: Decimal
    net_sales: Decimal
    cost_of_goods_sold: Decimal
    cost_of_goods_reversed: Decimal
    gross_profit: Decimal
    gross_margin_pct: Decimal | None
    operating_expenses: Decimal
    operating_profit: Decimal


class ProfitTrendResponse(BaseModel):
    start_date: date
    end_date: date
    definition: str
    points: list[ProfitTrendPoint]


class AnalyticsCoverageResponse(BaseModel):
    sales_start_date: date | None
    sales_end_date: date | None
    reporting_start_date: date | None
    reporting_end_date: date | None
    inventory_as_of: date | None
    currencies: list[str]


class SalesTrendPoint(BaseModel):
    date: date
    currency: str
    refunds: Decimal
    net_sales: Decimal
    units_sold: int
    orders_count: int


class SalesTrendResponse(BaseModel):
    start_date: date
    end_date: date
    points: list[SalesTrendPoint]


class TopProductMetric(BaseModel):
    product_id: str
    sku: str
    product_name: str
    category: str
    currency: str
    refunds: Decimal
    net_sales: Decimal
    units_sold: int
    orders_count: int


class TopProductsResponse(BaseModel):
    start_date: date
    end_date: date
    limit_per_currency: int
    items: list[TopProductMetric]


class InventoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    store_id: str
    store_name: str
    product_id: str
    sku: str
    product_name: str
    snapshot_at: datetime
    on_hand: int
    reserved: int
    incoming: int
    available_units: int
    units_sold_in_window: int
    days_of_cover: float | None
    status: Literal["out_of_stock", "no_recent_demand", "low_stock", "healthy"]


class InventoryHealthResponse(BaseModel):
    as_of: date
    lookback_days: int = Field(ge=1, le=180)
    low_stock_days: float
    definition: str
    items: list[InventoryItem]

"""Tenant-scoped CSV export for completed sales in an organization-local period."""

import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.models import Order, OrderLine, Product, Store
from commerceos.services.analytics import (
    _end_exclusive,
    _organization_timezone,
    _start_of_day,
)

SALES_EXPORT_COLUMNS = (
    "order_ref",
    "placed_at",
    "status",
    "currency",
    "sku",
    "product_name",
    "quantity",
    "unit_price",
    "gross_sales",
    "discount",
    "net_sales",
    "unit_cost_at_sale",
    "cost_of_goods_sold",
    "gross_profit",
)


def _safe_cell(value: object) -> str:
    text = str(value)
    if text.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


def sales_report_csv(
    session: Session,
    organization_id: str,
    start_date: date,
    end_date: date,
) -> bytes:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    rows = session.execute(
        select(Order, OrderLine, Product)
        .join(Store, Store.id == Order.store_id)
        .join(OrderLine, OrderLine.order_id == Order.id)
        .join(Product, Product.id == OrderLine.product_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            Order.status == "completed",
            Order.placed_at >= _start_of_day(start_date, timezone),
            Order.placed_at < _end_exclusive(end_date, timezone),
            Order.placed_at <= now,
        )
        .order_by(Order.placed_at, Order.external_ref, Product.sku)
    )

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(SALES_EXPORT_COLUMNS)
    for order, line, product in rows:
        placed_at = order.placed_at
        if placed_at.tzinfo is None:
            placed_at = placed_at.replace(tzinfo=UTC)
        local_placed_at = placed_at.astimezone(timezone).isoformat()
        gross_sales = Decimal(line.unit_price) * line.quantity
        net_sales = gross_sales - Decimal(line.discount)
        cogs = Decimal(line.unit_cost_at_sale) * line.quantity
        writer.writerow(
            [
                _safe_cell(order.external_ref),
                local_placed_at,
                order.status,
                order.currency,
                _safe_cell(product.sku),
                _safe_cell(product.name),
                line.quantity,
                line.unit_price,
                gross_sales,
                line.discount,
                net_sales,
                line.unit_cost_at_sale,
                cogs,
                net_sales - cogs,
            ]
        )
    return buffer.getvalue().encode("utf-8-sig")

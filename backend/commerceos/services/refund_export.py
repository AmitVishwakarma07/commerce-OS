"""Tenant-scoped, line-level CSV export of refunds by processing date."""

import csv
import io
from datetime import UTC, date, datetime

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from commerceos.models import (
    Order,
    OrderLine,
    Product,
    Refund,
    RefundImportBatch,
    RefundLine,
    Store,
)
from commerceos.services.analytics import _end_exclusive, _organization_timezone, _start_of_day
from commerceos.services.sales_export import _safe_cell

REFUND_EXPORT_COLUMNS = (
    "store",
    "refund_ref",
    "order_ref",
    "refunded_at",
    "currency",
    "sku",
    "quantity",
    "restocked_quantity",
    "refund_amount",
    "import_batch_id",
    "imported_by",
    "imported_at",
)


def refund_report_csv(
    session: Session,
    organization_id: str,
    start_date: date,
    end_date: date,
) -> bytes:
    timezone = _organization_timezone(session, organization_id)
    now = datetime.now(UTC)
    rows = session.execute(
        select(Refund, RefundLine, Order, OrderLine, Product, Store, RefundImportBatch)
        .join(Store, Store.id == Refund.store_id)
        .join(Order, and_(Order.id == Refund.order_id, Order.store_id == Refund.store_id))
        .join(RefundLine, RefundLine.refund_id == Refund.id)
        .join(OrderLine, and_(OrderLine.id == RefundLine.order_line_id, OrderLine.order_id == Order.id))
        .join(Product, Product.id == OrderLine.product_id)
        .join(RefundImportBatch, RefundImportBatch.id == Refund.import_batch_id)
        .where(
            Store.organization_id == organization_id,
            RefundImportBatch.organization_id == organization_id,
            Order.status == "completed",
            Product.organization_id == organization_id,
            Refund.refunded_at >= _start_of_day(start_date, timezone),
            Refund.refunded_at < _end_exclusive(end_date, timezone),
            Refund.refunded_at <= now,
        )
        .order_by(Refund.refunded_at, Refund.external_ref, Product.sku)
    )

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(REFUND_EXPORT_COLUMNS)
    for refund, line, order, _order_line, product, store, batch in rows:
        refunded_at = refund.refunded_at
        if refunded_at.tzinfo is None:
            refunded_at = refunded_at.replace(tzinfo=UTC)
        imported_at = batch.created_at
        if imported_at.tzinfo is None:
            imported_at = imported_at.replace(tzinfo=UTC)
        writer.writerow(
            [
                _safe_cell(store.name),
                _safe_cell(refund.external_ref),
                _safe_cell(order.external_ref),
                refunded_at.astimezone(timezone).isoformat(),
                order.currency,
                _safe_cell(product.sku),
                line.quantity,
                line.restocked_quantity,
                line.refund_amount,
                refund.import_batch_id,
                _safe_cell(batch.user_subject),
                imported_at.astimezone(timezone).isoformat(),
            ]
        )
    return buffer.getvalue().encode("utf-8-sig")

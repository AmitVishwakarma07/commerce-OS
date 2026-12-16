"""Preview and commit tenant-scoped order refunds from CSV."""

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.models import (
    Order,
    OrderLine,
    Product,
    Refund,
    RefundImportBatch,
    RefundLine,
    Store,
    new_id,
)
from commerceos.services.sales_import import (
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    MAX_REPORTED_ERRORS,
    CsvRowError,
    SalesImportIssue,
    _parse_money,
)

EXPECTED_COLUMNS = (
    "refund_ref",
    "order_ref",
    "refunded_at",
    "sku",
    "quantity",
    "restocked_quantity",
    "refund_amount",
)


class RefundImportPreview(BaseModel):
    store_id: str
    source_sha256: str
    valid: bool
    input_rows: int
    refund_count: int
    line_count: int
    error_count: int
    errors: list[SalesImportIssue]
    already_imported: bool = False
    import_batch_id: str | None = None


class RefundImportResult(BaseModel):
    import_batch_id: str
    store_id: str
    source_sha256: str
    input_rows: int
    refund_count: int
    line_count: int
    created_at: datetime
    already_imported: bool


class RefundImportHistoryItem(BaseModel):
    import_batch_id: str
    store_id: str
    user_subject: str
    source_sha256: str
    input_rows: int
    refund_count: int
    line_count: int
    created_at: datetime


class RefundTransactionHistoryItem(BaseModel):
    refund_id: str
    refund_line_id: str
    refund_ref: str
    order_ref: str
    refunded_at: datetime
    currency: str
    sku: str
    quantity: int
    restocked_quantity: int
    refund_amount: Decimal
    import_batch_id: str
    imported_by: str


@dataclass(frozen=True)
class ParsedRefundLine:
    row: int
    refund_ref: str
    order_ref: str
    refunded_at: datetime
    sku: str
    order_id: str
    order_line_id: str
    quantity: int
    restocked_quantity: int
    refund_amount: Decimal


@dataclass(frozen=True)
class ValidatedRefundCSV:
    preview: RefundImportPreview
    lines: list[ParsedRefundLine]


class RefundImportValidationError(ValueError):
    def __init__(self, preview: RefundImportPreview):
        self.preview = preview
        super().__init__("The refund CSV failed validation.")


class RefundImportConflictError(ValueError):
    pass


def _existing_batch(
    session: Session, organization_id: str, store_id: str, source_sha256: str
) -> RefundImportBatch | None:
    return session.scalar(
        select(RefundImportBatch).where(
            RefundImportBatch.organization_id == organization_id,
            RefundImportBatch.store_id == store_id,
            RefundImportBatch.source_sha256 == source_sha256,
        )
    )


def _result_from_batch(
    batch: RefundImportBatch, *, already_imported: bool
) -> RefundImportResult:
    return RefundImportResult(
        import_batch_id=batch.id,
        store_id=batch.store_id,
        source_sha256=batch.source_sha256,
        input_rows=batch.input_rows,
        refund_count=batch.refund_count,
        line_count=batch.line_count,
        created_at=batch.created_at,
        already_imported=already_imported,
    )


def preview_refund_csv(
    session: Session,
    organization_id: str,
    store: Store,
    content: bytes,
) -> ValidatedRefundCSV:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, store.id, source_sha256)
    if previous is not None:
        return ValidatedRefundCSV(
            preview=RefundImportPreview(
                store_id=store.id,
                source_sha256=source_sha256,
                valid=True,
                input_rows=previous.input_rows,
                refund_count=previous.refund_count,
                line_count=previous.line_count,
                error_count=0,
                errors=[],
                already_imported=True,
                import_batch_id=previous.id,
            ),
            lines=[],
        )

    errors: list[SalesImportIssue] = []
    error_count = 0

    def add_error(row: int | None, code: str, message: str) -> None:
        nonlocal error_count
        error_count += 1
        if len(errors) < MAX_REPORTED_ERRORS:
            errors.append(SalesImportIssue(row=row, code=code, message=message))

    if len(content) > MAX_IMPORT_BYTES:
        add_error(None, "file_too_large", f"CSV cannot exceed {MAX_IMPORT_BYTES // (1024 * 1024)} MiB.")
        return ValidatedRefundCSV(
            preview=RefundImportPreview(
                store_id=store.id,
                source_sha256=source_sha256,
                valid=False,
                input_rows=0,
                refund_count=0,
                line_count=0,
                error_count=error_count,
                errors=errors,
            ),
            lines=[],
        )

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        add_error(None, "invalid_encoding", "Upload must be UTF-8 or UTF-8 with a BOM.")
        return ValidatedRefundCSV(
            preview=RefundImportPreview(
                store_id=store.id,
                source_sha256=source_sha256,
                valid=False,
                input_rows=0,
                refund_count=0,
                line_count=0,
                error_count=error_count,
                errors=errors,
            ),
            lines=[],
        )

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames is None:
        add_error(None, "missing_header", "CSV must contain the required header row.")
    elif len(reader.fieldnames) != len(set(reader.fieldnames)):
        add_error(None, "duplicate_header", "CSV headers must be unique.")
    elif set(reader.fieldnames) != set(EXPECTED_COLUMNS):
        missing = sorted(set(EXPECTED_COLUMNS) - set(reader.fieldnames))
        extra = sorted(set(reader.fieldnames) - set(EXPECTED_COLUMNS))
        details = []
        if missing:
            details.append(f"missing columns: {', '.join(missing)}")
        if extra:
            details.append(f"unexpected columns: {', '.join(extra)}")
        add_error(None, "invalid_header", "; ".join(details))

    if error_count:
        return ValidatedRefundCSV(
            preview=RefundImportPreview(
                store_id=store.id,
                source_sha256=source_sha256,
                valid=False,
                input_rows=0,
                refund_count=0,
                line_count=0,
                error_count=error_count,
                errors=errors,
            ),
            lines=[],
        )

    raw_rows: list[tuple[int, dict[str | None, str | None]]] = []
    try:
        for row_number, row in enumerate(reader, start=2):
            if row_number - 1 > MAX_IMPORT_ROWS:
                add_error(None, "row_limit_exceeded", f"CSV cannot exceed {MAX_IMPORT_ROWS} rows.")
                break
            raw_rows.append((row_number, row))
    except csv.Error:
        add_error(reader.line_num or None, "malformed_csv", "CSV quoting or row structure is invalid.")

    parsed: list[ParsedRefundLine] = []
    raw_lines: list[tuple[int, str, str, datetime, str, int, int, Decimal]] = []
    now = datetime.now(UTC)
    for row_number, row in raw_rows:
        try:
            if None in row:
                raise CsvRowError("extra_values", "Row contains more values than header columns.")
            missing = [column for column in EXPECTED_COLUMNS if row.get(column) is None]
            if missing:
                raise CsvRowError(
                    "missing_values", f"Row is missing values for: {', '.join(missing)}."
                )

            refund_ref = (row["refund_ref"] or "").strip()
            if not refund_ref or len(refund_ref) > 100:
                raise CsvRowError("invalid_refund_ref", "refund_ref must be 1 to 100 characters.")
            order_ref = (row["order_ref"] or "").strip()
            if not order_ref or len(order_ref) > 100:
                raise CsvRowError("invalid_order_ref", "order_ref must be 1 to 100 characters.")
            sku = (row["sku"] or "").strip()
            if not sku or len(sku) > 80:
                raise CsvRowError("invalid_sku", "sku must be 1 to 80 characters.")

            try:
                refunded_at = datetime.fromisoformat((row["refunded_at"] or "").strip())
            except ValueError as error:
                raise CsvRowError("invalid_datetime", "refunded_at must be an ISO 8601 datetime.") from error
            if refunded_at.tzinfo is None or refunded_at.utcoffset() is None:
                raise CsvRowError("timezone_required", "refunded_at must include a UTC offset.")
            refunded_at = refunded_at.astimezone(UTC)
            if refunded_at > now:
                raise CsvRowError("future_refund", "refunded_at cannot be in the future.")

            try:
                quantity = int((row["quantity"] or "").strip())
                restocked_quantity = int((row["restocked_quantity"] or "").strip())
            except ValueError as error:
                raise CsvRowError(
                    "invalid_quantity", "quantity and restocked_quantity must be whole numbers."
                ) from error
            if quantity < 1 or quantity > 1_000_000:
                raise CsvRowError("invalid_quantity", "quantity must be between 1 and 1,000,000.")
            if restocked_quantity < 0 or restocked_quantity > quantity:
                raise CsvRowError(
                    "invalid_restocked_quantity",
                    "restocked_quantity must be between zero and quantity.",
                )
            refund_amount = _parse_money(row, "refund_amount")
            raw_lines.append(
                (
                    row_number,
                    refund_ref,
                    order_ref,
                    refunded_at,
                    sku,
                    quantity,
                    restocked_quantity,
                    refund_amount,
                )
            )
        except CsvRowError as error:
            add_error(row_number, error.code, str(error))

    if raw_lines:
        order_refs = {line[2] for line in raw_lines}
        orders = session.scalars(
            select(Order).where(Order.store_id == store.id, Order.external_ref.in_(order_refs))
        ).all()
        orders_by_ref = {order.external_ref: order for order in orders}
        existing_ref_values = set(
            session.scalars(
                select(Refund.external_ref).where(
                    Refund.store_id == store.id,
                    Refund.external_ref.in_({line[1] for line in raw_lines}),
                )
            )
        )

        order_lines = session.execute(
            select(Order, OrderLine, Product.sku)
            .join(OrderLine, OrderLine.order_id == Order.id)
            .join(Product, Product.id == OrderLine.product_id)
            .where(
                Order.store_id == store.id,
                Order.external_ref.in_(order_refs),
                Product.organization_id == organization_id,
            )
            .with_for_update()
        ).all()
        lines_by_order_sku = {
            (order.external_ref, sku): (order, order_line)
            for order, order_line, sku in order_lines
        }
        order_line_ids = {order_line.id for _order, order_line, _sku in order_lines}
        if order_line_ids:
            prior_rows = session.execute(
                select(
                    RefundLine.order_line_id,
                    func.coalesce(func.sum(RefundLine.quantity), 0).label("quantity"),
                    func.coalesce(func.sum(RefundLine.restocked_quantity), 0).label("restocked"),
                    func.coalesce(func.sum(RefundLine.refund_amount), Decimal("0.00")).label(
                        "amount"
                    ),
                )
                .where(RefundLine.order_line_id.in_(order_line_ids))
                .group_by(RefundLine.order_line_id)
            )
            balances = {
                row.order_line_id: (int(row.quantity), int(row.restocked), Decimal(row.amount))
                for row in prior_rows
            }
        else:
            balances = {}
        input_ref_metadata: dict[str, tuple[str, datetime]] = {}
        seen_ref_skus: set[tuple[str, str]] = set()
        cumulative: dict[str, tuple[int, int, Decimal]] = {}
        for row_number, refund_ref, order_ref, refunded_at, sku, quantity, restocked, amount in raw_lines:
            row_failed = False
            order = orders_by_ref.get(order_ref)
            if order is None:
                add_error(row_number, "unknown_order", "order_ref does not exist in this store.")
                continue
            if order.status != "completed":
                add_error(row_number, "order_not_completed", "Refunds can only reference completed orders.")
                continue
            placed_at = (
                order.placed_at.replace(tzinfo=UTC)
                if order.placed_at.tzinfo is None
                else order.placed_at.astimezone(UTC)
            )
            if refunded_at < placed_at:
                add_error(row_number, "refund_before_order", "refunded_at cannot precede the original sale.")
                continue
            if refund_ref in existing_ref_values:
                add_error(row_number, "refund_ref_exists", "refund_ref already exists in this store.")
                continue
            metadata = input_ref_metadata.setdefault(refund_ref, (order_ref, refunded_at))
            if metadata != (order_ref, refunded_at):
                add_error(
                    row_number,
                    "inconsistent_refund",
                    "Rows for the same refund_ref must share order_ref and refunded_at.",
                )
                row_failed = True
            refund_sku_key = (refund_ref, sku)
            if refund_sku_key in seen_ref_skus:
                add_error(row_number, "duplicate_refund_sku", "Each refund may contain a SKU only once.")
                row_failed = True
            seen_ref_skus.add(refund_sku_key)
            order_and_line = lines_by_order_sku.get((order_ref, sku))
            if order_and_line is None:
                add_error(row_number, "sku_not_on_order", "sku is not a line on this order.")
                continue
            order, order_line = order_and_line
            prior_quantity, prior_restocked, prior_amount = balances.get(order_line.id, (0, 0, Decimal("0.00")))
            staged_quantity, staged_restocked, staged_amount = cumulative.get(
                order_line.id, (prior_quantity, prior_restocked, prior_amount)
            )
            next_quantity = staged_quantity + quantity
            next_restocked = staged_restocked + restocked
            next_amount = staged_amount + amount
            original_net = Decimal(order_line.quantity * order_line.unit_price - order_line.discount)
            if next_quantity > order_line.quantity:
                add_error(row_number, "refund_quantity_exceeded", "Cumulative refunded quantity exceeds the sold quantity.")
                row_failed = True
            if next_restocked > next_quantity:
                add_error(row_number, "restock_quantity_exceeded", "Cumulative restocked quantity exceeds refunded quantity.")
                row_failed = True
            if next_amount > original_net:
                add_error(row_number, "refund_amount_exceeded", "Cumulative refund amount exceeds the discounted line total.")
                row_failed = True
            if row_failed:
                continue
            cumulative[order_line.id] = (next_quantity, next_restocked, next_amount)
            parsed.append(
                ParsedRefundLine(
                    row=row_number,
                    refund_ref=refund_ref,
                    order_ref=order_ref,
                    refunded_at=refunded_at,
                    sku=sku,
                    order_id=order.id,
                    order_line_id=order_line.id,
                    quantity=quantity,
                    restocked_quantity=restocked,
                    refund_amount=amount,
                )
            )

    input_rows = len(raw_rows)
    if input_rows == 0 and error_count == 0:
        add_error(None, "empty_import", "CSV has no data rows.")
    refund_count = len({line.refund_ref for line in parsed})
    preview = RefundImportPreview(
        store_id=store.id,
        source_sha256=source_sha256,
        valid=error_count == 0 and input_rows > 0,
        input_rows=input_rows,
        refund_count=refund_count,
        line_count=len(parsed),
        error_count=error_count,
        errors=errors,
    )
    return ValidatedRefundCSV(preview=preview, lines=parsed)


def preview_refund_import(
    session: Session, organization_id: str, store: Store, content: bytes
) -> RefundImportPreview:
    return preview_refund_csv(session, organization_id, store, content).preview


def list_refund_import_history(
    session: Session, organization_id: str, limit: int
) -> list[RefundImportHistoryItem]:
    batches = session.scalars(
        select(RefundImportBatch)
        .where(RefundImportBatch.organization_id == organization_id)
        .order_by(RefundImportBatch.created_at.desc(), RefundImportBatch.id)
        .limit(limit)
    )
    return [
        RefundImportHistoryItem(
            import_batch_id=batch.id,
            store_id=batch.store_id,
            user_subject=batch.user_subject,
            source_sha256=batch.source_sha256,
            input_rows=batch.input_rows,
            refund_count=batch.refund_count,
            line_count=batch.line_count,
            created_at=batch.created_at,
        )
        for batch in batches
    ]


def list_refund_transactions(
    session: Session, organization_id: str, limit: int
) -> list[RefundTransactionHistoryItem]:
    rows = session.execute(
        select(
            Refund.id.label("refund_id"),
            RefundLine.id.label("refund_line_id"),
            Refund.external_ref.label("refund_ref"),
            Order.external_ref.label("order_ref"),
            Refund.refunded_at,
            Order.currency,
            Product.sku.label("sku"),
            RefundLine.quantity,
            RefundLine.restocked_quantity,
            RefundLine.refund_amount,
            RefundImportBatch.id.label("import_batch_id"),
            RefundImportBatch.user_subject.label("imported_by"),
        )
        .join(Store, Store.id == Refund.store_id)
        .join(Order, and_(Order.id == Refund.order_id, Order.store_id == Refund.store_id))
        .join(RefundLine, RefundLine.refund_id == Refund.id)
        .join(OrderLine, and_(OrderLine.id == RefundLine.order_line_id, OrderLine.order_id == Order.id))
        .join(Product, Product.id == OrderLine.product_id)
        .join(RefundImportBatch, RefundImportBatch.id == Refund.import_batch_id)
        .where(
            Store.organization_id == organization_id,
            Product.organization_id == organization_id,
            RefundImportBatch.organization_id == organization_id,
        )
        .order_by(Refund.refunded_at.desc(), Refund.id, Product.sku)
        .limit(limit)
    )
    return [RefundTransactionHistoryItem.model_validate(row._mapping) for row in rows]


def commit_refund_import(
    session: Session,
    organization_id: str,
    user_subject: str,
    store: Store,
    content: bytes,
) -> RefundImportResult:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, store.id, source_sha256)
    if previous is not None:
        return _result_from_batch(previous, already_imported=True)

    validated = preview_refund_csv(session, organization_id, store, content)
    if not validated.preview.valid:
        raise RefundImportValidationError(validated.preview)

    batch = RefundImportBatch(
        id=new_id(),
        organization_id=organization_id,
        store_id=store.id,
        user_subject=user_subject,
        source_sha256=source_sha256,
        input_rows=validated.preview.input_rows,
        refund_count=validated.preview.refund_count,
        line_count=validated.preview.line_count,
        created_at=datetime.now(UTC),
    )
    refunds_by_ref: dict[str, Refund] = {}
    for line in validated.lines:
        if line.refund_ref not in refunds_by_ref:
            refunds_by_ref[line.refund_ref] = Refund(
                id=new_id(),
                store_id=store.id,
                order_id=line.order_id,
                import_batch_id=batch.id,
                external_ref=line.refund_ref,
                refunded_at=line.refunded_at,
            )
    refund_lines = [
        RefundLine(
            id=new_id(),
            refund_id=refunds_by_ref[line.refund_ref].id,
            order_line_id=line.order_line_id,
            quantity=line.quantity,
            restocked_quantity=line.restocked_quantity,
            refund_amount=line.refund_amount,
        )
        for line in validated.lines
    ]
    try:
        session.add_all([batch, *refunds_by_ref.values(), *refund_lines])
        session.commit()
    except IntegrityError as error:
        session.rollback()
        previous = _existing_batch(session, organization_id, store.id, source_sha256)
        if previous is not None:
            return _result_from_batch(previous, already_imported=True)
        raise RefundImportConflictError(
            "Import conflicts with existing refunds or refund limits; no rows were committed."
        ) from error
    return _result_from_batch(batch, already_imported=False)

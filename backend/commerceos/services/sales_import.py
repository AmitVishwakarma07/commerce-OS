import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.models import (
    Customer,
    Order,
    OrderLine,
    Product,
    SalesImportBatch,
    Store,
    new_id,
)

EXPECTED_COLUMNS = (
    "order_ref",
    "placed_at",
    "status",
    "currency",
    "sku",
    "quantity",
    "unit_price",
    "discount",
    "unit_cost_at_sale",
)
OPTIONAL_COLUMNS = ("customer_ref",)
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_IMPORT_ROWS = 20_000
MAX_REPORTED_ERRORS = 100
MAX_MONEY = Decimal("9999999999.99")
CENT = Decimal("0.01")


class SalesImportIssue(BaseModel):
    row: int | None
    code: str
    message: str


class SalesImportPreview(BaseModel):
    store_id: str
    source_sha256: str
    valid: bool
    input_rows: int
    order_count: int
    line_count: int
    error_count: int
    errors: list[SalesImportIssue]
    already_imported: bool = False
    import_batch_id: str | None = None


class SalesImportResult(BaseModel):
    import_batch_id: str
    store_id: str
    source_sha256: str
    input_rows: int
    order_count: int
    line_count: int
    created_at: datetime
    already_imported: bool


@dataclass(frozen=True)
class ParsedSalesLine:
    row: int
    order_ref: str
    customer_ref: str | None
    placed_at: datetime
    status: str
    currency: str
    sku: str
    product_id: str
    customer_id: str | None
    quantity: int
    unit_price: Decimal
    discount: Decimal
    unit_cost_at_sale: Decimal


@dataclass(frozen=True)
class ValidatedSalesCSV:
    preview: SalesImportPreview
    lines: list[ParsedSalesLine]


class CsvRowError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class SalesImportValidationError(ValueError):
    def __init__(self, preview: SalesImportPreview):
        self.preview = preview
        super().__init__("The CSV failed validation.")


class SalesImportConflictError(ValueError):
    pass


def _parse_money(row: dict[str | None, str | None], column: str) -> Decimal:
    raw_value = (row[column] or "").strip()
    try:
        value = Decimal(raw_value)
        rounded = value.quantize(CENT)
    except (InvalidOperation, ValueError) as error:
        raise CsvRowError("invalid_money", f"{column} must be a decimal amount.") from error
    if not value.is_finite() or rounded != value:
        raise CsvRowError("invalid_money", f"{column} must have at most two decimal places.")
    if value < 0:
        raise CsvRowError("negative_money", f"{column} cannot be negative.")
    if value > MAX_MONEY:
        raise CsvRowError("money_too_large", f"{column} exceeds the supported amount.")
    return value


def _existing_batch(
    session: Session, organization_id: str, store_id: str, source_sha256: str
) -> SalesImportBatch | None:
    return session.scalar(
        select(SalesImportBatch).where(
            SalesImportBatch.organization_id == organization_id,
            SalesImportBatch.store_id == store_id,
            SalesImportBatch.source_sha256 == source_sha256,
        )
    )


def _result_from_batch(batch: SalesImportBatch, *, already_imported: bool) -> SalesImportResult:
    return SalesImportResult(
        import_batch_id=batch.id,
        store_id=batch.store_id,
        source_sha256=batch.source_sha256,
        input_rows=batch.input_rows,
        order_count=batch.order_count,
        line_count=batch.line_count,
        created_at=batch.created_at,
        already_imported=already_imported,
    )


def preview_sales_csv(
    session: Session,
    organization_id: str,
    store: Store,
    content: bytes,
) -> ValidatedSalesCSV:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, store.id, source_sha256)
    if previous is not None:
        preview = SalesImportPreview(
            store_id=store.id,
            source_sha256=source_sha256,
            valid=True,
            input_rows=previous.input_rows,
            order_count=previous.order_count,
            line_count=previous.line_count,
            error_count=0,
            errors=[],
            already_imported=True,
            import_batch_id=previous.id,
        )
        return ValidatedSalesCSV(preview=preview, lines=[])

    errors: list[SalesImportIssue] = []
    error_count = 0

    def add_error(row: int | None, code: str, message: str) -> None:
        nonlocal error_count
        error_count += 1
        if len(errors) < MAX_REPORTED_ERRORS:
            errors.append(SalesImportIssue(row=row, code=code, message=message))

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        add_error(None, "invalid_encoding", "Upload must be UTF-8 or UTF-8 with a BOM.")
        return ValidatedSalesCSV(
            preview=SalesImportPreview(
                store_id=store.id,
                source_sha256=source_sha256,
                valid=False,
                input_rows=0,
                order_count=0,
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
    elif not set(EXPECTED_COLUMNS).issubset(reader.fieldnames) or set(reader.fieldnames) - set(
        EXPECTED_COLUMNS
    ) - set(OPTIONAL_COLUMNS):
        missing = sorted(set(EXPECTED_COLUMNS) - set(reader.fieldnames))
        extra = sorted(set(reader.fieldnames) - set(EXPECTED_COLUMNS) - set(OPTIONAL_COLUMNS))
        parts = []
        if missing:
            parts.append(f"missing columns: {', '.join(missing)}")
        if extra:
            parts.append(f"unexpected columns: {', '.join(extra)}")
        add_error(None, "invalid_header", "; ".join(parts))

    if error_count:
        return ValidatedSalesCSV(
            preview=SalesImportPreview(
                store_id=store.id,
                source_sha256=source_sha256,
                valid=False,
                input_rows=0,
                order_count=0,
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
        add_error(
            reader.line_num or None, "malformed_csv", "CSV quoting or row structure is invalid."
        )

    parsed_lines: list[ParsedSalesLine] = []
    for row_number, row in raw_rows:
        try:
            if None in row:
                raise CsvRowError("extra_values", "Row contains more values than header columns.")
            missing = [column for column in EXPECTED_COLUMNS if row.get(column) is None]
            if missing:
                raise CsvRowError(
                    "missing_values", f"Row is missing values for: {', '.join(missing)}."
                )

            order_ref = (row["order_ref"] or "").strip()
            if not order_ref or len(order_ref) > 100:
                raise CsvRowError("invalid_order_ref", "order_ref must be 1 to 100 characters.")

            customer_ref = (row.get("customer_ref") or "").strip() or None
            if customer_ref is not None and len(customer_ref) > 100:
                raise CsvRowError("invalid_customer_ref", "customer_ref must be at most 100 characters.")

            raw_date = (row["placed_at"] or "").strip()
            try:
                placed_at = datetime.fromisoformat(raw_date)
            except ValueError as error:
                raise CsvRowError(
                    "invalid_datetime", "placed_at must be an ISO 8601 datetime."
                ) from error
            if placed_at.tzinfo is None or placed_at.utcoffset() is None:
                raise CsvRowError("timezone_required", "placed_at must include a UTC offset.")
            placed_at = placed_at.astimezone(UTC)
            if placed_at > datetime.now(UTC):
                raise CsvRowError("future_order", "placed_at cannot be in the future.")

            order_status = (row["status"] or "").strip().lower()
            if order_status not in {"completed", "cancelled"}:
                raise CsvRowError("invalid_status", "status must be completed or cancelled.")

            currency = (row["currency"] or "").strip().upper()
            if currency != store.currency:
                raise CsvRowError(
                    "currency_mismatch",
                    f"currency must match the store currency ({store.currency}).",
                )

            sku = (row["sku"] or "").strip()
            if not sku or len(sku) > 80:
                raise CsvRowError("invalid_sku", "sku must be 1 to 80 characters.")

            raw_quantity = (row["quantity"] or "").strip()
            try:
                quantity = int(raw_quantity)
            except ValueError as error:
                raise CsvRowError(
                    "invalid_quantity", "quantity must be a positive whole number."
                ) from error
            if quantity < 1 or quantity > 1_000_000:
                raise CsvRowError("invalid_quantity", "quantity must be between 1 and 1,000,000.")

            unit_price = _parse_money(row, "unit_price")
            discount = _parse_money(row, "discount")
            unit_cost_at_sale = _parse_money(row, "unit_cost_at_sale")
            if discount > quantity * unit_price:
                raise CsvRowError(
                    "discount_exceeds_sales", "discount cannot exceed the line total."
                )

            parsed_lines.append(
                ParsedSalesLine(
                    row=row_number,
                    order_ref=order_ref,
                    customer_ref=customer_ref,
                    placed_at=placed_at,
                    status=order_status,
                    currency=currency,
                    sku=sku,
                    product_id="",
                    customer_id=None,
                    quantity=quantity,
                    unit_price=unit_price,
                    discount=discount,
                    unit_cost_at_sale=unit_cost_at_sale,
                )
            )
        except CsvRowError as error:
            add_error(row_number, error.code, str(error))

    refs: dict[str, ParsedSalesLine] = {}
    seen_skus: set[tuple[str, str]] = set()
    for line in parsed_lines:
        first = refs.setdefault(line.order_ref, line)
        if (first.placed_at, first.status, first.currency, first.customer_ref) != (
            line.placed_at,
            line.status,
            line.currency,
            line.customer_ref,
        ):
            add_error(
                line.row,
                "inconsistent_order",
                "Rows for the same order_ref must share placed_at, status, currency, and customer_ref.",
            )
        sku_key = (line.order_ref, line.sku)
        if sku_key in seen_skus:
            add_error(line.row, "duplicate_order_sku", "Each order may contain a SKU only once.")
        seen_skus.add(sku_key)

    if parsed_lines:
        existing_refs = set(
            session.scalars(
                select(Order.external_ref).where(
                    Order.store_id == store.id,
                    Order.external_ref.in_({line.order_ref for line in parsed_lines}),
                )
            )
        )
        for line in parsed_lines:
            if line.order_ref in existing_refs:
                add_error(line.row, "order_ref_exists", "order_ref already exists in this store.")

        products = session.scalars(
            select(Product).where(
                Product.organization_id == organization_id,
                Product.sku.in_({line.sku for line in parsed_lines}),
            )
        ).all()
        products_by_sku = {product.sku: product for product in products}
        customer_refs = {line.customer_ref for line in parsed_lines if line.customer_ref}
        customers = session.scalars(
            select(Customer).where(
                Customer.organization_id == organization_id,
                Customer.external_ref.in_(customer_refs),
            )
        ).all() if customer_refs else []
        customers_by_ref = {customer.external_ref: customer for customer in customers}
        resolved_lines = []
        for line in parsed_lines:
            product = products_by_sku.get(line.sku)
            if product is None:
                add_error(line.row, "unknown_sku", "sku does not belong to this organization.")
            else:
                customer_id = None
                if line.customer_ref:
                    customer = customers_by_ref.get(line.customer_ref)
                    if customer is None:
                        add_error(
                            line.row,
                            "unknown_customer_ref",
                            "customer_ref does not belong to this organization; import customers first.",
                        )
                        continue
                    customer_id = customer.id
                resolved_lines.append(
                    ParsedSalesLine(
                        **{**line.__dict__, "product_id": product.id, "customer_id": customer_id}
                    )
                )
        parsed_lines = resolved_lines

    input_rows = len(raw_rows)
    if input_rows == 0 and error_count == 0:
        add_error(None, "empty_import", "CSV has no data rows.")
    order_count = len({line.order_ref for line in parsed_lines})
    preview = SalesImportPreview(
        store_id=store.id,
        source_sha256=source_sha256,
        valid=error_count == 0 and input_rows > 0,
        input_rows=input_rows,
        order_count=order_count,
        line_count=len(parsed_lines),
        error_count=error_count,
        errors=errors,
    )
    return ValidatedSalesCSV(preview=preview, lines=parsed_lines)


def preview_sales_import(
    session: Session,
    organization_id: str,
    store: Store,
    content: bytes,
) -> SalesImportPreview:
    return preview_sales_csv(session, organization_id, store, content).preview


def commit_sales_import(
    session: Session,
    organization_id: str,
    user_subject: str,
    store: Store,
    content: bytes,
) -> SalesImportResult:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, store.id, source_sha256)
    if previous is not None:
        return _result_from_batch(previous, already_imported=True)

    validated = preview_sales_csv(session, organization_id, store, content)
    if not validated.preview.valid:
        raise SalesImportValidationError(validated.preview)

    order_groups: dict[str, list[ParsedSalesLine]] = {}
    for line in validated.lines:
        order_groups.setdefault(line.order_ref, []).append(line)

    order_ids = {order_ref: new_id() for order_ref in order_groups}
    orders = [
        Order(
            id=order_ids[order_ref],
            store_id=store.id,
            external_ref=order_ref,
            placed_at=lines[0].placed_at,
            status=lines[0].status,
            currency=lines[0].currency,
            customer_id=lines[0].customer_id,
        )
        for order_ref, lines in order_groups.items()
    ]
    order_lines = [
        OrderLine(
            id=new_id(),
            order_id=order_ids[line.order_ref],
            product_id=line.product_id,
            quantity=line.quantity,
            unit_price=line.unit_price,
            discount=line.discount,
            unit_cost_at_sale=line.unit_cost_at_sale,
        )
        for line in validated.lines
    ]
    batch = SalesImportBatch(
        id=new_id(),
        organization_id=organization_id,
        store_id=store.id,
        user_subject=user_subject,
        source_sha256=source_sha256,
        input_rows=validated.preview.input_rows,
        order_count=validated.preview.order_count,
        line_count=validated.preview.line_count,
        created_at=datetime.now(UTC),
    )
    try:
        session.add_all([*orders, *order_lines, batch])
        session.commit()
    except IntegrityError as error:
        session.rollback()
        previous = _existing_batch(session, organization_id, store.id, source_sha256)
        if previous is not None:
            return _result_from_batch(previous, already_imported=True)
        raise SalesImportConflictError(
            "Import conflicts with existing orders; no rows were committed."
        ) from error

    return _result_from_batch(batch, already_imported=False)

"""Customer imports and deterministic, tenant-scoped customer intelligence."""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from email.utils import parseaddr
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.models import (
    Customer,
    CustomerImportBatch,
    Order,
    OrderLine,
    Organization,
    Refund,
    RefundLine,
    Store,
    new_id,
)
from commerceos.services.sales_import import (
    MAX_IMPORT_ROWS,
    MAX_REPORTED_ERRORS,
)

CUSTOMER_COLUMNS = ("customer_ref", "name", "email")
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class CustomerImportIssue(BaseModel):
    row: int | None
    code: str
    message: str


class CustomerImportPreview(BaseModel):
    source_sha256: str
    valid: bool
    input_rows: int
    customers_created: int
    customers_updated: int
    error_count: int
    errors: list[CustomerImportIssue]
    already_imported: bool = False
    import_batch_id: str | None = None


class CustomerImportResult(BaseModel):
    import_batch_id: str
    source_sha256: str
    input_rows: int
    customers_created: int
    customers_updated: int
    created_at: datetime
    already_imported: bool


class CustomerImportHistoryItem(BaseModel):
    import_batch_id: str
    user_subject: str
    source_sha256: str
    input_rows: int
    customers_created: int
    customers_updated: int
    created_at: datetime


class CustomerCurrencyValue(BaseModel):
    currency: str
    orders_count: int
    refunds: Decimal
    net_sales: Decimal
    average_order_value: Decimal


class CustomerDirectoryItem(BaseModel):
    id: str
    customer_ref: str
    name: str
    email: str | None
    completed_orders: int
    last_order_at: datetime | None
    recency: str
    repeat_customer: bool
    spend_by_currency: list[CustomerCurrencyValue]


class CustomerDirectoryResponse(BaseModel):
    items: list[CustomerDirectoryItem]
    total_count: int
    limit: int
    offset: int


class CustomerRecentOrder(BaseModel):
    order_id: str
    order_ref: str
    placed_at: datetime
    status: str
    currency: str
    refunds: Decimal
    net_sales: Decimal
    store_name: str


class CustomerProfile(CustomerDirectoryItem):
    recent_orders: list[CustomerRecentOrder]


@dataclass(frozen=True)
class ParsedCustomer:
    row: int
    external_ref: str
    name: str
    email: str | None


@dataclass(frozen=True)
class ValidatedCustomerCSV:
    preview: CustomerImportPreview
    customers: list[ParsedCustomer]


class CustomerImportValidationError(ValueError):
    def __init__(self, preview: CustomerImportPreview):
        self.preview = preview
        super().__init__("The customer CSV failed validation.")


class CustomerImportConflictError(ValueError):
    pass


def _existing_batch(
    session: Session, organization_id: str, source_sha256: str
) -> CustomerImportBatch | None:
    return session.scalar(
        select(CustomerImportBatch).where(
            CustomerImportBatch.organization_id == organization_id,
            CustomerImportBatch.source_sha256 == source_sha256,
        )
    )


def _result_from_batch(
    batch: CustomerImportBatch, *, already_imported: bool
) -> CustomerImportResult:
    return CustomerImportResult(
        import_batch_id=batch.id,
        source_sha256=batch.source_sha256,
        input_rows=batch.input_rows,
        customers_created=batch.customers_created,
        customers_updated=batch.customers_updated,
        created_at=batch.created_at,
        already_imported=already_imported,
    )


def preview_customer_csv(
    session: Session, organization_id: str, content: bytes
) -> ValidatedCustomerCSV:
    digest = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, digest)
    if previous is not None:
        return ValidatedCustomerCSV(
            preview=CustomerImportPreview(
                source_sha256=digest,
                valid=True,
                input_rows=previous.input_rows,
                customers_created=previous.customers_created,
                customers_updated=previous.customers_updated,
                error_count=0,
                errors=[],
                already_imported=True,
                import_batch_id=previous.id,
            ),
            customers=[],
        )

    errors: list[CustomerImportIssue] = []
    error_count = 0

    def add_error(row: int | None, code: str, message: str) -> None:
        nonlocal error_count
        error_count += 1
        if len(errors) < MAX_REPORTED_ERRORS:
            errors.append(CustomerImportIssue(row=row, code=code, message=message))

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        add_error(None, "invalid_encoding", "Upload must be UTF-8 or UTF-8 with a BOM.")
        return ValidatedCustomerCSV(
            CustomerImportPreview(
                source_sha256=digest, valid=False, input_rows=0, customers_created=0,
                customers_updated=0, error_count=error_count, errors=errors,
            ),
            [],
        )

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames is None:
        add_error(None, "missing_header", "CSV must contain the required header row.")
    elif len(reader.fieldnames) != len(set(reader.fieldnames)):
        add_error(None, "duplicate_header", "CSV headers must be unique.")
    elif set(reader.fieldnames) != set(CUSTOMER_COLUMNS):
        missing = sorted(set(CUSTOMER_COLUMNS) - set(reader.fieldnames))
        extra = sorted(set(reader.fieldnames) - set(CUSTOMER_COLUMNS))
        detail = []
        if missing:
            detail.append(f"missing columns: {', '.join(missing)}")
        if extra:
            detail.append(f"unexpected columns: {', '.join(extra)}")
        add_error(None, "invalid_header", "; ".join(detail))
    if error_count:
        return ValidatedCustomerCSV(
            CustomerImportPreview(
                source_sha256=digest, valid=False, input_rows=0, customers_created=0,
                customers_updated=0, error_count=error_count, errors=errors,
            ),
            [],
        )

    rows: list[tuple[int, dict[str | None, str | None]]] = []
    try:
        for row_number, row in enumerate(reader, start=2):
            if row_number - 1 > MAX_IMPORT_ROWS:
                add_error(None, "row_limit_exceeded", f"CSV cannot exceed {MAX_IMPORT_ROWS} rows.")
                break
            rows.append((row_number, row))
    except csv.Error:
        add_error(reader.line_num or None, "malformed_csv", "CSV quoting or row structure is invalid.")

    parsed: list[ParsedCustomer] = []
    seen: set[str] = set()
    for row_number, row in rows:
        if None in row:
            add_error(row_number, "extra_values", "Row contains more values than header columns.")
            continue
        if any(row.get(column) is None for column in CUSTOMER_COLUMNS):
            add_error(row_number, "missing_values", "Row must include customer_ref, name, and email fields.")
            continue
        external_ref = (row["customer_ref"] or "").strip()
        name = (row["name"] or "").strip()
        email = (row["email"] or "").strip().lower() or None
        if not external_ref or len(external_ref) > 100:
            add_error(row_number, "invalid_customer_ref", "customer_ref must be 1 to 100 characters.")
            continue
        if not name or len(name) > 160:
            add_error(row_number, "invalid_name", "name must be 1 to 160 characters.")
            continue
        if email is not None:
            parsed_email = parseaddr(email)[1]
            if len(email) > 254 or parsed_email != email or EMAIL_PATTERN.fullmatch(email) is None:
                add_error(row_number, "invalid_email", "email must be a valid address of at most 254 characters.")
                continue
        if external_ref in seen:
            add_error(row_number, "duplicate_customer_ref", "Each customer_ref may appear only once per file.")
            continue
        seen.add(external_ref)
        parsed.append(ParsedCustomer(row_number, external_ref, name, email))

    existing = session.scalars(
        select(Customer).where(
            Customer.organization_id == organization_id,
            Customer.external_ref.in_({customer.external_ref for customer in parsed}),
        )
    ).all() if parsed else []
    existing_by_ref = {customer.external_ref: customer for customer in existing}
    creates = 0
    updates = 0
    for customer in parsed:
        current = existing_by_ref.get(customer.external_ref)
        if current is None:
            creates += 1
        elif current.name != customer.name or current.email != customer.email:
            updates += 1

    if not rows and not error_count:
        add_error(None, "empty_import", "CSV has no data rows.")
    input_rows = len(rows)
    preview = CustomerImportPreview(
        source_sha256=digest,
        valid=error_count == 0 and input_rows > 0,
        input_rows=input_rows,
        customers_created=creates,
        customers_updated=updates,
        error_count=error_count,
        errors=errors,
    )
    return ValidatedCustomerCSV(preview=preview, customers=parsed)


def preview_customer_import(session: Session, organization_id: str, content: bytes) -> CustomerImportPreview:
    return preview_customer_csv(session, organization_id, content).preview


def commit_customer_import(
    session: Session, organization_id: str, user_subject: str, content: bytes
) -> CustomerImportResult:
    digest = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, digest)
    if previous is not None:
        return _result_from_batch(previous, already_imported=True)
    validated = preview_customer_csv(session, organization_id, content)
    if not validated.preview.valid:
        raise CustomerImportValidationError(validated.preview)

    existing = session.scalars(
        select(Customer).where(
            Customer.organization_id == organization_id,
            Customer.external_ref.in_({customer.external_ref for customer in validated.customers}),
        )
    ).all()
    existing_by_ref = {customer.external_ref: customer for customer in existing}
    for imported in validated.customers:
        current = existing_by_ref.get(imported.external_ref)
        if current is None:
            current = Customer(
                id=new_id(),
                organization_id=organization_id,
                external_ref=imported.external_ref,
                name=imported.name,
                email=imported.email,
            )
            session.add(current)
        else:
            current.name = imported.name
            current.email = imported.email

    preview = validated.preview
    batch = CustomerImportBatch(
        id=new_id(),
        organization_id=organization_id,
        user_subject=user_subject,
        source_sha256=digest,
        input_rows=preview.input_rows,
        customers_created=preview.customers_created,
        customers_updated=preview.customers_updated,
        created_at=datetime.now(UTC),
    )
    session.add(batch)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        previous = _existing_batch(session, organization_id, digest)
        if previous is not None:
            return _result_from_batch(previous, already_imported=True)
        raise CustomerImportConflictError(
            "Import conflicts with concurrent customer updates; no changes were committed."
        ) from error
    return _result_from_batch(batch, already_imported=False)


def list_customer_import_history(
    session: Session, organization_id: str, limit: int = 10
) -> list[CustomerImportHistoryItem]:
    batches = session.scalars(
        select(CustomerImportBatch)
        .where(CustomerImportBatch.organization_id == organization_id)
        .order_by(CustomerImportBatch.created_at.desc(), CustomerImportBatch.id)
        .limit(limit)
    )
    return [
        CustomerImportHistoryItem(
            import_batch_id=batch.id,
            user_subject=batch.user_subject,
            source_sha256=batch.source_sha256,
            input_rows=batch.input_rows,
            customers_created=batch.customers_created,
            customers_updated=batch.customers_updated,
            created_at=batch.created_at,
        )
        for batch in batches
    ]


def _local_day(value: datetime, timezone: ZoneInfo) -> date:
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(timezone).date()


def _recency(last_order_at: datetime | None, today: date, timezone: ZoneInfo) -> str:
    if last_order_at is None:
        return "no_orders"
    age_days = (today - _local_day(last_order_at, timezone)).days
    if age_days <= 30:
        return "recent"
    if age_days <= 90:
        return "cooling"
    return "dormant"


def _directory_data(
    session: Session,
    organization_id: str,
    customers: list[Customer],
    organization: Organization,
) -> list[CustomerDirectoryItem]:
    if not customers:
        return []
    customer_ids = [customer.id for customer in customers]
    aggregates = session.execute(
        select(
            Order.customer_id,
            Order.currency,
            func.count(func.distinct(Order.id)).label("orders_count"),
            func.max(Order.placed_at).label("last_order_at"),
            func.sum(OrderLine.quantity * OrderLine.unit_price - OrderLine.discount).label("net_sales"),
        )
        .join(Store, Store.id == Order.store_id)
        .join(OrderLine, OrderLine.order_id == Order.id)
        .where(
            Store.organization_id == organization_id,
            Order.customer_id.in_(customer_ids),
            Order.status == "completed",
        )
        .group_by(Order.customer_id, Order.currency)
    ).all()
    by_customer: dict[str, list[CustomerCurrencyValue]] = {}
    orders_by_customer: dict[str, int] = {}
    last_by_customer: dict[str, datetime] = {}
    refund_rows = session.execute(
        select(
            Order.customer_id,
            Order.currency,
            func.sum(RefundLine.refund_amount).label("refunds"),
        )
        .join(Refund, and_(Refund.order_id == Order.id, Refund.store_id == Order.store_id))
        .join(RefundLine, RefundLine.refund_id == Refund.id)
        .join(Store, Store.id == Refund.store_id)
        .where(
            Store.organization_id == organization_id,
            Order.customer_id.in_(customer_ids),
            Order.status == "completed",
            Refund.refunded_at <= datetime.now(UTC),
        )
        .group_by(Order.customer_id, Order.currency)
    ).all()
    refunds_by_customer_currency = {
        (row.customer_id, row.currency): Decimal(row.refunds or 0) for row in refund_rows
    }
    for row in aggregates:
        customer_id = row.customer_id
        count = int(row.orders_count)
        refunds = refunds_by_customer_currency.get((customer_id, row.currency), Decimal("0.00"))
        net_sales = Decimal(row.net_sales or 0) - refunds
        by_customer.setdefault(customer_id, []).append(
            CustomerCurrencyValue(
                currency=row.currency,
                orders_count=count,
                refunds=refunds,
                net_sales=net_sales,
                average_order_value=(net_sales / count).quantize(Decimal("0.01")),
            )
        )
        orders_by_customer[customer_id] = orders_by_customer.get(customer_id, 0) + count
        if row.last_order_at and (
            customer_id not in last_by_customer or row.last_order_at > last_by_customer[customer_id]
        ):
            last_by_customer[customer_id] = row.last_order_at

    timezone = ZoneInfo(organization.reporting_timezone or "UTC")
    today = datetime.now(timezone).date()
    items = []
    for customer in customers:
        last_order_at = last_by_customer.get(customer.id)
        count = orders_by_customer.get(customer.id, 0)
        values = sorted(by_customer.get(customer.id, []), key=lambda value: value.currency)
        items.append(
            CustomerDirectoryItem(
                id=customer.id,
                customer_ref=customer.external_ref,
                name=customer.name,
                email=customer.email,
                completed_orders=count,
                last_order_at=last_order_at,
                recency=_recency(last_order_at, today, timezone),
                repeat_customer=count >= 2,
                spend_by_currency=values,
            )
        )
    return items


def list_customers(
    session: Session,
    organization_id: str,
    *,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> CustomerDirectoryResponse:
    statement = select(Customer).where(Customer.organization_id == organization_id)
    count_statement = select(func.count()).select_from(Customer).where(
        Customer.organization_id == organization_id
    )
    if search:
        literal_search = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{literal_search}%"
        condition = (
            Customer.name.ilike(pattern, escape="\\")
            | Customer.external_ref.ilike(pattern, escape="\\")
            | Customer.email.ilike(pattern, escape="\\")
        )
        statement = statement.where(condition)
        count_statement = count_statement.where(condition)
    total_count = session.scalar(count_statement) or 0
    customers = session.scalars(
        statement.order_by(func.lower(Customer.name), Customer.id).offset(offset).limit(limit)
    ).all()
    organization = session.get(Organization, organization_id)
    if organization is None:
        return CustomerDirectoryResponse(items=[], total_count=0, limit=limit, offset=offset)
    return CustomerDirectoryResponse(
        items=_directory_data(session, organization_id, customers, organization),
        total_count=total_count,
        limit=limit,
        offset=offset,
    )


def get_customer_profile(
    session: Session, organization_id: str, customer_id: str
) -> CustomerProfile | None:
    customer = session.scalar(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == organization_id,
        )
    )
    if customer is None:
        return None
    organization = session.get(Organization, organization_id)
    if organization is None:
        return None
    directory = _directory_data(session, organization_id, [customer], organization)
    if not directory:
        return None
    recent_rows = session.execute(
        select(
            Order.id.label("order_id"),
            Order.external_ref,
            Order.placed_at,
            Order.status,
            Order.currency,
            Store.name.label("store_name"),
            func.coalesce(
                func.sum(OrderLine.quantity * OrderLine.unit_price - OrderLine.discount), 0
            ).label("net_sales"),
        )
        .join(Store, Store.id == Order.store_id)
        .outerjoin(OrderLine, OrderLine.order_id == Order.id)
        .where(Store.organization_id == organization_id, Order.customer_id == customer.id)
        .group_by(Order.id, Store.name)
        .order_by(Order.placed_at.desc(), Order.id)
        .limit(10)
    ).all()
    order_ids = [row.order_id for row in recent_rows]
    recent_refunds = {
        row.order_id: Decimal(row.refunds or 0)
        for row in session.execute(
            select(Refund.order_id.label("order_id"), func.sum(RefundLine.refund_amount).label("refunds"))
            .join(RefundLine, RefundLine.refund_id == Refund.id)
            .join(Order, and_(Order.id == Refund.order_id, Order.store_id == Refund.store_id))
            .join(Store, Store.id == Refund.store_id)
            .where(
                Store.organization_id == organization_id,
                Order.id.in_(order_ids),
                Refund.order_id.in_(order_ids),
                Refund.refunded_at <= datetime.now(UTC),
            )
            .group_by(Refund.order_id)
        )
    } if order_ids else {}
    item = directory[0]
    return CustomerProfile(
        **item.model_dump(),
        recent_orders=[
            CustomerRecentOrder(
                order_id=row.order_id,
                order_ref=row.external_ref,
                placed_at=row.placed_at,
                status=row.status,
                currency=row.currency,
                refunds=recent_refunds.get(row.order_id, Decimal("0.00")),
                net_sales=(
                    Decimal(row.net_sales) - recent_refunds.get(row.order_id, Decimal("0.00"))
                    if row.status == "completed"
                    else Decimal("0.00")
                ),
                store_name=row.store_name,
            )
            for row in recent_rows
        ],
    )

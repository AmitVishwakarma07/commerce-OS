import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.models import (
    InventoryImportBatch,
    InventorySnapshot,
    Product,
    Store,
    new_id,
)

INVENTORY_COLUMNS = ("observed_at", "sku", "on_hand", "reserved", "incoming")
MAX_INVENTORY_IMPORT_ROWS = 20_000
MAX_REPORTED_ERRORS = 100
MAX_STOCK_COUNT = 2_147_483_647


class InventoryImportIssue(BaseModel):
    row: int | None
    code: str
    message: str


class InventoryImportPreview(BaseModel):
    store_id: str
    source_sha256: str
    valid: bool
    snapshot_at: datetime | None
    input_rows: int
    products_count: int
    error_count: int
    errors: list[InventoryImportIssue]
    already_imported: bool = False
    import_batch_id: str | None = None


class InventoryImportResult(BaseModel):
    import_batch_id: str
    store_id: str
    source_sha256: str
    snapshot_at: datetime
    input_rows: int
    products_count: int
    created_at: datetime
    already_imported: bool


class InventoryImportHistoryItem(BaseModel):
    import_batch_id: str
    store_id: str
    user_subject: str
    source_sha256: str
    snapshot_at: datetime
    input_rows: int
    created_at: datetime


@dataclass(frozen=True)
class ParsedInventoryRow:
    row: int
    sku: str
    product_id: str
    on_hand: int
    reserved: int
    incoming: int


@dataclass(frozen=True)
class ValidatedInventoryCSV:
    preview: InventoryImportPreview
    snapshot_at: datetime | None
    rows: list[ParsedInventoryRow]


class InventoryCsvRowError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class InventoryImportValidationError(ValueError):
    def __init__(self, preview: InventoryImportPreview):
        self.preview = preview
        super().__init__("The inventory CSV failed validation.")


class InventoryImportConflictError(ValueError):
    pass


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_stock_count(row: dict[str | None, str | None], column: str) -> int:
    raw_value = (row[column] or "").strip()
    if (
        not raw_value.isascii()
        or not raw_value.isdecimal()
        or len(raw_value) > len(str(MAX_STOCK_COUNT))
    ):
        raise InventoryCsvRowError("invalid_stock_count", f"{column} must be a whole number.")
    value = int(raw_value)
    if value > MAX_STOCK_COUNT:
        raise InventoryCsvRowError(
            "invalid_stock_count", f"{column} must be between 0 and {MAX_STOCK_COUNT}."
        )
    return value


def _existing_batch(
    session: Session, organization_id: str, store_id: str, source_sha256: str
) -> InventoryImportBatch | None:
    return session.scalar(
        select(InventoryImportBatch).where(
            InventoryImportBatch.organization_id == organization_id,
            InventoryImportBatch.store_id == store_id,
            InventoryImportBatch.source_sha256 == source_sha256,
        )
    )


def _result_from_batch(
    batch: InventoryImportBatch, *, already_imported: bool
) -> InventoryImportResult:
    return InventoryImportResult(
        import_batch_id=batch.id,
        store_id=batch.store_id,
        source_sha256=batch.source_sha256,
        snapshot_at=_as_utc(batch.snapshot_at),
        input_rows=batch.input_rows,
        products_count=batch.input_rows,
        created_at=_as_utc(batch.created_at),
        already_imported=already_imported,
    )


def validate_inventory_csv(
    session: Session,
    organization_id: str,
    store: Store,
    content: bytes,
) -> ValidatedInventoryCSV:
    source_sha256 = hashlib.sha256(content).hexdigest()
    errors: list[InventoryImportIssue] = []
    error_count = 0

    def add_error(row: int | None, code: str, message: str) -> None:
        nonlocal error_count
        error_count += 1
        if len(errors) < MAX_REPORTED_ERRORS:
            errors.append(InventoryImportIssue(row=row, code=code, message=message))

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        add_error(None, "invalid_encoding", "Upload must be UTF-8 or UTF-8 with a BOM.")
        text = ""

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if error_count == 0:
        if reader.fieldnames is None:
            add_error(None, "missing_header", "CSV must contain the required header row.")
        elif len(reader.fieldnames) != len(set(reader.fieldnames)):
            add_error(None, "duplicate_header", "CSV headers must be unique.")
        elif set(reader.fieldnames) != set(INVENTORY_COLUMNS):
            missing = sorted(set(INVENTORY_COLUMNS) - set(reader.fieldnames))
            extra = sorted(set(reader.fieldnames) - set(INVENTORY_COLUMNS))
            parts = []
            if missing:
                parts.append(f"missing columns: {', '.join(missing)}")
            if extra:
                parts.append(f"unexpected columns: {', '.join(extra)}")
            add_error(None, "invalid_header", "; ".join(parts))

    raw_rows: list[tuple[int, dict[str | None, str | None]]] = []
    if error_count == 0:
        try:
            for row_number, row in enumerate(reader, start=2):
                if row_number - 1 > MAX_INVENTORY_IMPORT_ROWS:
                    add_error(
                        None,
                        "row_limit_exceeded",
                        f"CSV cannot exceed {MAX_INVENTORY_IMPORT_ROWS} rows.",
                    )
                    break
                raw_rows.append((row_number, row))
        except csv.Error:
            add_error(reader.line_num or None, "malformed_csv", "CSV quoting or row structure is invalid.")

    rows: list[ParsedInventoryRow] = []
    seen_skus: set[str] = set()
    snapshot_at: datetime | None = None
    for row_number, row in raw_rows:
        try:
            if None in row:
                raise InventoryCsvRowError("extra_values", "Row contains more values than header columns.")
            missing = [column for column in INVENTORY_COLUMNS if row.get(column) is None]
            if missing:
                raise InventoryCsvRowError(
                    "missing_values", f"Row is missing values for: {', '.join(missing)}."
                )

            raw_timestamp = (row["observed_at"] or "").strip()
            try:
                observed_at = datetime.fromisoformat(raw_timestamp)
            except ValueError as error:
                raise InventoryCsvRowError(
                    "invalid_datetime", "observed_at must be an ISO 8601 datetime."
                ) from error
            if observed_at.tzinfo is None or observed_at.utcoffset() is None:
                raise InventoryCsvRowError(
                    "timezone_required", "observed_at must include a UTC offset."
                )
            observed_at = observed_at.astimezone(UTC)
            if snapshot_at is None:
                snapshot_at = observed_at
            elif observed_at != snapshot_at:
                raise InventoryCsvRowError(
                    "inconsistent_snapshot_time", "All rows must share the same observed_at time."
                )

            sku = (row["sku"] or "").strip()
            if not sku or len(sku) > 80:
                raise InventoryCsvRowError("invalid_sku", "sku must be 1 to 80 characters.")
            if sku in seen_skus:
                raise InventoryCsvRowError("duplicate_sku", "Each SKU may appear once per snapshot.")
            seen_skus.add(sku)

            rows.append(
                ParsedInventoryRow(
                    row=row_number,
                    sku=sku,
                    product_id="",
                    on_hand=_parse_stock_count(row, "on_hand"),
                    reserved=_parse_stock_count(row, "reserved"),
                    incoming=_parse_stock_count(row, "incoming"),
                )
            )
        except InventoryCsvRowError as error:
            add_error(row_number, error.code, str(error))

    if rows and snapshot_at is not None:
        products = session.scalars(
            select(Product).where(
                Product.organization_id == organization_id,
                Product.sku.in_({row.sku for row in rows}),
            )
        ).all()
        products_by_sku = {product.sku: product for product in products}
        resolved_rows = []
        for row in rows:
            product = products_by_sku.get(row.sku)
            if product is None:
                add_error(row.row, "unknown_sku", "sku does not belong to this organization.")
            else:
                resolved_rows.append(
                    ParsedInventoryRow(
                        row=row.row,
                        sku=row.sku,
                        product_id=product.id,
                        on_hand=row.on_hand,
                        reserved=row.reserved,
                        incoming=row.incoming,
                    )
                )
        rows = resolved_rows

        existing_product_ids = set(
            session.scalars(
                select(InventorySnapshot.product_id).where(
                    InventorySnapshot.store_id == store.id,
                    InventorySnapshot.observed_at == snapshot_at,
                    InventorySnapshot.product_id.in_({row.product_id for row in rows}),
                )
            )
        ) if rows else set()
        for row in rows:
            if row.product_id in existing_product_ids:
                add_error(
                    row.row,
                    "snapshot_exists",
                    "This store already has a snapshot for this SKU at observed_at.",
                )

    input_rows = len(raw_rows)
    if input_rows == 0 and error_count == 0:
        add_error(None, "empty_import", "CSV has no inventory rows.")
    preview = InventoryImportPreview(
        store_id=store.id,
        source_sha256=source_sha256,
        valid=error_count == 0 and input_rows > 0,
        snapshot_at=snapshot_at,
        input_rows=input_rows,
        products_count=len(rows),
        error_count=error_count,
        errors=errors,
    )
    return ValidatedInventoryCSV(preview=preview, snapshot_at=snapshot_at, rows=rows)


def preview_inventory_import(
    session: Session,
    organization_id: str,
    store: Store,
    content: bytes,
) -> InventoryImportPreview:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, store.id, source_sha256)
    if previous is not None:
        return InventoryImportPreview(
            store_id=store.id,
            source_sha256=source_sha256,
            valid=True,
            snapshot_at=previous.snapshot_at,
            input_rows=previous.input_rows,
            products_count=previous.input_rows,
            error_count=0,
            errors=[],
            already_imported=True,
            import_batch_id=previous.id,
        )
    return validate_inventory_csv(session, organization_id, store, content).preview


def commit_inventory_import(
    session: Session,
    organization_id: str,
    user_subject: str,
    store: Store,
    content: bytes,
) -> InventoryImportResult:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, store.id, source_sha256)
    if previous is not None:
        return _result_from_batch(previous, already_imported=True)

    validated = validate_inventory_csv(session, organization_id, store, content)
    if not validated.preview.valid or validated.snapshot_at is None:
        raise InventoryImportValidationError(validated.preview)

    snapshots = [
        InventorySnapshot(
            id=new_id(),
            store_id=store.id,
            product_id=row.product_id,
            observed_at=validated.snapshot_at,
            on_hand=row.on_hand,
            reserved=row.reserved,
            incoming=row.incoming,
        )
        for row in validated.rows
    ]
    batch = InventoryImportBatch(
        id=new_id(),
        organization_id=organization_id,
        store_id=store.id,
        user_subject=user_subject,
        source_sha256=source_sha256,
        snapshot_at=validated.snapshot_at,
        input_rows=validated.preview.input_rows,
        created_at=datetime.now(UTC),
    )
    try:
        session.add_all([*snapshots, batch])
        session.commit()
    except IntegrityError as error:
        session.rollback()
        previous = _existing_batch(session, organization_id, store.id, source_sha256)
        if previous is not None:
            return _result_from_batch(previous, already_imported=True)
        raise InventoryImportConflictError(
            "Inventory changed during import; no snapshots were committed. Preview the CSV again."
        ) from error

    return _result_from_batch(batch, already_imported=False)


def list_inventory_import_history(
    session: Session,
    organization_id: str,
    limit: int = 10,
) -> list[InventoryImportHistoryItem]:
    batches = session.scalars(
        select(InventoryImportBatch)
        .where(InventoryImportBatch.organization_id == organization_id)
        .order_by(InventoryImportBatch.created_at.desc(), InventoryImportBatch.id)
        .limit(limit)
    )
    return [
        InventoryImportHistoryItem(
            import_batch_id=batch.id,
            store_id=batch.store_id,
            user_subject=batch.user_subject,
            source_sha256=batch.source_sha256,
            snapshot_at=_as_utc(batch.snapshot_at),
            input_rows=batch.input_rows,
            created_at=_as_utc(batch.created_at),
        )
        for batch in batches
    ]

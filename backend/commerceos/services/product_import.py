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

from commerceos.models import Product, ProductImportBatch, new_id

PRODUCT_COLUMNS = ("sku", "name", "category", "unit_cost")
MAX_PRODUCT_IMPORT_ROWS = 20_000
MAX_REPORTED_ERRORS = 100
MAX_MONEY = Decimal("9999999999.99")
CENT = Decimal("0.01")


class ProductImportIssue(BaseModel):
    row: int | None
    code: str
    message: str


class ProductImportPreview(BaseModel):
    source_sha256: str
    valid: bool
    input_rows: int
    products_created: int
    products_updated: int
    error_count: int
    errors: list[ProductImportIssue]
    already_imported: bool = False
    import_batch_id: str | None = None


class ProductImportResult(BaseModel):
    import_batch_id: str
    source_sha256: str
    input_rows: int
    products_created: int
    products_updated: int
    created_at: datetime
    already_imported: bool


class ProductImportHistoryItem(BaseModel):
    import_batch_id: str
    user_subject: str
    source_sha256: str
    input_rows: int
    products_created: int
    products_updated: int
    created_at: datetime


@dataclass(frozen=True)
class ProductImportRow:
    row: int
    sku: str
    name: str
    category: str
    unit_cost: Decimal


@dataclass(frozen=True)
class ValidatedProductCSV:
    preview: ProductImportPreview
    rows: list[ProductImportRow]


class ProductCsvRowError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class ProductImportValidationError(ValueError):
    def __init__(self, preview: ProductImportPreview):
        self.preview = preview
        super().__init__("The product CSV failed validation.")


class ProductImportConflictError(ValueError):
    pass


def _existing_batch(
    session: Session, organization_id: str, source_sha256: str
) -> ProductImportBatch | None:
    return session.scalar(
        select(ProductImportBatch).where(
            ProductImportBatch.organization_id == organization_id,
            ProductImportBatch.source_sha256 == source_sha256,
        )
    )


def _result_from_batch(batch: ProductImportBatch, *, already_imported: bool) -> ProductImportResult:
    return ProductImportResult(
        import_batch_id=batch.id,
        source_sha256=batch.source_sha256,
        input_rows=batch.input_rows,
        products_created=batch.products_created,
        products_updated=batch.products_updated,
        created_at=batch.created_at,
        already_imported=already_imported,
    )


def _parse_unit_cost(raw_value: str) -> Decimal:
    try:
        value = Decimal(raw_value.strip())
        rounded = value.quantize(CENT)
    except (InvalidOperation, ValueError) as error:
        raise ProductCsvRowError(
            "invalid_unit_cost", "unit_cost must be a decimal amount."
        ) from error
    if not value.is_finite() or rounded != value:
        raise ProductCsvRowError(
            "invalid_unit_cost", "unit_cost must have at most two decimal places."
        )
    if value < 0:
        raise ProductCsvRowError("negative_unit_cost", "unit_cost cannot be negative.")
    if value > MAX_MONEY:
        raise ProductCsvRowError("unit_cost_too_large", "unit_cost exceeds the supported amount.")
    return value


def validate_product_csv(
    session: Session,
    organization_id: str,
    content: bytes,
) -> ValidatedProductCSV:
    source_sha256 = hashlib.sha256(content).hexdigest()
    errors: list[ProductImportIssue] = []
    error_count = 0

    def add_error(row: int | None, code: str, message: str) -> None:
        nonlocal error_count
        error_count += 1
        if len(errors) < MAX_REPORTED_ERRORS:
            errors.append(ProductImportIssue(row=row, code=code, message=message))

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
        elif set(reader.fieldnames) != set(PRODUCT_COLUMNS):
            missing = sorted(set(PRODUCT_COLUMNS) - set(reader.fieldnames))
            extra = sorted(set(reader.fieldnames) - set(PRODUCT_COLUMNS))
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
                if row_number - 1 > MAX_PRODUCT_IMPORT_ROWS:
                    add_error(
                        None,
                        "row_limit_exceeded",
                        f"CSV cannot exceed {MAX_PRODUCT_IMPORT_ROWS} rows.",
                    )
                    break
                raw_rows.append((row_number, row))
        except csv.Error:
            add_error(
                reader.line_num or None, "malformed_csv", "CSV quoting or row structure is invalid."
            )

    rows: list[ProductImportRow] = []
    seen_skus: set[str] = set()
    for row_number, row in raw_rows:
        try:
            if None in row:
                raise ProductCsvRowError(
                    "extra_values", "Row contains more values than header columns."
                )
            missing = [column for column in PRODUCT_COLUMNS if row.get(column) is None]
            if missing:
                raise ProductCsvRowError(
                    "missing_values", f"Row is missing values for: {', '.join(missing)}."
                )

            sku = (row["sku"] or "").strip()
            if not sku or len(sku) > 80:
                raise ProductCsvRowError("invalid_sku", "sku must be 1 to 80 characters.")
            if sku in seen_skus:
                raise ProductCsvRowError("duplicate_sku", "Each SKU may appear once in the CSV.")
            seen_skus.add(sku)

            name = (row["name"] or "").strip()
            if not name or len(name) > 200:
                raise ProductCsvRowError("invalid_name", "name must be 1 to 200 characters.")
            category = (row["category"] or "").strip()
            if not category or len(category) > 100:
                raise ProductCsvRowError(
                    "invalid_category", "category must be 1 to 100 characters."
                )
            unit_cost = _parse_unit_cost(row["unit_cost"] or "")
            rows.append(
                ProductImportRow(
                    row=row_number,
                    sku=sku,
                    name=name,
                    category=category,
                    unit_cost=unit_cost,
                )
            )
        except ProductCsvRowError as error:
            add_error(row_number, error.code, str(error))

    existing = {}
    if rows:
        products = session.scalars(
            select(Product).where(
                Product.organization_id == organization_id,
                Product.sku.in_({row.sku for row in rows}),
            )
        ).all()
        existing = {product.sku: product for product in products}

    input_rows = len(raw_rows)
    if input_rows == 0 and error_count == 0:
        add_error(None, "empty_import", "CSV has no product rows.")
    preview = ProductImportPreview(
        source_sha256=source_sha256,
        valid=error_count == 0 and input_rows > 0,
        input_rows=input_rows,
        products_created=sum(row.sku not in existing for row in rows),
        products_updated=sum(row.sku in existing for row in rows),
        error_count=error_count,
        errors=errors,
    )
    return ValidatedProductCSV(preview=preview, rows=rows)


def preview_product_import(
    session: Session,
    organization_id: str,
    content: bytes,
) -> ProductImportPreview:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, source_sha256)
    if previous is not None:
        return ProductImportPreview(
            source_sha256=source_sha256,
            valid=True,
            input_rows=previous.input_rows,
            products_created=previous.products_created,
            products_updated=previous.products_updated,
            error_count=0,
            errors=[],
            already_imported=True,
            import_batch_id=previous.id,
        )
    return validate_product_csv(session, organization_id, content).preview


def commit_product_import(
    session: Session,
    organization_id: str,
    user_subject: str,
    content: bytes,
) -> ProductImportResult:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, source_sha256)
    if previous is not None:
        return _result_from_batch(previous, already_imported=True)

    validated = validate_product_csv(session, organization_id, content)
    if not validated.preview.valid:
        raise ProductImportValidationError(validated.preview)

    products = session.scalars(
        select(Product).where(
            Product.organization_id == organization_id,
            Product.sku.in_({row.sku for row in validated.rows}),
        )
    ).all()
    existing = {product.sku: product for product in products}
    new_products = []
    for row in validated.rows:
        product = existing.get(row.sku)
        if product is None:
            new_products.append(
                Product(
                    id=new_id(),
                    organization_id=organization_id,
                    sku=row.sku,
                    name=row.name,
                    category=row.category,
                    unit_cost=row.unit_cost,
                )
            )
        else:
            product.name = row.name
            product.category = row.category
            product.unit_cost = row.unit_cost

    batch = ProductImportBatch(
        id=new_id(),
        organization_id=organization_id,
        user_subject=user_subject,
        source_sha256=source_sha256,
        input_rows=validated.preview.input_rows,
        products_created=len(new_products),
        products_updated=len(validated.rows) - len(new_products),
        created_at=datetime.now(UTC),
    )
    try:
        session.add_all([*new_products, batch])
        session.commit()
    except IntegrityError as error:
        session.rollback()
        previous = _existing_batch(session, organization_id, source_sha256)
        if previous is not None:
            return _result_from_batch(previous, already_imported=True)
        raise ProductImportConflictError(
            "Catalog changed during import; no products were committed. Preview the CSV again."
        ) from error

    return _result_from_batch(batch, already_imported=False)


def list_product_import_history(
    session: Session,
    organization_id: str,
    limit: int = 10,
) -> list[ProductImportHistoryItem]:
    batches = session.scalars(
        select(ProductImportBatch)
        .where(ProductImportBatch.organization_id == organization_id)
        .order_by(ProductImportBatch.created_at.desc(), ProductImportBatch.id)
        .limit(limit)
    )
    return [
        ProductImportHistoryItem(
            import_batch_id=batch.id,
            user_subject=batch.user_subject,
            source_sha256=batch.source_sha256,
            input_rows=batch.input_rows,
            products_created=batch.products_created,
            products_updated=batch.products_updated,
            created_at=batch.created_at,
        )
        for batch in batches
    ]

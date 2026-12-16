"""Validate, commit, and audit organization-scoped expense CSV records."""

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.models import Expense, ExpenseImportBatch, new_id
from commerceos.services.sales_import import (
    CENT,
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    MAX_MONEY,
    MAX_REPORTED_ERRORS,
    CsvRowError,
    SalesImportIssue,
)

EXPECTED_COLUMNS = ("expense_ref", "incurred_at", "currency", "category", "description", "amount")
CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$", flags=re.ASCII)


def _parse_expense_amount(row: dict[str | None, str | None]) -> Decimal:
    raw_value = (row["amount"] or "").strip()
    try:
        amount = Decimal(raw_value)
        rounded = amount.quantize(CENT)
    except (InvalidOperation, ValueError) as error:
        raise CsvRowError("invalid_money", "amount must be a decimal amount.") from error
    if not amount.is_finite() or rounded != amount:
        raise CsvRowError("invalid_money", "amount must have at most two decimal places.")
    if amount == 0:
        raise CsvRowError("invalid_amount", "amount must not be zero.")
    if abs(amount) > MAX_MONEY:
        raise CsvRowError("money_too_large", "amount exceeds the supported amount.")
    return amount


class ExpenseImportPreview(BaseModel):
    source_sha256: str
    valid: bool
    input_rows: int
    expense_count: int
    total_by_currency: dict[str, Decimal]
    error_count: int
    errors: list[SalesImportIssue]
    already_imported: bool = False
    import_batch_id: str | None = None


class ExpenseImportResult(BaseModel):
    import_batch_id: str
    source_sha256: str
    input_rows: int
    expense_count: int
    created_at: datetime
    already_imported: bool


class ExpenseImportHistoryItem(BaseModel):
    import_batch_id: str
    user_subject: str
    source_sha256: str
    input_rows: int
    expense_count: int
    created_at: datetime


class ExpenseTransactionHistoryItem(BaseModel):
    expense_id: str
    expense_ref: str
    incurred_at: datetime
    currency: str
    category: str
    description: str | None
    amount: Decimal
    import_batch_id: str
    imported_by: str
    imported_at: datetime


@dataclass(frozen=True)
class ParsedExpense:
    row: int
    external_ref: str
    incurred_at: datetime
    currency: str
    category: str
    description: str | None
    amount: Decimal


@dataclass(frozen=True)
class ValidatedExpenseCSV:
    preview: ExpenseImportPreview
    expenses: list[ParsedExpense]


class ExpenseImportValidationError(ValueError):
    def __init__(self, preview: ExpenseImportPreview):
        self.preview = preview
        super().__init__("The expense CSV failed validation.")


class ExpenseImportConflictError(ValueError):
    pass


def _existing_batch(
    session: Session, organization_id: str, source_sha256: str
) -> ExpenseImportBatch | None:
    return session.scalar(
        select(ExpenseImportBatch).where(
            ExpenseImportBatch.organization_id == organization_id,
            ExpenseImportBatch.source_sha256 == source_sha256,
        )
    )


def _result_from_batch(batch: ExpenseImportBatch, *, already_imported: bool) -> ExpenseImportResult:
    return ExpenseImportResult(
        import_batch_id=batch.id,
        source_sha256=batch.source_sha256,
        input_rows=batch.input_rows,
        expense_count=batch.expense_count,
        created_at=batch.created_at,
        already_imported=already_imported,
    )


def preview_expense_csv(
    session: Session, organization_id: str, content: bytes
) -> ValidatedExpenseCSV:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, source_sha256)
    if previous is not None:
        totals = session.execute(
            select(Expense.currency, func.sum(Expense.amount).label("amount"))
            .where(
                Expense.organization_id == organization_id,
                Expense.import_batch_id == previous.id,
            )
            .group_by(Expense.currency)
        )
        return ValidatedExpenseCSV(
            preview=ExpenseImportPreview(
                source_sha256=source_sha256,
                valid=True,
                input_rows=previous.input_rows,
                expense_count=previous.expense_count,
                total_by_currency={row.currency: Decimal(row.amount) for row in totals},
                error_count=0,
                errors=[],
                already_imported=True,
                import_batch_id=previous.id,
            ),
            expenses=[],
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
        return _invalid_preview(source_sha256, errors, error_count)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        add_error(None, "invalid_encoding", "Upload must be UTF-8 or UTF-8 with a BOM.")
        return _invalid_preview(source_sha256, errors, error_count)

    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if reader.fieldnames is None:
        add_error(None, "missing_header", "CSV must contain the required header row.")
    elif len(reader.fieldnames) != len(set(reader.fieldnames)):
        add_error(None, "duplicate_header", "CSV headers must be unique.")
    elif set(reader.fieldnames) != set(EXPECTED_COLUMNS):
        missing = sorted(set(EXPECTED_COLUMNS) - set(reader.fieldnames))
        extra = sorted(set(reader.fieldnames) - set(EXPECTED_COLUMNS))
        detail = []
        if missing:
            detail.append(f"missing columns: {', '.join(missing)}")
        if extra:
            detail.append(f"unexpected columns: {', '.join(extra)}")
        add_error(None, "invalid_header", "; ".join(detail))
    if error_count:
        return _invalid_preview(source_sha256, errors, error_count)

    rows: list[tuple[int, dict[str | None, str | None]]] = []
    try:
        for row_number, row in enumerate(reader, start=2):
            if row_number - 1 > MAX_IMPORT_ROWS:
                add_error(None, "row_limit_exceeded", f"CSV cannot exceed {MAX_IMPORT_ROWS} rows.")
                break
            rows.append((row_number, row))
    except csv.Error:
        add_error(reader.line_num or None, "malformed_csv", "CSV quoting or row structure is invalid.")

    parsed: list[ParsedExpense] = []
    seen_refs: set[str] = set()
    total_by_currency: dict[str, Decimal] = {}
    now = datetime.now(UTC)
    for row_number, row in rows:
        try:
            if None in row:
                raise CsvRowError("extra_values", "Row contains more values than header columns.")
            missing = [column for column in EXPECTED_COLUMNS if row.get(column) is None]
            if missing:
                raise CsvRowError("missing_values", f"Row is missing values for: {', '.join(missing)}.")
            external_ref = (row["expense_ref"] or "").strip()
            if not external_ref or len(external_ref) > 100:
                raise CsvRowError("invalid_expense_ref", "expense_ref must be 1 to 100 characters.")
            if external_ref in seen_refs:
                raise CsvRowError("duplicate_expense_ref", "Each expense_ref may appear only once per file.")
            seen_refs.add(external_ref)

            try:
                incurred_at = datetime.fromisoformat((row["incurred_at"] or "").strip())
            except ValueError as error:
                raise CsvRowError("invalid_datetime", "incurred_at must be an ISO 8601 datetime.") from error
            if incurred_at.tzinfo is None or incurred_at.utcoffset() is None:
                raise CsvRowError("timezone_required", "incurred_at must include a UTC offset.")
            incurred_at = incurred_at.astimezone(UTC)
            if incurred_at > now:
                raise CsvRowError("future_expense", "incurred_at cannot be in the future.")

            currency = (row["currency"] or "").strip().upper()
            if CURRENCY_PATTERN.fullmatch(currency) is None:
                raise CsvRowError("invalid_currency", "currency must be a three-letter currency code.")
            category = " ".join((row["category"] or "").split()).casefold()
            if not category or len(category) > 60:
                raise CsvRowError("invalid_category", "category must be 1 to 60 characters.")
            description = (row["description"] or "").strip() or None
            if description is not None and len(description) > 300:
                raise CsvRowError("invalid_description", "description must not exceed 300 characters.")
            amount = _parse_expense_amount(row)
            parsed.append(
                ParsedExpense(
                    row=row_number,
                    external_ref=external_ref,
                    incurred_at=incurred_at,
                    currency=currency,
                    category=category,
                    description=description,
                    amount=amount,
                )
            )
            total_by_currency[currency] = total_by_currency.get(currency, Decimal("0.00")) + amount
        except CsvRowError as error:
            add_error(row_number, error.code, str(error))

    if parsed:
        existing_refs = set(
            session.scalars(
                select(Expense.external_ref).where(
                    Expense.organization_id == organization_id,
                    Expense.external_ref.in_({expense.external_ref for expense in parsed}),
                )
            )
        )
        if existing_refs:
            retained: list[ParsedExpense] = []
            for expense in parsed:
                if expense.external_ref in existing_refs:
                    add_error(expense.row, "expense_ref_exists", "expense_ref already exists in this organization.")
                else:
                    retained.append(expense)
            parsed = retained

    input_rows = len(rows)
    if input_rows == 0 and error_count == 0:
        add_error(None, "empty_import", "CSV has no data rows.")
    return ValidatedExpenseCSV(
        preview=ExpenseImportPreview(
            source_sha256=source_sha256,
            valid=error_count == 0 and input_rows > 0,
            input_rows=input_rows,
            expense_count=len(parsed),
            total_by_currency=total_by_currency,
            error_count=error_count,
            errors=errors,
        ),
        expenses=parsed,
    )


def _invalid_preview(
    source_sha256: str, errors: list[SalesImportIssue], error_count: int
) -> ValidatedExpenseCSV:
    return ValidatedExpenseCSV(
        preview=ExpenseImportPreview(
            source_sha256=source_sha256,
            valid=False,
            input_rows=0,
            expense_count=0,
            total_by_currency={},
            error_count=error_count,
            errors=errors,
        ),
        expenses=[],
    )


def preview_expense_import(
    session: Session, organization_id: str, content: bytes
) -> ExpenseImportPreview:
    return preview_expense_csv(session, organization_id, content).preview


def list_expense_import_history(
    session: Session, organization_id: str, limit: int
) -> list[ExpenseImportHistoryItem]:
    batches = session.scalars(
        select(ExpenseImportBatch)
        .where(ExpenseImportBatch.organization_id == organization_id)
        .order_by(ExpenseImportBatch.created_at.desc(), ExpenseImportBatch.id)
        .limit(limit)
    )
    return [
        ExpenseImportHistoryItem(
            import_batch_id=batch.id,
            user_subject=batch.user_subject,
            source_sha256=batch.source_sha256,
            input_rows=batch.input_rows,
            expense_count=batch.expense_count,
            created_at=batch.created_at,
        )
        for batch in batches
    ]


def list_expense_transactions(
    session: Session, organization_id: str, limit: int
) -> list[ExpenseTransactionHistoryItem]:
    rows = session.execute(
        select(
            Expense.id.label("expense_id"),
            Expense.external_ref.label("expense_ref"),
            Expense.incurred_at,
            Expense.currency,
            Expense.category,
            Expense.description,
            Expense.amount,
            ExpenseImportBatch.id.label("import_batch_id"),
            ExpenseImportBatch.user_subject.label("imported_by"),
            ExpenseImportBatch.created_at.label("imported_at"),
        )
        .join(ExpenseImportBatch, ExpenseImportBatch.id == Expense.import_batch_id)
        .where(
            Expense.organization_id == organization_id,
            ExpenseImportBatch.organization_id == organization_id,
        )
        .order_by(Expense.incurred_at.desc(), Expense.id)
        .limit(limit)
    )
    return [ExpenseTransactionHistoryItem.model_validate(row._mapping) for row in rows]


def commit_expense_import(
    session: Session, organization_id: str, user_subject: str, content: bytes
) -> ExpenseImportResult:
    source_sha256 = hashlib.sha256(content).hexdigest()
    previous = _existing_batch(session, organization_id, source_sha256)
    if previous is not None:
        return _result_from_batch(previous, already_imported=True)
    validated = preview_expense_csv(session, organization_id, content)
    if not validated.preview.valid:
        raise ExpenseImportValidationError(validated.preview)

    batch = ExpenseImportBatch(
        id=new_id(),
        organization_id=organization_id,
        user_subject=user_subject,
        source_sha256=source_sha256,
        input_rows=validated.preview.input_rows,
        expense_count=validated.preview.expense_count,
        created_at=datetime.now(UTC),
    )
    expenses = [
        Expense(
            id=new_id(),
            organization_id=organization_id,
            import_batch_id=batch.id,
            external_ref=expense.external_ref,
            incurred_at=expense.incurred_at,
            currency=expense.currency,
            category=expense.category,
            description=expense.description,
            amount=expense.amount,
        )
        for expense in validated.expenses
    ]
    try:
        session.add_all([batch, *expenses])
        session.commit()
    except IntegrityError as error:
        session.rollback()
        previous = _existing_batch(session, organization_id, source_sha256)
        if previous is not None:
            return _result_from_batch(previous, already_imported=True)
        raise ExpenseImportConflictError(
            "Import conflicts with existing expenses; no rows were committed."
        ) from error
    return _result_from_batch(batch, already_imported=False)

"""Tenant-scoped CSV export of source-recorded expense ledger entries."""

import csv
import io
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.models import Expense, ExpenseImportBatch
from commerceos.services.analytics import _end_exclusive, _organization_timezone, _start_of_day
from commerceos.services.sales_export import _safe_cell

EXPENSE_EXPORT_COLUMNS = (
    "expense_ref",
    "incurred_at",
    "currency",
    "category",
    "description",
    "amount",
    "import_batch_id",
    "imported_by",
    "imported_at",
)


def expense_report_csv(
    session: Session,
    organization_id: str,
    start_date: date,
    end_date: date,
) -> bytes:
    timezone = _organization_timezone(session, organization_id)
    rows = session.execute(
        select(Expense, ExpenseImportBatch)
        .join(ExpenseImportBatch, ExpenseImportBatch.id == Expense.import_batch_id)
        .where(
            Expense.organization_id == organization_id,
            ExpenseImportBatch.organization_id == organization_id,
            Expense.incurred_at >= _start_of_day(start_date, timezone),
            Expense.incurred_at < _end_exclusive(end_date, timezone),
            Expense.incurred_at <= datetime.now(UTC),
        )
        .order_by(Expense.incurred_at, Expense.external_ref)
    )
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(EXPENSE_EXPORT_COLUMNS)
    for expense, batch in rows:
        incurred_at = expense.incurred_at
        if incurred_at.tzinfo is None:
            incurred_at = incurred_at.replace(tzinfo=UTC)
        imported_at = batch.created_at
        if imported_at.tzinfo is None:
            imported_at = imported_at.replace(tzinfo=UTC)
        writer.writerow(
            [
                _safe_cell(expense.external_ref),
                incurred_at.astimezone(timezone).isoformat(),
                expense.currency,
                _safe_cell(expense.category),
                _safe_cell(expense.description or ""),
                expense.amount,
                batch.id,
                _safe_cell(batch.user_subject),
                imported_at.astimezone(timezone).isoformat(),
            ]
        )
    return buffer.getvalue().encode("utf-8-sig")

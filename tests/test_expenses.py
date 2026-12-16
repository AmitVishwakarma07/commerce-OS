import csv
import io
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import (
    Expense,
    ExpenseImportBatch,
    Order,
    OrderLine,
    Organization,
    Product,
    Store,
)

EXPENSE_HEADER = "expense_ref,incurred_at,currency,category,description,amount\n"


def _post_csv(client, path: str, content: str):
    return client.post(path, content=content, headers={"Content-Type": "text/csv"})


def test_expense_import_is_auditable_and_reduces_operating_profit_on_incurred_date(
    client, seeded_session: Session
):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert organization is not None and store is not None and product is not None
    order = Order(
        id=str(uuid4()),
        store_id=store.id,
        external_ref="EXPENSE-TEST-SALE",
        placed_at=datetime(2025, 4, 5, 10, tzinfo=UTC),
        status="completed",
        currency="INR",
    )
    line = OrderLine(
        id=str(uuid4()),
        order_id=order.id,
        product_id=product.id,
        quantity=2,
        unit_price=Decimal("100.00"),
        discount=Decimal("20.00"),
        unit_cost_at_sale=Decimal("30.00"),
    )
    seeded_session.add_all([order, line])
    seeded_session.flush()

    source = EXPENSE_HEADER + (
        "EXP-OLD,2024-12-30T10:00:00Z,inr,Marketing,Earlier advertising,10.00\n"
        "+EXP-001,2025-04-05T12:00:00+05:30,INR, Marketing ,""=CAMPAIGN()"",25.00\n"
        "EXP-002,2025-04-06T12:00:00+05:30,INR,software,Monthly tool,5.00\n"
        "EXP-003,2025-04-06T13:00:00+05:30,INR,adjustment,Vendor credit,-2.00\n"
    )
    preview = _post_csv(client, "/api/v1/imports/expenses/preview", source)
    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    assert preview.json()["expense_count"] == 4
    assert preview.json()["total_by_currency"] == {"INR": "38.00"}
    assert seeded_session.scalar(select(func.count()).select_from(Expense)) == 0

    committed = _post_csv(client, "/api/v1/imports/expenses/commit", source)
    assert committed.status_code == 200
    assert committed.json()["already_imported"] is False
    duplicate = _post_csv(client, "/api/v1/imports/expenses/commit", source)
    assert duplicate.status_code == 200
    assert duplicate.json()["already_imported"] is True
    assert seeded_session.scalar(select(func.count()).select_from(Expense)) == 4
    assert seeded_session.scalar(select(func.count()).select_from(ExpenseImportBatch)) == 1

    profit = client.get(
        "/api/v1/analytics/profit",
        params={"start_date": "2025-04-05", "end_date": "2025-04-06"},
    )
    assert profit.status_code == 200
    metric = profit.json()["metrics_by_currency"][0]
    assert Decimal(metric["gross_profit"]) == Decimal("120.00")
    assert Decimal(metric["operating_expenses"]) == Decimal("28.00")
    assert Decimal(metric["operating_profit"]) == Decimal("92.00")
    assert {row["category"]: Decimal(row["amount"]) for row in profit.json()["expenses_by_category"]} == {
        "marketing": Decimal("25.00"),
        "software": Decimal("5.00"),
        "adjustment": Decimal("-2.00"),
    }

    trend = client.get(
        "/api/v1/analytics/profit/trend",
        params={"start_date": "2025-04-05", "end_date": "2025-04-06"},
    ).json()["points"]
    by_date = {point["date"]: point for point in trend}
    assert Decimal(by_date["2025-04-05"]["operating_profit"]) == Decimal("95.00")
    assert Decimal(by_date["2025-04-06"]["gross_profit"]) == Decimal("0.00")
    assert Decimal(by_date["2025-04-06"]["operating_profit"]) == Decimal("-3.00")

    coverage = client.get("/api/v1/analytics/coverage").json()
    assert coverage["sales_start_date"] == "2025-01-02"
    assert coverage["reporting_start_date"] == "2024-12-30"
    assert coverage["reporting_end_date"] == "2025-04-06"

    entries = client.get("/api/v1/imports/expenses/transactions").json()
    assert len(entries) == 4
    assert {entry["category"] for entry in entries} == {"marketing", "software", "adjustment"}
    assert all(entry["imported_by"] == "test-owner" for entry in entries)
    assert all(entry["import_batch_id"] == committed.json()["import_batch_id"] for entry in entries)

    exported = client.get(
        "/api/v1/analytics/expenses/export.csv",
        params={"start_date": "2025-04-05", "end_date": "2025-04-05"},
    )
    assert exported.status_code == 200
    rows = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
    escaped = next(row for row in rows if row["expense_ref"] == "'+EXP-001")
    assert escaped["description"] == "'=CAMPAIGN()"
    assert escaped["import_batch_id"] == committed.json()["import_batch_id"]


def test_expense_validation_is_atomic_and_expense_endpoints_are_admin_only(
    client, seeded_session: Session
):
    invalid = EXPENSE_HEADER + "EXP-BAD,2025-04-01T10:00:00Z,INR,software,Invalid,0.00\n"
    preview = _post_csv(client, "/api/v1/imports/expenses/preview", invalid)
    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert "invalid_amount" in {issue["code"] for issue in preview.json()["errors"]}
    commit = _post_csv(client, "/api/v1/imports/expenses/commit", invalid)
    assert commit.status_code == 422
    assert seeded_session.scalar(select(func.count()).select_from(Expense)) == 0
    assert seeded_session.scalar(select(func.count()).select_from(ExpenseImportBatch)) == 0

    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", organization.id, "analyst"
    )
    assert client.get("/api/v1/imports/expenses/history").status_code == 403
    assert client.get("/api/v1/imports/expenses/transactions").status_code == 403
    assert client.get(
        "/api/v1/analytics/expenses/export.csv",
        params={"start_date": "2025-04-01", "end_date": "2025-04-01"},
    ).status_code == 403


def test_expense_transactions_and_export_are_tenant_scoped(client, seeded_session: Session):
    foreign_organization_id = str(uuid4())
    foreign_organization = Organization(
        id=foreign_organization_id,
        slug=f"expense-other-{uuid4().hex[:8]}",
        name="Other Expense Workspace",
        created_at=datetime.now(UTC),
    )
    batch = ExpenseImportBatch(
        id=str(uuid4()),
        organization_id=foreign_organization_id,
        user_subject="foreign-user",
        source_sha256="a" * 64,
        input_rows=1,
        expense_count=1,
        created_at=datetime(2025, 4, 1, tzinfo=UTC),
    )
    expense = Expense(
        id=str(uuid4()),
        organization_id=foreign_organization_id,
        import_batch_id=batch.id,
        external_ref="FOREIGN-EXPENSE-SECRET",
        incurred_at=datetime(2025, 4, 1, tzinfo=UTC),
        currency="USD",
        category="software",
        description="Private other-tenant expense",
        amount=Decimal("999.00"),
    )
    seeded_session.add_all([foreign_organization, batch, expense])
    seeded_session.flush()

    transactions = client.get("/api/v1/imports/expenses/transactions")
    assert transactions.status_code == 200
    assert transactions.json() == []
    exported = client.get(
        "/api/v1/analytics/expenses/export.csv",
        params={"start_date": "2025-04-01", "end_date": "2025-04-01"},
    )
    assert exported.status_code == 200
    assert "FOREIGN-EXPENSE-SECRET" not in exported.text
    assert "Private other-tenant expense" not in exported.text

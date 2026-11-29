from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import Order, OrderLine, Organization, SalesImportBatch, Store
from commerceos.services.sales_import import MAX_IMPORT_BYTES

CSV_HEADER = (
    "order_ref,placed_at,status,currency,sku,quantity,unit_price,discount,unit_cost_at_sale\n"
)


def test_sales_csv_preview_commit_and_retry_are_atomic_and_idempotent(
    client, seeded_session: Session
):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None
    csv_content = (
        CSV_HEADER
        + "POS-IMPORT-001,2025-04-01T12:00:00Z,completed,INR,SKU-TEE-001,2,799.00,10.00,350.00\n"
        + "POS-IMPORT-001,2025-04-01T12:00:00Z,completed,INR,SKU-MUG-001,1,399.00,0.00,150.00\n"
    )
    before_orders = seeded_session.scalar(select(func.count()).select_from(Order))
    before_lines = seeded_session.scalar(select(func.count()).select_from(OrderLine))

    preview = client.post(
        "/api/v1/imports/sales/preview",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    assert preview.json()["input_rows"] == 2
    assert preview.json()["order_count"] == 1
    assert preview.json()["line_count"] == 2
    assert seeded_session.scalar(select(func.count()).select_from(Order)) == before_orders
    assert seeded_session.scalar(select(func.count()).select_from(SalesImportBatch)) == 0

    committed = client.post(
        "/api/v1/imports/sales/commit",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert committed.status_code == 200
    assert committed.json()["already_imported"] is False
    assert committed.json()["order_count"] == 1
    assert committed.json()["line_count"] == 2
    assert seeded_session.scalar(select(func.count()).select_from(Order)) == before_orders + 1
    assert seeded_session.scalar(select(func.count()).select_from(OrderLine)) == before_lines + 2

    duplicate = client.post(
        "/api/v1/imports/sales/commit",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert duplicate.status_code == 200
    assert duplicate.json()["already_imported"] is True
    assert duplicate.json()["import_batch_id"] == committed.json()["import_batch_id"]
    assert seeded_session.scalar(select(func.count()).select_from(Order)) == before_orders + 1

    history = client.get("/api/v1/imports/sales/history")
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["source_sha256"] == committed.json()["source_sha256"]

    sales = client.get(
        "/api/v1/analytics/sales",
        params={"start_date": "2025-04-01", "end_date": "2025-04-01"},
    )
    assert sales.status_code == 200
    assert Decimal(sales.json()["metrics_by_currency"][0]["net_sales"]) == Decimal("1987.00")


def test_invalid_sales_csv_is_previewed_and_never_partially_committed(
    client, seeded_session: Session
):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None
    csv_content = (
        CSV_HEADER
        + "BAD-UNKNOWN,2025-04-01T12:00:00Z,completed,INR,PRIVATE-SKU,1,10.00,0.00,2.00\n"
        + "BAD-TIME,2025-04-01T12:00:00,completed,INR,SKU-TEE-001,1,10.00,0.00,2.00\n"
        + "BAD-CURRENCY,2025-04-01T12:00:00Z,completed,USD,SKU-TEE-001,1,10.00,0.00,2.00\n"
    )
    before_orders = seeded_session.scalar(select(func.count()).select_from(Order))

    preview = client.post(
        "/api/v1/imports/sales/preview",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert preview.json()["error_count"] == 3
    assert {issue["code"] for issue in preview.json()["errors"]} == {
        "unknown_sku",
        "timezone_required",
        "currency_mismatch",
    }

    committed = client.post(
        "/api/v1/imports/sales/commit",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert committed.status_code == 422
    assert committed.json()["detail"]["valid"] is False
    assert seeded_session.scalar(select(func.count()).select_from(Order)) == before_orders
    assert seeded_session.scalar(select(func.count()).select_from(SalesImportBatch)) == 0


def test_sales_import_is_admin_only_and_store_scoped(client, seeded_session: Session):
    demo_organization = seeded_session.scalar(
        select(Organization).where(Organization.slug == "demo")
    )
    assert demo_organization is not None
    other_organization = Organization(
        id="sales-import-other-organization",
        slug="sales-import-other-organization",
        name="Other Import Tenant",
        created_at=datetime.now(UTC),
    )
    other_store = Store(
        id="sales-import-other-store",
        organization_id=other_organization.id,
        name="Other Store",
        timezone="UTC",
        currency="INR",
    )
    seeded_session.add_all([other_organization, other_store])
    seeded_session.flush()

    cross_tenant = client.post(
        "/api/v1/imports/sales/preview",
        params={"store_id": other_store.id},
        content=CSV_HEADER,
        headers={"Content-Type": "text/csv"},
    )
    assert cross_tenant.status_code == 404

    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-admin", demo_organization.id, "admin"
    )
    admin_access = client.get("/api/v1/imports/stores")
    assert admin_access.status_code == 200

    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", demo_organization.id, "analyst"
    )
    forbidden = client.get("/api/v1/imports/stores")
    assert forbidden.status_code == 403


def test_sales_import_rejects_wrong_media_type_and_oversized_body(client, seeded_session: Session):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None

    wrong_media_type = client.post(
        "/api/v1/imports/sales/preview",
        params={"store_id": store.id},
        content=CSV_HEADER,
        headers={"Content-Type": "application/json"},
    )
    assert wrong_media_type.status_code == 415

    oversized = client.post(
        "/api/v1/imports/sales/preview",
        params={"store_id": store.id},
        content=b"x" * (MAX_IMPORT_BYTES + 1),
        headers={"Content-Type": "text/csv"},
    )
    assert oversized.status_code == 413

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import (
    Customer,
    CustomerImportBatch,
    Order,
    Organization,
    Store,
)
from commerceos.seed import seed_synthetic_data

CUSTOMER_CSV = (
    "customer_ref,name,email\n"
    "CRM-001,Ada Customer,ada@example.com\n"
    "CRM-002,Grace Shopper,\n"
)
SALES_HEADER = (
    "order_ref,placed_at,status,currency,sku,quantity,unit_price,discount,"
    "unit_cost_at_sale,customer_ref\n"
)


def _post_csv(client, path: str, content: str):
    return client.post(path, content=content, headers={"Content-Type": "text/csv"})


def test_demo_seed_supplies_synthetic_customers_and_links_demo_orders(seeded_session: Session):
    demo = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert demo is not None
    customers = seeded_session.scalars(
        select(Customer).where(Customer.organization_id == demo.id)
    ).all()
    linked_orders = seeded_session.scalar(
        select(func.count())
        .select_from(Order)
        .join(Store)
        .where(Store.organization_id == demo.id, Order.customer_id.is_not(None))
    )
    assert demo.data_mode == "demo"
    assert len(customers) == 8
    assert linked_orders == 90
    assert all(customer.email.endswith("@example.com") for customer in customers)

    result = seed_synthetic_data(seeded_session, end_date=date(2025, 3, 31))
    assert result["created"] is False
    assert seeded_session.scalar(
        select(func.count()).select_from(Customer).where(Customer.organization_id == demo.id)
    ) == 8


def test_customer_import_is_atomic_idempotent_and_upserts_by_tenant_reference(
    client, seeded_session: Session
):
    before_customers = seeded_session.scalar(select(func.count()).select_from(Customer)) or 0
    preview = _post_csv(client, "/api/v1/imports/customers/preview", CUSTOMER_CSV)
    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    assert preview.json()["customers_created"] == 2
    assert seeded_session.scalar(select(func.count()).select_from(Customer)) == before_customers

    committed = _post_csv(client, "/api/v1/imports/customers/commit", CUSTOMER_CSV)
    assert committed.status_code == 200
    assert committed.json()["customers_created"] == 2
    assert committed.json()["already_imported"] is False
    assert seeded_session.scalar(select(func.count()).select_from(Customer)) == before_customers + 2

    duplicate = _post_csv(client, "/api/v1/imports/customers/commit", CUSTOMER_CSV)
    assert duplicate.status_code == 200
    assert duplicate.json()["already_imported"] is True
    assert duplicate.json()["import_batch_id"] == committed.json()["import_batch_id"]
    assert seeded_session.scalar(select(func.count()).select_from(CustomerImportBatch)) == 1

    update_csv = "customer_ref,name,email\nCRM-001,Ada Lovelace,ADA@EXAMPLE.COM\n"
    updated_preview = _post_csv(client, "/api/v1/imports/customers/preview", update_csv)
    assert updated_preview.status_code == 200
    assert updated_preview.json()["customers_created"] == 0
    assert updated_preview.json()["customers_updated"] == 1
    updated = _post_csv(client, "/api/v1/imports/customers/commit", update_csv)
    assert updated.status_code == 200
    ada = seeded_session.scalar(select(Customer).where(Customer.external_ref == "CRM-001"))
    assert ada is not None
    assert ada.name == "Ada Lovelace"
    assert ada.email == "ada@example.com"


def test_customer_import_validation_does_not_partially_write(client, seeded_session: Session):
    before_customers = seeded_session.scalar(select(func.count()).select_from(Customer)) or 0
    csv_content = (
        "customer_ref,name,email\n"
        "VALID-001,Valid Customer,valid@example.com\n"
        "INVALID-002,Invalid Email,not-an-email\n"
    )
    preview = _post_csv(client, "/api/v1/imports/customers/preview", csv_content)
    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert preview.json()["errors"][0]["code"] == "invalid_email"

    committed = _post_csv(client, "/api/v1/imports/customers/commit", csv_content)
    assert committed.status_code == 422
    assert seeded_session.scalar(select(func.count()).select_from(Customer)) == before_customers
    assert seeded_session.scalar(select(func.count()).select_from(CustomerImportBatch)) == 0


def test_sales_import_can_link_tenant_customer_and_customer_profile_shows_actual_metrics(
    client, seeded_session: Session
):
    imported = _post_csv(
        client,
        "/api/v1/imports/customers/commit",
        "customer_ref,name,email\nBUYER-1,Returning Buyer,buyer@example.com\n",
    )
    assert imported.status_code == 200
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None
    sales = SALES_HEADER + (
        "CUST-ORDER-1,2025-04-01T12:00:00Z,completed,INR,SKU-TEE-001,2,100.00,10.00,30.00,BUYER-1\n"
    )
    result = client.post(
        "/api/v1/imports/sales/commit",
        params={"store_id": store.id},
        content=sales,
        headers={"Content-Type": "text/csv"},
    )
    assert result.status_code == 200

    order = seeded_session.scalar(select(Order).where(Order.external_ref == "CUST-ORDER-1"))
    customer = seeded_session.scalar(select(Customer).where(Customer.external_ref == "BUYER-1"))
    assert order is not None and customer is not None
    assert order.customer_id == customer.id

    response = client.get("/api/v1/customers", params={"search": "buyer@example.com"})
    assert response.status_code == 200
    assert response.json()["total_count"] == 1
    item = response.json()["items"][0]
    assert item["completed_orders"] == 1
    assert item["repeat_customer"] is False
    assert item["spend_by_currency"] == [
        {"currency": "INR", "orders_count": 1, "refunds": "0.00", "net_sales": "190.00", "average_order_value": "190.00"}
    ]

    profile = client.get(f"/api/v1/customers/{customer.id}")
    assert profile.status_code == 200
    assert profile.json()["recent_orders"][0]["order_ref"] == "CUST-ORDER-1"
    assert Decimal(profile.json()["recent_orders"][0]["refunds"]) == Decimal("0.00")
    assert Decimal(profile.json()["recent_orders"][0]["net_sales"]) == Decimal("190.00")


def test_sales_customer_reference_requires_known_customer_and_order_consistency(
    client, seeded_session: Session
):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None
    unknown = SALES_HEADER + (
        "UNKNOWN-CUSTOMER,2025-04-01T12:00:00Z,completed,INR,SKU-TEE-001,1,100.00,0.00,30.00,MISSING\n"
    )
    preview = client.post(
        "/api/v1/imports/sales/preview",
        params={"store_id": store.id},
        content=unknown,
        headers={"Content-Type": "text/csv"},
    )
    assert preview.status_code == 200
    assert "unknown_customer_ref" in {issue["code"] for issue in preview.json()["errors"]}

    inconsistent = SALES_HEADER + (
        "SAME-ORDER,2025-04-01T12:00:00Z,completed,INR,SKU-TEE-001,1,100.00,0.00,30.00,ONE\n"
        "SAME-ORDER,2025-04-01T12:00:00Z,completed,INR,SKU-MUG-001,1,100.00,0.00,30.00,TWO\n"
    )
    preview = client.post(
        "/api/v1/imports/sales/preview",
        params={"store_id": store.id},
        content=inconsistent,
        headers={"Content-Type": "text/csv"},
    )
    assert preview.status_code == 200
    assert "inconsistent_order" in {issue["code"] for issue in preview.json()["errors"]}


def test_customer_access_is_admin_only_and_tenant_scoped(client, seeded_session: Session):
    owner_organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert owner_organization is not None
    other_organization = Organization(
        id="customer-privacy-other-org",
        slug="customer-privacy-other-org",
        name="Other Customer Tenant",
        created_at=datetime.now(UTC),
    )
    other_customer = Customer(
        id="customer-privacy-other-id",
        organization_id=other_organization.id,
        external_ref="SECRET-REF",
        name="Private Other Customer",
        email="secret@example.com",
    )
    seeded_session.add_all([other_organization, other_customer])
    seeded_session.flush()

    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", owner_organization.id, "analyst"
    )
    forbidden = client.get("/api/v1/customers")
    assert forbidden.status_code == 403
    forbidden_import = client.get("/api/v1/imports/customers/history")
    assert forbidden_import.status_code == 403

    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-owner", owner_organization.id, "owner"
    )
    assert client.get("/api/v1/customers", params={"search": "secret@example.com"}).json()["total_count"] == 0
    assert client.get(f"/api/v1/customers/{other_customer.id}").status_code == 404

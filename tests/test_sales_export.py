import csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.models import Order, OrderLine, Organization, Product, Store


def test_sales_csv_exports_tenant_scoped_localized_and_formula_safe_rows(
    client,
    seeded_session: Session,
):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert organization is not None and store is not None and product is not None
    product.name = '  =HYPERLINK("https://example.invalid")'

    order = Order(
        id=str(uuid4()),
        store_id=store.id,
        external_ref="@UNTRUSTED-REF",
        placed_at=datetime(2025, 3, 10, 12, tzinfo=UTC),
        status="completed",
        currency=store.currency,
    )
    seeded_session.add(order)
    seeded_session.flush()
    seeded_session.add(
        OrderLine(
            id=str(uuid4()),
            order_id=order.id,
            product_id=product.id,
            quantity=2,
            unit_price=Decimal("100.00"),
            discount=Decimal("10.00"),
            unit_cost_at_sale=Decimal("25.00"),
        )
    )
    seeded_session.flush()

    other_organization = Organization(
        id=str(uuid4()), slug="export-other", name="Other", created_at=datetime.now(UTC)
    )
    other_store = Store(
        id=str(uuid4()), organization_id=other_organization.id, name="Other", timezone="UTC", currency="USD"
    )
    other_product = Product(
        id=str(uuid4()), organization_id=other_organization.id, sku="OTHER", name="Other",
        category="Other", unit_cost=Decimal("1.00"),
    )
    other_order = Order(
        id=str(uuid4()), store_id=other_store.id, external_ref="OTHER-TENANT-ORDER",
        placed_at=datetime(2025, 3, 10, 12, tzinfo=UTC), status="completed", currency="USD",
    )
    seeded_session.add_all([other_organization, other_store, other_product, other_order])
    seeded_session.flush()
    seeded_session.add(
        OrderLine(
            id=str(uuid4()), order_id=other_order.id, product_id=other_product.id, quantity=1,
            unit_price=Decimal("999.00"), discount=Decimal("0.00"),
            unit_cost_at_sale=Decimal("1.00"),
        )
    )
    seeded_session.flush()

    response = client.get(
        "/api/v1/analytics/sales/export.csv",
        params={"start_date": date(2025, 3, 10).isoformat(), "end_date": "2025-03-10"},
    )

    assert response.status_code == 200
    assert "commerceos-sales-2025-03-10-to-2025-03-10.csv" in response.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    exported = next(row for row in rows if row["order_ref"] == "'@UNTRUSTED-REF")
    assert "OTHER-TENANT-ORDER" not in {row["order_ref"] for row in rows}
    assert exported["product_name"] == "'  =HYPERLINK(\"https://example.invalid\")"
    assert exported["placed_at"].startswith("2025-03-10T17:30:00+05:30")
    assert exported["gross_sales"] == "200.00"
    assert exported["discount"] == "10.00"
    assert exported["net_sales"] == "190.00"
    assert exported["cost_of_goods_sold"] == "50.00"
    assert exported["gross_profit"] == "140.00"


def test_sales_csv_rejects_ranges_longer_than_367_inclusive_days(client):
    response = client.get(
        "/api/v1/analytics/sales/export.csv",
        params={"start_date": "2024-01-01", "end_date": "2025-01-02"},
    )

    assert response.status_code == 422

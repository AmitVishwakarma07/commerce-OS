from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import (
    Customer,
    Order,
    OrderLine,
    Organization,
    Product,
    Refund,
    RefundImportBatch,
    RefundLine,
    Store,
)

REFUND_HEADER = (
    "refund_ref,order_ref,refunded_at,sku,quantity,restocked_quantity,refund_amount\n"
)


def _post_csv(client, path: str, content: str, *, store_id: str):
    return client.post(
        path,
        params={"store_id": store_id},
        content=content,
        headers={"Content-Type": "text/csv"},
    )


def _sale(seeded_session: Session, *, customer: bool = False):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert store is not None and product is not None
    buyer = None
    if customer:
        buyer = Customer(
            id=str(uuid4()),
            organization_id=store.organization_id,
            external_ref=f"REFUND-CUSTOMER-{uuid4().hex[:8]}",
            name="Refund Customer",
            email=None,
        )
        seeded_session.add(buyer)
        seeded_session.flush()
    order = Order(
        id=str(uuid4()),
        store_id=store.id,
        customer_id=buyer.id if buyer else None,
        external_ref=f"REFUND-ORDER-{uuid4().hex[:8]}",
        placed_at=datetime(2025, 4, 1, 10, tzinfo=UTC),
        status="completed",
        currency=store.currency,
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
    return store, product, order, line, buyer


def _refund_csv(order_ref: str, *, refund_ref: str = "REFUND-001", amount: str = "40.00") -> str:
    return REFUND_HEADER + (
        f"{refund_ref},{order_ref},2025-04-04T13:20:00+05:30,SKU-TEE-001,1,1,{amount}\n"
    )


def test_refund_import_is_atomic_idempotent_and_reduces_reports_on_refund_date(
    client, seeded_session: Session
):
    store, _product, order, _line, buyer = _sale(seeded_session, customer=True)
    source = _refund_csv(order.external_ref)

    preview = _post_csv(client, "/api/v1/imports/refunds/preview", source, store_id=store.id)
    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    assert preview.json()["refund_count"] == 1
    assert preview.json()["line_count"] == 1
    assert seeded_session.scalar(select(func.count()).select_from(Refund)) == 0

    committed = _post_csv(client, "/api/v1/imports/refunds/commit", source, store_id=store.id)
    assert committed.status_code == 200
    assert committed.json()["already_imported"] is False
    duplicate = _post_csv(client, "/api/v1/imports/refunds/commit", source, store_id=store.id)
    assert duplicate.status_code == 200
    assert duplicate.json()["already_imported"] is True
    assert seeded_session.scalar(select(func.count()).select_from(Refund)) == 1
    assert seeded_session.scalar(select(func.count()).select_from(RefundLine)) == 1

    sales = client.get(
        "/api/v1/analytics/sales",
        params={"start_date": "2025-04-04", "end_date": "2025-04-04"},
    ).json()["metrics_by_currency"][0]
    assert Decimal(sales["gross_sales"]) == Decimal("0.00")
    assert Decimal(sales["refunds"]) == Decimal("40.00")
    assert Decimal(sales["net_sales"]) == Decimal("-40.00")
    assert sales["orders_count"] == 0
    assert sales["units_sold"] == 0

    profit = client.get(
        "/api/v1/analytics/profit",
        params={"start_date": "2025-04-04", "end_date": "2025-04-04"},
    ).json()["metrics_by_currency"][0]
    assert Decimal(profit["cost_of_goods_reversed"]) == Decimal("30.00")
    assert Decimal(profit["cost_of_goods_sold"]) == Decimal("-30.00")
    assert Decimal(profit["gross_profit"]) == Decimal("-10.00")

    trend = client.get(
        "/api/v1/analytics/sales/trend",
        params={"start_date": "2025-04-04", "end_date": "2025-04-04"},
    ).json()["points"]
    assert len(trend) == 1
    assert Decimal(trend[0]["refunds"]) == Decimal("40.00")
    assert trend[0]["orders_count"] == 0

    top = client.get(
        "/api/v1/analytics/products/top",
        params={"start_date": "2025-04-04", "end_date": "2025-04-04"},
    ).json()["items"]
    assert len(top) == 1
    assert Decimal(top[0]["net_sales"]) == Decimal("-40.00")
    assert Decimal(top[0]["refunds"]) == Decimal("40.00")

    coverage = client.get("/api/v1/analytics/coverage").json()
    assert coverage["sales_end_date"] == "2025-04-04"
    assert coverage["reporting_end_date"] == "2025-04-04"

    directory = client.get("/api/v1/customers", params={"search": buyer.external_ref}).json()
    customer_metric = directory["items"][0]["spend_by_currency"][0]
    assert Decimal(customer_metric["refunds"]) == Decimal("40.00")
    assert Decimal(customer_metric["net_sales"]) == Decimal("140.00")

    transactions = client.get("/api/v1/imports/refunds/transactions").json()
    assert len(transactions) == 1
    assert transactions[0]["refund_ref"] == "REFUND-001"
    assert transactions[0]["sku"] == "SKU-TEE-001"
    assert transactions[0]["restocked_quantity"] == 1

    exported = client.get(
        "/api/v1/analytics/refunds/export.csv",
        params={"start_date": "2025-04-04", "end_date": "2025-04-04"},
    )
    assert exported.status_code == 200
    assert "import_batch_id" in exported.text
    assert order.external_ref in exported.text


def test_refund_validation_rejects_over_refunds_without_writing_anything(
    client, seeded_session: Session
):
    store, _product, order, _line, _buyer = _sale(seeded_session)
    source = _refund_csv(order.external_ref, amount="181.00")

    preview = _post_csv(client, "/api/v1/imports/refunds/preview", source, store_id=store.id)
    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert "refund_amount_exceeded" in {issue["code"] for issue in preview.json()["errors"]}

    commit = _post_csv(client, "/api/v1/imports/refunds/commit", source, store_id=store.id)
    assert commit.status_code == 422
    assert seeded_session.scalar(select(func.count()).select_from(Refund)) == 0
    assert seeded_session.scalar(select(func.count()).select_from(RefundImportBatch)) == 0


def test_refund_import_and_history_are_role_and_tenant_scoped(client, seeded_session: Session):
    store, _product, order, _line, _buyer = _sale(seeded_session)
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", store.organization_id, "analyst"
    )
    denied_import = _post_csv(
        client, "/api/v1/imports/refunds/preview", _refund_csv(order.external_ref), store_id=store.id
    )
    assert denied_import.status_code == 403
    assert client.get("/api/v1/imports/refunds/history").status_code == 403

    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-owner", store.organization_id, "owner"
    )
    foreign_store = Store(
        id=str(uuid4()),
        organization_id=str(uuid4()),
        name="Outside Store",
        timezone="UTC",
        currency="USD",
    )
    foreign_org = Organization(
        id=foreign_store.organization_id,
        slug=f"foreign-{uuid4().hex[:8]}",
        name="Outside Workspace",
        created_at=datetime.now(UTC),
    )
    seeded_session.add_all([foreign_org, foreign_store])
    seeded_session.flush()
    hidden_store = _post_csv(
        client, "/api/v1/imports/refunds/preview", _refund_csv(order.external_ref), store_id=foreign_store.id
    )
    assert hidden_store.status_code == 404

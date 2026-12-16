from datetime import UTC, date, datetime, time
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal, resolve_current_principal
from commerceos.config import Settings
from commerceos.main import app
from commerceos.models import InventorySnapshot, Order, OrderLine, Organization, Product, Store
from commerceos.seed import seed_synthetic_data
from commerceos.services.analytics import analytics_coverage, sales_trend


def test_sales_summary_returns_defined_currency_metrics(client):
    response = client.get(
        "/api/v1/analytics/sales",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )

    assert response.status_code == 200
    export = client.get(
        "/api/v1/analytics/sales/export.csv",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/csv")
    body = response.json()
    assert body["start_date"] == "2025-03-01"
    assert body["end_date"] == "2025-03-31"
    assert "Refunds exclude tax and shipping" in body["definition"]
    assert len(body["metrics_by_currency"]) == 1
    metric = body["metrics_by_currency"][0]
    assert metric["currency"] == "INR"
    assert Decimal(metric["gross_sales"]) - Decimal(metric["discounts"]) == Decimal(
        metric["net_sales"]
    )
    assert Decimal(metric["net_sales"]) > 0
    assert metric["units_sold"] > 0
    assert metric["orders_count"] > 0


def test_profit_analytics_uses_cost_snapshot_and_keeps_currencies_separate(
    client,
    seeded_session: Session,
):
    params = {"start_date": "2025-03-01", "end_date": "2025-03-31"}
    before_response = client.get("/api/v1/analytics/profit", params=params)
    assert before_response.status_code == 200
    before = before_response.json()["metrics_by_currency"][0]

    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert store is not None
    assert product is not None
    order = Order(
        id=str(uuid4()),
        store_id=store.id,
        external_ref=f"PROFIT-{uuid4()}",
        placed_at=datetime(2025, 3, 31, 16, tzinfo=UTC),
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
            discount=Decimal("20.00"),
            unit_cost_at_sale=Decimal("30.00"),
        )
    )
    usd_store = Store(
        id=str(uuid4()),
        organization_id=store.organization_id,
        name="Demo USD Store",
        timezone="UTC",
        currency="USD",
    )
    usd_order = Order(
        id=str(uuid4()),
        store_id=usd_store.id,
        external_ref=f"USD-PROFIT-{uuid4()}",
        placed_at=datetime(2025, 3, 31, 18, tzinfo=UTC),
        status="completed",
        currency="USD",
    )
    seeded_session.add_all([usd_store, usd_order])
    seeded_session.flush()
    seeded_session.add(
        OrderLine(
            id=str(uuid4()),
            order_id=usd_order.id,
            product_id=product.id,
            quantity=1,
            unit_price=Decimal("2.00"),
            discount=Decimal("0.00"),
            unit_cost_at_sale=Decimal("1.25"),
        )
    )
    seeded_session.commit()

    after_response = client.get("/api/v1/analytics/profit", params=params)
    assert after_response.status_code == 200
    metrics_by_currency = {
        metric["currency"]: metric for metric in after_response.json()["metrics_by_currency"]
    }
    assert list(metrics_by_currency) == ["INR", "USD"]
    after = metrics_by_currency["INR"]
    usd_metric = metrics_by_currency["USD"]
    assert after["currency"] == "INR"
    assert Decimal(after["net_sales"]) - Decimal(before["net_sales"]) == Decimal("180.00")
    assert Decimal(after["cost_of_goods_sold"]) - Decimal(before["cost_of_goods_sold"]) == Decimal(
        "60.00"
    )
    assert Decimal(after["gross_profit"]) - Decimal(before["gross_profit"]) == Decimal("120.00")
    assert Decimal(after["gross_margin_pct"]) == (
        Decimal(after["gross_profit"]) * Decimal(100) / Decimal(after["net_sales"])
    ).quantize(Decimal("0.01"))
    assert Decimal(usd_metric["gross_profit"]) == Decimal("0.75")
    assert Decimal(usd_metric["gross_margin_pct"]) == Decimal("37.50")
    assert "operating expenses" in after_response.json()["definition"]

    trend_response = client.get("/api/v1/analytics/profit/trend", params=params)
    assert trend_response.status_code == 200
    points = trend_response.json()["points"]
    inr_points = [point for point in points if point["currency"] == "INR"]
    assert sum(Decimal(point["gross_profit"]) for point in inr_points) == Decimal(
        after["gross_profit"]
    )


def test_profit_margin_is_unavailable_when_net_sales_are_not_positive(
    client,
    seeded_session: Session,
):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert store is not None
    assert product is not None
    order = Order(
        id=str(uuid4()),
        store_id=store.id,
        external_ref=f"ZERO-SALES-{uuid4()}",
        placed_at=datetime(2025, 4, 1, 12, tzinfo=UTC),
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
            quantity=1,
            unit_price=Decimal("10.00"),
            discount=Decimal("10.00"),
            unit_cost_at_sale=Decimal("12.00"),
        )
    )
    seeded_session.commit()

    response = client.get(
        "/api/v1/analytics/profit",
        params={"start_date": "2025-04-01", "end_date": "2025-04-01"},
    )

    assert response.status_code == 200
    metric = response.json()["metrics_by_currency"][0]
    assert Decimal(metric["net_sales"]) == Decimal("0.00")
    assert Decimal(metric["gross_profit"]) == Decimal("-12.00")
    assert metric["gross_margin_pct"] is None


def test_analytics_coverage_describes_seeded_data(client):
    response = client.get("/api/v1/analytics/coverage")

    assert response.status_code == 200
    assert response.json() == {
        "sales_start_date": "2025-01-02",
        "sales_end_date": "2025-03-31",
        "reporting_start_date": "2025-01-02",
        "reporting_end_date": "2025-03-31",
        "inventory_as_of": "2025-03-31",
        "currencies": ["INR"],
    }


def test_sales_trend_is_daily_and_date_bounded(client):
    response = client.get(
        "/api/v1/analytics/sales/trend",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["start_date"] == "2025-03-01"
    assert body["end_date"] == "2025-03-31"
    assert len(body["points"]) == 30
    assert all(point["currency"] == "INR" for point in body["points"])
    assert all("2025-03-01" <= point["date"] <= "2025-03-31" for point in body["points"])


def test_top_products_are_ranked_and_limited_per_currency(client):
    response = client.get(
        "/api/v1/analytics/products/top",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31", "limit": 3},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["limit_per_currency"] == 3
    assert len(body["items"]) == 3
    sales = [Decimal(item["net_sales"]) for item in body["items"]]
    assert sales == sorted(sales, reverse=True)
    assert all(item["currency"] == "INR" for item in body["items"])


def test_sales_summary_is_scoped_to_principal_organization(client, seeded_session: Session):
    other_organization = Organization(
        id=str(uuid4()),
        slug="other-tenant",
        name="Other Tenant",
        created_at=datetime.now(UTC),
    )
    other_store = Store(
        id=str(uuid4()),
        organization_id=other_organization.id,
        name="Other Store",
        timezone="UTC",
        currency="USD",
    )
    other_product = Product(
        id=str(uuid4()),
        organization_id=other_organization.id,
        sku="OTHER-1",
        name="Other Product",
        category="Test",
        unit_cost=Decimal("1.00"),
    )
    other_order = Order(
        id=str(uuid4()),
        store_id=other_store.id,
        external_ref="OTHER-ORDER-1",
        placed_at=datetime.combine(date(2025, 3, 10), time(12), tzinfo=UTC),
        status="completed",
        currency="USD",
    )
    seeded_session.add_all([other_organization, other_store, other_product, other_order])
    seeded_session.flush()
    seeded_session.add(
        OrderLine(
            id=str(uuid4()),
            order_id=other_order.id,
            product_id=other_product.id,
            quantity=999,
            unit_price=Decimal("999.00"),
            discount=Decimal("0.00"),
            unit_cost_at_sale=Decimal("1.00"),
        )
    )
    seeded_session.flush()

    response = client.get(
        "/api/v1/analytics/sales",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )

    assert response.status_code == 200
    metrics = response.json()["metrics_by_currency"]
    assert [metric["currency"] for metric in metrics] == ["INR"]
    assert metrics[0]["units_sold"] < 999

    profit = client.get(
        "/api/v1/analytics/profit",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )
    assert profit.status_code == 200
    assert [metric["currency"] for metric in profit.json()["metrics_by_currency"]] == ["INR"]

    top_products = client.get(
        "/api/v1/analytics/products/top",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )
    assert top_products.status_code == 200
    assert all(item["sku"] != "OTHER-1" for item in top_products.json()["items"])


def test_inventory_health_uses_latest_snapshot_and_window(client):
    response = client.get(
        "/api/v1/analytics/inventory/health",
        params={"as_of": "2025-03-31", "lookback_days": 30},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["as_of"] == "2025-03-31"
    assert body["lookback_days"] == 30
    assert len(body["items"]) == 4
    assert all(item["snapshot_at"].startswith("2025-03-31") for item in body["items"])
    assert all(
        item["available_units"] == item["on_hand"] - item["reserved"] for item in body["items"]
    )
    allowed = {"out_of_stock", "no_recent_demand", "low_stock", "healthy"}
    assert all(item["status"] in allowed for item in body["items"])


def test_seed_is_insert_once_and_repeatable(seeded_session: Session):
    before_orders = seeded_session.scalar(select(func.count()).select_from(Order))
    result = seed_synthetic_data(seeded_session)
    after_orders = seeded_session.scalar(select(func.count()).select_from(Order))

    assert result["created"] is False
    assert before_orders == after_orders == 90


def test_synthetic_seed_defaults_to_today_and_marks_demo_data(session: Session):
    result = seed_synthetic_data(session, days=7)
    latest_order = session.scalar(select(func.max(Order.placed_at)))
    organization = session.scalar(select(Organization).where(Organization.slug == "demo"))

    assert result["created"] is True
    assert latest_order is not None
    assert latest_order.date() == datetime.now(ZoneInfo("Asia/Kolkata")).date()
    assert organization is not None and organization.data_mode == "demo"


def test_sales_coverage_and_trend_use_organization_timezone(seeded_session: Session):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert organization is not None and store is not None and product is not None
    order = Order(
        id=str(uuid4()),
        store_id=store.id,
        external_ref="TZ-BOUNDARY-001",
        placed_at=datetime(2025, 3, 31, 20, tzinfo=UTC),
        status="completed",
        currency="INR",
    )
    seeded_session.add(order)
    seeded_session.flush()
    seeded_session.add(
        OrderLine(
            id=str(uuid4()),
            order_id=order.id,
            product_id=product.id,
            quantity=1,
            unit_price=Decimal("100.00"),
            discount=Decimal("0.00"),
            unit_cost_at_sale=Decimal("40.00"),
        )
    )
    seeded_session.flush()

    coverage = analytics_coverage(seeded_session, organization.id)
    trend = sales_trend(
        seeded_session, organization.id, date(2025, 4, 1), date(2025, 4, 1)
    )

    assert coverage.sales_end_date == date(2025, 4, 1)
    assert any(point.date == date(2025, 4, 1) and point.orders_count == 1 for point in trend.points)


def test_sales_rejects_inverted_date_range(client):
    response = client.get(
        "/api/v1/analytics/sales",
        params={"start_date": "2025-03-31", "end_date": "2025-03-01"},
    )

    assert response.status_code == 422


def test_viewer_role_can_read_analytics(client, seeded_session: Session):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-viewer", organization.id, "viewer"
    )

    response = client.get(
        "/api/v1/analytics/sales",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )

    assert response.status_code == 200
    export = client.get(
        "/api/v1/analytics/sales/export.csv",
        params={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )
    assert export.status_code == 200


def test_local_identity_resolves_seeded_membership(seeded_session: Session):
    principal = resolve_current_principal(
        seeded_session,
        Settings(
            environment="development",
            development_organization="demo",
            development_user="local-owner",
        ),
    )

    assert principal.role == "owner"
    assert principal.user_id == "local-owner"


def test_non_development_identity_is_not_enabled(seeded_session: Session):
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        resolve_current_principal(
            seeded_session,
            Settings(
                environment="production",
                development_organization="demo",
                development_user="local-owner",
            ),
        )

    assert error.value.status_code == 503


def test_inventory_does_not_expose_cross_tenant_product(client, seeded_session: Session):
    demo_organization = seeded_session.scalar(
        select(Organization).where(Organization.slug == "demo")
    )
    assert demo_organization is not None
    demo_store = seeded_session.scalar(
        select(Store).where(Store.organization_id == demo_organization.id)
    )
    assert demo_store is not None

    other_organization = Organization(
        id=str(uuid4()),
        slug="inventory-other-tenant",
        name="Inventory Other Tenant",
        created_at=datetime.now(UTC),
    )
    other_product = Product(
        id=str(uuid4()),
        organization_id=other_organization.id,
        sku="SECRET-SKU",
        name="Private Product",
        category="Test",
        unit_cost=Decimal("1.00"),
    )
    seeded_session.add_all([other_organization, other_product])
    seeded_session.flush()
    seeded_session.add(
        InventorySnapshot(
            id=str(uuid4()),
            store_id=demo_store.id,
            product_id=other_product.id,
            observed_at=datetime.combine(date(2025, 3, 31), time(23, 59), tzinfo=UTC),
            on_hand=10,
            reserved=0,
            incoming=0,
        )
    )
    seeded_session.flush()

    response = client.get(
        "/api/v1/analytics/inventory/health",
        params={"as_of": "2025-03-31", "lookback_days": 30},
    )

    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 4
    assert all(item["sku"] != "SECRET-SKU" for item in items)
    assert all(item["snapshot_at"].endswith(("Z", "+00:00")) for item in items)

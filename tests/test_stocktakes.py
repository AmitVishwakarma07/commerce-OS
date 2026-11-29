from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import (
    InventorySnapshot,
    InventoryStocktakeAudit,
    Organization,
    Product,
    Store,
    new_id,
)


def test_stocktake_appends_snapshot_and_is_idempotent(client, seeded_session: Session):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert store is not None and organization is not None and product is not None
    previous = seeded_session.scalar(
        select(InventorySnapshot)
        .where(InventorySnapshot.store_id == store.id, InventorySnapshot.product_id == product.id)
        .order_by(InventorySnapshot.observed_at.desc())
        .limit(1)
    )
    assert previous is not None
    previous_count = seeded_session.scalar(select(func.count()).select_from(InventorySnapshot))
    payload = {
        "store_id": store.id,
        "product_id": product.id,
        "request_id": "7ca42606-48d1-4d75-8b52-d2dc0d4ee3b9",
        "on_hand": 42,
        "reserved": 5,
        "incoming": 8,
        "reason": "Monthly cycle count",
    }

    response = client.post("/api/v1/inventory/stocktakes", json=payload)

    assert response.status_code == 201
    body = response.json()
    assert body["user_subject"] == "test-owner"
    assert body["reason"] == "Monthly cycle count"
    assert body["previous_on_hand"] == previous.on_hand
    assert body["previous_reserved"] == previous.reserved
    assert body["previous_snapshot_id"] == previous.id
    assert body["counted_on_hand"] == 42
    assert body["already_recorded"] is False
    assert seeded_session.scalar(select(func.count()).select_from(InventorySnapshot)) == previous_count + 1
    assert seeded_session.scalar(select(func.count()).select_from(InventoryStocktakeAudit)) == 1
    history = client.get("/api/v1/inventory/stocktakes/history")
    assert history.status_code == 200
    assert history.json()[0]["stocktake_id"] == body["stocktake_id"]
    assert history.json()[0]["user_subject"] == "test-owner"

    replay = client.post("/api/v1/inventory/stocktakes", json=payload)
    assert replay.status_code == 201
    assert replay.json()["already_recorded"] is True
    assert replay.json()["inventory_snapshot_id"] == body["inventory_snapshot_id"]
    assert seeded_session.scalar(select(func.count()).select_from(InventorySnapshot)) == previous_count + 1

    conflict = client.post(
        "/api/v1/inventory/stocktakes",
        json={**payload, "on_hand": 43},
    )
    assert conflict.status_code == 409

    local_date = datetime.fromisoformat(body["created_at"])
    local_date = local_date.astimezone(ZoneInfo(organization.reporting_timezone or "UTC")).date().isoformat()
    inventory = client.get(
        "/api/v1/analytics/inventory/health",
        params={"as_of": local_date},
    )
    assert inventory.status_code == 200
    updated = next(item for item in inventory.json()["items"] if item["sku"] == "SKU-TEE-001")
    assert updated["on_hand"] == 42
    assert updated["reserved"] == 5
    assert updated["incoming"] == 8


def test_stocktake_catalog_includes_products_without_prior_snapshots(client, seeded_session: Session):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert store is not None and organization is not None
    uncounted = Product(
        id=new_id(),
        organization_id=organization.id,
        sku="SKU-NEW-UNCHECKED",
        name="Uncounted Product",
        category="Test",
        unit_cost=Decimal("10.00"),
    )
    seeded_session.add(uncounted)
    seeded_session.flush()

    response = client.get("/api/v1/inventory/stocktakes/catalog", params={"store_id": store.id})

    assert response.status_code == 200
    item = next(row for row in response.json() if row["product_id"] == uncounted.id)
    assert item["snapshot_at"] is None
    assert item["on_hand"] is None


def test_stocktake_cannot_use_another_tenant_store_or_product(client, seeded_session: Session):
    other = Organization(id=new_id(), slug="other-stocktake", name="Other", created_at=datetime.now(UTC))
    store = Store(
        id=new_id(), organization_id=other.id, name="Other Store", timezone="UTC", currency="USD"
    )
    product = Product(
        id=new_id(), organization_id=other.id, sku="OTHER", name="Other", category="Test",
        unit_cost=Decimal("1.00"),
    )
    seeded_session.add_all([other, store, product])
    seeded_session.flush()
    response = client.post(
        "/api/v1/inventory/stocktakes",
        json={
            "store_id": store.id,
            "product_id": product.id,
            "request_id": str(uuid4()),
            "on_hand": 1,
            "reserved": 0,
            "incoming": 0,
            "reason": "Physical check",
        },
    )
    assert response.status_code == 404


def test_stocktake_endpoints_are_limited_to_owner_and_admin(client, seeded_session: Session):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert store is not None and product is not None
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", store.organization_id, "analyst"
    )

    catalog = client.get("/api/v1/inventory/stocktakes/catalog", params={"store_id": store.id})
    history = client.get("/api/v1/inventory/stocktakes/history")
    create = client.post(
        "/api/v1/inventory/stocktakes",
        json={
            "store_id": store.id,
            "product_id": product.id,
            "request_id": str(uuid4()),
            "on_hand": 1,
            "reserved": 0,
            "incoming": 0,
            "reason": "Physical check",
        },
    )

    assert catalog.status_code == history.status_code == create.status_code == 403


def test_stocktake_validates_reason_and_whole_number_limits(client, seeded_session: Session):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert store is not None and product is not None
    base = {
        "store_id": store.id,
        "product_id": product.id,
        "on_hand": 1,
        "reserved": 0,
        "incoming": 0,
    }
    blank_reason = client.post(
        "/api/v1/inventory/stocktakes",
        json={**base, "request_id": str(uuid4()), "reason": "    "},
    )
    oversized_count = client.post(
        "/api/v1/inventory/stocktakes",
        json={**base, "request_id": str(uuid4()), "reason": "Valid reason", "on_hand": 2_147_483_648},
    )
    decimal_count = client.post(
        "/api/v1/inventory/stocktakes",
        json={**base, "request_id": str(uuid4()), "reason": "Valid reason", "reserved": 1.5},
    )

    assert blank_reason.status_code == 422
    assert oversized_count.status_code == 422
    assert decimal_count.status_code == 422
    assert seeded_session.scalar(select(func.count()).select_from(InventoryStocktakeAudit)) == 0

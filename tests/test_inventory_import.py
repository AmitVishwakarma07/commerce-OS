from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import InventoryImportBatch, InventorySnapshot, Organization, Store, new_id

CSV_HEADER = "observed_at,sku,on_hand,reserved,incoming\n"


def test_inventory_csv_appends_one_tenant_scoped_snapshot_and_retries_idempotently(
    client, seeded_session: Session
):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None
    csv_content = (
        CSV_HEADER
        + "2025-04-15T18:30:00+05:30,SKU-TEE-001,45,5,20\n"
        + "2025-04-15T18:30:00+05:30,SKU-MUG-001,30,2,0\n"
    )
    before_snapshots = seeded_session.scalar(
        select(func.count()).select_from(InventorySnapshot)
    )

    preview = client.post(
        "/api/v1/imports/inventory/preview",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    assert preview.json()["input_rows"] == 2
    assert preview.json()["products_count"] == 2
    assert preview.json()["snapshot_at"] == "2025-04-15T13:00:00Z"
    assert seeded_session.scalar(select(func.count()).select_from(InventorySnapshot)) == before_snapshots

    committed = client.post(
        "/api/v1/imports/inventory/commit",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert committed.status_code == 200
    assert committed.json()["already_imported"] is False
    assert committed.json()["products_count"] == 2
    assert seeded_session.scalar(
        select(func.count()).select_from(InventorySnapshot)
    ) == before_snapshots + 2
    assert seeded_session.scalar(select(func.count()).select_from(InventoryImportBatch)) == 1

    duplicate = client.post(
        "/api/v1/imports/inventory/commit",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["already_imported"] is True
    assert duplicate.json()["import_batch_id"] == committed.json()["import_batch_id"]
    assert seeded_session.scalar(
        select(func.count()).select_from(InventorySnapshot)
    ) == before_snapshots + 2

    history = client.get("/api/v1/imports/inventory/history")
    assert history.status_code == 200
    assert history.json()[0]["snapshot_at"] == "2025-04-15T13:00:00Z"

    inventory = client.get(
        "/api/v1/analytics/inventory/health",
        params={"as_of": "2025-04-15", "lookback_days": 30},
    )
    assert inventory.status_code == 200
    tee = next(item for item in inventory.json()["items"] if item["sku"] == "SKU-TEE-001")
    assert tee["on_hand"] == 45
    assert tee["reserved"] == 5
    assert tee["available_units"] == 40


def test_inventory_csv_rejects_duplicate_skus_mixed_times_and_negative_counts(
    client, seeded_session: Session
):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None
    csv_content = (
        CSV_HEADER
        + "2025-04-15T12:00:00Z,SKU-TEE-001,10,1,0\n"
        + "2025-04-15T12:00:00Z,SKU-TEE-001,10,1,0\n"
        + "2025-04-16T12:00:00Z,SKU-MUG-001,10,1,0\n"
        + "2025-04-15T12:00:00Z,SKU-TOTE-001,10,1,-1\n"
        + "2025-04-15T12:00:00,SKU-MUG-001,10,1,0\n"
        + "2025-04-15T12:00:00Z,SKU-MUG-001,999999999999,1,0\n"
    )
    before_snapshots = seeded_session.scalar(
        select(func.count()).select_from(InventorySnapshot)
    )

    preview = client.post(
        "/api/v1/imports/inventory/preview",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert preview.json()["error_count"] == 5
    assert {issue["code"] for issue in preview.json()["errors"]} == {
        "duplicate_sku",
        "inconsistent_snapshot_time",
        "invalid_stock_count",
        "timezone_required",
    }

    committed = client.post(
        "/api/v1/imports/inventory/commit",
        params={"store_id": store.id},
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )
    assert committed.status_code == 422
    assert seeded_session.scalar(
        select(func.count()).select_from(InventorySnapshot)
    ) == before_snapshots
    assert seeded_session.scalar(select(func.count()).select_from(InventoryImportBatch)) == 0


def test_inventory_import_endpoints_reject_other_tenants_store(client, seeded_session: Session):
    organization = Organization(
        id=new_id(),
        slug="another-tenant",
        name="Another Tenant",
        created_at=datetime.now(UTC),
    )
    other_store = Store(
        id=new_id(),
        organization_id=organization.id,
        name="Other Store",
        timezone="UTC",
        currency="INR",
    )
    seeded_session.add_all([organization, other_store])
    seeded_session.flush()

    stores = client.get("/api/v1/imports/stores")
    assert stores.status_code == 200
    assert [store["id"] for store in stores.json()] == [
        seeded_session.scalar(select(Store.id).where(Store.name == "Demo Store"))
    ]

    response = client.post(
        "/api/v1/imports/inventory/preview",
        params={"store_id": other_store.id},
        content=CSV_HEADER + "2025-04-15T12:00:00Z,SKU-TEE-001,10,1,0\n",
        headers={"Content-Type": "text/csv"},
    )
    assert response.status_code == 404


def test_inventory_csv_rejects_existing_observation_and_non_owner(client, seeded_session: Session):
    store = seeded_session.scalar(select(Store).where(Store.name == "Demo Store"))
    assert store is not None
    existing_observation = (
        CSV_HEADER
        + "2025-03-31T23:59:00Z,SKU-TEE-001,90,0,0\n"
    )
    conflict = client.post(
        "/api/v1/imports/inventory/preview",
        params={"store_id": store.id},
        content=existing_observation,
        headers={"Content-Type": "text/csv"},
    )
    assert conflict.status_code == 200
    assert conflict.json()["valid"] is False
    assert conflict.json()["errors"][0]["code"] == "snapshot_exists"

    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", store.organization_id, "analyst"
    )
    forbidden = client.get("/api/v1/imports/inventory/history")
    assert forbidden.status_code == 403

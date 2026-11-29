from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import (
    OrderLine,
    Product,
    ProductImportBatch,
)

CSV_HEADER = "sku,name,category,unit_cost\n"


def test_product_catalog_preview_commit_and_retry_preserve_historical_costs(
    client, seeded_session: Session
):
    csv_content = (
        CSV_HEADER
        + "SKU-TEE-001,Everyday Tee Updated,Apparel,325.00\n"
        + "SKU-NEW-001,New Kitchen Item,Kitchen,499.00\n"
    )
    before_products = seeded_session.scalar(select(func.count()).select_from(Product))
    existing_product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    assert existing_product is not None
    historical_cost = seeded_session.scalar(
        select(OrderLine.unit_cost_at_sale)
        .join(Product, Product.id == OrderLine.product_id)
        .where(Product.id == existing_product.id)
        .limit(1)
    )
    assert historical_cost == Decimal("350.00")

    preview = client.post(
        "/api/v1/imports/products/preview",
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert preview.status_code == 200
    assert preview.json()["valid"] is True
    assert preview.json()["products_created"] == 1
    assert preview.json()["products_updated"] == 1
    assert seeded_session.scalar(select(func.count()).select_from(Product)) == before_products

    committed = client.post(
        "/api/v1/imports/products/commit",
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert committed.status_code == 200
    assert committed.json()["already_imported"] is False
    assert committed.json()["products_created"] == 1
    assert committed.json()["products_updated"] == 1
    updated_product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-TEE-001"))
    new_product = seeded_session.scalar(select(Product).where(Product.sku == "SKU-NEW-001"))
    assert updated_product is not None
    assert new_product is not None
    assert updated_product.name == "Everyday Tee Updated"
    assert updated_product.unit_cost == Decimal("325.00")
    assert (
        seeded_session.scalar(
            select(OrderLine.unit_cost_at_sale)
            .where(OrderLine.product_id == updated_product.id)
            .limit(1)
        )
        == historical_cost
    )

    duplicate = client.post(
        "/api/v1/imports/products/commit",
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["already_imported"] is True
    assert duplicate.json()["import_batch_id"] == committed.json()["import_batch_id"]
    assert seeded_session.scalar(select(func.count()).select_from(Product)) == before_products + 1
    assert seeded_session.scalar(select(func.count()).select_from(ProductImportBatch)) == 1

    history = client.get("/api/v1/imports/products/history")
    assert history.status_code == 200
    assert history.json()[0]["products_updated"] == 1


def test_invalid_product_csv_is_rejected_without_partial_updates(client, seeded_session: Session):
    csv_content = (
        CSV_HEADER
        + "SKU-NEW-002,First Item,Kitchen,100.00\n"
        + "SKU-NEW-002,Duplicate Item,Kitchen,200.00\n"
        + "SKU-TEE-001,Invalid Cost,Apparel,-1.00\n"
    )

    preview = client.post(
        "/api/v1/imports/products/preview",
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )
    assert preview.status_code == 200
    assert preview.json()["valid"] is False
    assert preview.json()["error_count"] == 2
    assert {issue["code"] for issue in preview.json()["errors"]} == {
        "duplicate_sku",
        "negative_unit_cost",
    }

    committed = client.post(
        "/api/v1/imports/products/commit",
        content=csv_content,
        headers={"Content-Type": "text/csv"},
    )

    assert committed.status_code == 422
    assert seeded_session.scalar(select(Product).where(Product.sku == "SKU-NEW-002")) is None
    assert seeded_session.scalar(select(func.count()).select_from(ProductImportBatch)) == 0


def test_product_import_is_owner_only(client, seeded_session: Session):
    organization_id = seeded_session.scalar(
        select(Product.organization_id).where(Product.sku == "SKU-TEE-001")
    )
    assert organization_id is not None
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", organization_id, "analyst"
    )

    response = client.post(
        "/api/v1/imports/products/preview",
        content=CSV_HEADER,
        headers={"Content-Type": "text/csv"},
    )

    assert response.status_code == 403

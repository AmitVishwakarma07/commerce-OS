"""Human-entered inventory stocktakes with an immutable actor and reason trail."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from commerceos.models import (
    InventorySnapshot,
    InventoryStocktakeAudit,
    Product,
    Store,
    new_id,
)

MAX_STOCK_COUNT = 2_147_483_647


class StocktakeInput(BaseModel):
    store_id: str = Field(min_length=1, max_length=36)
    product_id: str = Field(min_length=1, max_length=36)
    request_id: UUID
    on_hand: int = Field(strict=True, ge=0, le=MAX_STOCK_COUNT)
    reserved: int = Field(strict=True, ge=0, le=MAX_STOCK_COUNT)
    incoming: int = Field(strict=True, ge=0, le=MAX_STOCK_COUNT)
    reason: str = Field(min_length=5, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Reason must contain at least five non-space characters.")
        return value


class StocktakeCatalogItem(BaseModel):
    product_id: str
    sku: str
    product_name: str
    category: str
    snapshot_at: datetime | None
    on_hand: int | None
    reserved: int | None
    incoming: int | None


class StocktakeResult(BaseModel):
    stocktake_id: str
    inventory_snapshot_id: str
    request_id: UUID
    store_id: str
    store_name: str
    product_id: str
    sku: str
    product_name: str
    user_subject: str
    reason: str
    previous_snapshot_id: str | None
    previous_snapshot_at: datetime | None
    previous_on_hand: int | None
    previous_reserved: int | None
    previous_incoming: int | None
    counted_on_hand: int
    counted_reserved: int
    counted_incoming: int
    created_at: datetime
    already_recorded: bool


class StocktakeConflictError(ValueError):
    pass


class StocktakeNotFoundError(ValueError):
    pass


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _request_hash(
    organization_id: str, user_subject: str, payload: StocktakeInput
) -> str:
    data = {
        "organization_id": organization_id,
        "user_subject": user_subject,
        "store_id": payload.store_id,
        "product_id": payload.product_id,
        "on_hand": payload.on_hand,
        "reserved": payload.reserved,
        "incoming": payload.incoming,
        "reason": payload.reason,
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _result(audit: InventoryStocktakeAudit, *, already_recorded: bool) -> StocktakeResult:
    return StocktakeResult(
        stocktake_id=audit.id,
        inventory_snapshot_id=audit.inventory_snapshot_id,
        request_id=UUID(audit.request_id),
        store_id=audit.store_id,
        store_name=audit.store_name,
        product_id=audit.product_id,
        sku=audit.sku,
        product_name=audit.product_name,
        user_subject=audit.user_subject,
        reason=audit.reason,
        previous_snapshot_id=audit.previous_snapshot_id,
        previous_snapshot_at=(
            _utc(audit.previous_snapshot_at) if audit.previous_snapshot_at is not None else None
        ),
        previous_on_hand=audit.previous_on_hand,
        previous_reserved=audit.previous_reserved,
        previous_incoming=audit.previous_incoming,
        counted_on_hand=audit.counted_on_hand,
        counted_reserved=audit.counted_reserved,
        counted_incoming=audit.counted_incoming,
        created_at=_utc(audit.created_at),
        already_recorded=already_recorded,
    )


def list_stocktake_catalog(
    session: Session, organization_id: str, store_id: str
) -> list[StocktakeCatalogItem]:
    store = session.scalar(
        select(Store.id).where(Store.id == store_id, Store.organization_id == organization_id)
    )
    if store is None:
        raise StocktakeNotFoundError("Store not found in this organization.")

    ranked_snapshots = (
        select(
            InventorySnapshot.product_id.label("product_id"),
            InventorySnapshot.observed_at.label("snapshot_at"),
            InventorySnapshot.on_hand.label("on_hand"),
            InventorySnapshot.reserved.label("reserved"),
            InventorySnapshot.incoming.label("incoming"),
            func.row_number()
            .over(
                partition_by=InventorySnapshot.product_id,
                order_by=(InventorySnapshot.observed_at.desc(), InventorySnapshot.id.desc()),
            )
            .label("rank"),
        )
        .where(InventorySnapshot.store_id == store_id)
        .subquery()
    )
    rows = session.execute(
        select(
            Product.id,
            Product.sku,
            Product.name,
            Product.category,
            ranked_snapshots.c.snapshot_at,
            ranked_snapshots.c.on_hand,
            ranked_snapshots.c.reserved,
            ranked_snapshots.c.incoming,
        )
        .outerjoin(
            ranked_snapshots,
            (ranked_snapshots.c.product_id == Product.id) & (ranked_snapshots.c.rank == 1),
        )
        .where(Product.organization_id == organization_id)
        .order_by(Product.sku, Product.id)
    )
    return [
        StocktakeCatalogItem(
            product_id=row.id,
            sku=row.sku,
            product_name=row.name,
            category=row.category,
            snapshot_at=_utc(row.snapshot_at) if row.snapshot_at is not None else None,
            on_hand=row.on_hand,
            reserved=row.reserved,
            incoming=row.incoming,
        )
        for row in rows
    ]


def record_stocktake(
    session: Session,
    organization_id: str,
    user_subject: str,
    payload: StocktakeInput,
) -> StocktakeResult:
    store = session.scalar(
        select(Store).where(
            Store.id == payload.store_id,
            Store.organization_id == organization_id,
        ).with_for_update()
    )
    product = session.scalar(
        select(Product).where(
            Product.id == payload.product_id,
            Product.organization_id == organization_id,
        )
    )
    if store is None or product is None:
        raise StocktakeNotFoundError("Store or product not found in this organization.")

    request_id = str(payload.request_id)
    request_sha256 = _request_hash(organization_id, user_subject, payload)
    prior_request = session.scalar(
        select(InventoryStocktakeAudit).where(
            InventoryStocktakeAudit.organization_id == organization_id,
            InventoryStocktakeAudit.request_id == request_id,
        )
    )
    if prior_request is not None:
        if prior_request.request_sha256 != request_sha256:
            raise StocktakeConflictError("This request ID was already used for different stocktake data.")
        return _result(prior_request, already_recorded=True)

    previous = session.scalar(
        select(InventorySnapshot)
        .where(
            InventorySnapshot.store_id == store.id,
            InventorySnapshot.product_id == product.id,
        )
        .order_by(InventorySnapshot.observed_at.desc(), InventorySnapshot.id.desc())
        .limit(1)
    )
    created_at = datetime.now(UTC)
    if previous is not None and _utc(previous.observed_at) >= created_at:
        raise StocktakeConflictError(
            "A snapshot for this SKU is already at or after the current server time. Try again later."
        )

    snapshot = InventorySnapshot(
        id=new_id(),
        store_id=store.id,
        product_id=product.id,
        observed_at=created_at,
        on_hand=payload.on_hand,
        reserved=payload.reserved,
        incoming=payload.incoming,
    )
    audit = InventoryStocktakeAudit(
        id=new_id(),
        organization_id=organization_id,
        store_id=store.id,
        product_id=product.id,
        inventory_snapshot_id=snapshot.id,
        request_id=request_id,
        request_sha256=request_sha256,
        user_subject=user_subject,
        store_name=store.name,
        sku=product.sku,
        product_name=product.name,
        reason=payload.reason,
        previous_snapshot_id=previous.id if previous is not None else None,
        previous_snapshot_at=previous.observed_at if previous is not None else None,
        previous_on_hand=previous.on_hand if previous is not None else None,
        previous_reserved=previous.reserved if previous is not None else None,
        previous_incoming=previous.incoming if previous is not None else None,
        counted_on_hand=payload.on_hand,
        counted_reserved=payload.reserved,
        counted_incoming=payload.incoming,
        created_at=created_at,
    )
    try:
        session.add_all([snapshot, audit])
        session.commit()
    except IntegrityError as error:
        session.rollback()
        prior_request = session.scalar(
            select(InventoryStocktakeAudit).where(
                InventoryStocktakeAudit.organization_id == organization_id,
                InventoryStocktakeAudit.request_id == request_id,
            )
        )
        if prior_request is not None and prior_request.request_sha256 == request_sha256:
            return _result(prior_request, already_recorded=True)
        raise StocktakeConflictError(
            "Inventory changed while saving this stocktake. Refresh the product and try again."
        ) from error
    return _result(audit, already_recorded=False)


def list_stocktake_history(
    session: Session, organization_id: str, limit: int = 10
) -> list[StocktakeResult]:
    audits = session.scalars(
        select(InventoryStocktakeAudit)
        .where(InventoryStocktakeAudit.organization_id == organization_id)
        .order_by(InventoryStocktakeAudit.created_at.desc(), InventoryStocktakeAudit.id.desc())
        .limit(limit)
    )
    return [_result(audit, already_recorded=False) for audit in audits]

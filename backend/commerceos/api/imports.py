from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, require_admin
from commerceos.db import get_session
from commerceos.models import SalesImportBatch, Store
from commerceos.services.customers import (
    CustomerImportConflictError,
    CustomerImportHistoryItem,
    CustomerImportPreview,
    CustomerImportResult,
    CustomerImportValidationError,
    commit_customer_import,
    list_customer_import_history,
    preview_customer_import,
)
from commerceos.services.expense_import import (
    ExpenseImportConflictError,
    ExpenseImportHistoryItem,
    ExpenseImportPreview,
    ExpenseImportResult,
    ExpenseImportValidationError,
    ExpenseTransactionHistoryItem,
    commit_expense_import,
    list_expense_import_history,
    list_expense_transactions,
    preview_expense_import,
)
from commerceos.services.inventory_import import (
    InventoryImportConflictError,
    InventoryImportHistoryItem,
    InventoryImportPreview,
    InventoryImportResult,
    InventoryImportValidationError,
    commit_inventory_import,
    list_inventory_import_history,
    preview_inventory_import,
)
from commerceos.services.product_import import (
    ProductImportConflictError,
    ProductImportHistoryItem,
    ProductImportPreview,
    ProductImportResult,
    ProductImportValidationError,
    commit_product_import,
    list_product_import_history,
    preview_product_import,
)
from commerceos.services.refund_import import (
    RefundImportConflictError,
    RefundImportHistoryItem,
    RefundImportPreview,
    RefundImportResult,
    RefundImportValidationError,
    RefundTransactionHistoryItem,
    commit_refund_import,
    list_refund_import_history,
    list_refund_transactions,
    preview_refund_import,
)
from commerceos.services.sales_import import (
    MAX_IMPORT_BYTES,
    SalesImportConflictError,
    SalesImportPreview,
    SalesImportResult,
    SalesImportValidationError,
    commit_sales_import,
    preview_sales_import,
)

router = APIRouter(prefix="/api/v1/imports", tags=["imports"])
CSV_REQUEST_BODY = {
    "requestBody": {
        "required": True,
        "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
    }
}


class ImportStoreResponse(BaseModel):
    id: str
    name: str
    currency: str


class SalesImportHistoryItem(BaseModel):
    import_batch_id: str
    store_id: str
    user_subject: str
    source_sha256: str
    input_rows: int
    order_count: int
    line_count: int
    created_at: datetime


@router.get("/expenses/history", response_model=list[ExpenseImportHistoryItem])
def list_expense_csv_import_history(
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[ExpenseImportHistoryItem]:
    return list_expense_import_history(session, principal.organization_id, limit)


@router.get("/expenses/transactions", response_model=list[ExpenseTransactionHistoryItem])
def list_expense_csv_transactions(
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[ExpenseTransactionHistoryItem]:
    return list_expense_transactions(session, principal.organization_id, limit)


@router.post("/expenses/preview", response_model=ExpenseImportPreview, openapi_extra=CSV_REQUEST_BODY)
async def preview_expense_csv_import(
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> ExpenseImportPreview:
    content = await _read_csv_body(request)
    return preview_expense_import(session, principal.organization_id, content)


@router.post("/expenses/commit", response_model=ExpenseImportResult, openapi_extra=CSV_REQUEST_BODY)
async def commit_expense_csv_import(
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> ExpenseImportResult:
    content = await _read_csv_body(request)
    try:
        return commit_expense_import(
            session, principal.organization_id, principal.user_id, content
        )
    except ExpenseImportValidationError as error:
        raise HTTPException(status_code=422, detail=error.preview.model_dump(mode="json")) from error
    except ExpenseImportConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


async def _read_csv_body(request: Request) -> bytes:
    media_type = request.headers.get("content-type", "").split(";", maxsplit=1)[0].strip().lower()
    if media_type != "text/csv":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Send the file as text/csv.",
        )
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_IMPORT_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"CSV cannot exceed {MAX_IMPORT_BYTES // (1024 * 1024)} MiB.",
                )
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header.") from None

    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_IMPORT_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"CSV cannot exceed {MAX_IMPORT_BYTES // (1024 * 1024)} MiB.",
            )
        content.extend(chunk)
    return bytes(content)


@router.get("/customers/history", response_model=list[CustomerImportHistoryItem])
def list_customer_csv_import_history(
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[CustomerImportHistoryItem]:
    return list_customer_import_history(session, principal.organization_id, limit)


@router.post(
    "/customers/preview", response_model=CustomerImportPreview, openapi_extra=CSV_REQUEST_BODY
)
async def preview_customer_csv_import(
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> CustomerImportPreview:
    content = await _read_csv_body(request)
    return preview_customer_import(session, principal.organization_id, content)


@router.post(
    "/customers/commit", response_model=CustomerImportResult, openapi_extra=CSV_REQUEST_BODY
)
async def commit_customer_csv_import(
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> CustomerImportResult:
    content = await _read_csv_body(request)
    try:
        return commit_customer_import(
            session,
            principal.organization_id,
            principal.user_id,
            content,
        )
    except CustomerImportValidationError as error:
        raise HTTPException(status_code=422, detail=error.preview.model_dump(mode="json")) from error
    except CustomerImportConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


def _get_store(session: Session, principal: Principal, store_id: str) -> Store:
    store = session.scalar(
        select(Store).where(
            Store.id == store_id,
            Store.organization_id == principal.organization_id,
        )
    )
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found in this organization.")
    return store


@router.get("/stores", response_model=list[ImportStoreResponse])
def list_import_stores(
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[ImportStoreResponse]:
    stores = session.scalars(
        select(Store)
        .where(Store.organization_id == principal.organization_id)
        .order_by(Store.name, Store.id)
    )
    return [
        ImportStoreResponse(id=store.id, name=store.name, currency=store.currency)
        for store in stores
    ]


@router.get("/sales/history", response_model=list[SalesImportHistoryItem])
def list_sales_import_history(
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[SalesImportHistoryItem]:
    batches = session.scalars(
        select(SalesImportBatch)
        .where(SalesImportBatch.organization_id == principal.organization_id)
        .order_by(SalesImportBatch.created_at.desc(), SalesImportBatch.id)
        .limit(limit)
    )
    return [
        SalesImportHistoryItem(
            import_batch_id=batch.id,
            store_id=batch.store_id,
            user_subject=batch.user_subject,
            source_sha256=batch.source_sha256,
            input_rows=batch.input_rows,
            order_count=batch.order_count,
            line_count=batch.line_count,
            created_at=batch.created_at,
        )
        for batch in batches
    ]


@router.post("/sales/preview", response_model=SalesImportPreview, openapi_extra=CSV_REQUEST_BODY)
async def preview_sales_csv_import(
    store_id: str,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> SalesImportPreview:
    store = _get_store(session, principal, store_id)
    content = await _read_csv_body(request)
    return preview_sales_import(session, principal.organization_id, store, content)


@router.post("/sales/commit", response_model=SalesImportResult, openapi_extra=CSV_REQUEST_BODY)
async def commit_sales_csv_import(
    store_id: str,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> SalesImportResult:
    store = _get_store(session, principal, store_id)
    content = await _read_csv_body(request)
    try:
        return commit_sales_import(
            session,
            principal.organization_id,
            principal.user_id,
            store,
            content,
        )
    except SalesImportValidationError as error:
        raise HTTPException(
            status_code=422,
            detail=error.preview.model_dump(mode="json"),
        ) from error
    except SalesImportConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/refunds/history", response_model=list[RefundImportHistoryItem])
def list_refund_csv_import_history(
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[RefundImportHistoryItem]:
    return list_refund_import_history(session, principal.organization_id, limit)


@router.get("/refunds/transactions", response_model=list[RefundTransactionHistoryItem])
def list_refund_csv_transactions(
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[RefundTransactionHistoryItem]:
    return list_refund_transactions(session, principal.organization_id, limit)


@router.post("/refunds/preview", response_model=RefundImportPreview, openapi_extra=CSV_REQUEST_BODY)
async def preview_refund_csv_import(
    store_id: str,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> RefundImportPreview:
    store = _get_store(session, principal, store_id)
    content = await _read_csv_body(request)
    return preview_refund_import(session, principal.organization_id, store, content)


@router.post("/refunds/commit", response_model=RefundImportResult, openapi_extra=CSV_REQUEST_BODY)
async def commit_refund_csv_import(
    store_id: str,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> RefundImportResult:
    store = _get_store(session, principal, store_id)
    content = await _read_csv_body(request)
    try:
        return commit_refund_import(
            session, principal.organization_id, principal.user_id, store, content
        )
    except RefundImportValidationError as error:
        raise HTTPException(status_code=422, detail=error.preview.model_dump(mode="json")) from error
    except RefundImportConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/products/history", response_model=list[ProductImportHistoryItem])
def list_product_csv_import_history(
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[ProductImportHistoryItem]:
    return list_product_import_history(session, principal.organization_id, limit)


@router.post(
    "/products/preview", response_model=ProductImportPreview, openapi_extra=CSV_REQUEST_BODY
)
async def preview_product_csv_import(
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> ProductImportPreview:
    content = await _read_csv_body(request)
    return preview_product_import(session, principal.organization_id, content)


@router.post("/products/commit", response_model=ProductImportResult, openapi_extra=CSV_REQUEST_BODY)
async def commit_product_csv_import(
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> ProductImportResult:
    content = await _read_csv_body(request)
    try:
        return commit_product_import(
            session,
            principal.organization_id,
            principal.user_id,
            content,
        )
    except ProductImportValidationError as error:
        raise HTTPException(
            status_code=422,
            detail=error.preview.model_dump(mode="json"),
        ) from error
    except ProductImportConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error


@router.get("/inventory/history", response_model=list[InventoryImportHistoryItem])
def list_inventory_csv_import_history(
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[InventoryImportHistoryItem]:
    return list_inventory_import_history(session, principal.organization_id, limit)


@router.post(
    "/inventory/preview", response_model=InventoryImportPreview, openapi_extra=CSV_REQUEST_BODY
)
async def preview_inventory_csv_import(
    store_id: str,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> InventoryImportPreview:
    store = _get_store(session, principal, store_id)
    content = await _read_csv_body(request)
    return preview_inventory_import(session, principal.organization_id, store, content)


@router.post(
    "/inventory/commit", response_model=InventoryImportResult, openapi_extra=CSV_REQUEST_BODY
)
async def commit_inventory_csv_import(
    store_id: str,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> InventoryImportResult:
    store = _get_store(session, principal, store_id)
    content = await _read_csv_body(request)
    try:
        return commit_inventory_import(
            session,
            principal.organization_id,
            principal.user_id,
            store,
            content,
        )
    except InventoryImportValidationError as error:
        raise HTTPException(
            status_code=422,
            detail=error.preview.model_dump(mode="json"),
        ) from error
    except InventoryImportConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from commerceos.auth import Principal, require_admin
from commerceos.db import get_session
from commerceos.services.stocktakes import (
    StocktakeCatalogItem,
    StocktakeConflictError,
    StocktakeInput,
    StocktakeNotFoundError,
    StocktakeResult,
    list_stocktake_catalog,
    list_stocktake_history,
    record_stocktake,
)

router = APIRouter(prefix="/api/v1/inventory/stocktakes", tags=["inventory"])


@router.get("/catalog", response_model=list[StocktakeCatalogItem])
def read_stocktake_catalog(
    store_id: str,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[StocktakeCatalogItem]:
    try:
        return list_stocktake_catalog(session, principal.organization_id, store_id)
    except StocktakeNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/history", response_model=list[StocktakeResult])
def read_stocktake_history(
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> list[StocktakeResult]:
    return list_stocktake_history(session, principal.organization_id, limit)


@router.post("", response_model=StocktakeResult, status_code=status.HTTP_201_CREATED)
def create_stocktake(
    payload: StocktakeInput,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> StocktakeResult:
    try:
        return record_stocktake(session, principal.organization_id, principal.user_id, payload)
    except StocktakeNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except StocktakeConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

"""Tenant-scoped customer directory and profile endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from commerceos.auth import Principal, require_admin
from commerceos.db import get_session
from commerceos.services.customers import (
    CustomerDirectoryResponse,
    CustomerProfile,
    get_customer_profile,
    list_customers,
)

router = APIRouter(prefix="/api/v1/customers", tags=["customers"])


@router.get("", response_model=CustomerDirectoryResponse)
def customer_directory(
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> CustomerDirectoryResponse:
    return list_customers(
        session,
        principal.organization_id,
        search=search.strip() if search else None,
        limit=limit,
        offset=offset,
    )


@router.get("/{customer_id}", response_model=CustomerProfile)
def customer_profile(
    customer_id: str,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> CustomerProfile:
    profile = get_customer_profile(session, principal.organization_id, customer_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Customer not found in this organization.")
    return profile

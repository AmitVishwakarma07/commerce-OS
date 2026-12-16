from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from commerceos.auth import Principal, require_admin, require_analyst
from commerceos.db import get_session
from commerceos.schemas import (
    AnalyticsCoverageResponse,
    InventoryHealthResponse,
    ProfitAnalyticsResponse,
    ProfitTrendResponse,
    SalesAnalyticsResponse,
    SalesTrendResponse,
    TopProductsResponse,
)
from commerceos.services.analytics import (
    analytics_coverage,
    inventory_health,
    profit_summary,
    profit_trend,
    sales_summary,
    sales_trend,
    top_products,
)
from commerceos.services.expense_export import expense_report_csv
from commerceos.services.refund_export import refund_report_csv
from commerceos.services.sales_export import sales_report_csv

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _validate_date_window(start_date: date, end_date: date) -> None:
    if end_date < start_date:
        raise HTTPException(status_code=422, detail="end_date must be on or after start_date.")
    if (end_date - start_date).days > 366:
        raise HTTPException(status_code=422, detail="Date range cannot exceed 367 inclusive days.")


@router.get("/coverage", response_model=AnalyticsCoverageResponse)
def read_analytics_coverage(
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> AnalyticsCoverageResponse:
    return analytics_coverage(session, principal.organization_id)


@router.get("/sales", response_model=SalesAnalyticsResponse)
def read_sales_summary(
    start_date: date = Query(..., description="First included organization-local sales/refund date."),
    end_date: date = Query(..., description="Last included organization-local sales/refund date."),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> SalesAnalyticsResponse:
    _validate_date_window(start_date, end_date)
    return sales_summary(session, principal.organization_id, start_date, end_date)


@router.get("/sales/export.csv", response_class=Response)
def export_sales_report(
    start_date: date = Query(..., description="First included organization-local order date."),
    end_date: date = Query(..., description="Last included organization-local order date."),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> Response:
    _validate_date_window(start_date, end_date)
    filename = f"commerceos-sales-{start_date.isoformat()}-to-{end_date.isoformat()}.csv"
    return Response(
        content=sales_report_csv(session, principal.organization_id, start_date, end_date),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/refunds/export.csv", response_class=Response)
def export_refund_report(
    start_date: date = Query(..., description="First included organization-local refund date."),
    end_date: date = Query(..., description="Last included organization-local refund date."),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> Response:
    _validate_date_window(start_date, end_date)
    filename = f"commerceos-refunds-{start_date.isoformat()}-to-{end_date.isoformat()}.csv"
    return Response(
        content=refund_report_csv(session, principal.organization_id, start_date, end_date),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/expenses/export.csv", response_class=Response)
def export_expense_report(
    start_date: date = Query(..., description="First included organization-local expense date."),
    end_date: date = Query(..., description="Last included organization-local expense date."),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_admin),
) -> Response:
    _validate_date_window(start_date, end_date)
    filename = f"commerceos-expenses-{start_date.isoformat()}-to-{end_date.isoformat()}.csv"
    return Response(
        content=expense_report_csv(session, principal.organization_id, start_date, end_date),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/profit", response_model=ProfitAnalyticsResponse)
def read_profit_summary(
    start_date: date = Query(..., description="First included local order, refund, or expense date."),
    end_date: date = Query(..., description="Last included local order, refund, or expense date."),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> ProfitAnalyticsResponse:
    _validate_date_window(start_date, end_date)
    return profit_summary(session, principal.organization_id, start_date, end_date)


@router.get("/profit/trend", response_model=ProfitTrendResponse)
def read_profit_trend(
    start_date: date = Query(..., description="First included local order, refund, or expense date."),
    end_date: date = Query(..., description="Last included local order, refund, or expense date."),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> ProfitTrendResponse:
    _validate_date_window(start_date, end_date)
    return profit_trend(session, principal.organization_id, start_date, end_date)


@router.get("/sales/trend", response_model=SalesTrendResponse)
def read_sales_trend(
    start_date: date = Query(..., description="First included organization-local sales/refund date."),
    end_date: date = Query(..., description="Last included organization-local sales/refund date."),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> SalesTrendResponse:
    _validate_date_window(start_date, end_date)
    return sales_trend(session, principal.organization_id, start_date, end_date)


@router.get("/products/top", response_model=TopProductsResponse)
def read_top_products(
    start_date: date = Query(..., description="First included organization-local order date."),
    end_date: date = Query(..., description="Last included organization-local order date."),
    limit: int = Query(default=5, ge=1, le=20),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> TopProductsResponse:
    _validate_date_window(start_date, end_date)
    return top_products(session, principal.organization_id, start_date, end_date, limit)


@router.get("/inventory/health", response_model=InventoryHealthResponse)
def read_inventory_health(
    as_of: date | None = Query(
        default=None, description="Organization-local inventory date; defaults to latest."
    ),
    lookback_days: int = Query(default=30, ge=1, le=180),
    low_stock_days: float = Query(default=7.0, gt=0, le=90),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> InventoryHealthResponse:
    return inventory_health(
        session, principal.organization_id, as_of, lookback_days, low_stock_days
    )

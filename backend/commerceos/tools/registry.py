from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, cast
from uuid import uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.auth import Principal
from commerceos.models import AgentRunAudit, ToolExecutionAudit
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
from commerceos.tools.contracts import (
    DataCoverageInput,
    DateWindowInput,
    InventoryHealthInput,
    ToolDefinition,
    TopProductsInput,
)


class ToolAuditError(Exception):
    def __init__(self, audit_id: str) -> None:
        self.audit_id = audit_id
        super().__init__(audit_id)


class ToolNotFoundError(ToolAuditError):
    pass


class ToolArgumentsError(ToolAuditError):
    pass


class ToolAccessError(ToolAuditError):
    pass


class ToolExecutionError(ToolAuditError):
    pass


ToolResult = (
    AnalyticsCoverageResponse
    | SalesAnalyticsResponse
    | SalesTrendResponse
    | ProfitAnalyticsResponse
    | ProfitTrendResponse
    | TopProductsResponse
    | InventoryHealthResponse
)
ToolFunction = Callable[[Session, str, BaseModel], ToolResult]
ALL_ANALYTICS_ROLES = ("owner", "admin", "analyst", "viewer")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    allowed_roles: tuple[str, ...]
    execute: ToolFunction


def _run_sales_summary(session: Session, organization_id: str, raw: BaseModel) -> ToolResult:
    arguments = cast(DateWindowInput, raw)
    return sales_summary(session, organization_id, arguments.start_date, arguments.end_date)


def _run_sales_trend(session: Session, organization_id: str, raw: BaseModel) -> ToolResult:
    arguments = cast(DateWindowInput, raw)
    return sales_trend(session, organization_id, arguments.start_date, arguments.end_date)


def _run_top_products(session: Session, organization_id: str, raw: BaseModel) -> ToolResult:
    arguments = cast(TopProductsInput, raw)
    return top_products(
        session,
        organization_id,
        arguments.start_date,
        arguments.end_date,
        arguments.limit,
    )


def _run_inventory_health(session: Session, organization_id: str, raw: BaseModel) -> ToolResult:
    arguments = cast(InventoryHealthInput, raw)
    return inventory_health(
        session,
        organization_id,
        arguments.as_of,
        arguments.lookback_days,
        arguments.low_stock_days,
    )


def _run_data_coverage(session: Session, organization_id: str, raw: BaseModel) -> ToolResult:
    del raw
    return analytics_coverage(session, organization_id)


def _run_profit_summary(session: Session, organization_id: str, raw: BaseModel) -> ToolResult:
    arguments = cast(DateWindowInput, raw)
    return profit_summary(session, organization_id, arguments.start_date, arguments.end_date)


def _run_profit_trend(session: Session, organization_id: str, raw: BaseModel) -> ToolResult:
    arguments = cast(DateWindowInput, raw)
    return profit_trend(session, organization_id, arguments.start_date, arguments.end_date)


DEFAULT_TOOL_SPECS = (
    ToolSpec(
        name="data_coverage",
        description="List available sales/refund dates, overall reporting dates including recorded expenses, latest inventory date, and currencies for this organization.",
        input_model=DataCoverageInput,
        allowed_roles=ALL_ANALYTICS_ROLES,
        execute=_run_data_coverage,
    ),
    ToolSpec(
        name="sales_summary",
        description="Summarize completed-order gross activity and net sales after discounts and refunds processed in the UTC date window. Units and order counts remain gross.",
        input_model=DateWindowInput,
        allowed_roles=ALL_ANALYTICS_ROLES,
        execute=_run_sales_summary,
    ),
    ToolSpec(
        name="sales_trend",
        description="Return daily net sales after discounts and refunds processed that day. Units and order counts remain gross completed-order activity.",
        input_model=DateWindowInput,
        allowed_roles=ALL_ANALYTICS_ROLES,
        execute=_run_sales_trend,
    ),
    ToolSpec(
        name="profit_summary",
        description="Summarize net sales after refunds, adjusted cost of goods sold after restock reversals, gross profit, and operating profit after source-recorded expenses. Currency totals stay separate.",
        input_model=DateWindowInput,
        allowed_roles=ALL_ANALYTICS_ROLES,
        execute=_run_profit_summary,
    ),
    ToolSpec(
        name="profit_trend",
        description="Return daily net sales after refunds, adjusted cost of goods sold, gross profit, and operating profit after recorded expenses, by currency.",
        input_model=DateWindowInput,
        allowed_roles=ALL_ANALYTICS_ROLES,
        execute=_run_profit_trend,
    ),
    ToolSpec(
        name="top_products",
        description="Rank products by net sales after refunds processed in the UTC date window, within each currency. Units and order counts remain gross.",
        input_model=TopProductsInput,
        allowed_roles=ALL_ANALYTICS_ROLES,
        execute=_run_top_products,
    ),
    ToolSpec(
        name="inventory_health",
        description="Summarize the latest stock snapshot and days of cover from recent completed sales.",
        input_model=InventoryHealthInput,
        allowed_roles=ALL_ANALYTICS_ROLES,
        execute=_run_inventory_health,
    ),
)


class ToolRegistry:
    def __init__(self, specs: tuple[ToolSpec, ...] = DEFAULT_TOOL_SPECS) -> None:
        self._specs = {spec.name: spec for spec in specs}
        if len(self._specs) != len(specs):
            raise ValueError("Tool names must be unique.")

    def definitions_for(self, role: str) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name=spec.name,
                description=spec.description,
                input_schema=spec.input_model.model_json_schema(),
                allowed_roles=list(spec.allowed_roles),
            )
            for spec in self._specs.values()
            if role in spec.allowed_roles
        ]

    def invoke(
        self,
        session: Session,
        principal: Principal,
        tool_name: str,
        arguments: dict[str, Any],
        agent_run_id: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        started = perf_counter()
        spec = self._specs.get(tool_name)
        if spec is None:
            audit_id = self._record(
                session,
                principal,
                tool_name,
                {},
                None,
                "denied",
                "unknown_tool",
                started,
                agent_run_id,
            )
            raise ToolNotFoundError(audit_id)

        try:
            validated = spec.input_model.model_validate(arguments)
        except ValidationError as error:
            audit_id = self._record(
                session,
                principal,
                spec.name,
                {},
                None,
                "denied",
                "invalid_arguments",
                started,
                agent_run_id,
            )
            raise ToolArgumentsError(audit_id) from error

        if principal.role not in spec.allowed_roles:
            audit_id = self._record(
                session,
                principal,
                spec.name,
                validated.model_dump(mode="json"),
                None,
                "denied",
                "insufficient_role",
                started,
                agent_run_id,
            )
            raise ToolAccessError(audit_id)

        try:
            result = spec.execute(session, principal.organization_id, validated)
            result_payload = result.model_dump(mode="json")
        except Exception as error:
            session.rollback()
            audit_id = self._record(
                session,
                principal,
                spec.name,
                validated.model_dump(mode="json"),
                None,
                "failed",
                "tool_execution_failed",
                started,
                agent_run_id,
            )
            raise ToolExecutionError(audit_id) from error

        result_summary = _safe_result_summary(result)
        audit_id = self._record(
            session,
            principal,
            spec.name,
            validated.model_dump(mode="json"),
            result_summary,
            "succeeded",
            None,
            started,
            agent_run_id,
        )
        return audit_id, result_payload

    def reject_malformed_arguments(
        self,
        session: Session,
        principal: Principal,
        tool_name: str,
        agent_run_id: str,
    ) -> str:
        return self._record(
            session,
            principal,
            tool_name,
            {},
            None,
            "denied",
            "invalid_arguments_json",
            perf_counter(),
            agent_run_id,
        )

    @staticmethod
    def _record(
        session: Session,
        principal: Principal,
        tool_name: str,
        input_arguments: dict[str, Any],
        result_summary: dict[str, Any] | None,
        outcome: str,
        error_code: str | None,
        started: float,
        agent_run_id: str | None = None,
    ) -> str:
        audit_id = str(uuid4())
        session.add(
            ToolExecutionAudit(
                id=audit_id,
                organization_id=principal.organization_id,
                agent_run_id=agent_run_id,
                user_subject=principal.user_id,
                tool_name=tool_name[:100],
                input_arguments=input_arguments,
                result_summary=result_summary,
                outcome=outcome,
                error_code=error_code,
                duration_ms=max(int((perf_counter() - started) * 1000), 0),
                created_at=datetime.now(UTC),
            )
        )
        session.commit()
        return audit_id


def _safe_result_summary(result: ToolResult) -> dict[str, Any]:
    if isinstance(result, AnalyticsCoverageResponse):
        return {
            "sales_start_date": result.sales_start_date.isoformat()
            if result.sales_start_date
            else None,
            "sales_end_date": result.sales_end_date.isoformat() if result.sales_end_date else None,
            "reporting_start_date": result.reporting_start_date.isoformat()
            if result.reporting_start_date
            else None,
            "reporting_end_date": result.reporting_end_date.isoformat()
            if result.reporting_end_date
            else None,
            "inventory_as_of": result.inventory_as_of.isoformat()
            if result.inventory_as_of
            else None,
            "currency_count": len(result.currencies),
        }
    if isinstance(result, SalesAnalyticsResponse):
        return {"currency_groups": len(result.metrics_by_currency)}
    if isinstance(result, ProfitAnalyticsResponse):
        return {"currency_groups": len(result.metrics_by_currency)}
    if isinstance(result, SalesTrendResponse):
        return {"point_count": len(result.points)}
    if isinstance(result, ProfitTrendResponse):
        return {"point_count": len(result.points)}
    if isinstance(result, TopProductsResponse):
        return {"product_count": len(result.items)}
    return {"product_count": len(result.items), "as_of": result.as_of.isoformat()}


registry = ToolRegistry()


def recent_audits(
    session: Session,
    organization_id: str,
    limit: int,
) -> list[ToolExecutionAudit]:
    statement = (
        select(ToolExecutionAudit)
        .where(ToolExecutionAudit.organization_id == organization_id)
        .order_by(ToolExecutionAudit.created_at.desc(), ToolExecutionAudit.id.desc())
        .limit(limit)
    )
    return list(session.scalars(statement))


def recent_agent_runs(
    session: Session,
    organization_id: str,
    limit: int,
) -> list[AgentRunAudit]:
    statement = (
        select(AgentRunAudit)
        .where(AgentRunAudit.organization_id == organization_id)
        .order_by(AgentRunAudit.created_at.desc(), AgentRunAudit.id.desc())
        .limit(limit)
    )
    return list(session.scalars(statement))

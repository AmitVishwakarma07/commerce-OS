from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from commerceos.agents.analyst import (
    AgentExecutionError,
    AgentNotConfiguredError,
    CommerceAnalyst,
)
from commerceos.auth import Principal, require_analyst, require_owner
from commerceos.db import get_session
from commerceos.tools.contracts import (
    AgentRunAuditList,
    AnalystAnswer,
    AnalystQuestion,
    ToolAuditList,
    ToolDefinition,
    ToolInvocationRequest,
    ToolInvocationResponse,
)
from commerceos.tools.registry import (
    ToolAccessError,
    ToolArgumentsError,
    ToolExecutionError,
    ToolNotFoundError,
    recent_agent_runs,
    recent_audits,
    registry,
)

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant tools"])


def get_commerce_analyst() -> CommerceAnalyst:
    return CommerceAnalyst()


@router.get("/tools", response_model=list[ToolDefinition])
def list_tools(principal: Principal = Depends(require_analyst)) -> list[ToolDefinition]:
    return registry.definitions_for(principal.role)


@router.post("/tools/{tool_name}/invoke", response_model=ToolInvocationResponse)
def invoke_tool(
    tool_name: str,
    request: ToolInvocationRequest,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> ToolInvocationResponse:
    try:
        audit_id, result = registry.invoke(
            session,
            principal,
            tool_name,
            request.arguments,
        )
    except ToolNotFoundError as error:
        raise HTTPException(status_code=404, detail="Unknown tool.") from error
    except ToolArgumentsError as error:
        raise HTTPException(status_code=422, detail="Invalid tool arguments.") from error
    except ToolAccessError as error:
        raise HTTPException(status_code=403, detail="Tool access denied.") from error
    except ToolExecutionError as error:
        raise HTTPException(status_code=500, detail="Tool execution failed.") from error

    return ToolInvocationResponse(audit_id=audit_id, tool_name=tool_name, result=result)


@router.post("/ask", response_model=AnalystAnswer)
def ask_analyst(
    request: AnalystQuestion,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
    analyst: CommerceAnalyst = Depends(get_commerce_analyst),
) -> AnalystAnswer:
    try:
        result = analyst.ask(session, principal, request.question)
    except AgentNotConfiguredError as error:
        raise HTTPException(
            status_code=503,
            detail="Commerce Analyst is not configured. Set the optional AI dependency and API key.",
        ) from error
    except AgentExecutionError as error:
        raise HTTPException(
            status_code=502,
            detail="Commerce Analyst could not complete the request.",
        ) from error

    return AnalystAnswer(
        answer=result.answer,
        agent_run_id=result.agent_run_id,
        tools_used=result.tools_used,
    )


@router.get("/tool-audits", response_model=ToolAuditList)
def list_tool_audits(
    limit: int = Query(default=50, ge=1, le=100),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_owner),
) -> ToolAuditList:
    records = recent_audits(session, principal.organization_id, limit)
    return ToolAuditList(items=records)


@router.get("/agent-runs", response_model=AgentRunAuditList)
def list_agent_runs(
    limit: int = Query(default=50, ge=1, le=100),
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_owner),
) -> AgentRunAuditList:
    records = recent_agent_runs(session, principal.organization_id, limit)
    return AgentRunAuditList(items=records)

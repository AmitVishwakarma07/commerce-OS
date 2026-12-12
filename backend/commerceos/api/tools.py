from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from commerceos.agents.analyst import (
    AgentExecutionError,
    AgentNotConfiguredError,
    CommerceAnalyst,
)
from commerceos.auth import Principal, require_analyst, require_owner
from commerceos.db import get_session
from commerceos.services.analyst_conversations import (
    append_exchange,
    conversation_detail,
    create_conversation,
    delete_conversation,
    list_conversations,
    model_context,
    owned_conversation,
)
from commerceos.tools.contracts import (
    AgentConversationDetail,
    AgentConversationList,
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
    created_new_conversation = request.conversation_id is None
    if created_new_conversation:
        conversation = create_conversation(session, principal, request.question)
    else:
        conversation = owned_conversation(session, principal, request.conversation_id or "")
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
    history = model_context(session, conversation.id)
    try:
        result = analyst.ask(session, principal, request.question, history)
    except AgentNotConfiguredError as error:
        if created_new_conversation:
            delete_conversation(session, conversation)
        raise HTTPException(
            status_code=503,
            detail="Commerce Analyst is not configured. Set the optional AI dependency and API key.",
        ) from error
    except AgentExecutionError as error:
        if created_new_conversation:
            delete_conversation(session, conversation)
        raise HTTPException(
            status_code=502,
            detail="Commerce Analyst could not complete the request.",
        ) from error

    append_exchange(
        session,
        conversation,
        request.question,
        result.answer,
        result.agent_run_id,
    )
    return AnalystAnswer(
        answer=result.answer,
        agent_run_id=result.agent_run_id,
        conversation_id=conversation.id,
        tools_used=result.tools_used,
    )


@router.get("/conversations", response_model=AgentConversationList)
def get_analyst_conversations(
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> AgentConversationList:
    return AgentConversationList(items=list_conversations(session, principal))


@router.get("/conversations/{conversation_id}", response_model=AgentConversationDetail)
def get_analyst_conversation(
    conversation_id: str,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> AgentConversationDetail:
    conversation = owned_conversation(session, principal, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation_detail(session, conversation)


@router.delete("/conversations/{conversation_id}", status_code=204)
def remove_analyst_conversation(
    conversation_id: str,
    session: Session = Depends(get_session),
    principal: Principal = Depends(require_analyst),
) -> None:
    conversation = owned_conversation(session, principal, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    delete_conversation(session, conversation)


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

"""Storage operations for user-owned analyst conversations."""

from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from commerceos.auth import Principal
from commerceos.models import AgentConversation, AgentConversationMessage, new_id
from commerceos.tools.contracts import (
    AgentConversationDetail,
    AgentConversationMessageRecord,
    AgentConversationSummary,
)

MAX_CONTEXT_MESSAGES = 12
MAX_STORED_MESSAGES = 100


def _summary(conversation: AgentConversation) -> AgentConversationSummary:
    return AgentConversationSummary(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )


def create_conversation(
    session: Session, principal: Principal, question: str
) -> AgentConversation:
    title = " ".join(question.split())
    if len(title) > 157:
        title = f"{title[:157].rstrip()}…"
    now = datetime.now(UTC)
    conversation = AgentConversation(
        id=new_id(),
        organization_id=principal.organization_id,
        user_subject=principal.user_id,
        title=title or "Commerce Analyst conversation",
        created_at=now,
        updated_at=now,
    )
    session.add(conversation)
    session.commit()
    return conversation


def owned_conversation(
    session: Session, principal: Principal, conversation_id: str
) -> AgentConversation | None:
    return session.scalar(
        select(AgentConversation).where(
            AgentConversation.id == conversation_id,
            AgentConversation.organization_id == principal.organization_id,
            AgentConversation.user_subject == principal.user_id,
        )
    )


def list_conversations(session: Session, principal: Principal) -> list[AgentConversationSummary]:
    records = session.scalars(
        select(AgentConversation)
        .where(
            AgentConversation.organization_id == principal.organization_id,
            AgentConversation.user_subject == principal.user_id,
        )
        .order_by(AgentConversation.updated_at.desc(), AgentConversation.id.desc())
        .limit(50)
    )
    return [_summary(record) for record in records]


def conversation_detail(
    session: Session, conversation: AgentConversation
) -> AgentConversationDetail:
    messages = session.scalars(
        select(AgentConversationMessage)
        .where(AgentConversationMessage.conversation_id == conversation.id)
        .order_by(AgentConversationMessage.position)
    )
    return AgentConversationDetail(
        **_summary(conversation).model_dump(),
        messages=[
            AgentConversationMessageRecord(
                id=message.id,
                position=message.position,
                role=message.role,
                content=message.content,
                agent_run_id=message.agent_run_id,
                created_at=message.created_at,
            )
            for message in messages
        ],
    )


def model_context(session: Session, conversation_id: str) -> list[dict[str, str]]:
    messages = list(
        session.scalars(
            select(AgentConversationMessage)
            .where(AgentConversationMessage.conversation_id == conversation_id)
            .order_by(AgentConversationMessage.position.desc())
            .limit(MAX_CONTEXT_MESSAGES)
        )
    )
    selected: list[dict[str, str]] = []
    remaining_chars = 12_000
    for message in messages:
        if len(message.content) > remaining_chars:
            break
        selected.append({"role": message.role, "content": message.content})
        remaining_chars -= len(message.content)
    return list(reversed(selected))


def append_exchange(
    session: Session,
    conversation: AgentConversation,
    question: str,
    answer: str,
    agent_run_id: str,
) -> None:
    locked_conversation = session.scalar(
        select(AgentConversation)
        .where(AgentConversation.id == conversation.id)
        .with_for_update()
    )
    if locked_conversation is None:
        raise ValueError("Conversation was removed before the answer could be saved.")
    conversation = locked_conversation
    latest_position = session.scalar(
        select(func.max(AgentConversationMessage.position)).where(
            AgentConversationMessage.conversation_id == conversation.id
        )
    )
    first_position = (latest_position if latest_position is not None else -1) + 1
    now = datetime.now(UTC)
    session.add_all(
        [
            AgentConversationMessage(
                id=new_id(),
                conversation_id=conversation.id,
                position=first_position,
                role="user",
                content=question,
                agent_run_id=agent_run_id,
                created_at=now,
            ),
            AgentConversationMessage(
                id=new_id(),
                conversation_id=conversation.id,
                position=first_position + 1,
                role="assistant",
                content=answer,
                agent_run_id=agent_run_id,
                created_at=now,
            ),
        ]
    )
    conversation.updated_at = now
    session.flush()
    retained_ids = list(
        session.scalars(
            select(AgentConversationMessage.id)
            .where(AgentConversationMessage.conversation_id == conversation.id)
            .order_by(AgentConversationMessage.position.desc())
            .limit(MAX_STORED_MESSAGES)
        )
    )
    session.execute(
        delete(AgentConversationMessage).where(
            AgentConversationMessage.conversation_id == conversation.id,
            AgentConversationMessage.id.not_in(retained_ids),
        )
    )
    session.commit()


def delete_conversation(session: Session, conversation: AgentConversation) -> None:
    session.execute(
        delete(AgentConversationMessage).where(
            AgentConversationMessage.conversation_id == conversation.id
        )
    )
    session.delete(conversation)
    session.commit()

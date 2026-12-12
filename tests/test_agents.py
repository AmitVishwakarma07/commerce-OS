import json
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.agents.analyst import CommerceAnalyst
from commerceos.api.tools import get_commerce_analyst
from commerceos.auth import Principal, get_current_principal
from commerceos.config import Settings
from commerceos.main import app
from commerceos.models import (
    AgentConversation,
    AgentConversationMessage,
    AgentRunAudit,
    Organization,
    ToolExecutionAudit,
)
from commerceos.services.analyst_conversations import model_context


class FakeResponses:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def create(self, **parameters):
        self.calls.append(parameters)
        next_output = self.outputs.pop(0)
        if isinstance(next_output, Exception):
            raise next_output
        return next_output


class FakeProvider:
    def __init__(self, outputs):
        self.responses = FakeResponses(outputs)


def function_call(arguments: str, call_id: str = "call-1", name: str = "sales_summary"):
    return SimpleNamespace(
        type="function_call",
        call_id=call_id,
        name=name,
        arguments=arguments,
    )


def model_response(*, calls=(), text=""):
    output = list(calls)
    if not calls:
        output.append(SimpleNamespace(type="message"))
    return SimpleNamespace(output=output, output_text=text)


def set_analyst(client, fake_provider):
    app.dependency_overrides[get_commerce_analyst] = lambda: CommerceAnalyst(
        settings=Settings(openai_model="test-model"),
        provider=fake_provider,
    )


def test_analyst_calls_allowlisted_tool_and_correlates_audit_records(
    client,
    seeded_session: Session,
):
    fake = FakeProvider(
        [
            model_response(
                calls=[
                    function_call(
                        json.dumps({"start_date": "2025-03-01", "end_date": "2025-03-31"})
                    )
                ]
            ),
            model_response(text="March sales were reported in INR."),
        ]
    )
    set_analyst(client, fake)

    response = client.post(
        "/api/v1/assistant/ask",
        json={"question": "Summarize sales for March 2025."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "March sales were reported in INR."
    assert len(body["conversation_id"]) == 36
    assert [tool["name"] for tool in body["tools_used"]] == [
        "data_coverage",
        "sales_summary",
    ]
    assert fake.responses.calls[0]["store"] is False
    assert fake.responses.calls[0]["tool_choice"] == "required"
    assert fake.responses.calls[1]["tool_choice"] == "auto"
    assert all(tool["type"] == "function" for tool in fake.responses.calls[0]["tools"])
    assert "data_coverage" not in {tool["name"] for tool in fake.responses.calls[0]["tools"]}
    assert fake.responses.calls[0]["input"][0]["role"] == "developer"
    assert '"sales_end_date":"2025-03-31"' in fake.responses.calls[0]["input"][0]["content"]

    tool_audit = seeded_session.scalar(
        select(ToolExecutionAudit).where(ToolExecutionAudit.id == body["tools_used"][1]["audit_id"])
    )
    run = seeded_session.scalar(
        select(AgentRunAudit).where(AgentRunAudit.id == body["agent_run_id"])
    )
    assert tool_audit is not None
    assert tool_audit.agent_run_id == body["agent_run_id"]
    assert run is not None
    assert run.outcome == "succeeded"
    assert run.tool_names == ["data_coverage", "sales_summary"]
    assert tool_audit.id in run.tool_audit_ids
    assert run.question_chars == len("Summarize sales for March 2025.")
    conversation = seeded_session.get(AgentConversation, body["conversation_id"])
    assert conversation is not None
    messages = list(
        seeded_session.scalars(
            select(AgentConversationMessage)
            .where(AgentConversationMessage.conversation_id == conversation.id)
            .order_by(AgentConversationMessage.position)
        )
    )
    assert [(message.role, message.content) for message in messages] == [
        ("user", "Summarize sales for March 2025."),
        ("assistant", "March sales were reported in INR."),
    ]
    assert all(message.agent_run_id == body["agent_run_id"] for message in messages)
    detail = client.get(f"/api/v1/assistant/conversations/{conversation.id}")
    assert detail.status_code == 200
    assert detail.json()["title"] == "Summarize sales for March 2025."
    assert len(detail.json()["messages"]) == 2

    runs_response = client.get("/api/v1/assistant/agent-runs")
    assert runs_response.status_code == 200
    assert runs_response.json()["items"][0]["id"] == body["agent_run_id"]


def test_follow_up_uses_only_the_selected_conversation_history(client):
    arguments = json.dumps({"start_date": "2025-03-01", "end_date": "2025-03-31"})
    fake = FakeProvider(
        [
            model_response(calls=[function_call(arguments, call_id="call-first")]),
            model_response(text="March sales were 10,000 INR."),
            model_response(calls=[function_call(arguments, call_id="call-follow-up")]),
            model_response(text="That was 2% higher than February."),
        ]
    )
    set_analyst(client, fake)

    first = client.post(
        "/api/v1/assistant/ask", json={"question": "Summarize March sales."}
    )
    assert first.status_code == 200
    conversation_id = first.json()["conversation_id"]
    follow_up = client.post(
        "/api/v1/assistant/ask",
        json={
            "question": "How does that compare with February?",
            "conversation_id": conversation_id,
        },
    )

    assert follow_up.status_code == 200
    assert follow_up.json()["conversation_id"] == conversation_id
    second_input = fake.responses.calls[2]["input"]
    assert [(item["role"], item.get("content")) for item in second_input[1:4]] == [
        ("user", "Summarize March sales."),
        ("assistant", "March sales were 10,000 INR."),
        ("user", "How does that compare with February?"),
    ]
    detail = client.get(f"/api/v1/assistant/conversations/{conversation_id}")
    assert [message["role"] for message in detail.json()["messages"]] == [
        "user", "assistant", "user", "assistant"
    ]


def test_conversations_are_private_to_the_creating_user_and_can_be_deleted(
    client, seeded_session: Session
):
    fake = FakeProvider(
        [
            model_response(
                calls=[
                    function_call(
                        json.dumps({"start_date": "2025-03-01", "end_date": "2025-03-31"})
                    )
                ]
            ),
            model_response(text="March sales were reported in INR."),
        ]
    )
    set_analyst(client, fake)
    created = client.post("/api/v1/assistant/ask", json={"question": "Summarize March."})
    assert created.status_code == 200
    conversation_id = created.json()["conversation_id"]

    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "another-user", organization.id, "owner"
    )
    assert client.get(f"/api/v1/assistant/conversations/{conversation_id}").status_code == 404
    assert client.get("/api/v1/assistant/conversations").json()["items"] == []

    other_organization = Organization(
        id="conversation-other-org",
        slug="conversation-other-org",
        name="Other Conversation Tenant",
        created_at=datetime.now(UTC),
    )
    other_conversation = AgentConversation(
        id="conversation-other-id",
        organization_id=other_organization.id,
        user_subject="test-owner",
        title="Other tenant conversation",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    seeded_session.add_all([other_organization, other_conversation])
    seeded_session.flush()
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-owner", organization.id, "owner"
    )
    assert client.get(f"/api/v1/assistant/conversations/{other_conversation.id}").status_code == 404

    deleted = client.delete(f"/api/v1/assistant/conversations/{conversation_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/assistant/conversations/{conversation_id}").status_code == 404
    assert seeded_session.scalar(
        select(AgentConversationMessage.id).where(
            AgentConversationMessage.conversation_id == conversation_id
        )
    ) is None


def test_conversation_context_keeps_the_recent_tail_within_message_and_character_budgets(
    seeded_session: Session,
):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    now = datetime.now(UTC)
    conversation = AgentConversation(
        id="context-budget-conversation",
        organization_id=organization.id,
        user_subject="test-owner",
        title="Context budget test",
        created_at=now,
        updated_at=now,
    )
    seeded_session.add(conversation)
    seeded_session.add_all(
        [
            AgentConversationMessage(
                id=f"context-budget-message-{index}",
                conversation_id=conversation.id,
                position=index,
                role="user" if index % 2 == 0 else "assistant",
                content=f"message-{index}:" + ("x" * 1080),
                agent_run_id=None,
                created_at=now,
            )
            for index in range(14)
        ]
    )
    seeded_session.flush()

    context = model_context(seeded_session, conversation.id)

    assert len(context) <= 12
    assert sum(len(message["content"]) for message in context) <= 12_000
    assert context[-1]["content"].startswith("message-13:")
    assert context[0]["content"].startswith("message-3:")


def test_unconfigured_analyst_fails_clearly_and_records_run(client, seeded_session: Session):
    app.dependency_overrides[get_commerce_analyst] = lambda: CommerceAnalyst(
        settings=Settings(openai_api_key=None)
    )

    response = client.post("/api/v1/assistant/ask", json={"question": "Summarize March sales."})

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]
    run = seeded_session.scalar(
        select(AgentRunAudit).where(AgentRunAudit.error_code == "provider_not_configured")
    )
    assert run is not None
    assert run.outcome == "failed"
    assert not hasattr(run, "question")
    assert client.get("/api/v1/assistant/conversations").json()["items"] == []


def test_provider_failure_is_audited_without_exposing_provider_error(
    client, seeded_session: Session
):
    fake = FakeProvider([RuntimeError("private provider detail")])
    set_analyst(client, fake)

    response = client.post("/api/v1/assistant/ask", json={"question": "Summarize March sales."})

    assert response.status_code == 502
    assert "private provider detail" not in response.text
    run = seeded_session.scalar(
        select(AgentRunAudit).where(AgentRunAudit.error_code == "provider_request_failed")
    )
    assert run is not None
    assert run.outcome == "failed"


def test_invalid_model_arguments_are_audited_and_agent_recovers(
    client,
    seeded_session: Session,
):
    fake = FakeProvider(
        [
            model_response(calls=[function_call("not valid json")]),
            model_response(
                calls=[
                    function_call(
                        json.dumps({"start_date": "2025-03-01", "end_date": "2025-03-31"}),
                        call_id="call-2",
                    )
                ]
            ),
            model_response(text="I could not validate the requested analytics call."),
        ]
    )
    set_analyst(client, fake)

    response = client.post("/api/v1/assistant/ask", json={"question": "Summarize sales."})

    assert response.status_code == 200
    audits = list(
        seeded_session.scalars(
            select(ToolExecutionAudit).where(
                ToolExecutionAudit.agent_run_id == response.json()["agent_run_id"]
            )
        )
    )
    rejected = next(audit for audit in audits if audit.error_code == "invalid_arguments_json")
    succeeded = next(
        audit
        for audit in audits
        if audit.outcome == "succeeded" and audit.tool_name == "sales_summary"
    )
    assert rejected.input_arguments == {}
    assert succeeded.tool_name == "sales_summary"


def test_agent_enforces_tool_call_budget(client, seeded_session: Session):
    call_arguments = json.dumps({"start_date": "2025-03-01", "end_date": "2025-03-31"})
    fake = FakeProvider(
        [
            model_response(calls=[function_call(call_arguments, call_id=f"call-{index}")])
            for index in range(1, 6)
        ]
    )
    set_analyst(client, fake)

    response = client.post("/api/v1/assistant/ask", json={"question": "Analyze sales."})

    assert response.status_code == 502
    run = seeded_session.scalar(
        select(AgentRunAudit).where(AgentRunAudit.error_code == "tool_call_limit")
    )
    assert run is not None
    assert run.outcome == "failed"
    tool_audits = list(
        seeded_session.scalars(
            select(ToolExecutionAudit).where(ToolExecutionAudit.agent_run_id == run.id)
        )
    )
    assert len(tool_audits) == 4
    assert sum(audit.tool_name == "sales_summary" for audit in tool_audits) == 3


def test_agent_will_not_return_ungrounded_model_text(client, seeded_session: Session):
    fake = FakeProvider([model_response(text="This unsupported answer has made-up sales figures.")])
    set_analyst(client, fake)

    response = client.post("/api/v1/assistant/ask", json={"question": "What were my sales?"})

    assert response.status_code == 502
    run = seeded_session.scalar(
        select(AgentRunAudit).where(AgentRunAudit.error_code == "no_successful_tool_call")
    )
    assert run is not None
    assert run.outcome == "failed"


def test_agent_run_input_is_bounded(client):
    response = client.post("/api/v1/assistant/ask", json={"question": "x" * 2001})

    assert response.status_code == 422


def test_agent_run_audit_is_tenant_scoped(client, seeded_session: Session):
    demo_organization = seeded_session.scalar(
        select(Organization).where(Organization.slug == "demo")
    )
    assert demo_organization is not None
    other_organization = Organization(
        id="agent-audit-other-org",
        slug="agent-audit-other",
        name="Other Agent Tenant",
        created_at=datetime.now(UTC),
    )
    seeded_session.add(other_organization)
    seeded_session.flush()
    demo_run = AgentRunAudit(
        organization_id=demo_organization.id,
        user_subject="demo-user",
        agent_name="commerce_analyst",
        model="test-model",
        question_chars=12,
        outcome="succeeded",
        tool_names=[],
        tool_audit_ids=[],
        error_code=None,
        duration_ms=1,
        created_at=datetime.now(UTC),
    )
    other_run = AgentRunAudit(
        organization_id=other_organization.id,
        user_subject="other-user",
        agent_name="commerce_analyst",
        model="test-model",
        question_chars=12,
        outcome="succeeded",
        tool_names=[],
        tool_audit_ids=[],
        error_code=None,
        duration_ms=1,
        created_at=datetime.now(UTC),
    )
    seeded_session.add_all([demo_run, other_run])
    seeded_session.commit()

    response = client.get("/api/v1/assistant/agent-runs")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [demo_run.id]

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.auth import Principal, get_current_principal
from commerceos.main import app
from commerceos.models import Organization, ToolExecutionAudit
from commerceos.tools.registry import ToolAccessError, registry


def test_tool_catalog_exposes_only_read_only_typed_tools(client):
    response = client.get("/api/v1/assistant/tools")

    assert response.status_code == 200
    definitions = response.json()
    assert {item["name"] for item in definitions} == {
        "data_coverage",
        "sales_summary",
        "sales_trend",
        "profit_summary",
        "profit_trend",
        "top_products",
        "inventory_health",
    }
    assert all(item["read_only"] is True for item in definitions)
    assert all("properties" in item["input_schema"] for item in definitions)
    assert all(item["allowed_roles"] == ["owner", "analyst"] for item in definitions)


def test_data_coverage_tool_returns_available_period_and_audit(client):
    response = client.post(
        "/api/v1/assistant/tools/data_coverage/invoke",
        json={"arguments": {}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["result"]["sales_start_date"] is not None
    assert body["result"]["sales_end_date"] == "2025-03-31"
    assert body["result"]["inventory_as_of"] is not None
    assert body["result"]["currencies"] == sorted(set(body["result"]["currencies"]))
    assert body["result"]["currencies"]

    audit = client.get("/api/v1/assistant/tool-audits").json()["items"][0]
    assert audit["id"] == body["audit_id"]
    assert audit["tool_name"] == "data_coverage"
    assert audit["outcome"] == "succeeded"


def test_profit_summary_tool_uses_deterministic_analytics(client):
    response = client.post(
        "/api/v1/assistant/tools/profit_summary/invoke",
        json={
            "arguments": {
                "start_date": "2025-03-01",
                "end_date": "2025-03-31",
            }
        },
    )

    assert response.status_code == 200
    metric = response.json()["result"]["metrics_by_currency"][0]
    assert metric["gross_profit"] == str(
        Decimal(metric["net_sales"]) - Decimal(metric["cost_of_goods_sold"])
    )
    assert metric["gross_margin_pct"] is not None


def test_invocation_returns_business_result_and_persists_safe_audit(client):
    response = client.post(
        "/api/v1/assistant/tools/sales_summary/invoke",
        json={"arguments": {"start_date": "2025-03-01", "end_date": "2025-03-31"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["tool_name"] == "sales_summary"
    assert body["result"]["metrics_by_currency"][0]["currency"] == "INR"

    audits = client.get("/api/v1/assistant/tool-audits")
    assert audits.status_code == 200
    audit = audits.json()["items"][0]
    assert audit["id"] == body["audit_id"]
    assert audit["outcome"] == "succeeded"
    assert audit["input_arguments"] == {
        "start_date": "2025-03-01",
        "end_date": "2025-03-31",
    }
    assert audit["result_summary"] == {"currency_groups": 1}


def test_invalid_tool_arguments_are_rejected_and_not_logged_verbatim(client):
    response = client.post(
        "/api/v1/assistant/tools/sales_summary/invoke",
        json={
            "arguments": {
                "start_date": "2025-03-01",
                "end_date": "2025-03-31",
                "sql": "DROP TABLE orders",
            }
        },
    )

    assert response.status_code == 422
    audit = client.get("/api/v1/assistant/tool-audits").json()["items"][0]
    assert audit["outcome"] == "denied"
    assert audit["error_code"] == "invalid_arguments"
    assert audit["input_arguments"] == {}
    assert "DROP TABLE" not in str(audit)


def test_unknown_sql_tool_is_denied_and_audited(client):
    response = client.post(
        "/api/v1/assistant/tools/execute_sql/invoke",
        json={"arguments": {"query": "SELECT * FROM orders"}},
    )

    assert response.status_code == 404
    audit = client.get("/api/v1/assistant/tool-audits").json()["items"][0]
    assert audit["tool_name"] == "execute_sql"
    assert audit["outcome"] == "denied"
    assert audit["error_code"] == "unknown_tool"
    assert audit["input_arguments"] == {}


def test_registry_enforces_role_even_without_http_dependency(
    seeded_session: Session,
):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    principal = Principal("viewer", organization.id, "viewer")

    with pytest.raises(ToolAccessError):
        registry.invoke(
            seeded_session,
            principal,
            "sales_summary",
            {"start_date": "2025-03-01", "end_date": "2025-03-31"},
        )

    audit = seeded_session.scalar(
        select(ToolExecutionAudit).where(ToolExecutionAudit.user_subject == "viewer")
    )
    assert audit is not None
    assert audit.outcome == "denied"
    assert audit.error_code == "insufficient_role"


def test_audit_list_is_scoped_to_the_active_organization(client, seeded_session: Session):
    demo_organization = seeded_session.scalar(
        select(Organization).where(Organization.slug == "demo")
    )
    assert demo_organization is not None
    other_organization = Organization(
        id="tool-audit-other-org",
        slug="tool-audit-other",
        name="Other Audit Tenant",
        created_at=datetime.now(UTC),
    )
    seeded_session.add(other_organization)
    seeded_session.flush()
    demo_audit = ToolExecutionAudit(
        organization_id=demo_organization.id,
        user_subject="demo-user",
        tool_name="sales_summary",
        input_arguments={},
        result_summary={},
        outcome="succeeded",
        error_code=None,
        duration_ms=1,
        created_at=datetime.now(UTC),
    )
    seeded_session.add(demo_audit)
    seeded_session.add(
        ToolExecutionAudit(
            organization_id=other_organization.id,
            user_subject="other-user",
            tool_name="sales_summary",
            input_arguments={},
            result_summary={},
            outcome="succeeded",
            error_code=None,
            duration_ms=1,
            created_at=datetime.now(UTC),
        )
    )
    seeded_session.commit()

    response = client.get("/api/v1/assistant/tool-audits")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == [demo_audit.id]


def test_analyst_cannot_list_owner_audit_records(client, seeded_session: Session):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    app.dependency_overrides[get_current_principal] = lambda: Principal(
        "test-analyst", organization.id, "analyst"
    )

    response = client.get("/api/v1/assistant/tool-audits")
    agent_runs_response = client.get("/api/v1/assistant/agent-runs")

    assert response.status_code == 403
    assert agent_runs_response.status_code == 403

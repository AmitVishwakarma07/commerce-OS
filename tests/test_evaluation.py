import json
from datetime import date
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.agents.analyst import CommerceAnalyst
from commerceos.auth import Principal
from commerceos.config import Settings
from commerceos.evaluation.cases import EvaluationCase, cases_for_period
from commerceos.evaluation.runner import evaluate_cases
from commerceos.models import Organization


def test_default_evaluation_cases_follow_the_available_data_window():
    cases = cases_for_period(date(2026, 10, 1), date(2026, 11, 29))

    assert cases[0].expected_arguments == {
        "start_date": "2026-10-31",
        "end_date": "2026-11-29",
    }
    assert "2026-10-31" in cases[1].question
    assert cases[1].expected_arguments["limit"] == 3
    assert cases[3].expected_arguments == {"lookback_days": 30}


class FakeResponses:
    def __init__(self, tool_name: str, arguments: dict[str, object]):
        self.outputs = [
            SimpleNamespace(
                output=[
                    SimpleNamespace(
                        type="function_call",
                        call_id="eval-call-1",
                        name=tool_name,
                        arguments=json.dumps(arguments),
                    )
                ],
                output_text="",
            ),
            SimpleNamespace(output=[SimpleNamespace(type="message")], output_text="Test answer."),
        ]

    def create(self, **_parameters):
        return self.outputs.pop(0)


class FakeProvider:
    def __init__(self, tool_name: str, arguments: dict[str, object]):
        self.responses = FakeResponses(tool_name, arguments)


def test_evaluation_scores_tool_and_argument_selection_without_saving_answers(
    seeded_session: Session,
):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    principal = Principal("eval-owner", organization.id, "owner")
    case = EvaluationCase(
        case_id="march_summary",
        question="Summarize sales for March 2025.",
        expected_tool="sales_summary",
        expected_arguments={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )

    report = evaluate_cases(
        seeded_session,
        principal,
        [case],
        analyst_factory=lambda: CommerceAnalyst(
            settings=Settings(openai_model="test-model"),
            provider=FakeProvider(
                "sales_summary",
                {"start_date": "2025-03-01", "end_date": "2025-03-31"},
            ),
        ),
    )

    assert report["model"] == "test-model"
    assert report["summary"]["pass_count"] == 1
    assert report["summary"]["tool_selection_accuracy"] == 1
    assert report["summary"]["argument_accuracy"] == 1
    result = report["cases"][0]
    assert result["pass"] is True
    assert result["observed_tools"] == ["data_coverage", "sales_summary"]
    assert "question" not in result
    assert "answer" not in result


def test_evaluation_fails_when_expected_tool_is_not_used(seeded_session: Session):
    organization = seeded_session.scalar(select(Organization).where(Organization.slug == "demo"))
    assert organization is not None
    principal = Principal("eval-owner", organization.id, "owner")
    case = EvaluationCase(
        case_id="march_summary",
        question="Summarize sales for March 2025.",
        expected_tool="sales_summary",
        expected_arguments={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    )

    report = evaluate_cases(
        seeded_session,
        principal,
        [case],
        analyst_factory=lambda: CommerceAnalyst(
            settings=Settings(openai_model="test-model"),
            provider=FakeProvider(
                "profit_summary",
                {"start_date": "2025-03-01", "end_date": "2025-03-31"},
            ),
        ),
    )

    assert report["summary"]["pass_count"] == 0
    assert report["summary"]["tool_selection_accuracy"] == 0
    assert report["cases"][0]["observed_tools"] == ["data_coverage", "profit_summary"]

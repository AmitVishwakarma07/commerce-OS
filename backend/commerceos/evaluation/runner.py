import argparse
import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from commerceos.agents.analyst import AgentError, CommerceAnalyst
from commerceos.auth import Principal, resolve_current_principal
from commerceos.config import get_settings
from commerceos.db import SessionLocal
from commerceos.evaluation.cases import EvaluationCase, cases_for_period
from commerceos.models import AgentRunAudit, ToolExecutionAudit
from commerceos.services.analytics import analytics_coverage


def _arguments_match(actual: dict[str, Any], expected: dict[str, object]) -> bool:
    return all(actual.get(key) == value for key, value in expected.items())


def evaluate_case(
    session: Session,
    principal: Principal,
    case: EvaluationCase,
    analyst: CommerceAnalyst,
) -> dict[str, Any]:
    error_code: str | None = None
    try:
        result = analyst.ask(session, principal, case.question)
        run_id = result.agent_run_id
    except AgentError as error:
        error_code = error.error_code
        run_id = error.agent_run_id

    run = session.get(AgentRunAudit, run_id) if run_id else None
    audit_ids = run.tool_audit_ids if run else []
    audit_records = (
        list(
            session.scalars(
                select(ToolExecutionAudit).where(
                    ToolExecutionAudit.id.in_(audit_ids),
                    ToolExecutionAudit.organization_id == principal.organization_id,
                )
            )
        )
        if audit_ids
        else []
    )
    matching_calls = [
        record
        for record in audit_records
        if record.tool_name == case.expected_tool and record.outcome == "succeeded"
    ]
    observed = matching_calls[0].input_arguments if matching_calls else None
    observed_model_tools = [
        tool_name for tool_name in (run.tool_names if run else []) if tool_name != "data_coverage"
    ]
    selected_correctly = observed_model_tools == [case.expected_tool] and bool(matching_calls)
    arguments_correct = selected_correctly and any(
        _arguments_match(record.input_arguments, case.expected_arguments)
        for record in matching_calls
    )

    return {
        "case_id": case.case_id,
        "agent_run_id": run_id,
        "expected_tool": case.expected_tool,
        "observed_tools": run.tool_names if run else [],
        "observed_model_tools": observed_model_tools,
        "expected_arguments": case.expected_arguments,
        "observed_arguments": observed,
        "tool_selection_pass": selected_correctly,
        "argument_pass": arguments_correct,
        "pass": selected_correctly and arguments_correct,
        "duration_ms": run.duration_ms if run else None,
        "error_code": error_code or (run.error_code if run else None),
    }


def evaluate_cases(
    session: Session,
    principal: Principal,
    cases: Sequence[EvaluationCase],
    analyst_factory: Callable[[], CommerceAnalyst],
) -> dict[str, Any]:
    if not cases:
        raise ValueError("At least one evaluation case is required.")

    results = []
    model = "unknown"
    for case in cases:
        analyst = analyst_factory()
        model = analyst.settings.openai_model
        results.append(evaluate_case(session, principal, case, analyst))
    total = len(results)
    passed = sum(result["pass"] for result in results)
    selection_passed = sum(result["tool_selection_pass"] for result in results)
    arguments_passed = sum(result["argument_pass"] for result in results)
    durations = [result["duration_ms"] for result in results if result["duration_ms"] is not None]
    return {
        "evaluated_at": datetime.now(UTC).isoformat(),
        "model": model,
        "summary": {
            "case_count": total,
            "pass_count": passed,
            "tool_selection_accuracy": round(selection_passed / total, 3),
            "argument_accuracy": round(arguments_passed / total, 3),
            "average_duration_ms": round(sum(durations) / len(durations)) if durations else None,
        },
        "cases": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate CommerceOS Commerce Analyst tool use.")
    args = parser.parse_args()
    del args

    settings = get_settings()
    api_key = settings.openai_api_key.get_secret_value().strip() if settings.openai_api_key else ""
    if not api_key:
        parser.error("Set COMMERCEOS_OPENAI_API_KEY in .env before running live evaluations.")
    if settings.environment != "development":
        parser.error("This evaluation runner requires the local development identity.")

    with SessionLocal() as session:
        principal = resolve_current_principal(session, settings)
        coverage = analytics_coverage(session, principal.organization_id)
        if not coverage.sales_start_date or not coverage.sales_end_date:
            parser.error("Seed the demo workspace with sales data before running evaluations.")
        cases = cases_for_period(coverage.sales_start_date, coverage.sales_end_date)
        report = evaluate_cases(
            session,
            principal,
            cases,
            analyst_factory=lambda: CommerceAnalyst(settings=settings),
        )

    print(json.dumps(report, indent=2))
    return 0 if report["summary"]["pass_count"] == report["summary"]["case_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

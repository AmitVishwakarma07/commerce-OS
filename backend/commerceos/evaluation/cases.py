from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class EvaluationCase:
    case_id: str
    question: str
    expected_tool: str
    expected_arguments: dict[str, object]


COMMERCE_ANALYST_CASES = (
    EvaluationCase(
        case_id="march_sales_summary",
        question="Summarize sales from 2025-03-01 through 2025-03-31.",
        expected_tool="sales_summary",
        expected_arguments={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    ),
    EvaluationCase(
        case_id="march_top_three_products",
        question="Which 3 products had the highest sales from 2025-03-01 to 2025-03-31?",
        expected_tool="top_products",
        expected_arguments={
            "start_date": "2025-03-01",
            "end_date": "2025-03-31",
            "limit": 3,
        },
    ),
    EvaluationCase(
        case_id="march_gross_profit",
        question="What were gross profit and gross margin from 2025-03-01 to 2025-03-31?",
        expected_tool="profit_summary",
        expected_arguments={"start_date": "2025-03-01", "end_date": "2025-03-31"},
    ),
    EvaluationCase(
        case_id="current_inventory_health",
        question="Which products need inventory attention using the latest snapshot?",
        expected_tool="inventory_health",
        expected_arguments={"lookback_days": 30},
    ),
)


def cases_for_period(start_date: date, end_date: date) -> tuple[EvaluationCase, ...]:
    """Build explicit-date evaluation questions from the current seeded data window."""
    period_start = max(start_date, end_date - timedelta(days=29))
    start = period_start.isoformat()
    end = end_date.isoformat()
    return (
        EvaluationCase(
            case_id="recent_sales_summary",
            question=f"Summarize sales from {start} through {end}.",
            expected_tool="sales_summary",
            expected_arguments={"start_date": start, "end_date": end},
        ),
        EvaluationCase(
            case_id="recent_top_three_products",
            question=f"Which 3 products had the highest sales from {start} to {end}?",
            expected_tool="top_products",
            expected_arguments={"start_date": start, "end_date": end, "limit": 3},
        ),
        EvaluationCase(
            case_id="recent_gross_profit",
            question=f"What were gross profit and gross margin from {start} to {end}?",
            expected_tool="profit_summary",
            expected_arguments={"start_date": start, "end_date": end},
        ),
        EvaluationCase(
            case_id="current_inventory_health",
            question="Which products need inventory attention using the latest snapshot?",
            expected_tool="inventory_health",
            expected_arguments={"lookback_days": 30},
        ),
    )

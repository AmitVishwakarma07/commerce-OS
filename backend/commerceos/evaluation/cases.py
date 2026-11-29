from dataclasses import dataclass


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

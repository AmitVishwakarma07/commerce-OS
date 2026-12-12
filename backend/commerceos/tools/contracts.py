from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DateWindowInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date

    @model_validator(mode="after")
    def validate_window(self) -> "DateWindowInput":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        if (self.end_date - self.start_date).days > 366:
            raise ValueError("date window cannot exceed 367 inclusive days")
        return self


class TopProductsInput(DateWindowInput):
    limit: int = Field(default=5, ge=1, le=20)


class InventoryHealthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of: date | None = None
    lookback_days: int = Field(default=30, ge=1, le=180)
    low_stock_days: float = Field(default=7.0, gt=0, le=90)


class DataCoverageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolDefinition(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]
    allowed_roles: list[str]
    read_only: Literal[True] = True


class ToolInvocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, Any]


class ToolInvocationResponse(BaseModel):
    audit_id: str
    tool_name: str
    result: dict[str, Any]


class ToolAuditRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_run_id: str | None
    tool_name: str
    input_arguments: dict[str, Any]
    result_summary: dict[str, Any] | None
    outcome: Literal["succeeded", "failed", "denied"]
    error_code: str | None
    duration_ms: int
    created_at: datetime


class ToolAuditList(BaseModel):
    items: list[ToolAuditRecord]


class AnalystQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, min_length=36, max_length=36)

    @model_validator(mode="after")
    def validate_question(self) -> "AnalystQuestion":
        if not self.question.strip():
            raise ValueError("question cannot be blank")
        return self


class AnalystToolUse(BaseModel):
    name: str
    audit_id: str


class AnalystAnswer(BaseModel):
    answer: str
    agent_run_id: str
    conversation_id: str
    tools_used: list[AnalystToolUse]


class AgentConversationSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class AgentConversationMessageRecord(BaseModel):
    id: str
    position: int
    role: Literal["user", "assistant"]
    content: str
    agent_run_id: str | None
    created_at: datetime


class AgentConversationDetail(AgentConversationSummary):
    messages: list[AgentConversationMessageRecord]


class AgentConversationList(BaseModel):
    items: list[AgentConversationSummary]


class AgentRunAuditRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_name: str
    model: str
    question_chars: int
    outcome: Literal["running", "succeeded", "failed"]
    tool_names: list[str]
    tool_audit_ids: list[str]
    error_code: str | None
    duration_ms: int
    created_at: datetime


class AgentRunAuditList(BaseModel):
    items: list[AgentRunAuditRecord]

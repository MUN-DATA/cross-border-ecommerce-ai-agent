from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol, TypeAlias
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.tools.base import ToolDefinition
from app.business_time import current_business_date


NonEmptyText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]
ToolName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]


class AgentRunStatus(StrEnum):
    """Lifecycle states for one future agent-loop execution."""

    RECEIVED = "received"
    PLANNING = "planning"
    TOOL_REQUESTED = "tool_requested"
    TOOL_RUNNING = "tool_running"
    OBSERVATION_READY = "observation_ready"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentPersistenceStatus(StrEnum):
    """Durable-storage outcome kept separate from Agent execution status."""

    NOT_CONFIGURED = "not_configured"
    PERSISTED = "persisted"
    FAILED = "failed"


class PolicyRetrievalMode(StrEnum):
    """Select the policy Tool surface for one Agent Run."""

    STANDARD = "standard"
    AGENTIC = "agentic"


class AgentRequest(BaseModel):
    """Validated user input that starts one agent run."""

    model_config = ConfigDict(extra="forbid")

    # Annotated附带了StringConstraints约束
    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=2,
            max_length=2000,
        ),
    ]
    as_of_date: date = Field(default_factory=current_business_date)
    policy_retrieval_mode: PolicyRetrievalMode = (
        PolicyRetrievalMode.STANDARD
    )
    enable_safe_text_to_sql: bool = False

    @model_validator(mode="after")
    def reject_future_analysis_date(self) -> "AgentRequest":
        if self.as_of_date > current_business_date():
            raise ValueError("as_of_date must not be in the future")
        return self


class AgentToolCall(BaseModel):
    """Structured decision requesting one registered tool invocation."""

    model_config = ConfigDict(extra="forbid")

    decision_type: Literal["tool_call"] = "tool_call"
    tool_name: ToolName
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentFinalAnswer(BaseModel):
    """Structured decision that completes an agent run."""

    model_config = ConfigDict(extra="forbid")

    decision_type: Literal["final_answer"] = "final_answer"
    answer: NonEmptyText


AgentDecision: TypeAlias = AgentToolCall | AgentFinalAnswer

# 过程性结果，之后进行下一轮agent决策。
class AgentObservation(BaseModel):
    """One normalized tool result available to the next planning step."""

    model_config = ConfigDict(extra="forbid")

    #记录第几次工具执行
    step_number: int = Field(ge=1)
    tool_name: ToolName
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any]


class AgentTraceAttempt(BaseModel):
    """One execution attempt inside a tool-call step."""

    model_config = ConfigDict(extra="forbid")

    attempt_number: int = Field(ge=1)
    duration_ms: float = Field(ge=0)
    status: Literal["completed", "failed"]
    error_code: str | None = None


class AgentTraceStep(BaseModel):
    """Structured timing and outcome data for one Agent decision step."""

    model_config = ConfigDict(extra="forbid")

    step_number: int = Field(ge=1)
    decision_type: Literal["tool_call", "final_answer"] | None = None
    tool_name: ToolName | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    decision_duration_ms: float = Field(ge=0)
    tool_duration_ms: float | None = Field(default=None, ge=0)
    attempts: list[AgentTraceAttempt] = Field(default_factory=list)
    status: Literal["completed", "failed"]
    error_code: str | None = None


class AgentRunState(BaseModel):
    """In-memory snapshot of one agent run's current progress."""

    model_config = ConfigDict(extra="forbid")

    # 每创建一个 State，就调用一次 uuid4()
    run_id: UUID = Field(default_factory=uuid4)
    started_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    finished_at: datetime | None = None
    duration_ms: float | None = Field(default=None, ge=0)
    request: AgentRequest
    status: AgentRunStatus = AgentRunStatus.RECEIVED
    step_count: int = Field(default=0, ge=0)
    observations: list[AgentObservation] = Field(default_factory=list)
    trace_steps: list[AgentTraceStep] = Field(default_factory=list)
    final_answer: str | None = None
    error_code: str | None = None
    message: str | None = None
    persistence_status: AgentPersistenceStatus = (
        AgentPersistenceStatus.NOT_CONFIGURED
    )
    persistence_error: str | None = None


class AgentDecisionProvider(Protocol):
    """Choose the next tool call or final answer from current run context."""

    def decide(
        self,
        state: AgentRunState,
        tools: list[ToolDefinition],
    ) -> AgentDecision:
        """Return exactly one validated next-step decision."""

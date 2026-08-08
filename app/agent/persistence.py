from typing import Protocol

from app.agent.contracts import AgentRunState


class AgentRunPersistenceError(RuntimeError):
    """Raised when one terminal Agent Run cannot be saved durably."""


class AgentRunStore(Protocol):
    """Persistence boundary required by AgentRuntime."""

    def save(self, state: AgentRunState) -> None:
        """Persist one terminal Agent Run or raise a normalized error."""

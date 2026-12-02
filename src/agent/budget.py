"""Per-investigation limits shared by tool gathering and final judgment."""
from dataclasses import dataclass, field
import time


@dataclass(frozen=True)
class InvestigationBudget:
    max_steps: int
    max_seconds: float
    max_tokens: int
    started: float = field(default_factory=time.monotonic)

    @property
    def reserved_tokens(self):
        return min(30_000, self.max_tokens // 3)

    @property
    def tool_tokens(self):
        return self.max_tokens - self.reserved_tokens

    @property
    def tool_steps(self):
        return self.max_steps - (2 if self.max_steps >= 6 else 0)

    def elapsed(self):
        return time.monotonic() - self.started

    def time_expired(self):
        return self.elapsed() >= self.max_seconds

    def should_wrap_up(self, tokens_used, actions_done):
        # Leave about 1.5 observed model turns for wrap-up, capped for small budgets.
        headroom = min(max(1200, int(tokens_used / max(1, actions_done) * 1.5)), self.tool_tokens // 2)
        return (tokens_used >= self.tool_tokens - headroom
                or actions_done >= max(1, self.tool_steps - 2))

    def evidence_exhausted(self, tokens_used, actions_done, wrap_up):
        limit = self.tool_tokens + (self.reserved_tokens // 2 if wrap_up else 0)
        return tokens_used >= limit or (not wrap_up and actions_done >= self.tool_steps)

    def completion_stop(self, tokens_used, actions_done, cancelled):
        if cancelled and cancelled():
            return "user_cancelled"
        if self.time_expired():
            return "time_budget"
        if tokens_used >= self.max_tokens:
            return "token_budget"
        if actions_done >= self.max_steps:
            return "max_steps"
        return ""

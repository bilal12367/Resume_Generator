import json
import logging
from typing import Annotated, Any, Literal, NotRequired, Optional

from langchain.agents.middleware.types import (
    AgentMiddleware,
    AgentState,
    ContextT,
    PrivateStateAttr,
    ResponseT,
    hook_config,
)
from langchain_core.messages import AIMessage
from langgraph.channels.untracked_value import UntrackedValue
from langgraph.runtime import Runtime
from typing_extensions import override

from middleware.monitoring_middleware import _extract_token_usage

logger = logging.getLogger("agent.token_limit")


class TokenLimitState(AgentState[ResponseT]):
    """State schema tracking cumulative token usage across runs and threads."""

    thread_token_count: NotRequired[Annotated[int, PrivateStateAttr]]
    run_token_count: NotRequired[Annotated[int, UntrackedValue, PrivateStateAttr]]


class TokenLimitExceededError(Exception):
    """Raised when `exit_behavior='error'` and a token budget is exceeded."""

    def __init__(
        self,
        *,
        run_tokens: int,
        thread_tokens: int,
        run_limit: Optional[int],
        thread_limit: Optional[int],
    ) -> None:
        self.run_tokens = run_tokens
        self.thread_tokens = thread_tokens
        self.run_limit = run_limit
        self.thread_limit = thread_limit
        super().__init__(
            _build_token_limit_message(run_tokens, thread_tokens, run_limit, thread_limit)
        )


def _estimate_messages_tokens(messages: list[Any]) -> int:
    """Rough ~3 chars/token fallback estimate when provider usage metadata is absent."""
    total_chars = 0
    for msg in messages:
        content = getattr(msg, "content", "")
        if isinstance(content, str):
            total_chars += len(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict):
                    if "text" in block:
                        total_chars += len(str(block["text"]))
                else:
                    total_chars += len(str(block))
        else:
            total_chars += len(str(content))
    return total_chars // 3


def _build_token_limit_message(
    run_tokens: int,
    thread_tokens: int,
    run_limit: Optional[int],
    thread_limit: Optional[int],
) -> str:
    breached: list[str] = []
    if run_limit is not None and run_tokens >= run_limit:
        breached.append(f"run limit ({run_tokens}/{run_limit} tokens)")
    if thread_limit is not None and thread_tokens >= thread_limit:
        breached.append(f"thread limit ({thread_tokens}/{thread_limit} tokens)")
    detail = ", ".join(breached) or f"token limit ({run_tokens} tokens)"
    payload = {
        "status": "NEEDS_USER",
        "summary": f"Stopped automatically because token budget was reached: {detail}.",
        "missing_questions": [],
        "blocker_reason": f"Token limit exceeded: {detail}",
        "confirmation_message": "",
    }
    return f"Token limit exceeded: {detail}\n```json\n{json.dumps(payload, indent=2)}\n```"


class TokenLimitMiddleware(
    AgentMiddleware[TokenLimitState[ResponseT], ContextT, ResponseT]
):
    """Stops agent execution once cumulative or context token usage reaches a configured limit.

    Defaults to capping cumulative per-run tokens at 40,000 (`run_limit=40_000`) and
    jumping cleanly to `end` with a structured blocker message.
    """

    state_schema = TokenLimitState  # type: ignore[assignment]

    def __init__(
        self,
        *,
        run_limit: Optional[int] = 40_000,
        thread_limit: Optional[int] = None,
        cumulative_limit: Optional[int] = None,
        mode: Literal["cumulative", "context"] = "cumulative",
        exit_behavior: Literal["end", "error"] = "end",
    ) -> None:
        super().__init__()
        if run_limit is None and thread_limit is None and cumulative_limit is None:
            raise ValueError(
                "At least one of 'run_limit', 'thread_limit', or 'cumulative_limit' must be specified."
            )
        if mode not in {"cumulative", "context"}:
            raise ValueError(f"Invalid mode '{mode}'. Must be 'cumulative' or 'context'.")
        if exit_behavior not in {"end", "error"}:
            raise ValueError(f"Invalid exit_behavior '{exit_behavior}'. Must be 'end' or 'error'.")

        self.run_limit = run_limit
        self.thread_limit = thread_limit
        self.cumulative_limit = cumulative_limit
        self.mode = mode
        self.exit_behavior = exit_behavior

    @hook_config(can_jump_to=["end"])
    @override
    def before_model(
        self, state: TokenLimitState[ResponseT], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        messages = list(state.get("messages", []))
        cumulative_tokens = state.get("run_token_count", 0)
        if self.mode == "context":
            run_tokens = _estimate_messages_tokens(messages)
            thread_tokens = run_tokens
        else:
            run_tokens = cumulative_tokens
            thread_tokens = state.get("thread_token_count", 0)

        run_exceeded = self.run_limit is not None and run_tokens >= self.run_limit
        thread_exceeded = self.thread_limit is not None and thread_tokens >= self.thread_limit
        cum_exceeded = (
            self.cumulative_limit is not None and cumulative_tokens >= self.cumulative_limit
        )

        if run_exceeded or thread_exceeded or cum_exceeded:
            eff_run = cumulative_tokens if cum_exceeded else run_tokens
            eff_limit = self.cumulative_limit if cum_exceeded else self.run_limit
            logger.warning(
                "TokenLimitMiddleware triggered: run_tokens=%s (limit=%s), thread_tokens=%s (limit=%s)",
                eff_run,
                eff_limit,
                thread_tokens,
                self.thread_limit,
            )
            if self.exit_behavior == "error":
                raise TokenLimitExceededError(
                    run_tokens=eff_run,
                    thread_tokens=thread_tokens,
                    run_limit=eff_limit,
                    thread_limit=self.thread_limit,
                )
            msg = _build_token_limit_message(
                eff_run, thread_tokens, eff_limit, self.thread_limit
            )
            return {"jump_to": "end", "messages": [AIMessage(content=msg)]}

        return None

    @hook_config(can_jump_to=["end"])
    async def abefore_model(
        self, state: TokenLimitState[ResponseT], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        return self.before_model(state, runtime)

    @override
    def after_model(
        self, state: TokenLimitState[ResponseT], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        messages = list(state.get("messages", []))
        last_msg = messages[-1] if messages else None
        usage = _extract_token_usage(last_msg)
        if usage and usage.get("total_tokens") is not None:
            delta = usage["total_tokens"]
        else:
            delta = _estimate_messages_tokens(messages)

        return {
            "run_token_count": state.get("run_token_count", 0) + delta,
            "thread_token_count": state.get("thread_token_count", 0) + delta,
        }

    async def aafter_model(
        self, state: TokenLimitState[ResponseT], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        return self.after_model(state, runtime)

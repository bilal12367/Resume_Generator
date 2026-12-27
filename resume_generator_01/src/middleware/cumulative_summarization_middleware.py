import logging
from typing import Annotated, Any, NotRequired, Optional

from langchain.agents.middleware.summarization import (
    ContextSize,
    SummarizationMiddleware,
    Summarizer,
    TokenCounter,
    TriggerClause,
    DEFAULT_SUMMARY_PROMPT,
    _DEFAULT_TRIM_TOKEN_LIMIT,
)
from langchain.agents.middleware.types import (
    AgentState,
    ContextT,
    PrivateStateAttr,
    ResponseT,
)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import RemoveMessage
from langchain_core.messages.utils import count_tokens_approximately
from langgraph.channels.untracked_value import UntrackedValue
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.runtime import Runtime
from typing_extensions import override

from middleware.monitoring_middleware import _extract_token_usage

logger = logging.getLogger("agent.summarization")


class CumulativeSummarizationState(AgentState[ResponseT]):
    """Tracks per-run cumulative token counts so summarization triggers at cumulative budgets."""

    cumulative_token_count: NotRequired[Annotated[int, UntrackedValue, PrivateStateAttr]]
    last_summarized_at_tokens: NotRequired[Annotated[int, UntrackedValue, PrivateStateAttr]]


class CumulativeSummarizationMiddleware(SummarizationMiddleware):
    """Extends `SummarizationMiddleware` to trigger on EITHER:
    1) cumulative tokens billed since the last summary reaching `cumulative_trigger_tokens` (e.g. 20k), OR
    2) any standard `SummarizationMiddleware` `trigger` threshold (e.g. history tokens >= 20k).
    """

    state_schema = CumulativeSummarizationState  # type: ignore[assignment]

    def __init__(
        self,
        model: str | BaseChatModel,
        *,
        trigger: (ContextSize | TriggerClause | list[ContextSize | TriggerClause] | None) = (
            "tokens",
            20_000,
        ),
        cumulative_trigger_tokens: Optional[int] = 20_000,
        keep: ContextSize = ("messages", 6),
        token_counter: TokenCounter = count_tokens_approximately,
        summary_prompt: str = DEFAULT_SUMMARY_PROMPT,
        trim_tokens_to_summarize: int | None = _DEFAULT_TRIM_TOKEN_LIMIT,
        summarizer: Summarizer | None = None,
    ) -> None:
        super().__init__(
            model=model,
            trigger=trigger,
            keep=keep,
            token_counter=token_counter,
            summary_prompt=summary_prompt,
            trim_tokens_to_summarize=trim_tokens_to_summarize,
            summarizer=summarizer,
        )
        self.cumulative_trigger_tokens = cumulative_trigger_tokens

    def _is_cumulative_due(self, state: Any) -> tuple[bool, int, int]:
        used = int(state.get("cumulative_token_count", 0) or state.get("run_token_count", 0))
        last_at = int(state.get("last_summarized_at_tokens", 0))
        due = (
            self.cumulative_trigger_tokens is not None
            and self.cumulative_trigger_tokens > 0
            and (used - last_at) >= self.cumulative_trigger_tokens
        )
        return due, used, last_at

    @override
    def before_model(
        self, state: AgentState[Any], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        messages = state["messages"]
        self._ensure_message_ids(messages)

        history_tokens = self.token_counter(messages)
        cumulative_due, used, last_at = self._is_cumulative_due(state)
        history_due = self._should_summarize(messages, history_tokens)

        if not cumulative_due and not history_due:
            return None

        cutoff_index = self._determine_cutoff_index(messages)
        if cutoff_index <= 0:
            return None

        logger.info(
            "Triggering SummarizationMiddleware (cumulative_due=%s [%d-%d/%s], history_due=%s [tokens=%d], cutoff=%d)",
            cumulative_due,
            used,
            last_at,
            self.cumulative_trigger_tokens,
            history_due,
            history_tokens,
            cutoff_index,
        )

        messages_to_summarize, preserved_messages = self._partition_messages(messages, cutoff_index)
        summary = self._create_summary(messages_to_summarize)
        new_messages = self._build_new_messages(summary)

        return {
            "messages": [
                RemoveMessage(id=REMOVE_ALL_MESSAGES),
                *new_messages,
                *preserved_messages,
            ],
            "last_summarized_at_tokens": used,
        }

    @override
    async def abefore_model(
        self, state: AgentState[Any], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        messages = state["messages"]
        self._ensure_message_ids(messages)

        history_tokens = self.token_counter(messages)
        cumulative_due, used, last_at = self._is_cumulative_due(state)
        history_due = self._should_summarize(messages, history_tokens)

        if not cumulative_due and not history_due:
            return None

        cutoff_index = self._determine_cutoff_index(messages)
        if cutoff_index <= 0:
            return None

        logger.info(
            "Triggering async SummarizationMiddleware (cumulative_due=%s [%d-%d/%s], history_due=%s [tokens=%d], cutoff=%d)",
            cumulative_due,
            used,
            last_at,
            self.cumulative_trigger_tokens,
            history_due,
            history_tokens,
            cutoff_index,
        )

        messages_to_summarize, preserved_messages = self._partition_messages(messages, cutoff_index)
        summary = await self._acreate_summary(messages_to_summarize)
        new_messages = self._build_new_messages(summary)

        return {
            "messages": [
                RemoveMessage(id=REMOVE_ALL_MESSAGES),
                *new_messages,
                *preserved_messages,
            ],
            "last_summarized_at_tokens": used,
        }

    @override
    def after_model(
        self, state: AgentState[Any], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        messages = list(state.get("messages", []))
        last_msg = messages[-1] if messages else None
        usage = _extract_token_usage(last_msg)
        if usage and usage.get("total_tokens") is not None:
            delta = usage["total_tokens"]
        else:
            delta = self.token_counter(messages)

        raw_current = state.get("cumulative_token_count", 0)
        current = raw_current if isinstance(raw_current, int) else 0
        return {"cumulative_token_count": current + delta}

    async def aafter_model(
        self, state: AgentState[Any], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        return self.after_model(state, runtime)

import logging
from typing import Any, Sequence

from langchain.agents.middleware.types import AgentMiddleware, AgentState, ContextT, ResponseT
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.runtime import Runtime
from typing_extensions import override

logger = logging.getLogger("agent.tool_pruning")

DEFAULT_PRUNED_PLACEHOLDER = "[cleared stale tool output]"


class StateToolPruningMiddleware(AgentMiddleware[AgentState[ResponseT], ContextT, ResponseT]):
    """Prunes all previous turns' ToolMessage outputs directly in LangGraph state.

    Runs unconditionally before every model call (no token threshold), keeping only
    the tool results from the most recent turn (after the last AIMessage) visible
    while updating older ToolMessages in place via matching message IDs.
    """

    def __init__(
        self,
        *,
        exclude_tools: Sequence[str] = (),
        placeholder: str = DEFAULT_PRUNED_PLACEHOLDER,
    ) -> None:
        super().__init__()
        self.exclude_tools = set(exclude_tools)
        self.placeholder = placeholder

    @override
    def before_model(
        self, state: AgentState[ResponseT], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        messages = list(state.get("messages", []))
        if not messages:
            return None

        last_ai_idx = -1
        for idx in range(len(messages) - 1, -1, -1):
            if isinstance(messages[idx], AIMessage):
                last_ai_idx = idx
                break

        if last_ai_idx <= 0:
            return None

        # Map tool_call_id -> tool_name from AIMessages for fallback matching
        id_to_name: dict[str, str] = {}
        for msg in messages[:last_ai_idx]:
            if isinstance(msg, AIMessage) and msg.tool_calls:
                for tc in msg.tool_calls:
                    tc_id = tc.get("id")
                    tc_name = tc.get("name")
                    if tc_id and tc_name:
                        id_to_name[tc_id] = tc_name

        updates: list[ToolMessage] = []
        for msg in messages[:last_ai_idx]:
            if not isinstance(msg, ToolMessage):
                continue
            if msg.content == self.placeholder or msg.id is None:
                continue
            tool_name = msg.name or id_to_name.get(msg.tool_call_id, "")
            if tool_name in self.exclude_tools:
                continue
            updates.append(
                msg.model_copy(
                    update={
                        "artifact": None,
                        "content": self.placeholder,
                        "response_metadata": {
                            **msg.response_metadata,
                            "pruned_from_state": True,
                        },
                    }
                )
            )

        if not updates:
            return None

        logger.debug("Pruned %d stale ToolMessage(s) from agent state", len(updates))
        return {"messages": updates}

    async def abefore_model(
        self, state: AgentState[ResponseT], runtime: Runtime[ContextT]
    ) -> dict[str, Any] | None:
        return self.before_model(state, runtime)

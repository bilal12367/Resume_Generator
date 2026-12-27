from collections.abc import Sequence
from dataclasses import dataclass

from langchain.agents.middleware.context_editing import ContextEdit, TokenCounter
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage


@dataclass(slots=True)
class LatestSnapshotEdit(ContextEdit):
    """Keeps only the most recent `keep` outputs for snapshot tools, clearing older ones."""

    tool_names: Sequence[str] = ("browser_snapshot",)
    keep: int = 1
    placeholder: str = "[superseded by newer browser_snapshot]"

    def apply(
        self,
        messages: list[AnyMessage],
        *,
        count_tokens: TokenCounter,
    ) -> None:
        del count_tokens  # Always enforce latest-N snapshots regardless of token count
        target_names = set(self.tool_names)

        # Map tool_call_id -> tool_name from preceding AIMessage tool_calls as fallback
        id_to_name: dict[str, str] = {}
        for msg in messages:
            if isinstance(msg, AIMessage) and msg.tool_calls:
                for tc in msg.tool_calls:
                    tc_id = tc.get("id")
                    tc_name = tc.get("name")
                    if tc_id and tc_name:
                        id_to_name[tc_id] = tc_name

        snapshot_indices: list[int] = []
        for idx, msg in enumerate(messages):
            if not isinstance(msg, ToolMessage):
                continue
            name = msg.name or id_to_name.get(msg.tool_call_id, "")
            if name in target_names and msg.content != self.placeholder:
                snapshot_indices.append(idx)

        if len(snapshot_indices) <= self.keep:
            return

        to_clear = snapshot_indices[: len(snapshot_indices) - max(self.keep, 0)]
        for idx in to_clear:
            msg = messages[idx]
            if isinstance(msg, ToolMessage):
                messages[idx] = msg.model_copy(update={"content": self.placeholder})

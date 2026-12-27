from collections import defaultdict
import json
import logging
from typing import Any, Awaitable, Callable, Optional

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_siliconflow import ChatSiliconFlow
from langgraph.config import get_config
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

# pyrefly: ignore[missing-import]
from config.siliconflow_config import SiliconflowConfig
# pyrefly: ignore[missing-import]
from middleware.monitoring_middleware import _extract_token_usage
# pyrefly: ignore[missing-import]
from config.observability import (
    build_runnable_config,
    extract_langgraph_callbacks,
    flush_langfuse,
    make_langfuse_handler,
)

DEFAULT_SMALL_MODEL_ID = "Qwen/Qwen3.5-9B"

DEFAULT_SNAPSHOT_SYSTEM_PROMPT = """You are a fast browser DOM snapshot filter.
Given a requested target and a raw browser snapshot, return ONLY the elements relevant to that target.
Rules:
1. Filter out all unnecessary or unrelated elements, boilerplate, navigation clutter, and decorative text.
2. Preserve exact element refs (e.g., [ref=...]), roles, labels/names, URLs, and values for the matching items.
3. Output only the relevant items concisely with no explanation or commentary."""


def _extract_text_content(result: Any) -> str:
    """Extracts plain text from a ToolMessage or raw tool output."""
    raw = getattr(result, "content", result)
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts: list[str] = []
        for item in raw:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            elif isinstance(item, str):
                parts.append(item)
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
        return "\n".join(parts)
    if isinstance(raw, dict):
        return json.dumps(raw, ensure_ascii=False)
    return str(raw)


def _extract_user_goal(state: Any) -> str:
    """Extracts the latest user query from agent state messages if available."""
    if not isinstance(state, dict):
        return ""
    messages = state.get("messages") or []
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage) or getattr(msg, "type", None) == "human":
            content = getattr(msg, "content", "")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


class SnapshotSummarizerMiddleware(AgentMiddleware):
    """Middleware that filters `browser_snapshot` outputs using a small LLM
    (`Qwen/Qwen3.5-9B`) and tracks its token usage separately.
    """

    log: logging.Logger = logging.getLogger("agent.snapshot_summarizer")

    def __init__(
        self,
        model: Optional[BaseChatModel] = None,
        model_id: str = DEFAULT_SMALL_MODEL_ID,
        config: Optional[SiliconflowConfig] = None,
        snapshot_tool_names: Optional[set[str]] = None,
        system_prompt: str = DEFAULT_SNAPSHOT_SYSTEM_PROMPT,
        min_chars_to_summarize: int = 500,
        max_output_tokens: int = 400,
        request_timeout: float = 20.0,
    ) -> None:
        """Initializes the snapshot summarizer middleware.

        Args:
            model: Optional pre-configured chat model. If omitted, creates `ChatSiliconFlow`
                with `model_id` (default: `Qwen/Qwen3.5-9B`).
            model_id: Model ID to use when instantiating `ChatSiliconFlow`.
            config: Optional `SiliconflowConfig` for API credentials/base URL.
            snapshot_tool_names: Tool names to intercept (defaults to `{"browser_snapshot"}`).
            system_prompt: System prompt instructing the small LLM how to select elements.
            min_chars_to_summarize: Skip summarization if snapshot text is shorter than this.
            max_output_tokens: Maximum output tokens for the small LLM call (default: 400).
            request_timeout: HTTP request timeout in seconds for the small LLM call (default: 20.0).
        """
        super().__init__()
        self.model_id = model_id
        self.config = config or SiliconflowConfig()
        self._model = model
        self.snapshot_tool_names = (
            snapshot_tool_names if snapshot_tool_names is not None else {"browser_snapshot"}
        )
        self.system_prompt = system_prompt
        self.min_chars_to_summarize = min_chars_to_summarize
        self.max_output_tokens = max_output_tokens
        self.request_timeout = request_timeout
        self._token_usage_by_thread: dict[str, dict[str, int]] = defaultdict(
            lambda: {
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_tokens": 0,
            }
        )

    def _get_model(self) -> BaseChatModel:
        if self._model is None:
            if not self.config.SILICONFLOW_API_KEY:
                raise ValueError(
                    "SILICONFLOW_API_KEY is not configured in .env or environment variables."
                )
            self._model = ChatSiliconFlow(
                model=self.model_id,
                base_url=self.config.SILICONFLOW_BASE_URL,
                api_key=self.config.SILICONFLOW_API_KEY,
                temperature=0.0,
                max_tokens=self.max_output_tokens,
                request_timeout=self.request_timeout,
                max_retries=1,
                extra_body={"enable_thinking": False},
            )
        return self._model

    def _resolve_thread_id(self, runtime: Optional[Any] = None) -> str:
        if runtime is not None:
            rt_config = getattr(runtime, "config", None)
            if isinstance(rt_config, dict):
                tid = rt_config.get("configurable", {}).get("thread_id")
                if tid:
                    return str(tid)
        try:
            cfg = get_config()
            if isinstance(cfg, dict):
                tid = cfg.get("configurable", {}).get("thread_id")
                if tid:
                    return str(tid)
        except Exception:
            pass
        return "default"

    def _extract_target_param(self, request: ToolCallRequest) -> str:
        tool_call = request.tool_call
        if not isinstance(tool_call, dict):
            return ""
        args = tool_call.get("args")
        if not isinstance(args, dict):
            return ""
        target = args.get("target")
        return str(target).strip() if target is not None else ""

    def _build_messages(self, snapshot_text: str, user_goal: str, target: str) -> list[Any]:
        goal_section = f"User Task: {user_goal}\n" if user_goal else ""
        target_section = f"Requested Target: {target}\n" if target else ""
        header = f"{goal_section}{target_section}\n" if (goal_section or target_section) else ""
        return [
            SystemMessage(content=self.system_prompt),
            HumanMessage(
                content=(
                    f"{header}Raw Browser Snapshot:\n{snapshot_text}\n\n"
                    "Return only the relevant elements with their exact refs."
                )
            ),
        ]

    def _record_usage(self, thread_id: str, response: Any) -> None:
        usage = _extract_token_usage(response)
        bucket = self._token_usage_by_thread[thread_id]
        bucket["calls"] += 1
        if usage is None:
            self.log.info(
                f"[thread={thread_id}] [{self.model_id}] Snapshot summary complete "
                f"(calls={bucket['calls']}, usage metadata unavailable)"
            )
            return

        inp = usage.get("input_tokens") or 0
        out = usage.get("output_tokens") or 0
        total = usage.get("total_tokens") or (inp + out)

        bucket["input_tokens"] += inp
        bucket["output_tokens"] += out
        bucket["total_tokens"] += total

        self.log.info(
            f"[thread={thread_id}] [{self.model_id}] Snapshot tokens: "
            f"call_total={total} (input={inp}, output={out}) | "
            f"cumulative_total={bucket['total_tokens']} "
            f"(input={bucket['input_tokens']}, output={bucket['output_tokens']}, "
            f"calls={bucket['calls']})"
        )

    def get_token_usage(self, thread_id: Optional[str] = None) -> dict[str, int]:
        """Returns accumulated small-model token usage for a thread (or across all threads)."""
        if thread_id is not None:
            return dict(self._token_usage_by_thread[thread_id])

        totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
        for bucket in self._token_usage_by_thread.values():
            for key in totals:
                totals[key] += bucket[key]
        return totals

    def _replace_result_content(self, result: Any, summarized_text: str) -> Any:
        if isinstance(result, ToolMessage):
            return result.model_copy(update={"content": summarized_text})
        return summarized_text

    def _prepare_summarization(
        self, request: ToolCallRequest, result: Any
    ) -> Optional[tuple[str, list[Any]]]:
        tool_call = request.tool_call
        tool_name = tool_call.get("name", "") if isinstance(tool_call, dict) else ""
        if tool_name not in self.snapshot_tool_names:
            return None

        target = self._extract_target_param(request)
        if not target:
            return None

        snapshot_text = _extract_text_content(result)
        if len(snapshot_text.strip()) < self.min_chars_to_summarize:
            return None

        thread_id = self._resolve_thread_id(getattr(request, "runtime", None))
        user_goal = _extract_user_goal(getattr(request, "state", None))
        return thread_id, self._build_messages(snapshot_text, user_goal, target)

    def _build_llm_call_config(
        self, runtime: Optional[Any], thread_id: str
    ) -> tuple[Optional[dict[str, Any]], Optional[Any]]:
        """Resolves active callbacks from LangGraph or creates a fresh fallback handler."""
        active_callbacks = extract_langgraph_callbacks(runtime)
        if active_callbacks:
            return {"callbacks": active_callbacks}, None
        fallback_handler = make_langfuse_handler(
            session_id=thread_id,
            trace_name="SnapshotSummarizerMiddleware",
        )
        if fallback_handler is None:
            return None, None
        return build_runnable_config(handler=fallback_handler), fallback_handler

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        result = handler(request)
        prepared = self._prepare_summarization(request, result)
        if prepared is None:
            return result

        thread_id, messages = prepared
        llm_cfg, fallback_handler = self._build_llm_call_config(
            getattr(request, "runtime", None), thread_id
        )
        try:
            response = self._get_model().invoke(messages, config=llm_cfg)
            self._record_usage(thread_id, response)
            summarized = str(getattr(response, "content", "")).strip()
            if summarized:
                return self._replace_result_content(result, summarized)
        except Exception as exc:
            self.log.error(
                f"[thread={thread_id}] [{self.model_id}] Snapshot summarization failed, "
                f"returning raw snapshot: {exc}"
            )
        finally:
            flush_langfuse(fallback_handler)
        return result

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        result = await handler(request)
        prepared = self._prepare_summarization(request, result)
        if prepared is None:
            return result

        thread_id, messages = prepared
        llm_cfg, fallback_handler = self._build_llm_call_config(
            getattr(request, "runtime", None), thread_id
        )
        try:
            response = await self._get_model().ainvoke(messages, config=llm_cfg)
            self._record_usage(thread_id, response)
            summarized = str(getattr(response, "content", "")).strip()
            if summarized:
                return self._replace_result_content(result, summarized)
        except Exception as exc:
            self.log.error(
                f"[thread={thread_id}] [{self.model_id}] Snapshot summarization failed, "
                f"returning raw snapshot: {exc}"
            )
        finally:
            flush_langfuse(fallback_handler)
        return result

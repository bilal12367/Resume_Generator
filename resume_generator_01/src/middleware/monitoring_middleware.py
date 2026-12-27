import base64
from datetime import datetime
import json
import logging
from pathlib import Path
import re
from typing import Any, Awaitable, Callable, Optional

from middleware.image_utils import downscale_png_for_llm

from langchain.agents import AgentState
from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.config import get_config
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command

DEFAULT_SCREENSHOT_ROOT = Path(__file__).resolve().parent.parent / "screenshots"


def _sanitize_thread_id(thread_id: str) -> str:
    """Sanitizes a thread_id so it is safe to use as a directory name."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", thread_id.strip())
    return cleaned.strip("._") or "default"


def _extract_thinking(msg: Any) -> Optional[str]:
    """Extracts reasoning/thinking text from an AIMessage if present."""
    if msg is None:
        return None

    reasoning = getattr(msg, "reasoning_content", None)
    if not reasoning:
        additional_kwargs = getattr(msg, "additional_kwargs", None) or {}
        if isinstance(additional_kwargs, dict):
            reasoning = additional_kwargs.get("reasoning_content") or additional_kwargs.get("thinking")

    if reasoning:
        return str(reasoning).strip()

    content = getattr(msg, "content", None)
    if isinstance(content, list):
        thinking_parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") in {"thinking", "reasoning"}:
                text = block.get("thinking") or block.get("reasoning") or block.get("text")
                if text:
                    thinking_parts.append(str(text).strip())
        if thinking_parts:
            return "\n".join(thinking_parts)

    if isinstance(content, str):
        matches = re.findall(r"<think>(.*?)</think>", content, flags=re.DOTALL)
        if matches:
            return "\n".join(m.strip() for m in matches if m.strip())

    return None


def _extract_answer_text(msg: Any) -> str:
    """Extracts user-facing answer text from an AIMessage, excluding thinking blocks/tags."""
    if msg is None:
        return ""

    content = getattr(msg, "content", "")
    if isinstance(content, list):
        text_parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text" and block.get("text"):
                    text_parts.append(str(block["text"]))
            elif isinstance(block, str):
                text_parts.append(block)
        raw_text = "\n".join(text_parts)
    else:
        raw_text = str(content)

    return re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()


def _extract_token_usage(msg: Any) -> Optional[dict[str, int]]:
    """Extracts token counts from AIMessage `usage_metadata` or `response_metadata`."""
    if msg is None:
        return None

    usage = getattr(msg, "usage_metadata", None)
    if isinstance(usage, dict) and usage:
        total = usage.get("total_tokens")
        inp = usage.get("input_tokens")
        out = usage.get("output_tokens")
        if total is not None or inp is not None or out is not None:
            return {
                "total_tokens": total if total is not None else (inp or 0) + (out or 0),
                # pyrefly: ignore[bad-assignment]
                "input_tokens": inp,
                # pyrefly: ignore[bad-assignment]
                "output_tokens": out,
            }

    resp_meta = getattr(msg, "response_metadata", None)
    if isinstance(resp_meta, dict):
        token_usage = resp_meta.get("token_usage") or resp_meta.get("usage")
        if isinstance(token_usage, dict) and token_usage:
            total = token_usage.get("total_tokens")
            inp = token_usage.get("prompt_tokens") or token_usage.get("input_tokens")
            out = token_usage.get("completion_tokens") or token_usage.get("output_tokens")
            if total is not None or inp is not None or out is not None:
                return {
                    "total_tokens": total if total is not None else (inp or 0) + (out or 0),
                    # pyrefly: ignore[bad-assignment]
                    "input_tokens": inp,
                    # pyrefly: ignore[bad-assignment]
                    "output_tokens": out,
                }

    return None


def _extract_screenshot_payload(result: Any) -> tuple[bytes | str, str]:
    """Extracts image bytes (preferred) or fallback text from a screenshot tool output.

    Returns:
        Tuple of (payload, file_extension).
    """
    raw = getattr(result, "content", result)

    def _decode_data_url(url: str) -> tuple[bytes, str] | None:
        match = re.match(r"^data:image/([a-zA-Z0-9+.-]+);base64,(.+)$", url, flags=re.DOTALL)
        if match:
            ext = match.group(1).lower().replace("jpeg", "jpg")
            return base64.b64decode(match.group(2)), f".{ext}"
        return None

    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type", "")
            if item_type == "image":
                b64_data = item.get("data") or item.get("base64")
                if isinstance(b64_data, str) and b64_data:
                    mime = item.get("mimeType") or item.get("mime_type") or "image/png"
                    ext = "." + mime.split("/")[-1].lower().replace("jpeg", "jpg")
                    return base64.b64decode(b64_data), ext
            if item_type == "image_url":
                url = item.get("image_url", {}).get("url", "") if isinstance(item.get("image_url"), dict) else ""
                if isinstance(url, str):
                    decoded = _decode_data_url(url)
                    if decoded:
                        return decoded

        # Text fallback if no image block was found
        text_parts = [
            str(item.get("text")) if isinstance(item, dict) and "text" in item else json.dumps(item, ensure_ascii=False)
            for item in raw
        ]
        return "\n".join(text_parts), ".txt"

    if isinstance(raw, str):
        decoded = _decode_data_url(raw)
        if decoded:
            return decoded
        return raw, ".txt"

    if isinstance(raw, dict):
        return json.dumps(raw, ensure_ascii=False, indent=2), ".json"

    return str(raw), ".txt"


def _extract_image_b64_and_mime(result: Any) -> Optional[tuple[str, str]]:
    """Extracts (base64_str, mime_type) from a screenshot tool output if present."""
    raw = getattr(result, "content", result)

    def _parse_data_url(url: str) -> Optional[tuple[str, str]]:
        match = re.match(r"^data:(image/[a-zA-Z0-9+.-]+);base64,(.+)$", url, flags=re.DOTALL)
        if match:
            return match.group(2), match.group(1)
        return None

    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type", "")
            if item_type == "image":
                b64_data = item.get("data") or item.get("base64")
                if isinstance(b64_data, str) and b64_data:
                    mime = item.get("mimeType") or item.get("mime_type") or "image/png"
                    return b64_data, mime
            if item_type == "image_url":
                img_url = item.get("image_url")
                if isinstance(img_url, dict) and isinstance(img_url.get("url"), str):
                    parsed = _parse_data_url(img_url["url"])
                    if parsed:
                        return parsed
    elif isinstance(raw, str):
        return _parse_data_url(raw)

    return None


class MonitoringMiddleware(AgentMiddleware):
    """Middleware that logs steps, thinking, tokens, tool calls, tool result events,
    answers, and saves browser screenshots locally per thread_id.
    """

    log: logging.Logger = logging.getLogger("agent.monitoring")

    def __init__(
        self,
        screenshot_dir: str | Path = DEFAULT_SCREENSHOT_ROOT,
        screenshot_tool_names: Optional[set[str]] = None,
        default_thread_id: str = "default",
        max_llm_image_width: int = 640,
    ) -> None:
        """Initializes monitoring middleware.

        Args:
            screenshot_dir: Root directory where per-thread screenshot folders are created.
            screenshot_tool_names: Optional explicit set of tool names treated as screenshots.
                Defaults to matching any tool whose name contains 'screenshot'.
            default_thread_id: Fallback thread_id when none is present in RunnableConfig.
            max_llm_image_width: Max width in pixels for screenshots forwarded to the LLM
                (full-resolution PNGs are still saved locally). Set 0 to disable downscaling.
        """
        super().__init__()
        self.screenshot_dir = Path(screenshot_dir)
        self.screenshot_tool_names = screenshot_tool_names
        self.default_thread_id = default_thread_id
        self.max_llm_image_width = max_llm_image_width
        self._step_counts: dict[str, int] = {}
        self._pending_images: dict[str, tuple[str, str]] = {}

    def _resolve_thread_id(self, runtime: Optional[Any] = None) -> str:
        """Resolves the active thread_id from runtime or LangGraph RunnableConfig."""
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

        return self.default_thread_id

    def _next_step(self, thread_id: str) -> int:
        step = self._step_counts.get(thread_id, 0) + 1
        self._step_counts[thread_id] = step
        return step

    def _current_step(self, thread_id: str) -> int:
        return self._step_counts.get(thread_id, 0)

    def _is_screenshot_tool(self, tool_name: str) -> bool:
        if self.screenshot_tool_names is not None:
            return tool_name in self.screenshot_tool_names
        return "screenshot" in tool_name.lower()

    def _save_screenshot(self, thread_id: str, tool_name: str, result: Any) -> Path:
        """Saves a screenshot tool output under `<screenshot_dir>/<thread_id>/<timestamp>.<ext>`."""
        safe_tid = _sanitize_thread_id(thread_id)
        target_dir = self.screenshot_dir / safe_tid
        target_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_tool = re.sub(r"[^A-Za-z0-9._-]+", "_", tool_name).strip("_") or "screenshot"
        payload, ext = _extract_screenshot_payload(result)
        file_path = target_dir / f"{safe_tool}_{timestamp}{ext}"

        if isinstance(payload, bytes):
            file_path.write_bytes(payload)
        else:
            file_path.write_text(payload, encoding="utf-8")
        return file_path

    # 1. Agent Start
    def _on_before_agent(self, state: AgentState, runtime: Runtime) -> None:
        thread_id = self._resolve_thread_id(runtime)
        self._step_counts[thread_id] = 0
        msgs = state.get("messages", [])
        last_msg = msgs[-1] if msgs else None
        query = getattr(last_msg, "content", "") if last_msg else ""
        self.log.debug(
            f"[thread={thread_id}] === AGENT START (messages={len(msgs)}) === Query: {query}"
        )

    def before_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._on_before_agent(state, runtime)
        return None

    async def abefore_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._on_before_agent(state, runtime)
        return None

    # 2. Model Call (Steps, Thinking, Tokens, Answer, Pending Screenshot Injection)
    def _on_before_model(self, request: ModelRequest) -> tuple[ModelRequest, str, int]:
        thread_id = self._resolve_thread_id(getattr(request, "runtime", None))
        step = self._next_step(thread_id)

        pending = self._pending_images.pop(thread_id, None)
        if pending is not None:
            b64, mime_type = pending
            image_msg = HumanMessage(
                content=[
                    {
                        "type": "text",
                        "text": "Here is the screenshot captured by browser_take_screenshot:",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime_type};base64,{b64}", "detail": "low"},
                    },
                ]
            )
            request = request.override(messages=[*request.messages, image_msg])

        model_name = getattr(request.model, "model_name", getattr(request.model, "model", "LLM"))
        self.log.debug(
            f"[thread={thread_id}] [Step {step}] Calling model '{model_name}' "
            f"(messages={len(request.messages)}, tools={len(request.tools or [])})"
        )
        return request, thread_id, step

    def _extract_model_message(self, response: Any) -> Any:
        """Extracts the AIMessage from a LangChain ModelResponse or raw message."""
        if hasattr(response, "result"):
            res = response.result
            if isinstance(res, list) and res:
                return res[-1]
            return res
        return getattr(response, "message", response)

    def _on_after_model(self, thread_id: str, step: int, response: Any) -> None:
        msg = self._extract_model_message(response)
        thinking = _extract_thinking(msg)
        if thinking:
            self.log.info(f"[Step {step}] Thinking: {thinking}")

        usage = _extract_token_usage(msg)
        if usage is not None:
            total = usage.get("total_tokens")
            inp = usage.get("input_tokens")
            out = usage.get("output_tokens")
            if inp is not None and out is not None:
                self.log.info(f"[Step {step}] Tokens: total={total} (input={inp}, output={out})")
            else:
                self.log.info(f"[Step {step}] Tokens: total={total}")

        tool_calls = getattr(msg, "tool_calls", None) or []
        if not tool_calls:
            answer = _extract_answer_text(msg)
            if answer:
                self.log.info(f"[Step {step}] Answer: {answer}")

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        request, thread_id, step = self._on_before_model(request)
        response = handler(request)
        self._on_after_model(thread_id, step, response)
        return response

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelResponse:
        request, thread_id, step = self._on_before_model(request)
        response = await handler(request)
        self._on_after_model(thread_id, step, response)
        return response

    # 3. Tool Call (Name + Args, Result Event Only, Screenshot Saving)
    def _on_before_tool(self, request: ToolCallRequest) -> tuple[str, int, str, str]:
        thread_id = self._resolve_thread_id(getattr(request, "runtime", None))
        step = self._current_step(thread_id)
        tool_call = request.tool_call
        tool_name = tool_call.get("name", "unknown") if isinstance(tool_call, dict) else str(tool_call)
        tool_args = tool_call.get("args", {}) if isinstance(tool_call, dict) else {}
        call_id = tool_call.get("id", "") if isinstance(tool_call, dict) else ""

        self.log.info(
            f"[Step {step}] Tool call: name='{tool_name}', args={tool_args}"
        )
        # pyrefly: ignore[bad-return]
        return thread_id, step, tool_name, call_id

    def _on_after_tool(
        self, thread_id: str, step: int, tool_name: str, call_id: str, result: Any
    ) -> Any:
        status = getattr(result, "status", "success")
        self.log.info(
            f"[Step {step}] Tool result event: name='{tool_name}', status='{status}'"
        )

        if self._is_screenshot_tool(tool_name):
            try:
                saved_path = self._save_screenshot(thread_id=thread_id, tool_name=tool_name, result=result)
                self.log.debug(
                    f"[thread={thread_id}] [Step {step}] Screenshot saved locally: {saved_path}"
                )
            except Exception as exc:
                self.log.error(
                    f"[thread={thread_id}] [Step {step}] Failed to save screenshot for '{tool_name}': {exc}"
                )

            extracted = _extract_image_b64_and_mime(result)
            if extracted is not None:
                b64_img, mime = extracted
                self._pending_images[thread_id] = downscale_png_for_llm(
                    b64_img, mime, max_width=self.max_llm_image_width
                )
                if isinstance(result, ToolMessage):
                    result = result.model_copy(update={"content": "Screenshot captured."})
                else:
                    result = "Screenshot captured."
        return result

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        thread_id, step, tool_name, call_id = self._on_before_tool(request)
        result = handler(request)
        return self._on_after_tool(thread_id, step, tool_name, call_id, result)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        thread_id, step, tool_name, call_id = self._on_before_tool(request)
        result = await handler(request)
        return self._on_after_tool(thread_id, step, tool_name, call_id, result)

    # 4. Agent Completion
    def _on_after_agent(self, state: AgentState, runtime: Runtime) -> None:
        thread_id = self._resolve_thread_id(runtime)
        steps = self._current_step(thread_id)
        self.log.debug(
            f"[thread={thread_id}] === AGENT COMPLETE (total_steps={steps}) ==="
        )

    def after_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._on_after_agent(state, runtime)
        return None

    async def aafter_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._on_after_agent(state, runtime)
        return None

from datetime import datetime
import logging
from pathlib import Path
import re
from typing import Any, Awaitable, Callable, Optional

from langchain.agents import AgentState
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool
from langgraph.config import get_config
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command

from middleware.monitoring_middleware import (
    DEFAULT_SCREENSHOT_ROOT,
    _extract_screenshot_payload,
    _sanitize_thread_id,
)

DEFAULT_TRIGGER_TOOLS: frozenset[str] = frozenset({
    "browser_navigate",
    "browser_navigate_back",
    "browser_click",
    "browser_type",
    "browser_fill_form",
    "browser_file_upload",
    "browser_press_key",
    "browser_hover",
    "browser_drag",
    "browser_drop",
    "browser_select_option",
    "browser_tabs",
    "browser_handle_dialog",
    "browser_wait_for",
    "fill_saved_credential",
})


class BrowserStepScreenshotMiddleware(AgentMiddleware):
    """Automatically captures ordered browser screenshots after each browser step.

    Screenshots are triggered directly via the active Playwright `browser_take_screenshot`
    tool inside middleware without prompting the LLM or injecting images into messages.
    """

    log: logging.Logger = logging.getLogger("agent.step_screenshots")

    def __init__(
        self,
        screenshot_dir: str | Path = DEFAULT_SCREENSHOT_ROOT,
        screenshot_tool: Optional[BaseTool] = None,
        trigger_tools: Optional[frozenset[str]] = None,
        enabled: bool = True,
        default_thread_id: str = "default",
    ) -> None:
        super().__init__()
        self.screenshot_dir = Path(screenshot_dir)
        self._screenshot_tool = screenshot_tool
        self.trigger_tools = trigger_tools if trigger_tools is not None else DEFAULT_TRIGGER_TOOLS
        self.enabled = enabled
        self.default_thread_id = default_thread_id
        self._seq_counts: dict[str, int] = {}
        self._run_dirs: dict[str, Path] = {}

    def set_screenshot_tool(self, tool: Optional[BaseTool]) -> None:
        """Binds or updates the `browser_take_screenshot` tool used for captures."""
        self._screenshot_tool = tool

    def get_run_dir(self, thread_id: str) -> Optional[Path]:
        """Returns the sequential screenshot folder created for `thread_id`, if any."""
        return self._run_dirs.get(thread_id)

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
        return self.default_thread_id

    def _make_run_dir(self, thread_id: str) -> Path:
        safe_tid = _sanitize_thread_id(thread_id)
        run_ts = datetime.now().strftime("run_%Y%m%d_%H%M%S_%f")[:22]
        return self.screenshot_dir / safe_tid / run_ts

    def _ensure_run_dir(self, thread_id: str) -> Path:
        run_dir = self._run_dirs.get(thread_id)
        if run_dir is None:
            run_dir = self._make_run_dir(thread_id)
            self._run_dirs[thread_id] = run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    def _next_seq(self, thread_id: str) -> int:
        seq = self._seq_counts.get(thread_id, 0) + 1
        self._seq_counts[thread_id] = seq
        return seq

    def _save_ordered_screenshot(self, thread_id: str, label: str, shot_result: Any) -> Path:
        run_dir = self._ensure_run_dir(thread_id)
        seq = self._next_seq(thread_id)
        safe_label = re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("_") or "step"
        payload, ext = _extract_screenshot_payload(shot_result)
        file_path = run_dir / f"{seq:03d}_{safe_label}{ext}"
        if isinstance(payload, bytes):
            file_path.write_bytes(payload)
        else:
            file_path.write_text(payload, encoding="utf-8")
        return file_path

    async def _capture_step(self, thread_id: str, label: str) -> None:
        if not self.enabled or self._screenshot_tool is None:
            return
        try:
            shot_result = await self._screenshot_tool.ainvoke({})
            saved_path = self._save_ordered_screenshot(thread_id, label, shot_result)
            self.log.info(f"[thread={thread_id}] Saved step screenshot: {saved_path}")
        except Exception as exc:
            self.log.warning(
                f"[thread={thread_id}] Failed step screenshot after '{label}': {exc}"
            )

    def _init_run(self, runtime: Runtime) -> None:
        if not self.enabled:
            return
        thread_id = self._resolve_thread_id(runtime)
        run_dir = self._make_run_dir(thread_id)
        run_dir.mkdir(parents=True, exist_ok=True)
        self._run_dirs[thread_id] = run_dir
        self._seq_counts[thread_id] = 0
        self.log.info(f"[thread={thread_id}] Ordered step screenshots folder: {run_dir}")

    def before_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._init_run(runtime)
        return None

    async def abefore_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._init_run(runtime)
        return None

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        result = await handler(request)
        if not self.enabled:
            return result

        tool_call = request.tool_call
        tool_name = tool_call.get("name", "unknown") if isinstance(tool_call, dict) else str(tool_call)
        if tool_name in self.trigger_tools:
            thread_id = self._resolve_thread_id(getattr(request, "runtime", None))
            await self._capture_step(thread_id, tool_name)
        return result

    async def aafter_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        if self.enabled:
            thread_id = self._resolve_thread_id(runtime)
            await self._capture_step(thread_id, "final")
        return None

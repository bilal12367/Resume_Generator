from typing import Any, Callable, Awaitable, Sequence
from logging import Logger
import logging
import sys
from pathlib import Path

from langchain_core.messages import ToolMessage, AIMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command
from langchain.agents import AgentState
from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)


def setup_logging(
    log_file: str = "agent.log",
    console: bool = True,
    file: bool = True,
    level: int = logging.INFO,
    file_level: int = logging.DEBUG,
    console_level: int = logging.INFO,
    force: bool = True,
) -> logging.Logger:
    """Configures dual logging to both console (stdout) and log file.

    Args:
        log_file: Path or filename for the log output.
        console: Whether to log to sys.stdout.
        file: Whether to log to the specified file.
        level: Root logger level.
        file_level: Level for the file handler.
        console_level: Level for the console stream handler.
        force: If True, resets existing handlers on root logger.

    Returns:
        Root logger instance.
    """
    handlers: list[logging.Handler] = []
    log_format = "%(asctime)s [%(levelname)s] %(name)s: %(filename)s:%(lineno)d: %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"
    formatter = logging.Formatter(fmt=log_format, datefmt=date_format)

    if console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(console_level)
        console_handler.setFormatter(formatter)
        handlers.append(console_handler)

    if file:
        file_path = Path(log_file)
        if not file_path.is_absolute():
            # Place in project directory if relative path
            project_dir = Path(__file__).resolve().parent.parent
            file_path = project_dir / log_file
        file_handler = logging.FileHandler(str(file_path), mode="a", encoding="utf-8")
        file_handler.setLevel(file_level)
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    logging.basicConfig(
        level=level,
        handlers=handlers,
        force=force,
    )
    return logging.getLogger("agent")


class LoggingMiddleware(AgentMiddleware):
    """Testing & inspection middleware that logs lifecycle hooks to file and console.

    Tracks:
    - `before_agent` / `abefore_agent`: Agent startup, input messages, and runtime context.
    - `before_model` / `abefore_model`: Model invocation trigger and latest message status.
    - `wrap_model_call` / `awrap_model_call`: Model request payload, bound tools, latency, and response.
    - `after_model` / `aafter_model`: Model response inspection and pending tool call detection.
    - `wrap_tool_call` / `awrap_tool_call`: Tool invocation parameters, execution, and return value.
    - `after_agent` / `aafter_agent`: Agent completion, final output, and state status.
    """

    log: Logger = logging.getLogger("agent.middleware")

    # 1. Lifecycle: Start of Agent
    def _log_before_agent(self, state: AgentState, runtime: Runtime) -> None:
        msgs = state.get("messages", [])
        last_msg = msgs[-1] if msgs else None
        self.log.info(f"=== [AGENT START] Processing {len(msgs)} message(s) ===")
        if last_msg:
            content = getattr(last_msg, "content", str(last_msg))
            self.log.info(f"[before_agent] Initial Input: {content}")
        self.log.debug(f"[before_agent] Runtime Context: {runtime.context}")

    def before_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_before_agent(state, runtime)
        return None

    async def abefore_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_before_agent(state, runtime)
        return None

    # 2. Lifecycle: Before Model Call
    def _log_before_model(self, state: AgentState, runtime: Runtime) -> None:
        msgs = state.get("messages", [])
        last_msg = msgs[-1] if msgs else None
        msg_type = type(last_msg).__name__ if last_msg else "None"
        self.log.info(f"[before_model] Preparing LLM step (last message type: {msg_type})")
        self.log.debug(f"[before_model] Latest message content: {last_msg}")

    def before_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_before_model(state, runtime)
        return None

    async def abefore_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_before_model(state, runtime)
        return None

    # 3. Lifecycle: Intercept Model Call
    def _log_before_model_call(self, request: ModelRequest) -> None:
        tool_names = [getattr(t, "name", str(t)) for t in (request.tools or [])]
        model_name = getattr(request.model, "model_name", getattr(request.model, "model", "LLM"))
        self.log.info(
            f"[wrap_model_call] Calling model '{model_name}' with {len(tool_names)} tool(s): {tool_names}"
        )
        self.log.debug(f"[wrap_model_call] Messages sent to model: {len(request.messages)}")

    def _log_after_model_call(self, response: Any) -> None:
        self.log.info("[wrap_model_call] Model response received.")
        msg = getattr(response, "message", response)
        tool_calls = getattr(msg, "tool_calls", [])
        if tool_calls:
            requested = [tc.get("name") for tc in tool_calls if isinstance(tc, dict)]
            self.log.info(f"[wrap_model_call] Model requested {len(tool_calls)} tool call(s): {requested}")
        else:
            snippet = str(getattr(msg, "content", ""))[:200]
            self.log.info(f"[wrap_model_call] Model generated answer: {snippet}")
        self.log.debug(f"[wrap_model_call] Raw model response: {response}")

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelResponse]
    ) -> ModelResponse:
        self._log_before_model_call(request)
        response = handler(request)
        self._log_after_model_call(response)
        return response

    async def awrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], Awaitable[ModelResponse]]
    ) -> ModelResponse:
        self._log_before_model_call(request)
        response = await handler(request)
        self._log_after_model_call(response)
        return response

    # 4. Lifecycle: After Model Call
    def _log_after_model(self, state: AgentState, runtime: Runtime) -> None:
        msgs = state.get("messages", [])
        ai_msg = msgs[-1] if msgs else None
        tool_calls = getattr(ai_msg, "tool_calls", [])
        self.log.info(f"[after_model] LLM step finished. Pending tool calls: {len(tool_calls)}")
        self.log.debug(f"[after_model] AIMessage snapshot: {ai_msg}")

    def after_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_after_model(state, runtime)
        return None

    async def aafter_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_after_model(state, runtime)
        return None

    # 5. Lifecycle: Intercept Tool Call
    def _log_before_tool_call(self, request: ToolCallRequest) -> str:
        tool_call = request.tool_call
        tool_name = tool_call.get("name", "unknown") if isinstance(tool_call, dict) else str(tool_call)
        tool_args = tool_call.get("args", {}) if isinstance(tool_call, dict) else {}
        call_id = tool_call.get("id", "") if isinstance(tool_call, dict) else ""
        self.log.info(f"[wrap_tool_call] Executing tool: '{tool_name}' (call_id: {call_id})")
        self.log.info(f"[wrap_tool_call] Tool args: {tool_args}")
        self.log.debug(f"[wrap_tool_call] Tool object: {request.tool}")
        return tool_name

    def _log_after_tool_call(self, tool_name: str, result: Any) -> None:
        self.log.info(f"[wrap_tool_call] Tool '{tool_name}' execution completed.")
        content = str(getattr(result, "content", result))
        preview = content[:250] + "..." if len(content) > 250 else content
        self.log.info(f"[wrap_tool_call] Tool result preview: {preview}")
        self.log.debug(f"[wrap_tool_call] Full ToolMessage: {result}")

    def wrap_tool_call(
        self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]]
    ) -> ToolMessage | Command[Any]:
        tool_name = self._log_before_tool_call(request)
        result = handler(request)
        self._log_after_tool_call(tool_name, result)
        return result

    async def awrap_tool_call(
        self, request: ToolCallRequest, handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]]
    ) -> ToolMessage | Command[Any]:
        tool_name = self._log_before_tool_call(request)
        result = await handler(request)
        self._log_after_tool_call(tool_name, result)
        return result

    # 6. Lifecycle: Agent Completion
    def _log_after_agent(self, state: AgentState, runtime: Runtime) -> None:
        msgs = state.get("messages", [])
        final_msg = msgs[-1] if msgs else None
        self.log.info("=== [AGENT COMPLETE] Agent execution successfully finished ===")
        if final_msg:
            content = getattr(final_msg, "content", str(final_msg))
            preview = content[:300] + "..." if len(content) > 300 else content
            self.log.info(f"[after_agent] Final Response: {preview}")
        self.log.debug(f"[after_agent] Final state: {state}")

    def after_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_after_agent(state, runtime)
        return None

    async def aafter_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        self._log_after_agent(state, runtime)
        return None


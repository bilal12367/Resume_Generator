import logging
from typing import Any, Optional
from urllib.parse import urlparse

from langchain.agents import AgentState
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.runtime import Runtime

from config.siliconflow_config import SiliconflowConfig
from middleware.monitoring_middleware import _extract_token_usage
from config.observability import (
    build_runnable_config,
    extract_langgraph_callbacks,
    flush_langfuse,
    make_langfuse_handler,
)
from tools.memory import write_site_memory

SITE_MEMORY_REFLECTION_PROMPT = """You are a browser workflow distiller.
Given a user query and the agent's execution steps (including tool calls, results, and final answer), extract ONLY the successful, important steps that led to completing the task.

Rules:
1. If the agent failed, got blocked, or did not complete the user's task, output ONLY `SKIP`.
2. Ignore failed attempts, dead ends, and redundant retries.
3. Start with a concise Markdown level-3 heading (`### <Short Task Title>`) summarizing the query.
4. Below the heading, write concise, actionable steps explaining how to reach and extract the data (mention stable element labels, search inputs, buttons, and result containers; avoid ephemeral `ref=` IDs).
5. Output ONLY the Markdown section, formatted like this example:
6. Don't note any dynamic labels which could change with the actions performed.
7. Note down only selectors, classes, id etc to find the exact elements.
8. Don't make any lame text based extract logic, See the steps regarding which target did agent searched then note down those selectors for each step.
### Find Jobs
Find element x, move to element y
Then search keyword z
Then click button A
Then capture result from container B"""


def _extract_query_and_domain(messages: list[Any]) -> tuple[str, str]:
    """Extracts the latest user query and the primary visited domain from messages."""
    query = ""
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage) or getattr(msg, "type", None) == "human":
            content = getattr(msg, "content", "")
            if isinstance(content, str) and content.strip():
                query = content.strip()
                break

    domain = ""
    for msg in messages:
        if isinstance(msg, AIMessage) or getattr(msg, "type", None) == "ai":
            for tc in getattr(msg, "tool_calls", None) or []:
                if isinstance(tc, dict) and tc.get("name") == "browser_navigate":
                    url = (tc.get("args") or {}).get("url", "")
                    if isinstance(url, str) and "://" in url:
                        netloc = urlparse(url).netloc.split(":")[0].strip().lower()
                        if netloc:
                            domain = netloc
                            break
        if domain:
            break

    if not domain and query:
        for token in query.split():
            if token.startswith(("http://", "https://")):
                netloc = urlparse(token).netloc.split(":")[0].strip().lower()
                if netloc:
                    domain = netloc
                    break

    return query, domain


def _did_task_succeed(messages: list[Any]) -> bool:
    """Fast pre-check to verify the agent finished with a final answer and succeeded."""
    if not messages:
        return False

    last_msg = messages[-1]
    if not (isinstance(last_msg, AIMessage) or getattr(last_msg, "type", None) == "ai"):
        return False
    if getattr(last_msg, "tool_calls", None):
        return False

    final_text = str(getattr(last_msg, "content", "") or "").strip()
    if not final_text:
        return False

    lowered = final_text.lower()
    if "model call limit" in lowered or "tool call limit" in lowered:
        return False

    return any(
        (isinstance(m, ToolMessage) or getattr(m, "type", None) == "tool")
        and getattr(m, "status", "success") != "error"
        for m in messages
    )


def _format_trace(messages: list[Any], max_result_chars: int = 300) -> str:
    """Formats agent messages and tool steps into a compact trace for reflection."""
    lines: list[str] = []
    step = 0
    for msg in messages:
        msg_type = getattr(msg, "type", None)
        if isinstance(msg, AIMessage) or msg_type == "ai":
            tool_calls = getattr(msg, "tool_calls", None) or []
            if tool_calls:
                step += 1
                for tc in tool_calls:
                    name = tc.get("name", "unknown") if isinstance(tc, dict) else str(tc)
                    args = tc.get("args", {}) if isinstance(tc, dict) else {}
                    lines.append(f"Step {step} -> Tool Call: {name}({args})")
            else:
                content = str(getattr(msg, "content", "") or "").strip()
                if content:
                    lines.append(f"Final Answer: {content[:500]}")
        elif isinstance(msg, ToolMessage) or msg_type == "tool":
            name = getattr(msg, "name", "tool")
            status = getattr(msg, "status", "success")
            content = getattr(msg, "content", "")
            preview = str(content).replace("\n", " ").strip()
            if len(preview) > max_result_chars:
                preview = preview[:max_result_chars] + "..."
            lines.append(f"  Result [{name} | {status}]: {preview}")
    return "\n".join(lines)


class SiteMemoryMiddleware(AgentMiddleware):
    """Post-run reflection middleware that distills successful browser steps
    into per-domain Markdown playbooks (`memory/<domain>.md`) after agent completion.
    """

    log: logging.Logger = logging.getLogger("agent.site_memory")

    def __init__(
        self,
        model: Optional[BaseChatModel] = None,
        config: Optional[SiliconflowConfig] = None,
        system_prompt: str = SITE_MEMORY_REFLECTION_PROMPT,
    ) -> None:
        """Initializes the site memory reflection middleware.

        Args:
            model: Optional pre-configured chat model. If omitted, obtains the
                SiliconFlow LLM via `SimpleAgent.get_siliconflow_model()`.
            config: Optional `SiliconflowConfig` passed to `SimpleAgent`.
            system_prompt: System prompt guiding step extraction and formatting.
        """
        super().__init__()
        self._model = model
        self.config = config
        self.system_prompt = system_prompt

    def _get_model(self) -> BaseChatModel:
        if self._model is None:
            from agent.simple_agent import SimpleAgent

            helper_agent = SimpleAgent(config=self.config)
            self._model = helper_agent.get_siliconflow_model()
        return self._model

    def _build_reflection_messages(self, query: str, domain: str, trace: str) -> list[Any]:
        return [
            SystemMessage(content=self.system_prompt),
            HumanMessage(
                content=(
                    f"Domain: {domain}\n"
                    f"User Query: {query}\n\n"
                    f"Execution Steps:\n{trace}\n\n"
                    "Write the concise Markdown section for the successful steps only."
                    
                )
            ),
        ]

    def _save_reflection(self, domain: str, response: Any) -> None:
        content = str(getattr(response, "content", "") or "").strip()
        if not content:
            self.log.warning(f"[{domain}] Empty reflection output; skipping memory save.")
            return

        usage = _extract_token_usage(response)
        if usage is not None:
            self.log.info(
                f"[{domain}] Site memory reflection tokens: "
                f"total={usage.get('total_tokens')} "
                f"(input={usage.get('input_tokens')}, output={usage.get('output_tokens')})"
            )

        if content.upper() == "SKIP":
            self.log.info(
                f"[{domain}] Reflection marked task incomplete (SKIP); memory not updated."
            )
            return

        section = content + "\n\n"
        save_msg = write_site_memory.invoke(
            {"domain": domain, "mode": "append", "content": section}
        )
        self.log.info(f"[{domain}] {save_msg}")

    def _build_llm_call_config(
        self, runtime: Runtime
    ) -> tuple[Optional[dict[str, Any]], Optional[Any]]:
        """Resolves active callbacks from LangGraph or creates a fresh fallback handler."""
        active_callbacks = extract_langgraph_callbacks(runtime)
        if active_callbacks:
            return {"callbacks": active_callbacks}, None
        rt_config = getattr(runtime, "config", None)
        thread_id = (
            str(rt_config.get("configurable", {}).get("thread_id", "default"))
            if isinstance(rt_config, dict)
            else "default"
        )
        fallback_handler = make_langfuse_handler(
            session_id=thread_id,
            trace_name="SiteMemoryMiddleware",
        )
        if fallback_handler is None:
            return None, None
        return build_runnable_config(handler=fallback_handler), fallback_handler

    def after_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        messages = state.get("messages", [])
        if not _did_task_succeed(messages):
            self.log.info("Agent did not complete task successfully; skipping site memory reflection.")
            return None

        query, domain = _extract_query_and_domain(messages)
        if not domain:
            self.log.debug("No domain found in session messages; skipping site memory reflection.")
            return None

        trace = _format_trace(messages)
        if not trace:
            return None

        llm_cfg, fallback_handler = self._build_llm_call_config(runtime)
        try:
            response = self._get_model().invoke(
                self._build_reflection_messages(query, domain, trace),
                config=llm_cfg,
            )
            self._save_reflection(domain, response)
        except Exception as exc:
            self.log.error(f"[{domain}] Failed to reflect/save site memory: {exc}")
        finally:
            flush_langfuse(fallback_handler)
        return None

    async def aafter_agent(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        messages = state.get("messages", [])
        if not _did_task_succeed(messages):
            self.log.info("Agent did not complete task successfully; skipping site memory reflection.")
            return None

        query, domain = _extract_query_and_domain(messages)
        if not domain:
            self.log.debug("No domain found in session messages; skipping site memory reflection.")
            return None

        trace = _format_trace(messages)
        if not trace:
            return None

        llm_cfg, fallback_handler = self._build_llm_call_config(runtime)
        try:
            response = await self._get_model().ainvoke(
                self._build_reflection_messages(query, domain, trace),
                config=llm_cfg,
            )
            self._save_reflection(domain, response)
        except Exception as exc:
            self.log.error(f"[{domain}] Failed to reflect/save site memory: {exc}")
        finally:
            flush_langfuse(fallback_handler)
        return None

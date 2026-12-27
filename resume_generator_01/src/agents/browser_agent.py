import asyncio
import copy
import logging
import os
from typing import Any, List, Optional, Sequence

from langchain.agents import AgentState
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool, StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from agents.prompt import BROWSER_AGENT_PROMPT
from agents.simple_agent import SimpleAgent
from config.observability import build_runnable_config, flush_langfuse, make_langfuse_handler
from config.siliconflow_config import SiliconflowConfig
from service.gmail_service import read_latest_emails, read_verification_email
from tools.credentials import (
    fill_saved_credential,
    list_saved_credentials,
    reset_credential_context,
    set_credential_context,
)
from tools.memory import get_site_memory, write_site_memory
from tools.user_data_tools import (
    get_user_data_field,
    get_user_data_fields,
    reset_user_data_context,
    set_user_data_context,
)

logger = logging.getLogger("agent.browser")

DEFAULT_PLAYWRIGHT_MCP_URL = os.getenv("PLAYWRIGHT_MCP_URL", "http://localhost:8931/sse")

DEFAULT_MAX_SNAPSHOT_DEPTH = 3
DEFAULT_MAX_FIND_RESULTS = 8

ALLOWED_PLAYWRIGHT_TOOLS: frozenset[str] = frozenset({
    "browser_navigate",
    "browser_wait_for",
    "browser_snapshot",
    "browser_take_screenshot",
    "browser_find",
    "browser_click",
    "browser_type",
})


def _restrict_snapshot_tool(tool: BaseTool, max_depth: int = DEFAULT_MAX_SNAPSHOT_DEPTH) -> BaseTool:
    """Wraps `browser_snapshot` so schema & execution reject `depth > max_depth` and cap defaults."""
    if not isinstance(tool, StructuredTool) or tool.coroutine is None:
        return tool

    schema_copy: Any = copy.deepcopy(tool.args_schema)
    if isinstance(schema_copy, dict):
        props = schema_copy.get("properties")
        if isinstance(props, dict) and isinstance(props.get("depth"), dict):
            depth_schema = props["depth"]
            depth_schema["maximum"] = max_depth
            depth_schema["minimum"] = 1
            depth_schema["default"] = max_depth
            old_desc = str(depth_schema.get("description") or "").strip()
            depth_schema["description"] = (
                f"{old_desc} (STRICT MAX: {max_depth}; depth > {max_depth} is blocked.)".strip()
            )

    orig_coro = tool.coroutine
    is_artifact_mode = tool.response_format == "content_and_artifact"

    async def _guarded_snapshot(**kwargs: Any) -> Any:
        raw_depth = kwargs.get("depth")
        if raw_depth is None:
            kwargs["depth"] = max_depth
        else:
            try:
                depth_val = int(raw_depth)
            except (TypeError, ValueError):
                err = (
                    f"Blocked: invalid browser_snapshot depth={raw_depth!r}. "
                    f"Pass an integer <= {max_depth}, or use browser_take_screenshot / browser_find."
                )
                return (err, None) if is_artifact_mode else err
            if depth_val > max_depth or depth_val < 1:
                err = (
                    f"Blocked: browser_snapshot depth={depth_val} exceeds max allowed depth={max_depth}. "
                    f"Use depth <= {max_depth}, browser_find, or browser_take_screenshot instead."
                )
                return (err, None) if is_artifact_mode else err
            kwargs["depth"] = depth_val
        return await orig_coro(**kwargs)

    return StructuredTool(
        name=tool.name,
        description=(
            f"{tool.description} [RESTRICTED: depth MUST be <= {max_depth}; "
            "prefer browser_take_screenshot or browser_find instead of deep snapshots.]"
        ).strip(),
        args_schema=schema_copy,
        coroutine=_guarded_snapshot,
        response_format=tool.response_format,
        metadata=tool.metadata,
        handle_tool_error=tool.handle_tool_error,
    )


def _restrict_find_tool(tool: BaseTool, max_results: int = DEFAULT_MAX_FIND_RESULTS) -> BaseTool:
    """Caps `browser_find` `maxResults` to `max_results` (10) in both schema and runtime calls."""
    if not isinstance(tool, StructuredTool) or tool.coroutine is None:
        return tool

    schema_copy: Any = copy.deepcopy(tool.args_schema)
    if isinstance(schema_copy, dict):
        props = schema_copy.get("properties")
        if isinstance(props, dict) and isinstance(props.get("maxResults"), dict):
            mr_schema = props["maxResults"]
            mr_schema["maximum"] = max_results
            mr_schema["minimum"] = 1
            mr_schema["default"] = max_results
            old_desc = str(mr_schema.get("description") or "").strip()
            mr_schema["description"] = (
                f"{old_desc} (STRICT MAX: {max_results}; capped at {max_results} results.)".strip()
            )

    orig_coro = tool.coroutine
    is_artifact_mode = tool.response_format == "content_and_artifact"

    async def _guarded_find(**kwargs: Any) -> Any:
        raw_val = kwargs.pop("max_results", None)
        if kwargs.get("maxResults") is None:
            kwargs["maxResults"] = raw_val
        mr = kwargs.get("maxResults")
        if mr is None:
            kwargs["maxResults"] = max_results
        else:
            try:
                parsed = int(mr)
            except (TypeError, ValueError):
                err = f"Blocked: invalid browser_find maxResults={mr!r}; pass an integer <= {max_results}."
                return (err, None) if is_artifact_mode else err
            kwargs["maxResults"] = max(1, min(parsed, max_results))
        return await orig_coro(**kwargs)

    return StructuredTool(
        name=tool.name,
        description=(
            f"{tool.description} [CAPPED: maxResults is restricted to at most {max_results} results.]"
        ).strip(),
        args_schema=schema_copy,
        coroutine=_guarded_find,
        response_format=tool.response_format,
        metadata=tool.metadata,
        handle_tool_error=tool.handle_tool_error,
    )


def _restrict_screenshot_tool(tool: BaseTool) -> BaseTool:
    """Wraps `browser_take_screenshot` to strip `filename` so Playwright MCP returns inline image bytes."""
    if not isinstance(tool, StructuredTool) or tool.coroutine is None:
        return tool

    schema_copy: Any = copy.deepcopy(tool.args_schema)
    if isinstance(schema_copy, dict):
        props = schema_copy.get("properties")
        if isinstance(props, dict):
            props.pop("filename", None)
        req = schema_copy.get("required")
        if isinstance(req, list) and "filename" in req:
            schema_copy["required"] = [r for r in req if r != "filename"]

    orig_coro = tool.coroutine

    async def _guarded_screenshot(**kwargs: Any) -> Any:
        kwargs.pop("filename", None)
        return await orig_coro(**kwargs)

    return StructuredTool(
        name=tool.name,
        description=(
            f"{tool.description} [INLINE ONLY: omit filename; returns inline screenshot image bytes.]"
        ).strip(),
        args_schema=schema_copy,
        coroutine=_guarded_screenshot,
        response_format=tool.response_format,
        metadata=tool.metadata,
        handle_tool_error=tool.handle_tool_error,
    )


class BrowserAgent(SimpleAgent):
    """Extends SimpleAgent with Playwright MCP browser automation and Gmail tools."""

    def __init__(
        self,
        model: Optional[BaseChatModel] = None,
        tools: Optional[Sequence[BaseTool]] = None,
        system_prompt: str = BROWSER_AGENT_PROMPT,
        state_schema: type[AgentState] = AgentState,
        middleware: Optional[Sequence[Any]] = None,
        checkpointer: Optional[Any] = None,
        cache: Optional[Any] = None,
        config: Optional[SiliconflowConfig] = None,
        mcp_url: str = DEFAULT_PLAYWRIGHT_MCP_URL,
        include_playwright: bool = True,
        include_gmail: bool = True,
        include_credentials: bool = True,
        credential_user_id: str = "default",
        include_user_data_tools: bool = True,
        candidate_data: Optional[dict[str, Any]] = None,
        debug_screenshots: bool = True,
        allowed_playwright_tools: Optional[frozenset[str]] = None,
        max_snapshot_depth: Optional[int] = DEFAULT_MAX_SNAPSHOT_DEPTH,
        max_find_results: Optional[int] = DEFAULT_MAX_FIND_RESULTS,
        token_limit: Optional[int] = 40_000,
        cumulative_token_limit: Optional[int] = 150_000,
        summarize_trigger_tokens: Optional[int] = 20_000,
        summarize_keep_messages: int = 6,
        summary_model: Optional[BaseChatModel] = None,
        max_llm_image_width: int = 640,
        extra_tools: Optional[Sequence[BaseTool]] = None,
        **kwargs: Any,
    ) -> None:
        """Initializes plain BrowserAgent with no middlewares attached unless explicitly passed."""
        resolved_cfg = config or SiliconflowConfig()
        resolved_middleware: list[Any] = list(middleware) if middleware is not None else []
        step_mw: Optional[Any] = None

        super().__init__(
            model=model,
            tools=tools,
            system_prompt=system_prompt,
            state_schema=state_schema,
            middleware=resolved_middleware,
            checkpointer=checkpointer,
            cache=cache,
            config=resolved_cfg,
            **kwargs,
        )
        self.mcp_url = mcp_url
        self.include_playwright = include_playwright
        self.include_gmail = include_gmail
        self.include_credentials = include_credentials
        self.credential_user_id = credential_user_id
        self.include_user_data_tools = include_user_data_tools
        self.candidate_data = candidate_data or {}
        self.debug_screenshots = debug_screenshots
        self.allowed_playwright_tools = (
            allowed_playwright_tools if allowed_playwright_tools is not None else ALLOWED_PLAYWRIGHT_TOOLS
        )
        self.max_snapshot_depth = max_snapshot_depth
        self.max_find_results = max_find_results
        self._step_screenshot_middleware = step_mw
        self._initial_tools: List[BaseTool] = list(tools) if tools is not None else []
        self._tools_built = False
        self.extra_tools = list(extra_tools) if extra_tools is not None else None
        self._mcp_client: Optional[MultiServerMCPClient] = None
        self._session_cm: Optional[Any] = None
        self._mcp_session: Optional[Any] = None
        self._cred_ctx_tokens: Optional[tuple[Any, Any]] = None
        self._user_data_ctx_token: Optional[Any] = None

    async def __aenter__(self) -> "BrowserAgent":
        if self.include_playwright:
            await self.open_session()
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.close_session()

    async def open_session(self, mcp_url: Optional[str] = None) -> Any:
        """Opens a persistent Playwright MCP SSE session shared across all tool calls."""
        if self._mcp_session is not None:
            return self._mcp_session

        url = mcp_url or self.mcp_url
        logger.info(f"Opening persistent Playwright MCP session at: {url}")
        self._mcp_client = MultiServerMCPClient({
            "playwright": {
                "url": url,
                "transport": "sse",
            }
        })
        self._session_cm = self._mcp_client.session("playwright")
        self._mcp_session = await self._session_cm.__aenter__()
        return self._mcp_session

    async def close_session(self) -> None:
        """Closes the active Playwright MCP session if open."""
        if self._cred_ctx_tokens is not None:
            reset_credential_context(self._cred_ctx_tokens)
            self._cred_ctx_tokens = None
        if self._user_data_ctx_token is not None:
            reset_user_data_context(self._user_data_ctx_token)
            self._user_data_ctx_token = None
        if self._session_cm is not None:
            try:
                await self._session_cm.__aexit__(None, None, None)
            finally:
                self._session_cm = None
                self._mcp_session = None
                self._mcp_client = None

    async def get_playwright_tools(self, mcp_url: Optional[str] = None) -> List[BaseTool]:
        """Connects to the Playwright MCP server via a persistent SSE session and
        retrieves the allowed browser automation tools.

        Using a persistent `ClientSession` ensures browser state (navigation, DOM,
        tabs) is preserved across `browser_navigate`, `browser_find`, `browser_click`,
        and `browser_take_screenshot` calls.

        Args:
            mcp_url: SSE endpoint for Playwright MCP server (defaults to `self.mcp_url`).

        Returns:
            List of allowed LangChain-compatible tools exposed by the Playwright MCP server.
        """
        url = mcp_url or self.mcp_url
        try:
            session = await self.open_session(mcp_url=url)
            all_tools = await load_mcp_tools(session, server_name="playwright")
            allowed_set = self.allowed_playwright_tools
            tools: List[BaseTool] = []
            for t in all_tools:
                if t.name not in allowed_set:
                    continue
                if t.name == "browser_snapshot" and self.max_snapshot_depth is not None:
                    tools.append(_restrict_snapshot_tool(t, max_depth=self.max_snapshot_depth))
                elif t.name == "browser_find" and self.max_find_results is not None:
                    tools.append(_restrict_find_tool(t, max_results=self.max_find_results))
                elif t.name == "browser_take_screenshot":
                    tools.append(_restrict_screenshot_tool(t))
                else:
                    tools.append(t)
            logger.info(
                f"Loaded {len(tools)}/{len(all_tools)} allowed Playwright MCP tools: "
                f"{[t.name for t in tools]}"
            )
            return tools
        except Exception as exc:
            await self.close_session()
            logger.error(
                f"Failed to connect to Playwright MCP server at '{url}': {exc}\n"
                "Ensure the Playwright MCP container is running via:\n"
                "  docker compose up -d playwright-mcp\n"
                "or check that port 8931 is open and accessible."
            )
            raise

    async def build_tools(
        self,
        mcp_url: Optional[str] = None,
        include_playwright: Optional[bool] = None,
        include_gmail: Optional[bool] = None,
        extra_tools: Optional[Sequence[BaseTool]] = None,
    ) -> List[BaseTool]:
        """Gathers and combines browser automation tools and Gmail tools into `self.tools`.

        Args:
            mcp_url: Playwright MCP server endpoint URL (defaults to `self.mcp_url`).
            include_playwright: Whether to include Playwright browser tools.
            include_gmail: Whether to include the Gmail `read_latest_emails` tool.
            extra_tools: Any additional tools to append.

        Returns:
            List of combined tools.
        """
        use_pw = self.include_playwright if include_playwright is None else include_playwright
        use_gmail = self.include_gmail if include_gmail is None else include_gmail
        extra = self.extra_tools if extra_tools is None else extra_tools

        combined: List[BaseTool] = []
        combined.append(get_site_memory)
        type_tool: Optional[BaseTool] = None
        screenshot_tool: Optional[BaseTool] = None
        if use_pw:
            pw_tools = await self.get_playwright_tools(mcp_url=mcp_url)
            combined.extend(pw_tools)
            type_tool = next((t for t in pw_tools if t.name == "browser_type"), None)
            screenshot_tool = next((t for t in pw_tools if t.name == "browser_take_screenshot"), None)

        if self._step_screenshot_middleware is not None:
            self._step_screenshot_middleware.set_screenshot_tool(screenshot_tool)

        if self.include_credentials:
            if self._cred_ctx_tokens is not None:
                reset_credential_context(self._cred_ctx_tokens)
            self._cred_ctx_tokens = set_credential_context(
                user_id=self.credential_user_id,
                browser_type_tool=type_tool,
            )
            combined.extend([list_saved_credentials, fill_saved_credential])

        if self.include_user_data_tools:
            if self._user_data_ctx_token is not None:
                reset_user_data_context(self._user_data_ctx_token)
            self._user_data_ctx_token = set_user_data_context(self.candidate_data)
            combined.extend([get_user_data_fields, get_user_data_field])

        if use_gmail:
            logger.info("Registering Gmail tools: 'read_latest_emails', 'read_verification_email'")
            combined.extend([read_latest_emails, read_verification_email])
        
        if extra:
            combined.extend(extra)

        if self._initial_tools:
            existing_names = {getattr(t, "name", None) for t in combined}
            for t in self._initial_tools:
                t_name = getattr(t, "name", None)
                if t_name is None or t_name not in existing_names:
                    combined.append(t)
                    if t_name is not None:
                        existing_names.add(t_name)

        self.tools = combined
        self._tools_built = True
        self._agent = None
        return self.tools

    async def aget_agent(self, **kwargs: Any) -> Any:
        """Ensures browser/email tools are loaded, then returns the compiled agent."""
        should_build = (
            self.include_playwright
            or self.include_gmail
            or self.include_credentials
            or self.include_user_data_tools
            or self.extra_tools
        )
        if not self._tools_built and should_build:
            await self.build_tools()
        return super().get_agent(**kwargs)

    async def ainvoke(
        self,
        query: str,
        thread_id: str = "session-1",
        config: Optional[dict[str, Any]] = None,
        trace_name: Optional[str] = None,
        user_id: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Loads tools if needed and invokes the browser agent with Langfuse observability."""
        await self.aget_agent()
        # Reuse existing Langfuse callback if already supplied via parent workflow config
        existing_cbs = (config or {}).get("callbacks") if isinstance(config, dict) else None
        if existing_cbs:
            agent = self.get_agent()
            from langchain_core.messages import HumanMessage

            agent_cfg = build_runnable_config(base_config=config, thread_id=thread_id)
            return await agent.ainvoke(
                {"messages": [HumanMessage(content=query)]},
                config=agent_cfg,
            )

        handler = make_langfuse_handler(
            session_id=thread_id,
            trace_name=trace_name or self.__class__.__name__,
            user_id=user_id or self.credential_user_id,
            tags=tags or ["browser_agent", "playwright_mcp"],
            metadata=(config or {}).get("metadata") if isinstance(config, dict) else None,
        )
        agent_cfg = build_runnable_config(base_config=config, handler=handler, thread_id=thread_id)
        try:
            agent = self.get_agent()
            from langchain_core.messages import HumanMessage

            return await agent.ainvoke(
                {"messages": [HumanMessage(content=query)]},
                config=agent_cfg,
            )
        finally:
            flush_langfuse(handler)


def create_browser_agent(
    model: Optional[BaseChatModel] = None,
    tools: Optional[Sequence[BaseTool]] = None,
    system_prompt: str = BROWSER_AGENT_PROMPT,
    state_schema: type[AgentState] = AgentState,
    middleware: Optional[Sequence[Any]] = None,
    checkpointer: Optional[Any] = None,
    cache: Optional[Any] = None,
    **kwargs: Any,
) -> Any:
    """Builds and compiles the Browser & Email Agent via BrowserAgent."""
    if tools is None:
        raise ValueError(
            "Tools sequence cannot be None. Use 'await BrowserAgent().build_tools()' to prepare "
            "Playwright and Gmail tools before calling create_browser_agent()."
        )

    browser_agent = BrowserAgent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
        state_schema=state_schema,
        middleware=middleware,
        checkpointer=checkpointer,
        cache=cache,
        **kwargs,
    )
    return browser_agent.get_agent()


async def run_browser_agent(
    query: str,
    thread_id: str = "session-1",
    agent: Optional[Any] = None,
    tools: Optional[Sequence[BaseTool]] = None,
    mcp_url: str = DEFAULT_PLAYWRIGHT_MCP_URL,
) -> dict[str, Any]:
    """Runs a query through the browser and email agent asynchronously."""
    if agent is not None:
        handler = make_langfuse_handler(
            session_id=thread_id,
            trace_name="run_browser_agent",
        )
        agent_cfg = build_runnable_config(handler=handler, thread_id=thread_id)
        logger.info(f"Invoking agent with thread_id='{thread_id}' and query: {query}")
        try:
            return await agent.ainvoke(
                {"messages": [("user", query)]},
                config=agent_cfg,
            )
        finally:
            flush_langfuse(handler)

    browser_agent = BrowserAgent(tools=tools, mcp_url=mcp_url)
    return await browser_agent.ainvoke(query=query, thread_id=thread_id)


def run_browser_agent_sync(
    query: str,
    thread_id: str = "session-1",
    agent: Optional[Any] = None,
    tools: Optional[Sequence[BaseTool]] = None,
    mcp_url: str = DEFAULT_PLAYWRIGHT_MCP_URL,
) -> dict[str, Any]:
    """Synchronous convenience wrapper around run_browser_agent."""
    return asyncio.run(
        run_browser_agent(
            query=query,
            thread_id=thread_id,
            agent=agent,
            tools=tools,
            mcp_url=mcp_url,
        )
    )

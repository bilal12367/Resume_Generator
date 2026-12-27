import logging
from typing import Any, List, Optional, Sequence, Literal

from langchain.agents import AgentState, create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool
from langchain_siliconflow import ChatSiliconFlow
from langgraph.cache.memory import InMemoryCache
from langgraph.checkpoint.memory import MemorySaver

# pyrefly: ignore[missing-import]
from config.siliconflow_config import SiliconflowConfig
# pyrefly: ignore[missing-import]
from middleware.logging_middleware import LoggingMiddleware
# pyrefly: ignore[missing-import]
from config.observability import build_runnable_config, flush_langfuse, make_langfuse_handler

logger = logging.getLogger("agent.simple")

DEFAULT_SIMPLE_PROMPT = "You are a helpful AI assistant."


class SimpleAgent:
    """Base agent class providing a basic LangChain/LangGraph agent via `get_agent`."""

    def __init__(
        self,
        model: Optional[BaseChatModel] = None,
        tools: Optional[Sequence[BaseTool]] = None,
        system_prompt: str = DEFAULT_SIMPLE_PROMPT,
        state_schema: type[AgentState] = AgentState,
        middleware: Optional[Sequence[Any]] = None,
        checkpointer: Optional[Any] = None,
        cache: Optional[Any] = None,
        config: Optional[SiliconflowConfig] = None,
        model_type: Literal['SUMMARIZER', 'STANDARD'] = 'STANDARD',
        **kwargs: Any,
    ) -> None:
        """Initializes basic agent configuration.

        Args:
            model: Language model instance (defaults to ChatSiliconFlow from config).
            tools: Optional sequence of LangChain tools.
            system_prompt: System prompt for the agent.
            state_schema: Agent state schema subclassing AgentState.
            middleware: Instantiated middleware hooks (defaults to [LoggingMiddleware()]).
            checkpointer: Checkpointer for conversational memory (defaults to MemorySaver).
            cache: Cache for tool/task results (defaults to InMemoryCache).
            config: Optional SiliconflowConfig instance.
            **kwargs: Additional keyword arguments forwarded to `create_agent`.
        """
        self.config = config or SiliconflowConfig()
        self.model = model
        self.model_type = model_type
        print(f"Running Model ID: {self.config.SILICONFLOW_MODEL_ID}")
        self.tools: List[BaseTool] = list(tools) if tools is not None else []
        self.system_prompt = system_prompt
        self.state_schema = state_schema
        self.middleware: List[Any] = (
            list(middleware) if middleware is not None else [LoggingMiddleware()]
        )
        self.checkpointer = checkpointer if checkpointer is not None else MemorySaver()
        self.cache = cache if cache is not None else InMemoryCache()
        self.extra_kwargs = kwargs
        self._agent: Optional[Any] = None

    def get_siliconflow_model(
        self, config: Optional[SiliconflowConfig] = None, small_model: bool = False
    ) -> ChatSiliconFlow:
        """Instantiates the ChatSiliconFlow LLM client from configuration.

        Args:
            config: Optional SiliconflowConfig instance; defaults to `self.config`.

        Returns:
            ChatSiliconFlow instance.
        """
        cfg = config or self.config
        if not cfg.SILICONFLOW_API_KEY:
            raise ValueError(
                "SILICONFLOW_API_KEY is not configured in .env or environment variables."
            )
        model = None
        if small_model or self.model_type == 'SUMMARIZER':
            model = cfg.SILICONFLOW_MODEL_QWEN
        else:
            model = cfg.SILICONFLOW_MODEL_ID

        return ChatSiliconFlow(
            model=model,
            base_url=cfg.SILICONFLOW_BASE_URL,
            api_key=cfg.SILICONFLOW_API_KEY,
            temperature=0.0,
        )

    def get_summarization_model(
        self, config: Optional[SiliconflowConfig] = None
    ) -> ChatSiliconFlow:
        """Returns the lightweight Qwen 8B model configured for SummarizationMiddleware."""
        return self.get_siliconflow_model(config=config, small_model=True)

    def get_agent(self, **kwargs: Any) -> Any:
        """Builds and returns the compiled basic agent.

        Args:
            **kwargs: Optional overrides passed to `create_agent`.

        Returns:
            Compiled LangGraph / LangChain agent ready for invocation.
        """
        if self._agent is None or kwargs:
            model = self.model or self.get_siliconflow_model()
            agent_kwargs = {**self.extra_kwargs, **kwargs}
            logger.info(
                f"Creating {self.__class__.__name__} with {len(self.tools)} tools "
                f"and {len(self.middleware)} middleware hooks."
            )
            self._agent = create_agent(
                model=model,
                tools=self.tools,
                system_prompt=self.system_prompt,
                state_schema=self.state_schema,
                middleware=self.middleware,
                checkpointer=self.checkpointer,
                cache=self.cache,
                **agent_kwargs,
            )
        return self._agent

    async def ainvoke(
        self,
        query: str,
        thread_id: str = "session-1",
        config: Optional[dict[str, Any]] = None,
        trace_name: Optional[str] = None,
        user_id: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Asynchronously invokes the agent with a user query."""
        agent = self.get_agent()
        existing_cbs = (config or {}).get("callbacks") if isinstance(config, dict) else None
        if existing_cbs:
            agent_cfg = build_runnable_config(base_config=config, thread_id=thread_id)
            logger.info(f"Invoking {self.__class__.__name__} (thread_id='{thread_id}'): {query}")
            return await agent.ainvoke(
                {"messages": [HumanMessage(content=query)]},
                config=agent_cfg,
            )

        handler = make_langfuse_handler(
            session_id=thread_id,
            trace_name=trace_name or self.__class__.__name__,
            user_id=user_id,
            tags=tags,
        )
        agent_cfg = build_runnable_config(
            base_config=config,
            handler=handler,
            thread_id=thread_id,
        )
        logger.info(f"Invoking {self.__class__.__name__} (thread_id='{thread_id}'): {query}")
        try:
            return await agent.ainvoke(
                {"messages": [HumanMessage(content=query)]},
                config=agent_cfg,
            )
        finally:
            flush_langfuse(handler)

    def invoke(
        self,
        query: str,
        thread_id: str = "session-1",
        config: Optional[dict[str, Any]] = None,
        trace_name: Optional[str] = None,
        user_id: Optional[str] = None,
        tags: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Synchronously invokes the agent with a user query."""
        agent = self.get_agent()
        handler = make_langfuse_handler(
            session_id=thread_id,
            trace_name=trace_name or self.__class__.__name__,
            user_id=user_id,
            tags=tags,
        )
        agent_cfg = build_runnable_config(
            base_config=config,
            handler=handler,
            thread_id=thread_id,
        )
        logger.info(f"Invoking {self.__class__.__name__} (thread_id='{thread_id}'): {query}")
        try:
            return agent.invoke(
                {"messages": [HumanMessage(content=query)]},
                config=agent_cfg,
            )
        finally:
            flush_langfuse(handler)

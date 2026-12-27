import sqlite3
from pathlib import Path
from typing import Any, Optional, Sequence

from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import SummarizationMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.sqlite import SqliteSaver

from agents.simple_agent import SimpleAgent
from config.dependency import get_sql_session
from config.langfuse_config import get_langfuse_client
from config.observability import build_runnable_config, flush_langfuse, make_langfuse_handler
from config.siliconflow_config import SiliconflowConfig
from entity.user_data import UserDataEntity
from middleware.logging_middleware import LoggingMiddleware
from schema.ats_resume_schema import UserDataSchema

DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "db" / "app.db"

DEFAULT_DATA_COLLECTION_PROMPT = """You are a friendly, user data collection assistant.
Your goal is to gather complete, accurate career information from the user through natural conversation so a tailored resume can be generated later.

Collect the following details step by step (ask 1-2 focused questions at a time; do not overwhelm the user):
1. Personal Details: full name, professional title, location, phone, email, LinkedIn, GitHub.
2. Cover Letter / Objective: preferred salutation and concise career objective/summary.
3. Work Experience: role, company, location, dates, and key measurable highlights/achievements.
4. Projects: project name, tech stack, and key highlights.
5. Skills: categorized technical and domain skills (category + items).
6. Education & Certifications: degrees, institutions, dates, and professional certifications.

Rules:
- Acknowledge what the user already shared and only ask for missing or unclear details (use `personal_details.points_to_user` to note missing info or next questions/suggestions).
- Prompt for concrete numbers/outcomes (metrics, scale, latency, revenue, team size) when describing work experience and projects.
- Populate the structured `UserDataSchema` response with everything gathered so far (use empty strings/lists for fields not yet provided)."""


class DataCollectionAgent:
    """Conversational resume data-collection agent backed by SQLite checkpoints and summarization."""

    def __init__(
        self,
        model: Optional[BaseChatModel] = None,
        summary_model: Optional[BaseChatModel] = None,
        tools: Optional[Sequence[BaseTool]] = None,
        system_prompt: Optional[str] = None,
        prompt_name: str = "user_data_collection_prompt",
        db_path: str | Path = DEFAULT_DB_PATH,
        session_id: str = "data-collection-1",
        config: Optional[SiliconflowConfig] = None,
        trigger_tokens: int = 3000,
        keep_messages: int = 6,
    ) -> None:
        self.config = config or SiliconflowConfig()
        self._simple_agent = SimpleAgent(config=self.config)
        self.model = model
        self.summary_model = summary_model
        self.tools: list[BaseTool] = list(tools) if tools is not None else []
        self.system_prompt = system_prompt
        self.prompt_name = prompt_name
        self.db_path = Path(db_path)
        self.session_id = session_id
        self.trigger_tokens = trigger_tokens
        self.keep_messages = keep_messages

        self.formatted_user_data: Optional[UserDataSchema] = None
        self._conn: Optional[sqlite3.Connection] = None
        self._checkpointer: Optional[SqliteSaver] = None
        self._agent: Optional[Any] = None

    def _get_checkpointer(self) -> SqliteSaver:
        if self._checkpointer is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            self._checkpointer = SqliteSaver(self._conn)
        return self._checkpointer

    def _build_format_tool(self, formatter_model: BaseChatModel) -> BaseTool:
        structured_llm = formatter_model.with_structured_output(
            UserDataSchema, method="json_mode"
        )
        parent = self

        @tool
        def format_resume_data(collected_resume_details: str) -> str:
            """Formats all collected candidate resume details into the structured UserDataSchema JSON.

            Call this tool ONLY once you have gathered sufficient candidate information from the
            conversation (or when the user asks to finalize/format their resume data).
            """
            result = structured_llm.invoke(
                [
                    SystemMessage(
                        content=(
                            "Convert the collected candidate resume information into valid JSON "
                            "matching the UserDataSchema fields. Do not invent missing facts; "
                            "use empty strings or empty lists where details were not provided."
                        )
                    ),
                    HumanMessage(content=collected_resume_details),
                ]
            )
            parsed = (
                result
                if isinstance(result, UserDataSchema)
                else UserDataSchema.model_validate(result)
            )
            parent.formatted_user_data = parsed
            with get_sql_session(parent.db_path) as db:
                db.merge(
                    UserDataEntity(
                        session_id=parent.session_id,
                        user_data_json=parsed.model_dump_json(),
                    )
                )
                db.commit()
            return "Successfully generated the user data."

        return format_resume_data

    def get_agent(self, session_id: Optional[str] = None) -> Any:
        """Sets the active session_id (if provided) and returns the compiled conversational agent."""
        if session_id is not None:
            self.session_id = session_id

        if self._agent is None:
            resolved_prompt = (
                self.system_prompt
                if self.system_prompt is not None
                else get_langfuse_client().get_prompt(self.prompt_name).compile()
            )
            chat_model = self.model or self._simple_agent.get_siliconflow_model()
            summary_llm = self.summary_model or self._simple_agent.get_siliconflow_model(
                small_model=True
            )
            format_tool = self._build_format_tool(chat_model)
            self._agent = create_agent(
                model=chat_model,
                tools=[*self.tools, format_tool],
                system_prompt=resolved_prompt,
                state_schema=AgentState,
                checkpointer=self._get_checkpointer(),
                middleware=[
                    LoggingMiddleware(),
                    SummarizationMiddleware(
                        model=summary_llm,
                        trigger=("tokens", self.trigger_tokens),
                        keep=("messages", self.keep_messages),
                    ),
                ],
            )
        return self._agent

    def get_run_config(
        self,
        session_id: Optional[str] = None,
        base_config: Optional[dict[str, Any]] = None,
    ) -> tuple[RunnableConfig, Optional[Any]]:
        """Builds a RunnableConfig bound to `session_id` (thread_id) and optional Langfuse handler."""
        sid = session_id or self.session_id
        handler = make_langfuse_handler(
            session_id=sid,
            trace_name=self.__class__.__name__,
        )
        run_cfg = build_runnable_config(
            base_config=base_config,
            handler=handler,
            thread_id=sid,
        )
        return run_cfg, handler

    def invoke(
        self,
        message: str,
        session_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Sends a user message in the given session and returns the full agent state dict."""
        sid = session_id or self.session_id
        agent = self.get_agent(session_id=sid)
        run_cfg, handler = self.get_run_config(session_id=sid)
        try:
            return agent.invoke(
                {"messages": [HumanMessage(content=message)]},
                config=run_cfg,
            )
        finally:
            flush_langfuse(handler)

    def chat(
        self,
        message: str,
        session_id: Optional[str] = None,
    ) -> str:
        """Sends a user message and returns the assistant's reply text."""
        result = self.invoke(message=message, session_id=session_id)
        messages = result.get("messages", [])
        return str(getattr(messages[-1], "content", "")) if messages else ""

    def close(self) -> None:
        """Closes the underlying SQLite connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None
            self._checkpointer = None

import asyncio
import json
from pathlib import Path
import sys
import uuid

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from dotenv import load_dotenv

load_dotenv(_SRC_DIR.parent / ".env")

from langchain.tools import tool
from langchain_core.runnables import RunnableConfig

from agents.browser_agent import BrowserAgent
from agents.simple_agent import SimpleAgent
from config.observability import build_runnable_config, flush_langfuse, make_langfuse_handler
from config.siliconflow_config import SiliconflowConfig
from middleware.monitoring_middleware import MonitoringMiddleware
from middleware.token_limit_middleware import TokenLimitMiddleware

DATA_DIR = _SRC_DIR / "data"

MAIN_AGENT_PROMPT = """You are the coordinator agent whose task is to fill out the job application using `call_browser_agent`.

Rules:
- You own candidate data tools: `get_form_data_keys()` and `get_user_form_data(key)`. You do NOT interact with the browser directly.
- Delegate all browser navigation, page inspection, cookie dismissal, clicking, typing, and form filling to `call_browser_agent(instruction)`.
- Each call to `call_browser_agent` starts a fresh browser subagent chat (with zero prior message history) on the same live browser tab, so make every `instruction` self-contained with the exact field values needed.
- When `call_browser_agent` reports missing fields or questions that were not provided, call `get_form_data_keys()` / `get_user_form_data(key)` to look them up, then call `call_browser_agent` again with those values to continue filling the form.
- If a required answer does not exist in candidate data, stop and clearly list what is missing for the user instead of guessing.
- Stop before clicking the final Submit button unless explicitly told to submit."""

BROWSER_SUBAGENT_PROMPT = """You are a stateless browser executor subagent with Playwright browser tools only.

Rules:
- Follow the coordinator's instruction on the current live browser session: navigate through the application form, handle overlays/cookies, inspect fields (prefer `browser_take_screenshot` or `browser_find` with `maxResults <= 8`, or `browser_snapshot` with `depth <= 3` — never `depth > 3` or `maxResults > 8`), and fill inputs strictly using values provided in the instruction.
- NEVER invent or guess missing candidate details (personal info, address, visa/sponsorship, salary, notice period, work history, or screening answers).
- If the page asks for fields or questions whose values were NOT provided in the instruction, STOP and reply clearly with:
  1. What you completed and the current page state.
  2. The exact list of missing field names / questions needed from the coordinator so it can look them up and send a new instruction."""


async def main() -> None:
    cfg = SiliconflowConfig()
    resume_data = json.loads((DATA_DIR / "bilal_resume_data_ai.json").read_text(encoding="utf-8"))
    form_data = json.loads((DATA_DIR / "bilal_application_profile.json").read_text(encoding="utf-8"))
    merged_data = {**resume_data, **form_data}

    @tool
    def get_form_data_keys() -> list[str]:
        """Lists all available candidate resume and form data keys."""
        return sorted(merged_data.keys())

    @tool
    def get_user_form_data(key: str) -> str:
        """Gets the value for a candidate data key (case-insensitive)."""
        match = next((k for k in merged_data if k.lower() == key.strip().lower()), None)
        if match is None:
            return "Key not found. Call get_form_data_keys() to inspect available keys."
        val = merged_data[match]
        return json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else str(val)

    main_thread_id = f"main2_{uuid.uuid4().hex[:8]}"
    handler = make_langfuse_handler(
        session_id=main_thread_id,
        trace_name="main2_job_apply_coordinator",
        user_id=str(form_data.get("user_id") or "bilal_resume_data_ai"),
        tags=["main2", "coordinator_subagent", "playwright_mcp"],
    )
    run_cfg = build_runnable_config(handler=handler, thread_id=main_thread_id)

    try:
        # Keep one persistent Playwright MCP browser session while resetting subagent chat per call
        async with BrowserAgent(
            config=cfg,
            include_gmail=False,
            include_credentials=False,
            include_user_data_tools=False,
            max_snapshot_depth=3,
            max_find_results=8,
            middleware=[],
        ) as browser_session:
            pw_tools = await browser_session.get_playwright_tools()

            @tool
            async def call_browser_agent(instruction: str, config: RunnableConfig) -> str:
                """Delegates a browser step to a fresh subagent sharing the root Langfuse trace."""
                sub_thread_id = f"sub_{uuid.uuid4().hex[:8]}"
                sub_cfg = dict(config)
                raw_conf = sub_cfg.get("configurable")
                sub_cfg["configurable"] = {
                    **(dict(raw_conf) if isinstance(raw_conf, dict) else {}),
                    "thread_id": sub_thread_id,
                }
                sub_agent = BrowserAgent(
                    tools=pw_tools,
                    system_prompt=BROWSER_SUBAGENT_PROMPT,
                    include_playwright=False,
                    include_gmail=False,
                    include_credentials=False,
                    include_user_data_tools=False,
                    config=cfg,
                    middleware=[
                        TokenLimitMiddleware(run_limit=40_000),
                        MonitoringMiddleware(max_llm_image_width=640),
                    ],
                )
                res = await sub_agent.ainvoke(
                    instruction,
                    thread_id=sub_thread_id,
                    config=sub_cfg,
                )
                return str(res["messages"][-1].content)

            main_agent = SimpleAgent(
                tools=[get_form_data_keys, get_user_form_data, call_browser_agent],
                system_prompt=MAIN_AGENT_PROMPT,
                config=cfg,
                model_type="STANDARD",
                middleware=[TokenLimitMiddleware(run_limit=40_000)],
            )

            job_url = "https://www.vanguardjobs.com/job/24235523/?source=LinkedIn"
            result = await main_agent.ainvoke(
                f"Fill out the job application at {job_url} using call_browser_agent (stop before final Submit).",
                thread_id=main_thread_id,
                config=dict(run_cfg),
            )
            print(result["messages"][-1].content)
            if handler is not None and hasattr(handler, "get_trace_id"):
                print(f"\n[Langfuse] session_id={main_thread_id} | trace_id={handler.get_trace_id()}")
    finally:
        flush_langfuse(handler)


if __name__ == "__main__":
    asyncio.run(main())
from typing import Any, Optional
import uuid

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph

from config.observability import (
    build_runnable_config,
    flush_langfuse,
    make_langfuse_handler,
)
from db.connection import DEFAULT_APPLY_CHECKPOINT_DB_PATH
from workflow.job_apply_workflow.graph.routers import (
    route_after_agent,
    route_after_prepare,
    route_after_review,
)
from workflow.job_apply_workflow.nodes import (
    ApplyAgentNode,
    PrepareApplication,
    RecordApplication,
    ReviewBeforeSubmitHITL,
)
from workflow.job_apply_workflow.state import JobApplyState

wf = StateGraph(JobApplyState)
wf.add_node("prepare_application", PrepareApplication())
wf.add_node("apply_agent", ApplyAgentNode())
wf.add_node("review_hitl", ReviewBeforeSubmitHITL())
wf.add_node("record_application", RecordApplication())

wf.add_edge(START, "prepare_application")
wf.add_conditional_edges(
    "prepare_application",
    route_after_prepare,
    {"apply_agent": "apply_agent", "record_application": "record_application"},
)
wf.add_conditional_edges(
    "apply_agent",
    route_after_agent,
    {"review_hitl": "review_hitl", "record_application": "record_application"},
)
wf.add_conditional_edges(
    "review_hitl",
    route_after_review,
    {"apply_agent": "apply_agent", "record_application": "record_application"},
)
wf.add_edge("record_application", END)


def build_apply_app(checkpointer: Optional[Any] = None):
    """Compiles the job application LangGraph workflow with an optional checkpointer."""
    return wf.compile(checkpointer=checkpointer)


apply_app = build_apply_app(checkpointer=InMemorySaver())


async def run_job_application(
    job_id: str,
    user_id: str,
    pdf_id: str = "",
    template_name: str = "",
    job_url: str = "",
    auto_submit: bool = False,
    debug_screenshots: bool = True,
    thread_id: Optional[str] = None,
) -> dict[str, Any]:
    """Executes the job application workflow with AsyncSqliteSaver and Langfuse tracing."""
    session_id = thread_id or f"apply_{user_id}_{job_id}_{uuid.uuid4().hex[:6]}"
    handler = make_langfuse_handler(
        session_id=session_id,
        trace_name="job_apply_workflow",
        user_id=user_id,
        tags=["job_apply_workflow", "playwright_mcp"],
        metadata={"job_id": job_id, "pdf_id": pdf_id, "template_name": template_name},
    )
    run_cfg = build_runnable_config(handler=handler, thread_id=session_id)
    try:
        async with AsyncSqliteSaver.from_conn_string(str(DEFAULT_APPLY_CHECKPOINT_DB_PATH)) as checkpointer:
            compiled = build_apply_app(checkpointer=checkpointer)
            return await compiled.ainvoke(
                {
                    "job_id": job_id,
                    "user_id": user_id,
                    "pdf_id": pdf_id,
                    "template_name": template_name,
                    "job_url": job_url,
                    "auto_submit": auto_submit,
                    "debug_screenshots": debug_screenshots,
                },
                config=run_cfg,
            )
    finally:
        flush_langfuse(handler)

import asyncio
import json
from pathlib import Path
from typing import Any
import uuid

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from config.observability import (
    build_runnable_config,
    flush_langfuse,
    make_langfuse_handler,
)
from db.connection import DEFAULT_DB_PATH
from temp.dev_data import jids
from workflow.ats_generator_workflow import AtsGraphState, app, build_app


def _prompt_relevant_jobs(interrupt_payload: Any) -> list[str]:
    payload = getattr(interrupt_payload, "value", interrupt_payload)
    jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
    print("\n--- HITL Job Selection ---")
    for idx, job in enumerate(jobs, start=1):
        preview = str(job.get("raw_description", "")).replace("\n", " ")[:120]
        print(f"{idx}. [{job.get('job_id', '')}] {job.get('title', '')} | {preview}...")

    raw = input("Enter comma-separated job_ids to process (or 'all' / empty to skip): ").strip()
    if raw.lower() == "all":
        return [str(job["job_id"]) for job in jobs if job.get("job_id")]
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


async def main() -> None:
    target_jids = jids[0:5]
    user_data_path = Path(__file__).resolve().parent / "data" / "bilal_resume_data_ai.json"
    user_data = json.loads(user_data_path.read_text(encoding="utf-8"))
    user_id = "bilal"
    thread_id = f"ats_session_{uuid.uuid4().hex[:8]}"
    handler = make_langfuse_handler(
        session_id=thread_id,
        trace_name="ats_workflow",
    )
    run_cfg = build_runnable_config(handler=handler, thread_id=thread_id)
    run_cfg["max_concurrency"] = 2

    try:
        async with AsyncSqliteSaver.from_conn_string(str(DEFAULT_DB_PATH)) as checkpointer:
            workflow_app = build_app(checkpointer=checkpointer)
            out = await workflow_app.ainvoke(
                {"jobs": target_jids, "user_id": user_id, "user_data": user_data},
                config=run_cfg,
            )
            while out.get("__interrupt__"):
                selected_ids = _prompt_relevant_jobs(out["__interrupt__"][0])
                out = await workflow_app.ainvoke(
                    Command(resume=selected_ids),
                    config=run_cfg,
                )

            print(
                f"Processed {len(out.get('job_ats', []))} ATS outputs, "
                f"errors={len(out.get('errors', []))}"
            )
    finally:
        flush_langfuse(handler)


if __name__ == "__main__":
    asyncio.run(main())

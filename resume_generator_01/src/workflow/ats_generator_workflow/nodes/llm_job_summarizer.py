import json
from typing import Any

from langchain.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from agents.simple_agent import SimpleAgent
from config.dependency import get_sql_session
from config.langfuse_config import get_langfuse_client
from config.observability import _ensure_langchain_v1_compat, build_runnable_config
from entity.jobs import JobDescription, JobSummaryEntity
from workflow.ats_generator_workflow.nodes.decorators import handle_errors
from workflow.ats_generator_workflow.state import AtsWorkerState, JobSummary
from langfuse.decorators import observe, langfuse_context


class LLM_Job_Summarizer:
    """Summarizes a job description into structured fields with SQLite caching."""

    def __init__(self) -> None:
        self.prompt: Any = None
        self.llm: Any = None

    def _ensure_ready(self) -> None:
        if self.prompt is None or self.llm is None:
            lf = get_langfuse_client()
            self.prompt = lf.get_prompt("jd_summarizer_prompt")
            self.llm = (
                SimpleAgent()
                .get_siliconflow_model(small_model=False)
                .with_structured_output(JobSummary, method="json_mode")
            )

    @handle_errors
    @observe(name="JD_Summarization_Node")
    async def __call__(self, state: AtsWorkerState, config: RunnableConfig) -> dict[str, Any]:
        if state.status == "ERROR":
            return {}
        langfuse_context.update_current_trace(
            name="JD Summarization Trace",
            session_id=state.job_id,
            tags=["jd summarize", "job description"]
        )
        job_id = state.job_id
        job_desc = state.job_desc

        with get_sql_session() as db:
            if not job_desc:
                jd_row = db.get(JobDescription, job_id)
                if jd_row is not None and jd_row.raw_description:
                    job_desc = jd_row.raw_description
            cached = db.get(JobSummaryEntity, job_id)
            if cached is not None:
                summary_dict = json.loads(cached.summary_json)
                return {
                    "job_desc": job_desc,
                    "job_summary": [{"job_id": job_id, **summary_dict}],
                }

        if not job_desc:
            raise ValueError("Missing job_desc")

        self._ensure_ready()
        assert self.prompt is not None and self.llm is not None
        system_text = self.prompt.compile(job_description=job_desc)
        _ensure_langchain_v1_compat()
        lf_handler = langfuse_context.get_current_langchain_handler()
        llm_cfg = build_runnable_config(base_config=config, handler=lf_handler)
        result = await self.llm.ainvoke(
            [
                SystemMessage(content=system_text),
                HumanMessage(content="Extract the structured job details."),
            ],
            config=llm_cfg,
        )
        summary_dict = (
            result.model_dump() if isinstance(result, BaseModel) else dict(result)
        )
        if not summary_dict.get("short_description"):
            raise ValueError("Empty summary returned by LLM")

        with get_sql_session() as db:
            db.merge(
                JobSummaryEntity(
                    job_id=job_id,
                    summary_json=json.dumps(summary_dict),
                )
            )
            db.commit()

        return {
            "job_desc": job_desc,
            "job_summary": [{"job_id": job_id, **summary_dict}],
        }

import json
import logging
from typing import Any

from langchain.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel

from agents.simple_agent import SimpleAgent
from config.dependency import get_sql_session
from config.langfuse_config import get_langfuse_client
from config.observability import log_langfuse_event
from entity.jobs import JobDescription, UserResumeATSEntity
from schema.ats_resume_schema import UserDataSchema
from service.auth_service import resolve_profile_owner_id
from workflow.ats_generator_workflow.nodes.decorators import handle_errors
from workflow.ats_generator_workflow.state import AtsWorkerState

logger = logging.getLogger(__name__)


class Ats_Generator:
    """Generates tailored ATS resume JSON per job and caches it in SQLite."""

    def __init__(self) -> None:
        self.prompt: Any = None
        self.llm: Any = None

    def _ensure_ready(self) -> None:
        if self.prompt is None or self.llm is None:
            lf = get_langfuse_client()
            self.prompt = lf.get_prompt("ats_generation_prompt")
            self.llm = (
                SimpleAgent()
                .get_siliconflow_model(small_model=False)
                .with_structured_output(UserDataSchema, method="json_schema", strict=True)
            )

    @staticmethod
    def _normalize_ats_response(resp: Any) -> dict[str, Any]:
        if isinstance(resp, UserDataSchema):
            return resp.model_dump()
        if isinstance(resp, dict):
            if "parsed" in resp and resp["parsed"] is not None:
                parsed = resp["parsed"]
                return (
                    parsed.model_dump()
                    if isinstance(parsed, BaseModel)
                    else UserDataSchema.model_validate(parsed).model_dump()
                )
            return UserDataSchema.model_validate(resp).model_dump()
        content = getattr(resp, "content", None)
        if content is not None:
            resp = str(content).strip()
        elif isinstance(resp, BaseModel):
            return resp.model_dump()
        if isinstance(resp, bytes):
            resp = resp.decode("utf-8")
        if isinstance(resp, str):
            text = resp.strip()
            if text.startswith("```"):
                lines = text.splitlines()
                if lines and lines[0].startswith("```"):
                    lines = lines[1:]
                if lines and lines[-1].strip() == "```":
                    lines = lines[:-1]
                text = "\n".join(lines).strip()
            return UserDataSchema.model_validate_json(text).model_dump()
        raise TypeError(f"Unsupported ATS LLM response type: {type(resp).__name__}")

    @handle_errors
    async def __call__(self, state: AtsWorkerState, config: RunnableConfig) -> dict[str, Any]:
        if state.status == "ERROR":
            return {}
        job_desc = state.job_desc
        job_id = state.job_id
        user_data = state.user_data
        user_id = state.user_id

        with get_sql_session() as db:
            record = (
                db.query(UserResumeATSEntity)
                .filter(
                    UserResumeATSEntity.job_id == job_id,
                    UserResumeATSEntity.user_id == user_id,
                )
                .first()
            )
            if record is not None:
                return {
                    "ats_record_id": record.id,
                    "ats_json": record.ats_json,
                    "job_ats": [{"job_id": job_id, "ats_record_id": record.id, **record.ats_json}],
                }
            if not job_desc:
                jd_row = db.get(JobDescription, job_id)
                if jd_row is not None and jd_row.raw_description:
                    job_desc = jd_row.raw_description

        if not job_desc:
            raise ValueError("Job Description is missing")

        if not user_data:
            raise ValueError("User Data not provided!!")

        self._ensure_ready()
        assert self.prompt is not None and self.llm is not None
        system_text = self.prompt.compile()
        payload = json.dumps({"user_data": user_data, "job_description": job_desc})
        resp = await self.llm.ainvoke(
            [
                SystemMessage(content=system_text),
                HumanMessage(content=payload),
            ],
            config=config,
        )

        resp_preview = resp.model_dump() if isinstance(resp, BaseModel) else repr(resp)
        logger.info("[ATS_Generator][%s] resp type=%s value=%s", job_id, type(resp).__name__, resp_preview)
        print(f"[ATS_Generator][{job_id}] resp type={type(resp).__name__}: {resp_preview}")
        log_langfuse_event(
            "ats_generator_resp",
            metadata={
                "job_id": job_id,
                "user_id": user_id,
                "resp_type": type(resp).__name__,
                "resp": resp_preview,
            },
        )

        user_resume_ats = self._normalize_ats_response(resp)
        if not user_resume_ats:
            raise ValueError("Ats Not Generated")

        with get_sql_session() as db:
            owner_user_id = resolve_profile_owner_id(db, user_id)
            merged = db.merge(
                UserResumeATSEntity(
                    job_id=job_id,
                    user_id=user_id,
                    owner_user_id=owner_user_id,
                    ats_json=user_resume_ats,
                    ref_user_data=user_data,
                )
            )
            db.commit()
            ats_record_id = merged.id

        return {
            "ats_record_id": ats_record_id,
            "ats_json": user_resume_ats,
            "job_ats": [{"job_id": job_id, "ats_record_id": ats_record_id, **user_resume_ats}],
        }

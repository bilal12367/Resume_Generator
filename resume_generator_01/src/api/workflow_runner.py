import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Optional
import uuid

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from config.dependency import get_sql_session
from config.observability import (
    build_runnable_config,
    flush_langfuse,
    make_langfuse_handler,
)
from db.connection import DEFAULT_APPLY_CHECKPOINT_DB_PATH
from entity.jobs import GeneratedResumePDFEntity, JobDescription
from workflow.ats_generator_workflow import build_app

logger = logging.getLogger("api.workflow_runner")

_STAGE_LABELS = {
    "queued": "Queued",
    "fetching_jd": "Fetching Job Description",
    "fetched": "Description Ready",
    "awaiting_hitl": "Awaiting Selection",
    "llm_summarizer": "Summarizing Job Description",
    "ats_generation": "Generating ATS Resume JSON",
    "resume_generator": "Rendering 4 PDF Templates",
    "completed": "Completed",
    "skipped": "Skipped (Not Selected)",
    "failed": "Failed",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_job_id(payload: Any) -> Optional[str]:
    if isinstance(payload, dict):
        jid = payload.get("job_id")
        return str(jid) if jid else None
    jid = getattr(payload, "job_id", None)
    return str(jid) if jid else None


class _RunProgressCallback(BaseCallbackHandler):
    """Updates per-job stage in memory as LangGraph worker nodes start/finish."""

    def __init__(self, run_record: dict[str, Any]) -> None:
        self.run_record = run_record

    def on_chain_start(
        self,
        serialized: Optional[dict[str, Any]],
        inputs: Any,
        *,
        run_id: Any,
        parent_run_id: Any = None,
        tags: Optional[list[str]] = None,
        metadata: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> None:
        node = (metadata or {}).get("langgraph_node")
        if node == "process_job_ids":
            for job_state in self.run_record["jobs"].values():
                if job_state["stage"] == "queued":
                    job_state["stage"] = "fetching_jd"
                    job_state["label"] = _STAGE_LABELS["fetching_jd"]
                    job_state["updated_at"] = _now_iso()
            return

        if node in ("llm_summarizer", "ats_generation", "resume_generator"):
            jid = _extract_job_id(inputs)
            if jid and jid in self.run_record["jobs"]:
                status_val = getattr(inputs, "status", None) or (
                    inputs.get("status") if isinstance(inputs, dict) else None
                )
                if status_val == "ERROR":
                    return
                job_state = self.run_record["jobs"][jid]
                if job_state["stage"] not in ("failed", "completed", "skipped"):
                    job_state["stage"] = node
                    job_state["label"] = _STAGE_LABELS[node]
                    job_state["updated_at"] = _now_iso()


class WorkflowRunManager:
    """In-memory orchestrator running `ats_generator_workflow` asynchronously per UI request."""

    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    def start_run(
        self,
        profile_name: str,
        user_data: dict[str, Any],
        job_ids: list[str],
        auto_confirm_hitl: bool = True,
        max_concurrency: int = 2,
        owner_user_id: Optional[str] = None,
    ) -> dict[str, Any]:
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        clean_ids = [j.strip() for j in job_ids if j.strip()]
        # Deduplicate while preserving order
        seen: set[str] = set()
        ordered_ids: list[str] = []
        for jid in clean_ids:
            if jid not in seen:
                seen.add(jid)
                ordered_ids.append(jid)

        # Pre-populate any saved JobDescription metadata (including manual jobs)
        saved_by_id: dict[str, JobDescription] = {}
        if ordered_ids:
            with get_sql_session() as db:
                saved_by_id = {
                    jd.job_id: jd
                    for jd in db.query(JobDescription).filter(JobDescription.job_id.in_(ordered_ids)).all()
                }

        record: dict[str, Any] = {
            "run_id": run_id,
            "thread_id": f"ui_{run_id}",
            "owner_user_id": owner_user_id,
            "profile_name": profile_name,
            "user_data": user_data,
            "job_ids": ordered_ids,
            "auto_confirm_hitl": auto_confirm_hitl,
            "max_concurrency": max(1, min(max_concurrency, 5)),
            "status": "running",
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
            "hitl_candidates": [],
            "errors": [],
            "jobs": {
                jid: {
                    "job_id": jid,
                    "title": saved_by_id[jid].title if jid in saved_by_id else "",
                    "company_name": saved_by_id[jid].company_name if jid in saved_by_id else "",
                    "job_url": (
                        saved_by_id[jid].job_url
                        if jid in saved_by_id
                        else (f"https://www.linkedin.com/jobs/view/{jid}/" if jid.isdigit() else "")
                    ),
                    "stage": "queued",
                    "label": _STAGE_LABELS["queued"],
                    "error": None,
                    "ats_record_id": None,
                    "pdfs": [],
                    "updated_at": _now_iso(),
                }
                for jid in ordered_ids
            },
        }
        self.runs[run_id] = record
        task = asyncio.create_task(self._execute(run_id, initial_input={
            "jobs": ordered_ids,
            "user_id": profile_name,
            "user_data": user_data,
        }))
        self._tasks[run_id] = task
        return self.serialize_run(run_id)

    def resume_run(
        self,
        run_id: str,
        selected_job_ids: list[str],
        owner_user_id: Optional[str] = None,
    ) -> dict[str, Any]:
        record = self.runs.get(run_id)
        if not record or (owner_user_id is not None and record.get("owner_user_id") != owner_user_id):
            raise KeyError(f"Run {run_id} not found")
        if record["status"] != "awaiting_hitl":
            raise ValueError(f"Run {run_id} is not awaiting HITL (status={record['status']})")

        selected_set = {j.strip() for j in selected_job_ids if j.strip()}
        for jid, jstate in record["jobs"].items():
            if jid in selected_set:
                if jstate["stage"] == "awaiting_hitl":
                    jstate["stage"] = "fetched"
                    jstate["label"] = _STAGE_LABELS["fetched"]
            elif jstate["stage"] in ("awaiting_hitl", "fetched", "queued"):
                jstate["stage"] = "skipped"
                jstate["label"] = _STAGE_LABELS["skipped"]
            jstate["updated_at"] = _now_iso()

        record["status"] = "running"
        record["hitl_candidates"] = []
        record["updated_at"] = _now_iso()
        task = asyncio.create_task(
            self._execute(run_id, initial_input=Command(resume=list(selected_set)))
        )
        self._tasks[run_id] = task
        return self.serialize_run(run_id)

    def _apply_stream_update(self, record: dict[str, Any], chunk: Any) -> Optional[list[dict[str, Any]]]:
        if isinstance(chunk, tuple) and len(chunk) == 2:
            _, data = chunk
        else:
            data = chunk
        if not isinstance(data, dict):
            return None

        if "__interrupt__" in data:
            interrupts = data["__interrupt__"]
            if interrupts:
                val = getattr(interrupts[0], "value", interrupts[0])
                if isinstance(val, dict):
                    return val.get("jobs", [])
            return []

        for node_name, node_out in data.items():
            if not isinstance(node_out, dict):
                continue

            if node_name == "process_job_ids":
                for jd in node_out.get("job_descs", []):
                    jid = str(jd.get("job_id", ""))
                    if jid in record["jobs"]:
                        record["jobs"][jid]["title"] = jd.get("title", "")
                        record["jobs"][jid]["company_name"] = jd.get("company_name", "")
                        if jd.get("job_url"):
                            record["jobs"][jid]["job_url"] = jd["job_url"]
                        record["jobs"][jid]["stage"] = "fetched"
                        record["jobs"][jid]["label"] = _STAGE_LABELS["fetched"]
                        record["jobs"][jid]["updated_at"] = _now_iso()

            for err in node_out.get("errors", []):
                jid = str(err.get("job_id", ""))
                msg = str(err.get("error", "Unknown error"))
                record["errors"].append(err)
                if jid in record["jobs"]:
                    record["jobs"][jid]["stage"] = "failed"
                    record["jobs"][jid]["label"] = _STAGE_LABELS["failed"]
                    record["jobs"][jid]["error"] = msg
                    record["jobs"][jid]["updated_at"] = _now_iso()

            for ats_item in node_out.get("job_ats", []):
                jid = str(ats_item.get("job_id", ""))
                if jid in record["jobs"] and ats_item.get("ats_record_id"):
                    record["jobs"][jid]["ats_record_id"] = ats_item["ats_record_id"]

            if node_name == "resume_generator":
                pdfs = node_out.get("pdf_metadata", [])
                by_jid: dict[str, list[dict[str, Any]]] = {}
                for pdf in pdfs:
                    by_jid.setdefault(str(pdf.get("job_id", "")), []).append(pdf)
                for jid, pdf_list in by_jid.items():
                    if jid in record["jobs"]:
                        record["jobs"][jid]["pdfs"] = pdf_list
                        record["jobs"][jid]["stage"] = "completed"
                        record["jobs"][jid]["label"] = _STAGE_LABELS["completed"]
                        record["jobs"][jid]["updated_at"] = _now_iso()

        record["updated_at"] = _now_iso()
        return None

    async def _execute(self, run_id: str, initial_input: Any) -> None:
        record = self.runs[run_id]
        handler = make_langfuse_handler(
            session_id=record["thread_id"],
            trace_name="ats_workflow_ui",
            user_id=record["profile_name"],
        )
        progress_cb = _RunProgressCallback(record)
        run_cfg = build_runnable_config(handler=handler, thread_id=record["thread_id"])
        run_cfg = build_runnable_config(base_config=run_cfg, handler=progress_cb)
        run_cfg["max_concurrency"] = record["max_concurrency"]

        try:
            async with AsyncSqliteSaver.from_conn_string(str(DEFAULT_APPLY_CHECKPOINT_DB_PATH)) as checkpointer:
                workflow_app = build_app(checkpointer=checkpointer)
                current_input = initial_input
                while True:
                    hitl_jobs: Optional[list[dict[str, Any]]] = None
                    async for chunk in workflow_app.astream(
                        current_input,
                        config=run_cfg,
                        subgraphs=True,
                        stream_mode="updates",
                    ):
                        maybe_hitl = self._apply_stream_update(record, chunk)
                        if maybe_hitl is not None:
                            hitl_jobs = maybe_hitl

                    if hitl_jobs is None:
                        break

                    if record["auto_confirm_hitl"]:
                        selected = [str(j.get("job_id", "")) for j in hitl_jobs if j.get("job_id")]
                        current_input = Command(resume=selected)
                        continue

                    record["status"] = "awaiting_hitl"
                    record["hitl_candidates"] = hitl_jobs
                    for j in hitl_jobs:
                        jid = str(j.get("job_id", ""))
                        if jid in record["jobs"] and record["jobs"][jid]["stage"] != "failed":
                            record["jobs"][jid]["stage"] = "awaiting_hitl"
                            record["jobs"][jid]["label"] = _STAGE_LABELS["awaiting_hitl"]
                            record["jobs"][jid]["updated_at"] = _now_iso()
                    record["updated_at"] = _now_iso()
                    return

            # Backfill PDFs from DB if any completed job wasn't populated via chunk
            with get_sql_session() as db:
                for jid, jstate in record["jobs"].items():
                    if jstate["stage"] not in ("failed", "skipped") and not jstate["pdfs"]:
                        pdf_q = db.query(GeneratedResumePDFEntity).filter(
                            GeneratedResumePDFEntity.job_id == jid,
                            GeneratedResumePDFEntity.user_id == record["profile_name"],
                        )
                        if record.get("owner_user_id") is not None:
                            pdf_q = pdf_q.filter(
                                GeneratedResumePDFEntity.owner_user_id == record["owner_user_id"]
                            )
                        rows = pdf_q.all()
                        if rows:
                            jstate["pdfs"] = [
                                {
                                    "id": r.id,
                                    "job_id": r.job_id,
                                    "user_id": r.user_id,
                                    "ats_record_id": r.ats_record_id,
                                    "template_name": r.template_name,
                                    "file_name": r.file_name,
                                    "pdf_path": r.pdf_path,
                                    "created_at": r.created_at.isoformat(),
                                }
                                for r in rows
                            ]
                            jstate["ats_record_id"] = jstate["ats_record_id"] or rows[0].ats_record_id
                            jstate["stage"] = "completed"
                            jstate["label"] = _STAGE_LABELS["completed"]

            any_failed = any(j["stage"] == "failed" for j in record["jobs"].values())
            any_completed = any(j["stage"] == "completed" for j in record["jobs"].values())
            if any_failed and not any_completed:
                record["status"] = "failed"
            elif any_failed:
                record["status"] = "completed_with_errors"
            else:
                record["status"] = "completed"
        except Exception as exc:
            logger.exception("Workflow run %s failed unexpectedly", run_id)
            record["status"] = "failed"
            record["errors"].append({"job_id": "batch", "node": "workflow", "error": str(exc)})
            for jstate in record["jobs"].values():
                if jstate["stage"] not in ("completed", "failed", "skipped"):
                    jstate["stage"] = "failed"
                    jstate["label"] = _STAGE_LABELS["failed"]
                    jstate["error"] = str(exc)
        finally:
            record["updated_at"] = _now_iso()
            flush_langfuse(handler)

    def serialize_run(self, run_id: str, owner_user_id: Optional[str] = None) -> dict[str, Any]:
        record = self.runs.get(run_id)
        if not record or (owner_user_id is not None and record.get("owner_user_id") != owner_user_id):
            raise KeyError(f"Run {run_id} not found")
        return {
            "run_id": record["run_id"],
            "thread_id": record["thread_id"],
            "profile_name": record["profile_name"],
            "job_ids": record["job_ids"],
            "auto_confirm_hitl": record["auto_confirm_hitl"],
            "status": record["status"],
            "created_at": record["created_at"],
            "updated_at": record["updated_at"],
            "hitl_candidates": record["hitl_candidates"],
            "errors": record["errors"],
            "jobs": [record["jobs"][jid] for jid in record["job_ids"] if jid in record["jobs"]],
        }

    def list_runs(self, owner_user_id: Optional[str] = None) -> list[dict[str, Any]]:
        return sorted(
            (
                self.serialize_run(rid)
                for rid, rec in self.runs.items()
                if owner_user_id is None or rec.get("owner_user_id") == owner_user_id
            ),
            key=lambda r: r["created_at"],
            reverse=True,
        )


run_manager = WorkflowRunManager()

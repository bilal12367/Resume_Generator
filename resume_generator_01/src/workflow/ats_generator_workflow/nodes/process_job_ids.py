import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
from typing import Any, Optional

from langchain_core.runnables import RunnableConfig

from config.dependency import get_sql_session
from config.observability import log_langfuse_event
from entity.jobs import JobDescription
from service.linkedin_service import LinkedInService
from workflow.ats_generator_workflow.nodes.decorators import handle_errors
from workflow.ats_generator_workflow.state import AtsGraphState

logger = logging.getLogger(__name__)


async def _fetch_with_fresh_service(job_id: str, timeout: float) -> dict[str, Any]:
    svc = LinkedInService()
    try:
        return await asyncio.wait_for(
            svc.get_job_description(job_id),
            timeout=timeout,
        )
    finally:
        await svc.close()


def _fetch_job_in_thread(
    job_id: str,
    timeout: float,
) -> tuple[str, Optional[dict[str, Any]], Optional[Exception]]:
    """Runs one isolated LinkedInService + Playwright session on a worker thread."""
    try:
        job_desc = asyncio.run(_fetch_with_fresh_service(job_id, timeout))
        return job_id, job_desc, None
    except Exception as exc:
        return job_id, None, exc


class ProcessJobIds:
    """Fetches or loads cached job descriptions concurrently across threads."""

    def __init__(self, max_workers: int = 4, fetch_timeout: float = 25.0) -> None:
        self.max_workers = max_workers
        self.fetch_timeout = fetch_timeout

    @handle_errors
    async def __call__(self, state: AtsGraphState, config: RunnableConfig) -> dict[str, Any]:
        job_ids = [str(jid) for jid in state.jobs]
        if not job_ids:
            return {"job_descs": [], "errors": []}

        fetched_by_id: dict[str, dict[str, Any]] = {}
        missing_ids: list[str] = []

        with get_sql_session() as db:
            for job_id in job_ids:
                cached_jd = db.get(JobDescription, job_id)
                if cached_jd is not None and cached_jd.raw_description:
                    fetched_by_id[job_id] = {
                        "job_id": cached_jd.job_id,
                        "title": cached_jd.title,
                        "company_name": cached_jd.company_name,
                        "raw_description": cached_jd.raw_description,
                    }
                else:
                    missing_ids.append(job_id)

        errors: list[dict[str, Any]] = []
        if missing_ids:
            worker_count = max(1, min(self.max_workers, len(missing_ids)))

            def _run_thread_pool() -> list[tuple[str, Optional[dict[str, Any]], Optional[Exception]]]:
                with ThreadPoolExecutor(max_workers=worker_count) as executor:
                    return list(
                        executor.map(
                            lambda jid: _fetch_job_in_thread(jid, self.fetch_timeout),
                            missing_ids,
                        )
                    )

            results = await asyncio.to_thread(_run_thread_pool)

            with get_sql_session() as db:
                for job_id, job_desc, exc in results:
                    if exc is not None or job_desc is None:
                        reason = (
                            f"{type(exc).__name__}: {exc}"
                            if exc is not None and str(exc)
                            else (type(exc).__name__ if exc is not None else "Empty response")
                        )
                        logger.warning("Failed to fetch job_id=%s: %s", job_id, reason)
                        err_entry = {
                            "job_id": job_id,
                            "node": "ProcessJobIds.__call__",
                            "error": reason,
                        }
                        errors.append(err_entry)
                        log_langfuse_event(
                            "node_error",
                            metadata=err_entry,
                            level="ERROR",
                            status_message=reason,
                            config=config,
                        )
                        continue

                    db.merge(JobDescription(**job_desc))
                    fetched_by_id[job_id] = job_desc
                db.commit()

        ordered_descs = [fetched_by_id[jid] for jid in job_ids if jid in fetched_by_id]
        return {
            "job_descs": ordered_descs,
            "errors": errors,
        }

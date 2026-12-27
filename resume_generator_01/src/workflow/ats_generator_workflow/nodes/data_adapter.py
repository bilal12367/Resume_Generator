from typing import Any

from workflow.ats_generator_workflow.nodes.decorators import handle_errors
from workflow.ats_generator_workflow.state import AtsGraphState


class DataAdapter:
    """Normalizes incoming jobs list into job_id strings for job_pipeline."""

    @handle_errors
    def __call__(self, state: AtsGraphState) -> dict[str, Any]:
        jobs = state.jobs
        jids: list[str] = []
        if not isinstance(jobs, list) or len(jobs) == 0:
            raise ValueError("Invalid graph call, can't fetch descriptions if jobs aren't fetched")
        if isinstance(jobs[0], dict):
            jids = [j["job_id"] for job in jobs for j in job["jobs"]]
        elif isinstance(jobs[0], str):
            jids = jobs

        return {"jobs": jids}

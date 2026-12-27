from typing import Any

from langgraph.types import interrupt

from workflow.ats_generator_workflow.nodes.decorators import handle_errors
from workflow.ats_generator_workflow.state import AtsGraphState


def _parse_selected_job_ids(selection: Any) -> set[str]:
    """Normalizes HITL selection payloads into a set of job_id strings."""
    if isinstance(selection, dict):
        for key in ("selected_job_ids", "job_ids", "jobs"):
            if key in selection:
                selection = selection[key]
                break

    if not isinstance(selection, list):
        raise ValueError(f"Expected list or dict selection from HITL, got {type(selection).__name__}")

    selected_ids: set[str] = set()
    for item in selection:
        if isinstance(item, dict):
            jid = item.get("job_id")
            if jid is not None and str(jid).strip():
                selected_ids.add(str(jid).strip())
        elif item is not None and str(item).strip():
            selected_ids.add(str(item).strip())
    return selected_ids


class SelectRelevantJobs:
    """Pauses via HITL so the user can choose which fetched jobs to process."""

    @handle_errors
    async def __call__(self, state: AtsGraphState) -> dict[str, Any]:
        candidates = [
            {
                "job_id": jd.get("job_id", ""),
                "title": jd.get("title", ""),
                "raw_description": jd.get("raw_description", ""),
            }
            for jd in state.job_descs
        ]
        if not candidates:
            return {"selected_job_descs": [], "jobs": []}

        selection = interrupt(
            {
                "message": "Select relevant job_ids to generate ATS resumes for.",
                "jobs": candidates,
            }
        )
        selected_ids = _parse_selected_job_ids(selection)
        filtered = [jd for jd in state.job_descs if jd.get("job_id", "") in selected_ids]
        return {
            "selected_job_descs": filtered,
            "jobs": [jd.get("job_id", "") for jd in filtered],
        }

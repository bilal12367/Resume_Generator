from langgraph.graph import END
from langgraph.types import Send

from workflow.ats_generator_workflow.state import (
    AtsGraphState,
    AtsWorkerInput,
    JobPipelineState,
)


def fanout_job_ids(state: JobPipelineState) -> list[Send]:
    """Fans out one `job_worker` branch per selected job description."""
    return [
        Send(
            "job_worker",
            AtsWorkerInput(
                job_id=jd.get("job_id", ""),
                job_desc=jd.get("raw_description", ""),
                user_id=state.user_id,
                user_data=state.user_data,
            ),
        )
        for jd in state.selected_job_descs
    ]


def route_after_data_adapter(state: AtsGraphState) -> str:
    """Short-circuits to END if DataAdapter failed or produced no job IDs."""
    return "process_job_ids" if state.jobs and not state.errors else END


def route_after_process_job_ids(state: AtsGraphState) -> str:
    """Proceeds to HITL selection if at least one job description was fetched."""
    return "select_relevant_jobs" if state.job_descs else END


def route_after_selection(state: AtsGraphState) -> str:
    """Proceeds to job_pipeline only if the user selected at least one job."""
    return "job_pipeline" if state.selected_job_descs else END

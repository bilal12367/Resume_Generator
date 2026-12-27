from typing import Any

from workflow.ats_generator_workflow.nodes.decorators import handle_errors
from workflow.ats_generator_workflow.state import JobPipelineState


class ConvergeJobBatch:
    """Aggregates per-job descriptions and summaries into the final batch output."""

    @handle_errors
    async def __call__(self, state: JobPipelineState) -> dict[str, Any]:
        job_descs = state.selected_job_descs
        summary_by_id = {
            item["job_id"]: item for item in state.job_summary if "job_id" in item
        }
        success_jobs = [
            {
                **{
                    key: jd[key]
                    for key in ["title", "job_id", "company_name", "raw_description"]
                    if key in jd
                },
                "job_summary": summary_by_id.get(jd.get("job_id", ""), {}),
            }
            for jd in job_descs
        ]

        return {
            "jobs": success_jobs,
        }

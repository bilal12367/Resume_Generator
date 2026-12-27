from workflow.job_apply_workflow.state import JobApplyState


def route_after_prepare(state: JobApplyState) -> str:
    return "record_application" if state.status == "FAILED" else "apply_agent"


def route_after_agent(state: JobApplyState) -> str:
    if state.status in {"READY_TO_SUBMIT", "NEEDS_INPUT", "NEEDS_USER"}:
        return "review_hitl"
    return "record_application"


def route_after_review(state: JobApplyState) -> str:
    return "record_application" if state.status == "SKIPPED" else "apply_agent"

from typing import Any

from langgraph.types import interrupt

from workflow.job_apply_workflow.state import JobApplyState


class ReviewBeforeSubmitHITL:
    """Pauses via LangGraph interrupt for missing screening Qs, blockers, or pre-submit review."""

    async def __call__(self, state: JobApplyState) -> dict[str, Any]:
        decision = interrupt(
            {
                "status": state.status,
                "job_id": state.job_id,
                "job_title": state.job_title,
                "company_name": state.company_name,
                "job_url": state.job_url,
                "summary": state.summary,
                "missing_questions": state.missing_questions,
                "blocker_reason": state.blocker_reason,
                "message": (
                    "Provide missing answers or approve final submission to resume."
                ),
            }
        )

        if isinstance(decision, bool):
            return {"submit_approved": decision} if decision else {"status": "SKIPPED"}

        if isinstance(decision, dict):
            action = str(decision.get("action", "")).lower().strip()
            approved = decision.get("approved")
            if action == "skip" or approved is False:
                return {"status": "SKIPPED"}

            merged_answers = dict(state.user_answers)
            if isinstance(decision.get("answers"), dict):
                merged_answers.update(decision["answers"])

            return {
                "user_answers": merged_answers,
                "submit_approved": bool(approved) if approved is not None else state.submit_approved,
                "missing_questions": [],
                "blocker_reason": "",
            }

        return {"status": "SKIPPED"}

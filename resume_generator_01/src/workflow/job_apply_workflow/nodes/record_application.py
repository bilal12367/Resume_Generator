from datetime import datetime, timezone
from typing import Any

from config.dependency import get_sql_session
from entity.jobs import JobApplicationEntity
from service.auth_service import resolve_profile_owner_id
from workflow.job_apply_workflow.state import JobApplyState


class RecordApplication:
    """Persists the job application attempt and reusable screening answers in SQLite."""

    async def __call__(self, state: JobApplyState) -> dict[str, Any]:
        if not state.job_id:
            return {}

        with get_sql_session() as db:
            entity = JobApplicationEntity(
                job_id=state.job_id,
                user_id=state.user_id,
                owner_user_id=resolve_profile_owner_id(db, state.user_id),
                ats_record_id=state.ats_record_id,
                pdf_id=state.pdf_id,
                job_url=state.job_url,
                portal_domain=state.portal_domain,
                status=state.status,
                answers_json=state.user_answers,
                confirmation_message=state.confirmation_message or state.summary,
                error_message=state.error or state.blocker_reason,
                updated_at=datetime.now(timezone.utc),
            )
            db.add(entity)
            db.commit()

        return {}

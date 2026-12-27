import json
import logging
from typing import Any

from config.dependency import get_sql_session
from entity.jobs import GeneratedResumePDFEntity, JobDescription, UserResumeATSEntity
from entity.user_data import UserApplicationProfileEntity, UserDataEntity
from service.application_profile_service import serialize_application_profile
from service.pdf_generator import to_mcp_container_path
from tools.credentials import normalize_domain
from workflow.job_apply_workflow.state import JobApplyState

logger = logging.getLogger(__name__)


class PrepareApplication:
    """Loads job URL, tailored ATS JSON, and resume PDF path for application execution."""

    async def __call__(self, state: JobApplyState) -> dict[str, Any]:
        job_id = state.job_id.strip()
        user_id = state.user_id.strip()
        if not job_id:
            return {
                "status": "FAILED",
                "error": "job_id is required",
                "errors": [{"job_id": "unknown", "node": "PrepareApplication", "error": "job_id is required"}],
            }

        job_url = state.job_url.strip()
        job_title = state.job_title
        company_name = state.company_name
        ats_record_id = state.ats_record_id
        ats_json = dict(state.ats_json)
        user_data = dict(state.user_data)
        application_profile = dict(state.application_profile)
        pdf_id = state.pdf_id.strip()
        host_pdf_path = state.host_pdf_path

        with get_sql_session() as db:
            jd_row = db.get(JobDescription, job_id)
            if jd_row is not None:
                job_url = job_url or jd_row.job_url
                job_title = job_title or jd_row.title
                company_name = company_name or jd_row.company_name

            if not ats_json and user_id:
                ats_row = (
                    db.query(UserResumeATSEntity)
                    .filter(
                        UserResumeATSEntity.job_id == job_id,
                        UserResumeATSEntity.user_id == user_id,
                    )
                    .order_by(UserResumeATSEntity.created_at.desc())
                    .first()
                )
                if ats_row is not None:
                    ats_record_id = ats_row.id
                    ats_json = dict(ats_row.ats_json or {})
                    if not user_data:
                        user_data = dict(ats_row.ref_user_data or {})

            if not user_data and user_id:
                ud_row = db.get(UserDataEntity, user_id)
                if ud_row is not None and ud_row.user_data_json:
                    try:
                        user_data = json.loads(ud_row.user_data_json)
                    except json.JSONDecodeError:
                        pass

            if not application_profile and user_id:
                app_profile_row = db.get(UserApplicationProfileEntity, user_id)
                if app_profile_row is not None:
                    application_profile = serialize_application_profile(app_profile_row)

            if not host_pdf_path:
                pdf_row = None
                if pdf_id:
                    pdf_row = db.get(GeneratedResumePDFEntity, pdf_id)
                else:
                    q = db.query(GeneratedResumePDFEntity).filter(
                        GeneratedResumePDFEntity.job_id == job_id
                    )
                    if user_id:
                        q = q.filter(GeneratedResumePDFEntity.user_id == user_id)
                    if state.template_name:
                        q = q.filter(GeneratedResumePDFEntity.template_name == state.template_name)
                    pdf_row = q.order_by(GeneratedResumePDFEntity.created_at.desc()).first()

                if pdf_row is not None:
                    pdf_id = pdf_row.id
                    host_pdf_path = pdf_row.pdf_path
                    if not ats_record_id and pdf_row.ats_record_id:
                        ats_record_id = pdf_row.ats_record_id

        if not job_url:
            if job_id.isdigit():
                job_url = f"https://www.linkedin.com/jobs/view/{job_id}/"
            else:
                msg = f"No job_url found for job_id='{job_id}'"
                return {
                    "status": "FAILED",
                    "error": msg,
                    "errors": [{"job_id": job_id, "node": "PrepareApplication", "error": msg}],
                }

        candidate_payload = ats_json or user_data
        if not candidate_payload:
            msg = f"No candidate ATS/user_data found for user_id='{user_id}', job_id='{job_id}'"
            return {
                "status": "FAILED",
                "error": msg,
                "errors": [{"job_id": job_id, "node": "PrepareApplication", "error": msg}],
            }

        container_pdf_path = to_mcp_container_path(host_pdf_path) if host_pdf_path else ""
        portal_domain = normalize_domain(job_url)

        logger.info(
            "Prepared application job_id=%s user_id=%s domain=%s pdf=%s",
            job_id,
            user_id,
            portal_domain,
            container_pdf_path,
        )
        return {
            "job_url": job_url,
            "job_title": job_title,
            "company_name": company_name,
            "portal_domain": portal_domain,
            "ats_record_id": ats_record_id,
            "ats_json": ats_json,
            "user_data": user_data,
            "application_profile": application_profile,
            "pdf_id": pdf_id,
            "host_pdf_path": host_pdf_path,
            "container_pdf_path": container_pdf_path,
            "status": "PREPARED",
        }

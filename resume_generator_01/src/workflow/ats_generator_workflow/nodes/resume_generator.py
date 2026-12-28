from pathlib import Path
from typing import Any, Optional

from config.dependency import get_sql_session
from entity.jobs import GeneratedResumePDFEntity, UserResumeATSEntity
from service.auth_service import resolve_profile_owner_id
from service.pdf_generator import PDFGenerator
from workflow.ats_generator_workflow.nodes.decorators import handle_errors
from workflow.ats_generator_workflow.state import AtsWorkerState


class ResumeGenerator:
    """Renders PDF resumes for all HTML templates and persists file metadata."""

    def __init__(self, output_dir: Optional[Path | str] = None) -> None:
        self.output_dir = output_dir
        self.pdf_generator = PDFGenerator()

    @handle_errors
    async def __call__(self, state: AtsWorkerState) -> dict[str, Any]:
        if state.status == "ERROR":
            return {}

        job_id = state.job_id
        user_id = state.user_id
        ats_json = state.ats_json
        ats_record_id = state.ats_record_id

        if not ats_json or not ats_record_id:
            with get_sql_session() as db:
                record = (
                    db.query(UserResumeATSEntity)
                    .filter(
                        UserResumeATSEntity.job_id == job_id,
                        UserResumeATSEntity.user_id == user_id,
                    )
                    .first()
                )
                if record is not None:
                    ats_json = ats_json or record.ats_json
                    ats_record_id = ats_record_id or record.id

        if not ats_json:
            raise ValueError("ATS JSON is missing for PDF generation")

        filename_prefix = f"{user_id}_{job_id}" if user_id else job_id
        generated_files = await self.pdf_generator.generate_pdfs_for_all_templates(
            data=ats_json,
            filename=filename_prefix,
            output_dir=self.output_dir,
        )
        if not generated_files:
            raise RuntimeError("No resume PDFs were generated")

        saved_metadata: list[dict[str, Any]] = []
        with get_sql_session() as db:
            owner_user_id = resolve_profile_owner_id(db, user_id)
            del_q = db.query(GeneratedResumePDFEntity).filter(
                GeneratedResumePDFEntity.job_id == job_id,
                GeneratedResumePDFEntity.user_id == user_id,
            )
            if owner_user_id is not None:
                del_q = del_q.filter(GeneratedResumePDFEntity.owner_user_id == owner_user_id)
            del_q.delete(synchronize_session=False)

            for file_info in generated_files:
                entity = GeneratedResumePDFEntity(
                    job_id=job_id,
                    user_id=user_id,
                    owner_user_id=owner_user_id,
                    ats_record_id=ats_record_id,
                    template_name=file_info["template_name"],
                    file_name=file_info["file_name"],
                    pdf_path=file_info["pdf_path"],
                )
                db.add(entity)
                db.flush()
                saved_metadata.append(
                    {
                        "id": entity.id,
                        "job_id": entity.job_id,
                        "user_id": entity.user_id,
                        "ats_record_id": entity.ats_record_id,
                        "template_name": entity.template_name,
                        "file_name": entity.file_name,
                        "pdf_path": entity.pdf_path,
                        "created_at": entity.created_at.isoformat(),
                    }
                )
            db.commit()

        return {
            "pdf_file": saved_metadata[0]["pdf_path"],
            "pdf_metadata": saved_metadata,
        }

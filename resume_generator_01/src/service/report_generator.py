from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
from typing import Any, Optional

from jinja2 import Template
from playwright.async_api import async_playwright

from config.dependency import get_sql_session
from entity.jobs import (
    GeneratedResumePDFEntity,
    JobDescription,
    JobSummaryEntity,
    UserResumeATSEntity,
)
from service.pdf_generator import get_project_root

logger = logging.getLogger("ReportGenerator")


def _resolve_job_url(job_id: str, jd_row: Optional[JobDescription]) -> str:
    if jd_row is not None and jd_row.job_url:
        return jd_row.job_url
    return f"https://www.linkedin.com/jobs/view/{job_id}/" if job_id.isdigit() else ""


def collect_applied_report_entries(
    user_id: Optional[str] = None,
    owner_user_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Collects jobs that have BOTH generated ATS JSON and generated PDFs."""
    clean_uid = user_id.strip() if user_id else ""

    with get_sql_session() as db:
        ats_q = db.query(UserResumeATSEntity)
        pdf_q = db.query(GeneratedResumePDFEntity)
        if owner_user_id is not None:
            ats_q = ats_q.filter(UserResumeATSEntity.owner_user_id == owner_user_id)
            pdf_q = pdf_q.filter(GeneratedResumePDFEntity.owner_user_id == owner_user_id)
        if clean_uid:
            ats_q = ats_q.filter(UserResumeATSEntity.user_id == clean_uid)
            pdf_q = pdf_q.filter(GeneratedResumePDFEntity.user_id == clean_uid)

        ats_rows = ats_q.order_by(UserResumeATSEntity.created_at.desc()).all()
        pdf_rows = pdf_q.order_by(GeneratedResumePDFEntity.created_at.desc()).all()

        ats_by_jid: dict[str, list[UserResumeATSEntity]] = {}
        for a in ats_rows:
            ats_by_jid.setdefault(a.job_id, []).append(a)

        pdfs_by_jid: dict[str, list[GeneratedResumePDFEntity]] = {}
        for p in pdf_rows:
            pdfs_by_jid.setdefault(p.job_id, []).append(p)

        # Include ONLY jobs that have BOTH ATS generated AND PDF generated
        eligible_jids = set(ats_by_jid) & set(pdfs_by_jid)
        if not eligible_jids:
            return []

        jds = {
            r.job_id: r
            for r in db.query(JobDescription).filter(JobDescription.job_id.in_(eligible_jids)).all()
        }
        summaries = {
            r.job_id: r
            for r in db.query(JobSummaryEntity).filter(JobSummaryEntity.job_id.in_(eligible_jids)).all()
        }

        entries: list[dict[str, Any]] = []
        for jid in eligible_jids:
            jd = jds.get(jid)
            sum_row = summaries.get(jid)
            job_summary: Optional[dict[str, Any]] = None
            if sum_row is not None and sum_row.summary_json:
                try:
                    parsed = json.loads(sum_row.summary_json)
                    if isinstance(parsed, dict):
                        job_summary = parsed
                except json.JSONDecodeError:
                    pass

            job_ats = ats_by_jid[jid]
            job_pdfs = pdfs_by_jid[jid]
            latest_dt = max(
                [dt for dt in [*(a.created_at for a in job_ats), *(p.created_at for p in job_pdfs)] if dt is not None],
                default=None,
            )
            sort_key = latest_dt.isoformat() if latest_dt else ""
            profiles = sorted({a.user_id for a in job_ats if a.user_id} | {p.user_id for p in job_pdfs if p.user_id})

            entries.append(
                {
                    "job_id": jid,
                    "title": jd.title if jd else "",
                    "company_name": jd.company_name if jd else "",
                    "location": jd.location if jd else "",
                    "seniority_level": jd.seniority_level if jd else "",
                    "employment_type": jd.employment_type if jd else "",
                    "job_url": _resolve_job_url(jid, jd),
                    "raw_description": jd.raw_description if jd else "",
                    "job_summary": job_summary,
                    "profiles": profiles,
                    "sort_key": sort_key,
                    "ats_records": [
                        {
                            "id": a.id,
                            "user_id": a.user_id,
                            "created_at": a.created_at.strftime("%Y-%m-%d %H:%M UTC") if a.created_at else "",
                            "ats_json_pretty": json.dumps(a.ats_json or {}, indent=2, ensure_ascii=False),
                        }
                        for a in job_ats
                    ],
                    "pdfs": [
                        {
                            "id": p.id,
                            "user_id": p.user_id,
                            "ats_record_id": p.ats_record_id,
                            "template_name": p.template_name,
                            "file_name": p.file_name,
                            "pdf_path": p.pdf_path,
                            "created_at": p.created_at.strftime("%Y-%m-%d %H:%M UTC") if p.created_at else "",
                        }
                        for p in job_pdfs
                    ],
                }
            )

        entries.sort(key=lambda item: item["sort_key"], reverse=True)
        return entries


async def generate_history_report_pdf(
    user_id: Optional[str] = None,
    output_dir: Optional[Path | str] = None,
    owner_user_id: Optional[str] = None,
) -> dict[str, Any]:
    """Renders a Resident-Evil-styled multi-page PDF dossier report for ATS+PDF jobs."""
    entries = collect_applied_report_entries(user_id=user_id, owner_user_id=owner_user_id)
    if not entries:
        raise ValueError(
            "No jobs found with both ATS generated and PDF generated records."
        )

    project_root = get_project_root()
    template_path = project_root / "template" / "reports" / "re_history_report.html"
    if not template_path.exists():
        raise FileNotFoundError(f"Report template missing: {template_path}")

    reports_dir = (
        Path(output_dir)
        if output_dir is not None
        else (project_root / "output" / "_reports")
    )
    reports_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d_%H%M%S")
    clean_uid = re.sub(r"[^A-Za-z0-9._-]+", "_", user_id.strip()).strip("._") if user_id and user_id.strip() else ""
    suffix = f"_{clean_uid}" if clean_uid else ""
    file_name = f"job_applications_dossier{suffix}_{stamp}.pdf"
    output_pdf_path = reports_dir / file_name

    template = Template(template_path.read_text(encoding="utf-8"))
    rendered_html = template.render(
        entries=entries,
        generated_at=now.strftime("%Y-%m-%d %H:%M UTC"),
        profile_filter=user_id.strip() if user_id and user_id.strip() else "",
    )

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(rendered_html, wait_until="load")
            await page.pdf(
                path=str(output_pdf_path),
                format="A4",
                print_background=True,
                margin={"top": "0mm", "right": "0mm", "bottom": "0mm", "left": "0mm"},
            )
        finally:
            await browser.close()

    logger.info("Generated Resident Evil dossier report (%d jobs) -> %s", len(entries), output_pdf_path)
    return {
        "file_name": file_name,
        "pdf_path": str(output_pdf_path),
        "job_count": len(entries),
        "generated_at": now.isoformat(),
    }

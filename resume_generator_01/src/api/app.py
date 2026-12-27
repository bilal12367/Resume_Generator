from contextlib import asynccontextmanager
from datetime import datetime, timezone
import inspect
import json
from pathlib import Path
from typing import Any, Optional
import uuid

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from api.workflow_runner import run_manager
from config.dependency import get_sql_session
from entity.jobs import (
    GeneratedResumePDFEntity,
    JobApplicationEntity,
    JobDescription,
    JobSummaryEntity,
    UserResumeATSEntity,
)
from entity.user_data import UserDataEntity
from service.linkedin_service import LinkedInService
from service.pdf_generator import get_project_root
from service.report_generator import generate_history_report_pdf
from tools.credentials import (
    delete_portal_credential,
    list_portal_credentials,
    upsert_portal_credential,
)
from workflow.ats_generator_workflow.nodes.llm_job_summarizer import LLM_Job_Summarizer
from workflow.ats_generator_workflow.state import AtsWorkerState
from langfuse.decorators import observe, langfuse_context

from config.langfuse_config import LangfuseConfig

cfg = LangfuseConfig()

langfuse_context.configure(
    public_key=cfg.LANGFUSE_PUBLIC_KEY.strip() or None,
    secret_key=cfg.LANGFUSE_SECRET_KEY.strip() or None,
    host=cfg.host,
    enabled=cfg.is_enabled,
)


_SRC_DIR = Path(__file__).resolve().parents[1]
_SAMPLE_USER_DATA_PATH = _SRC_DIR / "data" / "bilal_resume_data_ai.json"


class UserDataPayload(BaseModel):
    profile_name: str = Field(..., min_length=1, max_length=128)
    data: dict[str, Any]


class UserDataUpdatePayload(BaseModel):
    new_profile_name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    data: dict[str, Any]


class JobSearchRequest(BaseModel):
    keywords: str = Field(..., min_length=1)
    locations: str = ""
    target_companies: list[str] = Field(default_factory=list)
    individual_search: bool = False
    experience_level: str = ""
    posted_within: Optional[str] = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


class StartWorkflowRequest(BaseModel):
    profile_name: str = Field(..., min_length=1)
    job_ids: list[str] = Field(..., min_length=1)
    auto_confirm_hitl: bool = True
    max_concurrency: int = Field(default=2, ge=1, le=5)


class ResumeWorkflowRequest(BaseModel):
    selected_job_ids: list[str] = Field(default_factory=list)


class ManualJobRequest(BaseModel):
    job_id: Optional[str] = Field(default=None, max_length=64)
    title: str = Field(..., min_length=1, max_length=512)
    company_name: str = Field(default="", max_length=256)
    location: str = Field(default="", max_length=256)
    seniority_level: str = Field(default="", max_length=128)
    employment_type: str = Field(default="", max_length=128)
    job_url: str = Field(default="", max_length=1024)
    raw_description: str = Field(..., min_length=1)


class CredentialUpsertRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=128)
    domain: str = Field(..., min_length=1, max_length=256)
    username: str = Field(..., min_length=1, max_length=256)
    password: str = Field(..., min_length=1)
    notes: str = Field(default="", max_length=512)


def _seed_default_profile_if_empty() -> None:
    if not _SAMPLE_USER_DATA_PATH.exists():
        return
    with get_sql_session() as db:
        if db.query(UserDataEntity).count() == 0:
            sample_json = _SAMPLE_USER_DATA_PATH.read_text(encoding="utf-8")
            db.add(
                UserDataEntity(
                    session_id="bilal_resume_data_ai",
                    user_data_json=sample_json,
                )
            )
            db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    _seed_default_profile_if_empty()
    yield


app = FastAPI(
    title="ATS Resume Generator API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _serialize_user_profile(row: UserDataEntity) -> dict[str, Any]:
    try:
        parsed = json.loads(row.user_data_json or "{}")
    except json.JSONDecodeError:
        parsed = {}
    personal = parsed.get("personal_details") if isinstance(parsed, dict) else {}
    return {
        "profile_name": row.session_id,
        "name": personal.get("name", "") if isinstance(personal, dict) else "",
        "title": personal.get("title", "") if isinstance(personal, dict) else "",
        "email": personal.get("email", "") if isinstance(personal, dict) else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        "data": parsed,
    }


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/user-data/template-sample")
def get_template_sample() -> dict[str, Any]:
    if not _SAMPLE_USER_DATA_PATH.exists():
        raise HTTPException(status_code=404, detail="Sample template JSON not found")
    return json.loads(_SAMPLE_USER_DATA_PATH.read_text(encoding="utf-8"))


@app.get("/api/user-data")
def list_user_data() -> list[dict[str, Any]]:
    with get_sql_session() as db:
        rows = db.query(UserDataEntity).order_by(UserDataEntity.updated_at.desc()).all()
        return [_serialize_user_profile(row) for row in rows]


@app.get("/api/user-data/{profile_name}")
def get_user_data(profile_name: str) -> dict[str, Any]:
    with get_sql_session() as db:
        row = db.get(UserDataEntity, profile_name)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Profile '{profile_name}' not found")
        return _serialize_user_profile(row)


@app.post("/api/user-data", status_code=201)
def create_user_data(payload: UserDataPayload) -> dict[str, Any]:
    name = payload.profile_name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="profile_name cannot be empty")
    with get_sql_session() as db:
        existing = db.get(UserDataEntity, name)
        if existing is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Profile '{name}' already exists. Pick a unique profile name or edit it.",
            )
        row = UserDataEntity(
            session_id=name,
            user_data_json=json.dumps(payload.data),
            updated_at=datetime.now(timezone.utc),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_user_profile(row)


@app.put("/api/user-data/{profile_name}")
def update_user_data(profile_name: str, payload: UserDataUpdatePayload) -> dict[str, Any]:
    with get_sql_session() as db:
        row = db.get(UserDataEntity, profile_name)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Profile '{profile_name}' not found")

        new_name = payload.new_profile_name.strip() if payload.new_profile_name else profile_name
        if new_name != profile_name:
            if db.get(UserDataEntity, new_name) is not None:
                raise HTTPException(
                    status_code=409,
                    detail=f"Profile '{new_name}' already exists. Pick a unique name.",
                )
            db.delete(row)
            row = UserDataEntity(
                session_id=new_name,
                user_data_json=json.dumps(payload.data),
                updated_at=datetime.now(timezone.utc),
            )
            db.add(row)
        else:
            row.user_data_json = json.dumps(payload.data)
            row.updated_at = datetime.now(timezone.utc)

        db.commit()
        db.refresh(row)
        return _serialize_user_profile(row)


@app.delete("/api/user-data/{profile_name}")
def delete_user_data(profile_name: str) -> dict[str, str]:
    with get_sql_session() as db:
        row = db.get(UserDataEntity, profile_name)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Profile '{profile_name}' not found")
        db.delete(row)
        db.commit()
        return {"deleted": profile_name}


@app.post("/api/jobs/search")
async def search_jobs(payload: JobSearchRequest) -> dict[str, Any]:
    svc = LinkedInService()
    try:
        raw_results = await svc.search_jobs(
            keywords=payload.keywords,
            locations=payload.locations,
            individual_search=payload.individual_search,
            target_companies=payload.target_companies or None,
            experience_level=payload.experience_level,
            posted_within=payload.posted_within,
            offset=payload.offset,
            limit=payload.limit,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"LinkedIn job search failed: {exc}") from exc
    finally:
        await svc.close()

    flat_jobs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in raw_results:
        if isinstance(item, dict) and "jobs" in item and isinstance(item["jobs"], list):
            for job in item["jobs"]:
                jid = str(job.get("job_id", ""))
                if jid and jid not in seen_ids:
                    seen_ids.add(jid)
                    flat_jobs.append(job)
        elif isinstance(item, dict) and item.get("job_id"):
            jid = str(item["job_id"])
            if jid not in seen_ids:
                seen_ids.add(jid)
                flat_jobs.append(item)

    return {"jobs": flat_jobs, "count": len(flat_jobs)}


@app.get("/api/jobs/saved")
def list_saved_jobs() -> list[dict[str, Any]]:
    with get_sql_session() as db:
        rows = db.query(JobDescription).order_by(JobDescription.created_at.desc()).all()
        return [
            {
                "job_id": r.job_id,
                "title": r.title,
                "company_name": r.company_name,
                "location": r.location,
                "job_url": r.job_url,
                "created_at": r.created_at.isoformat() if r.created_at else "",
            }
            for r in rows
        ]


@app.post("/api/jobs/manual", status_code=201)
def create_manual_job(payload: ManualJobRequest) -> dict[str, Any]:
    job_id = payload.job_id.strip() if payload.job_id and payload.job_id.strip() else f"manual_{uuid.uuid4().hex[:8]}"
    raw_desc = payload.raw_description.strip()
    if not raw_desc:
        raise HTTPException(status_code=400, detail="raw_description cannot be empty")

    minimal_desc, skills_required = LinkedInService().extract_minimal_desc_and_skills(raw_desc)

    with get_sql_session() as db:
        if db.get(JobDescription, job_id) is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Job ID '{job_id}' already exists. Choose a unique Job ID or leave blank to auto-generate.",
            )
        row = JobDescription(
            job_id=job_id,
            title=payload.title.strip(),
            company_name=payload.company_name.strip(),
            location=payload.location.strip(),
            seniority_level=payload.seniority_level.strip(),
            employment_type=payload.employment_type.strip(),
            job_url=payload.job_url.strip(),
            minimal_description=minimal_desc,
            raw_description=raw_desc,
            skills_required=skills_required,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "job_id": row.job_id,
            "title": row.title,
            "company_name": row.company_name,
            "location": row.location,
            "seniority_level": row.seniority_level,
            "employment_type": row.employment_type,
            "job_url": row.job_url,
            "raw_description": row.raw_description,
            "skills_required": row.skills_required,
            "cached": True,
        }


def _load_job_summary(db: Any, job_id: str) -> Optional[dict[str, Any]]:
    row = db.get(JobSummaryEntity, job_id)
    if row is None or not row.summary_json:
        return None
    try:
        parsed = json.loads(row.summary_json)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _resolve_job_url(job_id: str, jd_row: Optional[JobDescription]) -> str:
    if jd_row is not None:
        return jd_row.job_url
    return f"https://www.linkedin.com/jobs/view/{job_id}/" if job_id.isdigit() else ""


@app.get("/api/jobs/history")
def list_job_history() -> list[dict[str, Any]]:
    with get_sql_session() as db:
        jds = {r.job_id: r for r in db.query(JobDescription).all()}
        summaries = {r.job_id: r for r in db.query(JobSummaryEntity).all()}
        ats_rows = db.query(UserResumeATSEntity).all()
        pdf_rows = db.query(GeneratedResumePDFEntity).all()

        ats_by_jid: dict[str, list[UserResumeATSEntity]] = {}
        for a in ats_rows:
            ats_by_jid.setdefault(a.job_id, []).append(a)

        pdfs_by_jid: dict[str, list[GeneratedResumePDFEntity]] = {}
        for p in pdf_rows:
            pdfs_by_jid.setdefault(p.job_id, []).append(p)

        all_ids = set(jds) | set(summaries) | set(ats_by_jid) | set(pdfs_by_jid)
        history: list[dict[str, Any]] = []
        for jid in all_ids:
            jd = jds.get(jid)
            sum_row = summaries.get(jid)
            ats_list = ats_by_jid.get(jid, [])
            pdf_list = pdfs_by_jid.get(jid, [])
            timestamps = [
                dt
                for dt in [
                    jd.created_at if jd else None,
                    sum_row.created_at if sum_row else None,
                    *(a.created_at for a in ats_list),
                    *(p.created_at for p in pdf_list),
                ]
                if dt is not None
            ]
            latest_dt = max(timestamps).isoformat() if timestamps else ""
            profiles = sorted({a.user_id for a in ats_list if a.user_id} | {p.user_id for p in pdf_list if p.user_id})
            history.append(
                {
                    "job_id": jid,
                    "title": jd.title if jd else "",
                    "company_name": jd.company_name if jd else "",
                    "location": jd.location if jd else "",
                    "job_url": _resolve_job_url(jid, jd),
                    "has_description": bool(jd and jd.raw_description),
                    "has_summary": sum_row is not None,
                    "ats_count": len(ats_list),
                    "pdf_count": len(pdf_list),
                    "profiles": profiles,
                    "updated_at": latest_dt,
                }
            )

        history.sort(key=lambda item: item["updated_at"], reverse=True)
        return history


@app.get("/api/jobs/history/report-pdf")
async def download_history_report_pdf(
    user_id: Optional[str] = Query(default=None),
    inline: bool = Query(default=False),
) -> FileResponse:
    """Generates and returns a Resident-Evil-styled PDF report of jobs with ATS + PDF records."""
    try:
        report = await generate_history_report_pdf(user_id=user_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    pdf_path = Path(report["pdf_path"]).resolve()
    file_name = str(report["file_name"])
    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=file_name,
        headers={"Content-Disposition": f'{disposition}; filename="{file_name}"'},
    )


@app.get("/api/jobs/{job_id}/details")
def get_job_details(job_id: str) -> dict[str, Any]:
    with get_sql_session() as db:
        jd = db.get(JobDescription, job_id)
        summary = _load_job_summary(db, job_id)
        ats_rows = (
            db.query(UserResumeATSEntity)
            .filter(UserResumeATSEntity.job_id == job_id)
            .order_by(UserResumeATSEntity.created_at.desc())
            .all()
        )
        pdf_rows = (
            db.query(GeneratedResumePDFEntity)
            .filter(GeneratedResumePDFEntity.job_id == job_id)
            .order_by(GeneratedResumePDFEntity.created_at.desc())
            .all()
        )

        if jd is None and summary is None and not ats_rows and not pdf_rows:
            raise HTTPException(status_code=404, detail=f"No records found for job_id '{job_id}'")

        job_url = _resolve_job_url(job_id, jd)
        job_payload = (
            {
                "job_id": jd.job_id,
                "title": jd.title,
                "company_name": jd.company_name,
                "location": jd.location,
                "posted_time": jd.posted_time,
                "num_applicants": jd.num_applicants,
                "seniority_level": jd.seniority_level,
                "employment_type": jd.employment_type,
                "job_function": jd.job_function,
                "industries": jd.industries,
                "minimal_description": jd.minimal_description,
                "raw_description": jd.raw_description,
                "skills_required": jd.skills_required,
                "job_url": job_url,
            }
            if jd is not None
            else {
                "job_id": job_id,
                "title": "",
                "company_name": "",
                "location": "",
                "raw_description": "",
                "job_url": job_url,
            }
        )

        return {
            "job": job_payload,
            "job_summary": summary,
            "ats_records": [
                {
                    "id": a.id,
                    "job_id": a.job_id,
                    "user_id": a.user_id,
                    "ats_json": a.ats_json,
                    "created_at": a.created_at.isoformat() if a.created_at else "",
                }
                for a in ats_rows
            ],
            "pdfs": [
                {
                    "id": p.id,
                    "job_id": p.job_id,
                    "user_id": p.user_id,
                    "ats_record_id": p.ats_record_id,
                    "template_name": p.template_name,
                    "file_name": p.file_name,
                    "pdf_path": p.pdf_path,
                    "job_url": job_url,
                    "created_at": p.created_at.isoformat() if p.created_at else "",
                }
                for p in pdf_rows
            ],
        }


@app.get("/api/jobs/{job_id}/description")
async def get_job_description(job_id: str, refresh: bool = Query(default=False)) -> dict[str, Any]:
    if not refresh:
        with get_sql_session() as db:
            cached = db.get(JobDescription, job_id)
            if cached is not None and cached.raw_description:
                return {
                    "job_id": cached.job_id,
                    "title": cached.title,
                    "company_name": cached.company_name,
                    "location": cached.location,
                    "posted_time": cached.posted_time,
                    "num_applicants": cached.num_applicants,
                    "seniority_level": cached.seniority_level,
                    "employment_type": cached.employment_type,
                    "job_function": cached.job_function,
                    "industries": cached.industries,
                    "minimal_description": cached.minimal_description,
                    "raw_description": cached.raw_description,
                    "skills_required": cached.skills_required,
                    "job_url": cached.job_url,
                    "job_summary": _load_job_summary(db, job_id),
                    "cached": True,
                }

    svc = LinkedInService()
    try:
        job_desc = await svc.get_job_description(job_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to fetch job {job_id}: {exc}") from exc
    finally:
        await svc.close()

    with get_sql_session() as db:
        db.merge(JobDescription(**job_desc))
        db.commit()
        summary = _load_job_summary(db, job_id)

    return {**job_desc, "job_summary": summary, "cached": False}


_jd_summarizer = LLM_Job_Summarizer()


@app.post("/api/jobs/{job_id}/summarize")
async def summarize_job(job_id: str) -> dict[str, Any]:
    with get_sql_session() as db:
        jd = db.get(JobDescription, job_id)
        if jd is None or not jd.raw_description:
            raise HTTPException(status_code=404, detail=f"Job description for '{job_id}' not found")
        raw_desc = jd.raw_description

    maybe_coro = _jd_summarizer(AtsWorkerState(job_id=job_id, job_desc=raw_desc), {})
    out = await maybe_coro if inspect.isawaitable(maybe_coro) else maybe_coro
    if out.get("errors"):
        raise HTTPException(status_code=500, detail=out["errors"][0].get("error", "Summarization failed"))
    summaries = out.get("job_summary") or []
    return {"job_id": job_id, "job_summary": summaries[0] if summaries else None}


@app.post("/api/workflows/runs", status_code=202)
async def start_workflow_run(payload: StartWorkflowRequest) -> dict[str, Any]:
    with get_sql_session() as db:
        profile = db.get(UserDataEntity, payload.profile_name)
        if profile is None:
            raise HTTPException(status_code=404, detail=f"Profile '{payload.profile_name}' not found")
        user_data = json.loads(profile.user_data_json or "{}")

    return run_manager.start_run(
        profile_name=payload.profile_name,
        user_data=user_data,
        job_ids=payload.job_ids,
        auto_confirm_hitl=payload.auto_confirm_hitl,
        max_concurrency=payload.max_concurrency,
    )


@app.get("/api/workflows/runs")
def list_workflow_runs() -> list[dict[str, Any]]:
    return run_manager.list_runs()


@app.get("/api/workflows/runs/{run_id}")
def get_workflow_run(run_id: str) -> dict[str, Any]:
    try:
        return run_manager.serialize_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/workflows/runs/{run_id}/resume")
async def resume_workflow_run(run_id: str, payload: ResumeWorkflowRequest) -> dict[str, Any]:
    try:
        return run_manager.resume_run(run_id, payload.selected_job_ids)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/pdfs")
def list_generated_pdfs(
    job_id: Optional[str] = Query(default=None),
    user_id: Optional[str] = Query(default=None),
) -> list[dict[str, Any]]:
    with get_sql_session() as db:
        q = db.query(GeneratedResumePDFEntity)
        if job_id:
            q = q.filter(GeneratedResumePDFEntity.job_id == job_id)
        if user_id:
            q = q.filter(GeneratedResumePDFEntity.user_id == user_id)
        rows = q.order_by(GeneratedResumePDFEntity.created_at.desc()).all()
        job_ids = {r.job_id for r in rows}
        jd_by_jid = {
            jd.job_id: jd
            for jd in db.query(JobDescription).filter(JobDescription.job_id.in_(job_ids)).all()
        } if job_ids else {}
        return [
            {
                "id": r.id,
                "job_id": r.job_id,
                "user_id": r.user_id,
                "ats_record_id": r.ats_record_id,
                "template_name": r.template_name,
                "file_name": r.file_name,
                "pdf_path": r.pdf_path,
                "job_url": (
                    jd_by_jid[r.job_id].job_url
                    if r.job_id in jd_by_jid
                    else (f"https://www.linkedin.com/jobs/view/{r.job_id}/" if r.job_id.isdigit() else "")
                ),
                "created_at": r.created_at.isoformat() if r.created_at else "",
            }
            for r in rows
        ]


@app.get("/api/pdfs/{pdf_id}/download")
def download_pdf(pdf_id: str, inline: bool = Query(default=False)) -> FileResponse:
    with get_sql_session() as db:
        record = db.get(GeneratedResumePDFEntity, pdf_id)
        if record is None:
            raise HTTPException(status_code=404, detail="PDF metadata record not found")
        pdf_path = Path(record.pdf_path).resolve()
        file_name = record.file_name or pdf_path.name

    allowed_root = (get_project_root() / "output").resolve()
    if allowed_root not in pdf_path.parents and pdf_path.parent != allowed_root:
        raise HTTPException(status_code=403, detail="PDF path is outside allowed output directory")
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="PDF file missing on disk")

    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=file_name,
        headers={"Content-Disposition": f'{disposition}; filename="{file_name}"'},
    )


@app.get("/api/credentials")
def api_list_credentials(user_id: Optional[str] = Query(default=None)) -> list[dict[str, str]]:
    """Lists stored portal credentials without returning passwords."""
    return list_portal_credentials(user_id=user_id)


@app.post("/api/credentials")
def api_upsert_credential(payload: CredentialUpsertRequest) -> dict[str, str]:
    """Creates or updates a portal credential for automated job applications."""
    try:
        return upsert_portal_credential(
            user_id=payload.user_id,
            domain=payload.domain,
            username=payload.username,
            password=payload.password,
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/credentials/{cred_id}")
def api_delete_credential(cred_id: str) -> dict[str, bool]:
    """Deletes a stored portal credential by ID."""
    if not delete_portal_credential(cred_id):
        raise HTTPException(status_code=404, detail="Credential not found")
    return {"deleted": True}


@app.get("/api/applications")
def list_job_applications(
    user_id: Optional[str] = Query(default=None),
    job_id: Optional[str] = Query(default=None),
) -> list[dict[str, Any]]:
    """Lists recorded job application audit logs."""
    with get_sql_session() as db:
        q = db.query(JobApplicationEntity)
        if user_id:
            q = q.filter(JobApplicationEntity.user_id == user_id)
        if job_id:
            q = q.filter(JobApplicationEntity.job_id == job_id)
        rows = q.order_by(JobApplicationEntity.updated_at.desc()).all()
        return [
            {
                "id": r.id,
                "user_id": r.user_id,
                "job_id": r.job_id,
                "ats_record_id": r.ats_record_id,
                "pdf_id": r.pdf_id,
                "job_url": r.job_url,
                "portal_domain": r.portal_domain,
                "status": r.status,
                "answers_json": r.answers_json,
                "confirmation_message": r.confirmation_message,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat() if r.created_at else "",
                "updated_at": r.updated_at.isoformat() if r.updated_at else "",
            }
            for r in rows
        ]


_FRONTEND_DIST = _SRC_DIR.parent / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")

import operator
from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, Field


class AtsWorkerInput(BaseModel):
    job_id: str = ""
    job_desc: str = ""
    user_id: str = ""
    user_data: dict[str, Any] = Field(default_factory=dict)


class AtsWorkerOutput(BaseModel):
    errors: Annotated[list[dict[str, Any]], operator.add] = Field(default_factory=list)
    job_summary: Annotated[list[dict[str, Any]], operator.add] = Field(default_factory=list)
    job_ats: Annotated[list[dict[str, Any]], operator.add] = Field(default_factory=list)
    pdf_metadata: Annotated[list[dict[str, Any]], operator.add] = Field(default_factory=list)


class JobPipelineInput(BaseModel):
    user_id: str = ""
    user_data: dict[str, Any] = Field(default_factory=dict)
    selected_job_descs: list[dict[str, Any]] = Field(default_factory=list)


class JobPipelineOutput(AtsWorkerOutput):
    jobs: list[Any] = Field(default_factory=list)


class JobPipelineState(JobPipelineInput, JobPipelineOutput):
    pass


class AtsGraphState(AtsWorkerOutput):
    user_id: str = ""
    user_data: dict[str, Any] = Field(default_factory=dict)
    structured_schema: Optional[type[BaseModel]] = None
    job_id: str = ""
    status: Literal["UNINIT", "PREPARING", "LLM_DELEGATE"] = "UNINIT"
    jobs: list[Any] = Field(default_factory=list)
    job_descs: Annotated[list[dict[str, Any]], operator.add] = Field(default_factory=list)
    selected_job_descs: list[dict[str, Any]] = Field(default_factory=list)


class AtsWorkerState(AtsWorkerInput, AtsWorkerOutput):
    ats_record_id: str = ""
    ats_json: dict[str, Any] = Field(default_factory=dict)
    html_file: str = ""
    pdf_file: str = ""
    status: Literal[
        "INITIATING",
        "FETCHING_JOB_DESC",
        "SAVING_JOB_DESC",
        "USER_DATA_PROCESS",
        "ATS_GENERATING",
        "SAVING_ATS_DATA",
        "PROCESSED",
        "ERROR",
    ] = "INITIATING"


class JobSummary(BaseModel):
    experience: list[int] | None = None
    primary_technologies_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    short_description: str = ""
    location: str | None = None
    wfo_type: Literal["Onsite", "Hybrid", "Remote", "Not Specified"] = "Not Specified"


class UserResumeATS(BaseModel):
    id: str
    job_id: str
    user_id: str
    ats_json: dict[str, Any]
    ref_user_data: dict[str, Any]

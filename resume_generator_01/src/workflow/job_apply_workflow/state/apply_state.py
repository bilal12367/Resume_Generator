import operator
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field


class JobApplyState(BaseModel):
    """State for navigating to a job posting and submitting an ATS resume application."""

    # Inputs
    job_id: str = ""
    user_id: str = ""
    pdf_id: str = ""
    template_name: str = ""
    job_url: str = ""
    auto_submit: bool = False
    debug_screenshots: bool = True
    mcp_url: str = ""

    # Resolved application context
    job_title: str = ""
    company_name: str = ""
    portal_domain: str = ""
    ats_record_id: str = ""
    ats_json: dict[str, Any] = Field(default_factory=dict)
    user_data: dict[str, Any] = Field(default_factory=dict)
    application_profile: dict[str, Any] = Field(default_factory=dict)
    host_pdf_path: str = ""
    container_pdf_path: str = ""
    screenshot_dir: str = ""

    # Execution & HITL status
    status: Literal[
        "INITIATING",
        "PREPARED",
        "READY_TO_SUBMIT",
        "NEEDS_INPUT",
        "NEEDS_USER",
        "SUBMITTED",
        "SKIPPED",
        "FAILED",
    ] = "INITIATING"
    summary: str = ""
    missing_questions: list[str] = Field(default_factory=list)
    blocker_reason: str = ""
    user_answers: dict[str, Any] = Field(default_factory=dict)
    submit_approved: bool = False
    confirmation_message: str = ""
    error: str = ""
    errors: Annotated[list[dict[str, Any]], operator.add] = Field(default_factory=list)

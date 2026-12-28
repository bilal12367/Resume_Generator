from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, DateTime, String, Text, Integer
from sqlalchemy.orm import Mapped, mapped_column

import uuid as uu
from db.connection import Base


class JobDescription(Base):
    __tablename__ = "job_descriptions"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True, unique=True)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True, default=None
    )
    title: Mapped[str] = mapped_column(String(512), default="")
    company_name: Mapped[str] = mapped_column(String(256), default="")
    location: Mapped[str] = mapped_column(String(256), default="")
    posted_time: Mapped[str] = mapped_column(String(128), default="")
    num_applicants: Mapped[str] = mapped_column(String(128), default="")
    seniority_level: Mapped[str] = mapped_column(String(128), default="")
    employment_type: Mapped[str] = mapped_column(String(128), default="")
    job_function: Mapped[str] = mapped_column(String(256), default="")
    industries: Mapped[str] = mapped_column(String(256), default="")
    minimal_description: Mapped[str] = mapped_column(Text, default="")
    raw_description: Mapped[str] = mapped_column(Text, default="")
    skills_required: Mapped[list[Any]] = mapped_column(JSON, default=list)
    job_url: Mapped[str] = mapped_column(String(1024), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )

# class JobRelevanceScoreEntity(Base):
#     job_id: Mapped[str] = mapped_column(String(64), primary_key=True, unique=True)
#     relevance_score: Mapped[int] = mapped_column(Integer, default=0)
#     preparation_points: Mapped[list[str]] = mapped_column(JSON, default=list)

class UserResumeATSEntity(Base):
    __tablename__ = "user_resume_ats"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        unique=True,
        default=lambda: str(uu.uuid4()),
    )
    job_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    owner_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True, default=None
    )
    ats_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    ref_user_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )


class JobSummaryEntity(Base):
    __tablename__ = "job_summaries"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    summary_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )


class GeneratedResumePDFEntity(Base):
    __tablename__ = "generated_resume_pdfs"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        unique=True,
        default=lambda: str(uu.uuid4()),
    )
    job_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    owner_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True, default=None
    )
    ats_record_id: Mapped[str] = mapped_column(String(64))
    template_name: Mapped[str] = mapped_column(String(128))
    file_name: Mapped[str] = mapped_column(String(256))
    pdf_path: Mapped[str] = mapped_column(String(1024))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )


class PortalCredentialEntity(Base):
    __tablename__ = "portal_credentials"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        unique=True,
        default=lambda: str(uu.uuid4()),
    )
    user_id: Mapped[str] = mapped_column(String(64))
    owner_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True, default=None
    )
    domain: Mapped[str] = mapped_column(String(256))
    username: Mapped[str] = mapped_column(String(256), default="")
    password: Mapped[str] = mapped_column(String(512), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class JobApplicationEntity(Base):
    __tablename__ = "job_applications"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        unique=True,
        default=lambda: str(uu.uuid4()),
    )
    job_id: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(String(64))
    owner_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True, default=None
    )
    ats_record_id: Mapped[str] = mapped_column(String(64), default="")
    pdf_id: Mapped[str] = mapped_column(String(64), default="")
    job_url: Mapped[str] = mapped_column(String(1024), default="")
    portal_domain: Mapped[str] = mapped_column(String(256), default="")
    status: Mapped[str] = mapped_column(String(64), default="PENDING")
    answers_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    confirmation_message: Mapped[str] = mapped_column(Text, default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

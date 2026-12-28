from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import JSON, Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from db.connection import Base


class UserDataEntity(Base):
    __tablename__ = "user_data"

    session_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True, default=None
    )
    user_data_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class UserApplicationProfileEntity(Base):
    """Stores structured personal, address, authorization, compensation, and EEO
    details required to fill job application forms (linked by `user_id` to
    `UserDataEntity.session_id`, without duplicating resume work history/projects).
    """

    __tablename__ = "user_application_profiles"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), nullable=True, index=True, default=None
    )

    # Structured Name & Contact
    first_name: Mapped[str] = mapped_column(String(128), default="")
    middle_name: Mapped[str] = mapped_column(String(128), default="")
    last_name: Mapped[str] = mapped_column(String(128), default="")
    preferred_name: Mapped[str] = mapped_column(String(128), default="")
    email: Mapped[str] = mapped_column(String(256), default="")
    phone_country_code: Mapped[str] = mapped_column(String(16), default="")
    phone_number: Mapped[str] = mapped_column(String(64), default="")

    # Structured Address
    address_line_1: Mapped[str] = mapped_column(String(256), default="")
    address_line_2: Mapped[str] = mapped_column(String(256), default="")
    city: Mapped[str] = mapped_column(String(128), default="")
    state_province: Mapped[str] = mapped_column(String(128), default="")
    postal_code: Mapped[str] = mapped_column(String(32), default="")
    country: Mapped[str] = mapped_column(String(128), default="")

    # Profile Links
    linkedin_url: Mapped[str] = mapped_column(String(512), default="")
    github_url: Mapped[str] = mapped_column(String(512), default="")
    portfolio_url: Mapped[str] = mapped_column(String(512), default="")
    website_url: Mapped[str] = mapped_column(String(512), default="")

    # Work Authorization & Eligibility
    authorized_countries: Mapped[list[str]] = mapped_column(JSON, default=list)
    requires_visa_sponsorship: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    visa_status: Mapped[str] = mapped_column(String(128), default="")
    is_adult_18_plus: Mapped[bool] = mapped_column(Boolean, default=True)
    willing_background_check: Mapped[bool] = mapped_column(Boolean, default=True)

    # Experience Summary, Availability & Compensation
    total_years_experience: Mapped[str] = mapped_column(String(32), default="")
    notice_period: Mapped[str] = mapped_column(String(64), default="")
    earliest_start_date: Mapped[str] = mapped_column(String(64), default="")
    current_salary: Mapped[str] = mapped_column(String(64), default="")
    expected_salary: Mapped[str] = mapped_column(String(64), default="")
    salary_currency: Mapped[str] = mapped_column(String(16), default="")
    work_mode_preference: Mapped[str] = mapped_column(String(64), default="")
    willing_to_relocate: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)

    # Common Portal Disclosures & Voluntary EEO Self-ID
    how_did_you_hear: Mapped[str] = mapped_column(String(128), default="LinkedIn")
    previously_worked_for_company: Mapped[bool] = mapped_column(Boolean, default=False)
    has_relatives_at_company: Mapped[bool] = mapped_column(Boolean, default=False)
    has_non_compete_agreement: Mapped[bool] = mapped_column(Boolean, default=False)
    gender: Mapped[str] = mapped_column(String(64), default="Decline to self-identify")
    race_ethnicity: Mapped[str] = mapped_column(String(128), default="Decline to self-identify")
    veteran_status: Mapped[str] = mapped_column(String(128), default="Decline to self-identify")
    disability_status: Mapped[str] = mapped_column(String(128), default="Decline to self-identify")

    # Flexible Reusable Answers
    custom_answers_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

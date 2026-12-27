from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Optional

from config.dependency import get_sql_session
from entity.user_data import UserApplicationProfileEntity

DEFAULT_APPLICATION_PROFILE_JSON = (
    Path(__file__).resolve().parents[1] / "data" / "bilal_application_profile.json"
)

_SCALAR_FIELDS: tuple[str, ...] = (
    "first_name",
    "middle_name",
    "last_name",
    "preferred_name",
    "email",
    "phone_country_code",
    "phone_number",
    "address_line_1",
    "address_line_2",
    "city",
    "state_province",
    "postal_code",
    "country",
    "linkedin_url",
    "github_url",
    "portfolio_url",
    "website_url",
    "authorized_countries",
    "requires_visa_sponsorship",
    "visa_status",
    "is_adult_18_plus",
    "willing_background_check",
    "total_years_experience",
    "notice_period",
    "earliest_start_date",
    "current_salary",
    "expected_salary",
    "salary_currency",
    "work_mode_preference",
    "willing_to_relocate",
    "how_did_you_hear",
    "previously_worked_for_company",
    "has_relatives_at_company",
    "has_non_compete_agreement",
    "gender",
    "race_ethnicity",
    "veteran_status",
    "disability_status",
    "custom_answers_json",
)

RECOMMENDED_FORM_FIELDS: tuple[str, ...] = (
    "first_name",
    "last_name",
    "email",
    "phone_number",
    "address_line_1",
    "city",
    "state_province",
    "postal_code",
    "country",
    "requires_visa_sponsorship",
    "total_years_experience",
    "notice_period",
)


def serialize_application_profile(row: UserApplicationProfileEntity) -> dict[str, Any]:
    """Converts `UserApplicationProfileEntity` into a clean JSON-serializable dict."""
    data: dict[str, Any] = {"user_id": row.user_id}
    for field in _SCALAR_FIELDS:
        data[field] = getattr(row, field)
    data["updated_at"] = row.updated_at.isoformat() if row.updated_at else ""
    return data


def get_application_profile(user_id: str) -> Optional[dict[str, Any]]:
    """Loads `UserApplicationProfileEntity` by `user_id` (`profile_name`)."""
    clean_uid = user_id.strip()
    if not clean_uid:
        return None
    with get_sql_session() as db:
        row = db.get(UserApplicationProfileEntity, clean_uid)
        if row is None:
            return None
        return serialize_application_profile(row)


def upsert_application_profile(user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Creates or updates `UserApplicationProfileEntity` for `user_id`."""
    clean_uid = user_id.strip()
    if not clean_uid:
        raise ValueError("user_id cannot be empty")

    with get_sql_session() as db:
        row = db.get(UserApplicationProfileEntity, clean_uid)
        if row is None:
            row = UserApplicationProfileEntity(user_id=clean_uid)
            db.add(row)

        for field in _SCALAR_FIELDS:
            if field in data:
                setattr(row, field, data[field])

        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return serialize_application_profile(row)


def sync_application_profile_from_json(
    json_path: str | Path = DEFAULT_APPLICATION_PROFILE_JSON,
    user_id: Optional[str] = None,
) -> dict[str, Any]:
    """Reads a local JSON form-profile file and upserts it into SQLite."""
    path = Path(json_path)
    if not path.exists():
        raise FileNotFoundError(f"Application profile JSON not found: {path}")

    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Application profile JSON must be an object: {path}")

    target_uid = (user_id or str(payload.get("user_id") or "")).strip()
    if not target_uid:
        raise ValueError(f"Missing 'user_id' in {path} and no fallback user_id supplied")

    return upsert_application_profile(target_uid, payload)


def find_missing_profile_fields(profile: Optional[dict[str, Any]]) -> list[str]:
    """Returns recommended form fields that are still unset or blank."""
    if not profile:
        return list(RECOMMENDED_FORM_FIELDS)

    missing: list[str] = []
    for field in RECOMMENDED_FORM_FIELDS:
        val = profile.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(field)
    return missing

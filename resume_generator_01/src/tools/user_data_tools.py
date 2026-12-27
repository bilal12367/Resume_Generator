from contextvars import ContextVar
from typing import Any, Optional

from langchain_core.tools import tool

_ACTIVE_CANDIDATE_DATA: ContextVar[dict[str, Any]] = ContextVar(
    "_active_candidate_data",
    default={},
)

_SKIP_METADATA_KEYS: frozenset[str] = frozenset({"updated_at", "user_id"})


def _deep_merge_dicts(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge_dicts(merged[k], v)
        elif v is not None and v != "":
            merged[k] = v
        elif k not in merged:
            merged[k] = v
    return merged


def build_candidate_data_map(
    application_profile: Optional[dict[str, Any]] = None,
    ats_json: Optional[dict[str, Any]] = None,
    user_data: Optional[dict[str, Any]] = None,
    user_answers: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Combines form profile, tailored ATS JSON, base resume JSON, and HITL answers."""
    combined: dict[str, Any] = {}
    if user_data:
        combined = _deep_merge_dicts(combined, user_data)
    if ats_json:
        combined = _deep_merge_dicts(combined, ats_json)
    if application_profile:
        cleaned_profile = {
            k: v for k, v in application_profile.items() if k not in _SKIP_METADATA_KEYS
        }
        custom_answers = cleaned_profile.pop("custom_answers_json", None)
        combined = _deep_merge_dicts(combined, cleaned_profile)
        if isinstance(custom_answers, dict) and custom_answers:
            combined = _deep_merge_dicts(combined, custom_answers)
    if user_answers:
        combined = _deep_merge_dicts(combined, user_answers)
    return combined


def _flatten_fields(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flattens nested dictionaries into dot-notation keys while preserving lists intact."""
    flat: dict[str, Any] = {}
    for k, v in data.items():
        full_key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and v:
            flat.update(_flatten_fields(v, full_key))
        else:
            flat[full_key] = v
    return flat


def set_user_data_context(candidate_data: Optional[dict[str, Any]]) -> Any:
    """Binds merged candidate profile/resume JSON to the active async context."""
    return _ACTIVE_CANDIDATE_DATA.set(dict(candidate_data or {}))


def reset_user_data_context(token: Any) -> None:
    """Restores the previous candidate data context."""
    _ACTIVE_CANDIDATE_DATA.reset(token)


@tool
def get_user_data_fields() -> dict[str, Any]:
    """Lists all available JSON keys across the candidate's form profile and resume data.

    Call this first before filling forms, then use `get_user_data_field(key)` to fetch
    only the specific fields required by the form.
    """
    data = _ACTIVE_CANDIDATE_DATA.get()
    if not data:
        return {"available_fields": [], "message": "No candidate data loaded in context."}

    flat = _flatten_fields(data)
    non_empty_keys: list[str] = []
    empty_keys: list[str] = []
    for key, val in flat.items():
        is_empty = val is None or val == "" or val == [] or val == {}
        if is_empty:
            empty_keys.append(key)
        else:
            non_empty_keys.append(key)

    return {
        "available_fields": non_empty_keys,
        "unset_fields": empty_keys,
    }


@tool
def get_user_data_field(key: str) -> dict[str, Any]:
    """Fetches the value of a single field key from the candidate's form/resume data.

    Supports exact top-level keys (e.g. 'first_name', 'experience'), dot paths
    (e.g. 'cover_letter.objective'), or unique leaf names (e.g. 'objective').
    """
    data = _ACTIVE_CANDIDATE_DATA.get()
    clean_key = key.strip()
    if not clean_key:
        return {"found": False, "key": key, "error": "key cannot be empty"}
    if not data:
        return {"found": False, "key": key, "error": "No candidate data loaded in context."}

    flat = _flatten_fields(data)

    # 1. Exact flattened match
    if clean_key in flat:
        return {"found": True, "key": clean_key, "value": flat[clean_key]}

    # 2. Exact top-level object match (e.g. 'personal_details', 'cover_letter')
    if clean_key in data:
        return {"found": True, "key": clean_key, "value": data[clean_key]}

    # 3. Case-insensitive / leaf-key match
    lowered = clean_key.lower()
    ci_matches = [k for k in flat if k.lower() == lowered]
    if len(ci_matches) == 1:
        matched = ci_matches[0]
        return {"found": True, "key": matched, "value": flat[matched]}

    leaf_matches = [k for k in flat if k.rsplit(".", 1)[-1].lower() == lowered]
    if len(leaf_matches) == 1:
        matched = leaf_matches[0]
        return {"found": True, "key": matched, "value": flat[matched]}
    if len(leaf_matches) > 1:
        return {
            "found": True,
            "key": clean_key,
            "matches": {m: flat[m] for m in leaf_matches},
        }

    return {
        "found": False,
        "key": clean_key,
        "error": f"Field '{clean_key}' not found. Call get_user_data_fields() to inspect valid keys.",
    }

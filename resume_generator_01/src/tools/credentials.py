from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from urllib.parse import urlparse

from langchain_core.tools import BaseTool, tool

from config.dependency import get_sql_session
from entity.jobs import PortalCredentialEntity

_ACTIVE_USER_ID: ContextVar[str] = ContextVar("_cred_active_user_id", default="default")
_ACTIVE_TYPE_TOOL: ContextVar[Optional[BaseTool]] = ContextVar("_cred_active_type_tool", default=None)


def normalize_domain(domain_or_url: str) -> str:
    raw = domain_or_url.strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        netloc = urlparse(raw).netloc
        return netloc.split(":")[0].strip().lower()
    return raw.split("/")[0].split(":")[0].strip().lower()


def set_credential_context(
    user_id: str,
    browser_type_tool: Optional[BaseTool] = None,
) -> tuple[Any, Any]:
    """Binds the active user_id and Playwright `browser_type` MCP tool for credential filling."""
    tok_user = _ACTIVE_USER_ID.set(user_id.strip() or "default")
    tok_tool = _ACTIVE_TYPE_TOOL.set(browser_type_tool)
    return tok_user, tok_tool


def reset_credential_context(tokens: tuple[Any, Any]) -> None:
    tok_user, tok_tool = tokens
    _ACTIVE_USER_ID.reset(tok_user)
    _ACTIVE_TYPE_TOOL.reset(tok_tool)


def upsert_portal_credential(
    user_id: str,
    domain: str,
    username: str,
    password: str,
    notes: str = "",
    owner_user_id: Optional[str] = None,
) -> dict[str, str]:
    clean_domain = normalize_domain(domain)
    if not clean_domain:
        raise ValueError("domain cannot be empty")
    clean_user = user_id.strip() or "default"

    with get_sql_session() as db:
        resolved_owner = owner_user_id
        if resolved_owner is None:
            from service.auth_service import resolve_profile_owner_id

            resolved_owner = resolve_profile_owner_id(db, clean_user)

        q = db.query(PortalCredentialEntity).filter(
            PortalCredentialEntity.user_id == clean_user,
            PortalCredentialEntity.domain == clean_domain,
        )
        if resolved_owner is not None:
            q = q.filter(PortalCredentialEntity.owner_user_id == resolved_owner)
        row = q.first()
        if row is None:
            row = PortalCredentialEntity(
                user_id=clean_user,
                owner_user_id=resolved_owner,
                domain=clean_domain,
                username=username.strip(),
                password=password,
                notes=notes.strip(),
                updated_at=datetime.now(timezone.utc),
            )
            db.add(row)
        else:
            row.username = username.strip()
            if password:
                row.password = password
            row.notes = notes.strip()
            if row.owner_user_id is None and resolved_owner is not None:
                row.owner_user_id = resolved_owner
            row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "user_id": row.user_id,
            "domain": row.domain,
            "username": row.username,
            "notes": row.notes,
            "updated_at": row.updated_at.isoformat() if row.updated_at else "",
        }


def list_portal_credentials(
    user_id: Optional[str] = None,
    owner_user_id: Optional[str] = None,
) -> list[dict[str, str]]:
    with get_sql_session() as db:
        query = db.query(PortalCredentialEntity)
        if owner_user_id is not None:
            query = query.filter(PortalCredentialEntity.owner_user_id == owner_user_id)
        if user_id:
            query = query.filter(PortalCredentialEntity.user_id == user_id.strip())
        rows = query.order_by(PortalCredentialEntity.domain.asc()).all()
        return [
            {
                "id": row.id,
                "user_id": row.user_id,
                "domain": row.domain,
                "username": row.username,
                "has_password": "yes" if bool(row.password) else "no",
                "notes": row.notes,
                "updated_at": row.updated_at.isoformat() if row.updated_at else "",
            }
            for row in rows
        ]


def delete_portal_credential(cred_id: str, owner_user_id: Optional[str] = None) -> bool:
    with get_sql_session() as db:
        row = db.get(PortalCredentialEntity, cred_id)
        if row is None:
            return False
        if owner_user_id is not None and row.owner_user_id != owner_user_id:
            return False
        db.delete(row)
        db.commit()
        return True


def resolve_portal_credential(user_id: str, domain_or_url: str) -> Optional[PortalCredentialEntity]:
    """Resolves the best matching saved credential by exact domain or parent domain suffix."""
    target = normalize_domain(domain_or_url)
    if not target:
        return None

    with get_sql_session() as db:
        rows = (
            db.query(PortalCredentialEntity)
            .filter(PortalCredentialEntity.user_id == user_id)
            .all()
        )
        for row in rows:
            if row.domain == target:
                return row
        # Fallback to parent domain match (e.g. wd5.myworkdayjobs.com -> myworkdayjobs.com)
        best: Optional[PortalCredentialEntity] = None
        best_len = 0
        for row in rows:
            if target.endswith(f".{row.domain}") and len(row.domain) > best_len:
                best = row
                best_len = len(row.domain)
        return best


def _build_browser_type_args(
    type_tool: BaseTool,
    target_ref: str,
    text: str,
    element_description: str,
) -> dict[str, Any]:
    schema = getattr(type_tool, "args_schema", None)
    fields: set[str] = set()
    if isinstance(schema, dict):
        fields = set((schema.get("properties") or {}).keys())
    elif hasattr(schema, "model_fields"):
        fields = set(getattr(schema, "model_fields").keys())

    payload: dict[str, Any] = {"ref": target_ref, "text": text}
    if not fields or "element" in fields:
        payload["element"] = element_description
    if "target" in fields and "ref" not in fields:
        payload.pop("ref", None)
        payload["target"] = target_ref
    return payload


@tool
def list_saved_credentials() -> list[dict[str, str]]:
    """Lists saved portal login domains and usernames (without exposing passwords) for the active user."""
    user_id = _ACTIVE_USER_ID.get()
    return [
        {
            "domain": item["domain"],
            "username": item["username"],
            "has_password": item["has_password"],
            "notes": item["notes"],
        }
        for item in list_portal_credentials(user_id=user_id)
    ]


@tool
async def fill_saved_credential(
    domain: str,
    field_type: Literal["username", "password"],
    target_ref: str,
    element_description: str = "",
) -> str:
    """Types a saved portal username or password into a Playwright input ref without exposing the secret.

    Args:
        domain: Portal domain or URL (e.g. 'myworkdayjobs.com' or 'linkedin.com').
        field_type: Either 'username' or 'password'.
        target_ref: Exact element ref from the latest Playwright snapshot or find result.
        element_description: Short description of the target field (e.g. 'Password input').
    """
    user_id = _ACTIVE_USER_ID.get()
    type_tool = _ACTIVE_TYPE_TOOL.get()
    if type_tool is None:
        return "ERROR: Playwright browser_type tool is not active in the current session."

    cred = resolve_portal_credential(user_id, domain)
    if cred is None:
        return f"NO_CREDENTIAL: No saved credentials found for user='{user_id}' domain='{normalize_domain(domain)}'."

    secret = cred.username if field_type == "username" else cred.password
    if not secret:
        return f"MISSING_FIELD: Saved credential for '{cred.domain}' has no {field_type}."

    desc = element_description or f"{cred.domain} {field_type} field"
    args = _build_browser_type_args(type_tool, target_ref=target_ref, text=secret, element_description=desc)
    await type_tool.ainvoke(args)
    return f"Filled saved {field_type} for domain '{cred.domain}' into ref='{target_ref}'."

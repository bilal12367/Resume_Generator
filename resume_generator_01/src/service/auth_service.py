from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Any, Optional

from fastapi import Cookie, HTTPException, Response, status
from sqlalchemy.orm import Session

from config.dependency import get_sql_session
from entity.auth import AuthSessionEntity, UserEntity
from entity.jobs import (
    GeneratedResumePDFEntity,
    JobApplicationEntity,
    JobDescription,
    PortalCredentialEntity,
    UserResumeATSEntity,
)
from entity.user_data import UserApplicationProfileEntity, UserDataEntity

SESSION_COOKIE_NAME = "ats_session"
SESSION_TTL_DAYS = 14
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_email_format(email: str) -> str:
    cleaned = normalize_email(email)
    local, sep, domain = cleaned.partition("@")
    if not sep or not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("Please enter a valid email address")
    return cleaned


def hash_password(password: str) -> str:
    if len(password) < 6:
        raise ValueError("Password must be at least 6 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=32,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, n_s, r_s, p_s, salt_hex, digest_hex = stored_hash.split("$", 5)
        if algo != "scrypt":
            return False
        candidate = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=32,
        )
        return hmac.compare_digest(candidate, bytes.fromhex(digest_hex))
    except (ValueError, TypeError):
        return False


def _hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def claim_unowned_records_for_user(db: Session, user_id: str) -> None:
    """Assigns pre-auth legacy SQLite records with NULL ownership to the first registered user."""
    for model in (
        UserDataEntity,
        UserApplicationProfileEntity,
        UserResumeATSEntity,
        GeneratedResumePDFEntity,
        PortalCredentialEntity,
        JobApplicationEntity,
    ):
        db.query(model).filter(model.owner_user_id.is_(None)).update(
            {model.owner_user_id: user_id},
            synchronize_session=False,
        )

    # Only claim manual or already-processed job_descriptions so public LinkedIn cache stays shared
    processed_jids = {
        jid
        for (jid,) in (
            db.query(UserResumeATSEntity.job_id).filter(UserResumeATSEntity.owner_user_id == user_id).all()
            + db.query(GeneratedResumePDFEntity.job_id).filter(GeneratedResumePDFEntity.owner_user_id == user_id).all()
            + db.query(JobApplicationEntity.job_id).filter(JobApplicationEntity.owner_user_id == user_id).all()
        )
        if jid
    }
    unowned_jds = db.query(JobDescription).filter(JobDescription.created_by_user_id.is_(None)).all()
    for jd in unowned_jds:
        if not jd.job_id.isdigit() or jd.job_id in processed_jids:
            jd.created_by_user_id = user_id


def register_user(email: str, password: str, display_name: str = "") -> UserEntity:
    clean_email = validate_email_format(email)
    pw_hash = hash_password(password)
    clean_name = display_name.strip() or clean_email.split("@")[0]

    with get_sql_session() as db:
        existing = db.query(UserEntity).filter(UserEntity.email == clean_email).first()
        if existing is not None:
            raise ValueError("An account with this email already exists")

        is_first_user = db.query(UserEntity).count() == 0
        user = UserEntity(
            email=clean_email,
            display_name=clean_name,
            password_hash=pw_hash,
            is_active=True,
        )
        db.add(user)
        db.flush()

        if is_first_user:
            claim_unowned_records_for_user(db, user.id)

        db.commit()
        db.refresh(user)
        return user


def authenticate_user(email: str, password: str) -> Optional[UserEntity]:
    clean_email = normalize_email(email)
    with get_sql_session() as db:
        user = db.query(UserEntity).filter(UserEntity.email == clean_email).first()
        if user is None or not user.is_active:
            return None
        if not verify_password(password, user.password_hash):
            return None
        return user


def create_auth_session(user_id: str) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=SESSION_TTL_DAYS)
    with get_sql_session() as db:
        db.add(
            AuthSessionEntity(
                token_hash=_hash_session_token(raw_token),
                user_id=user_id,
                expires_at=expires,
                created_at=now,
            )
        )
        db.commit()
    return raw_token


def delete_auth_session(raw_token: Optional[str]) -> None:
    if not raw_token:
        return
    token_hash = _hash_session_token(raw_token)
    with get_sql_session() as db:
        row = db.get(AuthSessionEntity, token_hash)
        if row is not None:
            db.delete(row)
            db.commit()


def set_session_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
        max_age=SESSION_TTL_DAYS * 24 * 60 * 60,
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def get_user_by_session_token(raw_token: Optional[str]) -> Optional[UserEntity]:
    if not raw_token:
        return None
    token_hash = _hash_session_token(raw_token)
    now = datetime.now(timezone.utc)
    with get_sql_session() as db:
        sess = db.get(AuthSessionEntity, token_hash)
        if sess is None:
            return None
        if _as_utc(sess.expires_at) <= now:
            db.delete(sess)
            db.commit()
            return None
        user = db.get(UserEntity, sess.user_id)
        if user is None or not user.is_active:
            return None
        return user


def get_current_user(
    session_token: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> UserEntity:
    user = get_user_by_session_token(session_token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


def serialize_auth_user(user: UserEntity) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "created_at": user.created_at.isoformat() if user.created_at else "",
    }


def resolve_profile_owner_id(db: Session, profile_name: str) -> Optional[str]:
    """Looks up the owning account ID for a profile (`UserDataEntity.session_id`)."""
    clean = profile_name.strip()
    if not clean:
        return None
    row = db.get(UserDataEntity, clean)
    return row.owner_user_id if row is not None else None

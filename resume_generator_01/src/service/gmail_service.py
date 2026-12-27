from contextvars import ContextVar
import email
from email.header import decode_header
import imaplib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Literal
from langchain_core.tools import tool
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_CURRENT_DIR = Path(__file__).resolve().parent
_SRC_DIR = _CURRENT_DIR.parent
_PROJECT_DIR = _SRC_DIR.parent
_ENV_FILES = [
    _PROJECT_DIR / ".env",
    _SRC_DIR / ".env",
    Path(".env"),
    Path("volt/web_crawler_project/.env"),
]

_GMAIL_CREDS_CTX: ContextVar[Optional[tuple[str, str]]] = ContextVar("_gmail_creds_ctx", default=None)


def set_gmail_context(gmail_user: Optional[str], google_app_password: Optional[str]):
    """Binds optional per-user Gmail IMAP credentials for the active async context."""
    user = (gmail_user or "").strip()
    pw = (google_app_password or "").replace(" ", "").strip()
    if user and pw:
        return _GMAIL_CREDS_CTX.set((user, pw))
    return _GMAIL_CREDS_CTX.set(None)


def reset_gmail_context(token: Any) -> None:
    _GMAIL_CREDS_CTX.reset(token)


class GmailConfig(BaseSettings):
    """Configuration for Gmail IMAP access using an App Password."""
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore"
    )

    GMAIL_USER: str = Field(
        default="",
        description="Your Gmail address (e.g. user@gmail.com)"
    )
    GOOGLE_APP_PASSWORD: str = Field(
        default="",
        description="16-character Google App Password (e.g. abcd efgh ijkl mnop)"
    )
    GMAIL_IMAP_SERVER: str = Field(
        default="imap.gmail.com",
        description="Gmail IMAP server host"
    )
    GMAIL_IMAP_PORT: int = Field(
        default=993,
        description="Gmail IMAP SSL port"
    )


class GmailService:
    """Service to connect and fetch emails from Gmail over IMAP using an App Password."""

    def __init__(self, config: Optional[GmailConfig] = None) -> None:
        self.config = config or GmailConfig()

    def _clean_text(self, text: str) -> str:
        """Helper to remove excessive newlines and whitespace."""
        text = re.sub(r"<[^>]+>", " ", text)  # Strip HTML tags if present
        return " ".join(text.split())

    def _decode_header_value(self, header_raw: Optional[str]) -> str:
        """Decodes MIME encoded header strings (e.g. UTF-8 / Base64 subjects)."""
        if not header_raw:
            return ""
        decoded_parts = decode_header(header_raw)
        result = []
        for content, encoding in decoded_parts:
            if isinstance(content, bytes):
                result.append(content.decode(encoding or "utf-8", errors="replace"))
            else:
                result.append(str(content))
        return "".join(result)

    def _calculate_relevance(self, email_item: Dict[str, Any], query: str, recency_rank: int) -> float:
        """Calculates a relevance score for an email based on the query."""
        if not query:
            return float(recency_rank)

        # Extract search terms (ignore operators like is:unread, from:, etc.)
        tokens = [t.lower() for t in query.split() if ":" not in t]
        if not tokens:
            tokens = [query.lower()]

        score = 0.0
        subject = email_item.get("subject", "").lower()
        sender = email_item.get("from", "").lower()
        snippet = email_item.get("snippet", "").lower()

        for token in tokens:
            if token in subject:
                score += 50.0
            if token in sender:
                score += 30.0
            score += snippet.count(token) * 10.0

        # Small recency tiebreaker (newer emails score slightly higher)
        score += recency_rank * 0.1
        return score

    def fetch_latest_emails(
        self,
        max_results: int = 5,
        query: str = "",
        sort_by: Literal['recent', 'relevant'] = "recent",
        max_snippet_chars: int = 1800,
        gmail_user: Optional[str] = None,
        google_app_password: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Connects via SSL IMAP and fetches emails.

        Args:
            max_results: Number of emails to retrieve (1 to 25).
            query: Optional search query (e.g. 'IBM', 'from:Deloitte', 'is:unread', 'is:important').
            sort_by: 'recent' (default, chronological) or 'relevant' (ranks by query relevance in subject/sender/body).
            max_snippet_chars: Maximum cleaned body characters returned per email.
        """
        ctx_creds = _GMAIL_CREDS_CTX.get()
        user = (gmail_user or (ctx_creds[0] if ctx_creds else "") or self.config.GMAIL_USER).strip()
        app_password = (
            (google_app_password or (ctx_creds[1] if ctx_creds else "") or self.config.GOOGLE_APP_PASSWORD)
            .replace(" ", "")
            .strip()
        )

        if not user or not app_password:
            raise ValueError(
                "Gmail credentials not configured!\n"
                "Please set GMAIL_USER and GMAIL_APP_PASSWORD in your .env file.\n"
                "Tip: Generate a 16-character App Password at https://myaccount.google.com/apppasswords"
            )

        max_results = max(1, min(max_results, 25))

        # Connect to Gmail via SSL
        mail = imaplib.IMAP4_SSL(self.config.GMAIL_IMAP_SERVER, self.config.GMAIL_IMAP_PORT)
        try:
            mail.login(user, app_password)
            mail.select("inbox")

            # Search criterion: use Gmail's native X-GM-RAW search engine for full query support
            clean_query = query.strip()
            if not clean_query:
                status, response = mail.search(None, "ALL")
            else:
                escaped_q = clean_query.replace('"', '\\"')
                status, response = mail.search(None, "X-GM-RAW", f'"{escaped_q}"')
                if status != "OK":
                    # Fallback to standard IMAP TEXT search if server doesn't support X-GM-RAW
                    status, response = mail.search(None, "TEXT", f'"{clean_query}"')

            if status != "OK" or not response or not response[0]:
                return []

            msg_ids = response[0].split()
            if not msg_ids:
                return []

            # Candidate slice: If ranking by relevance, sample a wider pool of matches to score
            is_relevant_sort = (sort_by.lower() == "relevant")
            sample_size = min(len(msg_ids), max(max_results * 4, 30)) if is_relevant_sort else max_results

            target_ids = msg_ids[-sample_size:]
            target_ids.reverse()

            results = []
            for rank_idx, msg_id in enumerate(target_ids):
                status, msg_data = mail.fetch(msg_id, "(RFC822)")
                if status != "OK" or not msg_data:
                    continue

                for response_part in msg_data:
                    if not isinstance(response_part, tuple):
                        continue

                    raw_email = response_part[1]
                    parsed_msg = email.message_from_bytes(raw_email)

                    # Extract metadata headers
                    subject = self._decode_header_value(parsed_msg.get("Subject", "(No Subject)"))
                    sender = self._decode_header_value(parsed_msg.get("From", "Unknown"))
                    date = parsed_msg.get("Date", "")

                    # Extract plain text body, falling back to text/html when needed
                    raw_body = ""
                    html_fallback = ""
                    if parsed_msg.is_multipart():
                        for part in parsed_msg.walk():
                            content_type = part.get_content_type()
                            content_disposition = part.get("Content-Disposition", "")
                            if "attachment" in content_disposition:
                                continue
                            if content_type == "text/plain" and not raw_body:
                                payload = part.get_payload(decode=True)
                                if payload:
                                    # pyrefly: ignore[missing-attribute]
                                    raw_body = payload.decode(errors="replace")
                            elif content_type == "text/html" and not html_fallback:
                                payload = part.get_payload(decode=True)
                                if payload:
                                    # pyrefly: ignore[missing-attribute]
                                    html_fallback = payload.decode(errors="replace")
                    else:
                        payload = parsed_msg.get_payload(decode=True)
                        if payload:
                            # pyrefly: ignore[missing-attribute]
                            raw_body = payload.decode(errors="replace")

                    effective_body = raw_body or html_fallback
                    urls = re.findall(r"https?://[^\s<>\"']+", effective_body)
                    dedup_urls: list[str] = []
                    for u in urls:
                        clean_u = u.rstrip(").,;")
                        if clean_u not in dedup_urls:
                            dedup_urls.append(clean_u)
                    cleaned_body = self._clean_text(effective_body)
                    otp_matches = re.findall(r"\b\d{4,8}\b", cleaned_body)
                    dedup_otps: list[str] = []
                    for code in otp_matches:
                        if code not in dedup_otps:
                            dedup_otps.append(code)

                    snippet = cleaned_body[:max_snippet_chars]

                    email_item = {
                        "id": msg_id.decode(),
                        "from": sender,
                        "subject": subject,
                        "date": date,
                        "snippet": snippet,
                        "otp_codes": dedup_otps[:8],
                        "verification_links": dedup_urls[:10],
                    }

                    if is_relevant_sort:
                        # Compute relevance score (recency index acts as tiebreaker)
                        recency_weight = sample_size - rank_idx
                        email_item["_relevance_score"] = self._calculate_relevance(
                            email_item, clean_query, recency_weight
                        )

                    results.append(email_item)

            if is_relevant_sort:
                # Sort descending by relevance score
                results.sort(key=lambda x: x.get("_relevance_score", 0), reverse=True)
                for item in results:
                    item.pop("_relevance_score", None)  # Clean internal score key

            return results[:max_results]
        finally:
            try:
                mail.close()
            except Exception:
                pass
            try:
                mail.logout()
            except Exception:
                pass


# Global singleton instance for the tool
_gmail_service_instance = GmailService()


@tool
def read_latest_emails(
    max_results: int = 5,
    query: str = "",
    sort_by: str = "recent"
) -> List[Dict[str, Any]]:
    """Reads emails from the user's Gmail inbox using an App Password over IMAP.

    Args:
        max_results: Maximum number of emails to retrieve (default is 5, max 25).
        query: Optional search filter (e.g. 'IBM', 'from:github', 'is:unread', 'is:important').
        sort_by: Sort order - 'recent' (default, newest first) or 'relevant' (ranks by keyword relevance).

    Returns:
        A list of dictionaries containing 'id', 'from', 'subject', 'date', and 'snippet'.
    """
    return _gmail_service_instance.fetch_latest_emails(
        max_results=max_results,
        query=query,
        # pyrefly: ignore[bad-argument-type]
        sort_by=sort_by,
    )


@tool
def read_verification_email(
    query: str = "verification OR code OR OTP OR confirm OR password",
    max_results: int = 5,
) -> List[Dict[str, Any]]:
    """Reads recent Gmail messages and extracts OTP codes and verification links.

    Args:
        query: Search query such as a portal/company name (e.g. 'Workday', 'Greenhouse', 'from:linkedin').
        max_results: Number of recent matching emails to inspect (default 5).
    """
    return _gmail_service_instance.fetch_latest_emails(
        max_results=max_results,
        query=query,
        sort_by="recent",
        max_snippet_chars=2400,
    )

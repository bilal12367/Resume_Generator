from pathlib import Path
from typing import Literal

from langchain_core.tools import tool

DEFAULT_MEMORY_DIR = Path(__file__).resolve().parent.parent / "memory"


def _memory_path(domain: str, memory_dir: Path = DEFAULT_MEMORY_DIR) -> Path:
    clean = domain.strip().lower()
    if not clean or "/" in clean or "\\" in clean or ":" in clean or ".." in clean:
        raise ValueError(
            f"Pass a pure lowercase domain name (e.g. 'southasiacareers.deloitte.com'), not a URL or path: {domain!r}"
        )
    return memory_dir / f"{clean}.md"


@tool
def get_site_memory(domain: str) -> str:
    """Reads the saved navigation playbook markdown for a given domain.

    Args:
        domain: Pure lowercase domain name only, without scheme or path.
            Do not pass a full URL.
            Example:
                Full URL: https://southasiacareers.deloitte.com/go/Deloitte-India/718244/
                Pass:     southasiacareers.deloitte.com
    """
    try:
        path = _memory_path(domain)
    except ValueError as exc:
        return str(exc)

    if not path.exists():
        return "The domain memory doesn't exist, navigating for first time."

    return path.read_text(encoding="utf-8")


@tool
def write_site_memory(
    domain: str,
    mode: Literal["append", "write"],
    content: str,
) -> str:
    """Writes or appends navigation memory markdown for a given domain.

    Args:
        domain: Pure lowercase domain name only, without scheme or path.
            Do not pass a full URL.
            Example:
                Full URL: https://southasiacareers.deloitte.com/go/Deloitte-India/718244/
                Pass:     southasiacareers.deloitte.com
        mode: 'append' to add to existing memory, or 'write' to overwrite it.
        content: Markdown content to save for the domain.
    """
    try:
        path = _memory_path(domain)
        path.parent.mkdir(parents=True, exist_ok=True)

        if mode == "append" and path.exists():
            existing = path.read_text(encoding="utf-8")
            prefix = "\n" if existing and not existing.endswith("\n") else ""
            with path.open("a", encoding="utf-8") as f:
                f.write(prefix + content)
        else:
            path.write_text(content, encoding="utf-8")

        return f"Memory saved successfully to {path.name}!"
    except Exception as exc:
        return f"Failed to save the memory for domain {domain}: {exc}"

import importlib
import logging
import sys
import types
from typing import Any, Optional, cast

from langchain_core.runnables import RunnableConfig


## Dependencies
from config.langfuse_config import LangfuseConfig

logger = logging.getLogger("observability.langfuse")

_SHIM_APPLIED = False


def _ensure_langchain_v1_compat() -> None:
    """Provides lightweight module aliases so `langfuse<3` works with `langchain>=1.0`.

    Langfuse v2's LangChain callback module imports `langchain.callbacks.base`,
    `langchain.schema.agent`, and `langchain.schema.document`, which were moved
    to `langchain_core` in LangChain v1+.
    """
    global _SHIM_APPLIED
    if _SHIM_APPLIED:
        return

    try:
        importlib.import_module("langchain.callbacks.base")
        importlib.import_module("langchain.schema.agent")
        importlib.import_module("langchain.schema.document")
    except ImportError:
        from langchain_core.agents import AgentAction, AgentFinish
        from langchain_core.callbacks.base import BaseCallbackHandler
        from langchain_core.documents import Document

        if "langchain.callbacks" not in sys.modules:
            cb_mod = types.ModuleType("langchain.callbacks")
            cb_base_mod = types.ModuleType("langchain.callbacks.base")
            cb_base_mod.BaseCallbackHandler = BaseCallbackHandler  # type: ignore[attr-defined]
            cb_mod.base = cb_base_mod  # type: ignore[attr-defined]
            sys.modules["langchain.callbacks"] = cb_mod
            sys.modules["langchain.callbacks.base"] = cb_base_mod

        if "langchain.schema" not in sys.modules:
            sc_mod = types.ModuleType("langchain.schema")
            sc_agent_mod = types.ModuleType("langchain.schema.agent")
            sc_agent_mod.AgentAction = AgentAction  # type: ignore[attr-defined]
            sc_agent_mod.AgentFinish = AgentFinish  # type: ignore[attr-defined]
            sc_doc_mod = types.ModuleType("langchain.schema.document")
            sc_doc_mod.Document = Document  # type: ignore[attr-defined]
            sc_mod.agent = sc_agent_mod  # type: ignore[attr-defined]
            sc_mod.document = sc_doc_mod  # type: ignore[attr-defined]
            sys.modules["langchain.schema"] = sc_mod
            sys.modules["langchain.schema.agent"] = sc_agent_mod
            sys.modules["langchain.schema.document"] = sc_doc_mod

    _SHIM_APPLIED = True


def is_langfuse_enabled(config: Optional[LangfuseConfig] = None) -> bool:
    """Returns True when Langfuse credentials are configured and not explicitly disabled."""
    cfg = config or LangfuseConfig()
    return cfg.is_enabled


def _mask_base64_media(*, data: Any) -> Any:
    """Strips inline base64 image payloads before Langfuse media upload runs."""
    if isinstance(data, str):
        if data.startswith("data:image/") and ";base64," in data[:64]:
            mime = data[5 : data.index(";base64,")]
            return f"[{mime} base64 omitted — saved locally]"
        return data
    if isinstance(data, dict):
        item_type = data.get("type")
        if isinstance(item_type, str) and item_type in {"base64", "image", "media"} and isinstance(data.get("data"), str):
            return {
                k: (
                    "[image base64 omitted — saved locally]"
                    if k == "data"
                    else _mask_base64_media(data=v)
                )
                for k, v in data.items()
            }
        return {k: _mask_base64_media(data=v) for k, v in data.items()}
    if isinstance(data, list):
        return [_mask_base64_media(data=item) for item in data]
    if isinstance(data, tuple):
        return tuple(_mask_base64_media(data=item) for item in data)
    return data


def make_langfuse_handler(
    session_id: str,
    trace_name: str,
    user_id: Optional[str] = None,
    tags: Optional[list[str]] = None,
    metadata: Optional[dict[str, Any]] = None,
    config: Optional[LangfuseConfig] = None,
) -> Optional[Any]:
    """Creates a fresh Langfuse `CallbackHandler` for a single run/request.

    Returns `None` if Langfuse is disabled, credentials are unset, or initialization fails,
    allowing callers to pass callbacks safely without disrupting application logic.
    """
    cfg = config or LangfuseConfig()
    if not cfg.is_enabled:
        logger.debug("Langfuse is disabled or credentials are missing; skipping handler creation.")
        return None

    try:
        _ensure_langchain_v1_compat()
        from langfuse.callback import CallbackHandler

        return CallbackHandler(
            public_key=cfg.LANGFUSE_PUBLIC_KEY.strip(),
            secret_key=cfg.LANGFUSE_SECRET_KEY.strip(),
            host=cfg.host,
            session_id=session_id,
            trace_name=trace_name,
            user_id=user_id,
            tags=tags,
            metadata=metadata,
            mask=_mask_base64_media,
        )
    except Exception as exc:
        logger.warning(f"Failed to initialize Langfuse CallbackHandler: {exc}")
        return None


def build_runnable_config(
    base_config: Optional[RunnableConfig | dict[str, Any]] = None,
    handler: Optional[Any] = None,
    thread_id: Optional[str] = None,
) -> RunnableConfig:
    """Builds a LangChain/LangGraph runnable config with optional thread_id and callbacks."""
    cfg: dict[str, Any] = dict(base_config) if base_config else {}

    if thread_id is not None:
        configurable = dict(cfg.get("configurable") or {})
        configurable.setdefault("thread_id", thread_id)
        cfg["configurable"] = configurable

    if handler is not None:
        existing = list(cfg.get("callbacks") or [])
        if handler not in existing:
            existing.append(handler)
        cfg["callbacks"] = existing

    return cast(RunnableConfig, cfg)


def extract_langgraph_callbacks(runtime: Optional[Any] = None) -> list[Any]:
    """Extracts active LangChain/Langfuse callbacks from the current LangGraph runtime/config."""
    if runtime is not None:
        rt_config = getattr(runtime, "config", None)
        if isinstance(rt_config, dict):
            cbs = rt_config.get("callbacks")
            if isinstance(cbs, list) and cbs:
                return list(cbs)
            if cbs is not None and not isinstance(cbs, list):
                return [cbs]

    try:
        from langgraph.config import get_config

        cfg = get_config()
        if isinstance(cfg, dict):
            cbs = cfg.get("callbacks")
            if isinstance(cbs, list) and cbs:
                return list(cbs)
            if cbs is not None and not isinstance(cbs, list):
                return [cbs]
    except Exception:
        pass

    return []


def log_langfuse_event(
    name: str,
    metadata: Optional[dict[str, Any]] = None,
    level: str = "DEFAULT",
    status_message: Optional[str] = None,
    config: Optional[RunnableConfig | dict[str, Any]] = None,
) -> None:
    """Logs a custom event/dict to the active Langfuse trace inside a LangGraph node."""
    try:
        candidates: list[Any] = []
        if isinstance(config, dict):
            cbs = config.get("callbacks")
            candidates.extend(
                getattr(cbs, "handlers", cbs if isinstance(cbs, list) else [cbs] if cbs is not None else [])
            )
        from langgraph.config import get_config

        try:
            cbs = get_config().get("callbacks")
            candidates.extend(getattr(cbs, "handlers", cbs if isinstance(cbs, list) else []))
        except Exception:
            pass

        for handler in candidates:
            trace = getattr(handler, "trace", None)
            if trace is not None:
                trace.event(
                    name=name,
                    metadata=metadata,
                    level=level,
                    status_message=status_message,
                )
                return
    except Exception:
        pass


def flush_langfuse(handler: Optional[Any] = None) -> None:
    """Flushes buffered Langfuse spans/events without raising on shutdown."""
    if handler is None:
        return
    flush_fn = getattr(handler, "flush", None)
    if callable(flush_fn):
        try:
            flush_fn()
        except Exception as exc:
            logger.warning(f"Failed to flush Langfuse handler: {exc}")

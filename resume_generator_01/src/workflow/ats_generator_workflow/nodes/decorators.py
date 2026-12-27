import functools
import inspect
import logging
from typing import Any, Optional

from langgraph.errors import GraphBubbleUp

from config.observability import log_langfuse_event
from workflow.ats_generator_workflow.state import (
    AtsGraphState,
    AtsWorkerState,
    JobPipelineState,
)

logger = logging.getLogger(__name__)


def _extract_node_state(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    if "state" in kwargs:
        return kwargs["state"]
    for arg in args:
        if isinstance(arg, (AtsWorkerState, AtsGraphState, JobPipelineState)):
            return arg
    return None


def _extract_node_config(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Optional[dict[str, Any]]:
    if isinstance(kwargs.get("config"), dict):
        return kwargs["config"]
    for arg in args:
        if isinstance(arg, dict) and ("callbacks" in arg or "configurable" in arg):
            return arg
    return None


def _build_error_update(node_name: str, state: Any, exc: Exception) -> dict[str, Any]:
    job_id = getattr(state, "job_id", "") if state is not None else ""
    reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    payload: dict[str, Any] = {
        "errors": [
            {
                "job_id": job_id or "batch",
                "node": node_name,
                "error": reason,
            }
        ]
    }
    if isinstance(state, AtsWorkerState):
        payload["status"] = "ERROR"
    return payload


def _handle_node_exception(
    node_name: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    exc: Exception,
) -> dict[str, Any]:
    state = _extract_node_state(args, kwargs)
    config = _extract_node_config(args, kwargs)
    logger.exception("Node %s failed for job_id=%s", node_name, getattr(state, "job_id", ""))
    payload = _build_error_update(node_name, state, exc)
    err_entry = payload["errors"][0]
    log_langfuse_event(
        "node_error",
        metadata=err_entry,
        level="ERROR",
        status_message=err_entry["error"],
        config=config,
    )
    return payload


def handle_errors(func):
    """Wraps sync or async node handlers to capture failures into graph `errors` state."""
    node_name = getattr(func, "__qualname__", getattr(func, "__name__", "unknown"))

    if inspect.iscoroutinefunction(func):
        @functools.wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
            try:
                return await func(*args, **kwargs)
            except GraphBubbleUp:
                raise
            except Exception as exc:
                return _handle_node_exception(node_name, args, kwargs, exc)

        return async_wrapper

    @functools.wraps(func)
    def sync_wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return func(*args, **kwargs)
        except GraphBubbleUp:
            raise
        except Exception as exc:
            return _handle_node_exception(node_name, args, kwargs, exc)

    return sync_wrapper

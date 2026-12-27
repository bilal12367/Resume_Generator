import json
import logging
import re
from typing import Any, Optional

from langchain_core.runnables import RunnableConfig

from agents.browser_agent import BrowserAgent, DEFAULT_PLAYWRIGHT_MCP_URL
from agents.prompt import JOB_APPLY_AGENT_PROMPT
from config.observability import build_runnable_config, log_langfuse_event
from tools.user_data_tools import build_candidate_data_map
from workflow.job_apply_workflow.state import JobApplyState

logger = logging.getLogger(__name__)

_VALID_AGENT_STATUSES = {
    "READY_TO_SUBMIT",
    "NEEDS_INPUT",
    "NEEDS_USER",
    "SUBMITTED",
    "FAILED",
}


def _extract_agent_json(raw_text: str) -> dict[str, Any]:
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    candidate = fence_match.group(1) if fence_match else ""
    if not candidate:
        start = cleaned.rfind("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            candidate = cleaned[start : end + 1]
    if candidate:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {"status": "NEEDS_USER", "summary": cleaned[:1000]}


def _build_apply_prompt(state: JobApplyState) -> str:
    effective_auto_submit = state.auto_submit or state.submit_approved
    parts = [
        f"Apply to the following job posting on portal '{state.portal_domain}':",
        f"- Job ID: {state.job_id}",
        f"- Job Title: {state.job_title or 'Not specified'}",
        f"- Company: {state.company_name or 'Not specified'}",
        f"- Job URL: {state.job_url}",
        f"- Resume PDF Path (for browser_file_upload): {state.container_pdf_path or 'Not available'}",
        f"- auto_submit: {'true' if effective_auto_submit else 'false'}",
        "",
        "Candidate Profile & Resume Data:",
        "Do NOT expect full candidate JSON inline. Call `get_user_data_fields()` first to see all available keys (covering form/personal details and resume history), then call `get_user_data_field(key)` to retrieve only the fields you need.",
    ]
    if state.user_answers:
        parts.extend([
            "",
            "Additional Screening Answers Provided by User:",
            json.dumps(state.user_answers, indent=2),
        ])
    if effective_auto_submit:
        parts.append(
            "\nThe user has approved final submission. Complete any remaining answers and submit the application."
        )
    else:
        parts.append(
            "\nFill all fields and attach the resume PDF, then STOP right before clicking the final Submit button and report status READY_TO_SUBMIT."
        )
    return "\n".join(parts)


class ApplyAgentNode:
    """Runs BrowserAgent with Playwright MCP, credential vault, and Gmail tools."""

    async def __call__(self, state: JobApplyState, config: RunnableConfig) -> dict[str, Any]:
        if state.status == "FAILED":
            return {}

        mcp_url = state.mcp_url or DEFAULT_PLAYWRIGHT_MCP_URL
        thread_id = str((config.get("configurable") or {}).get("thread_id") or f"apply_{state.job_id}")
        agent_cfg = dict(build_runnable_config(base_config=config, thread_id=thread_id))
        raw_meta = agent_cfg.get("metadata")
        merged_meta: dict[str, Any] = dict(raw_meta) if isinstance(raw_meta, dict) else {}
        merged_meta.update({
            "job_id": state.job_id,
            "portal_domain": state.portal_domain,
            "job_url": state.job_url,
        })
        agent_cfg["metadata"] = merged_meta
        prompt = _build_apply_prompt(state)

        candidate_data = build_candidate_data_map(
            application_profile=state.application_profile,
            ats_json=state.ats_json,
            user_data=state.user_data,
            user_answers=state.user_answers,
        )
        screenshot_dir = state.screenshot_dir
        try:
            async with BrowserAgent(
                system_prompt=JOB_APPLY_AGENT_PROMPT,
                mcp_url=mcp_url,
                include_playwright=True,
                include_gmail=True,
                include_credentials=True,
                credential_user_id=state.user_id or "default",
                include_user_data_tools=True,
                candidate_data=candidate_data,
                debug_screenshots=state.debug_screenshots,
            ) as browser_agent:
                result = await browser_agent.ainvoke(
                    query=prompt,
                    thread_id=thread_id,
                    config=agent_cfg,
                    trace_name="job_apply_agent",
                    user_id=state.user_id,
                    tags=["job_apply", "playwright_mcp"],
                )
                step_mw = getattr(browser_agent, "_step_screenshot_middleware", None)
                if step_mw is not None:
                    run_dir = step_mw.get_run_dir(thread_id)
                    if run_dir is not None:
                        screenshot_dir = str(run_dir)
        except Exception as exc:
            logger.exception("ApplyAgentNode failed for job_id=%s", state.job_id)
            err_msg = f"{type(exc).__name__}: {exc}"
            log_langfuse_event(
                "job_apply_agent_error",
                metadata={"job_id": state.job_id, "error": err_msg},
                level="ERROR",
                status_message=err_msg,
                config=config,
            )
            return {
                "status": "FAILED",
                "error": err_msg,
                "errors": [{"job_id": state.job_id, "node": "ApplyAgentNode", "error": err_msg}],
            }

        messages = result.get("messages") or []
        final_text = str(getattr(messages[-1], "content", "") if messages else "")
        parsed = _extract_agent_json(final_text)

        raw_status = str(parsed.get("status", "NEEDS_USER")).upper().strip()
        next_status = raw_status if raw_status in _VALID_AGENT_STATUSES else "NEEDS_USER"
        summary = str(parsed.get("summary", "")) or final_text[:500]
        missing_q: list[str] = [
            str(q) for q in (parsed.get("missing_questions") or []) if str(q).strip()
        ]
        blocker = str(parsed.get("blocker_reason", ""))
        confirmation = str(parsed.get("confirmation_message", ""))

        log_langfuse_event(
            "job_apply_agent_result",
            metadata={
                "job_id": state.job_id,
                "status": next_status,
                "missing_questions": missing_q,
                "blocker_reason": blocker,
                "screenshot_dir": screenshot_dir,
            },
            level="WARNING" if next_status in {"FAILED", "NEEDS_USER"} else "DEFAULT",
            status_message=blocker or summary[:240],
            config=config,
        )

        return {
            "status": next_status,
            "summary": summary,
            "missing_questions": missing_q,
            "blocker_reason": blocker,
            "confirmation_message": confirmation,
            "screenshot_dir": screenshot_dir,
            "error": blocker if next_status == "FAILED" else "",
        }

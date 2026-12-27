from datetime import datetime, timezone
import json
import logging
import os
from typing import Any, Literal, Optional
from urllib.parse import quote

from langchain_core.tools import tool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.engine import URL

from db.connection import DatabaseConfig, get_engine, get_session_factory, init_db, session_scope
from db.entities import PortalConfigEntity

logger = logging.getLogger("service.search_portal")

DEFAULT_PLAYWRIGHT_MCP_URL = os.getenv("PLAYWRIGHT_MCP_URL", "http://localhost:8931/sse")


class PortalSelectors(BaseModel):
    """CSS selectors for interacting with a search portal."""

    result_card: str = Field(..., description="CSS selector for each job/result item container.")
    keyword_input: Optional[str] = Field(
        default=None, description="CSS selector for the keyword search input (UI_Control)."
    )
    search_button: Optional[str] = Field(
        default=None, description="CSS selector for the search submit button (UI_Control)."
    )
    location_input: Optional[str] = Field(
        default=None, description="Optional CSS selector for the location input."
    )
    cookie_accept: Optional[str] = Field(
        default=None, description="Optional CSS selector for dismissing a cookie/consent banner."
    )


class PortalConfig(BaseModel):
    """Stored portal configuration including control type, URL template or selectors, and extraction schema."""

    domain: str
    entry_url: str
    control_type: Literal["URL_Control", "UI_Control"] = "UI_Control"
    url_template: Optional[str] = None
    selectors: PortalSelectors
    item_schema: dict[str, str]
    updated_at: str


def _normalize_domain_key(domain: str) -> str:
    clean = domain.strip().lower()
    if not clean or "/" in clean or "\\" in clean or ":" in clean or ".." in clean:
        raise ValueError(
            f"Pass a pure lowercase domain name (e.g. 'southasiacareers.deloitte.com'): {domain!r}"
        )
    return clean


def _extract_mcp_text(result: Any) -> str:
    """Extracts text from a Playwright MCP tool result."""
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        parts: list[str] = []
        for item in result:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    if isinstance(result, tuple) and result:
        return _extract_mcp_text(result[0])
    content = getattr(result, "content", None)
    if content is not None:
        return _extract_mcp_text(content)
    return str(result)


def _parse_evaluate_json(raw_text: str) -> Any:
    """Parses the JSON payload returned inside Playwright MCP's `browser_evaluate` output."""
    text = raw_text.strip()
    marker = "### Result"
    if marker in text:
        after = text.split(marker, 1)[1].strip()
        if "###" in after:
            after = after.split("###", 1)[0].strip()
        text = after

    try:
        parsed = json.loads(text)
        if isinstance(parsed, str):
            return json.loads(parsed)
        return parsed
    except json.JSONDecodeError:
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise ValueError(f"Could not parse JSON from browser_evaluate output: {raw_text[:400]}")


class SearchPortalService:
    """Stores portal selectors/schemas in SQLite via SQLAlchemy ORM and replays
    deterministic searches via Playwright MCP without LLM calls.
    """

    def __init__(
        self,
        database_url: Optional[str | URL] = None,
        db_config: Optional[DatabaseConfig] = None,
        mcp_url: str = DEFAULT_PLAYWRIGHT_MCP_URL,
    ) -> None:
        self.engine = get_engine(database_url=database_url, config=db_config)
        self.session_factory = get_session_factory(self.engine)
        self.mcp_url = mcp_url
        init_db(self.engine)
        self._ensure_columns()

    def _ensure_columns(self) -> None:
        """Adds new columns to existing SQLite portal_configs tables if missing."""
        if self.engine.dialect.name != "sqlite":
            return
        with self.engine.begin() as conn:
            cols = {
                row[1]
                for row in conn.execute(text("PRAGMA table_info(portal_configs)")).fetchall()
            }
            if "control_type" not in cols:
                conn.execute(
                    text(
                        "ALTER TABLE portal_configs ADD COLUMN control_type VARCHAR(32) NOT NULL DEFAULT 'UI_Control'"
                    )
                )
            if "url_template" not in cols:
                conn.execute(
                    text("ALTER TABLE portal_configs ADD COLUMN url_template VARCHAR(2048)")
                )

    def _to_schema(self, entity: PortalConfigEntity) -> PortalConfig:
        return PortalConfig(
            domain=entity.domain,
            entry_url=entity.entry_url,
            control_type=entity.control_type,  # type: ignore[arg-type]
            url_template=entity.url_template,
            selectors=PortalSelectors.model_validate(entity.selectors),
            item_schema=entity.item_schema,
            updated_at=entity.updated_at.isoformat(),
        )

    def save_portal_config(
        self,
        domain: str,
        entry_url: str,
        selectors: PortalSelectors | dict[str, Any],
        item_schema: dict[str, str],
        control_type: Literal["URL_Control", "UI_Control"] = "UI_Control",
        url_template: Optional[str] = None,
    ) -> PortalConfig:
        """Saves or updates portal config (`URL_Control` or `UI_Control`) using ORM."""
        clean_domain = _normalize_domain_key(domain)
        sel_obj = (
            selectors
            if isinstance(selectors, PortalSelectors)
            else PortalSelectors.model_validate(selectors)
        )
        now = datetime.now(timezone.utc)

        with session_scope(self.session_factory) as session:
            entity = session.get(PortalConfigEntity, clean_domain)
            if entity is None:
                entity = PortalConfigEntity(
                    domain=clean_domain,
                    entry_url=entry_url.strip(),
                    control_type=control_type,
                    url_template=url_template.strip() if url_template else None,
                    selectors=sel_obj.model_dump(),
                    item_schema=item_schema,
                    updated_at=now,
                )
                session.add(entity)
            else:
                entity.entry_url = entry_url.strip()
                entity.control_type = control_type
                entity.url_template = url_template.strip() if url_template else None
                entity.selectors = sel_obj.model_dump()
                entity.item_schema = item_schema
                entity.updated_at = now
            session.flush()
            return self._to_schema(entity)

    def get_portal_config(self, domain: str) -> Optional[PortalConfig]:
        """Fetches stored selectors and schema for a domain via SQLAlchemy ORM."""
        clean_domain = _normalize_domain_key(domain)
        with session_scope(self.session_factory) as session:
            entity = session.get(PortalConfigEntity, clean_domain)
            if entity is None:
                return None
            return self._to_schema(entity)

    def list_portals(self) -> list[str]:
        """Returns all saved portal domains."""
        with session_scope(self.session_factory) as session:
            stmt = select(PortalConfigEntity.domain).order_by(PortalConfigEntity.domain)
            return list(session.scalars(stmt).all())

    def _build_url_from_template(
        self,
        url_template: str,
        keyword: str,
        location: str,
    ) -> str:
        return (
            url_template.replace("{keyword}", quote(keyword, safe=""))
            .replace("{location}", quote(location, safe=""))
        )

    def _build_playwright_code(
        self,
        config: PortalConfig,
        keyword: str,
        location: str,
        max_results: int,
    ) -> str:
        if config.control_type == "URL_Control" and config.url_template:
            target_url = self._build_url_from_template(
                config.url_template, keyword=keyword, location=location
            )
            payload = json.dumps(
                {
                    "target_url": target_url,
                    "result_card": config.selectors.result_card,
                    "item_schema": config.item_schema,
                    "max_results": max_results,
                },
                ensure_ascii=False,
            )
            return f"""async (page) => {{
  const cfg = {payload};
  await page.goto(cfg.target_url, {{ waitUntil: 'load' }});

  const cards = page.locator(cfg.result_card);
  await cards.first().waitFor({{ state: 'visible', timeout: 15000 }});

  const count = Math.min(await cards.count(), cfg.max_results);
  const items = [];
  for (let i = 0; i < count; i++) {{
    const card = cards.nth(i);
    const row = {{}};
    for (const [field, spec] of Object.entries(cfg.item_schema)) {{
      const [sel, attr] = spec.split('@');
      const target = sel ? card.locator(sel).first() : card;
      if (!(await target.count())) {{
        row[field] = '';
      }} else if (attr) {{
        row[field] = (await target.getAttribute(attr)) || '';
      }} else {{
        row[field] = ((await target.innerText().catch(() => '')) || '').trim();
      }}
    }}
    items.push(row);
  }}

  return JSON.stringify(items);
}}"""

        payload = json.dumps(
            {
                "entry_url": config.entry_url,
                "selectors": config.selectors.model_dump(),
                "item_schema": config.item_schema,
                "keyword": keyword,
                "location": location,
                "max_results": max_results,
            },
            ensure_ascii=False,
        )
        return f"""async (page) => {{
  const cfg = {payload};
  await page.goto(cfg.entry_url, {{ waitUntil: 'load' }});

  const visibleFirst = (sel) => page.locator(sel).locator('visible=true').first();

  if (cfg.selectors.cookie_accept) {{
    const banner = visibleFirst(cfg.selectors.cookie_accept);
    if (await banner.count()) {{
      await banner.click().catch(() => null);
    }}
  }}

  const kwInput = visibleFirst(cfg.selectors.keyword_input);
  await kwInput.waitFor({{ state: 'visible', timeout: 15000 }});
  await kwInput.fill(cfg.keyword);

  if (cfg.location && cfg.selectors.location_input) {{
    const locInput = visibleFirst(cfg.selectors.location_input);
    if (await locInput.count()) {{
      await locInput.fill(cfg.location);
    }}
  }}

  let submitAction;
  if (cfg.selectors.search_button === cfg.selectors.keyword_input) {{
    submitAction = () => kwInput.press('Enter', {{ noWaitAfter: true }});
  }} else {{
    const searchBtn = visibleFirst(cfg.selectors.search_button);
    await searchBtn.waitFor({{ state: 'visible', timeout: 15000 }});
    const tagAndType = await searchBtn.evaluate((el) => ({{
      tag: el.tagName.toLowerCase(),
      type: (el.getAttribute('type') || '').toLowerCase(),
    }}));
    if (tagAndType.tag === 'input' && !['submit', 'button', 'image'].includes(tagAndType.type)) {{
      submitAction = () => kwInput.press('Enter', {{ noWaitAfter: true }});
    }} else {{
      submitAction = () => searchBtn.click({{ noWaitAfter: true }});
    }}
  }}

  await Promise.all([
    page.waitForNavigation({{ waitUntil: 'load', timeout: 15000 }}).catch(() => null),
    submitAction(),
  ]);
  await page.waitForLoadState('load').catch(() => null);

  const cards = page.locator(cfg.selectors.result_card);
  await cards.first().waitFor({{ state: 'visible', timeout: 15000 }});

  const count = Math.min(await cards.count(), cfg.max_results);
  const items = [];
  for (let i = 0; i < count; i++) {{
    const card = cards.nth(i);
    const row = {{}};
    for (const [field, spec] of Object.entries(cfg.item_schema)) {{
      const [sel, attr] = spec.split('@');
      const target = sel ? card.locator(sel).first() : card;
      if (!(await target.count())) {{
        row[field] = '';
      }} else if (attr) {{
        row[field] = (await target.getAttribute(attr)) || '';
      }} else {{
        row[field] = ((await target.innerText().catch(() => '')) || '').trim();
      }}
    }}
    items.push(row);
  }}

  return JSON.stringify(items);
}}"""

    async def search_portal(
        self,
        domain: str,
        keyword: str,
        location: str = "",
        max_results: int = 20,
    ) -> list[dict[str, str]]:
        """Loads selectors/schema for `domain` from DB, visits the portal via
        Playwright MCP (`browser_run_code_unsafe`), executes the search with
        Playwright `waitUntil: 'load'`, and returns structured job results.
        """
        config = self.get_portal_config(domain)
        if config is None:
            raise ValueError(
                f"No portal config found in DB for domain '{domain}'. Run discovery first."
            )

        client = MultiServerMCPClient(
            {"playwright": {"url": self.mcp_url, "transport": "sse"}}
        )
        async with client.session("playwright") as session:
            tools = {t.name: t for t in await load_mcp_tools(session, server_name="playwright")}
            run_code_tool = tools.get("browser_run_code_unsafe")
            if run_code_tool is None:
                raise RuntimeError(
                    "Playwright MCP must expose 'browser_run_code_unsafe'."
                )

            logger.info(f"[{config.domain}] Running Playwright search on {config.entry_url}")
            code = self._build_playwright_code(
                config=config,
                keyword=keyword,
                location=location,
                max_results=max_results,
            )
            raw_out = await run_code_tool.ainvoke({"code": code})
            parsed = _parse_evaluate_json(_extract_mcp_text(raw_out))

            if isinstance(parsed, dict) and "error" in parsed:
                raise RuntimeError(f"Portal search failed for '{config.domain}': {parsed['error']}")
            if not isinstance(parsed, list):
                raise RuntimeError(f"Unexpected search_portal output: {parsed!r}")

            logger.info(f"[{config.domain}] Captured {len(parsed)} items for keyword={keyword!r}")
            return parsed


@tool
def save_portal_schema(
    domain: str,
    entry_url: str,
    result_card: str,
    item_schema: dict[str, str],
    control_type: Literal["URL_Control", "UI_Control"] = "UI_Control",
    url_template: Optional[str] = None,
    keyword_input: Optional[str] = None,
    search_button: Optional[str] = None,
    location_input: Optional[str] = None,
    cookie_accept: Optional[str] = None,
) -> str:
    """Saves discovered portal search config (`URL_Control` or `UI_Control`) into the DB.

    Args:
        domain: Pure lowercase domain name (e.g. 'www.accenture.com').
        entry_url: Full starting URL of the portal search page.
        result_card: CSS selector for each repeating job result container/row.
        item_schema: Mapping of output field name to relative CSS selector inside `result_card`.
            Append `@attr` to read an attribute instead of text (e.g. `{"title": "a.jobTitle-link", "url": "a.jobTitle-link@href"}`).
        control_type: 'URL_Control' when search params are in the URL template, or 'UI_Control' when inputs/buttons must be clicked.
        url_template: URL template with `{keyword}` and optional `{location}` placeholders (required for `URL_Control`, e.g. `https://www.accenture.com/in-en/careers/jobsearch?jk={keyword}&sb=0`).
        keyword_input: CSS selector for the keyword search input (required for `UI_Control`).
        search_button: CSS selector for the search submit button (required for `UI_Control`).
        location_input: Optional CSS selector for the location input.
        cookie_accept: Optional CSS selector for a cookie/consent accept button.
    """
    if control_type == "URL_Control" and not url_template:
        return "Error: `url_template` is required when `control_type='URL_Control'`."
    if control_type == "UI_Control" and (not keyword_input or not search_button):
        return "Error: `keyword_input` and `search_button` are required when `control_type='UI_Control'`."

    service = SearchPortalService()
    saved = service.save_portal_config(
        domain=domain,
        entry_url=entry_url,
        control_type=control_type,
        url_template=url_template,
        selectors=PortalSelectors(
            keyword_input=keyword_input,
            search_button=search_button,
            result_card=result_card,
            location_input=location_input,
            cookie_accept=cookie_accept,
        ),
        item_schema=item_schema,
    )
    return (
        f"Saved portal config for '{saved.domain}' (control_type={saved.control_type}) "
        f"with schema fields {list(saved.item_schema.keys())}."
    )


@tool
async def search_portal_jobs(
    domain: str,
    keyword: str,
    location: str = "",
    max_results: int = 20,
) -> str:
    """Runs a deterministic, zero-LLM-token search on a saved portal using its DB selectors and schema.

    Args:
        domain: Pure lowercase domain name (e.g. 'southasiacareers.deloitte.com').
        keyword: Search keyword (e.g. 'Agentic AI').
        location: Optional location filter (e.g. 'Hyderabad').
        max_results: Maximum number of results to return.
    """
    service = SearchPortalService()
    results = await service.search_portal(
        domain=domain,
        keyword=keyword,
        location=location,
        max_results=max_results,
    )
    return json.dumps(results, ensure_ascii=False, indent=2)

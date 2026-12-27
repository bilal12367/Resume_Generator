import copy
import logging
from pathlib import Path
from typing import Any, Optional

from jinja2 import Template
from playwright.async_api import async_playwright

logger = logging.getLogger("PDFGenerator")


def get_project_root() -> Path:
    """Dynamically resolves the source/project root directory containing template/."""
    current = Path(__file__).resolve()
    for parent in [current] + list(current.parents):
        if (parent / "template").exists() or (parent / "module_testing").exists():
            return parent
    if len(current.parents) >= 3:
        return current.parents[2]
    return current.parent


def to_mcp_container_path(host_pdf_path: str | Path, container_output_root: str = "/workspace/output") -> str:
    """Maps a local host PDF path under `output/` to its Playwright MCP Docker mount path."""
    resolved = Path(host_pdf_path).resolve()
    output_root = (get_project_root() / "output").resolve()
    try:
        rel = resolved.relative_to(output_root)
        return f"{container_output_root.rstrip('/')}/{rel.as_posix()}"
    except ValueError:
        return str(resolved)


def _prepare_template_data(data: Any) -> Any:
    """Normalizes schema fields (e.g. string certifications) for the HTML templates."""
    if not isinstance(data, dict):
        return data
    normalized = copy.deepcopy(data)
    certs = normalized.get("certifications")
    if isinstance(certs, list):
        normalized["certifications"] = [
            {"name": cert, "issuer": "", "dates": ""} if isinstance(cert, str) else cert
            for cert in certs
        ]
    return normalized


class PDFGenerator:
    """Handles rendering of HTML templates with JSON data and saving as PDF."""

    def __init__(self) -> None:
        self.format = "A4"
        self.print_background = True
        self.margin = {
            "top": "15mm",
            "right": "15mm",
            "bottom": "15mm",
            "left": "15mm",
        }

    async def generate_pdfs_for_all_templates(
        self,
        data: dict[str, Any],
        filename: str,
        output_dir: Optional[Path | str] = None,
    ) -> list[dict[str, str]]:
        """Renders all HTML templates in `src/template` and returns saved PDF metadata."""
        project_root = get_project_root()
        templates_dir = project_root / "template"
        output_base_dir = Path(output_dir) if output_dir is not None else (project_root / "output")

        output_base_dir.mkdir(parents=True, exist_ok=True)
        generation_dir = output_base_dir / filename
        if generation_dir.exists():
            for old_pdf in generation_dir.glob("*.pdf"):
                try:
                    old_pdf.unlink()
                    logger.info(f"[PDFGenerator] Deleted old PDF: {old_pdf.name}")
                except Exception as ex:
                    logger.warning(f"[PDFGenerator] Failed to delete old PDF {old_pdf.name}: {ex}")
        else:
            generation_dir.mkdir(parents=True, exist_ok=True)

        logger.info(f"[PDFGenerator] Project Root: {project_root}")
        logger.info(f"[PDFGenerator] Templates Dir: {templates_dir}")
        logger.info(f"[PDFGenerator] Output Dir: {generation_dir}")

        template_files = sorted(templates_dir.glob("*.html"))
        if not template_files:
            logger.warning(f"[PDFGenerator] No HTML templates found in {templates_dir}")
            return []

        logger.info(f"[PDFGenerator] Found {len(template_files)} HTML template(s) to render...")
        render_data = _prepare_template_data(data)
        generated_files: list[dict[str, str]] = []

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                for template_path in template_files:
                    template_content = template_path.read_text(encoding="utf-8")
                    template = Template(template_content)
                    if isinstance(render_data, dict):
                        rendered_html = template.render(data=render_data, **render_data)
                    else:
                        rendered_html = template.render(data=render_data)

                    pdf_filename = f"{filename}_{template_path.stem}.pdf"
                    output_pdf_path = generation_dir / pdf_filename

                    await page.set_content(rendered_html)
                    await page.pdf(
                        path=str(output_pdf_path),
                        format=self.format,
                        print_background=self.print_background,
                        margin=self.margin,
                    )
                    generated_files.append(
                        {
                            "template_name": template_path.stem,
                            "template_file": template_path.name,
                            "file_name": pdf_filename,
                            "pdf_path": str(output_pdf_path),
                        }
                    )
                    logger.info(
                        f"[PDFGenerator] Generated PDF for template '{template_path.name}' -> {output_pdf_path}"
                    )
            finally:
                await browser.close()

        return generated_files

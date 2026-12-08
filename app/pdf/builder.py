from __future__ import annotations

from pathlib import Path
from typing import Tuple
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.schemas.job import TailoredPayload
from app.schemas.profile import MasterProfile

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class CVBuilder:
    def __init__(self, templates_dir: Path | None = None) -> None:
        self.env = Environment(
            loader=FileSystemLoader(str(templates_dir or TEMPLATES_DIR)),
            autoescape=select_autoescape(["html", "xml"]),
        )

    def render_html(
        self,
        profile: MasterProfile,
        tailored: TailoredPayload,
        lang: str = "uk",
    ) -> str:
        template = self.env.get_template("cv_template.html")
        return template.render(
            history=profile.immutable_history,
            tailored=tailored,
            lang=lang if lang in ("uk", "en") else "uk",
        )

    def build_pdf(
        self,
        profile: MasterProfile,
        tailored: TailoredPayload,
        output_pdf_path: Path,
        lang: str = "uk",
        save_html_copy: bool = True,
    ) -> Tuple[Path | None, Path | None]:
        """Renders HTML and compiles ATS-friendly PDF via WeasyPrint.

        Returns (pdf_path_or_none, html_path_or_none).
        """
        output_pdf_path.parent.mkdir(parents=True, exist_ok=True)
        html_content = self.render_html(profile=profile, tailored=tailored, lang=lang)

        html_path: Path | None = None
        if save_html_copy:
            html_path = output_pdf_path.with_suffix(".html")
            html_path.write_text(html_content, encoding="utf-8")

        try:
            from weasyprint import HTML  # type: ignore

            HTML(string=html_content).write_pdf(str(output_pdf_path))
            return output_pdf_path, html_path
        except Exception as exc:
            # Allow graceful degradation if WeasyPrint or system Pango is not yet installed
            raise RuntimeError(
                f"Failed to compile PDF via WeasyPrint: {exc}. "
                "On macOS (Apple Silicon), ensure `brew install pango` is installed and run with "
                "`DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`."
            ) from exc

    @staticmethod
    def save_cover_letter(cover_letter: str, output_path: Path) -> Path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(cover_letter.strip() + "\n", encoding="utf-8")
        return output_path

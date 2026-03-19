"""
PDF curriculum generator for JobHunter Pro.

Renders the Jinja2 HTML template and converts to PDF using WeasyPrint.
Saves the PDF to the pdfs/ directory and returns the file path.
"""

from __future__ import annotations

import logging
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "templates"
TEMPLATE_FILE = "curriculo.html"


def gerar_curriculo_pdf(candidato=None, output_path: str | None = None) -> str:
    """
    Generate a PDF resume for the candidate.

    Parameters
    ----------
    candidato:
        Candidato instance from config.candidato. Uses CANDIDATO singleton if None.
    output_path:
        Custom output path. Auto-generates in pdfs/ if None.

    Returns
    -------
    str
        Absolute path to the generated PDF file.

    Raises
    ------
    RuntimeError
        If WeasyPrint or Jinja2 fails to generate the PDF.
    """
    from config.candidato import CANDIDATO
    from config.settings import PDFS_DIR

    if candidato is None:
        candidato = CANDIDATO

    # Determine output path
    if output_path is None:
        nome_safe = candidato.nome.replace(" ", "_").lower()
        output_path = str(PDFS_DIR / f"curriculo_{nome_safe}.pdf")

    # Render HTML with Jinja2
    env = Environment(loader=FileSystemLoader(str(TEMPLATE_DIR)))
    template = env.get_template(TEMPLATE_FILE)
    html_content = template.render(candidato=candidato)

    # Convert to PDF with WeasyPrint
    try:
        from weasyprint import HTML, CSS
        from weasyprint.text.fonts import FontConfiguration
        font_config = FontConfiguration()
        HTML(string=html_content, base_url=str(TEMPLATE_DIR)).write_pdf(
            output_path,
            font_config=font_config,
        )
    except ImportError:
        logger.warning("WeasyPrint não instalado. Salvando HTML como fallback.")
        html_path = output_path.replace(".pdf", ".html")
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        return html_path
    except Exception as exc:
        raise RuntimeError(f"Falha ao gerar PDF: {exc}") from exc

    logger.info("Currículo PDF gerado: %s", output_path)
    return output_path


def get_or_create_curriculo_pdf() -> str:
    """
    Return the path to the candidate's PDF resume, generating it if needed.

    This is the main entry point used by application agents.
    """
    from config.candidato import CANDIDATO
    from config.settings import PDFS_DIR

    nome_safe = CANDIDATO.nome.replace(" ", "_").lower()
    pdf_path = PDFS_DIR / f"curriculo_{nome_safe}.pdf"

    if pdf_path.exists():
        logger.debug("Usando currículo PDF existente: %s", pdf_path)
        return str(pdf_path)

    logger.info("Gerando currículo PDF…")
    return gerar_curriculo_pdf(CANDIDATO, str(pdf_path))


__all__ = ["gerar_curriculo_pdf", "get_or_create_curriculo_pdf"]

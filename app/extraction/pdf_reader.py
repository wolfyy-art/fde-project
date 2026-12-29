"""
app/extraction/pdf_reader.py

Extracts raw text from a PDF using pdfplumber (no LLM, no network call).
Called first in the pipeline so we only invoke OCR or Gemini when the
cheaper local approach fails.
"""

import logging

logger = logging.getLogger(__name__)


def extract_text_from_pdf(file_path: str) -> str:
    """
    Return all text from *file_path* by concatenating every page.

    Returns an empty string if the PDF has no selectable text (scanned/image
    PDF) or if pdfplumber cannot open the file.  Errors are logged as
    warnings so the pipeline falls through to OCR gracefully.
    """
    try:
        import pdfplumber

        pages: list[str] = []
        with pdfplumber.open(file_path) as pdf:
            for page in pdf.pages:
                pages.append(page.extract_text() or "")
        return "\n".join(pages).strip()
    except Exception as exc:
        logger.warning("pdfplumber failed for %s: %s", file_path, exc)
        return ""

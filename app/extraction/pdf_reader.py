"""
app/extraction/pdf_reader.py

Extracts raw text from a PDF using pdfplumber (no LLM, no network).
Called first so we only invoke OCR or Gemini when the simpler approach fails.
"""

import pdfplumber


def extract_text_from_pdf(file_path: str) -> str:
    """
    Return all text from *file_path* by concatenating every page.
    Returns an empty string if the file has no selectable text (scanned PDF).
    """
    pages: list[str] = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            pages.append(text)
    return "\n".join(pages).strip()

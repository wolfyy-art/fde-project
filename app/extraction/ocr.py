"""
app/extraction/ocr.py

Runs Tesseract OCR on an image (JPG/PNG) or a scanned-PDF page.
Used when pdfplumber returns too little text (i.e. the bill is a photo or
a scanned/image-only PDF).

Tesseract is an optional system dependency.  When it is not installed the
function returns an empty string and logs a warning so the pipeline can fall
through to the Gemini vision path instead of crashing.
"""

import logging

logger = logging.getLogger(__name__)


def ocr_image(file_path: str) -> str:
    """
    Run Tesseract on *file_path* and return the extracted text.

    Uses PSM 6 (single uniform block) which works well for structured
    invoice layouts.  Returns "" if Tesseract is not installed.
    """
    try:
        import pytesseract
        from PIL import Image

        image = Image.open(file_path)
        text: str = pytesseract.image_to_string(image, config="--psm 6")
        return text.strip()
    except Exception as exc:
        # TesseractNotFoundError is a subclass of EnvironmentError;
        # we catch all exceptions so a corrupt image also degrades gracefully.
        logger.warning("OCR failed for %s: %s — falling through to vision model", file_path, exc)
        return ""


def text_is_sufficient(text: str, min_chars: int = 50) -> bool:
    """
    Return True if *text* looks like a real extraction rather than noise.

    The threshold is intentionally low — the LLM is the quality gate.
    This check only decides whether to skip the Gemini text-extraction call.
    """
    return len(text.strip()) >= min_chars

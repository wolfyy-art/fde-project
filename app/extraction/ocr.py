"""
app/extraction/ocr.py

Runs Tesseract OCR on an image (JPG/PNG) or a scanned-PDF page.
Applies lightweight preprocessing (EXIF orientation fix, grayscale,
autocontrast, sharpening) to improve OCR quality on mobile/rotated/blurry
bill photographs.

Tesseract is an optional system dependency.  When it is not installed the
function returns an empty string and logs a warning so the pipeline can fall
through to the Gemini vision path instead of crashing.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def preprocess_image(image):
    """
    Prepare a PIL Image for OCR:
      1. Auto-orient based on EXIF tags (mobile photos).
      2. Convert to grayscale.
      3. Boost contrast slightly via autocontrast.
      4. Apply mild sharpening for slightly blurry captures.
    """
    from PIL import ImageFilter, ImageOps

    image = ImageOps.exif_transpose(image)
    gray = image.convert("L")
    contrasted = ImageOps.autocontrast(gray)
    sharpened = contrasted.filter(ImageFilter.SHARPEN)
    return sharpened


def ocr_image(file_path: str) -> str:
    """
    Run Tesseract on *file_path* and return the extracted text.

    Uses PSM 6 (single uniform block) which works well for structured
    invoice layouts.  Returns "" if Tesseract is not installed or the image
    is unreadable/corrupt.
    """
    try:
        import pytesseract
        from PIL import Image

        image = Image.open(file_path)
        prepared = preprocess_image(image)
        text: str = pytesseract.image_to_string(prepared, config="--psm 6")
        return text.strip()
    except Exception as exc:
        logger.warning("OCR failed for %s: %s — falling through to vision model", file_path, exc)
        return ""


def text_is_sufficient(text: str, min_chars: int = 50) -> bool:
    """
    Return True if *text* looks like a real extraction rather than noise.
    """
    return len(text.strip()) >= min_chars

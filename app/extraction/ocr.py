"""
app/extraction/ocr.py

Runs Tesseract OCR on an image (JPG/PNG) or a scanned PDF page.
Used when pdfplumber returns too little text — i.e. the bill is a photo.
"""

import pytesseract
from PIL import Image


def ocr_image(file_path: str) -> str:
    """
    Run Tesseract on *file_path* and return the extracted text.
    Uses PSM 6 (assume a single uniform block of text) which works well for
    structured invoice layouts.
    """
    image = Image.open(file_path)
    text: str = pytesseract.image_to_string(image, config="--psm 6")
    return text.strip()


def text_is_sufficient(text: str, min_chars: int = 50) -> bool:
    """
    Return True if *text* looks like a real extraction, not OCR noise.
    The threshold is intentionally low; the LLM is the quality gate, not this.
    """
    return len(text.strip()) >= min_chars

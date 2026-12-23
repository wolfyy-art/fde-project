"""
evals/baseline.py

No-AI baseline extractor for Pharmacy Expiry Rescue.

For each bill in data/bills_meta.csv:
  - PDF  → pdfplumber text extraction
  - JPG  → Tesseract OCR (--psm 6)
Then parse the raw text with layout-aware regex.

pdfplumber collapses inter-column whitespace to a single space, so we cannot
rely on 2+ space gaps as field delimiters.  Instead each layout parser anchors
on the fixed-position tokens that are unambiguous (numbers, batch patterns,
expiry patterns) and infers the medicine name as the residual prefix.

Outputs evals/baseline_preds.csv in the same schema as data/labels.csv:
    bill_id, line_no, medicine, batch, expiry, quantity, rate

Usage:
    python evals/baseline.py
    python evals/baseline.py --bills-dir data/bills --meta data/bills_meta.csv
"""

from __future__ import annotations

import argparse
import csv
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
import pytesseract
from PIL import Image

REPO_ROOT  = Path(__file__).resolve().parents[1]
META_PATH  = REPO_ROOT / "data" / "bills_meta.csv"
BILLS_DIR  = REPO_ROOT / "data" / "bills"
OUTPUT_CSV = REPO_ROOT / "evals" / "baseline_preds.csv"

logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(message)s")
log = logging.getLogger(__name__)

# ── Shared token patterns ─────────────────────────────────────────────────────

# All 5 expiry formats — order matters: longer/more-specific first
_EXP_PAT = (
    r"(?:"
    r"\d{4}-\d{2}"              # 2027-03   style 4
    r"|\d{1,2}/\d{4}"           # 03/2027   style 1
    r"|[A-Za-z]{3}[ -]\d{4}"    # MAR 2027  style 3
    r"|[A-Za-z]{3}[ -]\d{2}"    # Mar-27    style 2
    r"|\d{1,2}/\d{2}"           # 03/27     style 0
    r")"
)

# Batch: 2–12 uppercase alphanumeric chars, or a bare dash meaning absent
_BATCH_PAT = r"(?:[A-Z0-9]{2,12}|-)"

# Rate / amount: decimal number
_MONEY  = r"\d+\.\d{2}"
_INT    = r"\d+"

# Pack-size suffixes appended to medicine names in layout D
_PACK_RE = re.compile(
    r"\s+(?:\d+[''s]+|\d+x\d+|\d+ml|10's|15's|1x10|30ml)\s*$",
    re.IGNORECASE,
)


# ── Data container ────────────────────────────────────────────────────────────

@dataclass
class Line:
    """One extracted medicine line."""
    bill_id:  str
    line_no:  int
    medicine: str
    batch:    str
    expiry:   str
    quantity: str
    rate:     str


# ── Text extraction ───────────────────────────────────────────────────────────

def extract_text_pdf(path: Path) -> str:
    """Use pdfplumber to get selectable text from a PDF."""
    pages: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            pages.append(page.extract_text() or "")
    return "\n".join(pages)


def extract_text_photo(path: Path) -> str:
    """
    Run Tesseract OCR on a photo bill (JPG/PNG).
    Returns an empty string if Tesseract is not installed, so the caller can
    record a 'no extraction' result without crashing the whole run.
    """
    try:
        img = Image.open(path)
        return pytesseract.image_to_string(img, config="--psm 6")
    except pytesseract.TesseractNotFoundError:
        log.warning("Tesseract not found — cannot OCR %s (install tesseract-ocr)", path.name)
        return ""


# ── Layout A parser ───────────────────────────────────────────────────────────
# Column order: Item | Batch | Exp | Qty | Rate | Amount
# pdfplumber gives single-space-separated tokens on one line, e.g.:
#   "Amoxicilin 500mg Cap TW1301 Jan-27 20 323.63 6472.60"
#
# Strategy: anchor on the trailing Amount (a money token with nothing after),
# then work backwards: Rate, Qty (int), Expiry, Batch, Medicine.

_A_ROW = re.compile(
    r"^(?P<medicine>.+?)"
    r"\s+(?P<batch>" + _BATCH_PAT + r")"
    r"\s+(?P<expiry>" + _EXP_PAT + r")"
    r"\s+(?P<qty>" + _INT + r")"
    r"\s+(?P<rate>" + _MONEY + r")"
    r"\s+" + _MONEY +           # Amount — present, not stored
    r"\s*$",
    re.IGNORECASE,
)

_A_SKIP = re.compile(
    r"^(item|batch|exp|qty|rate|amount|total|gstin|invoice|date|to:|synthetic)",
    re.IGNORECASE,
)


def parse_layout_a(text: str, bill_id: str) -> list[Line]:
    """
    Parse layout A (classic table): Item/Batch/Exp/Qty/Rate/Amount.
    Single-space-delimited; anchored at the trailing Amount field.
    """
    results: list[Line] = []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw or _A_SKIP.match(raw):
            continue
        m = _A_ROW.match(raw)
        if m:
            results.append(Line(
                bill_id=bill_id,
                line_no=len(results) + 1,
                medicine=m.group("medicine").strip(),
                batch=m.group("batch").strip(),
                expiry=m.group("expiry").strip(),
                quantity=m.group("qty"),
                rate=m.group("rate"),
            ))
    return results


# ── Layout B parser ───────────────────────────────────────────────────────────
# Format: "N. Name  B:<batch>  E:<expiry>  qty x rate = amount"
# (These use real 2-space gaps; layout B is unambiguous.)

_B_ROW = re.compile(
    r"^\d+\.\s+"
    r"(?P<medicine>.+?)"
    r"\s+B:(?P<batch>" + _BATCH_PAT + r")"
    r"\s+E:(?P<expiry>" + _EXP_PAT + r")"
    r"\s+(?P<qty>" + _INT + r")"
    r"\s+x\s+(?P<rate>" + _MONEY + r")",
    re.IGNORECASE,
)


def parse_layout_b(text: str, bill_id: str) -> list[Line]:
    """
    Parse layout B (compact one-liner): numbered lines with B: and E: tags.
    Delta Medico Agencies only.
    """
    results: list[Line] = []
    for raw in text.splitlines():
        raw = raw.strip()
        m = _B_ROW.match(raw)
        if m:
            results.append(Line(
                bill_id=bill_id,
                line_no=len(results) + 1,
                medicine=m.group("medicine").strip(),
                batch=m.group("batch").strip(),
                expiry=m.group("expiry").strip(),
                quantity=m.group("qty"),
                rate=m.group("rate"),
            ))
    return results


# ── Layout C parser ───────────────────────────────────────────────────────────
# Column order: QTY | PRODUCT | EXP | BATCH NO | RATE
# Example: "60 ACECLOFENAC 100MG TAB NOV 2026 JR41 364.57"
#
# Strategy: leading int = qty; trailing money = rate; next-to-last token = batch;
# expiry sits before batch; medicine is everything between qty and expiry.

_C_ROW = re.compile(
    r"^(?P<qty>" + _INT + r")"
    r"\s+(?P<medicine>.+?)"
    r"\s+(?P<expiry>" + _EXP_PAT + r")"
    r"\s+(?P<batch>" + _BATCH_PAT + r")"
    r"\s+(?P<rate>" + _MONEY + r")"
    r"\s*$",
    re.IGNORECASE,
)

_C_SKIP = re.compile(
    r"^(qty|product|exp|batch|rate|total|gstin|invoice|date|to:|synthetic)",
    re.IGNORECASE,
)


def parse_layout_c(text: str, bill_id: str) -> list[Line]:
    """
    Parse layout C (reordered columns): QTY first, RATE last, EXP before BATCH.
    Green Cross Wholesale; product names are uppercase.
    """
    results: list[Line] = []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw or _C_SKIP.match(raw):
            continue
        m = _C_ROW.match(raw)
        if m:
            results.append(Line(
                bill_id=bill_id,
                line_no=len(results) + 1,
                medicine=m.group("medicine").strip(),
                batch=m.group("batch").strip(),
                expiry=m.group("expiry").strip(),
                quantity=m.group("qty"),
                rate=m.group("rate"),
            ))
    return results


# ── Layout D parser ───────────────────────────────────────────────────────────
# Columns: Description (name + pack suffix) | Batch | Exp | Qty STR | Rate | Net
# Example: "Azithromycin 250mg Tab 15's NT107 DEC 2028 100 STR 210.58 21058.00"
# Scheme lines like "Scheme: free 5" must be skipped.
#
# Strategy: anchor on "N STR" for qty; trailing pair = rate + net; work left.

_D_ROW = re.compile(
    r"^(?P<desc>.+?)"
    r"\s+(?P<batch>" + _BATCH_PAT + r")"
    r"\s+(?P<expiry>" + _EXP_PAT + r")"
    r"\s+(?P<qty>" + _INT + r")\s+STR"
    r"\s+(?P<rate>" + _MONEY + r")"
    r"\s+" + _MONEY +           # Net — not stored
    r"\s*$",
    re.IGNORECASE,
)

_D_SKIP = re.compile(
    r"^(description|batch|exp|qty|rate|net|total|gstin|invoice|date|to:|synthetic|scheme:)",
    re.IGNORECASE,
)


def parse_layout_d(text: str, bill_id: str) -> list[Line]:
    """
    Parse layout D (Royal Health Suppliers): pack-size in description field.
    Strips pack suffixes (10's, 15's, 30ml, …) from medicine names.
    Skips Scheme: lines.
    """
    results: list[Line] = []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw or _D_SKIP.match(raw):
            continue
        m = _D_ROW.match(raw)
        if m:
            med = _PACK_RE.sub("", m.group("desc")).strip()
            results.append(Line(
                bill_id=bill_id,
                line_no=len(results) + 1,
                medicine=med,
                batch=m.group("batch").strip(),
                expiry=m.group("expiry").strip(),
                quantity=m.group("qty"),
                rate=m.group("rate"),
            ))
    return results


# ── Dispatcher ────────────────────────────────────────────────────────────────

_LAYOUT_PARSERS = {
    "A": parse_layout_a,
    "B": parse_layout_b,
    "C": parse_layout_c,
    "D": parse_layout_d,
}


def extract_bill(bill_id: str, file_path: Path, file_type: str, layout: str) -> list[Line]:
    """
    Extract text from one bill file and dispatch to the correct layout parser.
    Returns a (possibly empty) list of Line objects.
    """
    if file_type == "pdf":
        text = extract_text_pdf(file_path)
    else:
        text = extract_text_photo(file_path)

    parser = _LAYOUT_PARSERS.get(layout.upper())
    if parser is None:
        log.warning("Unknown layout '%s' for %s — skipping", layout, bill_id)
        return []

    lines = parser(text, bill_id)
    if not lines:
        log.warning("No lines extracted from %s (layout %s, type %s)", bill_id, layout, file_type)
    return lines


# ── Main ──────────────────────────────────────────────────────────────────────

FIELDNAMES = ["bill_id", "line_no", "medicine", "batch", "expiry", "quantity", "rate"]


def run(bills_dir: Path, meta_path: Path, output_path: Path) -> list[Line]:
    """
    Iterate every bill in meta_path, extract lines, write output_path CSV.
    Returns the full list of extracted lines (useful for tests).
    """
    with open(meta_path, newline="", encoding="utf-8") as f:
        meta_rows = list(csv.DictReader(f))

    all_lines: list[Line] = []
    for row in meta_rows:
        bill_id   = row["bill_id"]
        file_name = row["file"]
        file_type = row["file_type"]   # "pdf" or "photo"
        layout    = row["layout"]
        file_path = bills_dir / file_name

        if not file_path.exists():
            log.error("Missing file: %s", file_path)
            continue

        lines = extract_bill(bill_id, file_path, file_type, layout)
        all_lines.extend(lines)
        log.info("%s  layout=%s  type=%-5s  extracted=%d lines",
                 bill_id, layout, file_type, len(lines))

    output_path.parent.mkdir(exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        for line in all_lines:
            writer.writerow({fld: getattr(line, fld) for fld in FIELDNAMES})

    log.info("Wrote %d lines → %s", len(all_lines), output_path)
    return all_lines


def main() -> None:
    parser = argparse.ArgumentParser(description="No-AI baseline extractor.")
    parser.add_argument("--bills-dir", default=str(BILLS_DIR))
    parser.add_argument("--meta",      default=str(META_PATH))
    parser.add_argument("--output",    default=str(OUTPUT_CSV))
    args = parser.parse_args()
    run(Path(args.bills_dir), Path(args.meta), Path(args.output))


if __name__ == "__main__":
    main()

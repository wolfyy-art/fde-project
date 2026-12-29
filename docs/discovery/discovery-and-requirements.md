# Discovery & Business Requirements (FDE Requirement 1)

> **Honesty Statement:** No live pharmacy owner interviews have been completed or recorded in this repository yet. `docs/discovery_notes_template.md` remains available for future interviews. The workflows and requirements below are derived from the repository's `docs/problem_statement.md`, `data/DATA_README.md`, and project specification — **no customer quotes or confirmations are fabricated.**

## 1. Existing Manual Process

Small retail pharmacies receive distributor invoices as PDFs or paper bills. Staff currently:
1. Manually inspect paper or PDF invoices for batch numbers and expiry dates.
2. Copy selected expiry entries into a physical register or spreadsheet.
3. Periodically check upcoming expiry dates by hand against each distributor's return window (typically 21–60 days before expiry).
4. Draft a phone call, message, or return letter to request pickup/credit notes.

## 2. Core Pharmacy Problems

- Multiple distributor layouts (standard table, single-line, reordered columns, pack-size suffixes + scheme lines).
- Inconsistent expiry formats (`03/27`, `03/2027`, `Mar-27`, `MAR 2027`, `2027-03`).
- Medicine name typos, missing batch numbers, and noisy/rotated phone photographs.
- Missed return windows causing expired stock write-offs.
- Risk of over-claiming when remaining physical shelf stock is lower than originally billed quantity.

## 3. Target Customer Workflow

1. Owner uploads a distributor bill (PDF/JPG/PNG).
2. System extracts medicine lines using `pdfplumber` → Tesseract OCR → Gemini fallback.
3. Deterministic Python rules validate dates, quantities, rates, confidence, and duplicates.
4. Owner reviews flagged/extracted lines and corrects errors.
5. Owner confirms actual remaining physical `shelf_qty`.
6. System lists medicines within each distributor's configurable return window.
7. System creates a return-claim draft (Python totals + optional AI prose).
8. Owner explicitly reviews and **approves** or **rejects** the draft.
9. Only after approval may an external integration export the claim (e.g., Google Sheets).

## 4. Acceptance Criteria

- [x] Duplicate files (SHA-256) and duplicate `(distributor, invoice_number)` bills are detected.
- [x] Invalid/unsupported/empty/oversized/spoofed uploads are rejected safely.
- [x] Invalid dates, quantities, rates, low confidence, and high line totals are flagged.
- [x] Draft claim creation fails if `shelf_qty` is not explicitly confirmed (> 0).
- [x] Duplicate claims for the same `bill_line_id` are rejected.
- [x] Unapproved claims can never be exported (`HTTP 409`).
- [x] All claim transitions and line edits are recorded in `audit_logs`.
- [ ] Real-world interview validation (pending owner/mentor session).

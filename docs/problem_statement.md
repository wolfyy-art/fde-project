# Problem Statement — Pharmacy Expiry Rescue

## The problem

A pharmacy owner receives distributor bills as PDFs or photos.  Each bill lists
medicines with batch numbers, expiry dates, quantities and rates.  Tracking
which items are nearing expiry is currently manual: staff scan paper bills,
copy dates into a register or spreadsheet, and check dates by hand.

This process misses return windows.  Every distributor allows returns only
within a fixed number of days before expiry (commonly 21–60 days).  If the
pharmacy owner discovers an item has expired after that window, the stock is
a total loss.

## Who is affected

Small retail pharmacies that:
- Receive bills from multiple distributors in different formats.
- Do not have dedicated ERP software for expiry tracking.
- Rely on one or two staff members to handle purchasing and returns.

## What the system does

1. The owner uploads a distributor bill (PDF or photo).
2. The system extracts medicine name, batch number, expiry date, quantity and
   rate from the bill using pdfplumber or OCR, backed by a Gemini vision call
   when text extraction is insufficient.
3. Each extracted line is validated (expiry parseable, quantity > 0, rate > 0).
4. Lines whose expiry falls within the distributor's return window are flagged.
5. The system drafts a return-claim letter for each distributor.
6. The owner reviews the draft and clicks **Approve** before anything is sent.

## What it does not do

- It does not send emails or submit claims automatically.  Human approval is
  mandatory (Rule 7).
- It does not give medical advice or verify whether a medicine is safe.
- It does not replace the pharmacy's existing purchase records or ERP.

## Scope limits

- Input: bills from known distributors whose layouts are in the system.
  New layouts require adding a parser (or relying on the LLM fallback).
- Data: all development and evaluation uses synthetic bills.  Real-bill
  accuracy must be measured separately on anonymised samples.
- Scale: designed for a single pharmacy owner, not a chain or wholesaler.

## Why an LLM is involved

The main extraction challenge is medicine name quality: bills contain typos,
mixed case, and abbreviated names.  Regex can extract fields correctly when the
name is clean, but it copies typos verbatim.  The LLM step corrects names to
their canonical form (e.g. "Amoxicilin" → "Amoxicillin").

All date arithmetic, totals and expiry window calculations are plain Python,
not the LLM.

## Honest limits of the synthetic evaluation

Scores on `data/labels.csv` measure how the pipeline handles the designed
problems in the synthetic dataset.  They do not predict accuracy on real bills
from other distributors, hand-written bills, or formats not represented here.
Add 10–20 real anonymised bills and label them before drawing conclusions about
production readiness.

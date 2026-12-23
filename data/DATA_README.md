# Synthetic bill dataset (Pharmacy Expiry Rescue)

**All data here is synthetic.** Distributors, GSTIN and phone numbers are fictional
(GSTINs start `00SYNTH`, phones `99999`). No real shop, person or bill is included.
Regenerate it anytime: `python generate_synthetic_bills.py` (seed 42).

## Contents
- `bills/` - 60 bills: 48 text PDFs and 12 photo-like JPGs (rotated, blurred, noisy, need OCR)
- `labels.csv` - ground truth, 333 rows: `bill_id, line_no, medicine, batch, expiry, quantity, rate`
- `bills_meta.csv` - per bill: file, file type, distributor, layout (A-D), date, messy-data flags

## Deliberate mess
- 4 layouts across 5 fictional distributors (table, one-line, reordered columns, pack-size + scheme lines)
- 5 expiry formats: `03/27`, `03/2027`, `Mar-27`, `MAR 2027`, `2027-03`
- Typos in medicine names, lowercase or UPPERCASE names, missing batch (`-`)
- Photo versions with rotation, blur, noise and JPEG compression

## Labelling rules (write these into your repo's cleaning notes)
1. `medicine` is the correct clean name, even when the printed name has a typo.
2. `expiry` is `YYYY-MM`, whatever format is printed.
3. `batch` is empty when the bill prints `-`.
4. `quantity` is a whole number, `rate` is per unit in rupees.

## Honest limits
- Scores on this data show how well the pipeline handles these designed problems, not real-world accuracy.
  Report them as "synthetic eval", and score any real anonymised bills separately.
- Real bills will have layouts and mess that this generator doesn't cover. Add 10-20 real (masked)
  or mentor-supplied bills as soon as you can.
- Dates, quantities and rates are random, so don't use them to draw business conclusions.

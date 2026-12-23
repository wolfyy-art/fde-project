# Data Cleaning Notes — Pharmacy Expiry Rescue

These notes describe every deliberate data-quality problem in the synthetic
bill dataset and the cleaning rule that fixes each one.  They apply to both
the baseline regex pipeline and any LLM-assisted extraction.

All observations come from `data/labels.csv`, `data/bills_meta.csv`, and
`data/DATA_README.md`.  Numbers refer to the synthetic dataset only.
Report real-bill accuracy separately (see `docs/problem_statement.md`).

---

## 1. Expiry formats

Five formats appear, often mixed within a single bill
(see the `messy_flags` column in `bills_meta.csv`).

| Style | Example printed | Canonical output | Notes |
|-------|----------------|-----------------|-------|
| 0 | `03/27` | `2027-03` | MM/YY — century prefix 20 added |
| 1 | `03/2027` | `2027-03` | MM/YYYY |
| 2 | `Mar-27` | `2027-03` | 3-letter month abbreviation, hyphen separator, 2-digit year |
| 3 | `MAR 2027` | `2027-03` | Uppercase 3-letter month, space separator, 4-digit year |
| 4 | `2027-03` | `2027-03` | ISO-like; already in canonical form |

**Cleaning rule:** normalise every expiry to `YYYY-MM` before storing or
comparing.  The normaliser lives in
`app/validation/expiry_normaliser.py` and is shared by both the eval
script and the application.  Any format not matched by the five patterns
above is flagged as `expiry_parse_error` and counted as a failure in evals.

**Edge cases observed:**
- Separator varies: `/`, `-`, or space.
- Month abbreviation case varies: `Mar`, `MAR`, `mar` all appear.
- Two-digit years are always 20xx in this dataset; recheck if real bills
  from before 2000 ever appear.
- Style 0 (`03/27`) is ambiguous if the day/month order is unclear — in
  this dataset the generator always writes MM/YY, so the first token is
  always the month.

---

## 2. Medicine name typos

About 15 % of bill lines have a deliberate typo in the printed medicine
name (flag `typo` in `bills_meta.csv`).  The typo generator applies one
of three mutations to the first word only:

| Mutation | Example |
|----------|---------|
| Drop a character | `Paractamol` |
| Swap two adjacent characters | `Parcaetamol` |
| Double a character | `Paracetamol` → `Paraacetamol` |

**Labelling rule:** `labels.csv` stores the *correct clean name* regardless
of what is printed.  The extraction pipeline is expected to return the
printed name; the eval script then compares after case-folding and
whitespace normalisation.  A typo-induced mismatch is a true failure, not
a data error — fixing typos is part of the extraction problem.

**Cleaning / eval rule:**
- During eval, compare medicine names case-insensitively after collapsing
  runs of whitespace.
- Do **not** apply fuzzy matching in the eval metric; exact match after
  normalisation is the bar.  Record typo-caused failures separately in
  the failure report so they can be analysed as their own category.

---

## 3. Medicine name case

About 10 % of lines print the medicine name in all-lowercase (flag
`lowercase`).  This is independent of the typo flag — a line can have
both.

**Cleaning rule:** case-fold (`.lower()`) both sides before comparing in
the eval.  The correct label in `labels.csv` is title/mixed case; a
lowercase match is a success after normalisation.

---

## 4. Missing batch numbers

About 8 % of lines print `-` for the batch number (flag `missing_batch`).

**Labelling rule:** when the bill prints `-`, `labels.csv` stores an empty
string for `batch`.  The extraction pipeline should return an empty string
or `null` for these lines.

**Cleaning rule:** treat `"-"`, `"–"`, `"N/A"`, `None`, and `""` as
equivalent to an absent batch.  Normalise to empty string before comparing.

---

## 5. Layout differences

Four layouts appear across the five distributors:

| Layout | Distributor(s) | Column order | Special features |
|--------|---------------|-------------|-----------------|
| A | Metro Drug House, Sharma Pharma | Item, Batch, Exp, Qty, Rate, Amount | Standard table |
| B | Delta Medico Agencies | Single compact line per item | `N. Name  B:batch  E:exp  qty x rate = amount` |
| C | Green Cross Wholesale | QTY, PRODUCT, EXP, BATCH NO, RATE | Reordered columns; names in ALL CAPS |
| D | Royal Health Suppliers | Description (name + pack suffix), Batch, Exp, Qty, Rate, Net | Pack-size suffix appended (`10's`, `15's`, `1x10`, `30ml`); occasional scheme lines (`Scheme: free N`) |

**Cleaning rules by layout:**
- **A:** Parse standard left-to-right table; skip header and total rows.
- **B:** Split on two or more spaces or the delimiters `B:`, `E:`, `x`, `=`.
- **C:** Remap column positions before assigning fields; strip `.upper()` from
  names before comparing.
- **D:** Strip pack-size suffixes (`\s+\d+['s]|\s+\d+x\d+|\s+\d+ml`) from the
  medicine name.  Skip lines that start with `Scheme:`.

The regex pipeline in `evals/baseline.py` uses a layout-aware strategy
keyed on the distributor name read from `bills_meta.csv`.

---

## 6. Quantity format in layout D

Layout D writes quantity as `<N> STR` (strips).  The regex must extract
the numeric part only and store it as a plain integer.

---

## 7. What is NOT cleaned

The following items are intentional ground-truth issues and are reported
as failures, not suppressed:

- Typo mutations that change the medicine name.
- Missing batch on lines where the bill genuinely omits it.
- An expiry format that does not match any of the five known patterns.

---

## 8. Normalisation applied during eval

`evals/eval.py` applies these normalisations before comparing each field:

| Field | Normalisation |
|-------|--------------|
| `medicine` | strip, lower, collapse whitespace |
| `batch` | strip, upper; `"-"` / `"–"` → `""` |
| `expiry` | `normalise_expiry()` → `YYYY-MM`; `None` if unrecognised |
| `quantity` | cast to `int` |
| `rate` | cast to `float`, round to 2 dp |

A row is counted as a **full-row match** only if all five fields match
simultaneously.  Per-field accuracy is also reported individually.

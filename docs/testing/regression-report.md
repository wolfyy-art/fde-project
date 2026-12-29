# Regression Report

**Branch:** `feature/fde-phase2-and-observability`  
**Comparison:** Pre-change baseline vs post-implementation run (2026-12-29)

| Suite Run | Collected | Passed | Failed | Skipped | Errors | Notes |
|-----------|----------:|-------:|-------:|--------:|-------:|-------|
| Initial audit run | 143 (+1 error) | 141 | 0 | 2 | 1 | `test_upload.py` failed to collect (missing `greenlet`) |
| After dep install (before code fixes) | 155 | 151 | 2 | 2 | 0 | `MissingGreenlet` on duplicate upload + `distributor` query/form bug |
| After Phase 2–3 core fixes | 155 | 153 | 0 | 2 | 0 | Both `test_upload.py` bugs fixed; 0 deprecation warnings |
| Final suite (+ unit/security/AI/eval/E2E) | 195 | 193 | 0 | 2 | 0 | 75% coverage, Ruff 0 errors |

No regressions were introduced in existing tests (`test_baseline.py`, `test_eval.py`, `test_extraction.py`, `test_llm.py`, `test_models.py`, `test_upload.py`).

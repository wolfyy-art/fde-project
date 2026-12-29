# Guardrail Checklist — Phase 2

Each guardrail maps to at least one named pytest test.  Add a row every time
a new safety constraint is introduced.  Mark status after each sub-step.

| # | Guardrail | Rule | Named test | Status |
|---|-----------|------|------------|--------|
| G01 | `sha256` duplicate check on upload | A4 | `TestSchema::test_bills_has_sha256` | ✅ A1 |
| G02 | `needs_review` flag on Bill; set when LLM fails | A, R5 | `TestSchema::test_bills_has_needs_review`, `TestBillRoundTrip::test_create_bill_defaults` | ✅ A1 |
| G03 | `BillStatus.needs_review` enum value exists | R5 | `TestSchema::test_bill_status_enum_includes_needs_review` | ✅ A1 |
| G04 | `confidence` column on BillLine | A2 | `TestSchema::test_bill_lines_has_confidence` | ✅ A1 |
| G05 | `flagged` + `flag_reason` on BillLine | B1 | `TestSchema::test_bill_lines_has_flagged` | ✅ A1 |
| G06 | `shelf_qty` on BillLine (owner confirmation) | C2 | `TestSchema::test_bill_lines_has_shelf_qty` | ✅ A1 |
| G07 | `llm_logs` has FK to `bills` (no orphan logs) | R8 | `TestSchema::test_llm_logs_has_bill_fk` | ✅ A1 |
| G08 | No `prompt`/`response`/`raw_text` column in `llm_logs` | R8 | `TestLLMLogRoundTrip::test_llm_log_no_raw_data_columns` | ✅ A1 |
| G09 | Claim starts as `draft`, never `sent` by default | R7 | `TestClaimRoundTrip::test_claim_default_status` | ✅ A1 |
| G10 | PII masked before any text reaches the LLM | R4 | `TestPIIMasking::test_gstin_masked_before_send`, `TestPIIMasking::test_phone_masked_before_send` | ✅ A2 |
| G11 | LLM client created lazily (no key at import time) | A2 | `TestLazyClient::test_import_does_not_call_genai_client`, `TestLazyClient::test_get_client_creates_on_first_call` | ✅ A2 |
| G12 | LLM output validated against Pydantic schema; invalid → retry once | R5 | `TestSchemaValidation::test_missing_required_field_raises`, `TestCallGeminiFailure::test_raises_after_retry_exhausted` | ✅ A2 |
| G13 | Unvalidated rows never saved as correct | R5 | `TestNeedsReview::test_llm_failure_sets_needs_review`, `TestNeedsReview::test_invalid_schema_sets_needs_review`, `TestNeedsReview::test_non_json_response_sets_needs_review` | ✅ A3 |
| G14 | Vision model only called when text/OCR fails | A3 | `TestVisionFallback::test_pdf_with_good_text_does_not_use_vision`, `TestVisionFallback::test_photo_with_no_ocr_text_uses_vision`, `TestVisionFallback::test_pdf_with_thin_text_falls_back_to_vision` | ✅ A3 |
| G15 | Duplicate file rejected via SHA-256 check | A4 | `tests/test_upload.py::TestUploadDuplicateCheck::test_duplicate_file_returns_existing_record` | ✅ A4 |
| G16 | `quantity × rate` sanity check | B1 | `tests/unit/test_expiry_and_validation.py::TestValidationGuardrails::test_g16_high_line_total_flagged` | ✅ B1 |
| G17 | Expiry ≥ bill date | B1 | `tests/unit/test_expiry_and_validation.py::TestValidationGuardrails::test_g17_expiry_before_bill_date_flagged` | ✅ B1 |
| G18 | Confidence threshold flag | B1 | `tests/unit/test_expiry_and_validation.py::TestValidationGuardrails::test_g18_low_confidence_flagged` | ✅ B1 |
| G19 | No external send without approval | R7 | `tests/e2e/test_pharmacy_workflow.py::TestCompletePharmacyWorkflow::test_full_end_to_end_claim_lifecycle` | ✅ C2 |

Legend: ✅ = test written and passing | ⬜ = planned, not yet written

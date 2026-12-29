"""
app/llm/schemas.py

Pydantic schemas that every LLM response must conform to (Rule 5).

Parsing against these schemas is the first thing that happens after every
Gemini call.  If parsing fails, the call is retried once; if it fails again
the bill is marked needs_review for human intervention.

The `confidence` field on ExtractedLine lets the LLM signal uncertainty about
individual lines.  Downstream validation uses it to flag low-confidence rows
without discarding them entirely.
"""

from pydantic import BaseModel, Field, field_validator


class ExtractedLine(BaseModel):
    """One medicine line as the LLM understood it from the bill."""

    line_no: int = Field(description="1-based position on the bill")
    medicine: str = Field(description="Corrected canonical medicine name")
    batch: str | None = Field(
        default=None,
        description="Batch number; null or empty string when absent on the bill",
    )
    expiry_raw: str = Field(description="Expiry exactly as printed on the bill")
    quantity: int = Field(description="Whole number quantity")
    rate: float = Field(description="Per-unit rate in rupees")
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description=(
            "LLM's self-reported certainty for this line (0–1). "
            "Use < 1.0 when the name is unclear or the expiry format is unusual."
        ),
    )

    @field_validator("medicine")
    @classmethod
    def medicine_not_empty(cls, v: str) -> str:
        """Medicine name must be non-empty after stripping whitespace."""
        if not v or not v.strip():
            raise ValueError("medicine name must not be empty")
        return v.strip()

    @field_validator("quantity")
    @classmethod
    def quantity_positive(cls, v: int) -> int:
        """Quantity must be a positive integer."""
        if v <= 0:
            raise ValueError(f"quantity must be > 0, got {v}")
        return v

    @field_validator("rate")
    @classmethod
    def rate_positive(cls, v: float) -> float:
        """Rate must be a positive number."""
        if v <= 0:
            raise ValueError(f"rate must be > 0, got {v}")
        return v


class ExtractionResult(BaseModel):
    """Full extraction output for one bill — a list of lines."""

    lines: list[ExtractedLine]

    @field_validator("lines")
    @classmethod
    def at_least_one_line(cls, v: list[ExtractedLine]) -> list[ExtractedLine]:
        """An extraction result with zero lines is almost certainly an error."""
        if not v:
            raise ValueError("extraction returned zero lines — likely a parse error")
        return v


class ClaimDraft(BaseModel):
    """Draft return-claim text produced by the LLM."""

    distributor: str
    claim_text: str = Field(description="Human-readable claim letter draft")
    total_items: int
    total_value: float

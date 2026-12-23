"""
app/llm/schemas.py

Pydantic schemas that all LLM responses must conform to (Rule 5).
Parsing against these schemas is the first thing that happens after every
Gemini call.  If parsing fails once, the call is retried; if it fails again
the item is flagged for human review.
"""

from pydantic import BaseModel, Field


class ExtractedLine(BaseModel):
    """One medicine line as the LLM understood it from the bill."""

    line_no: int = Field(description="1-based position on the bill")
    medicine: str = Field(description="Medicine name as printed (not corrected)")
    batch: str | None = Field(default=None, description="Batch number; null if absent")
    expiry_raw: str = Field(description="Expiry exactly as printed on the bill")
    quantity: int = Field(description="Whole number quantity")
    rate: float = Field(description="Per-unit rate in rupees")


class ExtractionResult(BaseModel):
    """Full extraction output for one bill — a list of lines."""

    lines: list[ExtractedLine]


class ClaimDraft(BaseModel):
    """Draft return-claim text produced by the LLM."""

    distributor: str
    claim_text: str = Field(description="Human-readable claim letter draft")
    total_items: int
    total_value: float

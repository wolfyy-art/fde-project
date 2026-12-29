"""
app/claims/drafter.py

Drafts a polite return-claim letter for a set of near-expiry items.
Totals are ALWAYS computed in plain Python (Rule 6) and verified against
the LLM output so the model cannot alter numbers or make approval decisions.

Nothing is sent externally until a human owner explicitly approves it (Rule 7).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.llm.client import call_gemini
from app.llm.schemas import ClaimDraft

logger = logging.getLogger(__name__)

_DRAFT_PROMPT_TEMPLATE = """\
Write a professional return-claim letter to a pharmaceutical distributor.
Return ONLY a JSON object — no markdown, no extra text:

{{
  "distributor": "{distributor}",
  "claim_text": "<letter here>",
  "total_items": {total_items},
  "total_value": {total_value}
}}

Details (pre-computed, do not change totals):
  Distributor: {distributor}
  Total items: {total_items}
  Total value (Rs): {total_value}

Item list:
{item_list}

The letter should be polite, cite each medicine and batch, and reference the
distributor's {return_window_days}-day return policy.
"""


def compute_claim_totals(items: list[dict[str, Any]]) -> tuple[int, float]:
    """Compute item count and total claim value in plain Python (Rule 6)."""
    total_items = len(items)
    total_value = round(sum(float(i["quantity"]) * float(i["rate"]) for i in items), 2)
    return total_items, total_value


def build_fallback_draft_text(
    distributor: str,
    items: list[dict[str, Any]],
    return_window_days: int,
) -> ClaimDraft:
    """
    Deterministic plain-Python claim letter used when AI drafting is
    unavailable.  Still requires explicit human approval before export.
    """
    total_items, total_value = compute_claim_totals(items)
    lines = "\n".join(
        f"  {idx}. {i['medicine']} | Batch: {i.get('batch') or 'N/A'} "
        f"| Expiry: {i['expiry']} | Qty: {i['quantity']} | Rate: Rs {float(i['rate']):.2f} "
        f"| Line Value: Rs {float(i['quantity']) * float(i['rate']):.2f}"
        for idx, i in enumerate(items, start=1)
    )
    text = (
        f"Dear {distributor} Team,\n\n"
        f"We would like to request a return for the following {total_items} near-expiry "
        f"item(s) under your {return_window_days}-day return policy:\n\n"
        f"{lines}\n\n"
        f"Total Items: {total_items}\n"
        f"Total Claim Value: Rs {total_value:.2f}\n\n"
        f"Please confirm the return pick-up schedule and credit note process.\n\n"
        f"Regards,\nPharmacy Owner (Draft — pending review and approval)"
    )
    return ClaimDraft(
        distributor=distributor,
        claim_text=text,
        total_items=total_items,
        total_value=total_value,
    )


def draft_claim(
    distributor: str,
    items: list[dict[str, Any]],  # each: {medicine, batch, expiry, quantity, rate}
    return_window_days: int,
    *,
    client: Any = None,
) -> tuple[ClaimDraft, dict[str, Any]]:
    """
    Generate a draft return-claim letter via Gemini.
    Totals are computed here in Python and enforced after parsing.
    """
    total_items, total_value = compute_claim_totals(items)

    item_lines = "\n".join(
        f"  - {i['medicine']} | Batch: {i.get('batch') or 'N/A'} "
        f"| Expiry: {i['expiry']} | Qty: {i['quantity']} | Rate: {i['rate']}"
        for i in items
    )

    prompt = _DRAFT_PROMPT_TEMPLATE.format(
        distributor=distributor,
        total_items=total_items,
        total_value=total_value,
        item_list=item_lines,
        return_window_days=return_window_days,
    )

    if client is not None:
        response_text, llm_log = call_gemini(
            prompt, purpose="claim_draft", response_mime_type="application/json", client=client
        )
    else:
        response_text, llm_log = call_gemini(prompt, purpose="claim_draft")

    text = (response_text or "").strip()
    if text.startswith("```"):
        parts = text.splitlines()
        text = "\n".join(parts[1:-1] if len(parts) > 1 and parts[-1].strip() == "```" else parts[1:])

    try:
        data = json.loads(text)
        draft = ClaimDraft.model_validate(data)
    except Exception as exc:
        raise ValueError(f"Claim draft failed schema validation: {exc}") from exc

    # Never allow the LLM to alter Python-computed totals (Rule 6)
    draft.total_items = total_items
    draft.total_value = total_value
    draft.distributor = distributor
    return draft, llm_log

"""
app/claims/drafter.py

Asks Gemini to write a polite return-claim letter for a set of near-expiry
items.  The LLM only writes prose; totals are computed here first and
injected into the prompt so the LLM can't invent numbers (Rule 6).

The resulting ClaimDraft is validated against its Pydantic schema (Rule 5).
Nothing is sent externally until a human approves it in the UI (Rule 7).
"""

import json
import logging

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


def draft_claim(
    distributor: str,
    items: list[dict],  # each: {medicine, batch, expiry, quantity, rate}
    return_window_days: int,
) -> tuple[ClaimDraft, dict]:
    """
    Generate a draft return-claim letter via Gemini.

    *items* must be pre-validated and near-expiry (decided by expiry.checker).
    Totals are computed here, not by the LLM.

    Returns (ClaimDraft, llm_log_dict).
    Raises ValueError if the LLM response fails schema validation.
    """
    # Totals computed in plain Python (Rule 6)
    total_items = len(items)
    total_value = round(sum(i["quantity"] * i["rate"] for i in items), 2)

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

    response_text, llm_log = call_gemini(prompt, purpose="claim_draft")

    try:
        data = json.loads(response_text)
        draft = ClaimDraft.model_validate(data)
    except Exception as exc:
        raise ValueError(f"Claim draft failed schema validation: {exc}") from exc

    return draft, llm_log

"""
app/integrations/gmail_draft.py

Optional Gmail draft creation helper for approved return claims.
Never sends email automatically — creates a draft only after owner approval.
"""

from __future__ import annotations

import base64
import logging
from email.message import EmailMessage
from typing import Any

import httpx

from app.config import settings
from app.integrations.google_sheets import IntegrationError, _ensure_approved

logger = logging.getLogger(__name__)


def _build_raw_rfc822(sender: str, recipient: str, subject: str, body_text: str) -> str:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body_text)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")


async def create_gmail_draft(
    claim_payload: dict[str, Any],
    *,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Create a Gmail draft (never send) for an approved return claim."""
    _ensure_approved(str(claim_payload.get("status", "")))

    if not settings.GMAIL_ENABLED:
        return {"created": False, "draft_id": None, "message": "Gmail integration disabled."}

    token = settings.GMAIL_ACCESS_TOKEN.strip()
    recipient = settings.GMAIL_RECIPIENT.strip()
    sender = settings.GMAIL_SENDER.strip() or recipient
    if not token or not recipient:
        raise IntegrationError(
            "Gmail integration enabled but GMAIL_ACCESS_TOKEN or GMAIL_RECIPIENT is missing."
        )

    subject = (
        f"Return Claim #{claim_payload['claim_id']} — {claim_payload['distributor']} "
        f"({claim_payload['total_items']} items)"
    )
    raw_msg = _build_raw_rfc822(
        sender=sender,
        recipient=recipient,
        subject=subject,
        body_text=str(claim_payload.get("draft_text") or ""),
    )

    url = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {"message": {"raw": raw_msg}}

    if http_client is not None:
        resp = await http_client.post(
            url, headers=headers, json=payload, timeout=settings.GMAIL_TIMEOUT_SECONDS
        )
    else:
        async with httpx.AsyncClient(timeout=settings.GMAIL_TIMEOUT_SECONDS) as client:
            resp = await client.post(url, headers=headers, json=payload)

    if resp.status_code >= 400:
        logger.warning("Gmail draft creation returned HTTP %s", resp.status_code)
        raise IntegrationError(f"Gmail API error (HTTP {resp.status_code}).")

    draft_id = (resp.json() if resp.content else {}).get("id")
    return {"created": True, "draft_id": draft_id, "message": "Gmail draft created."}

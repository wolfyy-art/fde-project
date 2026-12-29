"""
app/integrations/google_sheets.py

Exports ONLY owner-approved return claims to Google Sheets via the Sheets
API v4 REST endpoint.

Safety guarantees:
  - Strictly rejects any claim whose status is not 'approved'.
  - Never hardcodes credentials — reads token and spreadsheet ID from settings.
  - Uses explicit HTTP timeout and tenacity retries for transient failures.
  - Prevents duplicate exports when export_status == 'exported' or export_ref is set.
  - Uses injectable httpx.AsyncClient so automated tests can mock cleanly.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import settings

logger = logging.getLogger(__name__)


class IntegrationError(RuntimeError):
    """Raised when an external integration fails after retries."""


class UnapprovedClaimError(ValueError):
    """Raised when attempting to export or send a claim that is not approved."""


@dataclass
class ExportResult:
    exported: bool
    duplicate: bool
    export_ref: str | None
    message: str


def _ensure_approved(status: str) -> None:
    if status != "approved":
        raise UnapprovedClaimError(
            f"Refusing to export claim with status '{status}'. "
            "Explicit owner approval is mandatory."
        )


def _format_claim_row(claim_payload: dict[str, Any]) -> list[str]:
    return [
        str(claim_payload["claim_id"]),
        str(claim_payload["distributor"]),
        str(claim_payload["status"]),
        str(claim_payload["total_items"]),
        f"{float(claim_payload['total_value']):.2f}",
        str(claim_payload.get("approved_by") or ""),
        str(claim_payload.get("approved_at") or ""),
    ]


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.2, min=0.1, max=2.0),
    retry=retry_if_exception_type((httpx.TimeoutException, httpx.NetworkError)),
    reraise=True,
)
async def _append_row_with_retry(
    *,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_seconds: int,
    http_client: httpx.AsyncClient | None = None,
) -> httpx.Response:
    if http_client is not None:
        resp = await http_client.post(url, headers=headers, json=body, timeout=timeout_seconds)
    else:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            resp = await client.post(url, headers=headers, json=body)

    if resp.status_code >= 500:
        raise httpx.NetworkError(f"Google Sheets transient HTTP {resp.status_code}")
    return resp


async def export_claim_to_sheets(
    claim_payload: dict[str, Any],
    *,
    http_client: httpx.AsyncClient | None = None,
) -> ExportResult:
    """
    Append an approved return claim summary row to the configured Google Sheet.
    """
    _ensure_approved(str(claim_payload.get("status", "")))

    # Idempotency / duplicate-export guard
    existing_ref = claim_payload.get("export_ref")
    if existing_ref or claim_payload.get("export_status") == "exported":
        return ExportResult(
            exported=False,
            duplicate=True,
            export_ref=existing_ref,
            message="Claim was already exported to Google Sheets.",
        )

    spreadsheet_id = settings.GOOGLE_SHEETS_SPREADSHEET_ID.strip()
    token = settings.GOOGLE_SHEETS_ACCESS_TOKEN.strip()
    if not spreadsheet_id or not token:
        raise IntegrationError(
            "Google Sheets integration is not configured. Set "
            "GOOGLE_SHEETS_SPREADSHEET_ID and GOOGLE_SHEETS_ACCESS_TOKEN."
        )

    worksheet = settings.GOOGLE_SHEETS_WORKSHEET.strip() or "ReturnClaims"
    url = (
        f"{settings.GOOGLE_SHEETS_API_BASE.rstrip('/')}/spreadsheets/{spreadsheet_id}"
        f"/values/{worksheet}!A1:G1:append?valueInputOption=USER_ENTERED"
    )
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    body = {"values": [_format_claim_row(claim_payload)]}

    try:
        resp = await _append_row_with_retry(
            url=url,
            headers=headers,
            body=body,
            timeout_seconds=settings.GOOGLE_SHEETS_TIMEOUT_SECONDS,
            http_client=http_client,
        )
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        logger.warning("Google Sheets export failed after retries: %s", type(exc).__name__)
        raise IntegrationError(f"Google Sheets export failed: {type(exc).__name__}") from exc

    if resp.status_code >= 400:
        logger.warning("Google Sheets API returned HTTP %s", resp.status_code)
        raise IntegrationError(f"Google Sheets API rejected request (HTTP {resp.status_code}).")

    data = resp.json() if resp.content else {}
    updated_range = (
        data.get("updates", {}).get("updatedRange")
        or f"{worksheet}:claim-{claim_payload['claim_id']}"
    )
    return ExportResult(
        exported=True,
        duplicate=False,
        export_ref=updated_range,
        message=f"Claim exported to Google Sheets ({updated_range}).",
    )

"""
app/security/auth.py

Owner authentication guard for sensitive actions:
  - approving / rejecting / exporting return claims
  - editing distributor return-window policies

Behavior:
  - When OWNER_API_KEY is configured, require matching X-Owner-API-Key header
    (constant-time comparison). Never log or expose the key.
  - When ENVIRONMENT=production and OWNER_API_KEY is missing, fail safely (503).
  - In development/test without OWNER_API_KEY, allow only if
    ALLOW_UNAUTHENTICATED_DEV=true; otherwise reject with 401.
"""

from __future__ import annotations

import hmac
import logging

from fastapi import Header, HTTPException

from app.config import settings

logger = logging.getLogger(__name__)


async def require_owner_auth(
    x_owner_api_key: str | None = Header(default=None, alias="X-Owner-API-Key"),
) -> str:
    """
    Validate owner authorization and return a safe actor label for audit logs.
    """
    configured_key = settings.OWNER_API_KEY.strip()

    if configured_key:
        if not x_owner_api_key or not hmac.compare_digest(
            x_owner_api_key.encode("utf-8"),
            configured_key.encode("utf-8"),
        ):
            logger.warning("Unauthorized owner action attempt")
            raise HTTPException(
                status_code=401,
                detail="Valid X-Owner-API-Key header is required for this action.",
            )
        return "owner_api_key"

    if settings.is_production:
        logger.error("OWNER_API_KEY missing in production environment")
        raise HTTPException(
            status_code=503,
            detail="Owner authentication is not configured on the server.",
        )

    if settings.ALLOW_UNAUTHENTICATED_DEV:
        return "dev_owner"

    raise HTTPException(
        status_code=401,
        detail=(
            "OWNER_API_KEY is not configured. Set OWNER_API_KEY or enable "
            "ALLOW_UNAUTHENTICATED_DEV=true for local development only."
        ),
    )

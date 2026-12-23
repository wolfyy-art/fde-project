"""
app/api/routes.py

All FastAPI route definitions.  Thin layer: routes validate inputs, call the
relevant service function, and return responses.  Business logic lives in the
sub-packages, not here.
"""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session

router = APIRouter()


@router.get("/health")
async def health_check():
    """Liveness probe used by Docker and GitHub Actions."""
    return {"status": "ok"}


@router.post("/bills/upload")
async def upload_bill(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
):
    """
    Accept a PDF or image bill, persist it, and trigger extraction.
    Returns the new bill_id so the UI can poll for results.
    TODO: implement in Step 2 (extraction module).
    """
    raise HTTPException(status_code=501, detail="Not implemented yet")


@router.get("/bills/{bill_id}")
async def get_bill(bill_id: str, session: AsyncSession = Depends(get_session)):
    """Return extraction results and validation status for one bill."""
    raise HTTPException(status_code=501, detail="Not implemented yet")


@router.get("/expiry/near")
async def near_expiry(session: AsyncSession = Depends(get_session)):
    """List all bill lines that fall within their distributor's return window."""
    raise HTTPException(status_code=501, detail="Not implemented yet")


@router.post("/claims/draft")
async def create_claim_draft(session: AsyncSession = Depends(get_session)):
    """Generate a draft return claim for a distributor. Requires human approval before sending."""
    raise HTTPException(status_code=501, detail="Not implemented yet")


@router.post("/claims/{claim_id}/approve")
async def approve_claim(claim_id: int, session: AsyncSession = Depends(get_session)):
    """
    Human-approval step (Rule 7).
    Sets claim status to 'approved' — does NOT send anything externally yet.
    """
    raise HTTPException(status_code=501, detail="Not implemented yet")

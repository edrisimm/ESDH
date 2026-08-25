import logging
from typing import List

from fastapi import APIRouter, HTTPException

from src.gateway.services.lakefs_client import LakeFSError, list_repositories

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/repositories", response_model=List[str], tags=["repositories"])
async def get_repositories():
    """List every provisioned LakeFS repository (project) on this platform.

    Deliberately not scoped by X-CESDH-Repository — callers use this to
    discover which repository names exist before picking one, e.g. to
    populate a repository selector.
    """
    try:
        return list_repositories()
    except LakeFSError as exc:
        raise HTTPException(status_code=503, detail=f"LakeFS unavailable: {exc}")

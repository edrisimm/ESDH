from typing import Dict, List, Literal, Optional
from pydantic import BaseModel


class UploadResponse(BaseModel):
    status: Literal["success", "validation_failed"]
    dataset_id: str
    lakefs_uri: str
    lakefs_commit_id: str
    format_detected: str
    validation_status: Literal["passed", "warnings", "failed"]
    validation_hard_errors: List[str]
    validation_warnings: List[str]
    entity_counts: Dict[str, int]
    entity_total: int
    file_size_bytes: int
    checksum: str
    superseded_dataset_ids: List[str] = []
    lineage_activity_id: Optional[str] = None

"""Pydantic request/response models for the versioning router."""

from pydantic import BaseModel, Field


class RepositoryCreateResponse(BaseModel):
    repository: str
    created: bool


class BranchCreateRequest(BaseModel):
    branch: str = Field(..., description="New branch name (no spaces)")
    source: str = Field("main", description="Branch or commit to fork from")


class BranchCreateResponse(BaseModel):
    repository: str
    branch: str
    source: str
    head: str = Field(..., description="Head commit id of the new branch")


class TagCreateRequest(BaseModel):
    tag: str = Field(..., description="Tag name; immutable once created")
    ref: str = Field("main", description="Branch name or commit id the tag points at")


class TagResponse(BaseModel):
    repository: str
    tag: str
    commit_id: str


class RepositoryDeleteResponse(BaseModel):
    """Per-store teardown report — a partial teardown must be visible."""

    repository: str
    datasets_removed: int
    graphs_dropped: int
    objects_removed: int
    lakefs_deleted: bool
    bucket_deleted: bool
    # Scenario graphs are keyed by scenario_id alone, not by repository, so two
    # projects using the same scenario_id share one graph. Dropped counts the
    # graphs this project solely owned; retained counts those left in place
    # because another project still owns them (only this project's stamp went).
    scenario_graphs_dropped: int = 0
    scenario_graphs_retained: int = 0
    warnings: list[str] = []

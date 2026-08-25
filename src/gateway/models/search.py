from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class SearchResponse(BaseModel):
    query: str
    sparql_executed: str
    translation_method: str
    results: List[Dict[str, Any]]
    result_count: int


class SparqlRequest(BaseModel):
    query: str


class DatasetResolveResponse(BaseModel):
    dataset_id: str
    lakefs_uri: str
    format: str
    branch: str
    validation_status: str
    entity_counts: Dict[str, int]


class DatasetDeleteResponse(BaseModel):
    dataset_id: str
    # None when the catalog entry was purged but storage removal could not
    # run — e.g. the object or its repository was already gone.
    lakefs_commit_id: Optional[str] = None


class ScenarioDeleteResponse(BaseModel):
    scenario_id: str
    datasets_unlinked: int
    datasets_deleted: int

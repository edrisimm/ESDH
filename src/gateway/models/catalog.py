from typing import List, Optional

from pydantic import BaseModel


class BranchSummary(BaseModel):
    branch: str
    dataset_count: int
    last_uploaded: Optional[str] = None


class ScenarioSummary(BaseModel):
    scenario_id: str
    name: Optional[str] = None
    target_year: Optional[int] = None
    region: Optional[str] = None
    temporal_resolution: Optional[str] = None
    dataset_count: int


class DatasetSummary(BaseModel):
    dataset_id: str
    title: str
    format: str
    branch: str
    owner: str
    uploaded: str
    validation_status: str
    entity_classes: List[str]
    # dcat:keyword tags derived at ingest from entity classes, scenario region /
    # target year, and format. Defaulted so rows catalogued before the
    # enrichment landed still deserialise.
    keywords: List[str] = []
    # Single-valued domain metadata, present only when the uploader supplied it.
    carrier: Optional[str] = None
    unit: Optional[str] = None
    temporal_resolution: Optional[str] = None
    license: Optional[str] = None
    file_size_kb: Optional[int] = None
    repository: Optional[str] = None


class EntityClassSummary(BaseModel):
    class_name: str
    dataset_count: int

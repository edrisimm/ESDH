from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class AttributeIn(BaseModel):
    value: Any
    unit: Optional[str] = None
    provenance_ref: Optional[str] = None


class RelationIn(BaseModel):
    target_entity_id: str


class CreateEntityRequest(BaseModel):
    class_name: str
    entity_id: str
    attributes: Optional[Dict[str, AttributeIn]] = {}
    relations: Optional[Dict[str, str]] = {}


class PatchEntityRequest(BaseModel):
    attributes: Optional[Dict[str, AttributeIn]] = {}
    relations: Optional[Dict[str, str]] = {}


class AttributeOut(BaseModel):
    id: str
    value: Any
    unit: Optional[str] = None
    provenance_ref: Optional[str] = None


class RelationOut(BaseModel):
    id: str
    target_entity_ids: List[str]


class EntityResponse(BaseModel):
    entity_id: str
    class_name: str
    attributes: List[AttributeOut]
    relations: List[RelationOut]

import re
from typing import Optional, Tuple
from fastapi import Depends, Header, HTTPException

from src.gateway.services.cesdm_store import Model, ModelRegistry, get_registry
from src.gateway.services.fuseki_client import FusekiClient, get_fuseki_client


def registry_dep() -> ModelRegistry:
    return get_registry()


def fuseki_dep() -> FusekiClient:
    return get_fuseki_client()


_REPO_NAME_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def valid_repository(repository: str = Header(..., alias="X-CESDH-Repository")) -> str:
    """Every request must declare its target project repository — the platform is
    multi-repository native, with no platform-wide default.

    Since each LakeFS repository maps 1:1 to a dedicated MinIO bucket, the name
    must also be a valid S3 bucket name: lowercase alphanumeric and hyphens.
    """
    if not _REPO_NAME_RE.match(repository):
        raise HTTPException(
            status_code=422,
            detail=(
                f"'X-CESDH-Repository' must be lowercase alphanumeric with hyphens only "
                f"(e.g. 'project-alpha', not {repository!r})"
            ),
        )
    return repository


def model_dep(
    dataset_id: str,
    repository: str = Depends(valid_repository),
    registry: ModelRegistry = Depends(registry_dep),
) -> Model:
    model = registry.get(repository, dataset_id)
    if model is None:
        # Generic 404 whether dataset_id is unknown or belongs to another
        # repository — never confirm cross-tenant existence to the caller.
        raise HTTPException(status_code=404, detail=f"Dataset '{dataset_id}' not found in registry")
    return model


def find_entity(model: Model, entity_id: str) -> Optional[Tuple[str, object]]:
    for cls_name, entities in model.entities.items():
        if entity_id in entities:
            return cls_name, entities[entity_id]
    return None


def _entity_to_dict(cls_name: str, entity) -> dict:
    attrs = []
    rels = []
    data = entity.data or {}
    for key, val in data.items():
        if isinstance(val, dict) and "value" in val:
            attrs.append({
                "id": key,
                "value": val.get("value"),
                "unit": val.get("unit"),
                "provenance_ref": val.get("provenance_ref"),
            })
        elif isinstance(val, dict) and "target_entity_ids" in val:
            rels.append({"id": key, "target_entity_ids": val["target_entity_ids"]})
        elif isinstance(val, list):
            rels.append({"id": key, "target_entity_ids": val})
    return {
        "entity_id": entity.id,
        "class_name": cls_name,
        "attributes": attrs,
        "relations": rels,
    }

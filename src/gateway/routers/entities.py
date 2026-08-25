import asyncio
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException

from src.gateway.dependencies import (
    _entity_to_dict,
    find_entity,
    model_dep,
    registry_dep,
    valid_repository,
)
from src.gateway.models.entity import (
    CreateEntityRequest,
    EntityResponse,
    PatchEntityRequest,
)
from src.gateway.services.cesdm_store import Model, ModelRegistry

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/{dataset_id}/entities", response_model=EntityResponse, status_code=201)
async def create_entity(
    dataset_id: str,
    req: CreateEntityRequest,
    model: Model = Depends(model_dep),
    registry: ModelRegistry = Depends(registry_dep),
    repository: str = Depends(valid_repository),
):
    lock = registry.lock(repository, dataset_id)
    loop = asyncio.get_event_loop()

    async with lock:
        try:
            await loop.run_in_executor(None, model.add_entity, req.class_name, req.entity_id)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

        for attr_name, attr_in in (req.attributes or {}).items():
            try:
                await loop.run_in_executor(
                    None,
                    model.add_attribute,
                    req.entity_id,
                    attr_name,
                    attr_in.value,
                    attr_in.unit,
                    attr_in.provenance_ref,
                )
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Attribute '{attr_name}': {exc}")

        for rel_name, target_id in (req.relations or {}).items():
            try:
                await loop.run_in_executor(
                    None, model.add_relation, req.entity_id, rel_name, target_id
                )
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Relation '{rel_name}': {exc}")

    result = find_entity(model, req.entity_id)
    if result is None:
        raise HTTPException(status_code=500, detail="Entity created but not found")
    cls_name, entity = result
    return EntityResponse(**_entity_to_dict(cls_name, entity))


@router.get("/{dataset_id}/entities", response_model=List[EntityResponse])
async def list_entities(
    dataset_id: str,
    class_name: Optional[str] = None,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    results = []
    for cls, entities in model.entities.items():
        if class_name and cls != class_name:
            continue
        for ent in entities.values():
            results.append(EntityResponse(**_entity_to_dict(cls, ent)))
    return results


@router.get("/{dataset_id}/entities/{entity_id}", response_model=EntityResponse)
async def get_entity(
    dataset_id: str,
    entity_id: str,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    result = find_entity(model, entity_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found")
    cls_name, entity = result
    return EntityResponse(**_entity_to_dict(cls_name, entity))


@router.patch("/{dataset_id}/entities/{entity_id}", response_model=EntityResponse)
async def patch_entity(
    dataset_id: str,
    entity_id: str,
    req: PatchEntityRequest,
    model: Model = Depends(model_dep),
    registry: ModelRegistry = Depends(registry_dep),
    repository: str = Depends(valid_repository),
):
    result = find_entity(model, entity_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found")

    lock = registry.lock(repository, dataset_id)
    loop = asyncio.get_event_loop()

    async with lock:
        for attr_name, attr_in in (req.attributes or {}).items():
            try:
                await loop.run_in_executor(
                    None,
                    model.add_attribute,
                    entity_id,
                    attr_name,
                    attr_in.value,
                    attr_in.unit,
                    attr_in.provenance_ref,
                )
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Attribute '{attr_name}': {exc}")

        for rel_name, target_id in (req.relations or {}).items():
            try:
                await loop.run_in_executor(
                    None, model.add_relation, entity_id, rel_name, target_id
                )
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Relation '{rel_name}': {exc}")

    cls_name, entity = find_entity(model, entity_id)
    return EntityResponse(**_entity_to_dict(cls_name, entity))


@router.delete("/{dataset_id}/entities/{entity_id}", status_code=204)
async def delete_entity(
    dataset_id: str,
    entity_id: str,
    model: Model = Depends(model_dep),
    registry: ModelRegistry = Depends(registry_dep),
    repository: str = Depends(valid_repository),
):
    result = find_entity(model, entity_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Entity '{entity_id}' not found")
    cls_name, _ = result
    lock = registry.lock(repository, dataset_id)
    async with lock:
        model.entities[cls_name].pop(entity_id, None)

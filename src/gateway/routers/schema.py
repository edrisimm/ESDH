import json
import os
import tempfile
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse

from src.gateway.dependencies import model_dep, valid_repository
from src.gateway.services.cesdm_store import Model

router = APIRouter()


@router.get("/{dataset_id}/schema/classes", response_model=List[str])
async def list_classes(
    model: Model = Depends(model_dep), repository: str = Depends(valid_repository)
):
    return sorted(model.classes.keys())


@router.get("/{dataset_id}/schema/classes/{class_name}")
async def get_class(
    class_name: str,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    info = model.debug_schema()
    if class_name not in info:
        raise HTTPException(status_code=404, detail=f"Class '{class_name}' not in schema")
    return JSONResponse(content=info[class_name])


@router.get("/{dataset_id}/schema/tree", response_class=PlainTextResponse)
async def schema_tree(
    model: Model = Depends(model_dep), repository: str = Depends(valid_repository)
):
    return model.format_class_tree()


@router.get("/{dataset_id}/schema/json-schema")
async def json_schema(
    model: Model = Depends(model_dep), repository: str = Depends(valid_repository)
):
    tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    tmp.close()
    try:
        model.export_json_schema(tmp.name)
        with open(tmp.name, "r") as f:
            schema = json.load(f)
    finally:
        os.unlink(tmp.name)
    return JSONResponse(content=schema)

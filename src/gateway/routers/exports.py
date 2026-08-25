import asyncio
import io
import json
import os
import shutil
import tempfile
import zipfile

from fastapi import APIRouter, Depends, UploadFile, File
from fastapi.responses import JSONResponse, StreamingResponse

from src.gateway.dependencies import model_dep, registry_dep, valid_repository
from src.gateway.services.cesdm_store import Model, ModelRegistry
from src.ingestion import validator

router = APIRouter()


def _zip_dir(dir_path: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(dir_path):
            for fname in files:
                full = os.path.join(root, fname)
                arc = os.path.relpath(full, dir_path)
                zf.write(full, arc)
    return buf.getvalue()


@router.get("/{dataset_id}/export/json")
async def export_json(
    dataset_id: str,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    tmp.close()
    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, model.export_json, tmp.name)
        with open(tmp.name, "r") as f:
            data = json.load(f)
    finally:
        os.unlink(tmp.name)
    return JSONResponse(content=data, headers={"Content-Disposition": f'attachment; filename="{dataset_id}.json"'})


@router.get("/{dataset_id}/export/yaml")
async def export_yaml(
    dataset_id: str,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    tmp = tempfile.NamedTemporaryFile(suffix=".yaml", delete=False)
    tmp.close()
    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, model.export_yaml, tmp.name)
        with open(tmp.name, "r") as f:
            content = f.read()
    finally:
        os.unlink(tmp.name)
    return StreamingResponse(
        io.BytesIO(content.encode()),
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{dataset_id}.yaml"'},
    )


@router.get("/{dataset_id}/export/csv")
async def export_csv(
    dataset_id: str,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    tmpdir = tempfile.mkdtemp()
    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, model.export_csv_by_class_wide, tmpdir)
        zip_bytes = _zip_dir(tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return StreamingResponse(
        io.BytesIO(zip_bytes),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{dataset_id}_csv.zip"'},
    )


@router.get("/{dataset_id}/export/datapackage")
async def export_datapackage(
    dataset_id: str,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    tmpdir = tempfile.mkdtemp()
    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, model.export_datapackage, tmpdir)
        zip_bytes = _zip_dir(tmpdir)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return StreamingResponse(
        io.BytesIO(zip_bytes),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{dataset_id}_datapackage.zip"'},
    )


@router.get("/{dataset_id}/export/json-schema")
async def export_json_schema(
    dataset_id: str,
    model: Model = Depends(model_dep),
    repository: str = Depends(valid_repository),
):
    tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    tmp.close()
    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, model.export_json_schema, tmp.name)
        with open(tmp.name, "r") as f:
            schema = json.load(f)
    finally:
        os.unlink(tmp.name)
    return JSONResponse(content=schema)


@router.post("/{dataset_id}/import", status_code=200)
async def import_into_model(
    dataset_id: str,
    file: UploadFile = File(...),
    model: Model = Depends(model_dep),
    registry: ModelRegistry = Depends(registry_dep),
    repository: str = Depends(valid_repository),
):
    import os, shutil, tempfile
    filename = file.filename or "upload"
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=os.path.splitext(filename)[1])
    try:
        with os.fdopen(tmp_fd, "wb") as out:
            shutil.copyfileobj(file.file, out)
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(None, validator.validate, tmp_path, filename)
    finally:
        os.unlink(tmp_path)

    lock = registry.lock(repository, dataset_id)
    async with lock:
        # merge imported entities into existing model
        for cls_name, entities in result.model.entities.items():
            if cls_name not in model.entities:
                model.entities[cls_name] = {}
            model.entities[cls_name].update(entities)

    return {
        "entity_counts": result.entity_counts,
        "validation_hard_errors": result.hard_errors,
        "validation_warnings": result.warnings,
    }

import asyncio
import logging
from typing import Any, Dict, List

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from src.gateway.config import settings
from src.gateway.dependencies import fuseki_dep, valid_repository
from src.gateway.models.search import (
    DatasetDeleteResponse,
    DatasetResolveResponse,
    ScenarioDeleteResponse,
    SearchResponse,
    SparqlRequest,
)
from src.gateway.services.fuseki_client import FusekiClient, FusekiError
from src.gateway.services.lakefs_client import (
    LakeFSError,
    commit_deletion,
    delete_object,
)
from src.gateway.services.nl_to_sparql import is_safe_sparql, translate
from src.gateway.services.rdf_builder import (
    GRAPH_CATALOG,
    GRAPH_SCENARIO_BASE,
    PREFIXES,
    _esc,
    build_scenario_bind_sparql,
    build_scenario_unbind_sparql,
)
from src.knowledge_graph.indexer import UnscopableQueryError, inject_repo_filter

logger = logging.getLogger(__name__)
router = APIRouter()


def _sparql_results_to_list(raw: dict) -> List[Dict[str, Any]]:
    bindings = raw.get("results", {}).get("bindings", [])
    rows = []
    for b in bindings:
        row = {}
        for var, cell in b.items():
            row[var] = cell.get("value")
        rows.append(row)
    return rows


@router.get("/search", response_model=SearchResponse)
async def natural_language_search(
    q: str = Query(..., description="Natural language search query"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum results to return"),
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    sparql, method = await translate(q, limit=limit)
    try:
        sparql = inject_repo_filter(sparql, repository)
    except UnscopableQueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        raw = await fuseki.execute_query(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki query failed: {exc}")

    rows = _sparql_results_to_list(raw)
    return SearchResponse(
        query=q,
        sparql_executed=sparql,
        translation_method=method,
        results=rows,
        result_count=len(rows),
    )


@router.post("/search/sparql", response_model=SearchResponse)
async def sparql_passthrough(
    req: SparqlRequest,
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    if not is_safe_sparql(req.query):
        raise HTTPException(
            status_code=400,
            detail="Query contains disallowed SPARQL operations (INSERT, DELETE, DROP, etc.)",
        )
    try:
        scoped_query = inject_repo_filter(req.query, repository)
    except UnscopableQueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        raw = await fuseki.execute_query(scoped_query)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki query failed: {exc}")

    rows = _sparql_results_to_list(raw)
    return SearchResponse(
        query=req.query,
        sparql_executed=scoped_query,
        translation_method="direct",
        results=rows,
        result_count=len(rows),
    )


@router.get("/datasets/{dataset_id}/resolve", response_model=DatasetResolveResponse)
async def resolve_dataset(
    dataset_id: str,
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    sparql = (
        PREFIXES
        + f"""
SELECT ?storedIn ?format ?branch ?validationStatus WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{dataset_id} energy:storedIn ?storedIn ;
                        dcat:format ?format ;
                        energy:lakefsBranch ?branch ;
                        energy:inRepository "{_esc(repository)}" ;
                        energy:validationStatus ?validationStatus .
  }}
}}
LIMIT 1
"""
    )
    try:
        raw = await fuseki.execute_query(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    rows = _sparql_results_to_list(raw)
    if not rows:
        raise HTTPException(
            status_code=404, detail=f"Dataset '{dataset_id}' not found in graph"
        )

    row = rows[0]

    # also fetch entity class counts
    count_sparql = (
        PREFIXES
        + f"""
SELECT ?cls WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{dataset_id} energy:containsEntityClass ?cls .
  }}
}}
"""
    )
    count_raw = await fuseki.execute_query(count_sparql)
    classes = [r.get("cls", "") for r in _sparql_results_to_list(count_raw)]

    return DatasetResolveResponse(
        dataset_id=dataset_id,
        lakefs_uri=row.get("storedIn", ""),
        format=row.get("format", ""),
        branch=row.get("branch", ""),
        validation_status=row.get("validationStatus", ""),
        entity_counts={cls: 0 for cls in classes},
    )


@router.get("/datasets/{dataset_id}/download")
async def download_dataset(
    dataset_id: str,
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    resolve_sparql = (
        PREFIXES
        + f"""
SELECT ?storedIn WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{dataset_id} energy:storedIn ?storedIn ;
                        energy:inRepository "{_esc(repository)}" .
  }}
}}
LIMIT 1
"""
    )
    try:
        raw = await fuseki.execute_query(resolve_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    rows = _sparql_results_to_list(raw)
    if not rows:
        raise HTTPException(
            status_code=404, detail=f"Dataset '{dataset_id}' not found in graph"
        )

    lakefs_uri = rows[0]["storedIn"]
    # lakefs://{repo}/{branch}/{tier}/{dataset_id}/{filename}
    repo, branch, path = _parse_lakefs_uri(lakefs_uri)

    lakefs_object_url = (
        f"{settings.lakefs_url}/api/v1/repositories/{repo}"
        f"/refs/{branch}/objects?path={path}"
    )
    auth = (settings.lakefs_access_key_id, settings.lakefs_secret_access_key)

    async with httpx.AsyncClient(timeout=120) as http:
        lakefs_resp = await http.get(lakefs_object_url, auth=auth)

    if lakefs_resp.status_code == 404:
        raise HTTPException(status_code=404, detail="File not found in LakeFS")
    if lakefs_resp.status_code != 200:
        raise HTTPException(
            status_code=502, detail=f"LakeFS returned {lakefs_resp.status_code}"
        )

    filename = path.rsplit("/", 1)[-1]
    return StreamingResponse(
        iter([lakefs_resp.content]),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _parse_lakefs_uri(uri: str) -> tuple[str, str, str]:
    """Return (repo, branch, path) from a lakefs://repo/branch/path URI."""
    parts = uri.replace("lakefs://", "").split("/", 2)
    if len(parts) < 3:
        raise ValueError(f"Cannot parse LakeFS URI: {uri}")
    return parts[0], parts[1], parts[2]


async def _delete_dataset_from_stores(
    dataset_id: str,
    repository: str,
    fuseki: FusekiClient,
) -> str:
    """Delete one dataset from LakeFS (staged + committed) and from Fuseki.
    Returns the LakeFS commit SHA."""
    resolve_sparql = (
        PREFIXES
        + f"""
SELECT ?storedIn ?branch WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{dataset_id} energy:storedIn ?storedIn ;
                        energy:lakefsBranch ?branch ;
                        energy:inRepository "{_esc(repository)}" .
  }}
}}
LIMIT 1
"""
    )
    try:
        raw = await fuseki.execute_query(resolve_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    rows = _sparql_results_to_list(raw)
    if not rows:
        raise HTTPException(
            status_code=404, detail=f"Dataset '{dataset_id}' not found in graph"
        )

    repo, branch, path = _parse_lakefs_uri(rows[0]["storedIn"])
    loop = asyncio.get_event_loop()

    # Storage removal is attempted first, but a failure here must NOT abort the
    # catalog purge. If the underlying object or repository is already gone (a
    # repository torn down out-of-band, a manual bucket wipe), refusing to
    # continue would strand the catalog row forever: every retry fails at this
    # same step, and the only remaining fix is hand-editing Fuseki. Deleting a
    # dataset must always be able to make the catalog consistent with reality.
    commit_sha = None
    storage_deleted = True
    try:
        await loop.run_in_executor(None, delete_object, repo, branch, path)
        commit_sha = await loop.run_in_executor(
            None, commit_deletion, repo, branch, dataset_id
        )
    except LakeFSError as exc:
        storage_deleted = False
        logger.warning(
            "LakeFS removal failed for %s (%s) — purging the catalog entry anyway "
            "so it cannot become unreachable: %s",
            dataset_id, path, exc,
        )

    delete_sparql = (
        PREFIXES
        + f"""
DELETE WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{dataset_id} ?p ?o .
  }}
}}
"""
    )
    try:
        await fuseki.execute_update(delete_sparql)
    except FusekiError as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Storage step {'completed' if storage_deleted else 'skipped'} "
                f"(commit {commit_sha}) but the Fuseki catalog purge failed: {exc}"
            ),
        )
    return commit_sha


@router.delete(
    "/datasets/{dataset_id}", response_model=DatasetDeleteResponse, status_code=200
)
async def delete_dataset(
    dataset_id: str,
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    commit_sha = await _delete_dataset_from_stores(dataset_id, repository, fuseki)
    return DatasetDeleteResponse(dataset_id=dataset_id, lakefs_commit_id=commit_sha)


@router.delete(
    "/scenarios/{scenario_id}", response_model=ScenarioDeleteResponse, status_code=200
)
async def delete_scenario(
    scenario_id: str,
    force: bool = Query(
        False, description="Proceed even if other scenarios reference this one"
    ),
    cascade: bool = Query(
        False, description="Also delete all datasets belonging to this scenario"
    ),
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    if scenario_id != scenario_id.strip() or " " in scenario_id:
        raise HTTPException(
            status_code=422,
            detail=(
                f"'scenario_id' must not contain spaces. It is used in URI and path construction "
                f"(got {scenario_id!r})"
            ),
        )

    # 1. Ownership gate — the caller's repository must have at least one dataset
    #    bound to this scenario before it may inspect dependants, drop the scenario
    #    graph, or unlink anyone's dataset from it. Without this, any caller who
    #    merely knows/guesses a scenario_id (a human-chosen string, not a random
    #    dataset_id) could act on a scenario it has no relationship to.
    datasets_sparql = (
        PREFIXES
        + f"""
SELECT ?dataset ?storedIn ?branch WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset energy:belongsToScenario energy:scenario_{scenario_id} ;
             energy:storedIn ?storedIn ;
             energy:lakefsBranch ?branch ;
             energy:inRepository "{_esc(repository)}" .
  }}
}}
"""
    )
    try:
        ds_raw = await fuseki.execute_query(datasets_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    associated = _sparql_results_to_list(ds_raw)
    if not associated:
        raise HTTPException(
            status_code=404,
            detail=f"Scenario '{scenario_id}' not found in repository '{repository}'",
        )

    # 2. Check for dependant scenarios (others that list this as baseline or reference),
    #    scoped to the caller's own repository so cross-tenant scenario names are never
    #    leaked in the 409 body below.
    dependants_sparql = (
        PREFIXES
        + f"""
SELECT ?dependant WHERE {{
  GRAPH ?g {{
    ?dependant (energy:baselineScenario | energy:referenceScenario) energy:scenario_{scenario_id} .
  }}
}}
"""
    )
    try:
        dependants_sparql = inject_repo_filter(dependants_sparql, repository)
    except UnscopableQueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        dep_raw = await fuseki.execute_query(dependants_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    dependants = _sparql_results_to_list(dep_raw)
    if dependants and not force:
        names = ", ".join(r.get("dependant", "") for r in dependants)
        raise HTTPException(
            status_code=409,
            detail=(
                f"Scenario '{scenario_id}' is referenced by {len(dependants)} other scenario(s): "
                f"{names}. Use ?force=true to delete anyway."
            ),
        )

    # 3. Drop the scenario named graph. Reached only after the ownership gate above —
    #    the caller's repository has at least one dataset bound to this scenario.
    graph_uri = f"{GRAPH_SCENARIO_BASE}{scenario_id}"
    drop_sparql = f"DROP GRAPH <{graph_uri}>"
    try:
        await fuseki.execute_update(drop_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki drop failed: {exc}")

    # 4. Unlink datasets from the scenario in the catalog graph — scoped to the
    #    caller's repository so this never severs another tenant's dataset link.
    unlink_sparql = (
        PREFIXES
        + f"""
DELETE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset energy:belongsToScenario energy:scenario_{scenario_id} .
  }}
}} WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset energy:belongsToScenario energy:scenario_{scenario_id} ;
             energy:inRepository "{_esc(repository)}" .
  }}
}}
"""
    )
    try:
        await fuseki.execute_update(unlink_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unlink failed: {exc}")

    datasets_deleted = 0

    # 5. Cascade: delete each dataset from LakeFS + Fuseki
    if cascade and associated:
        for row in associated:
            dataset_id_str = row.get("dataset", "").split("#")[-1]
            if not dataset_id_str.startswith("dataset_"):
                continue
            try:
                await _delete_dataset_from_stores(dataset_id_str, repository, fuseki)
                datasets_deleted += 1
            except HTTPException as exc:
                logger.warning(
                    "Could not delete dataset %s during cascade: %s",
                    dataset_id_str,
                    exc.detail,
                )

    return ScenarioDeleteResponse(
        scenario_id=scenario_id,
        datasets_unlinked=len(associated),
        datasets_deleted=datasets_deleted,
    )


# ---------------------------------------------------------------------------
# Retrospective scenario binding
# ---------------------------------------------------------------------------


class _ScenarioBindRequest(BaseModel):
    scenario_ids: List[str]


async def _verify_dataset_in_repository(
    fuseki: FusekiClient, dataset_id: str, repository: str
) -> None:
    """Raise 404 unless dataset_id is registered under repository.

    Prevents a caller in one project from mutating scenario links on a dataset
    it merely knows the ID of but does not own.
    """
    check_sparql = (
        PREFIXES
        + f"""
SELECT ?dataset WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{dataset_id} energy:inRepository "{_esc(repository)}" .
  }}
}}
LIMIT 1
"""
    )
    try:
        raw = await fuseki.execute_query(check_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")
    if not _sparql_results_to_list(raw):
        raise HTTPException(
            status_code=404,
            detail=f"Dataset '{dataset_id}' not found in repository '{repository}'",
        )


@router.post("/datasets/{dataset_id}/scenarios")
async def bind_scenarios(
    dataset_id: str,
    body: _ScenarioBindRequest,
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    """Append energy:belongsToScenario triples to an existing dataset catalog node.

    Safe to call multiple times — SPARQL INSERT DATA is idempotent.
    Enables retrospective many-to-many dataset↔scenario binding without
    re-uploading the file.
    """
    await _verify_dataset_in_repository(fuseki, dataset_id, repository)
    try:
        sparql = build_scenario_bind_sparql(dataset_id, body.scenario_ids)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    try:
        await fuseki.execute_update(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki update failed: {exc}")

    valid_count = len([s for s in body.scenario_ids if s and s.strip()])
    return {
        "dataset_id": dataset_id,
        "linked": True,
        "scenario_count": valid_count,
    }


@router.delete("/datasets/{dataset_id}/scenarios/{scenario_id}", status_code=200)
async def unlink_scenario(
    dataset_id: str,
    scenario_id: str,
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    """Remove exactly one energy:belongsToScenario triple from the catalog graph.

    Does not delete the physical file in LakeFS, modify the scenario named
    graph, or affect any other catalog predicates.  Safe to call even when the
    triple no longer exists (DELETE DATA on an absent triple is a no-op in
    SPARQL 1.1).
    """
    await _verify_dataset_in_repository(fuseki, dataset_id, repository)
    try:
        sparql = build_scenario_unbind_sparql(dataset_id, scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    try:
        await fuseki.execute_update(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki update failed: {exc}")
    return {"dataset_id": dataset_id, "scenario_id": scenario_id, "unlinked": True}

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from src.gateway.dependencies import fuseki_dep, valid_repository
from src.gateway.models.catalog import (
    BranchSummary,
    DatasetSummary,
    EntityClassSummary,
    ScenarioSummary,
)
from src.gateway.services.fuseki_client import FusekiClient, FusekiError
from src.gateway.services.lakefs_client import LakeFSError, list_repositories
from src.gateway.services.rdf_builder import GRAPH_CATALOG, PREFIXES
from src.knowledge_graph.indexer import UnscopableQueryError, inject_repo_filter

logger = logging.getLogger(__name__)
router = APIRouter()


def _bindings(raw: dict) -> list:
    return [
        {var: cell.get("value") for var, cell in b.items()}
        for b in raw.get("results", {}).get("bindings", [])
    ]


def _safe(value: str) -> str:
    """Minimal escaping for SPARQL string literals built from query params."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _scoped(sparql: str, repository: str) -> str:
    """Apply the shared repository-scoping injector, surfacing a 400 on failure."""
    try:
        return inject_repo_filter(sparql, repository)
    except UnscopableQueryError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/branches", response_model=List[BranchSummary])
async def list_branches(
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    """List all branches with dataset counts and latest upload timestamp, scoped to repository."""
    sparql = _scoped(
        PREFIXES
        + f"""
SELECT ?branch (COUNT(DISTINCT ?dataset) AS ?dataset_count) (MAX(?issued) AS ?last_uploaded)
WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             energy:lakefsBranch ?branch ;
             dcat:issued ?issued .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
  }}
}} GROUP BY ?branch ORDER BY ?branch
""",
        repository,
    )
    try:
        raw = await fuseki.execute_query(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    return [
        BranchSummary(
            branch=row["branch"],
            dataset_count=int(row.get("dataset_count", 0)),
            last_uploaded=row.get("last_uploaded"),
        )
        for row in _bindings(raw)
        if "branch" in row
    ]


@router.get("/scenarios", response_model=List[ScenarioSummary])
async def list_scenarios(
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    """List all scenarios with metadata and dataset counts, scoped to repository."""
    sparql = _scoped(
        PREFIXES
        + f"""
SELECT ?scenario_iri
       (MIN(?name_v) AS ?name)
       (MIN(?year_v) AS ?target_year)
       (MIN(?region_v) AS ?region)
       (MIN(?res_v) AS ?temporal_resolution)
       (COUNT(DISTINCT ?dataset) AS ?dataset_count)
WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             energy:belongsToScenario ?scenario_iri .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
  }}
  OPTIONAL {{
    GRAPH ?sg {{
      OPTIONAL {{ ?scenario_iri energy:scenarioName ?name_v . }}
      OPTIONAL {{ ?scenario_iri energy:targetYear ?year_v . }}
      OPTIONAL {{ ?scenario_iri energy:geographicRegion ?region_v . }}
      OPTIONAL {{ ?scenario_iri energy:temporalResolution ?res_v . }}
    }}
  }}
}} GROUP BY ?scenario_iri ORDER BY (MIN(?name_v))
""",
        repository,
    )
    try:
        raw = await fuseki.execute_query(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    results = []
    for row in _bindings(raw):
        iri = row.get("scenario_iri", "")
        scenario_id = iri.split("#")[-1] if "#" in iri else iri.split("/")[-1]
        year_raw = row.get("target_year")
        try:
            year = int(year_raw) if year_raw else None
        except (ValueError, TypeError):
            year = None
        results.append(
            ScenarioSummary(
                scenario_id=scenario_id,
                name=row.get("name"),
                target_year=year,
                region=row.get("region"),
                temporal_resolution=row.get("temporal_resolution"),
                dataset_count=int(row.get("dataset_count", 0)),
            )
        )
    return results


async def _list_datasets_for_repo(
    fuseki: FusekiClient,
    repository: str,
    branch: Optional[str],
    format: Optional[str],
    entity_class: Optional[str],
    scenario: Optional[str],
    limit: int,
) -> List[DatasetSummary]:
    """Run the faceted dataset lookup scoped to a single repository.

    Shared by the single-repository `/datasets` endpoint and the
    `/datasets/all` aggregate — every call still goes through `_scoped()`
    (`inject_repo_filter`), so the aggregate never runs an unscoped query.
    """
    if branch is not None and (" " in branch or branch != branch.strip()):
        raise HTTPException(
            status_code=422,
            detail=(
                f"'branch' must not contain spaces, LakeFS rejects branch names with spaces "
                f"(e.g. 'scenario_CH_2040', not {branch!r})"
            ),
        )
    branch_filter = f'    FILTER(?branch = "{_safe(branch)}")\n' if branch else ""
    format_filter = f'    FILTER(?format = "{_safe(format)}")\n' if format else ""

    cls_subfilter = (
        f"""  FILTER EXISTS {{
    GRAPH <{GRAPH_CATALOG}> {{
      ?dataset energy:containsEntityClass "{_safe(entity_class)}" .
    }}
  }}
"""
        if entity_class
        else ""
    )

    scen_subfilter = (
        f"""  FILTER EXISTS {{
    GRAPH <{GRAPH_CATALOG}> {{
      ?dataset energy:belongsToScenario ?sc_iri .
      FILTER(CONTAINS(STR(?sc_iri), "{_safe(scenario)}"))
    }}
  }}
"""
        if scenario
        else ""
    )

    sparql = _scoped(
        PREFIXES
        + f"""
SELECT ?dataset ?dataset_id ?title ?format ?branch ?owner ?issued ?validation_status ?file_size
       ?carrier ?unit ?temporal_resolution ?license
WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset a dcat:Dataset ;
             dcterms:identifier ?dataset_id ;
             dcat:title ?title ;
             dcat:format ?format ;
             energy:lakefsBranch ?branch ;
             prov:wasAttributedTo ?owner ;
             dcat:issued ?issued ;
             energy:validationStatus ?validation_status .
    OPTIONAL {{ ?dataset energy:fileSize ?file_size . }}
    OPTIONAL {{ ?dataset energy:energyCarrier ?carrier . }}
    OPTIONAL {{ ?dataset qudt:hasUnit ?unit . }}
    OPTIONAL {{ ?dataset dcat:temporalResolution ?temporal_resolution . }}
    OPTIONAL {{ ?dataset dcterms:license ?license . }}
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
{branch_filter}{format_filter}  }}
{cls_subfilter}{scen_subfilter}}} ORDER BY DESC(?issued)
LIMIT {limit}
""",
        repository,
    )
    try:
        raw = await fuseki.execute_query(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    rows = _bindings(raw)
    if not rows:
        return []

    dataset_ids = [r["dataset_id"] for r in rows if "dataset_id" in r]

    # Fetch entity classes AND dcat:keyword tags for all result datasets in a
    # single query. A UNION keeps this to one round-trip rather than reopening
    # the N+1 the class lookup was written to avoid; each row binds either ?cls
    # or ?kw, never both.
    values_block = " ".join(f'"{_safe(d)}"' for d in dataset_ids)
    cls_sparql = _scoped(
        PREFIXES
        + f"""
SELECT ?dataset_id ?cls ?kw
WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset dcterms:identifier ?dataset_id .
    VALUES ?dataset_id {{ {values_block} }}
    {{ ?dataset energy:containsEntityClass ?cls . }}
    UNION
    {{ ?dataset dcat:keyword ?kw . }}
  }}
}}
""",
        repository,
    )
    try:
        cls_raw = await fuseki.execute_query(cls_sparql)
    except FusekiError:
        cls_raw = {}

    classes_by_id: dict = {}
    keywords_by_id: dict = {}
    for r in _bindings(cls_raw):
        did = r.get("dataset_id", "")
        if not did:
            continue
        cls = r.get("cls", "")
        if cls and cls not in classes_by_id.setdefault(did, []):
            classes_by_id[did].append(cls)
        kw = r.get("kw", "")
        if kw and kw not in keywords_by_id.setdefault(did, []):
            keywords_by_id[did].append(kw)

    results = []
    for row in rows:
        did = row.get("dataset_id", "")
        raw_size = row.get("file_size")
        try:
            size_kb = int(raw_size) // 1024 if raw_size else None
        except (ValueError, TypeError):
            size_kb = None
        owner_iri = row.get("owner", "")
        owner = (
            owner_iri.split("agent_")[-1]
            if "agent_" in owner_iri
            else owner_iri.split("#")[-1]
        )
        results.append(
            DatasetSummary(
                dataset_id=did,
                title=row.get("title", ""),
                format=row.get("format", ""),
                branch=row.get("branch", ""),
                owner=owner,
                uploaded=row.get("issued", "")[:19],
                validation_status=row.get("validation_status", ""),
                entity_classes=classes_by_id.get(did, []),
                keywords=keywords_by_id.get(did, []),
                carrier=row.get("carrier"),
                unit=row.get("unit"),
                temporal_resolution=row.get("temporal_resolution"),
                license=row.get("license"),
                file_size_kb=size_kb,
                repository=repository,
            )
        )
    return results


@router.get("/datasets", response_model=List[DatasetSummary])
async def list_datasets(
    branch: Optional[str] = Query(None, description="Filter by branch name"),
    format: Optional[str] = Query(
        None, description="Filter by file format (yaml, csv, hdf5, json, datapackage)"
    ),
    entity_class: Optional[str] = Query(
        None, description="Filter to datasets containing this CESDM entity class"
    ),
    scenario: Optional[str] = Query(
        None, description="Filter by scenario ID (partial match)"
    ),
    limit: int = Query(100, ge=1, le=1000, description="Maximum results to return"),
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    """Faceted dataset listing, scoped to repository. All filter parameters are optional and combinable."""
    return await _list_datasets_for_repo(
        fuseki, repository, branch, format, entity_class, scenario, limit
    )


@router.get("/datasets/all", response_model=List[DatasetSummary])
async def list_datasets_all_repositories(
    branch: Optional[str] = Query(None, description="Filter by branch name"),
    format: Optional[str] = Query(
        None, description="Filter by file format (yaml, csv, hdf5, json, datapackage)"
    ),
    entity_class: Optional[str] = Query(
        None, description="Filter to datasets containing this CESDM entity class"
    ),
    scenario: Optional[str] = Query(
        None, description="Filter by scenario ID (partial match)"
    ),
    limit: int = Query(100, ge=1, le=1000, description="Maximum results to return"),
    fuseki: FusekiClient = Depends(fuseki_dep),
):
    """Faceted dataset listing across every provisioned repository.

    Discovers all repositories via `list_repositories()`, then runs the exact
    same repository-scoped SPARQL lookup as `/datasets` once per repository
    (still through `inject_repo_filter`) and merges the results — this never
    executes a single unscoped, cross-tenant query. Each returned dataset is
    stamped with its source `repository` so callers can tell them apart.
    Not scoped by X-CESDH-Repository — that header is irrelevant here.
    """
    try:
        repos = list_repositories()
    except LakeFSError as exc:
        raise HTTPException(status_code=503, detail=f"LakeFS unavailable: {exc}")

    all_results: List[DatasetSummary] = []
    for repo in repos:
        all_results.extend(
            await _list_datasets_for_repo(
                fuseki, repo, branch, format, entity_class, scenario, limit
            )
        )
    all_results.sort(key=lambda d: d.uploaded, reverse=True)
    return all_results[:limit]


@router.get("/entity-classes", response_model=List[EntityClassSummary])
async def list_entity_classes(
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    """List all CESDM entity classes present in the catalog with dataset counts, scoped to repository."""
    sparql = _scoped(
        PREFIXES
        + f"""
SELECT ?class_name (COUNT(DISTINCT ?dataset) AS ?dataset_count)
WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset energy:containsEntityClass ?class_name .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
  }}
}} GROUP BY ?class_name ORDER BY DESC(?dataset_count)
""",
        repository,
    )
    try:
        raw = await fuseki.execute_query(sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    return [
        EntityClassSummary(
            class_name=row["class_name"],
            dataset_count=int(row.get("dataset_count", 0)),
        )
        for row in _bindings(raw)
        if "class_name" in row
    ]

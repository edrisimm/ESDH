"""Repository / branch / tag lifecycle endpoints.

Kept separate from `routers/repositories.py`: that module owns the deliberately
*unscoped* `GET /repositories` discovery listing, whereas everything here is
scoped to one project via the mandatory `X-CESDH-Repository` header, exactly
like every other dataset-touching route on the platform.

Semantics (see the ADR notes in each handler):
  * repository and branch creation are STRICT — 409 when the target already
    exists — so a typo'd project name surfaces immediately instead of quietly
    provisioning a second repository. Autoprovisioning on first upload
    (`ensure_repository`) is untouched and remains the default path.
  * tags are IMMUTABLE — 409 on an existing name, never a silent repoint.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException

from src.gateway.dependencies import valid_repository
from src.gateway.models.versioning import (
    BranchCreateRequest,
    BranchCreateResponse,
    RepositoryCreateResponse,
    RepositoryDeleteResponse,
    TagCreateRequest,
    TagResponse,
)
from fastapi import Query

from src.gateway.dependencies import fuseki_dep
from src.gateway.services.fuseki_client import FusekiClient, FusekiError
from src.gateway.services.rdf_builder import GRAPH_CATALOG, GRAPH_SCENARIO_BASE, PREFIXES
from src.gateway.services.lakefs_client import (
    LakeFSConflictError,
    LakeFSError,
    LakeFSValidationError,
    create_branch,
    create_repository,
    create_tag,
    delete_minio_bucket,
    delete_repository,
    list_tags,
)

logger = logging.getLogger(__name__)
router = APIRouter()

# Subject of the scenario metadata layer the shredder writes into the catalog
# graph (src/ingestion/cesdm_yaml_to_ttl.py's FDB namespace). Distinct from the
# energy:scenario_{id} node rdf_builder writes inside the scenario graph itself.
SCENARIO_NODE_BASE = "http://www.fen-ethz.ch/graph/ScenarioManagement#"


@router.post("/repository", response_model=RepositoryCreateResponse, status_code=201)
async def post_repository(repository: str = Depends(valid_repository)):
    """Explicitly create the repository named by X-CESDH-Repository.

    The header is already validated as a bucket-safe name (lowercase
    alphanumeric + hyphens) by `valid_repository`, so a malformed name fails
    with 422 before reaching LakeFS.
    """
    try:
        create_repository(repository)
    except LakeFSConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except LakeFSValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LakeFSError as exc:
        logger.exception("Repository creation failed for '%s'", repository)
        raise HTTPException(status_code=503, detail=f"LakeFS unavailable: {exc}")
    return RepositoryCreateResponse(repository=repository, created=True)


@router.post("/branches", response_model=BranchCreateResponse, status_code=201)
async def post_branch(
    body: BranchCreateRequest,
    repository: str = Depends(valid_repository),
):
    """Create a branch off `source` (default 'main'); 409 if it already exists."""
    try:
        head = create_branch(repository, body.branch, body.source)
    except LakeFSConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except LakeFSValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LakeFSError as exc:
        logger.exception("Branch creation failed for %s/%s", repository, body.branch)
        raise HTTPException(status_code=503, detail=f"LakeFS unavailable: {exc}")
    return BranchCreateResponse(
        repository=repository, branch=body.branch, source=body.source, head=head
    )


@router.post("/tags", response_model=TagResponse, status_code=201)
async def post_tag(
    body: TagCreateRequest,
    repository: str = Depends(valid_repository),
):
    """Create an immutable tag pointing at a branch head or commit id.

    This is the citable reference for a finished run: pin it in a paper and it
    will always resolve to the same bytes.
    """
    try:
        commit_id = create_tag(repository, body.tag, body.ref)
    except LakeFSConflictError as exc:
        # Immutability is the point — never silently repoint a published tag.
        raise HTTPException(status_code=409, detail=str(exc))
    except LakeFSValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except LakeFSError as exc:
        logger.exception("Tag creation failed for %s/%s", repository, body.tag)
        raise HTTPException(status_code=503, detail=f"LakeFS unavailable: {exc}")
    return TagResponse(repository=repository, tag=body.tag, commit_id=commit_id)


@router.get("/tags", response_model=list[TagResponse])
async def get_tags(repository: str = Depends(valid_repository)):
    """List every tag in this repository."""
    try:
        return [
            TagResponse(repository=repository, tag=t["tag"], commit_id=t["commit_id"])
            for t in list_tags(repository)
        ]
    except LakeFSError as exc:
        logger.exception("Tag listing failed for '%s'", repository)
        raise HTTPException(status_code=503, detail=f"LakeFS unavailable: {exc}")


def _esc_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


@router.delete("/repository", response_model=RepositoryDeleteResponse)
async def delete_repository_endpoint(
    confirm: str = Query(
        ...,
        description="Must equal the repository name — guards against accidental deletion",
    ),
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    """Tear down a project across all three stores.

    This exists because deleting a LakeFS repository out-of-band silently
    desynchronises the platform, and there was previously no supported way to do
    it at all. The failure mode is nasty and non-obvious:

      * Fuseki keeps the catalog rows. `DELETE /datasets/{id}` can no longer
        remove them, because it tries to delete a LakeFS object that no longer
        exists and fails first.
      * MinIO keeps the bucket. LakeFS then refuses to recreate the repository
        ("storage namespace already in use"), so the project name is burned.

    Teardown order is deliberate: catalog first (so nothing points at storage
    that is about to vanish), then LakeFS, then the bucket. Each step is
    reported independently — a partial teardown is visible rather than silent.

    Requires ?confirm=<repository-name>; a mismatch is a 400 and does nothing.
    """
    if confirm != repository:
        raise HTTPException(
            status_code=400,
            detail=(
                f"confirm={confirm!r} does not match repository {repository!r}. "
                "Pass ?confirm=<repository-name> to authorise deletion."
            ),
        )

    report = {"repository": repository, "datasets_removed": 0,
              "graphs_dropped": 0, "objects_removed": 0,
              "lakefs_deleted": False, "bucket_deleted": False,
              "scenario_graphs_dropped": 0, "scenario_graphs_retained": 0,
              "warnings": []}

    # 1. Which datasets belong to this project, and which isolated graphs do they own?
    try:
        raw = await fuseki.execute_query(
            PREFIXES
            + f"""
SELECT ?dataset_id WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset dcterms:identifier ?dataset_id ;
             energy:inRepository "{_esc_literal(repository)}" .
  }}
}}
"""
        )
        dataset_ids = [
            b["dataset_id"]["value"]
            for b in raw.get("results", {}).get("bindings", [])
            if "dataset_id" in b
        ]
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    # 2. Drop each dataset's isolated system graph, then its catalog triples.
    for dataset_id in dataset_ids:
        graph_uri = f"http://energy.ethz.ch/graph/dataset/{dataset_id}"
        try:
            await fuseki.execute_update(f"DROP SILENT GRAPH <{graph_uri}>")
            report["graphs_dropped"] += 1
        except FusekiError as exc:
            report["warnings"].append(f"graph {dataset_id}: {exc}")

    if dataset_ids:
        try:
            # Remove triples where the dataset is the subject and where it is the
            # object (owl:sameAs aliases, prov:wasDerivedFrom edges from elsewhere).
            values = " ".join(f"energy:{d}" for d in dataset_ids)
            await fuseki.execute_update(
                PREFIXES
                + f"""
DELETE {{ GRAPH <{GRAPH_CATALOG}> {{ ?s ?p ?o }} }}
WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?s ?p ?o .
    VALUES ?target {{ {values} }}
    FILTER(?s = ?target || ?o = ?target)
  }}
}}
"""
            )
            report["datasets_removed"] = len(dataset_ids)
        except FusekiError as exc:
            report["warnings"].append(f"catalog purge: {exc}")

    # 2b. Scenario graphs and the scenario metadata layer.
    #
    # Datasets are not the only nodes a project owns. Each Tier 3 scenario also
    # gets its own named graph plus a metadata layer in the catalog keyed on the
    # scenario node - and neither is reachable from the dataset node, so step 2
    # above never touched them. Left behind, they are unreferenced forever.
    #
    # The care here is that a scenario graph URI is graph/scenario/{scenario_id}
    # with NO repository segment, so two projects using the same scenario_id
    # write into the SAME graph, which then carries one energy:inRepository stamp
    # per owner. Dropping such a graph on teardown would silently delete another
    # project's metadata. A graph is therefore dropped only when this repository
    # is its sole owner; otherwise only this project's stamp is removed and the
    # retention is reported rather than passed over in silence.
    try:
        raw = await fuseki.execute_query(
            PREFIXES
            + f"""
SELECT ?g (COUNT(DISTINCT ?owner) AS ?owners) WHERE {{
  GRAPH ?g {{
    ?g energy:inRepository "{_esc_literal(repository)}" .
    ?g energy:inRepository ?owner .
  }}
  FILTER(STRSTARTS(STR(?g), "{GRAPH_SCENARIO_BASE}"))
}}
GROUP BY ?g
"""
        )
        scenario_graphs = [
            (b["g"]["value"], int(b["owners"]["value"]))
            for b in raw.get("results", {}).get("bindings", [])
            if "g" in b and "owners" in b
        ]
    except FusekiError as exc:
        scenario_graphs = []
        report["warnings"].append(f"scenario discovery: {exc}")

    for graph_uri, owners in scenario_graphs:
        scenario_id = graph_uri[len(GRAPH_SCENARIO_BASE):]
        if owners > 1:
            # Shared. Give up ownership without touching anyone else's triples.
            try:
                await fuseki.execute_update(
                    PREFIXES
                    + f"""
DELETE DATA {{ GRAPH <{graph_uri}> {{
  <{graph_uri}> energy:inRepository "{_esc_literal(repository)}" .
}} }}
"""
                )
                report["scenario_graphs_retained"] += 1
                report["warnings"].append(
                    f"scenario '{scenario_id}': graph retained - still owned by "
                    f"{owners - 1} other repository/ies; only this project's claim was removed"
                )
            except FusekiError as exc:
                report["warnings"].append(f"scenario unstamp {scenario_id}: {exc}")
            continue

        # Sole owner: the graph and its catalog metadata layer both go.
        try:
            await fuseki.execute_update(f"DROP SILENT GRAPH <{graph_uri}>")
            report["scenario_graphs_dropped"] += 1
        except FusekiError as exc:
            report["warnings"].append(f"scenario graph {scenario_id}: {exc}")

        # The metadata layer sits in the catalog under the ScenarioManagement
        # node (scm:/cesdm: triples emitted by the shredder). It carries no
        # repository stamp of its own, which is exactly why it may only be
        # purged once sole ownership has been established above.
        try:
            await fuseki.execute_update(
                PREFIXES
                + f"""
DELETE {{ GRAPH <{GRAPH_CATALOG}> {{ ?s ?p ?o }} }}
WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?s ?p ?o .
    FILTER(?s = <{SCENARIO_NODE_BASE}{scenario_id}>)
  }}
}}
"""
            )
        except FusekiError as exc:
            report["warnings"].append(f"scenario metadata {scenario_id}: {exc}")

    # 3. LakeFS repository, then 4. its dedicated bucket.
    try:
        delete_repository(repository)
        report["lakefs_deleted"] = True
    except LakeFSError as exc:
        report["warnings"].append(f"lakefs: {exc}")

    try:
        report["objects_removed"] = delete_minio_bucket(repository)
        report["bucket_deleted"] = True
    except LakeFSError as exc:
        report["warnings"].append(f"minio: {exc}")

    logger.info("Repository teardown for '%s': %s", repository, report)
    return RepositoryDeleteResponse(**report)

import asyncio
import functools
import json
import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from src.gateway.dependencies import fuseki_dep, registry_dep, valid_repository
from src.gateway.models.ingress import UploadResponse
from src.gateway.services.cesdm_store import ModelRegistry
from src.gateway.services.fuseki_client import FusekiClient, FusekiError
from src.gateway.services.rdf_builder import (
    GRAPH_CATALOG,
    NS_ENERGY,
    PREFIXES,
    MetadataValidationError,
    build_dataset_sparql,
    build_lineage_sparql,
)
from src.gateway.services.lakefs_client import (
    LakeFSError,
    LakeFSValidationError,
    validate_ref_name,
    delete_branch,
    merge_branch,
    rollback_upload,
)
from src.gateway.services.scenario_inflation import (
    SubScenarioInflationError,
    catalog_reference_loader,
    chained_reference_loader,
    file_reference_loader,
    materialize_dataset_graph,
)
from src.ingestion import uploader, validator
from src.ingestion.cesdm_yaml_to_ttl import build_model_stub_sparql, detect_envelope, load_json, load_yaml

logger = logging.getLogger(__name__)
router = APIRouter()


def _sparql_str(s: str) -> str:
    """Escape a string for use inside a SPARQL double-quoted literal."""
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _sparql_rows(raw: dict) -> List[dict]:
    return [
        {var: cell.get("value") for var, cell in b.items()}
        for b in raw.get("results", {}).get("bindings", [])
    ]


async def _find_branch_scenario(fuseki, branch: str, repository: str) -> Optional[str]:
    """Return the scenario_id of the most-recent active Tier 3 scenario on *branch*, or None.

    Scoped to *repository* — branch names are only unique within a project, so an
    unscoped lookup would leak companion-binding across tenants that happen to share
    a branch name (e.g. "main").

    Used for companion-file binding: when a Tier 1 or Tier 2 dataset is uploaded to a branch
    that already holds a scenario blueprint, the caller can write energy:belongsToScenario for
    the companion without the uploader having to supply the scenario ID explicitly.
    """
    sparql = (
        PREFIXES
        + f"""
SELECT ?scenario_iri WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset energy:lakefsBranch "{_sparql_str(branch)}" ;
             energy:belongsToScenario ?scenario_iri ;
             energy:inRepository "{_sparql_str(repository)}" ;
             dcat:issued ?issued .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
  }}
}} ORDER BY DESC(?issued) LIMIT 1
"""
    )
    try:
        raw = await fuseki.execute_query(sparql)
    except Exception:  # noqa: BLE001
        return None
    rows = _sparql_rows(raw)
    if not rows:
        return None
    iri = rows[0].get("scenario_iri", "")
    prefix = f"{NS_ENERGY}scenario_"
    return iri[len(prefix):] if iri.startswith(prefix) else None


@router.post("/ingress/upload", response_model=UploadResponse, status_code=201)
async def upload_dataset(
    owner: str = Form(...),
    version: str = Form("1.0"),
    branch: str = Form("main"),
    description: str = Form(""),
    scenario_metadata: Optional[str] = Form(None),
    force: bool = Form(False),
    allow_direct_main: bool = Form(False),
    derived_from: Optional[str] = Form(None),
    run_id: Optional[str] = Form(None),
    force_tier: Optional[str] = Form(None),
    scenario_ids: Optional[str] = Form(None),
    commit_message: Optional[str] = Form(None),
    dcat_metadata: Optional[str] = Form(None),
    file: UploadFile = File(...),
    registry: ModelRegistry = Depends(registry_dep),
    fuseki: FusekiClient = Depends(fuseki_dep),
    repository: str = Depends(valid_repository),
):
    if owner != owner.strip() or " " in owner:
        raise HTTPException(
            status_code=422,
            detail=(
                f"'owner' must not contain spaces — use hyphens or underscores "
                f"(e.g. 'FEN-team', not {owner!r})"
            ),
        )
    # Full LakeFS ref rule, not just "no spaces": slashes and leading dashes are
    # rejected too, so validate up front rather than letting LakeFS 4xx later.
    try:
        validate_ref_name(branch, "branch")
    except LakeFSValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if run_id is not None and (" " in run_id or run_id != run_id.strip()):
        raise HTTPException(
            status_code=422,
            detail=(
                f"'run_id' must not contain spaces — it is used to construct a provenance IRI "
                f"(e.g. 'run_20240101', not {run_id!r})"
            ),
        )

    dataset_id = f"dataset_{uuid4().hex[:12]}"
    ingested_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    filename = file.filename or "upload"

    # Parse explicit scenario_ids (JSON list or bare string).
    # When supplied, these bypass branch-inference so a dataset can be pinned
    # to one or many scenarios regardless of upload order.
    # Domain metadata (carrier, unit, resolution, licence, …) as a JSON object.
    # Malformed JSON is a caller error, not something to silently drop: the
    # dataset would land without the metadata the caller believes it has.
    dcat_meta: Optional[dict] = None
    if dcat_metadata:
        try:
            parsed_dcat = json.loads(dcat_metadata)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=422, detail=f"'dcat_metadata' is not valid JSON: {exc}"
            )
        if not isinstance(parsed_dcat, dict):
            raise HTTPException(
                status_code=422, detail="'dcat_metadata' must be a JSON object"
            )
        dcat_meta = parsed_dcat

    explicit_scenario_ids: Optional[List[str]] = None
    if scenario_ids:
        try:
            parsed = json.loads(scenario_ids)
            if isinstance(parsed, list):
                explicit_scenario_ids = [str(s) for s in parsed if s]
            elif parsed:
                explicit_scenario_ids = [str(parsed)]
        except json.JSONDecodeError:
            if scenario_ids.strip():
                explicit_scenario_ids = [scenario_ids.strip()]

    # Branch isolation: direct pushes to main are rejected unless allow_direct_main=true.
    # The gateway spins up an ephemeral feature branch, writes data there, and merges back.
    target_branch = branch
    if branch == "main" and not allow_direct_main:
        working_branch = f"ingest-{dataset_id}"
    else:
        working_branch = branch

    # 1. Conflict check — (repository, branch, filename) is the uniqueness key for
    #    active datasets. Superseded datasets are excluded so they never block a
    #    fresh upload. The LakeFS path embeds dataset_id, so there is no
    #    object-level collision at the storage layer — only the Fuseki catalog
    #    would accumulate ambiguous entries without this guard.
    #
    #    The filename is matched via a UNION over two predicates because
    #    dcat:title now carries an enriched, human-facing summary rather than the
    #    bare filename (rdf_builder._build_contextual_title):
    #      * energy:fileName — the exact filename, written by every upload since
    #        the enrichment landed. This is the canonical match.
    #      * dcat:title      — the legacy shape, where the title *was* the
    #        filename. Kept so catalog rows written before the change are still
    #        detected as conflicts; without it, re-uploading a pre-existing file
    #        would silently leave two active entries for the same key.
    #    The key itself is unchanged — only where the filename is read from.
    #    SELECT DISTINCT because a dataset with no entity classes and no scenario
    #    metadata gets an enriched title identical to its filename, so it matches
    #    both UNION branches and would otherwise be reported (and superseded)
    #    twice.
    conflict_sparql = (
        PREFIXES
        + f"""
SELECT DISTINCT ?dataset ?storedIn WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset energy:lakefsBranch "{_sparql_str(branch)}" ;
             energy:inRepository "{_sparql_str(repository)}" ;
             energy:storedIn ?storedIn .
    {{ ?dataset energy:fileName "{_sparql_str(filename)}" }}
    UNION
    {{ ?dataset dcat:title "{_sparql_str(filename)}" }}
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?successor . }}
  }}
}}
"""
    )
    try:
        conflict_raw = await fuseki.execute_query(conflict_sparql)
    except FusekiError as exc:
        raise HTTPException(status_code=503, detail=f"Fuseki unavailable: {exc}")

    conflicts = _sparql_rows(conflict_raw)
    existing_ids = [row["dataset"].split("#")[-1] for row in conflicts]

    if conflicts and not force:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    f"A dataset with filename '{filename}' already exists on branch '{branch}'. "
                    "Bump the version string, use a different branch, or set force=true to supersede."
                ),
                "existing_dataset_ids": existing_ids,
            },
        )

    # 2. Stream to temp file (avoid loading GB-scale HDF5 into memory)
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=os.path.splitext(filename)[1])
    try:
        with os.fdopen(tmp_fd, "wb") as out:
            shutil.copyfileobj(file.file, out)
    except Exception:
        os.unlink(tmp_path)
        raise HTTPException(status_code=500, detail="Failed to buffer uploaded file")

    try:
        # 3. Validate
        # force_tier maps caller string ('generic'|'cesdm'|'scenario') → int (1|2|3).
        _FORCE_TIER_MAP = {"generic": 1, "cesdm": 2, "scenario": 3}
        force_tier_int: Optional[int] = (
            _FORCE_TIER_MAP.get(force_tier.lower()) if force_tier else None
        )
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            functools.partial(validator.validate, tmp_path, filename, force_tier=force_tier_int),
        )

        if result.hard_errors:
            return UploadResponse(
                status="validation_failed",
                dataset_id=dataset_id,
                lakefs_uri="",
                lakefs_commit_id="",
                format_detected=result.format_detected,
                validation_status="failed",
                validation_hard_errors=result.hard_errors,
                validation_warnings=result.warnings,
                entity_counts=result.entity_counts,
                entity_total=sum(result.entity_counts.values()),
                file_size_bytes=result.file_size_bytes,
                checksum=result.checksum,
                superseded_dataset_ids=[],
                lineage_activity_id=None,
            )

        validation_status = "warnings" if result.warnings else "passed"

        # 4. Parse optional scenario metadata
        scenario_meta: Optional[dict] = None
        if scenario_metadata:
            try:
                scenario_meta = json.loads(scenario_metadata)
            except json.JSONDecodeError:
                logger.warning("scenario_metadata is not valid JSON — ignoring")

        # 4b. Auto-extract scenario_metadata from Tier 3 YAML blueprints when the
        #     caller did not supply it explicitly. This ensures energy:belongsToScenario
        #     is always written to the catalog graph for scenario files, making them
        #     discoverable via GET /catalog/scenarios without requiring the caller to
        #     re-supply metadata that is already present inside the file.
        if scenario_meta is None and result.ingestion_tier == 3 and result.format_detected == "yaml":
            try:
                _raw_yaml = load_yaml(Path(tmp_path))
                _extracted_meta, _ = detect_envelope(_raw_yaml)
                if isinstance(_extracted_meta, dict) and _extracted_meta.get("scenario_id"):
                    scenario_meta = _extracted_meta
                    logger.info(
                        "Auto-extracted scenario_metadata from Tier 3 YAML: scenario_id=%s",
                        _extracted_meta.get("scenario_id"),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Could not auto-extract scenario_metadata from YAML: %s", exc)

        # 3b. Branch-scenario lookup — find any active Tier 3 scenario already on this branch
        #     so that Tier 1/2 companion files can be linked to it in step 7a.
        #     Skipped when scenario_meta is known OR when explicit_scenario_ids were supplied
        #     (caller has taken explicit control of scenario binding).
        branch_scenario_id: Optional[str] = None
        if scenario_meta is None and explicit_scenario_ids is None:
            branch_scenario_id = await _find_branch_scenario(fuseki, branch, repository)
            if branch_scenario_id:
                logger.debug(
                    "Branch %s has active scenario %s — will link companion dataset %s",
                    branch, branch_scenario_id, dataset_id,
                )

        # 5. Ensure the project's dedicated LakeFS repo (+ MinIO bucket) and working branch exist
        try:
            await loop.run_in_executor(None, uploader.setup, repository, working_branch)
        except LakeFSValidationError as exc:
            # The caller's branch name is malformed — a 400, not an outage.
            # Reporting this as 503 sends people to check container health for
            # what is really a one-character input error.
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"LakeFS unavailable: {exc}")

        # 6. Upload new file to LakeFS (raw tier on working branch)
        try:
            lakefs_uri, commit_sha = await loop.run_in_executor(
                None,
                uploader.upload,
                repository,
                tmp_path,
                working_branch,
                dataset_id,
                filename,
                owner,
                result.format_detected,
                ingested_at,
                commit_message or "",
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"LakeFS upload failed: {exc}")

        # 6b. Merge feature branch to target after successful upload.
        #     Always attempt cleanup on merge failure — don't leave ephemeral branches behind.
        if working_branch != target_branch:
            try:
                merge_ref = await loop.run_in_executor(
                    None,
                    merge_branch,
                    repository,
                    working_branch,
                    target_branch,
                    f"merge: ingest {dataset_id} ({filename})",
                )
                commit_sha = merge_ref
                lakefs_uri = lakefs_uri.replace(working_branch, target_branch, 1)
            except LakeFSError as exc:
                try:
                    await loop.run_in_executor(None, delete_branch, repository, working_branch)
                except Exception:  # noqa: BLE001
                    logger.warning("Could not clean up branch %s after merge failure", working_branch)
                raise HTTPException(
                    status_code=502,
                    detail=f"Merge {working_branch} → {target_branch} failed: {exc}",
                )

        # 7. Write new catalog triples to Fuseki
        # A metadata key the catalog cannot express is a caller error (422),
        # not a server fault — and never a silent drop.
        try:
            sparql = build_dataset_sparql(
                dataset_id=dataset_id,
                filename=filename,
                owner=owner,
                version=version,
                branch=branch,
                description=description,
                lakefs_uri=lakefs_uri,
                commit_sha=commit_sha,
                fmt=result.format_detected,
                file_size=result.file_size_bytes,
                checksum=result.checksum,
                validation_status=validation_status,
                validation_warning_count=len(result.warnings),
                entity_counts=result.entity_counts,
                ingested_at=ingested_at,
                scenario_metadata=scenario_meta,
                scenario_ids=explicit_scenario_ids,
                dcat_metadata=dcat_meta,
                # Only a Tier 3 blueprint defines a scenario; companions on the
                # same branch merely belong to one.
                defines_scenario=(
                    (scenario_meta or {}).get("scenario_id")
                    if result.ingestion_tier == 3 else None
                ),
                repository=repository,
            )
        except MetadataValidationError as exc:
            # The object is already in LakeFS, so roll it back before failing —
            # same contract as a Fuseki write failure below.
            _prefix = f"lakefs://{repository}/{target_branch}/"
            _path = lakefs_uri[len(_prefix):] if lakefs_uri.startswith(_prefix) else None
            if _path:
                try:
                    await loop.run_in_executor(
                        None, rollback_upload, repository, target_branch, _path, dataset_id
                    )
                except Exception:  # noqa: BLE001
                    logger.error("Orphaned storage state after metadata rejection: %s", dataset_id)
            raise HTTPException(status_code=422, detail=f"Invalid dcat_metadata: {exc}")
        try:
            await fuseki.execute_update(sparql)
        except FusekiError as exc:
            logger.error(
                "Fuseki catalog write failed for %s — initiating LakeFS rollback: %s",
                dataset_id, exc,
            )
            _repo_branch_prefix = f"lakefs://{repository}/{target_branch}/"
            _object_path = (
                lakefs_uri[len(_repo_branch_prefix):]
                if lakefs_uri.startswith(_repo_branch_prefix)
                else None
            )
            if _object_path:
                try:
                    await loop.run_in_executor(
                        None, rollback_upload, repository, target_branch, _object_path, dataset_id
                    )
                    logger.info(
                        "LakeFS rollback committed for %s (path=%s)", dataset_id, _object_path
                    )
                except Exception as rb_exc:
                    logger.error(
                        "LakeFS rollback FAILED for %s: %s — orphaned storage state",
                        dataset_id, rb_exc,
                    )
            else:
                logger.error(
                    "Cannot derive object path for rollback of %s (uri=%s)", dataset_id, lakefs_uri
                )
            raise HTTPException(
                status_code=500,
                detail=(
                    f"Transaction failed: Fuseki metadata write rejected after successful "
                    f"LakeFS upload. LakeFS state has been rolled back. Cause: {exc}"
                ),
            )

        # 7a. Branch-scenario companion binding — non-fatal.
        #     If this dataset has no scenario context of its own (scenario_meta is None)
        #     but the branch already holds an active Tier 3 scenario, write a single
        #     energy:belongsToScenario triple so the companion appears in the Scenarios tab
        #     alongside the primary scenario file. The scenario named graph is NOT re-written
        #     here — only the catalog link triple is added to avoid clobbering rich metadata
        #     already written by the Tier 3 upload.
        if branch_scenario_id and scenario_meta is None and explicit_scenario_ids is None:
            try:
                link_sparql = (
                    PREFIXES
                    + "\nINSERT DATA {\n"
                    + f"  GRAPH <{GRAPH_CATALOG}> {{\n"
                    + f"    energy:{dataset_id} energy:belongsToScenario"
                    + f" energy:scenario_{_sparql_str(branch_scenario_id)} .\n"
                    + "  }\n}"
                )
                await fuseki.execute_update(link_sparql)
                logger.info(
                    "Linked companion dataset %s to branch scenario %s",
                    dataset_id, branch_scenario_id,
                )
            except FusekiError as exc:
                logger.warning(
                    "Branch-scenario companion link failed for %s: %s", dataset_id, exc
                )

        # 7b. Semantic shredding — YAML/JSON receive full shredding via
        #     materialize_dataset_graph (metadata layer → catalog graph, CESDM system
        #     model → isolated dataset graph, with baseline-first sub-scenario routing).
        #     CSV/HDF5/DataPackage use build_model_stub_sparql: only rdf:type +
        #     fdb:belongsTo membership triples are written (attribute-level shredding of
        #     tabular matrices would produce millions of noisy literals with no SPARQL
        #     query benefit; entity counts are already in the catalog graph from step 7).
        #     Failures here are non-fatal — the dataset is already registered in step 7.
        if result.format_detected in ("yaml", "json", "csv", "hdf5", "datapackage"):
            try:
                if result.format_detected in ("yaml", "json"):
                    loader = load_yaml if result.format_detected == "yaml" else load_json
                    raw = await loop.run_in_executor(None, loader, Path(tmp_path))
                    # Resolve scenario parents from the catalog first — that is
                    # what lets one researcher chain off another's *published*
                    # scenario without shared filesystem access. The
                    # SCENARIO_BASE_DIR mount stays as a fallback for baselines
                    # staged out-of-band.
                    scenario_base = os.environ.get("SCENARIO_BASE_DIR")
                    ref_loader = chained_reference_loader(
                        catalog_reference_loader(repository),
                        file_reference_loader(scenario_base) if scenario_base else None,
                    )
                    shred_sparql, shred_stats = await loop.run_in_executor(
                        None,
                        lambda: materialize_dataset_graph(
                            raw,
                            dataset_id,
                            tmp_path,
                            catalog_graph=GRAPH_CATALOG,
                            repository=repository,
                            reference_loader=ref_loader,
                        ),
                    )
                else:
                    shred_sparql, shred_stats = build_model_stub_sparql(
                        result.model, dataset_id, GRAPH_CATALOG, repository=repository
                    )
                await fuseki.execute_update(shred_sparql)
                logger.info(
                    "Shredded %s dataset %s into graphs: %s metadata + %s system triples",
                    result.scenario_type, dataset_id,
                    shred_stats["metadata_triples"], shred_stats["system_triples"],
                )

                # 7c. Persist shredded output to transformed tier (non-fatal)
                try:
                    ttl_fd, ttl_path = tempfile.mkstemp(suffix=".sparql")
                    try:
                        with os.fdopen(ttl_fd, "w") as ttl_out:
                            ttl_out.write(shred_sparql)
                        await loop.run_in_executor(
                            None,
                            uploader.upload_artifact,
                            repository,
                            ttl_path,
                            target_branch,
                            "transformed",
                            dataset_id,
                            f"{dataset_id}_shredded.sparql",
                        )
                    finally:
                        os.unlink(ttl_path)
                except Exception:  # noqa: BLE001
                    logger.debug("Transformed tier write skipped for %s", dataset_id)

            except SubScenarioInflationError as exc:
                logger.warning("Sub-scenario %s deferred — %s", dataset_id, exc)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Semantic shredding skipped for %s: %s", dataset_id, exc)

        # 8. Write PROV-O lineage triples (non-fatal if Fuseki fails — dataset already registered)
        lineage_activity_id: Optional[str] = None
        parsed_derived_from: List[str] = []
        if derived_from:
            try:
                parsed_derived_from = json.loads(derived_from)
            except json.JSONDecodeError:
                logger.warning("derived_from is not valid JSON — ignoring lineage")
        if parsed_derived_from:
            lineage_sparql, activity_suffix = build_lineage_sparql(
                dataset_id=dataset_id,
                derived_from=parsed_derived_from,
                run_id=run_id,
                owner=owner,
                ingested_at=ingested_at,
            )
            try:
                await fuseki.execute_update(lineage_sparql)
                lineage_activity_id = activity_suffix
            except FusekiError as exc:
                logger.warning("Lineage write failed for %s: %s", dataset_id, exc)

        # 9. If force=True, soft-supersede old datasets after the new entry is safely written.
        #    Old LakeFS objects are intentionally kept — they remain accessible via their
        #    dataset_id (which resolves to the original lakefs_uri) for full audit history.
        #    Only Fuseki is updated: energy:supersededBy links the old entry to the new one.
        superseded_ids: List[str] = []

        if force and conflicts:
            for row in conflicts:
                old_id = row["dataset"].split("#")[-1]
                supersede_sparql = (
                    PREFIXES
                    + f"""
INSERT DATA {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{old_id} energy:supersededBy energy:{dataset_id} ;
                    energy:supersededAt "{ingested_at}"^^xsd:dateTime .
  }}
}}
"""
                )
                try:
                    await fuseki.execute_update(supersede_sparql)
                    superseded_ids.append(old_id)
                except FusekiError as exc:
                    logger.warning("Could not mark dataset %s as superseded in Fuseki: %s", old_id, exc)

        # 10. Store model in registry (non-fatal — dataset is already persisted in LakeFS + Fuseki)
        try:
            registry.store(repository, dataset_id, result.model)
        except Exception as exc:  # noqa: BLE001
            logger.warning("In-memory registry store failed for %s: %s", dataset_id, exc)

        # 11. Clean up ephemeral feature branch
        if working_branch != target_branch:
            try:
                await loop.run_in_executor(None, delete_branch, repository, working_branch)
            except Exception:  # noqa: BLE001
                logger.warning("Could not clean up ephemeral branch %s", working_branch)

        return UploadResponse(
            status="success",
            dataset_id=dataset_id,
            lakefs_uri=lakefs_uri,
            lakefs_commit_id=commit_sha,
            format_detected=result.format_detected,
            validation_status=validation_status,
            validation_hard_errors=[],
            validation_warnings=result.warnings,
            entity_counts=result.entity_counts,
            entity_total=sum(result.entity_counts.values()),
            file_size_bytes=result.file_size_bytes,
            checksum=result.checksum,
            superseded_dataset_ids=superseded_ids,
            lineage_activity_id=lineage_activity_id,
        )

    finally:
        os.unlink(tmp_path)

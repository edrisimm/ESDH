"""
Sub-scenario inflation + query coordination.

Sub-scenarios are *blueprint* files: they only carry a delta (``added_components``
/ ``modified_components`` / ``deleted_components``) relative to a parent reference
scenario. To answer a SPARQL query against a sub-scenario we need the *full*
inflated CESDM system model, not just the delta.

Design decision - inflate eagerly at ingestion, not lazily at query time
------------------------------------------------------------------------
``build_model_from_sub_scenario`` (in ``tools/scenario_manager.py``) is a
filesystem + deep-copy operation: it reads the reference YAML from disk and
rebuilds the whole content dict in memory. Two placement options:

1. **Ingestion-time materialization (CHOSEN).** Inflate once on upload, shred the
   resulting full model into the isolated per-dataset graph, and persist it in
   Fuseki. Every subsequent read is a plain graph query - no inflation, no
   reference lookup, no toolbox import on the hot path.
2. Runtime inflation. Keep only the delta in Fuseki, and on each query re-run the
   tool, CONSTRUCT the inflated model, and query that. Rejected because: (a) reads
   vastly outnumber writes, so we would repeat identical work on every query; (b)
   the override / delete semantics (attribute replacement, ``deleted_components``)
   are not expressible as a single federated SPARQL query over parent + delta
   graphs - they need the procedural merge the toolbox already implements; (c) it
   couples query latency to filesystem availability of the reference scenario.

The cost of option 1 is storage duplication and potential staleness if the parent
changes. We accept that: the parent is always recoverable, because the blueprint
itself is stored verbatim in LakeFS and the scenario node records the parent id
(``energy:referenceScenario`` in the per-scenario graph, written by
rdf_builder; ``scm:referenceScenario`` in the metadata layer, written by the
shredder). Either is enough to re-materialize a dataset.

This module therefore exposes the ingestion-time materializer and a trivial
query coordinator that simply names the already-inflated graph to scope to.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
import yaml

from src.gateway.config import settings
from src.gateway.services.lakefs_client import read_object
from src.gateway.services.rdf_builder import GRAPH_CATALOG, PREFIXES, _esc
from src.ingestion.cesdm_yaml_to_ttl import (
    REFERENCE_SCENARIO_KEYS,
    build_shred_sparql,
    dataset_graph_uri,
    detect_content_format,
    detect_envelope,
    first_present,
)

logger = logging.getLogger(__name__)


class SubScenarioInflationError(RuntimeError):
    """Raised when a sub-scenario delta cannot be inflated against its parent.

    The baseline-first guardrail forbids injecting a raw delta into Fuseki (a
    partial graph would corrupt cross-dataset queries), so the caller must treat
    this as a deferral - register the dataset's catalog entry but skip the system
    graph until the reference baseline is available.
    """


# Parent-reference key spellings live with the blueprint parser in
# src/ingestion/cesdm_yaml_to_ttl.py so the shredder and the inflater can never
# disagree about which keys mean "my parent".

# Resolve scenario_manager - it lives outside the src package tree (same pattern
# as cesdm_store._import_toolbox). Imported lazily so a plain flat-baseline upload
# never pays the cost.
_SM_CANDIDATES = [
    Path("/app/tools/scenario_manager.py"),
    Path(__file__).parents[3]
    / "cesdm"
    / "sweet-cosi-cesdm"
    / "tools"
    / "scenario_manager.py",
]


def _import_scenario_manager():
    for candidate in _SM_CANDIDATES:
        if candidate.exists():
            spec = importlib.util.spec_from_file_location("scenario_manager", candidate)
            mod = importlib.util.module_from_spec(spec)
            # Register before exec so deferred annotations / dataclasses resolve (Py 3.9+).
            sys.modules["scenario_manager"] = mod
            spec.loader.exec_module(mod)
            return mod
    raise ImportError(
        "scenario_manager.py not found. Tried: "
        + ", ".join(str(p) for p in _SM_CANDIDATES)
    )


def is_sub_scenario(raw: Dict[str, Any]) -> bool:
    """True if the uploaded YAML is a delta blueprint rather than a full baseline."""
    _metadata, content = detect_envelope(raw)
    return detect_content_format(content) == "delta"


def _reference_id(metadata: Dict[str, Any]) -> Optional[str]:
    return first_present(metadata, REFERENCE_SCENARIO_KEYS)


def file_reference_loader(base_dir: str) -> Callable[[str], Optional[Dict[str, Any]]]:
    """Build a reference loader that reads ``{base_dir}/**/{ref_id}.yaml``.

    Returned callable yields the parsed reference scenario dict (envelope intact,
    so it still carries ``scenario_content``) or ``None`` if no such file exists.
    """
    root = Path(base_dir)

    def _load(ref_id: str) -> Optional[Dict[str, Any]]:
        for match in root.rglob(f"{ref_id}.yaml"):
            try:
                with match.open("r", encoding="utf-8") as fh:
                    data = yaml.safe_load(fh) or {}
                if isinstance(data, dict):
                    logger.info(
                        "Resolved reference scenario '%s' from %s", ref_id, match
                    )
                    return data
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to read reference scenario %s: %s", match, exc)
        logger.warning("Reference scenario '%s' not found under %s", ref_id, root)
        return None

    return _load


def catalog_reference_loader(repository: str) -> Callable[[str], Optional[Dict[str, Any]]]:
    """Build a reference loader that resolves scenarios through the ESDH catalog.

    This is what makes a multi-researcher handoff work without shared filesystem
    access. Previously parents were only discoverable by globbing
    SCENARIO_BASE_DIR on the gateway's own disk, so a scenario *published to
    ESDH* could be cited correctly by another researcher and still fail to
    inflate — the gateway never looked in the catalog.

    Resolution is repository-scoped: the query requires
    ``energy:inRepository "{repository}"``, so one project cannot resolve a
    parent out of another's catalog even knowing its scenario_id.

    Blueprints are located by the ``energy:definesScenario`` stamp written at
    ingest for Tier 3 uploads, which identifies the dataset that *is* the
    scenario rather than any companion file merely bound to it.

    Runs synchronously (requests, not httpx) because inflation executes inside
    a worker thread via run_in_executor — there is no event loop to await on.
    """
    query_url = f"{settings.fuseki_url}/sparql"
    auth = (settings.fuseki_user, settings.fuseki_password)

    def _load(ref_id: str) -> Optional[Dict[str, Any]]:
        sparql = (
            PREFIXES
            + f"""
SELECT ?storedIn WHERE {{
  GRAPH <{GRAPH_CATALOG}> {{
    ?dataset energy:definesScenario "{_esc(ref_id)}" ;
             energy:inRepository "{_esc(repository)}" ;
             energy:storedIn ?storedIn .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
  }}
}} LIMIT 1
"""
        )
        try:
            resp = requests.post(
                query_url,
                data={"query": sparql},
                headers={"Accept": "application/sparql-results+json"},
                auth=auth,
                timeout=30,
            )
            resp.raise_for_status()
            bindings = resp.json().get("results", {}).get("bindings", [])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Catalog lookup for scenario '%s' failed: %s", ref_id, exc)
            return None

        if not bindings:
            logger.info(
                "Scenario '%s' is not published in repository '%s'", ref_id, repository
            )
            return None

        stored_in = bindings[0].get("storedIn", {}).get("value", "")
        # lakefs://{repo}/{branch}/{key...}
        without_scheme = stored_in.replace("lakefs://", "", 1)
        parts = without_scheme.split("/", 2)
        if len(parts) != 3:
            logger.warning("Unparseable storedIn for '%s': %s", ref_id, stored_in)
            return None
        repo, branch, key = parts

        try:
            raw = read_object(repo, branch, key)
            data = yaml.safe_load(raw.decode("utf-8")) or {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read blueprint for '%s': %s", ref_id, exc)
            return None

        if not isinstance(data, dict):
            return None
        logger.info("Resolved reference scenario '%s' from the catalog (%s)", ref_id, stored_in)
        return data

    return _load


def chained_reference_loader(
    *loaders: Optional[Callable[[str], Optional[Dict[str, Any]]]],
) -> Callable[[str], Optional[Dict[str, Any]]]:
    """Try each loader in order and return the first hit.

    The catalog is consulted first so published scenarios win, with the
    filesystem mount kept as a fallback for baselines staged out-of-band (the
    pre-existing SCENARIO_BASE_DIR workflow, which still works unchanged).
    """
    active = [ldr for ldr in loaders if ldr is not None]

    def _load(ref_id: str) -> Optional[Dict[str, Any]]:
        for loader in active:
            found = loader(ref_id)
            if found is not None:
                return found
        return None

    return _load


# A reference chain must terminate at a flat baseline. The depth cap is a
# runaway guard, not a modelling limit — real TYNDP trees are 3-4 deep.
_MAX_CHAIN_DEPTH = 16


def _resolve_reference_chain(
    ref_id: str,
    reference_loader: Callable[[str], Optional[Dict[str, Any]]],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Walk reference_scenario_id links until a flat baseline is reached.

    Returns ``(baseline_raw, deltas)`` where `deltas` are the intermediate
    sub-scenario blueprints ordered baseline-first, i.e. the order they must be
    applied in to reconstruct the caller's direct parent.

    Why this exists: ``build_model_from_sub_scenario`` deep-copies whatever it is
    handed and applies a delta to it. Hand it another delta and it happily
    returns delta-plus-delta — a partial graph that looks like a successful
    inflation. Before this walker, a chained sub-scenario (C builds on B builds
    on the baseline) shredded 1 entity instead of 207, with status "success" and
    no warning. Resolving to a real baseline first is what makes depth > 1 safe.

    Raises SubScenarioInflationError on a broken link, a cycle, or a chain that
    exceeds the depth cap — never returns a partially-resolved chain, because a
    silently wrong graph is worse than a deferred one.
    """
    deltas: List[Dict[str, Any]] = []
    visited: List[str] = []
    current = ref_id

    for _ in range(_MAX_CHAIN_DEPTH):
        if current in visited:
            raise SubScenarioInflationError(
                f"Reference chain contains a cycle: {' -> '.join(visited + [current])}"
            )
        visited.append(current)

        loaded = reference_loader(current)
        if loaded is None:
            raise SubScenarioInflationError(
                f"Reference chain broken at '{current}' "
                f"(chain so far: {' -> '.join(visited)}); semantic storage deferred."
            )

        if not is_sub_scenario(loaded):
            # Reached a flat baseline — the chain terminates here.
            deltas.reverse()  # collected parent-first; apply baseline-first
            return loaded, deltas

        deltas.append(loaded)
        parent = _reference_id(detect_envelope(loaded)[0])
        if not parent or parent == current:
            # A baseline conventionally self-references; a *sub-scenario* that
            # does so has no path to a full model.
            raise SubScenarioInflationError(
                f"Sub-scenario '{current}' declares no resolvable parent "
                f"(reference_scenario_id={parent!r}); semantic storage deferred."
            )
        current = parent

    raise SubScenarioInflationError(
        f"Reference chain from '{ref_id}' exceeded {_MAX_CHAIN_DEPTH} hops "
        f"({' -> '.join(visited)}); refusing to inflate."
    )


def _apply_deltas(
    baseline: Dict[str, Any],
    deltas: List[Dict[str, Any]],
    metadata: Dict[str, Any],
) -> Dict[str, Any]:
    """Fold intermediate deltas onto the baseline, returning an enveloped model.

    Each hop is materialised through the same toolbox call the single-hop path
    uses, so chained and unchained inflation cannot diverge in behaviour. The
    toolbox takes the blueprint as a *path*, so intermediates are written to a
    temporary file for the duration of the fold.
    """
    manager = _import_scenario_manager()
    effective = baseline

    for depth, delta in enumerate(deltas, start=1):
        with tempfile.NamedTemporaryFile(
            "w", suffix=".yaml", delete=False, encoding="utf-8"
        ) as handle:
            yaml.safe_dump(delta, handle, sort_keys=False)
            temp_path = handle.name
        try:
            content = manager.build_model_from_sub_scenario(effective, temp_path)
        finally:
            os.unlink(temp_path)
        effective = {"scenario_metadata": metadata, "scenario_content": content}
        logger.info(
            "  chain hop %d/%d applied: %d entity class(es)",
            depth, len(deltas), len(content or {}),
        )
    return effective


def materialize_dataset_graph(
    raw: Dict[str, Any],
    dataset_id: str,
    blueprint_path: str,
    *,
    catalog_graph: str,
    repository: str,
    reference_loader: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None,
) -> Tuple[str, Dict[str, int]]:
    """Build the SPARQL ``INSERT DATA`` that lands a dataset's two semantic layers.

    For a flat baseline this just shreds the file as-is. For a sub-scenario it
    performs the inflation step *once*, here at ingestion time: it resolves the
    parent via ``reference_loader``, calls
    ``scenario_manager.build_model_from_sub_scenario`` to apply the delta, and
    shreds the resulting *full* system model into the isolated dataset graph.

    Inflation is best-effort: if the reference cannot be resolved, the delta is
    shredded as-is (still isolated) so ingestion is never blocked. Returns
    ``(sparql, stats)`` where stats carries the per-layer triple counts.

    Args:
        raw: Parsed YAML of the uploaded blueprint (envelope intact).
        dataset_id: Catalog id of the dataset being ingested.
        blueprint_path: Filesystem path to the uploaded YAML (the delta source
            ``build_model_from_sub_scenario`` re-reads).
        catalog_graph: Named graph that receives the scenario-metadata layer.
        repository: The caller's X-CESDH-Repository project — required so the
            isolated dataset graph is stamped with energy:inRepository for
            query-time scoping (see src/knowledge_graph/indexer.py).
        reference_loader: Resolver from reference_scenario_id -> reference dict.
    """
    metadata, _content = detect_envelope(raw)

    if not is_sub_scenario(raw):
        logger.info(
            "Dataset %s is a flat baseline - shredding directly (no inflation)",
            dataset_id,
        )
        return build_shred_sparql(
            raw, dataset_id, metadata_graph_uri=catalog_graph, repository=repository
        )

    ref_id = _reference_id(metadata)
    if not (reference_loader and ref_id):
        # Baseline-first guardrail: never shred a raw delta into Fuseki. A partial
        # sub-scenario graph (deltas only, parent entities absent) would corrupt
        # cross-dataset queries, so we defer semantic storage instead.
        raise SubScenarioInflationError(
            f"Sub-scenario {dataset_id} references baseline '{ref_id}', which is "
            "unavailable; raw delta injection blocked (semantic storage deferred)."
        )

    # Resolve the full chain, not just one hop: the reference may itself be a
    # sub-scenario (C builds on B builds on the baseline). Anything unresolvable
    # raises rather than inflating against a delta.
    baseline_raw, intermediate_deltas = _resolve_reference_chain(ref_id, reference_loader)
    if intermediate_deltas:
        logger.info(
            "Sub-scenario %s sits %d hop(s) above its baseline — folding the chain",
            dataset_id, len(intermediate_deltas),
        )
    reference = _apply_deltas(baseline_raw, intermediate_deltas, metadata)

    inflated_content = _import_scenario_manager().build_model_from_sub_scenario(
        reference, blueprint_path
    )
    logger.info(
        "Materialized sub-scenario %s against reference '%s' (chain depth %d): "
        "%d inflated entity class(es)",
        dataset_id,
        ref_id,
        len(intermediate_deltas) + 1,
        len(inflated_content or {}),
    )

    # Re-wrap the inflated content in the layered envelope, preserving the
    # blueprint's own metadata so the scenario layer still records the parent.
    inflated_raw = {"scenario_metadata": metadata, "scenario_content": inflated_content}
    return build_shred_sparql(
        inflated_raw,
        dataset_id,
        metadata_graph_uri=catalog_graph,
        is_baseline=False,
        repository=repository,
    )


def resolve_query_graph(dataset_id: str) -> str:
    """Query coordination: the graph a query against ``dataset_id`` should scope to.

    Because sub-scenarios are inflated and persisted at ingestion (see module
    docstring), this is the isolated per-dataset graph in every case - there is
    no runtime delta-merge to perform. Use as ``GRAPH <...> {{ ... }}`` in the
    SPARQL sent to Fuseki.
    """
    return dataset_graph_uri(dataset_id)

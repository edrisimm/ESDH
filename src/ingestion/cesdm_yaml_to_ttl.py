#!/usr/bin/env python3
"""
CESDM YAML -> TTL exporter.

Standalone tool for converting Common Energy System Domain Model (CESDM)
scenario files from YAML to Turtle (``.ttl``) for upload into an Apache
Jena Fuseki triple store.

The exporter is a focused, reusable replacement of the TTL export code
that lives inside ``generate_layered_scenarios_v7.py``. It produces TTL
output that is byte-compatible with what v7 would write for the same
input (same namespace bindings, same URI patterns, same
``fdb:belongsTo`` / ``scm:graphURI`` conventions) so existing Fuseki
graphs do not have to be re-imported.

Supported inputs
----------------
1. Raw CESDM YAML (the format produced by the upstream scenario
   builder) - entity type names and ids still carry the ``cesdm.`` /
   ``scm.`` prefix. The exporter strips those prefixes and emits the
   short local names that match the ontology.
2. Stripped CESDM YAML (the format produced by
   ``generate_layered_scenarios_v7.py``) - entity type names and ids
   are already prefix-free. The exporter detects this automatically.
3. Either of the above wrapped in the layered-scenario envelope
   (``scenario_metadata`` + ``scenario_content``) or given as a bare
   mapping of entity types.

The tool auto-detects whether a scenario is a baseline (full content)
or a sub-scenario (delta with ``added_components`` / ``modified_components``
/ ``deleted_components``) and emits the corresponding triples.

Usage
-----
Single file::

    python3 cesdm_yaml_to_ttl.py -i data/scenarios_system/.../tyndp_nt_2030_2009.yaml \
                                  -o output/ttl/baseline_SC_NT_SY_2030_WY_2009.ttl

Batch conversion of every ``*.yaml`` / ``*.yml`` under a directory::

    python3 cesdm_yaml_to_ttl.py -i data/scenarios_system/output/TYNDP_scenarios \
                                  -o output/ttl --recursive

With metadata (recommended, lets the exporter emit scenario URIs and
the graph metadata triples)::

    python3 cesdm_yaml_to_ttl.py -i scenario.yaml -o scenario.ttl \
        --scenario-code SC_NT_SY_2030_WY_2009 --scenario-id base_NT_2030_WY_2009 \
        --target-year 2030 --weather-year 2009 --baseline
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

try:
    from rdflib import BNode, Graph, Literal, Namespace, URIRef
    from rdflib.namespace import RDF, RDFS, XSD

    RDFLIB_AVAILABLE = True
except ImportError:  # pragma: no cover - rdflib is a hard requirement at runtime
    RDFLIB_AVAILABLE = False


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOGGER = logging.getLogger("cesdm_yaml_to_ttl")


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    LOGGER.setLevel(level)
    if not LOGGER.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        LOGGER.addHandler(handler)


# ---------------------------------------------------------------------------
# Namespaces - kept identical to generate_layered_scenarios_v7.py so the
# generated TTL is interchangeable with the layered-scenario pipeline.
# ---------------------------------------------------------------------------

CESDM = Namespace("http://www.fen-ethz.ch/ontology/2026/cesdm#")
FDB = Namespace("http://www.fen-ethz.ch/graph/ScenarioManagement#")
SCM = Namespace("http://www.fen-ethz.ch/ontology/2026/ScenarioManagement#")
ENERGY = Namespace("http://energy.ethz.ch/schema#")

# Per-dataset isolated system graph. The CESDM system model (everything that
# lives under the ``scenario_content`` marker) is shredded into its own named
# graph so that one dataset's entities never bleed into another's. Mirrors the
# gateway catalog convention (energy:graph/...).
DATASET_GRAPH_BASE = "http://energy.ethz.ch/graph/dataset/"

# Some attributes are typed in the CESDM ontology; this small table covers
# the values that show up in the TYNDP scenarios. The exporter falls back
# to xsd:string for everything else.
XSD_TYPED_ATTRIBUTES = {
    "targetYear": XSD.integer,
    "weatherYear": XSD.integer,
    "nominal_power_capacity": XSD.double,
    "annual_energy_demand": XSD.double,
    "co2_emission_intensity": XSD.double,
    "energy_carrier_cost": XSD.double,
    "variable_operating_cost": XSD.double,
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class ConversionStats:
    """Counters describing a single YAML -> TTL conversion."""

    source_path: str
    output_path: str
    scenario_code: str
    scenario_id: str
    is_baseline: bool
    entity_classes: int = 0
    entities: int = 0
    triples: int = 0
    bytes_written: int = 0
    duration_s: float = 0.0
    error: Optional[str] = None

    def summary_line(self) -> str:
        if self.error:
            return f"{self.scenario_code}: FAILED ({self.error})"
        return (
            f"{self.scenario_code}: {self.entities} entities / {self.triples} triples / "
            f"{self.bytes_written} bytes in {self.duration_s:.2f}s"
        )


@dataclass
class ConversionResult:
    """Aggregate result for a batch run."""

    stats: List[ConversionStats] = field(default_factory=list)

    @property
    def ok(self) -> int:
        return sum(1 for s in self.stats if s.error is None)

    @property
    def failed(self) -> int:
        return sum(1 for s in self.stats if s.error is not None)

    @property
    def total_triples(self) -> int:
        return sum(s.triples for s in self.stats)


# ---------------------------------------------------------------------------
# YAML loading
# ---------------------------------------------------------------------------


_SCENARIO_CODE_RE = re.compile(r"SC_([A-Z]+)_([A-Z]+)_(\d{4})_WY_(\d{4})")
_PREFIXES = ("cesdm.", "scm.")


def _strip_prefix(value: str) -> str:
    if not isinstance(value, str):
        return value
    for prefix in _PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix) :]
    return value


def load_yaml(path: Path) -> Dict[str, Any]:
    """Load a YAML file, returning an empty dict on failure (with a log)."""
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
    except Exception as exc:  # noqa: BLE001
        LOGGER.error("Failed to load YAML %s: %s", path, exc)
        return {}
    if not isinstance(data, dict):
        LOGGER.error(
            "Top-level YAML in %s is not a mapping (got %s)", path, type(data).__name__
        )
        return {}
    return data


def load_json(path: Path) -> Dict[str, Any]:
    """Load a JSON file, returning an empty dict on failure (with a log)."""
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh) or {}
    except Exception as exc:  # noqa: BLE001
        LOGGER.error("Failed to load JSON %s: %s", path, exc)
        return {}
    if not isinstance(data, dict):
        LOGGER.error(
            "Top-level JSON in %s is not a mapping (got %s)", path, type(data).__name__
        )
        return {}
    return data


def detect_envelope(data: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return ``(metadata, content)``.

    Supports both the layered-scenario envelope (``scenario_metadata`` +
    ``scenario_content``) and a bare content mapping.
    """
    if "scenario_metadata" in data and "scenario_content" in data:
        return data.get("scenario_metadata") or {}, data.get("scenario_content") or {}
    if "scenario_content" in data and isinstance(data["scenario_content"], dict):
        return {}, data["scenario_content"]
    return {}, data


def detect_content_format(content: Dict[str, Any]) -> str:
    """Return ``"delta"`` for sub-scenario content, ``"flat"`` for baseline."""
    if not content:
        return "flat"
    delta_keys = {"added_components", "modified_components", "deleted_components"}
    if delta_keys & set(content.keys()):
        return "delta"
    return "flat"


def parse_scenario_code(code: str) -> Optional[Tuple[str, str, int, int]]:
    """Return ``(type, modeled_system, target_year, weather_year)`` or ``None``."""
    if not code:
        return None
    match = _SCENARIO_CODE_RE.search(code)
    if not match:
        return None
    return match.group(1), match.group(2), int(match.group(3)), int(match.group(4))


def extract_scenario_code_from_path(path: Path) -> Optional[str]:
    match = _SCENARIO_CODE_RE.search(str(path))
    return match.group(0) if match else None


def build_scenario_id(code: str, is_baseline: bool) -> str:
    """Mirror the v7 naming: ``base_XX_YYYY_WY_ZZZZ`` / ``sub_XX_YYYY_WY_ZZZZ``."""
    parsed = parse_scenario_code(code)
    if not parsed:
        return code
    scenario_type, _modeled_system, target_year, weather_year = parsed
    prefix = "base" if is_baseline else "sub"
    return f"{prefix}_{scenario_type}_{target_year}_WY_{weather_year}"


# ---------------------------------------------------------------------------
# TTL construction
# ---------------------------------------------------------------------------


def _coerce_literal(value: Any, attr_id: str) -> Tuple[Literal, Optional[str]]:
    """Return ``(rdf_literal, unit_literal_or_None)``.

    Type coercion follows the same rules as v7: bool / int / float are
    emitted with the matching XSD datatype, everything else as a plain
    string. The unit (if present) is emitted as a separate
    ``<attr>_unit`` triple by the caller.
    """
    unit: Optional[str] = None
    if isinstance(value, bool):
        return Literal(value, datatype=XSD.boolean), unit
    if isinstance(value, int):
        return Literal(value, datatype=XSD.integer), unit
    if isinstance(value, float):
        return Literal(value, datatype=XSD.double), unit
    text = str(value)
    if attr_id in XSD_TYPED_ATTRIBUTES:
        try:
            if XSD_TYPED_ATTRIBUTES[attr_id] == XSD.integer:
                return Literal(int(text), datatype=XSD.integer), unit
            return Literal(float(text), datatype=XSD.double), unit
        except (TypeError, ValueError):
            pass
    return Literal(text), unit


def _is_deleted_marker(attr: Dict[str, Any]) -> bool:
    """The layered-scenario format marks deleted attributes with ``_deleted: True``."""
    return (
        bool(attr.get("_deleted")) or attr.get("value") is None and attr.get("_deleted")
    )


def add_entity(
    graph: Graph,
    entity_uri: URIRef,
    entity_class: str,
    graph_ref: URIRef,
    entity_data: Dict[str, Any],
) -> None:
    """Emit triples for a single entity (type, belongsTo, attributes, relations)."""
    class_uri = URIRef(f"{CESDM}{entity_class}")
    graph.add((entity_uri, RDF.type, class_uri))
    graph.add((entity_uri, FDB.belongsTo, graph_ref))

    for attr in entity_data.get("attributes", []) or []:
        if not isinstance(attr, dict):
            continue
        attr_id = _strip_prefix(attr.get("id", ""))
        if not attr_id:
            continue

        if _is_deleted_marker(attr):
            # The v7 layered-scenario format tracks deletions with
            # ``value: null`` / ``_deleted: True``. In the raw CESDM
            # format this branch is never taken - the entity itself
            # is simply absent.
            continue

        value = attr.get("value")
        unit = attr.get("unit")
        lit, _ = _coerce_literal(value, attr_id)
        graph.add((entity_uri, URIRef(f"{CESDM}{attr_id}"), lit))
        if unit:
            graph.add((entity_uri, URIRef(f"{CESDM}{attr_id}_unit"), Literal(unit)))

    for rel in entity_data.get("relations", []) or []:
        if not isinstance(rel, dict):
            continue
        rel_id = _strip_prefix(rel.get("id", ""))
        if not rel_id:
            continue
        targets = rel.get("target_entity_ids") or rel.get("targets") or []
        if isinstance(targets, str):
            targets = [targets]
        for target in targets:
            target_uri = URIRef(f"{CESDM}{_strip_prefix(target)}")
            graph.add((entity_uri, URIRef(f"{CESDM}{rel_id}"), target_uri))


# Keys under which a blueprint may record its parent and root scenario ids.
#
# Two spellings are in circulation and both must resolve:
#   * ``*_scenario_id``  - what ScenarioManager.export_blueprint_yaml() emits,
#                          and what rdf_builder/scenario_inflation already read.
#   * ``*_scenario``     - what this module's own CLI sets via
#                          --reference-scenario / --baseline-scenario.
# The camelCase form is accepted for hand-authored blueprints.
#
# Defined here, in the ingestion layer, because this is where blueprint metadata
# is parsed. `gateway/services/scenario_inflation.py` imports these rather than
# keeping its own copy - the reverse direction would be a circular import, since
# that module already imports from this one.
REFERENCE_SCENARIO_KEYS = ("reference_scenario_id", "reference_scenario", "referenceScenario")
BASELINE_SCENARIO_KEYS = ("baseline_scenario_id", "baseline_scenario", "baselineScenario")


def first_present(metadata: Dict[str, Any], keys) -> Optional[str]:
    """Return the first non-empty value among ``keys``, else None."""
    for key in keys:
        value = metadata.get(key)
        if value:
            return str(value)
    return None


def add_scenario_metadata(
    graph: Graph,
    scenario_id: str,
    metadata: Dict[str, Any],
    graph_uri: str,
    is_baseline: bool,
) -> URIRef:
    """Emit triples describing the scenario itself. Returns the scenario URI."""
    scenario_uri = URIRef(f"{FDB}{scenario_id}")
    graph_ref = URIRef(graph_uri)

    if is_baseline:
        graph.add((scenario_uri, RDF.type, SCM.BaselineScenario))
    else:
        graph.add((scenario_uri, RDF.type, SCM.SubScenario))

    graph.add((scenario_uri, SCM.graphURI, graph_ref))

    code = metadata.get("scenario_code") or metadata.get("universalScenarioCode")
    if code:
        graph.add((scenario_uri, SCM.universalScenarioCode, Literal(str(code))))

    target_year = metadata.get("target_year") or metadata.get("targetYear")
    if target_year is not None:
        graph.add(
            (
                scenario_uri,
                CESDM.targetYear,
                Literal(int(target_year), datatype=XSD.integer),
            )
        )

    weather_year = metadata.get("weather_year") or metadata.get("weatherYear")
    if weather_year is not None:
        graph.add(
            (
                scenario_uri,
                CESDM.weatherYear,
                Literal(int(weather_year), datatype=XSD.integer),
            )
        )

    reference = first_present(metadata, REFERENCE_SCENARIO_KEYS)
    if reference:
        graph.add((scenario_uri, SCM.referenceScenario, URIRef(f"{FDB}{reference}")))

    baseline = first_present(metadata, BASELINE_SCENARIO_KEYS)
    if baseline:
        graph.add((scenario_uri, SCM.baselineScenario, URIRef(f"{FDB}{baseline}")))

    return scenario_uri


def add_content(graph: Graph, content: Dict[str, Any], graph_ref: URIRef) -> int:
    """Emit triples for scenario content. Returns the number of entities added."""
    if not content:
        return 0

    count = 0
    fmt = detect_content_format(content)

    if fmt == "delta":
        for bucket in ("added_components", "modified_components"):
            bucket_data = content.get(bucket) or {}
            for entity_class, entities in bucket_data.items():
                if not isinstance(entities, dict):
                    continue
                for entity_id, entity_data in entities.items():
                    entity_uri = URIRef(f"{CESDM}{_strip_prefix(entity_id)}")
                    add_entity(graph, entity_uri, entity_class, graph_ref, entity_data)
                    count += 1
    else:  # flat baseline
        for entity_class, entities in content.items():
            if entity_class.startswith("scenario_") or entity_class in {
                "added_components",
                "modified_components",
                "deleted_components",
            }:
                continue
            if not isinstance(entities, dict):
                continue
            for entity_id, entity_data in entities.items():
                entity_uri = URIRef(f"{CESDM}{_strip_prefix(entity_id)}")
                add_entity(graph, entity_uri, entity_class, graph_ref, entity_data)
                count += 1

    return count


# ---------------------------------------------------------------------------
# Semantic shredding - split at the ``scenario_content`` marker into two
# distinct destinations: a scenario-metadata layer and an isolated, per-dataset
# system graph. Reuses detect_envelope / add_scenario_metadata / add_content.
# ---------------------------------------------------------------------------


def dataset_graph_uri(dataset_id: str) -> str:
    """Return the isolated named-graph URI for a dataset's CESDM system model."""
    return f"{DATASET_GRAPH_BASE}{dataset_id}"


def _graph_to_ntriples(graph: Graph) -> str:
    """Serialize a graph to N-Triples (full-IRI lines, valid inside SPARQL DATA)."""
    data = graph.serialize(format="nt")
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return data.strip()


def shred_to_graphs(
    raw: Dict[str, Any],
    dataset_id: str,
    *,
    scenario_id: Optional[str] = None,
    is_baseline: Optional[bool] = None,
    repository: Optional[str] = None,
) -> Tuple[Graph, Graph, str]:
    """Split one CESDM YAML mapping at the ``scenario_content`` marker.

    Everything BEFORE ``scenario_content`` is the scenario-metadata layer; it is
    translated with the Scenario Metadata Schema (SCM) into ``metadata_graph``.
    Everything AFTER it is the CESDM system model; it is shredded into its own
    isolated ``system_graph`` keyed by ``dataset_id``.

    ``repository``, when supplied, stamps the system graph's own IRI with
    ``energy:inRepository`` so that gateway queries can scope ``GRAPH <...>``
    reads to a single project (see ``src/knowledge_graph/indexer.py``). Callers
    outside the gateway (the standalone CLI exporter) have no repository
    concept and may omit it.

    Returns ``(metadata_graph, system_graph, system_graph_uri)``.
    """
    metadata, content = detect_envelope(raw)

    if is_baseline is None:
        is_baseline = detect_content_format(content) == "flat"

    if not scenario_id:
        code = metadata.get("scenario_code") or metadata.get("universalScenarioCode")
        scenario_id = str(
            metadata.get("scenario_id")
            or (build_scenario_id(code, is_baseline) if code else None)
            or dataset_id
        )

    system_graph_uri = dataset_graph_uri(dataset_id)
    graph_ref = URIRef(system_graph_uri)

    # Metadata layer - scenario metadata schema; point scm:graphURI at the system graph.
    metadata_graph = Graph()
    add_scenario_metadata(
        metadata_graph, scenario_id, metadata, system_graph_uri, bool(is_baseline)
    )

    # System graph layer - isolated, per-dataset.
    system_graph = Graph()
    entities = add_content(system_graph, content, graph_ref)
    if repository:
        system_graph.add((graph_ref, ENERGY.inRepository, Literal(repository)))

    LOGGER.info(
        "Shredded dataset %s at 'scenario_content': %d metadata triples (scenario=%s) | "
        "%d entities / %d system triples -> GRAPH <%s>",
        dataset_id,
        len(metadata_graph),
        scenario_id,
        entities,
        len(system_graph),
        system_graph_uri,
    )
    return metadata_graph, system_graph, system_graph_uri


def build_shred_sparql(
    raw: Dict[str, Any],
    dataset_id: str,
    *,
    metadata_graph_uri: str,
    scenario_id: Optional[str] = None,
    is_baseline: Optional[bool] = None,
    repository: Optional[str] = None,
) -> Tuple[str, Dict[str, int]]:
    """Build a single ``INSERT DATA`` that lands the two layers in two graphs.

    The metadata layer is inserted into ``metadata_graph_uri`` (the gateway
    catalog graph); the system model is inserted into the per-dataset isolated
    graph. ``repository`` stamps the isolated graph for query-time scoping (see
    ``shred_to_graphs``). Returns ``(sparql, {"metadata_triples", "system_triples"})``.
    """
    metadata_graph, system_graph, system_graph_uri = shred_to_graphs(
        raw, dataset_id, scenario_id=scenario_id, is_baseline=is_baseline, repository=repository
    )

    blocks: List[str] = []
    meta_nt = _graph_to_ntriples(metadata_graph)
    if meta_nt:
        blocks.append(f"  GRAPH <{metadata_graph_uri}> {{\n{meta_nt}\n  }}")
    sys_nt = _graph_to_ntriples(system_graph)
    if sys_nt:
        blocks.append(f"  GRAPH <{system_graph_uri}> {{\n{sys_nt}\n  }}")

    sparql = "INSERT DATA {\n" + "\n".join(blocks) + "\n}\n"
    stats = {
        "metadata_triples": len(metadata_graph),
        "system_triples": len(system_graph),
    }
    LOGGER.info(
        "Built shred INSERT for %s: %d metadata triple(s) -> <%s>, %d system triple(s) -> <%s>",
        dataset_id,
        stats["metadata_triples"],
        metadata_graph_uri,
        stats["system_triples"],
        system_graph_uri,
    )
    return sparql, stats


def build_model_stub_sparql(
    model: Any,
    dataset_id: str,
    metadata_graph_uri: str,
    *,
    repository: Optional[str] = None,
) -> Tuple[str, Dict[str, int]]:
    """Emit minimal RDF (rdf:type + fdb:belongsTo) for heavy non-YAML formats.

    For CSV, HDF5, and DataPackage files, attribute-level shredding produces
    millions of noisy literals with no semantic query benefit. This function
    writes only entity-class membership triples into the isolated dataset graph
    so cross-dataset type queries remain possible without bloating Fuseki.

    ``model.entities`` must expose a ``{class_name: {entity_id: ...}}`` mapping
    (the structure returned by the CESDM toolbox after import_csv_by_class_wide
    or h5py-based validation). ``repository``, when supplied, stamps the
    isolated graph's own IRI with ``energy:inRepository`` (see ``shred_to_graphs``).
    """
    system_graph_uri = dataset_graph_uri(dataset_id)
    graph_ref = URIRef(system_graph_uri)
    system_graph = Graph()

    for cls_name, entities in (getattr(model, "entities", None) or {}).items():
        if not entities:
            continue
        class_uri = URIRef(f"{CESDM}{cls_name}")
        for entity_id in entities:
            entity_uri = URIRef(f"{CESDM}{_strip_prefix(str(entity_id))}")
            system_graph.add((entity_uri, RDF.type, class_uri))
            system_graph.add((entity_uri, FDB.belongsTo, graph_ref))

    if repository:
        system_graph.add((graph_ref, ENERGY.inRepository, Literal(repository)))

    sys_nt = _graph_to_ntriples(system_graph)
    blocks: List[str] = []
    if sys_nt:
        blocks.append(f"  GRAPH <{system_graph_uri}> {{\n{sys_nt}\n  }}")

    sparql = "INSERT DATA {\n" + "\n".join(blocks) + "\n}\n"
    stats = {"metadata_triples": 0, "system_triples": len(system_graph)}
    LOGGER.info(
        "Built stub INSERT for %s: %d system triple(s) (type+membership only) -> GRAPH <%s>",
        dataset_id,
        stats["system_triples"],
        system_graph_uri,
    )
    return sparql, stats


# ---------------------------------------------------------------------------
# Top-level conversion
# ---------------------------------------------------------------------------


def convert_yaml_to_ttl(
    yaml_path: Path,
    ttl_path: Path,
    *,
    scenario_code: Optional[str] = None,
    scenario_id: Optional[str] = None,
    is_baseline: Optional[bool] = None,
    target_year: Optional[int] = None,
    weather_year: Optional[int] = None,
    reference_scenario: Optional[str] = None,
    baseline_scenario: Optional[str] = None,
) -> ConversionStats:
    """Convert a single CESDM YAML file to TTL.

    All keyword arguments are optional: when omitted, the exporter tries
    to infer them from the file path, the YAML envelope, and the
    structure of the content.
    """
    started = datetime.now()
    stats = ConversionStats(
        source_path=str(yaml_path),
        output_path=str(ttl_path),
        scenario_code=scenario_code or "unknown",
        scenario_id=scenario_id or "unknown",
        is_baseline=bool(is_baseline) if is_baseline is not None else False,
    )

    if not RDFLIB_AVAILABLE:
        stats.error = "rdflib is not installed (pip install rdflib)"
        LOGGER.error(stats.error)
        return stats

    raw = load_yaml(yaml_path)
    if not raw:
        stats.error = "empty or invalid YAML"
        return stats

    metadata, content = detect_envelope(raw)

    # ----- infer scenario_code ------------------------------------------
    if not scenario_code:
        scenario_code = (
            metadata.get("scenario_code")
            or metadata.get("universalScenarioCode")
            or extract_scenario_code_from_path(yaml_path)
        )
    stats.scenario_code = scenario_code or "unknown"

    parsed = parse_scenario_code(scenario_code) if scenario_code else None

    # ----- infer target / weather year ----------------------------------
    if target_year is None:
        if metadata.get("target_year") is not None:
            target_year = int(metadata["target_year"])
        elif metadata.get("targetYear") is not None:
            target_year = int(metadata["targetYear"])
        elif parsed:
            target_year = parsed[2]
    if weather_year is None:
        if metadata.get("weather_year") is not None:
            weather_year = int(metadata["weather_year"])
        elif metadata.get("weatherYear") is not None:
            weather_year = int(metadata["weatherYear"])
        elif parsed:
            weather_year = parsed[3]

    # ----- infer baseline / sub-scenario --------------------------------
    if is_baseline is None:
        # Heuristic: an NT scenario for the earliest year in the chain
        # is treated as a baseline. Mirrors the v7 logic.
        if metadata.get("scenario_type") == "baseline":
            is_baseline = True
        elif parsed and parsed[0] == "NT" and parsed[2] == 2030:
            is_baseline = True
        elif "baseline" in str(scenario_id or "").lower():
            is_baseline = True
        elif "baseline" in metadata.get("scenario_id", "").lower():
            is_baseline = True
        else:
            is_baseline = detect_content_format(content) == "flat"
    stats.is_baseline = bool(is_baseline)

    # ----- infer scenario_id -------------------------------------------
    if not scenario_id:
        scenario_id = metadata.get("scenario_id") or build_scenario_id(
            scenario_code or "", is_baseline=stats.is_baseline
        )
    stats.scenario_id = scenario_id

    # ----- merge user-provided metadata ---------------------------------
    if reference_scenario:
        metadata.setdefault("reference_scenario", reference_scenario)
    if baseline_scenario:
        metadata.setdefault("baseline_scenario", baseline_scenario)
    if target_year is not None and "target_year" not in metadata:
        metadata["target_year"] = target_year
    if weather_year is not None and "weather_year" not in metadata:
        metadata["weather_year"] = weather_year

    # ----- build the graph ---------------------------------------------
    graph = Graph()
    for prefix, namespace in (
        ("cesdm", CESDM),
        ("fdb", FDB),
        ("scm", SCM),
        ("rdf", RDF),
        ("rdfs", RDFS),
        ("xsd", XSD),
    ):
        graph.bind(prefix, namespace)

    graph_uri = f"{FDB}{scenario_id}"
    graph_ref = URIRef(graph_uri)

    add_scenario_metadata(graph, scenario_id, metadata, graph_uri, stats.is_baseline)
    entity_count = add_content(graph, content, graph_ref)
    entity_classes = len(
        {k for k in content.keys() if isinstance(content.get(k), dict)}
    )

    ttl_bytes = graph.serialize(format="turtle")
    if isinstance(ttl_bytes, bytes):
        ttl_bytes = ttl_bytes.decode("utf-8")

    ttl_path.parent.mkdir(parents=True, exist_ok=True)
    ttl_path.write_text(ttl_bytes, encoding="utf-8")

    stats.entity_classes = entity_classes
    stats.entities = entity_count
    stats.triples = len(graph)
    stats.bytes_written = ttl_path.stat().st_size
    stats.duration_s = (datetime.now() - started).total_seconds()
    return stats


# ---------------------------------------------------------------------------
# Batch helpers
# ---------------------------------------------------------------------------


def iter_yaml_files(root: Path, recursive: bool) -> Iterable[Path]:
    pattern = "**/*" if recursive else "*"
    for ext in ("yaml", "yml"):
        yield from sorted(root.glob(f"{pattern}.{ext}"))


def derive_output_path(
    yaml_path: Path,
    input_root: Path,
    output_root: Path,
) -> Path:
    rel = (
        yaml_path.relative_to(input_root)
        if input_root in yaml_path.parents
        else yaml_path.name
    )
    out = output_root / rel
    return out.with_suffix(".ttl")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_argparser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Convert CESDM YAML scenario files to TTL for Fuseki upload. "
            "Single file or batch mode."
        )
    )
    parser.add_argument(
        "-i",
        "--input",
        required=True,
        help="Input YAML file or directory containing CESDM YAML scenarios.",
    )
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        help="Output TTL file (single mode) or directory (batch mode).",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="When the input is a directory, descend recursively.",
    )
    parser.add_argument(
        "--scenario-code",
        help="Universal scenario code, e.g. SC_NT_SY_2030_WY_2009. "
        "Inferred from the file path / metadata when omitted.",
    )
    parser.add_argument(
        "--scenario-id",
        help="Local scenario id used for the graph URI, e.g. base_NT_2030_WY_2009.",
    )
    parser.add_argument(
        "--target-year",
        type=int,
        help="Target year of the scenario (integer).",
    )
    parser.add_argument(
        "--weather-year",
        type=int,
        help="Weather year of the scenario (integer).",
    )
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="Mark the scenario as a baseline (emits SCM.BaselineScenario).",
    )
    parser.add_argument(
        "--sub-scenario",
        dest="baseline",
        action="store_false",
        help="Mark the scenario as a sub-scenario (emits SCM.SubScenario).",
    )
    parser.set_defaults(baseline=None)
    parser.add_argument(
        "--reference-scenario",
        help="Reference (parent) scenario id - written as scm:referenceScenario.",
    )
    parser.add_argument(
        "--baseline-scenario",
        help="Root baseline scenario id - written as scm:baselineScenario.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable DEBUG-level logging.",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_argparser()
    args = parser.parse_args(argv)
    _setup_logging(verbose=args.verbose)

    if not RDFLIB_AVAILABLE:
        LOGGER.error("rdflib is required. Install it with: pip install rdflib")
        return 2

    input_path = Path(args.input)
    output_path = Path(args.output)

    if input_path.is_file():
        ttl_path = (
            output_path
            if output_path.suffix == ".ttl"
            else output_path / (input_path.stem + ".ttl")
        )
        stats = convert_yaml_to_ttl(
            input_path,
            ttl_path,
            scenario_code=args.scenario_code,
            scenario_id=args.scenario_id,
            is_baseline=args.baseline,
            target_year=args.target_year,
            weather_year=args.weather_year,
            reference_scenario=args.reference_scenario,
            baseline_scenario=args.baseline_scenario,
        )
        LOGGER.info(stats.summary_line())
        return 0 if stats.error is None else 1

    if not input_path.is_dir():
        LOGGER.error("Input path %s is neither a file nor a directory", input_path)
        return 2

    output_path.mkdir(parents=True, exist_ok=True)
    result = ConversionResult()
    files = list(iter_yaml_files(input_path, args.recursive))
    if not files:
        LOGGER.warning("No YAML files found under %s", input_path)
        return 0

    LOGGER.info(
        "Converting %d YAML file(s) from %s -> %s", len(files), input_path, output_path
    )
    for yaml_file in files:
        ttl_file = derive_output_path(yaml_file, input_path, output_path)
        stats = convert_yaml_to_ttl(
            yaml_file,
            ttl_file,
            scenario_code=args.scenario_code,
            scenario_id=args.scenario_id,
            is_baseline=args.baseline,
            target_year=args.target_year,
            weather_year=args.weather_year,
            reference_scenario=args.reference_scenario,
            baseline_scenario=args.baseline_scenario,
        )
        result.stats.append(stats)
        LOGGER.info(stats.summary_line())

    LOGGER.info(
        "Batch done: %d ok / %d failed, %d triples total",
        result.ok,
        result.failed,
        result.total_triples,
    )
    return 0 if result.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

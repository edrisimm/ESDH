"""
Builds SPARQL INSERT DATA strings for the Fuseki knowledge graph.

Namespaces:
  energy:  http://energy.ethz.ch/schema#   - DLM catalog / provenance layer
  cesdm:   http://www.fen-ethz.ch/ontology/2026/cesdm#  - entity-level content
"""

import re
from typing import Dict, List, Optional

# Namespace IRIs (single source of truth; imported by nl_to_sparql.py)
NS_ENERGY = "http://energy.ethz.ch/schema#"
NS_CESDM = "http://www.fen-ethz.ch/ontology/2026/cesdm#"
NS_DCAT = "http://www.w3.org/ns/dcat#"
NS_PROV = "http://www.w3.org/ns/prov#"
NS_DCTERMS = "http://purl.org/dc/terms/"
NS_XSD = "http://www.w3.org/2001/XMLSchema#"
NS_QUDT = "http://qudt.org/schema/qudt/"
NS_SKOS = "http://www.w3.org/2004/02/skos/core#"

GRAPH_CATALOG = "http://energy.ethz.ch/graph/catalog"
GRAPH_SCENARIO_BASE = "http://energy.ethz.ch/graph/scenario/"

PREFIXES = f"""\
PREFIX rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX owl:     <http://www.w3.org/2002/07/owl#>
PREFIX dcat:    <{NS_DCAT}>
PREFIX prov:    <{NS_PROV}>
PREFIX dcterms: <{NS_DCTERMS}>
PREFIX xsd:     <{NS_XSD}>
PREFIX energy:  <{NS_ENERGY}>
PREFIX cesdm:   <{NS_CESDM}>
PREFIX qudt:    <{NS_QUDT}>
PREFIX skos:    <{NS_SKOS}>
"""

FORMAT_MIME = {
    "json": "application/json",
    "yaml": "application/yaml",
    "hdf5": "application/x-hdf5",
    "csv": "text/csv",
    "datapackage": "application/vnd.datapackage+json",
    "unknown": "application/octet-stream",
}


def _esc(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


# Discovery enrichment: how many entity classes are folded into the human-facing
# title and the generated description. Titles stay short; descriptions can carry
# a few more before they stop being readable.
_MAX_TITLE_CLASSES = 3
_MAX_DESCRIPTION_CLASSES = 5


def _top_entity_classes(entity_counts: Dict[str, int], limit: int) -> List[tuple[str, int]]:
    """Return the `limit` most numerous entity classes as (class_name, count).

    Sorted by descending count, ties broken alphabetically so the output is
    deterministic for a given `entity_counts` — the same upload always yields
    the same title, which keeps catalog diffs meaningful.
    """
    return sorted(entity_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]


# ── Domain metadata vocabulary ───────────────────────────────────────────────
#
# Energy raw data (irradiation series, generation curves, load profiles) needs
# facts the generic catalog had no home for: which carrier, in what units, at
# what resolution, under which licence. Rather than invent predicates, each maps
# onto an existing published vocabulary wherever one exists:
#
#   dcat:temporalResolution   DCAT 3 — xsd:duration, e.g. "PT1H"
#   dcterms:license           DCAT/DC — IRI when a licence URL is given
#   dcterms:spatial           DCAT/DC — spatial coverage
#   dcterms:temporal          DCAT/DC — PeriodOfTime node, dcat:startDate/endDate
#   dcterms:accrualPeriodicity DCAT/DC — update frequency
#   dcterms:publisher         DCAT/DC
#   dcterms:source            DC — upstream record/API the bytes came from
#   dcat:theme                DCAT — subject classification
#   qudt:hasUnit              QUDT — the RDF standard for units of measure
#   energy:energyCarrier      platform-local: no cross-domain standard predicate
#                             for an energy carrier exists, so this stays in the
#                             energy: namespace and mirrors CESDM's EnergyCarrier
#
# Every field is optional. Anything supplied is ALSO emitted as a dcat:keyword
# so free-text discovery keeps working without callers learning the vocabulary.

# field name -> (predicate, xsd datatype or None, also_keyword)
_DCAT_LITERAL_FIELDS: Dict[str, tuple] = {
    "carrier": ("energy:energyCarrier", None, True),
    "unit": ("qudt:hasUnit", None, True),
    "temporal_resolution": ("dcat:temporalResolution", "duration", True),
    "spatial_coverage": ("dcterms:spatial", None, True),
    "accrual_periodicity": ("dcterms:accrualPeriodicity", None, False),
    "publisher": ("dcterms:publisher", None, True),
    "theme": ("dcat:theme", None, True),
    "measurement_type": ("energy:measurementType", None, True),
}

# Fields rendered as IRIs when they look like URLs, literals otherwise.
_DCAT_IRI_FIELDS: Dict[str, str] = {
    "license": "dcterms:license",
    "source": "dcterms:source",
}


class MetadataValidationError(ValueError):
    """Caller-supplied metadata cannot be expressed as RDF.

    Raised rather than dropping the field: an upload that silently discards
    metadata leaves the caller believing the catalog holds facts it does not.
    Routers turn this into HTTP 422.
    """


# Prefixes the catalog declares, parsed from PREFIXES so the allowlist can never
# drift from the block actually prepended to every query.
_DECLARED_PREFIXES = frozenset(
    line.split()[1].rstrip(":")
    for line in PREFIXES.splitlines()
    if line.startswith("PREFIX ")
)

_LOCAL_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")
_FULL_IRI_RE = re.compile(r"^<(https?|urn|doi):[^\s<>\"{}|\\^`]+>$")
_DATATYPE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*:[A-Za-z_][A-Za-z0-9_]*$")


def _iri_or_literal(value: str) -> str:
    """Render a value as an IRI when it is a URL, otherwise as a plain literal.

    Licences and source records are frequently given as URLs (a CC deed, a
    Zenodo DOI); emitting those as IRIs makes them dereferenceable and lets a
    consumer follow them, while free-text values still round-trip as literals.
    """
    text = str(value).strip()
    if text.startswith(("http://", "https://", "urn:", "doi:")):
        return f"<{_esc(text)}>"
    return f'"{_esc(text)}"'


def _resolve_predicate(key: str) -> str:
    """Turn a metadata key into a SPARQL predicate, or reject it.

    Three key forms are accepted, in order of convenience:

      1. a curated alias   -> "carrier"            -> energy:energyCarrier
      2. a CURIE           -> "dcterms:conformsTo" -> used as-is
      3. a full IRI        -> "<http://ex.org/p>"  -> used as-is

    Forms 2 and 3 are what make the catalog open-ended: any predicate from any
    vocabulary can be attached without a code change. They are also the only
    place caller-controlled text reaches a SPARQL predicate position, so both
    are validated strictly — an unknown prefix, a stray space, or a quote is
    rejected rather than escaped, because there is no legitimate predicate that
    needs them.
    """
    key = str(key).strip()

    if key in _DCAT_LITERAL_FIELDS:
        return _DCAT_LITERAL_FIELDS[key][0]
    if key in _DCAT_IRI_FIELDS:
        return _DCAT_IRI_FIELDS[key]

    if key.startswith("<"):
        if not _FULL_IRI_RE.match(key):
            raise MetadataValidationError(
                f"metadata key {key!r} looks like a full IRI but is not a valid one "
                f"(expected '<http://…>')"
            )
        return key

    if ":" in key:
        prefix, _, local = key.partition(":")
        if prefix not in _DECLARED_PREFIXES:
            raise MetadataValidationError(
                f"metadata key {key!r} uses undeclared prefix {prefix!r}. "
                f"Declared: {', '.join(sorted(_DECLARED_PREFIXES))}. "
                f"Use a full IRI in angle brackets for any other vocabulary."
            )
        if not _LOCAL_NAME_RE.match(local):
            raise MetadataValidationError(
                f"metadata key {key!r} has an invalid local name {local!r}"
            )
        return key

    raise MetadataValidationError(
        f"unknown metadata field {key!r}. Use one of the shorthand fields "
        f"({', '.join(sorted(set(_DCAT_LITERAL_FIELDS) | set(_DCAT_IRI_FIELDS)))}), "
        f"a CURIE such as 'dcterms:conformsTo', or a full IRI in angle brackets."
    )


def _render_value(value: object, default_datatype: Optional[str] = None) -> str:
    """Render one metadata value as a SPARQL term.

    Scalars become literals (IRIs when they look like URLs). A mapping gives
    explicit control for the cases a scalar cannot express:

        {"value": 380, "datatype": "xsd:double"}   -> "380"^^xsd:double
        {"iri": "http://example.org/thing"}        -> <http://example.org/thing>
    """
    if isinstance(value, dict):
        if "iri" in value:
            iri = str(value["iri"]).strip()
            if not iri.startswith(("http://", "https://", "urn:", "doi:")):
                raise MetadataValidationError(f"{iri!r} is not a valid IRI value")
            return f"<{_esc(iri)}>"
        if "value" not in value:
            raise MetadataValidationError(
                f"metadata mapping {value!r} needs a 'value' or 'iri' key"
            )
        datatype = value.get("datatype", default_datatype)
        if datatype and not _DATATYPE_RE.match(str(datatype)):
            raise MetadataValidationError(f"invalid datatype {datatype!r}")
        suffix = f"^^{datatype}" if datatype else ""
        return f'"{_esc(value["value"])}"{suffix}'

    if default_datatype:
        return f'"{_esc(value)}"^^xsd:{default_datatype}'
    return _iri_or_literal(value)


def _build_dcat_metadata_triples(dataset_id: str, dcat_metadata: Optional[dict]) -> str:
    """Emit RDF for caller-supplied domain metadata.

    Open-ended by construction: curated shorthand fields cover the common energy
    cases with their standard predicates, while CURIE and full-IRI keys let any
    vocabulary be attached without changing this file. Lists produce one triple
    per item, so multi-valued properties (two themes, three carriers) work.

    Raises MetadataValidationError on anything unrenderable rather than dropping
    it — silent loss is the failure mode this replaced.
    """
    meta = dcat_metadata or {}
    if not meta:
        return ""

    triples = ""

    # temporal_start/end describe a PeriodOfTime node rather than a predicate on
    # the dataset, so they are handled below and skipped in the generic loop.
    start, end = meta.get("temporal_start"), meta.get("temporal_end")
    reserved = {"temporal_start", "temporal_end", "keywords"}

    for key, value in meta.items():
        if key in reserved or value in (None, ""):
            continue
        predicate = _resolve_predicate(key)
        default_dt = _DCAT_LITERAL_FIELDS[key][1] if key in _DCAT_LITERAL_FIELDS else None

        for item in (value if isinstance(value, list) else [value]):
            if item in (None, ""):
                continue
            triples += (
                f"    energy:{dataset_id} {predicate} "
                f"{_render_value(item, default_dt)} .\n"
            )

    if start or end:
        period = f"energy:{dataset_id}_period"
        triples += f"    energy:{dataset_id} dcterms:temporal {period} .\n"
        triples += f"    {period} a dcterms:PeriodOfTime .\n"
        if start:
            triples += f'    {period} dcat:startDate "{_esc(start)}"^^xsd:dateTime .\n'
        if end:
            triples += f'    {period} dcat:endDate "{_esc(end)}"^^xsd:dateTime .\n'

    return triples


def _build_contextual_title(
    filename: str, entity_counts: Dict[str, int], scenario_metadata: Optional[dict]
) -> str:
    """Compose the human-facing dcat:title: filename plus what the file contains.

    The filename is always the first segment, so a human scanning titles still
    recognises the file. The exact filename is additionally stored verbatim as
    `energy:fileName` — that, not this string, is what the uniqueness check
    matches on, so enriching the title here cannot affect the
    (repository, branch, filename) invariant.
    """
    segments: List[str] = [filename]

    top = _top_entity_classes(entity_counts, _MAX_TITLE_CLASSES)
    if top:
        segments.append(", ".join(f"{cls}({count})" for cls, count in top))

    title = " · ".join(segments)

    meta = scenario_metadata or {}
    context = [
        str(meta[key])
        for key in ("geographic_region", "target_year")
        if meta.get(key) not in (None, "")
    ]
    if context:
        title += f" ({'; '.join(context)})"
    return title


def _build_description(
    description: str, entity_counts: Dict[str, int], scenario_metadata: Optional[dict]
) -> str:
    """Return the dcat:description, generating one only when the caller gave none.

    Caller intent always wins: a supplied description is never overwritten, only
    extended with the scenario's geographic region when one is known.
    """
    text = (description or "").strip()

    if not text:
        top = _top_entity_classes(entity_counts, _MAX_DESCRIPTION_CLASSES)
        if top:
            text = "Contains " + ", ".join(f"{count} {cls}" for cls, count in top)

    region = (scenario_metadata or {}).get("geographic_region")
    if region:
        text = f"{text} · " if text else ""
        text += f"geographic region: {region}"
    return text


def _build_keywords(
    entity_counts: Dict[str, int],
    scenario_metadata: Optional[dict],
    fmt: str,
    mime: str,
    dcat_metadata: Optional[dict] = None,
) -> List[str]:
    """Derive dcat:keyword literals from data the catalog already holds.

    Nothing here is hardcoded — every keyword comes from `entity_counts`,
    `scenario_metadata`, or the detected format. Keywords are what make
    free-text discovery work: an LLM-generated query filtering
    `CONTAINS(LCASE(?kw), "hydro")` matches "HydroGenerationUnit" without the
    translator needing to know the CESDM class vocabulary.

    Returns a de-duplicated, order-stable list.
    """
    keywords: List[str] = []

    def _add(value: object) -> None:
        text = str(value).strip()
        if text and text not in keywords:
            keywords.append(text)

    for cls_name in sorted(entity_counts):
        _add(cls_name)

    meta = scenario_metadata or {}

    target_year = meta.get("target_year")
    if target_year not in (None, ""):
        _add(target_year)

    region = meta.get("geographic_region")
    if region:
        # Full region string verbatim, plus each comma-separated token
        # lowercased, so "Switzerland, France" is reachable both as the whole
        # phrase and as "switzerland".
        _add(region)
        for token in str(region).split(","):
            _add(token.strip().lower())

    # Domain metadata doubles as free-text tags: a caller who sets
    # carrier="solar" gets "solar" findable without having to know the
    # energy:energyCarrier predicate exists.
    domain = dcat_metadata or {}
    for field, (_pred, _dt, as_keyword) in _DCAT_LITERAL_FIELDS.items():
        raw = domain.get(field)
        if not as_keyword or raw in (None, ""):
            continue
        # Values may be scalars, lists, or {"value": …} mappings — index the
        # human-readable text of each.
        for item in (raw if isinstance(raw, list) else [raw]):
            text = item.get("value") if isinstance(item, dict) else item
            if text in (None, ""):
                continue
            _add(text)
            _add(str(text).lower())

    # Explicit caller keywords — the one gap that previously forced everything
    # through dcat:description substring matching.
    explicit = domain.get("keywords") or []
    if isinstance(explicit, str):
        explicit = [explicit]
    for keyword in explicit:
        _add(keyword)

    _add(fmt)
    _add(mime)
    return keywords


def build_dataset_sparql(
    *,
    dataset_id: str,
    filename: str,
    owner: str,
    version: str,
    branch: str,
    description: str,
    lakefs_uri: str,
    commit_sha: str,
    fmt: str,
    file_size: int,
    checksum: str,
    validation_status: str,
    validation_warning_count: int,
    entity_counts: Dict[str, int],
    ingested_at: str,
    repository: str,
    scenario_metadata: Optional[dict] = None,
    scenario_ids: Optional[List[str]] = None,
    dcat_metadata: Optional[dict] = None,
    defines_scenario: Optional[str] = None,
) -> str:
    if not repository or not repository.strip():
        raise ValueError("repository must be a non-empty string — the platform is multi-repository native")
    mime = FORMAT_MIME.get(fmt, FORMAT_MIME["unknown"])
    total_entities = sum(entity_counts.values())
    scenario_id = (scenario_metadata or {}).get("scenario_id", "")

    # Discovery enrichment. dcat:title is now a human-facing summary rather than
    # the bare filename, so the exact filename is preserved verbatim under
    # energy:fileName. That predicate — not the title — is what the
    # (repository, branch, filename) uniqueness check in routers/ingress.py
    # matches on, so the key is unchanged; only where it is read from moved.
    contextual_title = _build_contextual_title(filename, entity_counts, scenario_metadata)
    enriched_description = _build_description(description, entity_counts, scenario_metadata)
    keywords = _build_keywords(entity_counts, scenario_metadata, fmt, mime, dcat_metadata)

    catalog_triples = f"""
    energy:{dataset_id} a dcat:Dataset ;
        dcat:title "{_esc(contextual_title)}" ;
        energy:fileName "{_esc(filename)}" ;
        dcterms:identifier "{dataset_id}" ;
        dcat:description "{_esc(enriched_description)}" ;
        dcat:issued "{ingested_at}"^^xsd:dateTime ;
        dcat:modified "{ingested_at}"^^xsd:dateTime ;
        dcat:format "{fmt}" ;
        dcat:conformsTo <{NS_CESDM}> ;
        dcat:version "{_esc(version)}" ;
        prov:wasAttributedTo energy:agent_{_esc(owner)} ;
        prov:generatedAtTime "{ingested_at}"^^xsd:dateTime ;
        energy:storedIn "{_esc(lakefs_uri)}"^^xsd:anyURI ;
        energy:lakefsCommitId "{commit_sha}" ;
        energy:lakefsBranch "{_esc(branch)}" ;
        energy:fileSize "{file_size}"^^xsd:long ;
        energy:checksum "{checksum}" ;
        energy:validationStatus "{validation_status}" ;
        energy:validationWarningCount "{validation_warning_count}"^^xsd:integer ;
        energy:entityCount "{total_entities}"^^xsd:integer ;
        dcat:mediaType "{mime}" .

    energy:agent_{_esc(owner)} a prov:Agent .

    energy:catalog a dcat:Catalog ;
        dcat:dataset energy:{dataset_id} .
"""

    for cls_name in entity_counts:
        catalog_triples += (
            f'    energy:{dataset_id} energy:containsEntityClass "{_esc(cls_name)}" .\n'
        )

    # Standards-aligned domain metadata (carrier, unit, resolution, licence, …).
    # Emitted into the same INSERT DATA block, so the catalog write stays a
    # single atomic statement and the rollback contract is unchanged.
    catalog_triples += _build_dcat_metadata_triples(dataset_id, dcat_metadata)

    # dcat:keyword — DCAT 3 standard predicate, already covered by the dcat:
    # prefix. One triple per derived tag; this is what free-text search matches.
    for keyword in keywords:
        catalog_triples += (
            f'    energy:{dataset_id} dcat:keyword "{_esc(keyword)}" .\n'
        )

    # When explicit scenario_ids are provided they take precedence over the
    # scenario_id auto-extracted from scenario_metadata.  This enables many-to-many
    # dataset↔scenario relationships and order-independent uploads.
    _link_ids: List[str] = scenario_ids if scenario_ids is not None else ([scenario_id] if scenario_id else [])
    for _sid in _link_ids:
        if _sid:
            catalog_triples += (
                f"    energy:{dataset_id} energy:belongsToScenario"
                f" energy:scenario_{_esc(_sid)} .\n"
            )

    # Repository-aware URI schema: every dataset node is stamped with its owning
    # project so cross-project queries can filter by energy:inRepository, and the
    # canonical multi-repo IRI is minted as an owl:sameAs alias of the catalog node.
    # Mark the dataset that *is* a scenario blueprint (as opposed to a companion
    # file merely bound to that scenario). The catalog-backed reference loader
    # keys on this to find a parent when another researcher chains off it.
    if defines_scenario:
        catalog_triples += (
            f'    energy:{dataset_id} energy:definesScenario "{_esc(defines_scenario)}" .\n'
        )

    _repo = _esc(repository)
    catalog_triples += f'    energy:{dataset_id} energy:inRepository "{_repo}" .\n'
    catalog_triples += (
        f"    <http://energy.ethz.ch/resource/repository/{_repo}"
        f"/dataset/{dataset_id}> owl:sameAs energy:{dataset_id} .\n"
    )

    sparql = (
        PREFIXES
        + f"\nINSERT DATA {{\n  GRAPH <{GRAPH_CATALOG}> {{"
        + catalog_triples
        + "  }\n"
    )

    if scenario_metadata and scenario_id:
        sparql += _build_scenario_graph(scenario_id, scenario_metadata, repository)

    sparql += "}\n"
    return sparql


def _build_scenario_graph(scenario_id: str, meta: dict, repository: str) -> str:
    sid = _esc(scenario_id)
    graph_uri = GRAPH_SCENARIO_BASE + scenario_id

    def opt(key: str, predicate: str, datatype: str = "") -> str:
        val = meta.get(key)
        if val is None:
            return ""
        v = _esc(str(val))
        dt = f"^^xsd:{datatype}" if datatype else ""
        return f'        energy:{predicate} "{v}"{dt} ;\n'

    triples = (
        f"    energy:scenario_{sid} a energy:Scenario ;\n"
        + opt("scenario_name", "scenarioName")
        + opt("author", "author")
        + opt("created_at", "createdAt", "dateTime")
        + opt("version", "version")
        + opt("description", "description")
        + opt("main_assumptions", "mainAssumptions")
        + opt("scenario_code", "scenarioCode")
        + opt("scenario_id", "scenarioId")
    )

    # target_year, geographic_region, etc. may be nested under a "system" sub-dict
    # or flat at the top level of scenario_metadata — support both layouts.
    system = meta.get("system") or meta
    triples += (
        opt_from(system, "target_year", "targetYear", "integer")
        + opt_from(system, "system_reference_year", "systemReferenceYear", "integer")
        + opt_from(system, "geographic_region", "geographicRegion")
        + opt_from(system, "spatial_resolution", "spatialResolution")
        + opt_from(system, "temporal_resolution", "temporalResolution")
        + opt_from(system, "weather_year", "weatherYear", "integer")
    )

    ref = meta.get("reference_scenario_id")
    base = meta.get("baseline_scenario_id")
    if ref:
        triples += f"        energy:referenceScenario energy:scenario_{_esc(ref)} ;\n"
    if base:
        triples += f"        energy:baselineScenario energy:scenario_{_esc(base)} ;\n"

    # strip trailing semicolon and close
    triples = triples.rstrip(" ;\n") + " .\n"

    # Self-referential repository stamp on the graph's own IRI — required so
    # inject_repo_filter() (src/knowledge_graph/indexer.py) can scope any query
    # that references this scenario graph directly, by literal IRI or by
    # variable (GRAPH ?sg { ?sg energy:inRepository "{repo}" . ... }).
    triples += f'    <{graph_uri}> energy:inRepository "{_esc(repository)}" .\n'

    return f"\n  GRAPH <{graph_uri}> {{\n{triples}  }}\n"


def opt_from(d: dict, key: str, predicate: str, datatype: str = "") -> str:
    val = d.get(key)
    if val is None:
        return ""
    v = _esc(str(val))
    dt = f"^^xsd:{datatype}" if datatype else ""
    return f'        energy:{predicate} "{v}"{dt} ;\n'


def build_scenario_bind_sparql(dataset_id: str, scenario_ids: List[str]) -> str:
    """Return a SPARQL INSERT DATA that appends energy:belongsToScenario triples.

    One triple is written per scenario ID.  The update is idempotent — re-running
    it against the same dataset/scenario pair is a no-op in SPARQL 1.1.
    Raises ValueError when scenario_ids is empty or contains only blank strings.
    """
    valid_ids = [s for s in scenario_ids if s and s.strip()]
    if not valid_ids:
        raise ValueError("scenario_ids must contain at least one non-empty entry")
    triples = "".join(
        f"    energy:{_esc(dataset_id)} energy:belongsToScenario"
        f" energy:scenario_{_esc(sid)} .\n"
        for sid in valid_ids
    )
    return (
        PREFIXES
        + "\nINSERT DATA {\n"
        + f"  GRAPH <{GRAPH_CATALOG}> {{\n"
        + triples
        + "  }\n}"
    )


def build_scenario_unbind_sparql(dataset_id: str, scenario_id: str) -> str:
    """Return a SPARQL DELETE DATA that removes one energy:belongsToScenario triple.

    Targets exactly the (dataset_id, scenario_id) pair supplied.  No other
    catalog triples, physical LakeFS objects, or scenario graph entries are
    touched.  Raises ValueError when either argument is empty or blank.
    """
    if not dataset_id or not dataset_id.strip():
        raise ValueError("dataset_id must be a non-empty string")
    if not scenario_id or not scenario_id.strip():
        raise ValueError("scenario_id must be a non-empty string")
    return (
        PREFIXES
        + "\nDELETE DATA {\n"
        + f"  GRAPH <{GRAPH_CATALOG}> {{\n"
        + f"    energy:{_esc(dataset_id)} energy:belongsToScenario"
        + f" energy:scenario_{_esc(scenario_id)} .\n"
        + "  }\n}"
    )


def build_repo_aware_uri(repository: str, dataset_id: str) -> str:
    """Return the canonical multi-repo IRI for a dataset."""
    return f"http://energy.ethz.ch/resource/repository/{_esc(repository)}/dataset/{_esc(dataset_id)}"


def build_inrepository_filter(repository: str) -> str:
    """Return a SPARQL triple pattern that filters by repository.

    Intended for injection into WHERE blocks that query the catalog graph.
    """
    return f'?dataset energy:inRepository "{_esc(repository)}" .'


def build_commit_id_update(dataset_id: str, commit_sha: str) -> str:
    return (
        PREFIXES
        + f"""
INSERT DATA {{
  GRAPH <{GRAPH_CATALOG}> {{
    energy:{dataset_id} energy:lakefsCommitId "{commit_sha}" .
  }}
}}
"""
    )


def build_lineage_sparql(
    *,
    dataset_id: str,
    derived_from: list,
    run_id: Optional[str],
    owner: str,
    ingested_at: str,
) -> tuple:
    """Return (sparql_string, activity_id_suffix) for PROV-O lineage triples."""
    activity_id = f"run_{_esc(run_id)}" if run_id else f"run_{dataset_id}"

    triples = ""
    for src_id in derived_from:
        triples += (
            f"    energy:{dataset_id} prov:wasDerivedFrom energy:{_esc(src_id)} .\n"
        )

    triples += f"""
    energy:{activity_id} a prov:Activity ;
        prov:wasAssociatedWith energy:agent_{_esc(owner)} ;
        prov:startedAtTime "{ingested_at}"^^xsd:dateTime .
"""
    for src_id in derived_from:
        triples += f"    energy:{activity_id} prov:used energy:{_esc(src_id)} .\n"

    triples += f"    energy:{dataset_id} prov:wasGeneratedBy energy:{activity_id} .\n"

    sparql = (
        PREFIXES
        + f"\nINSERT DATA {{\n  GRAPH <{GRAPH_CATALOG}> {{\n"
        + triples
        + "  }\n}\n"
    )
    return sparql, activity_id

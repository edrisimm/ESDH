# Architecture and semantics

This document explains the reasoning behind the platform's design: why each layer exists, what problem it solves, and how the pieces relate to each other. It is not a how-to guide; it is background for understanding the platform at a conceptual level.

---

## The Core Problem: Why Not Just a Database?

Energy system network models are not tabular data. A single PyPSA transmission model for Switzerland can be a multi-GB HDF5 file containing thousands of time series per network node. These datasets share three requirements that a relational database handles poorly in combination:

1. **Versioning and reproducibility**: a research result must be pinned to the exact dataset version that produced it. Overwriting a row or appending a column is not enough.
2. **Domain validation**: "this is a valid energy system model" means more than schema integrity. It means the entity types, attribute constraints, and cross-entity relations comply with the CESDM domain model.
3. **Semantic discoverability**: "find all Swiss 2040 scenarios that contain ElectricalBus entities, uploaded after 2025, derived from the 2020 baseline" is a graph traversal, not a SQL join. The relationships between datasets, scenarios, and entity types are a knowledge graph problem.

A traditional database (SQL or document store) forces a choice between these three. The Semantic Lakehouse pattern avoids that choice by separating the concerns into three specialised layers.

---

## The Semantic Lakehouse: Three Layers

```
┌───────────────────────────────────────────────────────────────┐
│          Gateway  (:8080)                                     │
│   validation · coordination · single entry point              │
└──────────┬────────────────────────────────┬───────────────────┘
           │                                │
     ┌─────▼──────┐                  ┌──────▼──────────────┐
     │  LakeFS    │                  │      Fuseki         │
     │  (:8000)   │                  │      (:3030)        │
     │  branches, │                  │  SPARQL endpoint    │
     │  commits,  │                  │  named graphs       │
     │  SHAs      │                  │  DCAT, PROV-O, CIM  │
     └─────┬──────┘                  └─────────────────────┘
           │
     ┌─────▼──────┐
     │   MinIO    │
     │  (:9000)   │
     │  .yaml .h5 │
     │  .json .csv│
     │  .zip      │
     └────────────┘
```

**Layer 1: Object storage (MinIO)**: Stores raw files exactly as uploaded. No parsing, no structure imposed. Files up to several GB land here as binary objects. MinIO is S3-compatible; the gateway never talks to MinIO directly, instead it always goes through LakeFS.

**Layer 2: Version control (LakeFS)**: Wraps MinIO with Git semantics. Every upload becomes a commit on a branch with an immutable SHA. Branches map directly to research scenarios (`scenario_CH_2040_highRE`). The SHA is the reproducibility handle and any result in a paper can be pinned to an exact LakeFS commit. Merging, branching, and comparing work identically to a code repository.

**Layer 3: Knowledge graph (Fuseki)**: Stores only metadata, not file content. It holds the DCAT catalog (what the dataset is), PROV-O provenance (who made it, when, from what), and the CESDM entity class summary (what types of energy system components are inside). Fuseki answers the "find" queries that MinIO and LakeFS cannot.

The **gateway** is the only component that coordinates all three. It is stateless with respect to storage: all durable state lives in LakeFS and Fuseki. Restarting the gateway loses only the in-memory CESDM model cache (which can be re-hydrated from LakeFS on demand).

---

## Multi-Repository Isolation

The platform is multi-repository native: there is no shared default repository. Every research team
or project uses its own LakeFS repository, backed by its own MinIO bucket, so data, branches and
access boundaries are completely isolated. Every gateway call that touches a dataset, the catalog or
search must declare which repository it targets via the `X-CESDH-Repository` header (SDK callers
pass `repository`, and the SDK forwards it). A missing or malformed header is rejected with `422`
before any storage or Fuseki access happens.

Isolation is expressed *semantically* rather than by splitting graphs: all projects share one Fuseki
dataset, and a shared guard rewrites every incoming query - natural language or raw SPARQL - to
restrict each `GRAPH` block to the caller's project before it reaches Fuseki. A query with no
`GRAPH` clause cannot be scoped and is rejected rather than run unscoped.

The full mechanism - the scoped URI schema, the two deliberate cross-project endpoints, and the
two-phase write that keeps LakeFS and Fuseki consistent - is documented in
[Repositories and branches](repositories-and-branches.md) and
[Storage and metadata topology](storage-and-metadata.md).

## Why LakeFS Over Plain S3

Plain S3 buckets support object versioning, but it is per-object and opaque. LakeFS adds:

- **Atomic commits**: a commit either succeeds (all objects visible) or is rolled back. No partial states visible to concurrent readers.
- **Branches**: a team works on `scenario_CH_2040_highRE` without touching `main`. They can compare, diff, and merge exactly as with a code repository.
- **Commit metadata**: the gateway writes structured commit metadata (`dataset_id`, `owner`, `format`, `ingested_at`) alongside the commit message. This provides provenance even without Fuseki.
- **Immutable SHAs**: once committed, a file at a given SHA never changes. This is the correctness guarantee that publication reproducibility requires.

LakeFS presents an S3-compatible API at the same URL as its REST API (`http://localhost:8000`). boto3 with `addressing_style: path` and the LakeFS credentials works transparently.

---

## Why Fuseki and SPARQL Over a Search Index

Keyword search engines (Elasticsearch, OpenSearch) answer "which documents contain the word Switzerland". The research questions this platform needs to answer are graph traversals:

- "Find all datasets in scenario `SC_CH_2040_highRE` that contain `ElectricalBus` entities and were uploaded by someone in team_A after 2025."
- "What is the baseline scenario for dataset `dataset_abc123`, and who uploaded the baseline?"
- "Which scenarios have a weather year of 2012 and a target year after 2035?"

These are joins across a typed property graph. SPARQL 1.1 expresses them naturally. The named graph architecture is also important: all dataset catalog triples live in `<http://energy.ethz.ch/graph/catalog>`, and each scenario's metadata lives in its own named graph `<http://energy.ethz.ch/graph/scenario/{id}>`. This means dropping an entire scenario's metadata is a single `DROP GRAPH` statement: no cascading deletes, no foreign key violations.

---

## How DCAT, PROV-O, and IEC CIM Fit Together

The platform uses three interlocking semantic standards, each serving a distinct purpose.

### DCAT: Data Catalog Vocabulary

`dcat:Dataset` describes **what the dataset is**: its title, format, version, media type, issued date, and distribution URL. This is the discovery layer. A Fuseki query with `?d a dcat:Dataset` will enumerate every dataset the platform knows about, regardless of its energy domain content.

The `dcat:conformsTo <http://www.fen-ethz.ch/ontology/2026/cesdm#>` triple on every dataset signals that the dataset was validated against CESDM, a machine-readable conformance declaration.

### PROV-O: W3C Provenance Ontology

`prov:wasAttributedTo` and `prov:generatedAtTime` describe **who made it and when**. Combined with `energy:lakefsCommitId` (which points to the immutable LakeFS commit) and `energy:checksum` (SHA-256 of the file), the platform provides a complete, cryptographically verifiable audit trail:

> "Dataset `ds_abc123`, uploaded by `agent_alice` at 2026-06-12T10:00:00Z, corresponds to LakeFS commit `a1b2c3...` and has SHA-256 checksum `ef65675e...`."

#### Dataset Derivation and the Activity Model

When a researcher uploads a dataset that was produced by processing or simulating from earlier datasets, they can declare this explicitly using the `derived_from` upload parameter. This writes a full W3C PROV-O Activity-centred lineage record:

```
entity (source dataset)  ─── prov:used ──────────────────┐
                                                          ▼
                                              activity (prov:Activity)
                                                          │
entity (output dataset) ◄─── prov:wasGeneratedBy ────────┘
entity (output dataset) ◄─── prov:wasDerivedFrom ── entity (source dataset)
```

The `prov:wasDerivedFrom` predicate is a direct entity-to-entity shortcut that enables simple "what was this derived from?" queries. The `prov:wasGeneratedBy` / `prov:used` pair provides the full activity-centred model: the Activity node records who ran the computation (`prov:wasAssociatedWith`) and when it started (`prov:startedAtTime`), and links all inputs via `prov:used`.

The Activity IRI follows a deterministic rule: if the caller provides a `run_id`, the IRI suffix is `run_{run_id}`; otherwise it is `run_{dataset_id}`. Providing the same `run_id` across multiple upload calls groups all outputs from a single simulation run under one Activity node, making it straightforward to retrieve all outputs of a run with a single SPARQL query via `?dataset prov:wasGeneratedBy energy:run_{run_id}`.

SPARQL 1.1 property paths make transitive ancestry queries concise. The expression `prov:wasDerivedFrom+` traverses the derivation chain to any depth:

```sparql
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT DISTINCT ?ancestor WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    BIND(energy:dataset_abc123 AS ?dataset)
    ?dataset prov:wasDerivedFrom+ ?ancestor .
  }
}
```

Lineage triples are written after the dataset catalog entry is safely committed to Fuseki. If the lineage write fails, the dataset is still fully registered and the failure is logged as a warning and `lineage_activity_id` is returned as `null` in the upload response. Source IDs passed in `derived_from` are not validated against Fuseki; under the RDF open-world assumption, a dangling reference to a non-existent dataset is valid and will simply return no results in provenance queries until the referenced dataset is also uploaded.

### IEC CIM Alignment (via the `cesdm:` namespace)

The `cesdm:` namespace (`http://www.fen-ethz.ch/ontology/2026/cesdm#`) maps CESDM entity classes to concepts from the IEC Common Information Model, the international standard for power system data exchange. The gateway writes one `energy:containsEntityClass "ElectricalBus"` triple per CESDM class present in an uploaded dataset, using the string form of the class name rather than a CIM IRI directly. A future upgrade can add `rdfs:subClassOf cim:TopologicalNode` to these class IRIs in Fuseki without changing the catalog triple structure.

The three namespaces are kept separate by design: `dcat:` for catalog metadata, `prov:` for provenance, `energy:` for DLM-layer predicates (storage URIs, checksums, validation status), and `cesdm:` for energy domain semantics. They coexist in the same named graph without collision.

---

## Hybrid Semantic Shredding

Beyond the catalog graph, every successful upload also writes into a **per-dataset isolated system graph** at `http://energy.ethz.ch/graph/dataset/{dataset_id}`. The depth of that write is format-dependent based on scale trade-off.

### Full shredding: YAML and JSON

For YAML and JSON files the gateway runs the complete shredding pipeline (`src/ingestion/cesdm_yaml_to_ttl.py`). The file is split at the **`scenario_content` marker** into two semantic layers:

- **Metadata layer**: everything before the marker (scenario code, target year, reference scenario links) is translated with the Scenario Metadata Schema (`scm:` / `fdb:` namespaces) and written to the catalog graph.
- **System graph layer**: everything after the marker (CESDM entities with their attributes, units, and relations) is shredded into the isolated dataset graph. Every `ElectricalBus` with its `nominal_voltage`, every generation unit's `nominal_power_capacity` (recorded on its `*.DispatchView` representation entity), every `EnergyCarrier` with its cost attributes, and every `atNode` topology relation land here as typed RDF triples.

JSON files share the same pipeline: the `detect_envelope()` function handles both the layered envelope (`scenario_metadata` / `scenario_content`) and a bare entity mapping, so JSON exports from the CESDM toolbox work without wrapping. Sub-scenario delta inflation applies to both formats, a delta YAML is inflated against its parent baseline before any triples are written (see [How to Query Sub-Scenarios](../how-to/query-sub-scenarios.md)).

### Stub shredding: CSV, HDF5, DataPackage

For CSV, HDF5, and DataPackage (`.zip`) files only **entity-class membership triples** are written into the dataset graph:

```turtle
cesdm:LOAD_node1  rdf:type        cesdm:DemandUnit .
cesdm:LOAD_node1  fdb:belongsTo   <http://energy.ethz.ch/graph/dataset/dataset_abc123> .
```

No attribute values, units, or relations are stored. Attribute-level shredding of tabular data would produce millions of poorly-typed literals, e.g. an HDF5 time-series grid with 8760 timesteps across thousands of nodes would generate tens of millions of triples with no practical SPARQL query benefit. Entity counts and class names are already present in the catalog graph (via `energy:containsEntityClass`) so heavy-format datasets are fully discoverable by class without attribute triples in the system graph.

### What this means for SPARQL queries

Cross-dataset queries that join the catalog graph to a system graph work identically for all formats: the `BIND(IRI(...))` pattern used in the tutorial applies regardless of shredding depth. The difference is what predicates are available inside `GRAPH <http://energy.ethz.ch/graph/dataset/{id}>`:

| Format | Catalog graph | System graph |
|---|---|---|
| YAML / JSON | DCAT + PROV-O + entity counts | Full entity attributes, units, relations |
| CSV / HDF5 / DataPackage | DCAT + PROV-O + entity counts | `rdf:type` + `fdb:belongsTo` only |

---

## Why CESDM Is an Upstream Validation Gate

The CESDM toolbox (`cesdm_toolbox.py`) is maintained by the Research Center for Energy Networks at ETHZ as an independent upstream artefact. The gateway treats it as read-only:

- The toolbox is copied into the gateway container at build time (`/app/cesdm_toolbox.py`).
- The gateway imports it dynamically via `importlib` and calls only three categories of methods: `import_*()`, `validate()`, and `export_*()`.
- The gateway never modifies the toolbox; schema YAML files are also read-only inside the container (`schemas/` is copied in, not mounted).

This design has three consequences:

1. **CESDM evolves independently.** A new version of the toolbox (new entity types, stricter constraints) requires only updating the file in the container: gateway code does not change.
2. **The validation gate is authoritative.** `model.validate()` returning zero hard errors is the platform's single source of truth for schema compliance. The gateway does not implement its own energy domain rules.
3. **The library is pre-loaded.** The `default_library.yaml` (9 pre-defined `EnergyCarrier` entities, 47 `GeneratorType` entities, plus `StorageType` and `NaturalResource` entries) is imported once at startup via `model.import_library()`. Every per-upload model is a `deepcopy` of this pre-seeded schema model, so library entities are available for relation targets without re-importing per request.

---

## Schema loading and per-request models

Loading and resolving the CESDM schema is expensive, so it happens **once**, at gateway startup:
one fully-initialised `Model` lives in `app.state`, and each upload works on a copy of it that
already has the resolved schema and the pre-loaded library entities.

The one consequence users need to know: **entity-level model state is per-session.** The
`/models/{dataset_id}/…` endpoints operate on an in-memory registry that is empty after a gateway
restart. Files in LakeFS and entries in Fuseki are unaffected - only loaded models are lost.
Implementation detail: [Contributing - internals](../contributing/internals.md#the-deepcopy-pattern).

## The NL-to-SPARQL Safety Model

Natural language queries are routed to a local Ollama instance (`llama3.1:8b` by default, via the OpenAI-compatible API at `http://ollama:11434/v1`) with a system prompt that includes the full RDF schema, namespace prefixes, and four example query/answer pairs. To use OpenAI instead, set `OPENAI_API_KEY` to a real key and clear `LLM_BASE_URL`. The LLM output is extracted from a code block and subjected to a keyword blocklist before execution:

**Blocked keywords:** `INSERT`, `DELETE`, `DROP`, `CLEAR`, `LOAD`, `CREATE`, `COPY`, `MOVE`, `ADD`, `SERVICE`

The `SERVICE` keyword is blocked specifically to prevent SPARQL SSRF (a query that routes to an external SPARQL endpoint controlled by an attacker). All queries are sent to the read-only `/energy-ds/sparql` endpoint, never to `/energy-ds/update`. If no OpenAI key is configured, a keyword-based template matcher provides four hardcoded SPARQL patterns (by owner, by geographic region, by year, by entity class) with a sensible default for unmatched queries.

**Prefix injection**: small local models (e.g. `llama3.1:8b`) frequently omit `PREFIX` declarations from their SPARQL output even when the system prompt provides them. The gateway applies a post-processing step: if the extracted query contains no `PREFIX` lines, the full standard prefix block (`rdf:`, `dcat:`, `prov:`, `dcterms:`, `xsd:`, `energy:`, `cesdm:`) is prepended before the query is sent to Fuseki. This prevents `Unresolved prefixed name` 400 errors from propagating back to the caller as 503s.


---

## Next steps

- [Repositories and branches](repositories-and-branches.md) - the isolation model in practice.
- [Storage and metadata topology](storage-and-metadata.md) - bucket provisioning and write atomicity.
- [Capabilities](capabilities/index.md) - what each layer delivers, at an operational level.
- [RDF vocabulary](../reference/rdf-vocabulary.md) - every predicate the layers above write.
- [Tutorials](../tutorials/index.md) - the architecture applied to real work.

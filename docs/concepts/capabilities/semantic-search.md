# Capability 3: Cross-Dataset Semantic Searching

## What This Capability Provides

The platform exposes the internal structure of uploaded energy models as a queryable knowledge graph. Researchers can ask questions that span many datasets at once (e.g. "find all 2040 scenarios containing offshore wind generators, uploaded to the Swiss network branch, excluding superseded versions") and receive structured, version-pinned results that can be consumed directly by downstream analysis workflows.

---

## The Problem It Solves

A file stored in an object store is opaque. Knowing that `scenario_CH_2040_highRE_v2.yaml` exists tells you nothing about what energy system components are inside it, how it relates to other scenarios, or whether it is the current version. Finding all scenarios that share a structural property, such as all baselines that model a specific geographic region with a target year after 2035, requires either opening every file or maintaining a separate index by hand.

Keyword search engines answer "which files contain this word." The research questions that drive energy system analysis are graph traversals:

- *"Which baselines derived from the 2025 calibration dataset include StorageUnit entities and have a weather year of 2012?"*
- *"Show me the full inflated system model for sub-scenario X, including all entities inherited from its parent baseline."*
- *"What is the audit trail of every dataset that fed into the final published result?"*

These questions join structured entity data, version metadata, and provenance links. SPARQL 1.1 over a named-graph knowledge graph expresses them precisely and efficiently.

---

## How the Platform Delivers This

**Two-tier graph architecture.**
The knowledge graph is divided into two categories of named graphs, both queryable via the same SPARQL endpoint:

- *The catalog graph*: holds discovery and provenance metadata for every dataset: DCAT descriptors, PROV-O attribution, LakeFS branch and commit SHAs, entity class inventories, and validation status. Every dataset regardless of format is represented here.
- *Per-dataset system graphs*: hold the content of each dataset's CESDM system model: the actual entities, their attributes, their physical units, and the relations between them. Each dataset lives in its own isolated named graph, so entities from different scenarios never collide.

A query can freely join across both tiers using the dataset identity as the bridge, pulling version context from the catalog while filtering on entity-level properties from the system graph. The bridge is expressed in SPARQL using a `BIND(IRI(CONCAT(...)))` construct that derives the system graph URI directly from the catalog dataset identifier:

```sparql
# Derive each dataset's isolated system graph URI from its catalog entry
BIND(IRI(CONCAT("http://energy.ethz.ch/graph/dataset/",
                STRAFTER(STR(?dataset), "schema#"))) AS ?systemGraph)
GRAPH ?systemGraph {
  ?node a cesdm:ElectricalBus ;
        cesdm:nominal_voltage ?voltage .
}
```

**Shredding depth by format.**
The depth of representation in the system graph depends on the file format:

- *YAML and JSON* receive full shredding: every entity, attribute, and relation in the CESDM model is translated into RDF triples. The split happens at the `scenario_content` marker in the file structure.
- *CSV, HDF5, and DataPackage ZIP* receive stub shredding: entity-class membership is recorded in the system graph, but attribute values and time-series data are not. The rationale is scale: a single HDF5 time-series grid can contain tens of millions of numerical values that have no meaningful SPARQL query semantics.

**Sub-scenario inflation at the boundary.**
A sub-scenario delta is a compact representation of only the changes relative to a parent baseline. The platform resolves this ambiguity at ingestion, not at query time: the delta is merged against its parent, and the resulting complete system model is what gets stored in the dataset's named graph. Querying a sub-scenario is therefore identical to querying any baseline without any special handling or runtime merge.

This is a deliberate architectural choice. The merge operation requires procedural toolbox logic that cannot be expressed as a SPARQL query over two separate graphs. Materialising the inflated model once at write time means all read paths are simple, fast graph lookups.

**Natural language query translation.**
For users who prefer not to write SPARQL directly, the platform includes a natural language interface backed by a local language model. A plain-English question is translated to SPARQL, prefixes are injected automatically for robustness, and the query is executed against the read-only SPARQL endpoint. A safety blocklist prevents write operations from ever being generated via this path.

```python
import cesdh

# Natural language → SPARQL → Fuseki results, scoped to one project
results = cesdh.search("find all 2030 scenarios with offshore wind", repository="project-alpha", limit=10)

# Direct SPARQL when you need precise control
results = cesdh.sparql(
    "SELECT ?d WHERE { GRAPH <http://energy.ethz.ch/graph/catalog> { ?d a dcat:Dataset } } LIMIT 5",
    repository="project-alpha",
)
```

**Mandatory multi-repository tenant isolation.**
Every research project owns an isolated LakeFS repository, and the knowledge graph mirrors that isolation semantically: a shared repository-scoping guard rewrites every incoming query - natural language or raw SPARQL - to restrict each `GRAPH` block it touches to the caller's project before it ever reaches Fuseki. A query the guard cannot safely scope (no `GRAPH` clause at all) is rejected rather than silently run against the unscoped default graph. This is enforced at the gateway rather than left to application convention - but it is **not
airtight**, and the limitation below is load-bearing if you are relying on it for confidentiality.

**Cross-project catalog aggregation.**
Some questions genuinely span projects ("what has team_A vs. team_B uploaded this quarter?"). Rather than weakening the per-query isolation guarantee to answer them, the platform exposes a separate gateway-level aggregate view: it discovers every provisioned project, runs the identical repository-scoped lookup once per project, and merges the results server-side, stamping each row with its source project. No single query ever crosses a tenant boundary unscoped - the aggregation happens *across* fully-isolated queries, not by relaxing isolation on one query.

See [How to Search with Natural Language](../../how-to/search-with-natural-language.md) for the full guide including Ollama setup, OpenAI fallback, and troubleshooting.

---

## Key Design Patterns

**Version-aware queries by design.** Because every dataset's catalog entry includes the LakeFS branch and commit SHA, queries can be written to scope results to a specific branch, exclude superseded entries, or retrieve the exact version of a model that was active on a given date, without any application-level filtering.

**Graph isolation as a correctness guarantee.** Storing each dataset's system model in its own named graph means a `DROP GRAPH` removes exactly one dataset's content with no risk of cascading side effects. It also means that an incomplete or corrupted write (e.g., a partial sub-scenario delta that was blocked by the baseline-first guardrail) cannot contaminate queries against other datasets.

**Entity counts as a lightweight discovery index.** Even for formats that receive only stub shredding, the catalog graph records the count of each CESDM entity class present in the file. This allows the full dataset population to be filtered by class membership (`"find all datasets containing StorageUnit entities"`) without scanning system graphs that may contain minimal data.

---

> **Go Deeper**
>
> - [Tutorial: CESDM YAML Data Lifecycle](../../tutorials/06-cesdm-lifecycle.md): end-to-end walkthrough of upload-to-query, including cross-dataset version-aware SPARQL and sub-scenario querying.
> - [How to Search with Natural Language](../../how-to/search-with-natural-language.md): SDK usage, Ollama setup, OpenAI fallback, and troubleshooting.
> - [How to Query Sub-Scenarios](../../how-to/query-sub-scenarios.md): the delta-inflation workflow and how to scope queries to inflated system graphs.
> - [Architecture & Semantics: Hybrid Semantic Shredding](../architecture.md#hybrid-semantic-shredding): the full-vs-stub shredding decision and the per-format graph content table.
> - [Architecture & Semantics: Why Fuseki and SPARQL](../architecture.md#why-fuseki-and-sparql-over-a-search-index): why graph traversal over a SPARQL endpoint is the right fit for cross-scenario research queries.
> - [Reference: Storage & Metadata Config](../../reference/configuration.md): named-graph URIs, RDF namespace prefixes, and SPARQL endpoint addresses.
> - [Reference: API & SDK Reference - Catalog Endpoints](../../reference/api.md#catalog-endpoints): the exact routes behind per-project catalog browsing, the cross-project aggregate, and repository discovery.
> - [Architecture & Semantics: Multi-Repository Isolation](../architecture.md#multi-repository-isolation): the tenant-isolation guarantee and how the cross-project aggregate preserves it.


!!! warning "Known limitation: catalog metadata is not fully isolated"
    The guard injects `?dataset energy:inRepository "…"` into catalog `GRAPH` blocks. If your query
    binds its own subject to `?dataset`, that restricts the rows as intended. **If it does not, the
    injected pattern is an unconstrained triple pattern and the surrounding rows are returned
    unfiltered** - a caller can read other projects' dataset titles, branches, `dataset_id`s, owners,
    checksums and LakeFS URIs through `POST /search/sparql`.

    Similarly, a scenario graph URI (`…/graph/scenario/{scenario_id}`) has no repository segment, so
    two projects using the same `scenario_id` share one graph carrying both ownership stamps; the
    self-referential check then passes for either owner and returns the other's triples too.

    **Object bytes remain protected.** `GET /datasets/{id}/resolve` and `/download` perform a hard
    per-dataset repository check and return `404` across a tenant boundary, and LakeFS repositories
    and MinIO buckets are physically separate. The exposure is metadata confidentiality, not data
    access.

    Treat repository scoping as **a correctness boundary that keeps projects from colliding, not a
    security boundary against a determined caller**, until this is closed. See
    [Design history](../../contributing/design-history.md#repository-scoping-is-not-a-security-boundary).

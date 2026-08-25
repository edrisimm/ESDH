# Query sub-scenarios

This guide explains how the platform answers queries against **sub-scenarios**, scenario files that store only a *delta* (the components added, modified, or deleted) relative to a parent reference scenario, and how to query the resulting system model.

## What a sub-scenario is

A baseline scenario YAML carries a full system under `scenario_content`. A sub-scenario instead carries a delta:

```yaml
scenario_metadata:
  scenario_id: sub_DE_2040
  reference_scenario_id: base_NT_2030_WY_2009   # the parent it derives from
scenario_content:
  modified_components:
    ElectricalBus:
      node_ch:
        attributes:
          nominal_voltage: {value: 380.0, unit: kV}
  added_components:
    ElectricalBus:
      node_new:
        attributes:
          - {id: nominal_voltage, value: 220.0, unit: kV}
  # deleted_components: { ... }
```

On its own this delta is not directly queryable, `node_ch` only lists the *changed* attribute, and the unchanged parent entities are absent.

## How the system handles delta inflation

The platform **materializes the full model at ingestion time**, not at query time. During `POST /ingress/upload` (step 7b of the gateway ingestion workflow):

1. The shredding engine splits the file at `scenario_content` and detects the delta keys (`added_components` / `modified_components` / `deleted_components`).
2. `services/scenario_inflation.py` resolves the parent named in `reference_scenario_id` and calls `tools/scenario_manager.py::build_model_from_sub_scenario(reference_scenario, blueprint_path)`. This applies the delta, adding new entities, overriding modified attributes, and dropping deleted ones, to a deep copy of the parent, returning the **full** inflated system model.
3. The inflated model is shredded into the dataset's isolated named graph `http://energy.ethz.ch/graph/dataset/{dataset_id}`.

> **Why ingestion-time, not query-time?** Reads vastly outnumber writes, and the override/delete semantics of a delta cannot be expressed as a single federated SPARQL query over the parent and delta graphs. Inflating once on upload means every subsequent query is a plain graph read. The parent id is retained (`scm:referenceScenario`) so a dataset can always be re-materialized.

### The baseline-first guardrail

The platform treats **baseline scenarios as the source of truth** and a sub-scenario as something that only has meaning *relative to* a baseline. This drives a hard architectural rule enforced during validation:

> A raw sub-scenario delta is **never** injected into Fuseki. It is shredded into a graph only after it has been inflated against its parent baseline.

The reason is graph integrity. A delta on its own describes changes, namely `modified_components`, `deleted_components`, with the parent's entities absent. If that partial fragment were written to a dataset graph, cross-dataset queries would silently return half-built systems: a node showing only its changed attribute, deletions that reference entities that were never present, no way to tell a complete model from a fragment. That is graph corruption, and it is undetectable at query time.

So when a sub-scenario's parent baseline **cannot be resolved** (no reference directory configured via `SCENARIO_BASE_DIR`, or the parent file is missing), the gateway raises `SubScenarioInflationError`, logs a deferral, and **skips** the system-graph write. The upload itself still succeeds since the dataset's catalog entry (DCAT metadata, LakeFS branch and commit) is registered in step 7, but its semantic content is deferred until the baseline is available and the sub-scenario can be re-materialized. Upload a baseline first, then its sub-scenarios.

## Querying the inflated model

Because inflation already happened, a sub-scenario is queried exactly like a baseline: scope the query to its per-dataset system graph. The gateway exposes the correct URI via `resolve_query_graph(dataset_id)`, which returns `http://energy.ethz.ch/graph/dataset/{dataset_id}`.

The recommended way to query from Python is `cesdh.get_system_nodes()`, which returns all entities from the inflated graph as a DataFrame:

```python
import cesdh

did = example_TYNDP_subscenario["dataset_id"]
nodes = cesdh.get_system_nodes(did, "project-alpha")
print(nodes.groupby("entity_class").size())
# ElectricalBus    34
# DemandUnit       12
# ...
```

The result includes **both** `node_new` (added by the delta) and `node_ch` with its overridden attributes, alongside every unchanged entity inherited from the parent - confirming that inflation, not raw delta storage, took place.

> **Why not `list_entities()`?** `list_entities()` loads the original uploaded file into an in-memory CESDM Model. For a sub-scenario that file is a delta (`added_components` / `modified_components` / `deleted_components`), not a complete model, so the entity iterator finds nothing. `get_system_nodes()` queries the Fuseki system graph, which holds the already-inflated model and always returns the full entity set.

**Direct HTTP alternative** (useful for one-off inspection from the terminal):

```bash
curl -s -X POST http://localhost:8080/search/sparql \
  -H 'Content-Type: application/json' \
  -d '{
    "query": "PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#> SELECT ?node ?voltage WHERE { GRAPH <http://energy.ethz.ch/graph/dataset/dataset_ab12cd34ef56> { ?node a cesdm:ElectricalBus ; cesdm:nominal_voltage ?voltage . } }"
  }'
```

## Discovering a sub-scenario and its parent

Two predicates do the work. `energy:definesScenario` marks the dataset that **is** a scenario
blueprint (as opposed to a companion merely bound to it) and lives in the catalog graph;
`energy:referenceScenario` names the parent and lives in that scenario's own named graph. Join them
by deriving the scenario graph IRI from the scenario id:

```sparql
PREFIX energy: <http://energy.ethz.ch/schema#>
SELECT ?dataset ?scenario ?parent WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:definesScenario ?scenario .
  }
  BIND(IRI(CONCAT("http://energy.ethz.ch/graph/scenario/", ?scenario)) AS ?sg)
  GRAPH ?sg {
    ?node energy:referenceScenario ?parentIri .
  }
  BIND(STRAFTER(STR(?parentIri), "scenario_") AS ?parent)
}
ORDER BY ?scenario
```

Output from a real repository holding a two-level chain - note the third row's parent is itself a
sub-scenario:

```text
scenario                            parent                              dataset
baseline_ch_neighbours              baseline_ch_neighbours              dataset_bb56f3048c91
sub_CH_RES_expansion_2030           baseline_ch_neighbours              dataset_b7949c2ab341
sub_CH_storage_sensitivity_2030     sub_CH_RES_expansion_2030           dataset_a8a19241622f
```

A baseline lists itself as its own reference, so `?scenario != ?parent` isolates the derived
scenarios.

> **Use `energy:`, not `scm:`, for parent lookups.** The `scm:` namespace also defines
> `referenceScenario` and `baselineScenario`, and the shredder does now emit them - but only for
> datasets ingested after that was fixed. Anything uploaded earlier has `scm:graphURI` and nothing
> else, so a query over `scm:referenceScenario` silently under-returns on historical data. The
> `energy:` predicates above are populated for every scenario in the catalog and are the reliable
> path. See [RDF vocabulary](../reference/rdf-vocabulary.md#scenario-graph-predicates).

## See also

- [Storage and Metadata Configuration](../reference/configuration.md): the named-graph naming convention and the `energy:lakefsBranch` / `energy:lakefsCommitId` properties that tie each graph to a LakeFS revision.
- [How to Version and Branch](version-and-branch.md): LakeFS branches and scenario versioning.
- [How to Track Lineage](track-lineage.md): PROV-O provenance queries.

# Troubleshooting

Symptom-first diagnosis for a stack that is already running. For setup-stage failures see
[First-run problems](../getting-started/first-run-problems.md). For what a specific status code or
exception means, see the [Error reference](../reference/errors.md).

---

## My SPARQL query returns nothing

The most common failure, and the worst one, because it is silent. Work through these in order.

### 1. Does the predicate exist?

Four predicates that appear in older notes are **not written by the gateway**. A query using one
returns zero rows with no error:

| Not a predicate | Use instead |
|---|---|
| `energy:ingestedAt` | `dcat:issued` |
| `energy:owner` | `prov:wasAttributedTo ?agent` + `BIND(STRAFTER(STR(?agent), "#agent_") AS ?owner)` |
| `energy:version` | `dcat:version` |
| `energy:sha256` | `energy:checksum` |
| `dcterms:title` / `dct:title` | `dcat:title` |

Full list: [RDF vocabulary](../reference/rdf-vocabulary.md).

### 2. Are you filtering on `dcat:title` as if it were the filename?

`dcat:title` is a composed summary - `"topology.yaml · ElectricalBus(3) (Switzerland; 2040)"` - so
`?dataset dcat:title "topology.yaml"` never matches. The verbatim filename is `energy:fileName`.

### 3. Did you declare every prefix?

Apache Jena Fuseki injects no default prefixes. An undeclared prefix is a Fuseki `400`, surfaced as
a gateway `503`.

### 4. Is the attribute on a representation view?

In CESDM V4, operational and physical parameters live on representation entities, not on assets.
`nominal_power_capacity` is on `ThermalGenerationUnit.DispatchView`; flow limits are on
`Interconnector.PowerFlowView`. Join back through `cesdm:representsAsset`:

```sparql
?view a cesdm:ThermalGenerationUnit.DispatchView ;
      cesdm:representsAsset ?unit ;
      cesdm:nominal_power_capacity ?capacity .
```

### 5. Are you querying the right graph?

Catalog metadata is in `http://energy.ethz.ch/graph/catalog`. Model **contents** are in
`http://energy.ethz.ch/graph/dataset/{dataset_id}`. Querying one for the other returns nothing.

### 6. Is the dataset superseded?

Superseded datasets remain in the catalog. If you want only current versions:

```sparql
FILTER NOT EXISTS { ?dataset energy:supersededBy ?successor . }
```

If you are *missing* rows you expect, the opposite may apply - remove the filter.

---

## My query returns each row many times

Your catalog subject is not bound to `?dataset`. The gateway splices
`?dataset energy:inRepository "<your project>"` into every catalog `GRAPH` block; if `?dataset` is
never bound, that pattern is unconstrained - it cross-joins, **and it stops restricting rows to your
project**, so results may include other projects' datasets.

Rename your subject to `?dataset`, or bind a fixed IRI to it:

```sparql
BIND(energy:dataset_abc123 AS ?dataset)
?dataset energy:checksum ?checksum .
```

---

## `400: Query has no GRAPH clause`

A query targeting the default graph carries no repository stamp and cannot be scoped, so it is
rejected rather than run unscoped. Wrap all triple patterns in an explicit `GRAPH` block.

---

## `cesdh.search()` returns nothing useful

### It returned `translation_method: "template"`

The natural-language path fell back to one of four hardcoded keyword patterns. That happens when
the model is unavailable, the call timed out, or the generated SPARQL tripped the safety blocklist.
Check the Ollama container:

```bash
docker logs dlm-ollama-warmup
docker exec dlm-ollama ollama pull llama3.1:8b     # manual fallback
```

### It returned `"llm"` but the results are wrong

Natural-language translation is convenient and non-deterministic. For anything that matters, write
the SPARQL: `cesdh.sparql()` is the reliable path. Inspect what actually ran:

```python
results = cesdh.search("...", repository="project-alpha")
print(results["sparql_executed"])
```

### The first call is very slow

The model was evicted from memory and is cold-loading. The gateway allows up to 120 s; let the first
call complete. Subsequent calls are fast.

---

## My sub-scenario has almost no entities

The delta was never inflated - its parent baseline could not be resolved, so the gateway logged a
`SubScenarioInflationError`, deferred the system-graph write, and still created the catalog entry.

**Fix:** upload the baseline first, then re-upload the sub-scenario. A scenario others will build on
must be **published**, not just referenced locally - see
[Query sub-scenarios](query-sub-scenarios.md#the-baseline-first-guardrail).

### Or: you used `list_entities()`

`list_entities()` loads the original uploaded file into an in-memory model. For a sub-scenario that
file is a delta, so the iterator finds almost nothing. Use `get_system_nodes()`, which queries the
inflated system graph:

```python
nodes = cesdh.get_system_nodes(dataset_id, "project-alpha")
```

---

## My CESDM file skipped validation

It was fingerprinted as Tier 1. Look for this warning in the gateway log:

```text
WARNING  Partial structural match: candidate Tier 2 with 50% confidence (threshold 60%).
```

Pass `force_tier="cesdm"` (or `"scenario"`). See
[Fix a tier misclassification](fix-tier-misclassification.md).

---

## My generic file was rejected for CESDM validation errors

The opposite case: a config containing a key like `nodes` or `carriers` scored above the threshold.
Pass `force_tier="generic"`.

---

## `ModuleNotFoundError: No module named 'yaml'` / `'tables'`

The SDK parses YAML and HDF5 lazily and does not declare either dependency:

```bash
python -m pip install pyyaml      # for download_to_dataframe(file_type="yaml")
python -m pip install tables      # for download_to_dataframe(file_type="hdf5")
```

---

## `download_to_dataframe()` exhausts memory

It reads the whole response body before parsing. For large HDF5 or CSV files, stream to disk and
read selectively instead:

```python
cesdh.download_to_file("dataset_abc123", "./cache.h5", "project-alpha")
```

See [Work with large files](work-with-large-files.md).

---

## The dashboard shows nothing

- **Check the repository selector in the sidebar.** The dashboard is repository-scoped like
  everything else; an empty Catalog tab usually means the wrong project is selected. Choose
  *All Repositories* to confirm data exists somewhere.
- **Check the sidebar Catalog Triples metric.** Zero means Fuseki is reachable but empty.
- **Check the gateway.** The dashboard talks only to `POST /search/sparql`; if the gateway is down,
  every tab is empty.

---

## Everything was working and now the stack is empty

`docker compose down -v` does **not** clear this stack's data - MinIO, LakeFS and Fuseki all use
host bind mounts under `docker/`. If data has genuinely vanished, someone deleted those directories.
The reset procedure is in [Operate the stack](operate-the-stack.md#reset-the-stack-to-an-empty-state).

---

## Next steps

- [Error reference](../reference/errors.md) - every status code and exception.
- [First-run problems](../getting-started/first-run-problems.md) - setup-stage failures.
- [Operate the stack](operate-the-stack.md) - logs, health, reset.

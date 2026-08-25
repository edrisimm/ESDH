# Track data lineage

This guide shows how to use the PROV-O graph stored in Fuseki to answer provenance questions: who uploaded a dataset, when, from which branch, what it contains, and how it relates to other scenarios.

---

## What Is Stored at Upload Time

Every call to `POST /ingress/upload` writes the following provenance triples to the Fuseki catalog graph (`<http://energy.ethz.ch/graph/catalog>`):

| Predicate | Value | Meaning |
|---|---|---|
| `prov:wasAttributedTo` | `energy:agent_{owner}` | Who uploaded the dataset |
| `prov:generatedAtTime` | ISO timestamp | When it was uploaded |
| `energy:lakefsCommitId` | SHA string | Immutable LakeFS version handle |
| `energy:lakefsBranch` | branch name string | Which LakeFS branch |
| `energy:checksum` | SHA-256 hex | File integrity fingerprint |
| `energy:containsEntityClass` | CESDM class name string | One triple per entity class present |
| `energy:validationStatus` | "passed" / "warnings" / "failed" | CESDM gate outcome |
| `energy:fileSize` | bytes (xsd:long) | File size at upload time |
| `prov:wasDerivedFrom` | `energy:{source_dataset_id}` | Each input dataset this was derived from (only when `derived_from` is provided) |
| `prov:wasGeneratedBy` | `energy:run_{run_id}` | The simulation/processing activity that produced it (only when `derived_from` is provided) |

An Activity node (`prov:Activity`) is also written whenever `derived_from` is provided, see [Declaring Dataset Derivation](#declaring-dataset-derivation) below for the full triple pattern.

If `scenario_metadata` was provided, a separate named graph `<http://energy.ethz.ch/graph/scenario/{scenario_id}>` holds additional provenance: `energy:baselineScenario`, `energy:referenceScenario`, `energy:geographicRegion`, `energy:targetYear`, `energy:weatherYear`, etc.

All lineage queries below can be run interactively in the dashboard's **Query Console** tab at <http://localhost:8501>, or via the SDK. The locally-built Fuseki image exposes only a SPARQL API - there is no Fuseki web UI.

---

## Declaring Dataset Derivation

Pass `derived_from` (a JSON array of source `dataset_id` strings) and optionally `run_id` to record that a new dataset was produced from existing ones. The gateway writes full W3C PROV-O triples to the catalog graph.

**Pattern 1: Single-input derivation (no run_id)**

The activity node is automatically named `run_{dataset_id}`.

```python
import cesdh

result = cesdh.upload_raw(
    file_path="outputs/ch_2040_forecast.yaml",
    owner="alice",
    repository="project-alpha",
    description="2040 forecast derived from 2020 baseline",
    derived_from=["dataset_abc123"],
)
print(result["lineage_activity_id"])
# "run_dataset_<new_id>"
```

**Pattern 2: Single run, multiple outputs (with run_id)**

When a simulation produces several output files, pass the same `run_id` to all uploads. All outputs share one `prov:Activity` node (`energy:run_my_sim_001`), making it easy to retrieve the full set of outputs from one simulation run.

```python
run_id = "my_sim_001"
sources = ["dataset_abc123", "dataset_def456"]

result_demand = cesdh.upload_raw(
    file_path="outputs/demand_2040.yaml",
    owner="alice",
    repository="project-alpha",
    derived_from=sources,
    run_id=run_id,
)

result_supply = cesdh.upload_raw(
    file_path="outputs/supply_2040.yaml",
    owner="alice",
    repository="project-alpha",
    derived_from=sources,
    run_id=run_id,
)
# Both responses have lineage_activity_id == "run_my_sim_001"
```

**Pattern 3: curl equivalent**

```bash
curl -X POST http://localhost:8080/ingress/upload \
  -H "X-CESDH-Repository: project-alpha" \
  -F "owner=alice" \
  -F "derived_from=[\"dataset_abc123\",\"dataset_def456\"]" \
  -F "run_id=my_sim_001" \
  -F "file=@outputs/ch_2040_forecast.yaml"
```

If `derived_from` is not provided (or is empty), no lineage triples are written and `lineage_activity_id` is `null` in the response. A lineage write failure does not fail the upload and the dataset is always registered; the failure is logged as a warning.

---

## Querying Derivation Chains

> **Bind your catalog subject to `?dataset`.** The gateway splices
> `?dataset energy:inRepository "<your project>"` into every `GRAPH <…/catalog>` block to enforce
> tenant isolation. If your query never binds `?dataset`, that injected pattern is a free variable
> and cross-joins every dataset in the project - you get each real row back once per dataset. Every
> query on this page therefore names its dataset-typed subject `?dataset`, even when a name like
> `?output` or `?ancestor` would read more naturally.


The PROV-O triples written at upload time support several standard provenance queries.

**Query 1: What were the inputs to dataset X?**

```python
result = cesdh.sparql("""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    energy:dataset_abc123 prov:wasGeneratedBy ?activity .
    ?activity prov:used ?dataset .
    OPTIONAL { ?dataset dcat:title ?title . }
  }
}
""", repository="project-alpha")
```

**Query 2: What outputs were produced from dataset X?**

```python
result = cesdh.sparql("""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset prov:wasDerivedFrom energy:dataset_abc123 ;
             dcat:title ?title ;
             dcat:issued ?issued .
  }
} ORDER BY ?issued
""", repository="project-alpha")
```

**Query 3: Trace all upstream ancestors of dataset X (transitive)**

SPARQL 1.1 property paths traverse the chain in one query using `prov:wasDerivedFrom+`.

```python
result = cesdh.sparql("""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT DISTINCT ?dataset ?title WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    energy:dataset_abc123 prov:wasDerivedFrom+ ?dataset .
    OPTIONAL { ?dataset dcat:title ?title . }
  }
}
""", repository="project-alpha")
```

**Query 4: Find all outputs of a named simulation run**

```python
result = cesdh.sparql("""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset prov:wasGeneratedBy energy:run_my_sim_001 ;
             dcat:title ?title ;
             dcat:issued ?issued .
  }
} ORDER BY ?issued
""", repository="project-alpha")
```

---

## Finding Who Uploaded a Dataset

```python
import cesdh

result = cesdh.sparql("""
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX prov:   <http://www.w3.org/ns/prov#>

SELECT ?agent ?timestamp WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    BIND(energy:dataset_abc123 AS ?dataset)
    ?dataset prov:wasAttributedTo ?agent ;
             prov:generatedAtTime ?timestamp .
  }
}
""", repository="project-alpha")
print(result["results"])
# [{"agent": "http://energy.ethz.ch/schema#agent_alice", "timestamp": "2026-06-12T10:00:00Z"}]
```

---

## Finding All Datasets From a Researcher

Via natural language search (may use LLM or template fallback):

```python
results = cesdh.search("find all datasets uploaded by alice", repository="project-alpha")
print(results["results"])
print(results["translation_method"])   # "llm" or "template"
```

Via direct SPARQL (precise):

```python
result = cesdh.sparql("""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title ?version ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset prov:wasAttributedTo energy:agent_alice ;
             dcat:title ?title ;
             dcat:version ?version ;
             dcat:issued ?issued .
  }
} ORDER BY DESC(?issued)
""", repository="project-alpha")
```

---

## Listing All Datasets Containing a Specific CESDM Entity Class

```python
result = cesdh.sparql("""
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:containsEntityClass "ElectricalBus" ;
             dcat:title ?title .
  }
}
""", repository="project-alpha")
```

---

## Tracing Scenario Ancestry

If datasets were uploaded with `scenario_metadata` including `baseline_scenario_id` and `reference_scenario_id`:

```python
result = cesdh.sparql("""
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?scenario ?baseline ?reference ?region ?targetYear WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    BIND(energy:dataset_abc123 AS ?dataset)
    ?dataset energy:belongsToScenario ?scenario .
  }
  GRAPH ?sg {
    ?scenario energy:baselineScenario ?baseline ;
              energy:referenceScenario ?reference ;
              energy:geographicRegion ?region ;
              energy:targetYear ?targetYear .
  }
}
""", repository="project-alpha")
```

---

## Finding All Datasets Belonging to a Scenario

```python
result = cesdh.sparql("""
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title ?version ?commitId WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:belongsToScenario energy:scenario_SC_CH_2040_highRE ;
             dcat:title ?title ;
             dcat:version ?version ;
             energy:lakefsCommitId ?commitId .
  }
}
""", repository="project-alpha")
```

---

## Verifying File Integrity

Retrieve the SHA-256 checksum that was recorded at upload time:

```python
result = cesdh.sparql("""
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?checksum ?fileSize WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    BIND(energy:dataset_abc123 AS ?dataset)
    ?dataset energy:checksum ?checksum ;
             energy:fileSize ?fileSize .
  }
}
""", repository="project-alpha")
stored_checksum = result["results"][0]["checksum"]
```

Compare against your local file:

```bash
shasum -a 256 local_copy.yaml
```

If they match, the file is byte-for-byte identical to the version stored in LakeFS.

---

## Querying Across All Datasets in a Time Range

```python
result = cesdh.sparql("""
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX xsd:    <http://www.w3.org/2001/XMLSchema#>

SELECT ?dataset ?title ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             dcat:issued ?issued .
    FILTER(?issued >= "2026-01-01T00:00:00Z"^^xsd:dateTime)
  }
} ORDER BY ?issued
""", repository="project-alpha")
```

---

## Getting the LakeFS Commit for Any Dataset

The `energy:lakefsCommitId` triple is the bridge between the Fuseki metadata graph and LakeFS version control:

```python
result = cesdh.sparql("""
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?commitId ?branch WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    BIND(energy:dataset_abc123 AS ?dataset)
    ?dataset energy:lakefsCommitId ?commitId ;
             energy:lakefsBranch ?branch .
  }
}
""", repository="project-alpha")
commit_sha = result["results"][0]["commitId"]
branch = result["results"][0]["branch"]
# Use commit_sha to fetch the exact file from LakeFS
```


---

## Next steps

- [Tutorial: Tracking data lineage](../tutorials/05-lineage.md) - the same patterns, worked end to end.
- [RDF vocabulary - provenance](../reference/rdf-vocabulary.md#provenance-activity-nodes) - the exact triples written.
- [Architecture - PROV-O](../concepts/architecture.md#prov-o-w3c-provenance-ontology) - the activity-centred model.
- [Multi-researcher lineage](../tutorials/09-multi-researcher.md) - governance for handoffs between people.

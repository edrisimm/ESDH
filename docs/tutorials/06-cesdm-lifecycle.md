# The CESDM YAML data lifecycle

In this tutorial you will follow a single CESDM scenario file through its entire life on the platform **programmatically**, using the cesdh package and Pandas DataFrames. You will **upload** it to a versioned branch, **audit** its commit history, **query** its semantic content into a DataFrame, and **interact with sub-scenario deltas** that are transparently inflated into complete models.

By the end you will understand how one upload becomes both a versioned file in LakeFS and a queryable knowledge graph in Fuseki, and how to consume both from a local Python script.

This is a learning-oriented walkthrough, so copy each code snippet, run it, and observe the result before moving on. It assumes the Docker stack is already running (`docker compose up`) and that the gateway is reachable at `http://localhost:8080`.

> **What you will learn**
>
> 1. How to upload and version a dataset programmatically, targeting a specific LakeFS branch.
> 2. How to audit commits, branches, and ingestion metadata via the catalog API.
> 3. How to pull structural graph data into a Pandas DataFrame via SPARQL.
> 4. How sub-scenario deltas are inflated and served as complete, resolved models.

> **Prerequisites**
>
> ```bash
> pip install requests pandas
> ```

All code in this tutorial uses the platform SDK. Initialise the client once per session:

```python
import cesdh
```

---

## Before you begin

Create a small baseline scenario file named `base_demo.yaml`. Note the **`scenario_content` marker** as everything above it is *scenario metadata*, everything below it is the *CESDM system model*.

```yaml
scenario_metadata:
  scenario_id: base_demo_2030
  scenario_code: SC_NT_SY_2030_WY_2009
  target_year: 2030
  weather_year: 2009
scenario_content:                 # ← the shredding marker
  ThermalGenerationUnit:
    gen_ch:
      attributes:
        - {id: name, value: "Gas turbine CH"}
  ThermalGenerationUnit.DispatchView:            # operational attrs live on the dispatch view, not the asset
    gen_dispatch_view.gen_ch:
      relations:
        - {id: representsAsset, target_entity_ids: [gen_ch]}
      attributes:
        - {id: nominal_power_capacity, value: 1000.0, unit: MW}
```

---

## Step 1: Programmatic Uploading & Tracking

Upload the file through the SDK. You target a specific LakeFS branch and supply catalog metadata in the same call:

```python
result = cesdh.upload_raw(
    "base_demo.yaml",
    owner="researcher",
    repository="project-alpha",        # required: this project's dedicated LakeFS repo + MinIO bucket
    branch="main",                    # LakeFS branch to commit to
    description="Demo baseline scenario",
)
print(result)
```

The response contains everything you need for downstream work:

```python
dataset_id = result["dataset_id"]             # e.g. "dataset_ab12cd34ef56"
commit_sha = result["lakefs_commit_id"]       # LakeFS commit hash
lakefs_uri = result["lakefs_uri"]             # lakefs://project-alpha/main/raw/dataset_.../base_demo.yaml
```

### What happens behind the scenes

A single request triggers an ordered pipeline:

1. **Conflict check**: a pre-flight SPARQL `SELECT` enforces the `(repository, branch, filename)` uniqueness key for active datasets. Re-uploading the same filename on the same branch of the same repository returns `409` unless you pass `force=true` - the identical filename and branch name in a different repository never conflicts.
2. **Validation & classification**: the file is parsed into an in-memory CESDM `Model`. Because `base_demo.yaml` carries a complete system under `scenario_content`, it is tagged `scenario_type = "baseline"` and takes the fast path - parsed and indexed directly.
3. **Physical storage**: the bytes are multipart-uploaded to **LakeFS** (backed by **MinIO**) under the structured key `{branch}/raw/{dataset_id}/{filename}`, followed by a semantic commit. For uploads targeting the `main` branch, the platform automatically creates a transient `ingest-{dataset_id}` feature branch, commits there, then merges to `main` and deletes the feature branch. The response returns the `lakefs_uri` (pointing to the final target branch) and the LakeFS **commit SHA**.
4. **Catalog write**: DCAT + PROV-O triples (title, format, owner, checksum, `energy:lakefsBranch`, `energy:lakefsCommitId`, entity counts) are inserted into the catalog graph `http://energy.ethz.ch/graph/catalog`.
5. **Semantic shredding**: the engine splits the YAML at the `scenario_content` marker. Metadata goes to the catalog graph; the CESDM system model is shredded into its own isolated named graph `http://energy.ethz.ch/graph/dataset/{dataset_id}`.

### Branching: experimenting without touching main

To upload the same file to an experimental branch, pass a different `branch`:

```python
result = cesdh.upload_raw(
    "base_demo.yaml",
    owner="researcher",
    repository="project-alpha",
    branch="experiment-v1",              # isolated LakeFS branch
    description="Testing capacity scale-up",
)
```

Both versions coexist, `main` and `experiment-v1` each have their own commit chain and dataset graph. Merge when ready, discard when not.

---

## Step 2: Lifecycle Version Control & Trailing

Every upload writes version-control metadata into the catalog graph. You can audit this programmatically by querying the catalog via the gateway's SPARQL endpoint.

### Listing all datasets on a branch with their commit history

```python
query = """
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
SELECT ?dataset ?title ?branch ?commit ?ingested_at ?owner WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcat:title ?title ;
             energy:lakefsBranch ?branch ;
             energy:lakefsCommitId ?commit ;
             dcat:issued ?ingested_at ;
             prov:wasAttributedTo ?agent .
    FILTER(?branch = "main")
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
    BIND(STRAFTER(STR(?agent), "#agent_") AS ?owner)
  }
}
ORDER BY DESC(?ingested_at)
"""

data = cesdh.sparql(query, repository="project-alpha")
for row in data["results"]:
    print(f"{row['title']:30s}  "
          f"commit={row['commit'][:12]}  "
          f"ingested={row['ingested_at']}")
```

### Auditing a specific dataset

To trace who modified a specific dataset and when, filter by `dataset_id`:

```python
audit_query = f"""
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
SELECT ?commit ?branch ?ingested_at ?owner ?checksum WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    BIND(<http://energy.ethz.ch/schema#{dataset_id}> AS ?dataset)
    ?dataset energy:lakefsCommitId ?commit ;
             energy:lakefsBranch ?branch ;
             dcat:issued ?ingested_at ;
             prov:wasAttributedTo ?agent ;
             energy:checksum ?checksum .
    BIND(STRAFTER(STR(?agent), "#agent_") AS ?owner)
  }}
}}
"""

audit = cesdh.sparql(audit_query, repository="project-alpha")["results"]
print(f"SHA-256:     {audit[0]['checksum']}")
print(f"Commit:      {audit[0]['commit']}")
print(f"Ingested at: {audit[0]['ingested_at']}")
print(f"Owner:       {audit[0]['owner']}")
```

The `commit_sha` pins each result to an exact, reproducible revision of the object store so you can always resolve back to the precise bytes that were uploaded.

---

## Step 3: Querying Content into Pandas DataFrames

The real value of the semantic lakehouse is pulling structural graph data into your local analysis runtime. The gateway's `/search/sparql` endpoint accepts any SPARQL query; the trick is targeting the versioned named graph for your dataset and unpacking the bindings into a DataFrame.

### Cookbook: SPARQL → DataFrame

```python
import pandas as pd

dataset_id = "dataset_ab12cd34ef56"  # from Step 1

query = f"""
PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
SELECT ?unit ?capacity WHERE {{
  GRAPH <http://energy.ethz.ch/graph/dataset/{dataset_id}> {{
    ?view a cesdm:ThermalGenerationUnit.DispatchView ;
          cesdm:representsAsset ?unit ;
          cesdm:nominal_power_capacity ?capacity .
  }}
}}
"""

data = cesdh.sparql(query, repository="project-alpha")
df = pd.DataFrame(data["results"])

print(df)
#            unit  capacity
# 0  ...gen_ch      1000.0
```

`nominal_power_capacity` lives on the `ThermalGenerationUnit.DispatchView` representation entity, not on the `ThermalGenerationUnit` asset itself - `representsAsset` joins the view back to the asset it describes.

### Cross-dataset, version-aware DataFrame

Join the content graph to its version metadata in the catalog as both share the same `dataset_id`. This query asks *"give me the dispatch capacity of every ThermalGenerationUnit from active datasets on branch `main`, with their commit SHA"*:

```python
cross_query = """
PREFIX cesdm:  <http://www.fen-ethz.ch/ontology/2026/cesdm#>
PREFIX energy: <http://energy.ethz.ch/schema#>
SELECT ?dataset ?commit ?unit ?capacity WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:lakefsBranch "main" ;
             energy:lakefsCommitId ?commit .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
  BIND(IRI(CONCAT("http://energy.ethz.ch/graph/dataset/",
                  STRAFTER(STR(?dataset), "schema#"))) AS ?g)
  GRAPH ?g {
    ?view a cesdm:ThermalGenerationUnit.DispatchView ;
          cesdm:representsAsset ?unit ;
          cesdm:nominal_power_capacity ?capacity .
  }
}
"""

data = cesdh.sparql(cross_query, repository="project-alpha")
df = pd.DataFrame(data["results"])

print(df[["dataset", "commit", "unit", "capacity"]])
```

Each row is pinned to a specific LakeFS commit and your analysis is fully reproducible.

---

## Step 4: Delta Handling for Sub-Scenarios

Baselines like `base_demo.yaml` carry a *full* system. A **sub-scenario** is a blueprint that stores only a **delta** and components added, modified, or deleted are relative to a parent. Create `sub_demo.yaml`:

```yaml
scenario_metadata:
  scenario_id: sub_demo_2040
  reference_scenario_id: base_demo_2030   # the parent it derives from
scenario_content:
  modified_components:
    ThermalGenerationUnit.DispatchView:
      gen_dispatch_view.gen_ch:
        attributes:
          nominal_power_capacity: {value: 2500.0, unit: MW}
  added_components:
    ThermalGenerationUnit:
      gen_new:
        attributes:
          - {id: name, value: "Gas turbine CH (new)"}
    ThermalGenerationUnit.DispatchView:
      gen_dispatch_view.gen_new:
        relations:
          - {id: representsAsset, target_entity_ids: [gen_new]}
        attributes:
          - {id: nominal_power_capacity, value: 500.0, unit: MW}
```

### Uploading a sub-scenario

Upload it the same way and the platform detects the delta keys automatically:

```python
sub_result = cesdh.upload_raw(
    "sub_demo.yaml",
    owner="researcher",
    repository="project-alpha",
    branch="main",
    description="Capacity scale-up sub-scenario",
)
sub_dataset_id = sub_result["dataset_id"]
print(f"Sub-scenario dataset: {sub_dataset_id}")
print(f"Scenario type:        {sub_result['scenario_type']}")  # "sub_scenario"
```

### How the platform routes a delta

When the validator detects `added_components` / `modified_components` / `deleted_components`, it classifies the file as `scenario_type = "sub_scenario"` and routes it down a different path:

1. **Resolves the parent** named in `reference_scenario_id`.
2. **Calls `build_model_from_sub_scenario`** and applies the delta to a deep copy of the parent model: adding new entities, overriding modified attributes, and dropping deleted ones.
3. **Shreds the fully inflated model** into the sub-scenario's own dataset graph.

> **Why inflate on upload instead of at query time?** Reads vastly outnumber writes, and the override/delete semantics of a delta cannot be expressed as a single SPARQL query joining a parent graph and a delta graph. Materializing the full model once means every later query is a plain graph read.

> **Baseline-first guardrail:** If the parent baseline cannot be found, the platform raises `SubScenarioInflationError` and defers the semantic content. Always ingest your baseline before its sub-scenarios.

### Querying the inflated sub-scenario into a DataFrame

Because inflation already happened at ingestion, you query a sub-scenario exactly like a baseline:

```python
query = f"""
PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
SELECT ?unit ?capacity WHERE {{
  GRAPH <http://energy.ethz.ch/graph/dataset/{sub_dataset_id}> {{
    ?view a cesdm:ThermalGenerationUnit.DispatchView ;
          cesdm:representsAsset ?unit ;
          cesdm:nominal_power_capacity ?capacity .
  }}
}}
"""

data = cesdh.sparql(query, repository="project-alpha")

df = pd.DataFrame(data["results"])

print(df)
#            unit  capacity
# 0  ...gen_ch      2500.0   ← overridden by delta
# 1  ...gen_new      500.0   ← added by delta
```

The result contains **`gen_new`** (added), **`gen_ch`** with its overridden `2500.0` capacity, **and** every unchanged entity inherited from `base_demo_2030` and proofs that the blueprint was inflated into a complete model.

### Comparing baseline vs. sub-scenario side by side

```python
base_query = f"""
    PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
    SELECT ?unit ?capacity WHERE {{
      GRAPH <http://energy.ethz.ch/graph/dataset/{dataset_id}> {{
        ?view a cesdm:ThermalGenerationUnit.DispatchView ;
              cesdm:representsAsset ?unit ;
              cesdm:nominal_power_capacity ?capacity .
      }}
    }}
"""
base_df = pd.DataFrame(cesdh.sparql(base_query, repository="project-alpha")["results"])
base_df["scenario"] = "baseline"

sub_df = df.copy()
sub_df["scenario"] = "sub_scenario"

comparison = pd.concat([base_df, sub_df], ignore_index=True)
print(comparison.pivot(index="unit", columns="scenario", values="capacity"))
```

---

## What you accomplished

You took a CESDM YAML file through the full data lifecycle entirely from Python:

1. **Uploaded** it to a versioned LakeFS branch via `cesdh.upload_raw()`.
2. **Audited** its commit history, owner, and SHA-256 checksum via `cesdh.sparql()`.
3. **Queried** its semantic content into Pandas DataFrames via `cesdh.sparql()`.
4. **Handled sub-scenario deltas** that are transparently inflated into complete, queryable models.

Every result is pinned to a specific LakeFS commit, so your analysis is fully reproducible.

**Next Steps:**

- [How to Query Sub-Scenarios](../how-to/query-sub-scenarios.md): a focused task reference for the delta-inflation workflow.
- [Storage and Metadata Configuration](../reference/configuration.md): the named-graph naming convention and the version-control properties used above.
- [How to Version and Branch](../how-to/version-and-branch.md): managing scenarios across LakeFS branches.

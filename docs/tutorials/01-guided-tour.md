# Guided tour for energy modellers

A single-sitting walkthrough of all three storage layers, written for people who work daily with
network topologies, dispatch parameter sets and time-series constraint matrices but have never
used a versioned semantic database. Every concept is introduced in modelling vocabulary first.

**Time:** ~45 minutes; each layer stands alone in 10–15 minutes.
**Prerequisites:** the stack is running and the SDK is installed - see
[Getting Started](../getting-started/index.md). No SQL and no graph-database experience required.
**You will end up with:** a scenario uploaded, found by its *contents* rather than its filename,
and traced back to the person and commit that produced it.

---

## Layer 1: Uploading and Retrieving Energy Models (Gateway & MinIO)

**Why this matters:** a single HTTP endpoint that accepts your model files (YAML, JSON, HDF5, CSV), validates them against the CESDM schema before touching any storage, and gives every file an immutable identity, so you can always retrieve exactly the bytes you uploaded, regardless of how many times the model has been revised since.

All operations in Layers 1–3 use the platform SDK. Initialise the client once:

```python
import cesdh
```

### Upload a baseline scenario

```python
result = cesdh.upload_raw(
    "my_baseline_NT_2030.yaml",
    owner="your.name@institution.ch",
    repository="project-alpha",
    branch="main",
)
print(result["dataset_id"])          # e.g. "dataset_a3f8c1..."
print(result["lakefs_commit_id"])    # immutable LakeFS commit hash
```

The gateway will **reject the upload** and populate `validation_hard_errors` in the response if the file references an undefined energy carrier, uses a string where `nominal_power_capacity` expects a float, or violates any other CESDM schema constraint. Warnings are returned alongside a successful upload and do not block storage.

### Search for existing scenarios

Find all currently active scenarios using a natural language query:

```python
results = cesdh.search("baseline Switzerland 2030", repository="project-alpha", limit=10)
for hit in results.get("results", []):
    print(hit["dataset_id"], hit["filename"], hit["scenario_type"])
```

For a direct, deterministic filter use `cesdh.sparql()` as explained in [Layer 2](#layer-2-deep-content-filtering-without-downloading-files-fuseki-sparql).

### Fetch a model back into local memory

Retrieve a specific version as a Pandas DataFrame by `dataset_id`:

```python
df = cesdh.download_to_dataframe(dataset_id, repository="project-alpha")
```

The SDK resolves the LakeFS URI and downloads bytes through the gateway and you never need LakeFS credentials in your analysis scripts.

### Inspect raw storage in MinIO

For low-level inspection of exactly what bytes are stored, open the MinIO console at <http://localhost:9001> (credentials from your `.env`). Files are stored under a structured key hierarchy: `{branch}/raw/{dataset_id}/{filename}`. Generated artefacts follow the same pattern under `transformed/` (RDF shredding output) and `analytics/` (downstream analysis artefacts). Each upload to a new `dataset_id` is a separate object: the same filename can coexist across multiple dataset identifiers, and nothing is ever silently overwritten.

---

## Layer 2: Deep-Content Filtering Without Downloading Files (Fuseki & SPARQL)

**Why this matters:** instead of downloading every scenario file and parsing it locally to find which ones meet a parameter threshold, you query the knowledge graph (which already contains the entity attributes extracted at upload time) and retrieve only the matching dataset identifiers. This is the semantic equivalent of running `grep` across every scenario you have ever uploaded, in milliseconds.

Think of Fuseki as a continuously-updated index of the *contents* of your models, not just their filenames. Every YAML or JSON upload is shredded at the `scenario_content` marker: each entity (electricity node, transformer, storage unit, carrier definition) and its attribute values (capacities, efficiencies, emission intensities, cost parameters) becomes a triple in an isolated named graph for that dataset. You query the graph; you do not download the file.

### Writing your first content filter

Find all datasets where any `Interconnector` has a power-flow limit above 500 MW. Flow limits live on the interconnector's `Interconnector.PowerFlowView` representation entity, linked back to the asset via `representsAsset` - not on the asset itself:

```python
import pandas as pd

query = """
PREFIX cesdm:   <http://www.fen-ethz.ch/ontology/2026/cesdm#>
PREFIX energy:  <http://energy.ethz.ch/schema#>
PREFIX dcterms: <http://purl.org/dc/terms/>
SELECT ?datasetId ?asset ?maxFlow WHERE {
  GRAPH ?g {
    ?view a cesdm:Interconnector.PowerFlowView ;
          cesdm:representsAsset ?asset ;
          cesdm:maximum_power_flow_1_to_2 ?maxFlow .
    FILTER (?maxFlow > 500)
  }
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset dcterms:identifier ?datasetId ;
        energy:lakefsBranch "main" .
    BIND(IRI(CONCAT("http://energy.ethz.ch/graph/dataset/",
                    STRAFTER(STR(?dataset), "schema#"))) AS ?g)
  }
}
ORDER BY DESC(?maxFlow)
"""

data = cesdh.sparql(query, repository="project-alpha")
df = pd.DataFrame(data["results"])
print(df)
```

The `BIND(IRI(CONCAT(...)))` line is the bridge between the catalog graph (which knows which branch a dataset belongs to) and the per-dataset system graph (which holds entity attributes). You do not need to understand how it works to use it as the pattern is fixed and reusable for any entity class. When the attribute you need lives on a representation view rather than the asset itself (true for most operational/physical parameters in V4), join through `representsAsset` as shown above instead of filtering on the asset's own type.

### Practical requirement-elicitation patterns

Below are common research questions expressed as SDK calls. Substitute entity class names and attribute names from the CESDM schema as needed.

**"Which scenarios include offshore wind?"**

```python
data = cesdh.sparql("""
PREFIX rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX cesdm:   <http://www.fen-ethz.ch/ontology/2026/cesdm#>
PREFIX energy:  <http://energy.ethz.ch/schema#>
PREFIX dcterms: <http://purl.org/dc/terms/>
SELECT ?datasetId WHERE {
  GRAPH ?g { ?node a cesdm:WindGenerationUnit ;
                   cesdm:installation_type "offshore" . }
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset dcterms:identifier ?datasetId .
    BIND(IRI(CONCAT("http://energy.ethz.ch/graph/dataset/",
                    STRAFTER(STR(?dataset), "schema#"))) AS ?g)
  }
}""", repository="project-alpha")
```

**"What is the CO₂ emission intensity of every energy carrier in a given scenario?"**

```python
data = cesdh.sparql(f"""
PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
SELECT ?carrier ?intensity WHERE {{
  GRAPH <http://energy.ethz.ch/graph/dataset/{dataset_id}> {{
    ?carrier a cesdm:EnergyCarrier ;
             cesdm:co2_emission_intensity ?intensity .
  }}
}}""", repository="project-alpha")
```

**"Which scenarios were derived from baseline X?"** (provenance chain)

```python
data = cesdh.sparql(f"""
PREFIX prov:    <http://www.w3.org/ns/prov#>
PREFIX energy:  <http://energy.ethz.ch/schema#>
PREFIX dcterms: <http://purl.org/dc/terms/>
SELECT ?derived WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    ?dataset prov:wasDerivedFrom energy:{baseline_id} ;
        dcterms:identifier ?derived .
  }}
}}""", repository="project-alpha")
```

For formats that are not YAML or JSON (HDF5 time-series grids, wide CSV matrices), the knowledge graph holds entity-class membership and counts but not individual attribute values. The data volume at row level is too large to express meaningfully as triples. You can still filter "which datasets contain StorageUnit entities" across all HDF5 archives using the catalog graph alone.

---

## Layer 3: Branching, Committing and Provenance Tracking (LakeFS)

**Why this matters:** the same workflow discipline that software teams use to isolate experimental code changes, but applied to your network topology files and dispatch parameter sets. Every modification to a scenario lives on its own named branch. You can run parallel experiments (different penetration assumptions, different demand projections, different grid expansion candidates) without any risk of overwriting each other's work. Every commit is immutable and carries exactly who uploaded it, when, and what format it was.

### The Git analogy for energy modelling

| Git concept | Energy Systems Data Hub equivalent |
|---|---|
| Repository | Your project's own isolated LakeFS repository (e.g. `project-alpha`) - every research project gets a dedicated one |
| Branch | One named experiment or scenario family (e.g., `study/high-re-2035`) |
| Commit | An upload event: one file, one commit, one immutable SHA |
| Merge | Exporting a finalised scenario branch into analysis: handled outside the platform |
| `git blame` | The PROV-O lineage graph: who uploaded what, and what it was derived from |

The platform does not prevent you from merging branches in LakeFS but in practice, energy modelling workflows version scenarios by branching, not by merging back.

### Creating a branch for a grid experiment

```python
result = cesdh.upload_raw(
    "grid_expansion_candidate_A.yaml",
    owner="your.name@institution.ch",
    repository="project-alpha",
    branch="study-grid-expansion-2035",
    description="Grid expansion candidate A: 500 MW HVDC interconnect added",
)
print(result["dataset_id"], result["lakefs_commit_id"])
```

> **Branch naming:** LakeFS branch names may only contain letters, digits, underscores, and dashes. Forward slashes are not permitted. Use `study-grid-expansion-2035`, not `study/grid-expansion-2035`.

### Sub-scenario deltas: encoding only what changed

Rather than uploading a full duplicated YAML for a sensitivity run that changes three parameters, you can upload a **sub-scenario delta**, a YAML that declares only the modified, added, or deleted components relative to a named parent baseline:

```yaml
scenario_metadata:
  id: sensitivity_high_demand_2035
  reference_scenario: baseline_NT_SY_2030_WY_2009
  description: "High demand projection +15%, all other parameters unchanged"

scenario_content:
  modified_components:
    Demand.DispatchView:
      demand_dispatch_view.node.demand.ch00:
        attributes:
          - id: annual_energy_demand
            value: 62500.0
            unit: GWh
```

At upload time, the platform inflates this delta against its parent baseline, the full merged model is stored in the knowledge graph, not the raw delta. Querying the sub-scenario is identical to querying any full baseline. The original delta file is preserved verbatim in LakeFS.

### Tracing provenance: who changed the grid assumptions and when

Every upload records its owner and timestamp as an immutable LakeFS commit. You can query the full provenance chain via the SDK:

```python
import pandas as pd

data = cesdh.sparql("""
PREFIX energy:  <http://energy.ethz.ch/schema#>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX dcat:    <http://www.w3.org/ns/dcat#>
PREFIX prov:    <http://www.w3.org/ns/prov#>
SELECT ?datasetId ?owner ?uploadedAt ?commitSha WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset dcterms:identifier ?datasetId ;
        prov:wasAttributedTo ?agent ;
        dcat:issued ?uploadedAt ;
        energy:lakefsCommitId ?commitSha ;
        energy:lakefsBranch "study-grid-expansion-2035" .
    BIND(STRAFTER(STR(?agent), "#agent_") AS ?owner)
  }
}
ORDER BY ?uploadedAt
""", repository="project-alpha")
df = pd.DataFrame(data["results"])
print(df)
```

For scenarios derived from a published baseline, the `prov:wasDerivedFrom` link traverses the full ancestry chain: a sub-scenario of a sub-scenario of a calibration baseline can be traced back to the original upload in a single SPARQL property-path query (`prov:wasDerivedFrom+`).
---

## Next steps

- [Tutorial: Data Versioning](04-versioning.md) - the supersession model and the 409 conflict guard in depth.
- [Tutorial: Data Lineage](05-lineage.md) - `derived_from` / `run_id` and multi-hop PROV-O ancestry.
- [Tutorial: The CESDM YAML Lifecycle](06-cesdm-lifecycle.md) - full ingest → shred → query walkthrough including sub-scenario deltas.
- [How to Query Sub-Scenarios](../how-to/query-sub-scenarios.md) - delta-inflation mechanics and system-graph scoping.
- [Concepts: Capabilities](../concepts/capabilities/index.md) - the non-technical summary of what each layer delivers.

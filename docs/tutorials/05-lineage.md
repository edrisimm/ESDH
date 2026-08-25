# Tracking data lineage

This tutorial walks through a realistic research workflow where two input datasets, namely a network topology and a demand forecast, are fed into a simulation that produces two output datasets. You will declare those derivation relationships at upload time, then query the full provenance graph to answer questions such as "what produced this result?" and "which outputs depend on this input?".

**Time**: ~20 minutes
**Prerequisites**: [Getting Started](02-first-cesdm-model.md) tutorial completed; the stack is running and the SDK is installed.

---

## The Scenario

```
topology.yaml  ─┐
                ├─► simulation run ─► dispatch_result.yaml
forecast.yaml  ─┘                 └─► cost_breakdown.yaml
```

Two input datasets feed one simulation run. The run produces two output datasets. All four files are uploaded to the platform. The two outputs carry lineage declarations; the inputs do not as they are the "ground truth" starting points.

---

## Step 1: Prepare the Sample Files

For this tutorial all files can share the same CESDM content. Copy `simple_flat.yaml` into four named files to simulate distinct datasets:

```bash
cp cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_flat.yaml /tmp/topology.yaml
cp cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_flat.yaml /tmp/forecast.yaml
cp cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_flat.yaml /tmp/dispatch_result.yaml
cp cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_flat.yaml /tmp/cost_breakdown.yaml
```

> If you have not yet run `example_simple.py`, do so first as explained in [Getting Started Step 2](02-first-cesdm-model.md#step-2-generate-the-sample-model).

---

## Step 2: Upload the Input Datasets

Inputs carry no lineage declarations. They are the starting points of the derivation chain.

```python
import cesdh

topo = cesdh.upload_raw(
    file_path="/tmp/topology.yaml",
    owner="alice",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040",
    description="Switzerland 2040 network topology",
)
topo_id = topo["dataset_id"]
print(f"Topology:  {topo_id}")
print(f"Lineage:   {topo['lineage_activity_id']}")  # None, no derivation declared
```

```python
forecast = cesdh.upload_raw(
    file_path="/tmp/forecast.yaml",
    owner="alice",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040",
    description="Switzerland 2040 demand forecast",
)
forecast_id = forecast["dataset_id"]
print(f"Forecast:  {forecast_id}")
print(f"Lineage:   {forecast['lineage_activity_id']}")  # None
```

Both datasets are now in LakeFS and catalogued in Fuseki. `lineage_activity_id` is `null` because no `derived_from` was supplied, these files stand alone.

---

## Step 3: Upload the Result Datasets with Lineage Declarations

Pass `derived_from` (the list of source dataset IDs) and a `run_id` that groups both outputs under the same `prov:Activity` node.

```python
dispatch = cesdh.upload_raw(
    file_path="/tmp/dispatch_result.yaml",
    owner="alice",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040",
    description="Dispatch optimisation result for CH 2040",
    derived_from=[topo_id, forecast_id],
    run_id="sim_CH_2040_run1",
)
dispatch_id = dispatch["dataset_id"]
print(f"Dispatch:  {dispatch_id}")
print(f"Activity:  {dispatch['lineage_activity_id']}")  # "run_sim_CH_2040_run1"
```

```python
costs = cesdh.upload_raw(
    file_path="/tmp/cost_breakdown.yaml",
    owner="alice",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040",
    description="Cost breakdown for CH 2040 dispatch",
    derived_from=[topo_id, forecast_id],
    run_id="sim_CH_2040_run1",          # same run_id, same Activity node
)
costs_id = costs["dataset_id"]
print(f"Costs:     {costs_id}")
print(f"Activity:  {costs['lineage_activity_id']}")  # "run_sim_CH_2040_run1", same
```

**Milestone**: Both responses show `lineage_activity_id: "run_sim_CH_2040_run1"`. The same `prov:Activity` node now has `prov:used` edges to both inputs and `prov:wasGeneratedBy` edges from both outputs. The `run_id` is the link that groups them.

The triples written to Fuseki for `dispatch_result.yaml` look like this (shortened IRIs):

```
energy:dispatch_id   prov:wasDerivedFrom      energy:topo_id
energy:dispatch_id   prov:wasDerivedFrom      energy:forecast_id
energy:dispatch_id   prov:wasGeneratedBy      energy:run_sim_CH_2040_run1

energy:run_sim_CH_2040_run1  a                        prov:Activity
energy:run_sim_CH_2040_run1  prov:wasAssociatedWith   energy:agent_alice
energy:run_sim_CH_2040_run1  prov:startedAtTime       "2026-06-16T..."^^xsd:dateTime
energy:run_sim_CH_2040_run1  prov:used                energy:topo_id
energy:run_sim_CH_2040_run1  prov:used                energy:forecast_id
```

---

## Step 4: Query - What Produced This Result?

Use the activity-centred pattern and traverse `wasGeneratedBy` then `used` to reach the inputs:

```python
q = cesdh.sparql(f"""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?filename ?description WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    energy:{dispatch_id} prov:wasGeneratedBy ?activity .
    ?activity prov:used ?dataset .
    ?dataset dcat:title ?filename ;
             dcat:description ?description .
  }}
}}
""", repository="project-alpha")
for row in q["results"]:
    print(row["filename"], ": ", row["description"])
# topology.yaml    :  Switzerland 2040 network topology
# forecast.yaml    :  Switzerland 2040 demand forecast
```

You can also use the direct shortcut `prov:wasDerivedFrom` when you only need the input IRIs and do not need Activity-level metadata:

```python
q = cesdh.sparql(f"""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    energy:{dispatch_id} prov:wasDerivedFrom ?dataset .
  }}
}}
""", repository="project-alpha")
```

---

## Step 5: Query - Which Outputs Used This Input?

Reverse the direction and find everything that has a `prov:wasDerivedFrom` edge pointing to the topology:

```python
q = cesdh.sparql(f"""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?filename WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    ?dataset prov:wasDerivedFrom energy:{topo_id} ;
            dcat:title ?filename .
  }}
}}
""", repository="project-alpha")
for row in q["results"]:
    print(row["filename"], "←", row["output"].split("#")[-1])
# dispatch_result.yaml ← dataset_...
# cost_breakdown.yaml  ← dataset_...
```

---

## Step 6: Query - All Outputs From a Simulation Run

When a run produces many outputs, retrieve them all by activity:

```python
q = cesdh.sparql("""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?filename WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset prov:wasGeneratedBy energy:run_sim_CH_2040_run1 ;
            dcat:title ?filename .
  }
}
""", repository="project-alpha")
for row in q["results"]:
    print(row["filename"])
# dispatch_result.yaml
# cost_breakdown.yaml
```

---

## Step 7:  Transitive Ancestry

If your results are themselves inputs to a further simulation, the derivation chain can span multiple hops. SPARQL 1.1 property paths traverse the chain to any depth in one query using `prov:wasDerivedFrom+` (one or more hops) or `prov:wasDerivedFrom*` (zero or more):

```python
q = cesdh.sparql(f"""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT DISTINCT ?dataset ?filename WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    energy:{dispatch_id} prov:wasDerivedFrom+ ?dataset .
    ?dataset dcat:title ?filename .
  }}
}}
""", repository="project-alpha")
for row in q["results"]:
    print(row["filename"], ": ", row["ancestor"].split("#")[-1])
# topology.yaml  :  dataset_...
# forecast.yaml  :  dataset_...
```

This query returns all datasets that contributed to `dispatch_id`, directly or transitively. Add more uploads with `derived_from=[dispatch_id]` and re-run to see the chain extend.

---

## Step 8: Interactive Lineage in the Dashboard

All lineage queries above can also be run interactively in the dashboard SPARQL console:

1. Open **http://localhost:8501**
2. Open the **Query Console** tab (rightmost in the tab bar)
3. Paste any of the queries above (replacing the dataset ID placeholders) and click **Run Query**

The console returns the raw SPARQL bindings as a table. It is the same path as `cesdh.sparql()` and both route through `POST /search/sparql` on the gateway.

---

## What You've Learned

- `derived_from` at upload time writes `prov:wasDerivedFrom`, `prov:wasGeneratedBy`, and `prov:used` triples to the catalog graph
- `run_id` groups multiple outputs from one simulation under the same `prov:Activity` node. Without it, each output gets its own auto-named activity
- `lineage_activity_id` in the upload response is the IRI suffix of the activity node (`null` if no lineage was declared)
- Lineage failure is non-fatal: the dataset is always registered; a warning is logged if the Fuseki write fails
- Three query shapes: inputs of a result (via activity), outputs from an input (reverse `wasDerivedFrom`), transitive ancestry (`wasDerivedFrom+`)
- All prefixes (`prov:`, `dcat:`, `energy:`, `dcterms:`, `rdf:`, etc.) must be declared explicitly in every query - Apache Jena Fuseki never injects default prefixes.

---

## Next Steps

- Declare derivation between scenario versions: see [How to Manage Datasets](../how-to/manage-datasets.md)
- Understand the full PROV-O model: see [Architecture and Semantics](../concepts/architecture.md#prov-o-w3c-provenance-ontology)
- Learn all lineage query patterns: see [How to Track Lineage](../how-to/track-lineage.md)
- Try the versioning companion tutorial: see [Tutorial: Dataset Versioning](04-versioning.md)

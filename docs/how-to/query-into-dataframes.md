# Query into DataFrames

Every dataset you upload is indexed into a searchable knowledge graph. This page shows you how to pull that data directly into Pandas through different socalled recipes: copy the snippets and paste them into your script or notebook. Do not hesitate to modify them to adapt to your needs. [Recipe 5](#recipe-5-natural-language-search) allows you to work with natural language to query the data lake.

---

## Setup

```python
import pandas as pd
import cesdh
```

---

## Recipe 1: List all datasets on a branch

```python
data = cesdh.sparql("""
    PREFIX dcat:   <http://www.w3.org/ns/dcat#>
    PREFIX prov:   <http://www.w3.org/ns/prov#>
    PREFIX energy: <http://energy.ethz.ch/schema#>
    SELECT ?dataset_id ?title ?owner ?ingested_at WHERE {
      GRAPH <http://energy.ethz.ch/graph/catalog> {
        ?dataset a dcat:Dataset ;
            dcat:title ?title ;
            prov:wasAttributedTo ?agent ;
            dcat:issued ?ingested_at ;
            energy:lakefsBranch "main" .
        FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
        BIND(STRAFTER(STR(?dataset), "#") AS ?dataset_id)
        BIND(STRAFTER(STR(?agent), "#agent_") AS ?owner)
      }
    }
    ORDER BY DESC(?ingested_at)
""", repository="project-alpha")

df = pd.DataFrame(data["results"])
print(df)
```

---

## Recipe 2: Get all entities from a specific dataset

Replace `dataset_ab12cd34ef56` with your actual dataset ID from Recipe 1.

```python
dataset_id = "dataset_ab12cd34ef56"

data = cesdh.sparql(f"""
    PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
    SELECT ?entity ?class WHERE {{
      GRAPH <http://energy.ethz.ch/graph/dataset/{dataset_id}> {{
        ?entity a ?class .
      }}
    }}
""", repository="project-alpha")

df = pd.DataFrame(data["results"])
print(f"{len(df)} entities found")
print(df.head(20))
```

---

## Recipe 3: Get a specific attribute across all nodes

Pull the `nominal_power_capacity` for every thermal generator. Operational attributes like this live on the generation unit's `ThermalGenerationUnit.DispatchView` representation entity, not on the asset itself:

```python
dataset_id = "dataset_ab12cd34ef56"

data = cesdh.sparql(f"""
    PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
    SELECT ?unit ?capacity WHERE {{
      GRAPH <http://energy.ethz.ch/graph/dataset/{dataset_id}> {{
        ?unit a cesdm:ThermalGenerationUnit.DispatchView ;
              cesdm:nominal_power_capacity ?capacity .
      }}
    }}
""", repository="project-alpha")

df = pd.DataFrame(data["results"])
df["capacity"] = pd.to_numeric(df["capacity"])
print(df.describe())
```

---

## Recipe 4: Compare two scenarios side by side

```python
baseline_id = "dataset_aaa111bbb222"
experiment_id = "dataset_ccc333ddd444"

def get_capacities(ds_id, label):
    data = cesdh.sparql(f"""
        PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
        SELECT ?unit ?capacity WHERE {{
          GRAPH <http://energy.ethz.ch/graph/dataset/{ds_id}> {{
            ?unit a cesdm:ThermalGenerationUnit.DispatchView ;
                  cesdm:nominal_power_capacity ?capacity .
          }}
        }}
    """, repository="project-alpha")
    df = pd.DataFrame(data["results"])
    df["capacity"] = pd.to_numeric(df["capacity"])
    df["scenario"] = label
    return df

comparison = pd.concat([
    get_capacities(baseline_id, "baseline"),
    get_capacities(experiment_id, "experiment"),
])
print(comparison.pivot(index="unit", columns="scenario", values="capacity"))
```

---

## Recipe 5: Natural language search

If you do not want to write queries manually:

```python
results = cesdh.search("electricity nodes with high capacity", repository="project-alpha")
for hit in results.get("results", []):
    print(hit)
```

The platform translates your text into a structured query automatically.

---

## High-level query helpers

For the most common queries you do not need to write SPARQL at all. Three built-in helpers return ready-to-use DataFrames directly:

**List every scenario with its metadata:**

```python
df = cesdh.scenario_summary("project-alpha")
df.head()
# scenario_id | target_year | geographic_region | owner | dataset_count | ...
```

Group by owner to see who uploaded what:

```python
df.groupby("owner")["dataset_count"].sum()
```

**Inspect all entities in a dataset (works for sub-scenarios too):**

```python
nodes = cesdh.get_system_nodes("dataset_ab12cd34ef56", "project-alpha")
nodes.head()
# entity_id | entity_class | name

# Count entities by class
nodes.groupby("entity_class").size().sort_values(ascending=False)
```

> `list_entities()` loads from the original file and returns empty for sub-scenarios (delta format). `get_system_nodes()` queries the inflated Fuseki graph and always returns the full set.

**Compare attribute values across two datasets (e.g. baseline vs sub-scenario):**

```python
base_attrs = cesdh.get_entity_attributes(baseline_did, "project-alpha", entity_class="Demand.DispatchView")
sub_attrs  = cesdh.get_entity_attributes(sub_did,      "project-alpha", entity_class="Demand.DispatchView")

# Find entities whose annual_energy_demand changed
diff = (
    base_attrs.query("attribute == 'annual_energy_demand'")
    .merge(
        sub_attrs.query("attribute == 'annual_energy_demand'"),
        on="entity_id", suffixes=("_base", "_sub"),
    )
    .query("value_base != value_sub")
    [["entity_id", "value_base", "value_sub"]]
)
print(diff)
```

Omit `entity_class` to retrieve all classes. The long format (one row per entity × attribute) makes it easy to pivot, filter, or feed into any Pandas aggregation.

**Trace the full scenario hierarchy (baseline + all derived sub-scenarios):**

```python
lineage = cesdh.get_scenario_lineage("baseline_SC_NT_SY_2030_WY_2009", "project-alpha")
lineage[["dataset_id", "title", "scenario_id", "parent_scenario_id"]]
# scenario_id        : which scenario the dataset belongs to
# parent_scenario_id : None for baseline datasets; the baseline scenario ID for sub-scenario datasets
# parent_dataset_id  : PROV-O dataset derivation, only populated when derived_from= was passed to upload_raw()
```

All three raise `cesdh.CesDHQueryError` on gateway or SPARQL failures, so you catch it when you need graceful error handling:

```python
from cesdh import CesDHQueryError

try:
    nodes = cesdh.get_system_nodes(did, "project-alpha")
except CesDHQueryError as e:
    print(f"Query failed: {e}")
```

---

## The pattern to remember

Every query follows the same three steps:

1. **Send** a query string via `cesdh.sparql(query, repository)`
2. **Unpack** the results into a DataFrame:
   ```python
   df = pd.DataFrame(data["results"])
   ```
3. **Analyze** with standard Pandas

`cesdh.sparql()` returns `{"results": [...], "result_count": N}` where `results` is already a flat list of `{"column": "value"}` string dicts, there is no `["bindings"]` unwrap needed.

---

**Need more?** See the [full CESDM lifecycle tutorial](../tutorials/06-cesdm-lifecycle.md) for advanced patterns like sub-scenario deltas and version-aware cross-dataset queries.

---

## Next steps

- [RDF vocabulary](../reference/rdf-vocabulary.md) - every predicate available to these queries.
- [SDK reference - DataFrame helpers](../reference/sdk.md#dataframe-helpers) - the no-SPARQL shortcuts.
- [Tutorial: The CESDM YAML lifecycle](../tutorials/06-cesdm-lifecycle.md) - sub-scenario deltas and version-aware cross-dataset queries.
- [Troubleshooting](troubleshooting.md) - when a query returns nothing.

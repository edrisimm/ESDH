# Browse the catalog

The **Catalog** tab in the Energy Systems Data Hub Dashboard lets you discover, filter, and load any dataset  without writing a single SPARQL query or knowing a dataset ID in advance.

---

## Opening the Catalog

1. Open the dashboard at [http://localhost:8501](http://localhost:8501)
2. Click the **Catalog** tab (the first tab, leftmost in the tab bar)

The catalog loads automatically from the gateway, scoped to the project (repository) selected in the sidebar. The page shows a filter panel on the left and dataset results on the right.

---

## Choosing a Repository

Every project has its own isolated LakeFS repository, so the Catalog tab always operates against exactly one repository at a time - **except** for the "All Repositories" option described below.

- The sidebar's **Project** selector sets the default repository for the whole dashboard session.
- The Catalog tab's own repository dropdown lets you browse a *different* project without changing the sidebar selection, or pick **All Repositories** to merge results across every provisioned project.
- The dropdown is populated from `GET /repositories`, which lists every LakeFS repository the platform has provisioned so far - there is no need to know project names in advance.
- Selecting **All Repositories** switches the tab to the gateway's cross-project catalog aggregate: it runs the same filtered query once per repository and merges the results, adding a **Repository** column to the results table so you can tell datasets from different projects apart. This is a read-only, additive view - it never weakens the per-repository isolation that every other call on the platform enforces.

---

## Using the Filters

| Filter | What it does |
|---|---|
| **Branch** | Limits results to a specific data branch (e.g. `main`, `team-a-2030`) |
| **Format** | Filters by file type: `yaml`, `json`, `csv`, `hdf5`, `datapackage` |
| **Entity class** | Shows only datasets that contain a specific CESDM model type (e.g. `ElectricalBus`, `StorageUnit`) |
| **Max results** | Sets the page size (default: 100, max: 500) |

Filters are independent, so combine any of them. Click **Apply filters** to run the query. Filters apply per-repository even when **All Repositories** is selected - each project's slice is filtered before the results are merged.

To clear all filters and start fresh, click **Reset**.

---

## Selecting a Dataset and Getting the SDK Snippet

Once the results table appears, click any row to select a dataset. A ready-to-run Python snippet appears below the table:

```python
import cesdh

df = cesdh.download_to_dataframe("dataset_abc123", repository="project-alpha")
df.head()
```

Copy this snippet into a Jupyter notebook or script. The `download_to_dataframe()` call:
- Resolves the dataset's location from the metadata graph
- Downloads the file from LakeFS through the gateway (no direct S3 credentials needed)
- Returns a pandas `DataFrame` ready for analysis

---

## Understanding the Result Columns

| Column | Meaning |
|---|---|
| **Dataset ID** | Unique identifier. Use this in `cesdh.download_to_dataframe()` |
| **Title** | The original filename as uploaded |
| **Format** | File type (yaml, csv, hdf5, etc.) |
| **Branch** | The LakeFS branch where the file is stored |
| **Owner** | The user who uploaded the dataset |
| **Uploaded** | ISO-8601 upload timestamp |
| **Validation** | Whether the CESDM schema check passed |
| **Size (KB)** | Approximate file size |
| **Repository** | Which project the dataset belongs to. Only shown when **All Repositories** is selected - a single-repository view omits it since every row already shares the selected project |

---

## Using the SDK Directly

If you already know what you're looking for, the SDK catalog methods let you browse programmatically from any Python environment. Every one of them is scoped to a single project, so `repository` is a required argument - there is no SDK equivalent of the dashboard's "All Repositories" merge (that cross-project view is gateway/dashboard-only today):

```python
import cesdh

repository = "project-alpha"

# List all branches in this project
cesdh.list_branches(repository)

# Find datasets on the main branch that contain ElectricalBus models
datasets = cesdh.list_datasets(repository, branch="main", entity_class="ElectricalBus")

# Load the first result
df = cesdh.download_to_dataframe(datasets[0]["dataset_id"], repository=repository)
```

All four browsing methods are available:

| Method | Returns |
|---|---|
| `cesdh.list_branches(repository)` | All branches with dataset counts |
| `cesdh.list_scenarios(repository)` | All scenarios with year, region, and resolution metadata |
| `cesdh.list_datasets(repository, branch, format, entity_class, scenario, limit)` | Faceted dataset listing |
| `cesdh.list_entity_classes(repository)` | All CESDM entity classes present in the catalog |

To discover which project names exist before picking one, call `GET /repositories` directly (there is no `cesdh` wrapper for this discovery-only, cross-project endpoint):

```python
import requests

repos = requests.get("http://localhost:8080/repositories").json()
```

---

## Need More Control?

For advanced queries, which require filtering by date range, combining multiple entity classes, or joining with lineage data, use the **Query Console** tab to write SPARQL directly, or see the [API & SDK reference](../reference/api.md) for the full catalog endpoint documentation.


---

## Next steps

- [Query into DataFrames](query-into-dataframes.md) - when the filters are not enough.
- [SDK reference](../reference/sdk.md#list_branches-list_scenarios-list_datasets-list_entity_classes) - exact signatures for the catalog methods.
- [Gateway API - catalog endpoints](../reference/api.md#catalog-endpoints) - the routes behind the tab.
- [Repositories and branches](../concepts/repositories-and-branches.md) - why the repository picker exists.

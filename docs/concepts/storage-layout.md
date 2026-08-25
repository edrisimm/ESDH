# Storage layout: where your data lives

When you upload a file, the platform stores it in a structured, version-controlled data lake. This page explains the layout so you know where to find things and how to work safely with branches.

---

## The three folders

Every branch in the data lake has three folders:

| Folder | What is in it | Who writes to it |
|--------|---------------|------------------|
| **`raw/`** | Your original uploaded files, exactly as you sent them | The platform, on every `cesdh.upload_raw()` call |
| **`transformed/`** | Processed outputs, the structured data extracted from your files | The platform, automatically after validation |
| **`analytics/`** | Final reports, aggregated metrics, or exported DataFrames | You or your analysis scripts (future) |

**You do not need to manage these folders.** The platform routes files automatically. This layout exists so that raw source data is always preserved and never mixed with derived outputs.

---

## Branches: safe experimentation

A **branch** is like a separate workspace. The platform has a `main` branch that holds the team's validated and approved data.

- **When you upload to `main`**, the platform automatically creates a temporary working branch, validates your data there, and merges it to `main` only if everything passes. You cannot accidentally corrupt the main dataset.
- **When you upload to a named branch** (e.g., `experiment-v1`), your data stays isolated until you or someone else from the team decide to merge it.

### Uploading to a specific branch

```python
result = cesdh.upload_raw(
    "sensitivity_run.yaml",
    owner="your-name",
    repository="project-alpha",
    branch="experiment-v1",
    description="Testing 20% capacity increase",
)
```

### What this means for you

- **You cannot break `main`** since branch isolation is enforced by the platform.
- **Your experiments are private** until explicitly merged.
- **Every upload is tracked** and you can always find out what version of what file produced a given result.

---

## Finding your data

To see what datasets exist on a branch:

```python
import pandas as pd

query = """
    PREFIX dcat:   <http://www.w3.org/ns/dcat#>
    PREFIX prov:   <http://www.w3.org/ns/prov#>
    PREFIX energy: <http://energy.ethz.ch/schema#>
    SELECT ?title ?owner ?ingested_at WHERE {
      GRAPH <http://energy.ethz.ch/graph/catalog> {
        ?dataset a dcat:Dataset ;
            dcat:title ?title ;
            prov:wasAttributedTo ?agent ;
            dcat:issued ?ingested_at ;
            energy:lakefsBranch "main" .
        FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
        BIND(STRAFTER(STR(?agent), "#agent_") AS ?owner)
      }
    }
    ORDER BY DESC(?ingested_at)
"""

data = cesdh.sparql(query, repository="project-alpha")
df = pd.DataFrame(data["results"])
print(df)
```

---

## Downloading a file

If you need the original file (not the structured graph data):

```python
df = cesdh.download_to_dataframe("dataset_ab12cd34ef56", repository="project-alpha")
print(df.head())
```

This downloads the raw file from storage and parses it into a DataFrame automatically.

---

### Large files

Multi-GB HDF5 files can exceed available RAM when loaded with `download_to_dataframe()`, which reads
the whole response before parsing. Stream them to disk instead and read selectively:

```python
cesdh.download_to_file("dataset_abc123", "./cache_local.h5", repository="project-alpha")
```

Full pattern, including the `h5py` slicing idiom and when to use which method:
[Work with large files](../how-to/work-with-large-files.md).

---

## Next steps

- [Query into DataFrames](../how-to/query-into-dataframes.md) - pull structured scenario data into Pandas.
- [Repositories and branches](repositories-and-branches.md) - what a branch is and how it relates to a scenario.
- [Work with large files](../how-to/work-with-large-files.md) - HDF5 and multi-GB uploads.
- [Storage and metadata topology](storage-and-metadata.md) - bucket provisioning and write atomicity.

# Version and branch energy scenarios

This guide shows how to use LakeFS branches to isolate scenario work, iterate on a model, roll back to a previous state, and eventually merge to `main`.

---

## The Branching Model

Every upload targets a LakeFS branch within your project's dedicated repository (`repository=` / `X-CESDH-Repository` - there is no platform-wide default repository, see [How to Manage Datasets](manage-datasets.md)). The default branch is `main`. When you specify any other branch name, the gateway creates it automatically (off `main`) if it does not already exist.

Files are stored at:
```
lakefs://{repository}/{branch}/raw/{dataset_id}/{filename}
```

Each upload to a branch creates one LakeFS commit with a structured message and metadata.

---

## Creating a Branch for a New Scenario

Via the cesdh package, specify the `branch` parameter:

```python
import cesdh

result = cesdh.upload_raw(
    file_path="models/ch_2040_v1.yaml",
    owner="researcher_a",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040_highRE",   # created automatically if absent
    description="Switzerland 2040 high-renewables baseline",
)
print(result["lakefs_uri"])
# lakefs://project-alpha/scenario_CH_2040_highRE/raw/dataset_abc123/ch_2040_v1.yaml
```

Via curl:

```bash
curl -X POST http://localhost:8080/ingress/upload \
  -H "X-CESDH-Repository: project-alpha" \
  -F "file=@models/ch_2040_v1.yaml" \
  -F "owner=researcher_a" \
  -F "version=1.0" \
  -F "branch=scenario_CH_2040_highRE"
```

Open **http://localhost:8000** → `project-alpha` → Branches to confirm the new branch appears (each project has its own dedicated LakeFS repository, autoprovisioned on its first upload).

---

## Iterating on a Scenario

Each `cesdh.upload_raw()` call to the same branch creates a new LakeFS commit. Upload a revised model to the same branch:

```python
result_v2 = cesdh.upload_raw(
    file_path="models/ch_2040_v2.yaml",
    owner="researcher_a",
    repository="project-alpha",
    version="2.0",
    branch="scenario_CH_2040_highRE",
    description="Revised storage assumptions",
)
```

The LakeFS commit message follows this format:

```
ingest: dataset=dataset_def456 owner=researcher_a format=yaml
```

Each commit also carries structured metadata (visible in the LakeFS API):

```json
{
  "dataset_id": "dataset_def456",
  "owner": "researcher_a",
  "format": "yaml",
  "ingested_at": "2026-06-12T10:30:00Z"
}
```

---

## Attaching Scenario Metadata

To link a dataset to a formal scenario definition (useful for SPARQL-based discovery), pass `scenario_metadata` as a JSON string:

```python
import json

scenario = {
    "scenario_id": "SC_CH_2040_highRE",
    "scenario_name": "Switzerland 2040 High Renewables",
    "author": "researcher_a",
    "reference_scenario_id": "SC_CH_2040_base",
    "baseline_scenario_id": "SC_CH_2020_actual",
    "description": "Scenario assuming 80% renewable penetration by 2040",
    "system": {
        "target_year": 2040,
        "geographic_region": "Switzerland",
        "spatial_resolution": "NUTS2",
        "temporal_resolution": "hourly",
        "weather_year": 2012,
    },
}

result = cesdh.upload_raw(
    file_path="models/ch_2040_v2.yaml",
    owner="researcher_a",
    repository="project-alpha",
    version="2.0",
    branch="scenario_CH_2040_highRE",
    scenario_metadata=scenario,
)
```

This writes a named graph `<http://energy.ethz.ch/graph/scenario/SC_CH_2040_highRE>` to Fuseki with all `ScenarioMetadata` and `SystemMetadata` fields.

---

## Comparing Versions via the LakeFS UI

In the LakeFS UI (**http://localhost:8000**):

1. Select your project's repository (e.g. `project-alpha`).
2. Select the `scenario_CH_2040_highRE` branch.
3. Click **Compare** → set the base to `main` (or any earlier commit SHA).

LakeFS shows which objects were added, modified, or removed between the two states.

---

## Finding a Previous Version via Fuseki

To find the commit SHA for version "1.0" of a dataset:

```python
result = cesdh.sparql(
    """
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat: <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?commitId ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset dcat:version "1.0" ;
             energy:lakefsBranch "scenario_CH_2040_highRE" ;
             energy:lakefsCommitId ?commitId ;
             dcat:issued ?issued .
  }
} ORDER BY DESC(?issued)
""",
    repository="project-alpha",
)
print(result["results"])
# [{"dataset": "energy:dataset_abc123", "commitId": "a1b2c3...", "issued": "2026-06-12T10:00:00Z"}]
```

---

## Rolling Back to a Previous Commit

Use the commit SHA from the query above to fetch any historical object directly from LakeFS:

```bash
curl -u "$LAKEFS_ACCESS_KEY_ID:$LAKEFS_SECRET_ACCESS_KEY" \
  "http://localhost:8000/api/v1/repositories/project-alpha/refs/a1b2c3.../objects?path=scenario_CH_2040_highRE/raw/dataset_abc123/ch_2040_v1.yaml" \
  --output ch_2040_v1_restored.yaml
```

Or via the SDK: `download_to_dataframe` resolves the `lakefs_uri` from Fuseki (which includes the branch) and fetches the file:

```python
df = cesdh.download_to_dataframe("dataset_abc123", repository="project-alpha", file_type="yaml")
```

---

## Merging a Scenario Branch to Main

The gateway does not expose a merge endpoint (out of scope for the pilot). Use the LakeFS REST API directly:

```bash
curl -X POST \
  "http://localhost:8000/api/v1/repositories/project-alpha/refs/merge" \
  -H "Content-Type: application/json" \
  -u "$LAKEFS_ACCESS_KEY_ID:$LAKEFS_SECRET_ACCESS_KEY" \
  -d '{
    "source_ref": "scenario_CH_2040_highRE",
    "destination_branch": "main",
    "message": "Merge validated CH 2040 high-RE scenario"
  }'
```

After a successful merge, the files appear on `main`. The Fuseki catalog entries retain the original `energy:lakefsBranch` value from the time of upload and they are not automatically updated on merge.

---

For the full dataset lifecycle, including how branches and scenarios relate, how to version datasets, and how to delete them, check [How to Manage Datasets](manage-datasets.md).

---

## Next steps

- [Manage datasets](manage-datasets.md) - the full lifecycle, including deletion and scenario binding.
- [Tutorial: Dataset versioning](../tutorials/04-versioning.md) - the 409 guard and supersession, hands-on.
- [Repositories and branches](../concepts/repositories-and-branches.md) - branch vs new repository.
- [SDK reference](../reference/sdk.md#project-branch-and-tag-lifecycle) - `create_branch`, `create_tag`, `list_tags`.

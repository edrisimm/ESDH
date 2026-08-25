# Manage datasets

This guide explains the dataset data model, covers all common lifecycle operations, namely upload patterns, multi-file scenarios, versioning, and deletion, and clarifies how branches and scenarios relate to each other.

---

## Project Repository

All data operations are scoped to a LakeFS **repository**, and every operation requires one - there is no platform-wide default. Each research project gets its own LakeFS repository backed by a dedicated MinIO bucket, autoprovisioned the first time the project name is used. Pass `repository` to every `cesdh` call, or bind it once on a `CESDHClient` instance:

```python
from cesdh import CESDHClient

# One client instance targets exactly one project for its whole lifetime
client = CESDHClient(gateway_url="http://localhost:8080", repository="project-alpha")
result = client.upload_model("model.yaml", owner="alice")

# Functional API: repository is a required argument on every call
import cesdh
cesdh.upload_raw("model.yaml", owner="alice", repository="project-beta")
```

Omitting `repository` on a `cesdh` function raises `TypeError`; passing a blank or whitespace string raises `ValueError`. To work with two projects in the same script, use two `CESDHClient` instances (or call the `cesdh` functions with different `repository=` values - an internal cache keeps one client per repository string). See [Storage and Metadata Topology](../concepts/storage-and-metadata.md) for details on bucket autoprovisioning and the two-phase write guarantee.

---

## Data Model: Four Structural Dimensions

Every dataset sits inside four dimensions. **Repository is the primary, top-level dimension** - it is the tenant boundary that the other three live inside, not a client-side convenience parameter:

| Dimension | What it represents | Where it is stored |
|---|---|---|
| **Repository** | Primary container & tenant boundary - one isolated project | Dedicated MinIO bucket (`{repo}-bucket`) + dedicated LakeFS repository + Fuseki URI prefix (`/repository/{repo}/...`) and `energy:inRepository "{repo}"` on every dataset it contains |
| **Dataset** | One uploaded file; one CESDM validation result | LakeFS commit + Fuseki catalog graph, scoped to its repository |
| **Branch** | A LakeFS working line (like a git branch), unique *within* a repository | LakeFS + `energy:lakefsBranch` on each dataset |
| **Scenario** | A named research scenario with modelling assumptions | Separate Fuseki named graph per scenario ID |

Branch and scenario are **fully independent of each other** (within a given repository). Every combination is valid:

| Branch | Scenario | Valid? | Typical use |
|---|---|---|---|
| `main` | none | Yes | Quick one-off upload |
| `main` | set | Yes | Stable published scenario |
| feature branch | none | Yes | Isolated experiment, no scenario context |
| feature branch | set | Yes | Standard research workflow |

---

## Scenarios Hold Multiple Datasets

A research scenario typically spans several files: a topology model, timeseries HDF5, parameter overrides. Bind each file to a scenario with the `scenario_ids` parameter, upload order does not matter:

```python
for file_path in ["topology.yaml", "timeseries.h5", "parameters.json"]:
    cesdh.upload_raw(
        file_path=file_path,
        owner="researcher_a",
        repository="project-alpha",
        branch="scenario_CH_2040_highRE",
        scenario_ids="SC_CH_2040_highRE",
    )
```

All three datasets will carry `energy:belongsToScenario energy:scenario_SC_CH_2040_highRE` in Fuseki. Scenario metadata (name, target year, region) is embedded in the Tier 3 YAML blueprint file and is auto-extracted at ingestion time. It does not need to be repeated on companion uploads.

For Tier 3 scenario blueprints the `scenario_metadata` parameter remains available to supply or override embedded metadata explicitly.

### Many-to-many binding: one file, multiple scenarios

A single file can belong to multiple scenarios simultaneously. Pass a list of scenario IDs:

```python
# Shared weather profiles used by both the 2030 and 2035 scenario horizons
cesdh.upload_raw(
    file_path="shared_weather_profiles.h5",
    owner="researcher_a",
    repository="project-alpha",
    branch="shared-data",
    force_tier="generic",
    scenario_ids=["SC_CH_2030_highRE", "SC_CH_2035_highRE"],
)
```

Each entry produces one `energy:belongsToScenario` triple and there is no file duplication.

### Retrospective binding

To link a dataset to an additional scenario after it has already been uploaded, use `relate_data_to_scenarios()`. The call is idempotent and does not re-upload the file:

```python
cesdh.relate_data_to_scenarios(
    "dataset_abc123def456",
    ["SC_CH_2040_highRE", "SC_CH_2040_lowRE"],
    repository="project-alpha",
)
```

Retrieve all datasets in a scenario:

```python
result = cesdh.sparql("""
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?title ?format WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:belongsToScenario energy:scenario_SC_CH_2040_highRE ;
             dcat:title ?title ;
             dcat:format ?format .
  }
}
""", repository="project-alpha")
```

### Correcting a mistaken scenario binding

If a scenario ID was bound by mistake (e.g., a typo in `relate_data_to_scenarios()`), use `unlink_data_from_scenario()` to remove exactly that one relationship triple without re-uploading the file:

```python
cesdh.unlink_data_from_scenario(
    "dataset_abc123def456",
    "SC_CH_2040_highRE_TYPO",   # the incorrect scenario ID to remove
    repository="project-alpha",
)
```

**Safety contract:**
- Only the single `energy:belongsToScenario` predicate for this `(dataset, scenario)` pair is removed.
- The physical file in LakeFS, the scenario named graph, and all other catalog triples are untouched.
- Calling this when the triple no longer exists is a no-op (SPARQL `DELETE DATA` on an absent triple is safe).
- Bulk relationship wipes are not supported by design since removing all scenario links from a dataset in one call would create an undetectable provenance gap.

---

## Versioning a Dataset

### Uniqueness constraint: `(repository, branch, filename)`

The gateway treats `(repository, branch, filename)` as the logical identity of a dataset - repository is part of the key, not an afterthought. Uploading a file with the same name to the same branch **within the same repository** that already has an entry is a conflict and returns `409 Conflict`. The exact same `(branch, filename)` pair in a *different* repository never conflicts: it lives in a distinct MinIO bucket and carries a distinct `energy:inRepository` value, so the conflict-check query (scoped by `energy:inRepository`) simply never sees it.

```python
# First upload succeeds
r1 = cesdh.upload_raw("topology.yaml", owner="researcher_a", repository="project-alpha",
                       branch="scenario_CH_2040_highRE")

# Second upload of the same filename on the same branch and raises HTTPError 409
r2 = cesdh.upload_raw("topology.yaml", owner="researcher_b", repository="project-alpha",
                       branch="scenario_CH_2040_highRE")
# HTTPError: 409 Client Error
# detail.message: "A dataset with filename 'topology.yaml' already exists on branch
#                  'scenario_CH_2040_highRE'. Bump the version string, use a different
#                  branch, or set force=true to replace."
# detail.existing_dataset_ids: ["dataset_abc123def456"]
```

The identical `(branch, filename)` pair succeeds without conflict in a different repository, because repository is part of the uniqueness key:

```python
# Same filename, same branch name, different repository - no conflict
r3 = cesdh.upload_raw("topology.yaml", owner="researcher_c", repository="project-beta",
                       branch="scenario_CH_2040_highRE")
```

This differs deliberately from git. In git the branch HEAD always has one canonical state because the content is hashed. Here, each upload mints a new `dataset_id`, so without this guard multiple entries for the same logical file would accumulate in Fuseki with no clear canonical one.

### The right way to version: use a different filename

The cleanest versioning pattern is to encode the version in the filename. The `version` form field is descriptive metadata; the filename is the identity:

```python
# Version 1: stored as topology_v1.yaml on the branch
r1 = cesdh.upload_raw("topology_v1.yaml", owner="researcher_a", repository="project-alpha",
                          version="1.0", branch="scenario_CH_2040_highRE")

# Version 2: different filename, no conflict
r2 = cesdh.upload_raw("topology_v2.yaml", owner="researcher_a", repository="project-alpha",
                          version="2.0", branch="scenario_CH_2040_highRE")
```

Both versions coexist in Fuseki. Use `dcat:version` or `dcat:issued` to identify which is current:

```python
result = cesdh.sparql("""
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?version ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:lakefsBranch "scenario_CH_2040_highRE" ;
             dcat:version ?version ;
             dcat:issued ?issued .
  }
} ORDER BY DESC(?issued)
""", repository="project-alpha")
```

The `energy:lakefsCommitId` on each dataset is the reproducibility handle and any result can be pinned to an exact file state.

### Superseding a dataset: `force=True`

If you want to replace the file at a given `(repository, branch, filename)` while retaining the full version history, pass `force=True`. The gateway uploads the new file first, registers it in Fuseki, then marks the old dataset(s) as superseded by adding two triples to the catalog:

- `energy:supersededBy energy:{new_dataset_id}`: links old to new
- `energy:supersededAt "{timestamp}"^^xsd:dateTime`: records when the supersession happened

```python
r = cesdh.upload_raw(
    "topology.yaml",
    owner="researcher_a",
    repository="project-alpha",
    version="2.0",
    branch="scenario_CH_2040_highRE",
    force=True,
)
print(r["superseded_dataset_ids"])   # ["dataset_abc123def456"]
```

`superseded_dataset_ids` lists the old IDs that were marked superseded.

**Critically, the old LakeFS object is not deleted.** The old `dataset_id` remains fully downloadable:

```python
# This still works, old data is never gone
df_old = cesdh.download_to_dataframe("dataset_abc123def456", repository="project-alpha", file_type="yaml")
```

This mirrors git's behaviour: the branch moves forward, but old commits remain accessible by their SHA. Here, the `energy:lakefsCommitId` stored on each dataset entry is that SHA.

### Querying version history

Superseded datasets are excluded from the default conflict check but remain in Fuseki. Query the full version chain for a file:

```python
result = cesdh.sparql("""
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?version ?issued ?supersededBy WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:fileName "topology.yaml" ;
             energy:lakefsBranch "scenario_CH_2040_highRE" ;
             dcat:version ?version ;
             dcat:issued ?issued .
    OPTIONAL { ?dataset energy:supersededBy ?supersededBy . }
  }
} ORDER BY DESC(?issued)
""", repository="project-alpha")
```

Entries without `supersededBy` are the current (active) version. To explicitly exclude superseded datasets from any query, add:

```sparql
FILTER NOT EXISTS { ?dataset energy:supersededBy ?successor . }
```

---

## Branch Workflow

Branches are for isolation. The standard flow:

```
main ──────────────────────────────────────────► (stable, published)
         │
         └─► scenario_CH_2040_highRE
               upload v1 ──► upload v2 ──► merge to main
```

Create a branch implicitly by uploading with a new `branch` name and the gateway creates it on LakeFS automatically. When the work is validated, merge to `main` via the LakeFS API:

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

This talks to the LakeFS REST API directly (repository name in the URL path), not the gateway, so no `X-CESDH-Repository` header is involved here - `project-alpha` is the LakeFS repository name itself.

After a merge, the files appear on `main` in LakeFS. The Fuseki catalog entries retain `energy:lakefsBranch "scenario_CH_2040_highRE"`. The metadata records where the file was when it was created and is not updated on merge. This is intentional as it preserves the audit trail.

---

## Deleting Datasets

The gateway exposes `DELETE /datasets/{dataset_id}`, which atomically removes the file from LakeFS (staged delete + commit) and all the dataset's triples from the Fuseki catalog graph.

### Via the SDK

```python
result = cesdh.delete_dataset("dataset_abc123", repository="project-alpha")
print(result["lakefs_commit_id"])   # SHA of the LakeFS deletion commit
```

### Via curl

```bash
curl -X DELETE http://localhost:8080/datasets/dataset_abc123 \
  -H "X-CESDH-Repository: project-alpha"
```

The gateway verifies the dataset's stored `energy:inRepository` matches the header before deleting - a caller in `project-beta` gets `404`, not another tenant's data, even if it knows the `dataset_id`.

**What happens internally:**
1. The gateway resolves `energy:storedIn` and `energy:lakefsBranch` from Fuseki.
2. It stages the object deletion on the LakeFS branch, then commits it (equivalent to a git `rm` + `commit`).
3. It runs `DELETE WHERE { GRAPH <catalog> { energy:dataset_abc123 ?p ?o . } }` on Fuseki, removing all catalog triples for the dataset including its `energy:belongsToScenario` link.

The scenario named graph itself is not affected.

---

## Deleting a Scenario

The gateway exposes `DELETE /scenarios/{scenario_id}`, which removes the scenario's named graph from Fuseki and unlinks all associated datasets (removes their `energy:belongsToScenario` triple). The datasets themselves are preserved unless `cascade=true`.

### Remove a scenario, keep its datasets

```python
result = cesdh.delete_scenario("SC_CH_2040_highRE", repository="project-alpha")
print(result["datasets_unlinked"])  # number of datasets that were unlinked
```

### Remove a scenario that other scenarios reference

If another scenario lists this one as its `baselineScenario` or `referenceScenario`, the gateway returns `409 Conflict`. Use `force=True` to proceed anyway:

```python
result = cesdh.delete_scenario("SC_CH_2040_highRE", repository="project-alpha", force=True)
```

### Remove a scenario and all its datasets

```python
result = cesdh.delete_scenario("SC_CH_2040_highRE", repository="project-alpha", cascade=True)
print(result["datasets_unlinked"])  # total datasets that were linked
print(result["datasets_deleted"])   # datasets whose files were also deleted from LakeFS
```

With `cascade=True` the gateway deletes each associated dataset from LakeFS and Fuseki in addition to dropping the scenario graph. Datasets that fail individually (e.g. already missing from LakeFS) are logged as warnings and skipped rather than aborting the whole operation.

### Via curl

```bash
# Simple delete
curl -X DELETE "http://localhost:8080/scenarios/SC_CH_2040_highRE" \
  -H "X-CESDH-Repository: project-alpha"

# Force + cascade
curl -X DELETE "http://localhost:8080/scenarios/SC_CH_2040_highRE?force=true&cascade=true" \
  -H "X-CESDH-Repository: project-alpha"
```

---

---

## Delete a whole project

There is a supported teardown. Use it rather than reaching for LakeFS or MinIO directly:

```python
cesdh.delete_repository("my-project", confirm="my-project")
# -> {'datasets_removed': 12, 'graphs_dropped': 12, 'objects_removed': 84,
#     'lakefs_deleted': True, 'bucket_deleted': True,
#     'scenario_graphs_dropped': 3, 'scenario_graphs_retained': 0, 'warnings': []}
```

`confirm` must equal the repository name exactly; a mismatch returns `400` and touches nothing. The
report is per-store, so a partial teardown is visible rather than silent. This is irreversible.

**Why not just delete the LakeFS repository.** Project state lives in three stores, and removing one
strands the other two:

| Store | What is left behind | Consequence |
| :--- | :--- | :--- |
| Fuseki | Every catalog row for the project | `delete_dataset` can no longer remove them - it tries to delete a LakeFS object that no longer exists and fails first |
| MinIO | The `{repo}-bucket` | LakeFS refuses to recreate the project: *"storage namespace already in use"*. The name is burned |

`delete_dataset` purges the catalog entry even when storage removal fails (returning
`lakefs_commit_id: null`), so a stranded row is always recoverable - but the bucket is not, which is
why the whole-project teardown exists.

Teardown order is deliberate: catalog first, so nothing points at storage that is about to vanish,
then LakeFS, then the bucket.

**Scenarios shared with another project are not destroyed.** A scenario graph is keyed by
`scenario_id` alone, so two projects using the same id share one graph. Teardown drops a scenario
graph only when your project is its sole owner; otherwise it removes just your project's ownership
claim, leaves the graph intact for the other owners, and says so in `warnings`. The counts are
reported separately as `scenario_graphs_dropped` and `scenario_graphs_retained`.


## Summary

| Operation | Gateway/SDK | Direct API required |
|---|---|---|
| Upload a dataset | `cesdh.upload_raw(..., repository="proj-name")` | - |
| Bind to one or many scenarios at upload | `upload_raw(..., scenario_ids=..., repository=...)` | - |
| Bind to additional scenarios after upload | `cesdh.relate_data_to_scenarios()` | - |
| Remove a mistaken scenario link | `cesdh.unlink_data_from_scenario()` | - |
| Download a dataset | `cesdh.download_to_dataframe(..., repository=...)` | - |
| Search datasets | `cesdh.search(..., repository=...)` / `cesdh.sparql(..., repository=...)` | - |
| Version a dataset | Upload again (new `dataset_id`), same `(repository, branch, filename)` key | - |
| Delete a dataset | `cesdh.delete_dataset(..., repository=...)` | - |
| Delete a scenario | `cesdh.delete_scenario(..., repository=...)` | - |
| Delete a scenario + all its datasets | `cesdh.delete_scenario(..., cascade=True, repository=...)` | - |
| Merge a branch | - | LakeFS REST API |

Every row above requires `repository` - it is the primary structural dimension, not an optional filter.

---

## Next steps

- [Version and branch](version-and-branch.md) - the branch workflow and merging.
- [Track lineage](track-lineage.md) - recording what produced what.
- [Tutorial: Dataset versioning](../tutorials/04-versioning.md) - supersession, hands-on.
- [Gateway API](../reference/api.md) - the exact routes behind every operation above.

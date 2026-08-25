# Dataset versioning

This tutorial walks through how the platform handles successive versions of the same dataset. You will upload an initial topology model, observe the conflict guard that prevents accidental duplicates, supersede the first version with a corrected one, confirm that the old version remains fully accessible, query the version history via SPARQL, and see when to use distinct filenames instead of supersession.

**Time**: ~25 minutes
**Prerequisites**: [Getting Started](02-first-cesdm-model.md) tutorial completed; the stack is running and the SDK is installed.

---

## The Versioning Model

Before starting, understand three rules the platform enforces:

| Rule | Detail |
|---|---|
| **Uniqueness key** | `(repository, branch, filename)` is the identity of a dataset. One active entry per filename per branch per repository - repository is the primary structural dimension, not an optional filter. |
| **`version` is metadata** | The `version` form field is a free-text label stored in Fuseki. It does not affect the uniqueness check. |
| **Supersession, not deletion** | `force=True` marks the old entry inactive (`energy:supersededBy`) but never removes it. Old dataset IDs remain downloadable. |

This differs from git. In git the branch HEAD is always one canonical state because the content is hashed. Here, each upload mints a new `dataset_id`, so without the uniqueness guard multiple entries for the same logical file on the same branch would accumulate with no clear canonical one.

---

## Step 1: Prepare the Files

Copy `simple_flat.yaml` to simulate a topology model and a revised version:

```bash
cp cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_flat.yaml /tmp/topology.yaml
cp cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_flat.yaml /tmp/topology_revised.yaml
```

> In practice these would be genuinely different files. For this tutorial the content is the same and what matters is observing the platform behaviour.

---

## Step 2: Upload Version 1

```python
import cesdh

v1 = cesdh.upload_raw(
    file_path="/tmp/topology.yaml",
    owner="alice",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040",
    description="Initial network topology for CH 2040",
)
v1_id = v1["dataset_id"]
print(f"Version 1 ID:     {v1_id}")
print(f"Commit SHA:       {v1['lakefs_commit_id']}")
print(f"Superseded:       {v1['superseded_dataset_ids']}")  # []
```

The dataset is now at `lakefs://project-alpha/scenario_CH_2040/raw/{v1_id}/topology.yaml` and catalogued in Fuseki. `superseded_dataset_ids` is empty because nothing existed before.

---

## Step 3: Attempt a Duplicate Upload (the 409)

A colleague tries to upload a different version of the same file to the same branch. The platform blocks it:

```python
import requests

try:
    cesdh.upload_raw(
        file_path="/tmp/topology.yaml",
        owner="bob",          # different owner
        repository="project-alpha",  # same repository - this is what triggers the conflict
        version="1.1",        # different version label
        branch="scenario_CH_2040",
    )
except requests.HTTPError as e:
    detail = e.response.json()["detail"]
    print(e.response.status_code)           # 409
    print(detail["message"])
    # A dataset with filename 'topology.yaml' already exists on branch
    # 'scenario_CH_2040'. Bump the version string, use a different branch,
    # or set force=true to supersede.
    print(detail["existing_dataset_ids"])   # ['dataset_...']  ← v1_id
```

**Why this matters**: without this guard, both uploads would land silently in Fuseki with different `dataset_id`s and identical `(repository, branch, filename)` as there is no clear winner and no way to know which is current without reading timestamps. The 409 forces an explicit decision.

The `existing_dataset_ids` field tells you exactly what is already there, so you can retrieve and inspect it before deciding how to proceed.

If bob had instead passed `repository="project-beta"`, the upload would succeed with no conflict - the identical `(branch, filename)` pair in a different repository is a distinct, non-conflicting identity, stored in its own MinIO bucket and tagged with its own `energy:inRepository` value.

---

## Step 4: Supersede with `force=True`

Alice has reviewed and corrected the topology. She supersedes version 1 with the revised file:

```python
import shutil
shutil.copy("/tmp/topology_revised.yaml", "/tmp/topology.yaml")

v2 = cesdh.upload_raw(
    file_path="/tmp/topology.yaml",
    owner="alice",
    repository="project-alpha",
    version="2.0",
    branch="scenario_CH_2040",
    description="Revised topology - corrected transformer ratings",
    force=True,
)
v2_id = v2["dataset_id"]
print(f"Version 2 ID:     {v2_id}")
print(f"Superseded:       {v2['superseded_dataset_ids']}")  # [v1_id]
```

**What happened internally**:

1. The gateway uploaded the new file to LakeFS at a new path: `scenario_CH_2040/raw/{v2_id}/topology.yaml`
2. It wrote the new DCAT + PROV-O catalog entry to Fuseki for `v2_id`
3. It added two triples to the old entry in Fuseki:
   - `energy:{v1_id}  energy:supersededBy  energy:{v2_id}`
   - `energy:{v1_id}  energy:supersededAt  "2026-06-16T..."^^xsd:dateTime`

The old LakeFS object at `scenario_CH_2040/raw/{v1_id}/topology.yaml` was **not deleted**. It remains at that path on the branch.

---

## Step 5: Verify Both Versions Are Accessible

```python
# v2: current active version
df_v2 = cesdh.download_to_dataframe(v2_id, "project-alpha", file_type="yaml")
print(f"v2 rows: {len(df_v2)}")

# v1: superseded, but still downloadable
df_v1 = cesdh.download_to_dataframe(v1_id, "project-alpha", file_type="yaml")
print(f"v1 rows: {len(df_v1)}")
```

Both calls succeed. The platform resolves each `dataset_id` to its own `lakefs_uri` in Fuseki and fetches the file from LakeFS. Supersession only marks `v1` inactive in the catalog - it does not remove the file.

> This is the guarantee: once a dataset is uploaded, its `dataset_id` is a permanent, stable handle for that exact file version. Simulation results that cite `v1_id` remain fully reproducible.

---

## Step 6: Query the Version History

The full version chain for a filename on a branch is always queryable:

```python
history = cesdh.sparql("""
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?version ?issued ?supersededBy WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:fileName "topology.yaml" ;
             energy:lakefsBranch "scenario_CH_2040" ;
             dcat:version ?version ;
             dcat:issued ?issued .
    OPTIONAL { ?dataset energy:supersededBy ?supersededBy . }
  }
} ORDER BY DESC(?issued)
""", repository="project-alpha")

for row in history["results"]:
    dataset_id = row["dataset"].split("#")[-1]
    status = "active"
    if "supersededBy" in row:
        successor = row["supersededBy"].split("#")[-1]
        status = f"superseded → {successor}"
    print(f"{dataset_id}  v{row['version']}  {row['issued']}  [{status}]")
```

Expected output:

```
dataset_NEW  v2.0  2026-06-16T10:15:00Z  [active]
dataset_OLD  v1.0  2026-06-16T10:00:00Z  [superseded → dataset_NEW]
```

To retrieve only the current (active) version, add a `FILTER`:

```python
current = cesdh.sparql("""
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?dataset ?version ?issued WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset energy:fileName "topology.yaml" ;
             energy:lakefsBranch "scenario_CH_2040" ;
             dcat:version ?version ;
             dcat:issued ?issued .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?successor . }
  }
}
""", repository="project-alpha")
print(current["results"][0]["dataset"].split("#")[-1])  # v2_id
```

---

## Step 7: Retrieve the LakeFS Commit for Reproducibility

The `energy:lakefsCommitId` stored on each dataset entry is the immutable LakeFS SHA. Use it to pin a published result to an exact file state:

```python
commit_q = cesdh.sparql(f"""
PREFIX energy: <http://energy.ethz.ch/schema#>

SELECT ?commitId ?branch WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    BIND(energy:{v1_id} AS ?dataset)
    ?dataset energy:lakefsCommitId ?commitId ;
             energy:lakefsBranch ?branch .
  }}
}}
""", repository="project-alpha")
commit_sha = commit_q["results"][0]["commitId"]
branch = commit_q["results"][0]["branch"]
print(f"SHA: {commit_sha}")
print(f"Branch: {branch}")
```

With the SHA you can retrieve the exact file from LakeFS directly, even after the branch has moved forward:

```bash
curl -u "$LAKEFS_ACCESS_KEY_ID:$LAKEFS_SECRET_ACCESS_KEY" \
  "http://localhost:8000/api/v1/repositories/project-alpha/refs/${commit_sha}/objects?path=scenario_CH_2040/raw/${v1_id}/topology.yaml" \
  -o topology_v1_recovered.yaml
```

---

## Step 8: Alternative: Distinct Filenames for Parallel Versions

If you need both versions active simultaneously (e.g. to run comparative simulations using v1 and v2) encode the version in the filename instead of using `force=True`:

```python
v1_named = cesdh.upload_raw(
    file_path="/tmp/topology.yaml",
    owner="alice",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040",
    description="Initial topology",
    # filename on branch: topology_v1.yaml
)

# Rename locally and upload as a distinct filename
import shutil
shutil.copy("/tmp/topology_revised.yaml", "/tmp/topology_v2.yaml")

v2_named = cesdh.upload_raw(
    file_path="/tmp/topology_v2.yaml",
    owner="alice",
    repository="project-alpha",
    version="2.0",
    branch="scenario_CH_2040",
    description="Revised topology",
)

# Both are active, so no 409, no supersession
```

The tradeoff:

| Approach | When to use |
|---|---|
| `force=True` (supersession) | You want one canonical version; old file is kept for audit but not discoverable by default |
| Distinct filenames | You need both versions discoverable and downloadable without special filters |

In practice, use supersession for iterative corrections to the same logical file, and distinct filenames when you deliberately want two variants in play at the same time (e.g., a sensitivity study comparing two topology assumptions).

---

## Step 9: Combine Versioning with Lineage

Superseded versions can still appear in lineage graphs. If a simulation was run using `v1_id` as input, the `prov:wasDerivedFrom` triple still points to `v1_id`, exactly as it should. The result is correctly linked to the topology that was actually used, not the latest version.

```python
# A result uploaded using v1 as input
result = cesdh.upload_raw(
    file_path="/tmp/dispatch_result.yaml",
    owner="alice",
    repository="project-alpha",
    version="1.0",
    branch="scenario_CH_2040",
    derived_from=[v1_id],
    run_id="sim_with_v1_topology",
)

# Later query: which topology version did this result use?
q = cesdh.sparql(f"""
PREFIX prov:   <http://www.w3.org/ns/prov#>
PREFIX energy: <http://energy.ethz.ch/schema#>
PREFIX dcat:   <http://www.w3.org/ns/dcat#>

SELECT ?dataset ?version ?supersededBy WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    energy:{result['dataset_id']} prov:wasDerivedFrom ?dataset .
    ?dataset dcat:version ?version .
    OPTIONAL {{ ?dataset energy:supersededBy ?supersededBy . }}
  }}
}}
""", repository="project-alpha")
row = q["results"][0]
status = "superseded" if "supersededBy" in row else "active"
print(f"Used topology v{row['version']}: now {status}")
# Used topology v1.0: now superseded
```

This is the core reproducibility guarantee: the lineage graph faithfully records which version of every input was used, even if those inputs have since been superseded.

---

## What You've Learned

- `(repository, branch, filename)` is the uniqueness key for active datasets; `version` is descriptive metadata only. The identical `(branch, filename)` in a different repository never conflicts.
- The 409 response includes `existing_dataset_ids` so you can inspect what is already there before deciding
- `force=True` uploads the new file first (catalog never empty), then marks the old entry with `energy:supersededBy` and old LakeFS objects are never removed
- Superseded datasets remain downloadable by their `dataset_id` indefinitely
- `FILTER NOT EXISTS { ?dataset energy:supersededBy ?successor . }` restricts queries to current active versions
- `energy:lakefsCommitId` is the reproducibility handle which fetches any historical file from LakeFS by commit SHA
- For parallel variants, use distinct filenames rather than supersession

---

## Next Steps

- Declare derivation between dataset versions: see [Tutorial: Tracking Data Lineage](05-lineage.md)
- Manage branches and merge workflows: see [How to Version and Branch](../how-to/version-and-branch.md)
- Understand the full catalog data model: see [How to Manage Datasets](../how-to/manage-datasets.md)
- Look up the `force` and `superseded_dataset_ids` fields: see [API and SDK Reference](../reference/api.md)

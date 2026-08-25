# Repositories, branches and scenarios

Three independent axes organise everything on the platform. Getting them straight early prevents
most later confusion, because they are easy to conflate and none of them implies the others.

---

## The four structural dimensions

| Dimension | What it represents | Where it lives |
|---|---|---|
| **Repository** | One project. The tenant boundary | Dedicated MinIO bucket (`{repo}-bucket`) + dedicated LakeFS repository + `energy:inRepository` on every dataset |
| **Dataset** | One uploaded file, one validation result | A LakeFS commit + a catalog entry, both scoped to the repository |
| **Branch** | A working line, unique *within* a repository | LakeFS + `energy:lakefsBranch` on each dataset |
| **Scenario** | A named set of modelling assumptions | Its own Fuseki named graph, plus `energy:belongsToScenario` links |

Repository is the **primary** dimension - the boundary the other three live inside, not a filter
layered on top.

---

## Repository: the isolation boundary

Every project gets its own LakeFS repository backed by its own MinIO bucket. There is **no
platform-wide default**: every call that touches a dataset, the catalog or search must name one.

```
LakeFS                         MinIO (blockstore)
─────────────────────────      ──────────────────────
project-alpha (repository) →   project-alpha-bucket
project-beta  (repository) →   project-beta-bucket
```

The gateway creates the MinIO bucket if it does not exist, then creates the LakeFS repository with
`storage_namespace = s3://{repo}-bucket`.

```python
import cesdh

cesdh.upload_raw("model.yaml", owner="alice", repository="project-alpha")
datasets = cesdh.list_datasets("project-beta")
```

Omitting `repository` raises `TypeError`; a blank or whitespace string raises `ValueError`. Over
HTTP it is the `X-CESDH-Repository` header, and a missing or malformed value is rejected with `422`
before any storage or Fuseki access happens.

Names must be bucket-safe: `^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$` - lowercase alphanumeric and
hyphens, 1–63 characters.

### Bound clients, for scripts that stay in one project

```python
from cesdh import CESDHClient

client = CESDHClient(gateway_url="http://localhost:8080", repository="project-alpha")
client.upload_model("model.yaml", owner="alice")
```

One client instance is bound to one project for its whole lifetime; there is no per-call override.
To work with two projects, construct two clients - or call the functional API with two different
`repository=` values, which caches one client per repository string internally.

```python
client_alpha = CESDHClient(repository="project-alpha")
client_beta  = CESDHClient(repository="project-beta")
```

### Autoprovisioning, and when to be explicit

The first upload naming a new project creates both the MinIO bucket and the LakeFS repository. That
is convenient, and it is also how a typo silently becomes a second project.

When a mistake would be expensive, create the project explicitly first - `create_repository()`
returns `409` if it already exists, so a typo fails loudly:

```python
cesdh.create_repository("project-alpha")     # 409 if it exists
```

### How isolation is enforced

All projects share one Fuseki dataset and one catalog graph. Isolation is **semantic**, not
graph-level:

- Every dataset node carries `energy:inRepository "{repo}"`, written unconditionally -
  `build_dataset_sparql()` requires the argument and raises on a blank string. There is no code path
  that skips it.
- A repository-scoped canonical IRI
  (`http://energy.ethz.ch/resource/repository/{repo}/dataset/{id}`) is attached with `owl:sameAs`.
- A shared guard (`inject_repo_filter()`) rewrites **every** incoming query - natural language or
  raw SPARQL - restricting each `GRAPH` block it touches before the query reaches Fuseki. Catalog
  blocks get a row-level `?dataset energy:inRepository "…"`; every other graph gets a
  self-referential stamp on its own IRI, which works because every non-catalog graph the platform
  writes is stamped that way at write time.
- A query with **no `GRAPH` clause at all** has no graph to scope and is rejected with `400`, rather
  than silently running against the unscoped default graph.

> **This is why catalog queries must bind `?dataset`.** The injected pattern uses that exact
> variable name. Bind anything else and it becomes a free variable that cross-joins every dataset in
> the project. See [First-run problems](../getting-started/first-run-problems.md#4-in-catalog-sparql-name-your-subject-dataset).

### The two deliberate cross-project endpoints

Isolation is preserved by running N scoped queries, never by relaxing the guard on one:

- **`GET /repositories`** lists every provisioned project by name - discovery, so a caller can
  choose one to scope to.
- **`GET /catalog/datasets/all`** runs the identical repository-scoped lookup once per project and
  merges the results server-side, stamping each row with its source project.

Neither takes `X-CESDH-Repository`. Neither is wrapped by the SDK: every `cesdh` catalog function is
single-repository by design. The dashboard's Catalog tab consumes both, which is where the
"All Repositories" option comes from.

---

## Branch: the working line

Branches isolate work in progress. `main` is the default; any other name is created automatically
on first upload, or explicitly with `create_branch()`.

```python
cesdh.upload_raw(
    "sensitivity_run.yaml",
    owner="alice",
    repository="project-alpha",
    branch="experiment-v1",          # created automatically if absent
)
```

**Names allow letters, digits, `_` and `-` only, and cannot start with a dash.** The conventional
`experiment/foo` is rejected by LakeFS; use `experiment-foo`. The SDK catches this client-side
before any HTTP call.

### Uploads to `main` are never direct

When `branch="main"` the gateway creates a transient `ingest-{dataset_id}` feature branch, writes
and commits there, merges to `main`, and deletes the branch. The returned `lakefs_uri` points at
`main`. This keeps the mainline free of unreviewed direct writes while keeping the commit history
clean. `allow_direct_main=True` bypasses it, and is reserved for pre-approved infrastructure or
migration work.

### Merging

The gateway exposes no merge endpoint - merges go through the LakeFS REST API directly. After a
merge, catalog entries keep the `energy:lakefsBranch` value they had at upload time. That is
deliberate: the metadata records where the file was when it was created, which is the audit trail.

### Branch, or a new repository?

The default is **branch**. A new repository is a governance event, not a convenience: it fragments
the catalog, duplicates storage, and breaks the `derived_from` chain that makes provenance
queryable.

| Situation | Action | Why |
|---|---|---|
| Sensitivity sweep on an existing study | **Branch** | Same schema, same inputs, one variable moves |
| Tweaking scenario capacities (+5 GW PV) | **Branch** | The canonical case |
| Adding a target year to an existing pathway | **Branch** | Sub-scenario delta off the same baseline |
| A second researcher extends the first's work | **Branch** | Keeps one lineage graph; `derived_from` still resolves |
| Re-running with a newer solver version | **Branch** | Record the version in the manifest, not the repo name |
| Breaking CESDM schema compatibility | **New repository** | Entity classes no longer validate against the shared schema |
| A genuinely independent multi-national framework | **New repository** | Different governance owner, different access boundary |
| Different data licence or access-rights regime | **New repository** | Repositories are the tenant-isolation boundary |

**The honest caveat.** Branching is cheap in LakeFS but *not free in the catalog*: every branch's
datasets appear in repository-scoped queries, and there is no first-class "archive this branch"
operation. A project that spawns fifty experiment branches will have a noisy catalog. Delete
branches you are finished with, or accept the noise.

---

## Scenario: the modelling context

A scenario is a named set of assumptions. It is **fully independent of branch** - every combination
is valid:

| Branch | Scenario | Valid? | Typical use |
|---|---|---|---|
| `main` | none | Yes | Quick one-off upload |
| `main` | set | Yes | Stable published scenario |
| feature branch | none | Yes | Isolated experiment, no scenario context |
| feature branch | set | Yes | The standard research workflow |

Binding is **explicit, order-independent and non-exclusive**. Pass `scenario_ids` (one string or a
list) and each entry writes one `energy:belongsToScenario` triple, so a single physical file can
support several scenario horizons at once with no duplication:

```python
cesdh.upload_raw(
    "shared_weather_profiles.h5",
    owner="alice",
    repository="project-alpha",
    branch="shared-data",
    force_tier="generic",
    scenario_ids=["SC_CH_2030_highRE", "SC_CH_2035_highRE"],
)
```

Omit `scenario_ids` and **branch inference** applies instead: a Tier 3 blueprint claims the branch
it lands on, and any Tier 1 or Tier 2 file uploaded to that branch afterwards is bound to the same
scenario automatically. Upload the blueprint first, then its companions.

Bindings can be added or corrected after the fact -
[`relate_data_to_scenarios()`](../how-to/manage-datasets.md#retrospective-binding) and
[`unlink_data_from_scenario()`](../how-to/manage-datasets.md#correcting-a-mistaken-scenario-binding).

---

## The uniqueness key

`(repository, branch, filename)` is the logical identity of a dataset. At most one **active**
(non-superseded) entry per combination; a second upload returns `409` unless `force=True`.

The identical `(branch, filename)` pair in a *different* repository never conflicts - it lives in a
distinct bucket and carries a distinct `energy:inRepository`, so the conflict-check query simply
never sees it.

This differs deliberately from git. In git a branch HEAD is always one canonical state because
content is hashed. Here each upload mints a new `dataset_id`, so without this guard multiple entries
for the same logical file would accumulate with no clear winner.

> The check matches on **`energy:fileName`**, not `dcat:title` - `dcat:title` is a composed summary.
> See [RDF vocabulary](../reference/rdf-vocabulary.md#catalog-predicates-on-dcatdataset).

---

## Next steps

- [Storage and metadata topology](storage-and-metadata.md) - bucket autoprovisioning and two-phase write atomicity.
- [How to manage datasets](../how-to/manage-datasets.md) - the lifecycle operations.
- [How to version and branch](../how-to/version-and-branch.md) - branch workflow and merging.
- [Tutorial: Versioning](../tutorials/04-versioning.md) - supersession, hands-on.

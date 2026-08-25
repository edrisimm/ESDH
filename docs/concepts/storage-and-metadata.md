# Storage and metadata topology

## Overview

The Energy Systems Data Hub enforces a strict **multi-repository architecture** where every
research project maps to an isolated storage boundary. Metadata for all projects lives in a
single underlying Fuseki knowledge graph, and every per-project catalog, search, and dataset
endpoint requires an `X-CESDH-Repository` header and scopes its results to that one repository.
The only cross-project view is a deliberate gateway-side aggregate (`GET /catalog/datasets/all`)
that loops over every provisioned repository and merges each repository's individually-scoped
results server-side - it never runs a single unscoped query across tenants. See
[Cross-Repository Discovery and Aggregation](#cross-repository-discovery-and-aggregation) below.

---

## Storage Layer: One Repository → One MinIO Bucket

Each LakeFS repository corresponds to exactly one dedicated MinIO bucket.

| Layer | Component | Naming convention |
|---|---|---|
| Object store | MinIO bucket | `{repository-name}-bucket` |
| Version control | LakeFS repository | `{repository-name}` |
| Metadata | Fuseki catalog graph | shared: `http://energy.ethz.ch/graph/catalog` |

### Bucket Autoprovision

The Gateway **auto-provisions** the MinIO bucket when a new repository is first used.
No manual bucket creation is required:

1. Gateway calls `ensure_repository(repo)` in `src/gateway/services/lakefs_client.py`, the first
   time `repo` (the caller's `X-CESDH-Repository` value) is used - not once at gateway startup.
   The startup lifespan in `main.py` no longer calls `ensure_repository()` at all: there is
   nothing to provision until the first upload names a project.
2. Before the LakeFS API call, `_ensure_minio_bucket(repo_name)` checks bucket existence via
   the MinIO S3 API (`HeadBucket`).
3. If the bucket does not exist it is created with private ACL (`CreateBucket`).
4. The LakeFS repository is then initialised with `storage_namespace = s3://{repo_name}-bucket`.

This is idempotent: re-running against an existing bucket is a no-op.

---

## Metadata Layer: Unified Fuseki Knowledge Graph

All repositories share a single Fuseki dataset (`energy-ds`) with one unified catalog graph:

```
http://energy.ethz.ch/graph/catalog
```

### Repository-Aware URI Schema

To prevent cross-project node collisions in the unified graph, every newly ingested dataset
receives a repository-scoped canonical IRI:

```
<http://energy.ethz.ch/resource/repository/{repository_name}/dataset/{dataset_id}>
```

This IRI is linked to the catalog node via `owl:sameAs`:

```turtle
<http://energy.ethz.ch/resource/repository/project-alpha/dataset/dataset_abc123>
    owl:sameAs energy:dataset_abc123 .
```

Every dataset node also carries an explicit repository predicate:

```turtle
energy:dataset_abc123 energy:inRepository "project-alpha" .
```

SPARQL queries scoped to a project inject this filter automatically via
`inject_repo_filter()` in `src/knowledge_graph/indexer.py`, used identically by
`routers/catalog.py` and `routers/search.py` (NL search and the raw SPARQL
passthrough). It is applied to every query rather than selectively, though it is not
airtight - see the limitation note in
[Semantic search](capabilities/semantic-search.md#known-limitation-catalog-metadata-is-not-fully-isolated):
every `GRAPH <...>` / `GRAPH ?var` block in the query is located (with correct
nested-brace matching) and scoped -

```sparql
?dataset energy:inRepository "project-alpha" .          # inside GRAPH <catalog>
<http://energy.ethz.ch/graph/dataset/dataset_abc123>
    energy:inRepository "project-alpha" .                # inside any other GRAPH block
```

The second form only matches because every non-catalog graph this platform
writes - per-dataset system graphs (`ingestion.cesdm_yaml_to_ttl.shred_to_graphs`)
and per-scenario graphs (`rdf_builder._build_scenario_graph`) - is stamped with
that same predicate on its own graph IRI at write time. A query with no `GRAPH`
clause at all has no graph to scope and is rejected with `400`
(`UnscopableQueryError`) rather than executed against the unscoped default graph.

---

## Cross-Repository Discovery and Aggregation

Two gateway endpoints deliberately do **not** require `X-CESDH-Repository`, because their entire
purpose is to operate across repositories rather than within one:

- **`GET /repositories`** (`src/gateway/routers/repositories.py`) lists every provisioned LakeFS
  repository by name (`list_repositories()` in `src/gateway/services/lakefs_client.py`, fully
  paginated). Callers use this to discover which projects exist - e.g. to populate a repository
  picker - before choosing one to scope subsequent per-repository calls to.
- **`GET /catalog/datasets/all`** (`src/gateway/routers/catalog.py::list_datasets_all_repositories`)
  is the faceted `GET /catalog/datasets` lookup run across every repository at once. It calls
  `list_repositories()` to enumerate projects, then invokes the identical repository-scoped SPARQL
  helper (`_list_datasets_for_repo`, still routed through `inject_repo_filter()`) once per
  repository, and merges the results in Python - sorted by upload time and truncated to `limit`.
  Each returned dataset is stamped with its source `repository` field so callers can tell rows
  from different projects apart.

Both endpoints are consumed today by the Dashboard's Catalog tab (`dashboard/app.py`) to power its
repository dropdown and "All Repositories" view; the Python SDK (`cesdh`) does not currently wrap
either one - every `cesdh` catalog function (`list_branches`, `list_scenarios`, `list_datasets`,
`list_entity_classes`) still takes a required, single `repository` argument. This is a deliberate
narrowing, not an oversight: cross-repository aggregation is exposed at the gateway/dashboard layer
only, so per-repository tenant isolation remains the SDK's only mode of operation.

---

## Gateway Atomicity: Distributed Mutation Rollback

Ingestion is a two-phase write:

1. **Phase 1 - LakeFS write**: upload file, commit to branch.
2. **Phase 2 - Fuseki write**: `INSERT DATA` catalog triples into the knowledge graph.

If Phase 2 fails after Phase 1 has succeeded, the Gateway **synchronously rolls back** the
LakeFS write to prevent orphaned storage state:

```
LakeFS upload ✓
          │
          ▼
Fuseki catalog write ✗
          │
          ▼ ROLLBACK
rollback_upload(repo, branch, object_path, dataset_id)
  → delete_object(repo, branch, object_path)
  → commit_deletion(repo, branch, dataset_id)
          │
          ▼
HTTP 500 returned to client: "Transaction failed - LakeFS state rolled back."
```

`repo` is the caller's `X-CESDH-Repository` value - every `lakefs_client.py` function takes it as
its explicit first argument (`ensure_repository`, `ensure_branch`, `commit`, `merge_branch`,
`delete_branch`, `delete_object`, `commit_deletion`, `rollback_upload`). There is no
`settings.lakefs_repo` fallback.

The rollback path is implemented in `src/gateway/routers/ingress.py` (step 7 Fuseki
exception handler) and delegates to `rollback_upload()` in
`src/gateway/services/lakefs_client.py`.

The object path for rollback is derived by stripping the
`lakefs://{repo}/{branch}/` prefix from `lakefs_uri` returned by the uploader.

### Rollback Failure Handling

If the rollback itself fails (e.g. LakeFS is also unavailable), the error is logged at
`ERROR` level with the message **"LakeFS rollback FAILED - orphaned storage state"**.
Operations staff should inspect LakeFS for uncommitted objects on the branch and purge
manually. The Gateway always returns HTTP 500 to the client regardless of rollback success.

---

## SDK repository context

Researchers name their project on every client construction or function call - there is no
server-side default and no client-level fallback. The `repository` value is forwarded as the
`X-CESDH-Repository` header on every request, and the gateway stamps
`energy:inRepository "{repository}"` on the dataset node unconditionally.

Both call styles, the caching behaviour and the two-client pattern are documented in
[Repositories and branches](repositories-and-branches.md#repository-the-isolation-boundary).

---

## Next steps

- [Repositories and branches](repositories-and-branches.md) - the user-facing view of these boundaries.
- [Configuration reference](../reference/configuration.md) - every environment variable and endpoint.
- [Contributing - internals](../contributing/internals.md#source-map) - which source file owns which part of the topology above.

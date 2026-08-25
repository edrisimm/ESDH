# Internals

!!! note "For contributors"
    Implementation detail that users do not need. It is here so the reasoning behind the current
    design is recorded somewhere navigable - not because anyone consuming the platform has to read
    it.

---

## Source map

Which file owns which part of the multi-repository topology.


| File | Role |
|---|---|
| `src/gateway/config.py` | `minio_url/access_key/secret_key` - no repository field of any kind |
| `src/gateway/dependencies.py` | `valid_repository()` - the `X-CESDH-Repository` header dependency, enforces the bucket-safe-name check, returns `422` on failure |
| `src/gateway/services/lakefs_client.py` | `_ensure_minio_bucket()`, `rollback_upload()`, `ensure_repository(repo)` - every function takes `repo` as its first argument |
| `src/gateway/routers/ingress.py` | Atomicity handler, `repository: str = Depends(valid_repository)` |
| `src/gateway/services/rdf_builder.py` | `build_repo_aware_uri()`, `build_inrepository_filter()`, `build_dataset_sparql(repository=...)` - `repository` is a required keyword argument |
| `src/knowledge_graph/indexer.py` | Repository-aware URI utilities, `inject_repo_filter(sparql_where_body, repository)` - `repository` is required, no `legacy_dataset_uri()`. Raises `UnscopableQueryError` for a query it cannot safely scope |
| `src/gateway/services/cesdm_store.py` | `ModelRegistry` keyed by `(repository, dataset_id)` - `store()`/`get()`/`lock()` all take `repository` as an explicit first argument |
| `src/gateway/routers/entities.py`, `schema.py`, `exports.py` | Every `/models/{dataset_id}/...` route declares `repository: str = Depends(valid_repository)`; `model_dep` looks up `registry.get(repository, dataset_id)` |
| `src/gateway/routers/catalog.py` | `list_datasets_all_repositories()` (`GET /datasets/all`) - the sole per-request exception that is deliberately *not* `Depends(valid_repository)`; still routes every per-repo lookup through `_scoped()`/`inject_repo_filter()` |
| `src/gateway/routers/repositories.py` | `GET /repositories` - lists provisioned repositories via `list_repositories()`; also not scoped by `X-CESDH-Repository` (discovery, not dataset access) |
| `src/sdk/client.py` | `EnergyDLMClient(repository, ...)` - `repository` is the required first constructor argument, `_repo_headers()`, sent on every gateway call including `get_entity`/`list_entities`/`get_schema` |
| `src/sdk/__init__.py` | `_client_for(repository)` per-repository client cache, `repository` forwarded as a required argument in every top-level wrapper |

---

## The deepcopy pattern

Loading and resolving the CESDM schema costs ~200–500 ms - too much to repeat per request - so one
`Model` instance is initialised at startup and each upload works on a `copy.deepcopy` of it
(~10–50 ms on the 105-class schema). The consequence is that entity-level model state is
per-session: the in-memory registry is empty after a restart. Full write-up:
[Design history](design-history.md#the-deepcopy-pattern-and-its-tradeoffs).

`ModelRegistry` is keyed by `(repository, dataset_id)` and uses LRU eviction (default 200 entries,
`MAX_REGISTRY_SIZE` to override) so a long-running gateway has a bounded footprint.

---

## `upload_artifact` - the derived-artifact writer


Called by the gateway during ingestion to persist the generated SPARQL shred output to the `transformed/` storage tier. It is not part of the SDK surface.

```python
def upload_artifact(
    local_path: str,
    branch: str,
    tier: str,          # "transformed" or "analytics"
    dataset_id: str,
    filename: str,
) -> str               # returns lakefs_uri
```

Uploads a derived artifact (e.g. a `.sparql` shred file, an analytics output) to the structured path `[branch]/[tier]/[dataset_id]/[filename]` in LakeFS and commits it. Raises `ValueError` if `tier="raw"` (use `upload()` for raw ingestion). The `transformed/` tier write during ingestion is non-fatal - a failure is logged but does not affect the upload response.


---

## Ingestion pipeline order

`POST /ingress/upload` runs a fixed sequence; each step's output is the next one's prerequisite.

1. **Repository resolution** - `valid_repository()` validates the header; `ensure_repository(repo)` autoprovisions the MinIO bucket and LakeFS repository on first use.
2. **Conflict check** - a pre-flight SPARQL `SELECT` enforces `(repository, branch, filename)` uniqueness against `energy:fileName`.
3. **Structural fingerprinting** - `_fingerprint_structure()` in `src/ingestion/validator.py` assigns a tier, unless `force_tier` overrides it.
4. **Validation** - the file is parsed into an in-memory CESDM `Model`; hard errors abort before any I/O.
5. **Checksum** - SHA-256 over the raw bytes, before parsing.
6. **LakeFS write** - bytes to `{branch}/raw/{dataset_id}/{filename}`, then a semantic commit. Uploads targeting `main` go through a transient `ingest-{dataset_id}` branch that is merged and deleted.
7. **Fuseki catalog write** - DCAT + PROV-O `INSERT DATA`. **A failure here triggers `rollback_upload()`**, which stages a LakeFS object deletion and commits it, then returns `500`.
   - 7b. **Sub-scenario inflation** - `services/scenario_inflation.py` resolves the parent chain and calls `build_model_from_sub_scenario`. If the parent cannot be resolved, the system-graph write is deferred; the catalog entry still exists.
8. **Semantic shredding** - `src/ingestion/cesdm_yaml_to_ttl.py` splits at `scenario_content` and writes the system graph.
9. **`transformed/` artefact write** - non-fatal; a failure is logged and does not affect the response.

Parent scenario resolution tries the catalog first (`energy:definesScenario`, repository-scoped),
then falls back to the `SCENARIO_BASE_DIR` filesystem mount. New work should not need the mount.

---

## Testing

```bash
make test              # tests/unit - no Docker stack required
make test-integration  # tests/integration - needs a live stack
```

Configuration is in `pytest.ini` at the repository root. Integration tests are marked
`@pytest.mark.integration` and exercise the full upload → resolve → search pipeline.

---

## Agent-facing context files

Several `CLAUDE.md` files carry sub-system conventions for AI coding assistants and are excluded
from this documentation build (`exclude_docs` in `mkdocs.yml`):

| File | Scope |
|---|---|
| `CLAUDE.md` (root) | Platform-wide rules, architecture summary, infrastructure mandates |
| `docs/CLAUDE.md` | Documentation editorial policy - see [Documentation guidelines](documentation.md) |
| `src/gateway/CLAUDE.md` | Routing, ingest pipeline, lineage, SPARQL construction |
| `src/ingestion/CLAUDE.md` | Validator format parsing, hashing, multipart rules, demo-script options |
| `src/sdk/CLAUDE.md` | SDK client interface and Python conventions |
| `dashboard/CLAUDE.md` | Streamlit views and the embedded SPARQL console |
| `scripts/CLAUDE.md` | Script conventions |

---

## See also

- [Design history](design-history.md) - superseded approaches and fixed bugs.
- [Migration notes](migration-notes.md) - the single- to multi-repository transition.
- [Concepts: storage and metadata topology](../concepts/storage-and-metadata.md) - the user-facing view.

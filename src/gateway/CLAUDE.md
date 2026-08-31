# src/gateway - FastAPI Gateway Context

This file covers the gateway sub-system: routing, LakeFS ingest orchestration, SPARQL/semantic matching, and lineage. For platform-wide context see the root `CLAUDE.md`.

## Key Files

| File | Purpose |
|------|---------|
| `main.py` | FastAPI app - registers all routers |
| `config.py` | `Settings` (Pydantic BaseSettings) - all service URLs and tuning knobs read from env. Key fields: `fuseki_url`, `lakefs_url`, `scenario_base_dir` (parent baseline directory for sub-scenario inflation), `max_registry_size` (LRU cap for `ModelRegistry`, default 200), `multipart_threshold_mb` |
| `routers/search.py` | Search, resolve, download, and delete endpoints |
| `services/cesdm_store.py` | `ModelRegistry` - in-memory LRU cache for validated CESDM models. Evicts the least-recently-used entry when `max_size` is reached. `get_registry()` reads `settings.max_registry_size` on first call |
| `services/lakefs_client.py` | LakeFS REST calls (upload, delete, commit) |
| `services/nl_to_sparql.py` | NL → SPARQL translation (Ollama/OpenAI) + prefix-injection safety net |
| `services/rdf_builder.py` | Builds DCAT + PROV-O triples for Fuseki |
| `services/scenario_inflation.py` | Sub-scenario delta inflation (`build_model_from_sub_scenario`) + per-dataset shred coordination; chosen path is ingestion-time materialization |
| `models/search.py` | Pydantic response models for search/delete endpoints |
| `routers/catalog.py` | Structured catalog endpoints - deterministic SPARQL, no NL translation |
| `routers/repositories.py` | `GET /repositories` - lists every provisioned LakeFS repository via `list_repositories()`. Deliberately not scoped by `X-CESDH-Repository`; used by callers (e.g. the dashboard) to discover project names before picking one |
| `routers/versioning.py` | Repository / branch / tag lifecycle (`/versioning/*`) - repository-scoped, strict-create semantics; `routers/repositories.py` stays the unscoped discovery listing |
| `models/versioning.py` | Pydantic models: `RepositoryCreateResponse`, `BranchCreateRequest/Response`, `TagCreateRequest`, `TagResponse`, `RepositoryDeleteResponse` (per-store teardown report, incl. `scenario_graphs_dropped`/`scenario_graphs_retained`) |
| `models/catalog.py` | Pydantic response models: `BranchSummary`, `ScenarioSummary`, `DatasetSummary`, `EntityClassSummary` |

## Request Flows

**Upload** (`POST /ingress/upload`): file → CESDM validation → LakeFS commit → catalog SPARQL UPDATE to Fuseki (DCAT + PROV-O triples) → **semantic shredding** (YAML/JSON fully; CSV/HDF5/DataPackage stub) → PROV-O lineage. The handler runs these as ordered, individually non-fatal steps so a later failure never unwinds an already-registered dataset.

### Ingestion workflow (ordered steps in `routers/ingress.py`)

1. **Conflict check** - pre-flight Fuseki `SELECT` on the `(repository, branch, filename)` uniqueness key (excludes superseded entries); `409` unless `force=true`.
2. **Buffer** - stream the upload to a temp file (avoids loading GB-scale HDF5 into memory).
3. **Validate** - `ingestion.validator.validate` (offloaded via `run_in_executor`); `hard_errors` abort with a `validation_failed` response.
3a. **Scenario metadata resolution** - caller-supplied `scenario_metadata` JSON is parsed. If none was supplied and the file is a Tier 3 YAML blueprint (`result.ingestion_tier == 3`), the gateway auto-extracts scenario metadata via `detect_envelope()` so `energy:belongsToScenario` is always written to the catalog graph for scenario files. Callers need not re-supply metadata already present inside the file.
3b. **Branch-scenario lookup** - if `scenario_meta` is still `None` after step 3a, `_find_branch_scenario(fuseki, branch)` queries the catalog for the most-recent active scenario on the target branch. The result (`branch_scenario_id`) is used in step 7a to link companion Tier 1/2 files to the branch's scenario.
4. **Upload** - `ingestion.uploader` multipart-uploads to LakeFS and makes a semantic commit; returns `lakefs_uri` + `commit_sha`.
5. **Catalog write** - `rdf_builder.build_dataset_sparql(...)` → `INSERT DATA` into `GRAPH <…/catalog>` (DCAT + provenance + entity counts). Fatal if it fails: the file is already in LakeFS, so the handler rolls it back via `rollback_upload()` and surfaces `500` (see **Atomicity and rollback** below) rather than leaving an orphaned object.
5a. **Branch-scenario companion binding** *(non-fatal)* - if `branch_scenario_id` was resolved in step 3b and `scenario_meta` is still `None`, inserts a single `energy:{dataset_id} energy:belongsToScenario energy:scenario_{branch_scenario_id}` triple into the catalog graph. Only the link triple is written; the scenario named graph is not touched so existing rich metadata (target year, region, etc.) from the Tier 3 upload is preserved. This ensures that all Tier 1 and Tier 2 companion files on the branch appear correctly under the scenario in the Scenarios tab rather than as ungrouped orphans.
6. **Semantic shredding** *(non-fatal - step 7b)* - format-dependent, see below. Always writes into the isolated graph `http://energy.ethz.ch/graph/dataset/{dataset_id}`, then `fuseki.execute_update(...)`.
   - **YAML / JSON** - full shredding: `scenario_inflation.materialize_dataset_graph(raw, dataset_id, ...)` splits at `scenario_content`, landing the metadata layer in the catalog graph and the CESDM system model in the isolated dataset graph. JSON uses `load_json` in place of `load_yaml`; both paths share the same `materialize_dataset_graph` call. For YAML sub-scenarios the delta is inflated here (see below). JSON sub-scenario inflation is best-effort (raw blueprint path may not be readable by `build_model_from_sub_scenario`).
   - **CSV / HDF5 / DataPackage** - stub shredding: `cesdm_yaml_to_ttl.build_model_stub_sparql(result.model, dataset_id, ...)` emits only `rdf:type` + `fdb:belongsTo` triples from the already-populated in-memory `Model`. No file re-read. Attribute-level triples are omitted (tabular matrices scale catastrophically as Fuseki literals; entity counts are already in the catalog graph from step 5).
7. **Lineage** *(non-fatal)* - `build_lineage_sparql(...)` writes PROV-O derivation triples when `derived_from` is supplied.
8. **Supersede** - when `force=true`, soft-supersede the prior active dataset(s).

### Semantic Shredding & Sub-Scenario Inflation

The split happens at the `scenario_content` marker (engine: `src/ingestion/cesdm_yaml_to_ttl.py`). **Metadata layer** → Scenario Metadata Schema; **system layer** → the per-dataset named graph. See `src/ingestion/CLAUDE.md` for the hybrid shredding strategy (full vs. stub) and the decision rationale.

**Baseline-vs-sub-scenario routing branch (step 7b - YAML and JSON only).** The validator classifies every YAML upload as `baseline` or `sub_scenario` (surfaced on `ValidationResult.scenario_type`; non-YAML formats are always `baseline`). `materialize_dataset_graph` then branches:

- **Baseline** → shredded directly: metadata layer → catalog graph, full CESDM system model → isolated dataset graph. Baselines are the source of truth, so they are indexed immediately with no extra step.
- **Sub-scenario** → routed through `build_model_from_sub_scenario` to inflate the delta against its parent baseline *before* any triples are written. If the parent cannot be resolved, the guardrail raises `SubScenarioInflationError`; the handler catches it, logs a deferral, and leaves the catalog entry in place - **the raw delta is never injected** (a partial graph would corrupt cross-dataset queries). All other failures fall through to the generic non-fatal `except`.

`services/scenario_inflation.py` chooses **ingestion-time materialization** over runtime inflation: a sub-scenario blueprint carries only a delta, so on upload the wrapper resolves the parent and calls `tools/scenario_manager.py::build_model_from_sub_scenario(reference, blueprint_path)` to produce the **full** model, which is then shredded and persisted. Reads therefore never re-run the merge - they query the already-inflated graph returned by `resolve_query_graph(dataset_id)`. Inflation is best-effort: an unresolved reference (no `reference_loader`, or `SCENARIO_BASE_DIR` unset) falls back to storing the delta as-is, and the whole step is non-fatal. Rationale (reads ≫ writes; delete/override semantics are not expressible as a single federated query) is documented in the `scenario_inflation` module docstring.

**Search** (`GET /search?q=...&limit=N`): natural language query → Ollama/OpenAI translates to SPARQL (with prefix-injection safety net) → `LIMIT N` injected by `_ensure_limit(sparql, limit)` → Fuseki → results. `limit` is 1–1000, default 100. The `translate(query, limit)` function threads the limit through so neither the LLM output nor the template fallback can return more rows than requested.

**Download** (`GET /datasets/{id}/download`): gateway resolves `lakefs_uri` from Fuseki, fetches file from LakeFS using its own credentials, streams to caller - callers need no LakeFS credentials.

**Delete** (`DELETE /datasets/{id}`): gateway removes file from LakeFS (staged delete + commit), then deletes all triples from Fuseki catalog graph.

## Dataset Uniqueness Invariant

`(repository, branch, filename)` is the uniqueness key for **active** datasets in the catalog - repository is part of the key, not a filter applied on top of it, so the identical `(branch, filename)` pair is a distinct, non-conflicting identity in every other repository (see `conflict_sparql` in `routers/ingress.py`, which requires `energy:inRepository` alongside `dcat:title` and `energy:lakefsBranch`). The LakeFS storage path includes `dataset_id` so there is no object-level collision at the storage layer, but multiple active Fuseki catalog entries for the same logical file on the same branch in the same repository would have no clear canonical entry.

The upload endpoint enforces this with a pre-flight Fuseki SELECT (excluding already-superseded entries) and returns `409` on collision. `force=true` uploads the new file first (so the catalog is never empty), then soft-supersedes the old dataset(s) by adding `energy:supersededBy` and `energy:supersededAt` triples - the old LakeFS objects are intentionally preserved. Old dataset_ids remain fully downloadable; callers can reconstruct the full version chain via SPARQL. `version` is descriptive metadata only and is not part of the uniqueness key - callers who want to keep multiple versions active simultaneously should encode the version in the filename.

## PROV-O Lineage Model

Passing `derived_from` (a JSON array of source `dataset_id` strings) to `POST /ingress/upload` writes a full W3C PROV-O derivation record to the Fuseki catalog graph:

- `prov:wasDerivedFrom` - one triple per source dataset, linking the output directly to each input (entity-to-entity shortcut for simple "what was this derived from?" queries).
- `prov:wasGeneratedBy` - links the output dataset to a `prov:Activity` node.
- `prov:used` - one triple per source on the Activity node (the full activity-centred model).

Activity IRI rule: if `run_id` is provided the suffix is `run_{run_id}`; otherwise `run_{dataset_id}`. Using the same `run_id` across multiple uploads groups all outputs from one simulation run under a single Activity node.

Lineage is **non-fatal**: the dataset is always registered even if the lineage Fuseki write fails. The failure is logged as a warning and `lineage_activity_id` is returned as `null` in the response.

Transitive ancestry queries use the SPARQL 1.1 property path `prov:wasDerivedFrom+` to traverse the derivation chain to any depth without recursive queries.

## Semantic Metadata Format

Metadata pushed to Fuseki uses these RDF prefixes:

- `dcat:` - dataset discovery/catalog
- `prov:` - data lineage (`wasAttributedTo`, `generatedAtTime`)
- `energy:` - domain-specific terms (`http://energy.ethz.ch/schema#`)
- `xsd:` - literal types

## Coding Rules

**FastAPI:** Use async endpoint definitions (`async def`) for all I/O-bound tasks (upload/download streaming). Use Pydantic v2 for request/response validation.

**SPARQL:** Write queries compatible with Apache Fuseki. Always explicitly declare every prefix used - Fuseki never injects defaults, including `rdf:`. A missing prefix causes a 400 from Fuseki, surfaced as a 503 from the gateway. Core prefixes:

```sparql
PREFIX rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX dcat:    <http://www.w3.org/ns/dcat#>
PREFIX prov:    <http://www.w3.org/ns/prov#>
PREFIX xsd:     <http://www.w3.org/2001/XMLSchema#>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX energy:  <http://energy.ethz.ch/schema#>
PREFIX cesdm:   <http://www.fen-ethz.ch/ontology/2026/cesdm#>
```

**Atomicity and rollback:** Every ingestion write is a two-phase distributed transaction (LakeFS + Fuseki). If the Fuseki catalog write fails after a successful LakeFS commit, the gateway **must** call `rollback_upload(repo, branch, object_path, dataset_id)` from `services/lakefs_client.py` - this stages a delete and commits it. `repo` is the caller's `X-CESDH-Repository`; object path is derived from `lakefs_uri` by stripping `lakefs://{repo}/{branch}/`. Rollback failures are logged at ERROR level ("orphaned storage state") and still result in HTTP 500 to the caller.

**Multi-repository header is mandatory, not optional.** Every router that touches a dataset, the catalog, search, or an in-memory CESDM model declares `repository: str = Depends(valid_repository)` (`src/gateway/dependencies.py`) - FastAPI returns `422` when `X-CESDH-Repository` is missing or fails the bucket-safe-name check (lowercase alphanumeric + hyphens). This includes `routers/entities.py`, `routers/schema.py`, and `routers/exports.py` (all `/models/{dataset_id}/...` routes) - every one of their handlers declares `repository: str = Depends(valid_repository)` directly, and `model_dep` (`src/gateway/dependencies.py`) independently requires and uses it to look up `registry.get(repository, dataset_id)`. There is no platform-wide default repository and no legacy un-scoped mode. `repository` is forwarded to `build_dataset_sparql(repository=...)` (stored as `energy:inRepository "{repo}"` in Fuseki) and to every LakeFS call (`ensure_repository`, `ensure_branch`, `commit`, `merge_branch`, `delete_branch`, `delete_object`, `commit_deletion`, `rollback_upload` in `services/lakefs_client.py` - each now takes `repo` as its first argument; there is no single `settings.lakefs_repo`). `ensure_repository(repo)` autoprovisions both the LakeFS repository and its dedicated MinIO bucket (`{repo}-bucket`, via `_ensure_minio_bucket(repo)`) on-demand, on the first upload to a new project - not once at gateway startup. MinIO admin credentials are in `settings.minio_url/access_key/secret_key`. Both `_ensure_minio_bucket()` and `ensure_repository()` tolerate the concurrent-first-upload race: a `BucketAlreadyOwnedByYou`/`BucketAlreadyExists` error from `create_bucket`, or a `409` from `POST /repositories`, is treated as "already provisioned by a concurrent request," not a failure.

**Tenant isolation:** `resolve_dataset`, `download_dataset`, `_delete_dataset_from_stores`, `bind_scenarios`, and `unlink_scenario` in `routers/search.py` all require `energy:inRepository "{repo}"` to match as a hard SPARQL condition (or an explicit `_verify_dataset_in_repository` pre-check) before touching a dataset by ID - a caller in `project-beta` gets a `404`, not another tenant's data, even when it knows a `project-alpha` `dataset_id`. `routers/catalog.py`'s four endpoints and `routers/search.py`'s NL/SPARQL search all call `src/knowledge_graph/indexer.py::inject_repo_filter()` on the fully-built SPARQL string (catalog.py no longer hand-writes an inline `energy:inRepository` triple - it relies on the shared injector like search.py does).

`inject_repo_filter()` is a strict, unbypassable guarantee, not a best-effort text patch: it locates **every** `GRAPH <...>` / `GRAPH ?var` block in the query (correct nested-brace matching, so a block containing an `OPTIONAL {}` is never mistaken for closed early) and restricts each one - a row-level `?dataset energy:inRepository "{repo}"` for the shared catalog graph, and a self-referential `<graph-iri-or-var> energy:inRepository "{repo}"` for every other graph. That self-referential check only matches because every non-catalog graph this platform writes (per-dataset system graphs via `cesdm_yaml_to_ttl.shred_to_graphs`/`build_model_stub_sparql`, per-scenario graphs via `rdf_builder._build_scenario_graph`) is stamped with that same predicate on its own graph IRI at write time - so a query cannot read another project's content graph even by naming or discovering its IRI directly. A query with **no** `GRAPH` clause at all queries the default graph, which carries no repository stamp and cannot be scoped this way, so `inject_repo_filter()` raises `UnscopableQueryError` and both `routers/search.py` and `routers/catalog.py` turn that into `400`.

**Dataset identifier predicate:** `dcterms:identifier "{dataset_id}"` - the predicate `energy:datasetId` does not exist.

**Dataset node IRI pattern:** `energy:{dataset_id}` (e.g. `energy:abc123def456`). Use this form in `prov:wasDerivedFrom` and similar triples - not `energy:dataset/{dataset_id}`.

**NL-to-SPARQL safety net:** The prefix-injection layer in `nl_to_sparql.py` patches missing prefixes before sending queries to Fuseki - always preserve this layer when modifying the translation pipeline.

**NL-to-SPARQL cold-start timeout:** The `AsyncOpenAI` client in `translate()` is constructed with `_LLM_TIMEOUT = httpx.Timeout(120.0, connect=10.0)`, not the library default - Ollama can take well over a normal read timeout to load `llama3.1:8b` into memory on a cold start (first query after container start, or after the model is evicted). Connect still fails fast (10s) if the host is genuinely unreachable. Docker Compose's `ollama-warmup` service (see root `CLAUDE.md` § 2) avoids paying this on the very first query after `up`, but the long read timeout remains needed for any later cold reload.

**Fuseki client network-error wrapping:** `FusekiClient.execute_update`/`execute_query` (`services/fuseki_client.py`) catch `httpx.HTTPError` (timeout, connection reset, etc.) around the request itself and re-raise as `FusekiError`, in addition to the existing non-200/204 status check. Without this, a network-level failure would propagate as an unhandled exception and surface as a generic 500 instead of the clean 503 callers expect from a Fuseki-down condition.

**`_ensure_limit(sparql, limit=100)`:** Appends `LIMIT {limit}` when the SPARQL has no existing LIMIT clause. Template strings in `_TEMPLATES` and `_DEFAULT_TEMPLATE` do **not** include hardcoded LIMIT values - `translate()` always calls `_ensure_limit` with the caller-supplied limit so the injected value is always correct.

**`ModelRegistry` LRU contract:** keyed by `(repository, dataset_id)`, never by `dataset_id` alone - `store(repository, dataset_id, model)`, `get(repository, dataset_id)`, and `lock(repository, dataset_id)` all take `repository` as an explicit first argument, so a caller can never read, lock, or evict another project's in-memory model even if it knows or guesses that project's `dataset_id`. `store()` moves an existing `(repository, dataset_id)` entry to most-recently-used, or evicts the oldest entry if the registry is at capacity before inserting the new one. The `_locks` dict is kept in sync with evictions. `get_registry()` reads `settings.max_registry_size` on first instantiation.

**Catalog router - no NL translation rule:** `routers/catalog.py` calls `fuseki_client.execute_query()` with pre-written, deterministic SPARQL strings. It does **not** call `nl_to_sparql.translate()`. The catalog endpoints are structured metadata queries only. User-provided filter values (branch, format, entity_class, scenario) are sanitised with `_safe()` (backslash + quote escaping) before interpolation into SPARQL string literals.

## Catalog Endpoints

| Endpoint | SPARQL pattern | Key predicates |
|---|---|---|
| `GET /catalog/branches` | `GROUP BY ?branch COUNT(DISTINCT ?dataset)` | `energy:lakefsBranch`, `dcat:issued` |
| `GET /catalog/scenarios` | `GROUP BY ?scenario_iri MIN/COUNT` with cross-graph OPTIONAL | `energy:belongsToScenario`, `energy:scenarioName`, `energy:targetYear`, `energy:geographicRegion`, `energy:temporalResolution` |
| `GET /catalog/datasets` | FILTER on branch/format in catalog graph; FILTER EXISTS for entity_class/scenario | All catalog predicates; secondary query for entity classes via VALUES block |
| `GET /catalog/datasets/all` | Same lookup as `/datasets`, run once per repository and merged | Same as `/catalog/datasets`, plus `repository` stamped on each result row |
| `GET /catalog/entity-classes` | `GROUP BY ?class_name COUNT(DISTINCT ?dataset)` | `energy:containsEntityClass` |

The `/catalog/datasets` endpoint uses two Fuseki queries: one for metadata, one batching entity class lookup via `VALUES ?dataset_id { ... }`. This avoids N+1 queries while keeping the main SELECT simple.

**`GET /catalog/datasets/all` is the one dataset-facing catalog endpoint that does not take `repository: str = Depends(valid_repository)`** - the `X-CESDH-Repository` header is ignored entirely. It calls `list_repositories()` to discover every provisioned repo, then runs `_list_datasets_for_repo` (the same helper `/catalog/datasets` uses, still going through `inject_repo_filter` per-repository) once per repo and merges the results, sorted by upload time and truncated to `limit`. This never executes a single unscoped, cross-tenant query - it is N single-tenant queries merged in Python, not a query with the repository filter removed. `GET /repositories` (`routers/repositories.py`) is the other deliberately unscoped endpoint, used to discover repo names before calling this one.

## Repository Teardown Invariant

`DELETE /versioning/repository` must clean up **scenario** state as well as dataset state. A project
owns three kinds of Fuseki node, and only the first is reachable from the dataset IRI:

1. catalog triples for each `energy:{dataset_id}` (subject or object),
2. each dataset's system graph `graph/dataset/{dataset_id}`,
3. each scenario's graph `graph/scenario/{scenario_id}` **and** its metadata layer in the catalog,
   whose subject is the ScenarioManagement node `http://www.fen-ethz.ch/graph/ScenarioManagement#{scenario_id}`.

Category 3 is a different subject from the dataset node, so a dataset-scoped purge never touches it.

**A scenario graph URI carries no repository segment**, so two projects using the same `scenario_id`
write into the same graph, which accumulates one `energy:inRepository` stamp per owner. Teardown
therefore counts owners first and only drops a graph when the departing project is the sole one;
otherwise it deletes just that project's stamp and records the retention in `warnings`. The catalog
metadata layer has no repository stamp of its own and may only be purged once sole ownership is
established. Never replace this with an unconditional `DROP GRAPH` - in the reference dataset this
was checked against, more than half of all scenario graphs had multiple owners.

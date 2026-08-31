# src/ingestion/ - Data Pipeline Context

This folder owns the two-stage ingest pipeline (validate → upload) that is called by the FastAPI gateway on every `POST /ingress/upload`. For platform-wide context see the root `CLAUDE.md`; for gateway orchestration see `src/gateway/CLAUDE.md`.

## Key Files

| File | Purpose |
|------|---------|
| `validator.py` | Format detection, SHA-256 integrity hashing, multi-format parsing into a CESDM `Model` instance |
| `uploader.py` | Multipart S3 upload to LakeFS via boto3, followed by a semantic LakeFS commit |
| `cesdm_yaml_to_ttl.py` | Semantic shredding engine - full shredding for YAML/JSON (splits at `scenario_content` into metadata + isolated system graph); stub shredding for CSV/HDF5/DataPackage (type membership only via `build_model_stub_sparql`); emits SPARQL `INSERT DATA` |

## validator.py

`validate(file_path, filename) -> ValidationResult` is the single public entry point.

**Format detection** - `_detect_format()` maps file extension to one of: `json`, `yaml`, `hdf5`, `csv`, `datapackage` (`.zip`), `unknown`.

**Integrity hash** - `_sha256()` reads the file in 64 KiB chunks and returns a hex SHA-256 digest. This runs unconditionally before any format-specific parsing.

**Structural fingerprinting - three-tier ingestion routing** - `_fingerprint_structure(fmt, file_path) -> int` classifies each file before any CESDM schema validation. No explicit tags or schema declarations are required from uploaders.

| Tier | Name | Format scope | Detection logic |
|---|---|---|---|
| 3 | Scenario Blueprint | Strictly YAML | Top-level keys in `_SCENARIO_BLUEPRINT_KEYS`: `scenario_content`, `scenario_metadata`, `added_components`, `modified_components`, `deleted_components`, `reference_scenario_id` |
| 2 | CESDM-Aligned Data | JSON, YAML, CSV | Top-level keys in `_NETWORK_TOPOLOGY_KEYS` (`nodes`, `buses`, `transformers`, `lines`, …) OR in `get_registry().known_classes()`; CSV: stem or column headers match entity class conventions |
| 1 | Generic Asset | JSON, YAML, CSV | Fallback - no Tier 2/3 fingerprint; CESDM validation bypassed; returns `hard_errors=[]` unconditionally |

Tier 1 returns immediately after fingerprinting with `ingestion_tier=1` and a non-blocking warning. Tiers 2 and 3 proceed to format-specific parsing.

**Format parsers (Tier 2 and 3 only):**

| Detected format | Parser used |
|---|---|
| `json` | `model.import_json(path, strict_unknown=False)` |
| `yaml` | `model.import_yaml(path, strict_unknown=False)` |
| `hdf5` | `h5py.File` - top-level group names validated against known CESDM classes; always Tier 2 |
| `csv` | file copied to a tempdir, then `model.import_csv_by_class_wide(tmpdir)` |
| `datapackage` | zip extracted to a tempdir; if `datapackage.json` is found (flat or nested), `model.import_csv_by_class_wide()` is used. Otherwise `_validate_zip_contents()` processes **every inner file** with its native parser: HDF5 → structural group-name check via `h5py` for **all** HDF5 members (entity counts aggregated, errors collected); YAML → `model.import_yaml()` per file; JSON → `model.import_json()` per file; CSV → files copied to a temp dir then `model.import_csv_by_class_wide()`. HDF5 structural errors and counts are merged into the final `ValidationResult` alongside model-derived counts from YAML/JSON/CSV. Unknown file types are silently skipped. Always Tier 2 at the outer ZIP level. |

All parsers load their data into a fresh in-memory `Model` instance obtained from `get_registry().new_model()`.

`ValidationResult` carries `ingestion_tier: int` (1, 2, or 3). Gateway services may inspect this field for downstream routing decisions.

**Error classification** - `_categorize_errors()` splits CESDM validation errors into:
- `hard_errors`: messages containing `"required" + "missing"` or `"type" + ("expected"/"invalid")`
- `warnings`: everything else

### ValidationResult dataclass

```python
@dataclass
class ValidationResult:
    model: Model            # populated in-memory CESDM model
    hard_errors: List[str]  # block ingest if non-empty
    warnings: List[str]     # surfaced to caller but non-blocking
    entity_counts: Dict[str, int]  # non-empty entity classes → count
    format_detected: str    # one of: json | yaml | hdf5 | csv | datapackage | unknown
    checksum: str           # SHA-256 hex digest of the raw file
    file_size_bytes: int
    scenario_type: str            # "baseline" (default) | "sub_scenario"
    reference_scenario_id: str | None  # parent id when scenario_type == "sub_scenario"
    ingestion_tier: int           # 1=generic_asset | 2=cesdm_data | 3=scenario_blueprint
```

The gateway checks `hard_errors` to decide whether to proceed with upload. `checksum` and `file_size_bytes` are stored verbatim in the Fuseki catalog.

### Baseline-first routing rule (Tier 3 only)

`validate()` calls `_classify_scenario()` only for Tier 3 (Scenario Blueprint) files. Tier 2 CESDM-aligned files are always tagged `baseline` by construction; Tier 1 generic assets bypass scenario classification entirely.

For Tier 3 YAML files, scenario type is:

- **`baseline`** - a complete, compatible CESDM system model and the platform's **source of truth**. Processed immediately: shredded directly into Fuseki (Option A). Non-YAML formats (json/csv/hdf5/datapackage) are full models by construction and are always classified `baseline`.
- **`sub_scenario`** - a YAML whose `scenario_content` holds only a delta (`added_/modified_/deleted_components`). It is **never shredded raw**; it must first be inflated against its parent baseline (`reference_scenario_id`) via `scenario_manager.build_model_from_sub_scenario` before any semantic information is stored. The classifier reuses `detect_envelope` + `detect_content_format` from `cesdm_yaml_to_ttl.py`.

This is a guardrail, not a convenience: injecting a partial sub-scenario graph (deltas only, parent entities absent) would corrupt cross-dataset queries. When the parent baseline cannot be resolved the gateway raises `SubScenarioInflationError` and defers semantic storage rather than writing a partial graph.

**ZIP-contained YAML classification:** `_validate_zip_contents` calls `_classify_scenario` on the first extracted YAML file and returns the result as `scenario_type_override`. `validate()` stores it in `_scenario_type_override` before `finally` cleans up the tempdir, then applies it at the final return - bypassing the fallback call on the zip path (which would fail because `file_path` points to the original ZIP).

**Heterogeneous archive constraint:** The ingestion architecture must enforce exhaustive processing of all inner file types. A ZIP containing mixed formats (e.g. HDF5 and YAML) must never be routed to a single parser - `_validate_zip_contents` processes every inner file type independently and the caller merges results. This constraint is explicitly preserved in `_validate_zip_contents`; do not reintroduce precedence-based single-format routing.

## uploader.py

`upload(repo, local_path, branch, dataset_id, filename, owner, fmt, ingested_at) -> (lakefs_uri, commit_sha)` is the single public entry point. `repo` is the caller's project repository (from `X-CESDH-Repository`) - there is no platform-wide default; `setup(repo, branch="main")` autoprovisions that project's LakeFS repository + MinIO bucket before the upload runs.

**S3 client** - a module-level singleton boto3 client pointed at the LakeFS S3-compatible endpoint (`settings.lakefs_url`). Uses `s3v4` signature version and path-style addressing (required by LakeFS). The boto3 "bucket" parameter is the LakeFS repository name (`repo`) - LakeFS's own S3 gateway maps that to the underlying MinIO bucket (`{repo}-bucket`) via the repository's `storage_namespace`.

**Multipart transfer** - `TransferConfig` sets both `multipart_threshold` and `multipart_chunksize` from `settings.multipart_threshold_mb` (in MB). Files above this threshold are automatically split and uploaded in parallel chunks by boto3.

**Storage key layout** - `{branch}/{tier}/{dataset_id}/{filename}` - enforced by `_build_key()`. The `tier` segment (`raw`, `transformed`, or `analytics`) separates untouched uploads from derived artifacts. The `dataset_id` segment prevents object-level collisions when the same filename is uploaded to the same branch more than once.

**Semantic commit** - after the S3 upload, `commit()` from `lakefs_client` creates a LakeFS commit on the working branch, embedding `dataset_id`, `owner`, `fmt`, and `ingested_at` as commit metadata.

## cesdm_yaml_to_ttl.py - Semantic Shredding

The shredding engine splits every CESDM YAML at the **`scenario_content`** marker into two distinct semantic destinations:

- **Metadata layer** (everything *before* `scenario_content`) → translated with the Scenario Metadata Schema (`scm:` / `fdb:` namespaces) via `add_scenario_metadata()`.
- **System graph layer** (everything *after* `scenario_content`) → shredded into its own isolated named graph via `add_content()`.

`detect_envelope()` performs the split; `detect_content_format()` then classifies the content as `"flat"` (full baseline) or `"delta"` (sub-scenario with `added_components` / `modified_components` / `deleted_components`).

**Public entry points:**

| Function | Returns | Purpose |
|---|---|---|
| `dataset_graph_uri(dataset_id)` | `str` | The isolated system-graph URI: `http://energy.ethz.ch/graph/dataset/{dataset_id}` (`DATASET_GRAPH_BASE` + id) |
| `load_yaml(path)` | `Dict` | Load a CESDM YAML file; returns `{}` on failure |
| `load_json(path)` | `Dict` | Load a CESDM JSON file; mirrors `load_yaml` - same error handling, same return contract |
| `shred_to_graphs(raw, dataset_id, ...)` | `(metadata_graph, system_graph, system_graph_uri)` | Builds the two rdflib graphs |
| `build_shred_sparql(raw, dataset_id, *, metadata_graph_uri, repository=None, ...)` | `(sparql, stats)` | Full shredding: emits one `INSERT DATA` with a `GRAPH <catalog>` block (metadata) + a `GRAPH <dataset/{id}>` block (system); `stats` = `{"metadata_triples", "system_triples"}` |
| `build_model_stub_sparql(model, dataset_id, metadata_graph_uri, *, repository=None)` | `(sparql, stats)` | Stub shredding for heavy formats: emits only `rdf:type` + `fdb:belongsTo` triples from `model.entities` into the isolated dataset graph; `stats["metadata_triples"]` is always 0 |

Graph bodies are serialized as N-Triples (full IRIs), so the `INSERT DATA` is self-contained. Every shred operation logs a `LOGGER.info` line with per-layer triple counts and target graph URIs.

**Repository-aware graph stamping:** when the gateway calls `build_shred_sparql()` / `build_model_stub_sparql()` (via `scenario_inflation.materialize_dataset_graph`, which requires `repository` as a mandatory keyword argument), the isolated dataset system graph is stamped with a self-referential `<http://energy.ethz.ch/graph/dataset/{id}> energy:inRepository "{repo}"` triple on the graph's own IRI. This is what lets `src/knowledge_graph/indexer.py::inject_repo_filter()` scope a `GRAPH <dataset/{id}>` read to the repository that ingested it - without this stamp, any caller could read another project's system graph directly by IRI. `repository` is `Optional[str] = None` at the low-level `build_shred_sparql`/`build_model_stub_sparql` functions only so the standalone CLI exporter (which has no repository concept) keeps working; every gateway call site always supplies it.

### Hybrid shredding strategy

**Decision:** YAML and JSON receive full shredding (`build_shred_sparql` via `materialize_dataset_graph`). CSV, HDF5, and DataPackage receive stub shredding only (`build_model_stub_sparql`).

**Why not full shredding for heavy formats:** An HDF5 time-series grid (8760 timesteps × thousands of nodes) or a wide CSV table would generate millions of poorly-typed literals in Fuseki with no SPARQL query benefit. Tabular matrices are not meaningfully queryable as RDF triples - pattern matchers would never filter on individual cell values. Entity counts and class names are already written to the catalog graph in step 5 (`build_dataset_sparql`), so heavy-format datasets are discoverable by class without attribute-level triples.

**Why JSON is fully shredded (not stub):** JSON CESDM exports carry the same structured `scenario_metadata` / `scenario_content` envelope as YAML. The `detect_envelope()` function handles bare JSON mappings (no envelope) as flat baseline content, so the full shredding path works correctly for both wrapped and unwrapped JSON. The baseline-first sub-scenario guardrail (`SubScenarioInflationError`) is inherited automatically.

**Stub shredding uses `result.model` directly** - no file re-read. The `Model` object is already populated by the validator (step 3) and held on `ValidationResult.model`. Full shredding re-loads the raw file dict because the shredding engine operates on the original YAML/JSON mapping (preserving envelope prefixes and delta keys) rather than on the in-memory `Model` representation.

### Sub-scenario delta inflation (depends on `scenario_manager.py`)

Sub-scenarios are **blueprint files**: their `scenario_content` holds only a delta relative to a parent reference scenario. The shredding engine alone cannot resolve a delta into a full model. The gateway's `services/scenario_inflation.py` wrapper bridges this:

1. Detects a delta via `detect_content_format(...) == "delta"`.
2. Resolves the parent and calls `cesdm/tools/scenario_manager.py::build_model_from_sub_scenario(reference_scenario, blueprint_path)` to apply `added`/`modified`/`deleted` components.
3. Re-wraps the **inflated** content as `{"scenario_content": ...}` and feeds it to `build_shred_sparql()`.

Inflation is materialized **once at ingestion** (not at query time) so reads never re-run the merge. If the reference cannot be resolved the delta is shredded as-is (non-fatal). `materialize_dataset_graph()` requires `repository` as a mandatory keyword argument (the caller's `X-CESDH-Repository`) and forwards it to `build_shred_sparql()` for graph-level repository stamping - see **Repository-aware graph stamping** above. See `src/gateway/CLAUDE.md` for the orchestration.

## Demo Script

`scripts/live_capability_demo.py` (repo root) exercises the full validate → upload → shred → inflate pipeline end-to-end.

**Default (Docker stack running):** performs genuine S3 uploads to LakeFS, real SPARQL `INSERT DATA` against Fuseki, and a live `SELECT` verification query. Requires the Docker Compose stack (`docker compose up`). Writes to branch `demo-capability-demo` - clean up afterwards with `lakectl branch delete`.

**Fallback (`--mock` flag or stack unreachable):** simulates LakeFS and Fuseki output; all CESDM parsing, sub-scenario inflation, and DataFrame extraction still run live against real sample files.

```bash
python scripts/live_capability_demo.py           # auto-detect Docker stack
python scripts/live_capability_demo.py --mock    # force simulation
```

Service URLs are read from `.env` (same file as docker-compose) with `os.environ` overrides: `LAKEFS_URL`, `FUSEKI_URL`, `LAKEFS_ACCESS_KEY_ID`, `LAKEFS_SECRET_ACCESS_KEY`, `FUSEKI_USER`, `FUSEKI_PASSWORD`.

## Data Governance Rules

> **DIRECT ROOT PUSHES TO MAIN ARE FORBIDDEN.** All object data storage actions must route through the SDK path hierarchy (`[repo]/[branch]/[raw|transformed|analytics]/`) and execute via localized feature branches.

**Storage key hierarchy** - `uploader._build_key()` enforces `{branch}/{tier}/{dataset_id}/{filename}` where `tier` is one of `STORAGE_TIERS = ("raw", "transformed", "analytics")`. No component may write flat root-level keys into LakeFS.

**Branch isolation** - When the gateway receives `branch="main"` and `allow_direct_main=false` (the default), the gateway router (`routers/ingress.py`) auto-creates an ephemeral feature branch `ingest-{dataset_id}`, writes data to the `raw/` tier there, commits, merges to main, and deletes the ephemeral branch. `uploader.py` itself does not enforce branch rules - isolation is a gateway-layer concern. Direct main writes require `allow_direct_main=true` in the upload form.

**Transformed tier** - After semantic shredding succeeds, the generated SPARQL INSERT DATA is persisted to `{branch}/transformed/{dataset_id}/` for audit and replay. This is non-fatal.

## Token-Saving Rule

When editing ingestion logic, rely on the properties exposed by `ValidationResult` data structures; do not scan foreign gateway routes unless debugging raw REST parameters.

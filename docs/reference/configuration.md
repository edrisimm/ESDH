# Configuration reference

Factual tables for all services, credentials, environment variables, ports, RDF namespaces, and storage conventions.

---

## Services

| Service | Container name | Image | Port(s) | Web UI |
|---|---|---|---|---|
| Object storage | `dlm-minio` | `minio/minio:latest` | `9000` (S3 API), `9001` (console) | http://localhost:9001 |
| Version control | `dlm-lakefs` | `treeverse/lakefs:latest` | `8000` | http://localhost:8000 |
| Knowledge graph | `dlm-fuseki` | local build (`docker/fuseki/Dockerfile`, `apache/jena-fuseki:6.1.0`) | `3030` | **None** - API only |
| API gateway | `dlm-gateway` | local build (`docker/gateway/Dockerfile`) | `8080` | http://localhost:8080/docs |
| Local LLM | `dlm-ollama` | `ollama/ollama:latest` | `11434` | - |
| Dataset dashboard | `dlm-dashboard` | local build (`dashboard/Dockerfile`) | `8501` | http://localhost:8501 |
| Documentation | `dlm-docs` | `squidfunk/mkdocs-material:latest` | `8008` | http://localhost:8008 |

---

## Default Credentials

| Service | Username | Password | Notes |
|---|---|---|---|
| MinIO console | `minioadmin` | `minioadminpassword` | Set via `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`. Change in production. |
| LakeFS UI / API | `admin` | from `.env` | Auto-created on first boot from `LAKEFS_ACCESS_KEY_ID` / `LAKEFS_SECRET_ACCESS_KEY` in your `.env` (injected via `LAKEFS_INSTALLATION_*`). No setup wizard. The gateway authenticates with the same key pair. |
| Fuseki SPARQL API | `admin` | `adminpassword` | Set via `FUSEKI_PASSWORD` (read from `.env` by `docker-compose.yml`, defaulting to `adminpassword`). Used for HTTP Basic auth on SPARQL query/update endpoints. No web UI is available in the local build. |
| Gateway → Fuseki | `admin` | `adminpassword` | Gateway uses `FUSEKI_USER` / `FUSEKI_PASSWORD` for HTTP Basic auth on update calls. |

> MinIO credentials and LakeFS credentials are **separate systems**. Never use MinIO credentials in boto3 calls pointed at the LakeFS S3 gateway - authentication will fail.

---

## Gateway Environment Variables

All settings are read from environment variables (case-insensitive) or a `.env` file in the project root. Defined in `src/gateway/config.py`.

| Env var | Type | Default | Purpose |
|---|---|---|---|
| `FUSEKI_URL` | str | `http://fuseki:3030/energy-ds` | Fuseki dataset base URL (includes dataset name) |
| `FUSEKI_USER` | str | `admin` | Fuseki HTTP Basic auth username |
| `FUSEKI_PASSWORD` | str | `adminpassword` | Fuseki HTTP Basic auth password |
| `LAKEFS_URL` | str | `http://lakefs:8000` | LakeFS REST API and S3 gateway base URL |
| `LAKEFS_ACCESS_KEY_ID` | str | `lakefs_access_key` | LakeFS API credential (not MinIO) |
| `LAKEFS_SECRET_ACCESS_KEY` | str | `lakefs_secret_key` | LakeFS API credential (not MinIO) |
| `CESDM_SCHEMA_DIR` | str | `/app/schemas` | Path to CESDM YAML schemas inside the gateway container |
| `CESDM_LIBRARY_YAML` | str | `/app/library/default_library.yaml` | Path to the pre-built energy carrier library inside the gateway container |
| `OPENAI_API_KEY` | str \| None | `None` in `Settings`; **`"ollama"`** as set by `docker-compose.yml` | API key passed to the LLM client. Ollama ignores the value; OpenAI requires a real key. With no value at all, NL search falls back to the keyword template |
| `LLM_BASE_URL` | str (optional) | `None` | LLM API base URL; set to `http://ollama:11434/v1` for Ollama, leave unset for OpenAI |
| `LLM_MODEL` | str | `llama3.1:8b` | Model name sent in the chat completion request |
| `MULTIPART_THRESHOLD_MB` | int | `50` | S3 multipart upload threshold in megabytes |
| `MINIO_URL` | str | `http://minio:9000` | MinIO S3 API URL; used by the gateway to autoprovision buckets for new repositories |
| `MINIO_ACCESS_KEY` | str | `minioadmin` | MinIO root access key (distinct from LakeFS credentials - never use MinIO keys for LakeFS S3 calls) |
| `MINIO_SECRET_KEY` | str | `minioadminpassword` | MinIO root secret key |
| `SCENARIO_BASE_DIR` | str | `""` in `Settings`; **`/app/scenarios`** as set by `docker-compose.yml` | Filesystem fallback for sub-scenario parent resolution. `services/scenario_inflation.py` does a recursive `rglob` by `reference_scenario_id`, so any nesting under this path resolves. Bind-mounted read-only from `./cesdm/sweet-cosi-cesdm/data`. The catalog is consulted **first** (via `energy:definesScenario`), so this mount is a fallback, not the primary path |
| `MAX_REGISTRY_SIZE` | int | `200` | Maximum entries in the in-memory `ModelRegistry` before LRU eviction. Bounds the footprint of a long-running gateway |

**To switch from Ollama to OpenAI:** set `OPENAI_API_KEY` to a real `sk-...` key and clear (unset) `LLM_BASE_URL`.

**No server-side default repository.** There is no `LAKEFS_REPO` or `LAKEFS_DEFAULT_REPOSITORY` setting - `src/gateway/config.py`'s `Settings` has no repository field at all. Every request that touches a dataset, the catalog, or search must supply the `X-CESDH-Repository` HTTP header; the gateway returns `422` if it is missing or fails the bucket-safe-name check (`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`). The named LakeFS repository (and its dedicated MinIO bucket) is autoprovisioned on-demand the first time a project name is used - not at gateway startup.

---

## Docker Compose Service Details

### MinIO (`dlm-minio`)

```yaml
command: server /data --console-address ":9001"
volumes:
  - ./docker/minio/data:/data
```

Data location: the host directory `./docker/minio/data`, bind-mounted into the container. Object
bytes therefore survive `docker compose down`, `down -v`, and full container recreation. The
directory is gitignored.

### LakeFS (`dlm-lakefs`)

LakeFS uses MinIO as its blockstore (S3-compatible):

```yaml
environment:
  LAKEFS_BLOCKSTORE_TYPE: s3
  LAKEFS_BLOCKSTORE_S3_FORCE_PATH_STYLE: "true"
  LAKEFS_BLOCKSTORE_S3_ENDPOINT: "http://minio:9000"
  LAKEFS_BLOCKSTORE_S3_CREDENTIALS_ACCESS_KEY_ID: minioadmin
  LAKEFS_BLOCKSTORE_S3_CREDENTIALS_SECRET_ACCESS_KEY: minioadminpassword
  LAKEFS_DATABASE_TYPE: local
  LAKEFS_AUTH_ENCRYPT_SECRET_KEY: "abcdefghijklmnopabcdefghijklmnop"
  # Auto-bootstrap the admin on first boot with the keys from .env
  LAKEFS_INSTALLATION_USER_NAME: admin
  LAKEFS_INSTALLATION_ACCESS_KEY_ID: ${LAKEFS_ACCESS_KEY_ID}
  LAKEFS_INSTALLATION_SECRET_ACCESS_KEY: ${LAKEFS_SECRET_ACCESS_KEY}
volumes:
  - ./docker/lakefs/data:/home/lakefs
```

The host directory `./docker/lakefs/data` is bind-mounted at `/home/lakefs` - the home directory of
the container's `lakefs` user (uid 100), under which LakeFS stores its local Badger KV database at
`~/lakefs/metadata`. Mounting the **home directory** (rather than a deeper subpath) keeps ownership
correct for the Badger `LOCK` file at startup. All LakeFS state - branches, commits, the admin
credential - persists across `docker compose down` / `up`, `down -v`, and full container
recreation, because it lives on the host filesystem rather than in a Docker volume. The directory
is gitignored.

> `LAKEFS_AUTH_ENCRYPT_SECRET_KEY` must be changed to a random 32-character string in any non-local deployment.

**First-boot setup**: none required. The `LAKEFS_INSTALLATION_*` variables tell `lakefs run` to create the admin user automatically the first time the database is empty, using the key pair from your `.env`:

```
LAKEFS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE
LAKEFS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY
```

Copy `.env.example` to `.env` before the first `docker compose up` (the gateway reads the same two variables, so it authenticates with the identical pair - the credentials can never drift apart). Because `./docker/lakefs/data` persists the database, the admin is created only once; if you ever delete that directory, the next boot re-bootstraps cleanly from the same `.env` values. See [Operate the stack](../how-to/operate-the-stack.md#reset-the-stack-to-an-empty-state) for the full reset procedure.

### Fuseki (`dlm-fuseki`)

Fuseki is built locally from the Apache Jena official build scripts (`docker/fuseki/Dockerfile`). This locally-built image serves the SPARQL endpoints only - the `/` browser interface is not included. Use the dashboard's **Query Console** tab (<http://localhost:8501>) for interactive SPARQL, or `curl` the endpoints directly.

```yaml
volumes:
  - ./docker/fuseki/databases:/fuseki-base/databases
  - ./docker/fuseki/config.ttl:/fuseki/config.ttl:ro
command: ["--config", "/fuseki/config.ttl"]
```

The `config.ttl` file declares a TDB2-backed persistent dataset named `energy-ds`. The database is persisted to the host directory `./docker/fuseki/databases/energy-ds` via a bind mount - this avoids Docker named volume permission issues with the `fuseki` user (UID 1000) inside the container.

**To query Fuseki directly** (bypassing the gateway), use the SPARQL endpoints with HTTP Basic auth:
```bash
curl -u admin:adminpassword \
  -G http://localhost:3030/energy-ds/sparql \
  --data-urlencode 'query=SELECT * WHERE { ?s ?p ?o } LIMIT 5'
```

For interactive SPARQL queries during development, use the dashboard's embedded console at http://localhost:8501.

### Gateway (`dlm-gateway`)

Built from `docker/gateway/Dockerfile` (base image: `python:3.11-slim`).

Files copied into the container:

| Host path | Container path |
|---|---|
| `src/` | `/app/src/` |
| `cesdm/sweet-cosi-cesdm/cesdm_toolbox.py` | `/app/cesdm_toolbox.py` |
| `cesdm/sweet-cosi-cesdm/ear_toolbox.py` | `/app/ear_toolbox.py` |
| `cesdm/sweet-cosi-cesdm/schemas/` | `/app/schemas/` |
| `cesdm/sweet-cosi-cesdm/library/` | `/app/library/` |
| `cesdm/sweet-cosi-cesdm/tools/` | `/app/tools/` |
| `src/requirements.txt` | `/app/requirements.txt` |

`PYTHONPATH=/app` is set in the Dockerfile.

### Ollama (`dlm-ollama`)

Runs a local LLM with an OpenAI-compatible API at `http://ollama:11434/v1`. Models are stored in the `ollama_data` named volume - the only named Docker volume in the stack. MinIO, LakeFS and Fuseki all use host bind mounts under `docker/`, so `docker compose down -v` does **not** remove their data.

**Automatic model pull and warmup.** The `ollama-warmup` Compose service pulls the model (one-time, ~5 GB, idempotent thereafter) and loads it into memory before the gateway is allowed to start (`depends_on: ollama-warmup: condition: service_completed_successfully`) - there is no manual pull step in normal operation. If the model is ever unavailable anyway (e.g. `ollama-warmup` failed, or Ollama was started outside Compose), NL-to-SPARQL queries fall back to the keyword template rather than erroring: the `except` block in `nl_to_sparql.py` catches the connection error and returns `"translation_method": "template"`. To pull manually as a fallback: `docker exec dlm-ollama ollama pull llama3.1:8b`.

### Dashboard (`dlm-dashboard`)

Built from `dashboard/Dockerfile` (base image: `python:3.11-slim`). Reads the single env var `GATEWAY_URL` (default `http://gateway:8080`) and queries the gateway's `/search/sparql` endpoint exclusively - no direct Fuseki or LakeFS access.

Five tabs (`dashboard/app.py`):

| Tab | Contents |
|---|---|
| **Catalog** | Faceted discovery: repository picker (including *All Repositories*), branch / format / entity-class filters, and a copy-paste `cesdh` snippet for the selected row |
| **Datasets** | Inventory table with title, format, validation status, owner, branch, size, and LakeFS URI |
| **Entity Classes** | Bar chart of CESDM entity classes across all ingested datasets |
| **Scenarios** | Datasets grouped by `energy:belongsToScenario` |
| **Query Console** | Raw SPARQL text editor with a **Run Query** button; results as a dataframe; HTTP error bodies shown verbatim |

A sidebar metric shows a live **Catalog Triples** count from Fuseki, refreshed on every page load.

### Documentation (`dlm-docs`)

Uses the official `squidfunk/mkdocs-material:latest` image. The project root is bind-mounted at `/docs` inside the container. MkDocs reads `mkdocs.yml` from the root and serves `docs/` as the source directory.

```yaml
volumes:
  - .:/docs
command: serve --dev-addr=0.0.0.0:8000
ports:
  - "8008:8000"
```

Editing any file under `docs/` triggers a live reload in the browser automatically. The `mkdocs.yml` at the project root controls theme, navigation, and search configuration.

---

## Python Dependencies (`src/requirements.txt`)

| Package | Pinned version | Purpose |
|---|---|---|
| `fastapi` | `0.111.0` | Web framework |
| `uvicorn[standard]` | `0.29.0` | ASGI server |
| `boto3` | `1.34.0` | S3 client for LakeFS multipart upload |
| `requests` | `2.31.0` | Sync HTTP (LakeFS REST API) |
| `httpx` | `0.27.0` | Async HTTP (Fuseki client) |
| `pyyaml` | `6.0.1` | YAML parsing |
| `openai` | `1.30.0` | LLM-to-SPARQL translation |
| `python-multipart` | `0.0.9` | FastAPI multipart form support |
| `frictionless` | `5.16.0` | Data Package validation and export |
| `h5py` | `3.11.0` | HDF5 structural validation |
| `rdflib` | `7.0.0` | RDF utilities (available for extension) |
| `pydantic-settings` | `2.2.0` | Environment variable configuration |

---

## Fuseki SPARQL Endpoints

Dataset name: `energy-ds`

| Endpoint | URL | Method | Auth |
|---|---|---|---|
| SPARQL query | `http://localhost:3030/energy-ds/sparql` | POST (`query=...`) | Basic: `admin` / `adminpassword` |
| SPARQL update | `http://localhost:3030/energy-ds/update` | POST (`update=...`) | Basic: `admin` / `adminpassword` |
| Graph store (read/write) | `http://localhost:3030/energy-ds/data` | GET / POST / PUT | Basic |

---

## Named Graphs

| Graph URI | Contents |
|---|---|
| `http://energy.ethz.ch/graph/catalog` | All dataset DCAT catalog triples, PROV-O provenance triples, entity class counts, validation status, and the scenario **metadata layer** (`scm:`/`fdb:`) produced by semantic shredding |
| `http://energy.ethz.ch/graph/scenario/{scenario_id}` | Per-scenario `ScenarioMetadata` and `SystemMetadata` triples. Auto-populated for Tier 3 YAML blueprints (the gateway extracts `scenario_id` from the file); can also be set explicitly by passing `scenario_metadata` at upload. |
| `http://energy.ethz.ch/graph/dataset/{dataset_id}` | The **CESDM system model** (entities, attributes, relations) shredded out of a YAML upload at the `scenario_content` marker - one isolated graph per dataset |

### Per-Dataset System Graph (`graph/dataset/{dataset_id}`)

On YAML ingestion the gateway splits the file at the `scenario_content` marker (engine: `src/ingestion/cesdm_yaml_to_ttl.py`). Everything **before** the marker is the scenario metadata layer and is written to the catalog graph; everything **after** it is the CESDM system model and is shredded into its own named graph keyed by `dataset_id`.

- **URI rule:** `DATASET_GRAPH_BASE + dataset_id`, i.e. `http://energy.ethz.ch/graph/dataset/{dataset_id}`. The `dataset_id` segment (e.g. `dataset_ab12cd34ef56`) guarantees one isolated graph per upload, so entities from different datasets never collide in the default graph.
- **Sub-scenarios:** a delta blueprint is inflated against its parent at ingestion time (`build_model_from_sub_scenario`), and the *full* materialized model is stored in this graph - so a query against the graph already sees the complete system, with no runtime delta merge.
- **Construction:** `build_shred_sparql()` emits a single `INSERT DATA` containing a `GRAPH <…/catalog>` block (metadata) and a `GRAPH <…/dataset/{id}>` block (system), serialized as N-Triples.

### Tying Version Control to the Semantic Layer

The catalog graph carries the LakeFS coordinates that bind each `dcat:Dataset` to a specific, immutable point in data version control:

| Property | Example value | Meaning |
|---|---|---|
| `energy:lakefsBranch` | `"main"` | The LakeFS branch the file was committed to. Combined with `dcat:title` (filename) and `energy:inRepository` it forms the `(repository, branch, filename)` uniqueness key for **active** datasets. |
| `energy:lakefsCommitId` | `"a1b2c3…"` | The LakeFS commit SHA produced by the semantic commit - pins the dataset to an exact, reproducible revision of the object store. |
| `energy:storedIn` | `"lakefs://project-alpha/main/raw/dataset_…/file.yaml"^^xsd:anyURI` | The fully-qualified LakeFS URI used by the download endpoint to fetch the bytes. `project-alpha` is the repository the dataset was uploaded to, taken from the caller's `X-CESDH-Repository` header at ingestion time. |
| `energy:inRepository` | `"project-alpha"` | The repository (project) this dataset belongs to. Written unconditionally on every dataset. Every catalog and search endpoint filters on this field, scoped by the caller's `X-CESDH-Repository` header. |

Because the **system graph** (`graph/dataset/{dataset_id}`) and the **catalog entry** share the same `dataset_id`, a single SPARQL query can join the semantic content of a dataset to its branch and commit SHA - i.e. you can ask "show me the system model for the version of `file.yaml` that was committed as `a1b2c3` on branch `main`." Superseding a dataset (`energy:supersededBy`) updates only the catalog graph; the old system graph and its LakeFS objects are intentionally preserved, so historical revisions remain queryable.

---

## RDF Namespace Prefixes

| Prefix | Full IRI |
|---|---|
| `rdf` | `http://www.w3.org/1999/02/22-rdf-syntax-ns#` |
| `owl` | `http://www.w3.org/2002/07/owl#` |
| `dcat` | `http://www.w3.org/ns/dcat#` |
| `prov` | `http://www.w3.org/ns/prov#` |
| `dcterms` | `http://purl.org/dc/terms/` |
| `xsd` | `http://www.w3.org/2001/XMLSchema#` |
| `energy` | `http://energy.ethz.ch/schema#` |
| `cesdm` | `http://www.fen-ethz.ch/ontology/2026/cesdm#` |

Defined as constants in `src/gateway/services/rdf_builder.py`.

---

## LakeFS Storage Conventions

**Repository name:** dynamic - one LakeFS repository per project, named by the caller's `X-CESDH-Repository` header (e.g. `project-alpha`, `project-beta`). There is no single shared or default repository; the platform is multi-repository native and `repository` is mandatory on every gateway call that needs it.
**Default branch:** `main`

Each repository is backed by its own dedicated MinIO bucket, named `{repository}-bucket`. `ensure_repository(repo)` in `src/gateway/services/lakefs_client.py` autoprovisions both the bucket and the LakeFS repository (`storage_namespace = s3://{repo}-bucket`) the first time a project name is used - not once at gateway startup.

**Object key format:**
```
{branch}/raw/{dataset_id}/{filename}
```

**LakeFS URI format:**
```
lakefs://{repository}/{branch}/raw/{dataset_id}/{filename}
```

**LakeFS REST API base:** `http://localhost:8000/api/v1`

**boto3 S3 client configuration** for direct uploads (example targeting the `project-alpha` repository/bucket):

```python
boto3.client(
    "s3",
    endpoint_url="http://localhost:8000",          # LakeFS S3 gateway, NOT MinIO directly
    aws_access_key_id=LAKEFS_ACCESS_KEY_ID,
    aws_secret_access_key=LAKEFS_SECRET_ACCESS_KEY,
    config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
)
# Bucket name: "project-alpha"       (the LakeFS repository name, not the MinIO bucket name)
# Key:         "{branch}/raw/{dataset_id}/{filename}"
```

---

## Upload Format Detection

The gateway infers format from the file extension. Content-Type headers are used only as a fallback.

| Extension | Format string | MIME type stored in Fuseki | Validation approach |
|---|---|---|---|
| `.json` | `json` | `application/json` | `model.import_json()` + `model.validate()` |
| `.yaml`, `.yml` | `yaml` | `application/yaml` | `model.import_yaml()` + `model.validate()` |
| `.h5`, `.hdf5` | `hdf5` | `application/x-hdf5` | `h5py` structural check only (group names vs. CESDM class names) |
| `.zip` | `datapackage` | `application/vnd.datapackage+json` | Unzip → `model.import_csv_by_class_wide()` |
| `.csv` | `csv` | `text/csv` | `model.import_csv_by_class_wide()` |
| other | `unknown` | `application/octet-stream` | Returns 422 (unrecognised format) |


---

## Next steps

- [Operate the stack](../how-to/operate-the-stack.md) - how to use these settings day to day.
- [CLI and Make](cli-and-make.md) - the commands that read them.
- [RDF vocabulary](rdf-vocabulary.md) - graph URIs and prefixes in full.
- [Storage and metadata topology](../concepts/storage-and-metadata.md) - why the topology is shaped this way.

# Energy Systems Data Hub

A semantic lakehouse for energy systems research data. Upload a model or a raw profile once; get
back a permanent identifier that anyone on FEN team can use to retrieve the exact bytes, see who
produced them and from what, and query what is *inside* the file without downloading it.

It combines versioned object storage (LakeFS over MinIO), a SPARQL knowledge graph (Apache Jena
Fuseki), and the CESDM domain validation toolbox into a single, locally runnable platform.

```
SDK / curl
    │
    ▼
Gateway (:8080)  ──►  LakeFS (:8000)  ──►  MinIO (:9000 / :9001)
    │
    ├──────────────►  Fuseki (:3030, SPARQL API only)
    └──────────────►  Ollama (:11434)  (NL-to-SPARQL)

Dashboard (:8501)   ──►  Catalog, entity charts, SPARQL console
Docs      (:8008)        MkDocs Material
```

- **Gateway** - validates uploads against the CESDM schema, coordinates storage and cataloguing
- **LakeFS** - Git-for-data: branches, commits and rollbacks for large model files
- **MinIO** - S3-compatible object store (YAML, JSON, HDF5, CSV up to several GB)
- **Fuseki** - SPARQL 1.1 triple store: DCAT catalog, PROV-O lineage, scenario metadata
- **Ollama** - local LLM for natural-language-to-SPARQL translation
- **Dashboard** - Streamlit catalog browser, scenario explorer and query console

---

## Quick start

```bash
# 1. Credentials. Required before the first boot - LakeFS auto-bootstraps its admin from these.
cp .env.example .env

# 2. Build and start. First run takes 3–6 min (Fuseki compiles; the ~5 GB LLM is pulled once).
make up

# 3. Install the Python client.
python -m pip install -e ./src/sdk
```

Then, from Python:

```python
import cesdh

result = cesdh.upload_raw(
    "my_data.csv",
    owner="your-name",
    repository="my-project",     # your project; created automatically on first use
    force_tier="generic",        # raw data, not a CESDM model
)
df = cesdh.download_to_dataframe(result["dataset_id"], "my-project")
```

**Service endpoints once running:**

| Service | URL | Notes |
|---|---|---|
| Gateway API (Swagger) | <http://localhost:8080/docs> | OpenAPI explorer for all endpoints |
| Dashboard | <http://localhost:8501> | Catalog, entity classes, scenarios, query console |
| LakeFS UI | <http://localhost:8000> | Repository browser, branches, commits |
| MinIO console | <http://localhost:9001> | Raw object storage |
| Documentation | <http://localhost:8008> | The full documentation set |
| Fuseki | <http://localhost:3030> | SPARQL API only - no web UI in the local build |

---

## Documentation

The full documentation is served at **<http://localhost:8008>** when the stack is running. Sources
are in [`docs/`](docs/).

**Start here:** [`docs/getting-started/index.md`](docs/getting-started/index.md)

| Section | What it covers |
|---|---|
| [Home](docs/index.md) | What this is, why it exists, what it can and cannot do |
| [Getting Started](docs/getting-started/index.md) | Requirements, install, first upload, verification |
| [Concepts](docs/concepts/index.md) | Repositories, branches, tiers, scenarios, the knowledge graph |
| [Tutorials](docs/tutorials/index.md) | Nine walkthroughs, in ascending order of scope |
| [How-to guides](docs/how-to/index.md) | One task at a time |
| [Reference](docs/reference/index.md) | API, SDK, RDF vocabulary, configuration, CLI, errors |
| [Contributing](docs/contributing/index.md) | Dev setup, testing, internals, design history |

---

## Repository layout

```
cesdm/                     CESDM toolbox and YAML schemas (upstream clone, gitignored)
dashboard/                 Streamlit dashboard
docker/                    Dockerfiles, Fuseki config, and the LakeFS/MinIO bind-mount data dirs
docs/                      Documentation sources (MkDocs Material)
examples_cesdh/            Runnable end-to-end examples
scripts/                   Capability demo and illustration generators
src/
  gateway/                 FastAPI application (routers, services, models)
  ingestion/               File validator, uploader, RDF shredder
  knowledge_graph/         Repository-scoping guard and URI utilities
  sdk/                     The `cesdh` client package
tests/                     unit/ (no stack needed) and integration/ (live stack)
mkdocs.yml                 Documentation config, served at :8008
Makefile                   Developer shortcuts - `make help`
```

---

## Common commands

```bash
make up                # build, start, wait for healthy, print endpoints
make down              # stop (data survives - bind mounts, not volumes)
make health            # endpoint map + live /health payload
make logs              # tail gateway logs (make logs SVC=fuseki for others)
make test              # unit tests, no stack required
make test-integration  # full pipeline against a live stack
```

Verify the whole stack end to end:

```bash
python scripts/live_capability_demo.py          # or --mock, with no Docker
```

Full reference: [`docs/reference/cli-and-make.md`](docs/reference/cli-and-make.md).

---

## Reset all data

MinIO, LakeFS and Fuseki use **host bind mounts**, not Docker volumes - `docker compose down -v`
does *not* clear them. To wipe everything while keeping the downloaded LLM:

```bash
docker compose down
rm -rf docker/minio/data/* docker/lakefs/data/* docker/fuseki/databases/energy-ds
docker compose up -d
```

To remove a single project instead, use the supported teardown:
`cesdh.delete_repository("my-project", confirm="my-project")`.

---

## Contributing

See [`docs/contributing/index.md`](docs/contributing/index.md) for development setup, the CESDM
toolbox checkout, testing, and repository conventions. `CLAUDE.md` files throughout the tree carry
sub-system context for AI coding assistants.

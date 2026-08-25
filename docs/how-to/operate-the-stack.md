# Operate the stack

Everything you need to start, inspect, reset and tear down the local platform. This page is the
single home for stack operations; the tutorials assume the stack is already running.

**Applies to:** the local Docker Compose deployment. All commands are run **from the repository root**.

---

## Requirements

| Requirement | Minimum | Why |
|---|---|---|
| Docker Desktop | 4.x with Compose V2 | Runs all eight services |
| Python | 3.11 | Gateway and SDK target 3.11; the SDK declares `>=3.9` |
| Free disk | ~8 GB | Fuseki build + LakeFS + MinIO + the ~5 GB Ollama model |
| This repository | cloned locally | Schemas, examples and the SDK are all in-tree |

Everything runs on your machine. Nothing is sent to an external service - the natural-language
search uses a local Ollama model, not a hosted API, unless you deliberately switch to OpenAI.

---

## Start the stack

**First boot only** - create the credentials file that Compose reads to auto-bootstrap the LakeFS
admin account. The defaults in `.env.example` are fine for local development:

```bash
cp .env.example .env
```

Then build and start:

```bash
docker compose up --build
```

or, equivalently, with the wait-for-healthy loop and endpoint printout built in:

```bash
make up
```

`make up` creates `.env` for you if it is missing, brings the stack up detached, polls
`GET /health` for up to five minutes, then prints the endpoint map.

The first build takes **3–6 minutes** because Fuseki is compiled locally. Subsequent starts use
cached layers.

### What "ready" looks like

Two gateway log lines confirm the two things that can fail at startup:

```
INFO src.gateway.services.cesdm_store: CESDM schema loaded: 105 classes
INFO src.gateway.services.lakefs_client: Authenticated with LakeFS as admin
```

An `ollama-warmup` service pulls the NL-to-SPARQL model (~5 GB, cached in the `ollama_data`
volume) and loads it into memory **before** the gateway is allowed to start
(`depends_on: ollama-warmup: condition: service_completed_successfully`). There is no manual pull
step.

The gateway does **not** create a LakeFS repository at startup. The platform is multi-repository
native, so nothing is provisioned until your first upload names a project - see
[Repositories and branches](../concepts/repositories-and-branches.md).

---

## Service endpoints

| Service | URL | What you use it for |
|---|---|---|
| Gateway API (Swagger) | <http://localhost:8080/docs> | Upload, search, download; interactive OpenAPI explorer |
| Dashboard | <http://localhost:8501> | Catalog browsing, entity charts, the Query Console |
| LakeFS UI | <http://localhost:8000> | Branches, commits, object browser |
| MinIO console | <http://localhost:9001> | Raw object bytes (credentials from `.env`) |
| Fuseki | <http://localhost:3030> | SPARQL API only - the local build serves no web UI |
| Documentation | <http://localhost:8008> | This site, live-reloading from `docs/` |

`make health` prints this table plus the live `/health` payload.

---

## Everyday commands

Every target is in the [`Makefile`](../reference/cli-and-make.md); `make help` lists them.

```bash
make up               # build + start + wait for healthy
make ps               # container status
make health           # endpoint map + gateway health payload
make logs             # tail gateway logs (make logs SVC=fuseki for another service)
make down             # stop the stack - data survives (bind mounts)
make restart          # down + up
make test             # unit tests, no stack needed
make test-integration # full upload -> catalog round trip, needs a live stack
make pull-model       # re-pull the Ollama model if warmup was skipped
make clean            # remove __pycache__ and .pytest_cache
```

---

## Verify the stack end-to-end

```bash
python scripts/live_capability_demo.py
```

The script probes LakeFS (`:8000`) and Fuseki (`:3030`) on startup. When both respond it runs in
**live mode**: a genuine S3 upload, a LakeFS semantic commit, a SPARQL `INSERT DATA` shred and a
live `SELECT` verification, all against a `demo-capability-demo` branch.

If the stack is not up, run the simulation instead - CESDM parsing, sub-scenario inflation and
DataFrame extraction still execute against real model files:

```bash
python scripts/live_capability_demo.py --mock    # no Docker required
```

Clean up the demo branch afterwards. The demo's own project name comes from `LAKEFS_REPO`
(default `energy-repository`) - it is just this script's repository, not a platform default:

```bash
docker exec dlm-lakefs lakectl branch delete lakefs://energy-repository/demo-capability-demo
```

Full option reference and environment-variable overrides: `src/ingestion/CLAUDE.md § Demo Script`.

---

## Inspect raw storage in MinIO

For low-level inspection of exactly what bytes are stored, open the MinIO console at
<http://localhost:9001> (credentials from your `.env`). Objects follow a governed key hierarchy:

```
{branch}/raw/{dataset_id}/{filename}          your uploaded bytes
{branch}/transformed/{dataset_id}/{filename}  RDF shredding artefacts
{branch}/analytics/{dataset_id}/{filename}    downstream derived outputs
```

Each upload mints a new `dataset_id`, so the same filename can coexist across many dataset
identifiers and nothing is ever silently overwritten.

---

## Reset the stack to an empty state

**Data does not live in Docker volumes.** MinIO and LakeFS use host bind mounts
(`docker/minio/data/`, `docker/lakefs/data/`) and Fuseki persists to
`docker/fuseki/databases/`. `docker compose down -v` therefore does **not** clear them - only
`ollama_data` (the model cache) is a named volume, and that is the one thing worth keeping.

To wipe all data while keeping the downloaded model:

```bash
docker compose down
rm -rf docker/minio/data/*
rm -rf docker/lakefs/data/*
rm -rf docker/fuseki/databases/energy-ds
docker compose up -d
```

On the next boot LakeFS re-bootstraps its admin from the same `.env` credentials, so nothing else
needs re-configuring.

> Deleting a **single project** rather than everything is a supported, safer operation:
> `cesdh.delete_repository("my-project", confirm="my-project")` tears the project down across
> Fuseki, LakeFS and MinIO together. Removing a LakeFS repository by hand strands catalog rows and
> burns the bucket name - see [Manage datasets](manage-datasets.md#delete-a-whole-project).

---

## Switch the NL-to-SPARQL backend

By default the gateway talks to the bundled Ollama container. To use OpenAI instead, set these in
`.env` (or the `gateway` service's `environment:` block) and rebuild:

```
OPENAI_API_KEY=sk-...
LLM_BASE_URL=
```

Leaving `LLM_BASE_URL` empty makes the gateway fall back to the OpenAI client. No code changes are
needed. Full variable reference: [Configuration](../reference/configuration.md#gateway-environment-variables).

---

## Next steps

- [Guided tour for energy modellers](../tutorials/01-guided-tour.md) - all three layers in one sitting.
- [Troubleshooting](troubleshooting.md) - what to do when something above does not behave.
- [Configuration reference](../reference/configuration.md) - every environment variable, port and credential.
- [CLI and Make reference](../reference/cli-and-make.md) - every target and script flag.

# CLI and Make reference

Every command-line entry point in the repository. All run **from the repository root**.

---

## Make targets

`make help` prints this list. Overridable variables: `COMPOSE` (default `docker compose`),
`PYTHON` (default `python3`), `OLLAMA_MODEL` (default `llama3.1:8b`).

| Target | What it does |
|---|---|
| `make help` | List all targets (the default goal) |
| `make up` | Create `.env` from `.env.example` if missing, `docker compose up --build -d`, then poll `GET /health` for up to 5 minutes and print the endpoint map |
| `make down` | Stop the stack. **Data survives** - LakeFS, MinIO and Fuseki use host bind mounts |
| `make restart` | `down` then `up` |
| `make ps` | Container status |
| `make logs` | Tail gateway logs. `make logs SVC=fuseki` for another service |
| `make health` | Print the endpoint map and the live `/health` payload |
| `make pull-model` | `docker exec dlm-ollama ollama pull llama3.1:8b` - a manual fallback if `ollama-warmup` did not run |
| `make test` | Alias for `test-unit` |
| `make test-unit` | `pytest tests/unit/ -q` - no Docker stack required |
| `make test-integration` | `pytest tests/integration/ -m integration -q` - needs a live stack |
| `make clean` | Remove `__pycache__` and `.pytest_cache` directories |

---

## `scripts/live_capability_demo.py`

Exercises all three capability layers end to end. Auto-probes LakeFS (`:8000`) and Fuseki (`:3030`)
at startup: if both respond it runs live, otherwise use `--mock`.

```bash
python scripts/live_capability_demo.py            # live, against the running stack
python scripts/live_capability_demo.py --mock     # simulation; no Docker required
```

In live mode it performs a genuine S3 upload, a LakeFS semantic commit, a SPARQL `INSERT DATA`
shred, and a live `SELECT` verification against the `demo-capability-demo` branch. In `--mock` mode
CESDM parsing, sub-scenario inflation and DataFrame extraction still run against real model files.

**Environment overrides:**

| Variable | Default | Purpose |
|---|---|---|
| `LAKEFS_REPO` | `energy-repository` | The demo's own project name. Not a platform default |
| `DEMO_REPOSITORY` | `$LAKEFS_REPO` | Override the `X-CESDH-Repository` value independently |

Credentials and URLs are read from `.env`. Clean up afterwards:

```bash
docker exec dlm-lakefs lakectl branch delete lakefs://energy-repository/demo-capability-demo
```

Full option reference: `src/ingestion/CLAUDE.md § Demo Script`.

---

## Runnable examples

Under `examples_cesdh/`, in ascending order of scope. Each requires a running stack and an installed
SDK.

| Script | Minutes | Covers |
|---|---|---|
| `quickstart.py` | 2 | Upload → search → download → verify, in four calls |
| `raw_data_hub_lifecycle.py` | 5 | Real open data (PVGIS / OPSD), DCAT metadata, catalog queries |
| `multi_researcher_cesdm_workflow.py` | 10 | CESDM scenarios, delta blueprints, A → B → C lineage |
| `project_tutorial_ch_neighbours.py` | 10 | A 5-country model exported seven ways and ingested on a per-run branch |
| `../user-guide-example-run.py` | 15 | The full API surface, section by section. Run with `python -i` |

---

## CESDM toolbox scripts

Inside `cesdm/sweet-cosi-cesdm/`, with that project's own virtualenv activated:

```bash
python examples/example_in_readme.py                    # full README-style workflow
python examples/example_simple.py                       # small multi-carrier system
python examples/example_multienergy.py
python examples/example_hydro_reservoir_plant.py
python examples/example_explore_cesdm_model.py
python examples/example_import_pypsa.py                 # requires the [pypsa] extra
python examples/example_import_tyndp.py
python examples/example_agent_based_prosumer_model.py   # agent-based extension
python examples/tutorial_ch_neighbours.py               # the 5-country model
```

Building the toolbox's own Sphinx docs (two independent source trees):

```bash
cd cesdm/sweet-cosi-cesdm/doc/simple      # or doc/detailed
make html                                  # output: _build/html/index.html
```

---

## Documentation

```bash
docker compose up documentation      # live reload at http://localhost:8008
mkdocs build --strict                # standalone build; fails on broken links
```

---

## Next steps

- [Operate the stack](../how-to/operate-the-stack.md) - when to use which of the above.
- [Configuration](configuration.md) - every environment variable these commands read.

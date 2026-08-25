# Contributing

Development setup, testing, and the conventions this repository follows.

---

## Development setup

```bash
git clone <this repository>
cd idm

cp .env.example .env
make up                                  # build and start the stack

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ./src/sdk       # the client package, editable
```

### The CESDM toolbox is a separate checkout

`cesdm/` is **gitignored by this repository**. It is a clone of the external
[`sweet-cosi-cesdm`](https://github.com/demirayt/sweet-cosi-cesdm) project, pulled and updated
independently, and it is not part of this repository's git history.

```bash
cd cesdm/sweet-cosi-cesdm
python3 -m venv .sweet-cosi-cesdm && source .sweet-cosi-cesdm/bin/activate
python -m pip install --upgrade pip setuptools wheel
pip install -e .                 # core only
pip install -e ".[all]"          # everything: pypsa, excel, parquet, docs, dev
```

Extras: `[pypsa]` (PyPSA importer), `[excel]` (openpyxl export), `[parquet]` (pyarrow),
`[docs]` (Sphinx), `[dev]` (pytest, ruff, black).

`cesdm/scenario_package/` is a separate, independently-maintained scenario-management extension used
by the gateway's ingestion pipeline. It holds `cesdm_toolbox_upgrade.py`,
`tools/scenario_manager.py` and `tools/cesdm_yaml_to_ttl.py`.

---

## Running tests

```bash
make test               # tests/unit - no Docker stack required
make test-integration   # tests/integration - needs a live stack
```

Configuration lives in `pytest.ini` at the repository root. Unit tests must stay stack-free so they
can run in CI; anything needing MinIO, LakeFS or Fuseki belongs in `tests/integration/` behind the
`integration` marker.

---

## Repository layout

```
cesdm/                     CESDM toolbox and YAML schemas (upstream, gitignored)
dashboard/                 Streamlit dashboard (app.py, Dockerfile)
docker/                    Dockerfiles, Fuseki TDB2 config, and the LakeFS/MinIO bind-mount data dirs
docs/                      This documentation set (MkDocs Material)
examples_cesdh/            Runnable end-to-end examples
scripts/                   Capability demo, illustration generators
src/
  gateway/                 FastAPI application - routers, services, models
  ingestion/               File validator, uploader, RDF shredder
  knowledge_graph/         Repository-scoping guard and URI utilities
  sdk/                     The `cesdh` client package
tests/unit, tests/integration
mkdocs.yml                 Documentation config (served at :8008)
Makefile                   Developer shortcuts
```

---

## Conventions

**Infrastructure changes** must be reflected across MinIO, LakeFS and Fuseki simultaneously - a new
environment variable or network hook in one service usually needs a counterpart in the others.

**LakeFS operations** use the version-control vocabulary (branch, commit, merge, tag) rather than
git terminology when talking to the API.

**Multi-repository is non-negotiable.** Every function that touches storage or the catalog takes an
explicit `repo` / `repository` argument. There is no default and no fallback; see
[Migration notes](migration-notes.md).

**Heterogeneous archives** must never be routed blindly to a single parser. Every inner file type in
a ZIP is extracted and evaluated by its matching validation engine, so no metadata or supplementary
file is dropped. Implemented in `src/ingestion/validator.py::_validate_zip_contents`.

**Tier classification is implicit.** No explicit schema tags or format declarations may be required
from uploaders; classification comes from structural fingerprinting, with `force_tier` as the
manual escape hatch.

**Ingestion is atomic.** A failing Fuseki metadata write must trigger a synchronous physical storage
rollback via `rollback_upload(repo, …)`.

---

## Documentation

Editorial rules for each documentation layer, and how to build the site locally, are in
[Documentation guidelines](documentation.md).

---

## Pages in this section

| Page | What it covers |
|---|---|
| [Documentation guidelines](documentation.md) | Editorial rules per layer, how to build and validate the site |
| [Internals](internals.md) | Source map, ingestion pipeline order, deepcopy pattern, testing |
| [Design history](design-history.md) | Superseded approaches, fixed bugs, project origins |
| [Migration notes](migration-notes.md) | Single- to multi-repository, CESDM V3 to V4 |
| [Roadmap](roadmap.md) | Planned work - the NAS phase, authentication, large-file handling |

---

## Next steps

- [Documentation guidelines](documentation.md) - before editing any page.
- [Internals](internals.md) - the source map and ingestion pipeline order.
- [Reference](../reference/index.md) - the API and SDK surfaces you will be changing.

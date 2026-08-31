# scripts/ - Executable Demo & Utility Scripts

Scripts in this directory target the running Docker stack and are the canonical way to demonstrate and verify end-to-end platform behaviour outside of the automated test suite. For platform-wide context see the root `CLAUDE.md`; for SDK method signatures see `src/sdk/CLAUDE.md`.

## Integration Standard

All scripts must interface with the platform via the `cesdh` functional package (`import cesdh`). Raw HTTP calls directly to gateway endpoints, LakeFS REST API, or Fuseki SPARQL Update are prohibited except for pre-flight infrastructure operations that the SDK does not yet expose (e.g., LakeFS branch creation). Any such exception must be clearly labelled with a comment explaining why the SDK does not cover it.

This does not apply to static documentation-asset generators (`generate_provenance_diagram.py`, `generate_docs_illustrations.py`) - they never touch the running stack, so there is nothing for `cesdh` to mediate.

## Scripts

| File | Purpose |
|---|---|
| `live_capability_demo.py` | End-to-end capability demo - validates CESDM sample files, uploads via SDK, shreds to Fuseki, inflates sub-scenario delta, dumps entity-attribute DataFrame. Targets the Docker stack by default; falls back to simulation with `--mock`. |
| `generate_provenance_diagram.py` | Renders `docs/assets/provenance_lineage_diagram.png` (matplotlib) - static provenance DAG illustration. |
| `generate_docs_illustrations.py` | Renders all five documentation illustrations as hand-built SVG (stdlib only, no new dependency) to `docs/assets/illustrations/`: the home-page platform overview (`illustration_0`, a landscape IN -> HUB -> OUT triptych with CESDM upstream), plus CH & Neighbours data flow, the 5-Minute Proof pipeline, the raw-data lifecycle and multi-researcher lineage. Illustration 0 uses its own absolute-position helpers; 1-4 use the strictly-vertical `Builder`. Node/edge labels are checked against the real `ScenarioManager`/`cesdh` API, not aspirational function names. |

## Running the Demo

```bash
# From repo root - auto-detects Docker stack
python scripts/live_capability_demo.py

# Simulation mode (no Docker required)
python scripts/live_capability_demo.py --mock
```

**Requirements:** Docker Compose stack running (`docker compose up`); Python deps: `pip install requests boto3 pandas pyyaml`.

**Branch cleanup after live run:**

```bash
docker exec dlm-lakefs lakectl branch delete lakefs://energy-repository/demo-capability-demo
```

## Environment Overrides

Service URLs are read from `.env` (same file as docker-compose), then from environment variables. Override any of:

| Variable | Default | Purpose |
|---|---|---|
| `GATEWAY_URL` | `http://localhost:8080` | SDK gateway target |
| `LAKEFS_URL` | `http://localhost:8000` | Pre-flight branch creation only |
| `LAKEFS_REPO` | `energy-repository` | LakeFS repository name |
| `LAKEFS_ACCESS_KEY_ID` | `lakefs_access_key` | LakeFS credentials |
| `LAKEFS_SECRET_ACCESS_KEY` | `lakefs_secret_key` | LakeFS credentials |

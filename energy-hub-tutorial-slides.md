---
marp: true
theme: gaia
paginate: true
backgroundColor: #ffffff
style: |
  section {
    font-size: 1.1em;
  }
  section.lead h1 {
    font-size: 2.2em;
  }
  code {
    font-size: 0.85em;
  }
  blockquote {
    border-left: 4px solid #0078d4;
    background: #f0f7ff;
    padding: 0.5em 1em;
    margin: 0.5em 0;
  }
---

<!-- _class: lead -->

# Energy Systems Data Hub
## Hands-On Interactive Tutorial

`user-guide-example-run.py`

**Team walkthrough** · Energy Systems DLM Platform

---

## Agenda

1. **Overview** : What the platform does and why it matters
2. **Prerequisites** : What you need before running anything
3. **The Workflow** : How to launch and run the session
4. **Code Deep-Dive** : Section-by-section breakdown
5. **Troubleshooting & Tips** : Common pitfalls

<!--
Speaker notes: This deck walks through the interactive tutorial script step by step.
Each section maps directly to a code block in user-guide-example-run.py.
Encourage the team to run along in a live terminal.
-->

---

<!-- _class: lead -->

# Part 1: Overview

---

## What Is the Energy Systems Data Hub?

A **Semantic Lakehouse** platform for managing energy systems data at scale.

| Layer | System | Role |
|---|---|---|
| Object storage | **MinIO** | Raw file storage |
| Version control | **LakeFS** | Git-for-data, branching |
| Knowledge graph | **Apache Fuseki** | SPARQL / RDF catalog |
| SDK | **`cesdh`** | Python interface hiding everything above |

> **Key idea:** You never interact with LakeFS, MinIO, or Fuseki directly. The `cesdh` SDK is your only entry point.

<!--
Speaker notes: LakeFS gives you branching and versioning for data files the same way git does for code.
Fuseki stores semantic metadata : who uploaded what, which scenario it belongs to, what it was derived from.
The SDK wraps both systems so researchers see a clean Python API.
-->

---

## Why Does It Matter?

**Problems it solves for energy researchers:**

- Large simulation inputs scattered across local drives with no version history
- No way to link simulation *results* back to the *inputs* that produced them
- Scenario comparisons require manual file tracking
- No reproducibility audit trail

**What the platform gives you:**

- Every file is versioned and checksummed in LakeFS
- Scenario membership and derivation chains are stored as RDF triples
- All lineage is queryable via SPARQL (or high-level SDK helpers)
- A branch = an isolated, reproducible experiment workspace

<!--
Speaker notes: Emphasize that the platform is designed specifically for the TYNDP and CESDM workflows
the team already uses : it meets researchers where they are, not the other way around.
-->

---

<!-- _class: lead -->

# Part 2: Prerequisites

---

## What You Need Locally

### 1. Docker stack running

```bash
# First time only : copy env template
cp .env.example .env

# Build and start all services
docker compose -f docker-compose.yml up --build
```

| Service | URL |
|---|---|
| Gateway API (Swagger) | `http://localhost:8080/docs` |
| LakeFS UI | `http://localhost:8000` |
| Fuseki SPARQL | `http://localhost:3030` |
| Streamlit Dashboard | `http://localhost:8501` |

<!--
Speaker notes: The stack starts LakeFS, MinIO, Fuseki, Ollama, the FastAPI gateway, and Streamlit.
Admin credentials are auto-bootstrapped from .env : no wizard step needed.
-->

---

## What You Need Locally (cont.)

### 2. SDK installed

```bash
pip install -e src/sdk
# OR add src/ to PYTHONPATH if developing locally
```

### 3. Ollama model (for NL search in Section 8)

An `ollama-warmup` Compose service pulls the model (~5 GB, cached in a named volume) and loads it into memory automatically - the gateway will not report healthy until this finishes, so no manual pull step is needed.

### 4. Your input files

Ensure the TYNDP and CESDM YAML/HDF5 output directories are present under `cesdm/sweet-cosi-cesdm/`.

<!--
Speaker notes: The SDK install is editable (-e) so any local changes to src/sdk propagate immediately.
The ollama-warmup service pull is slow the first time (~5 GB); the gateway waits for it before
reporting healthy, so give the stack a few extra minutes on the very first `up`.
-->

---

<!-- _class: lead -->

# Part 3: The Workflow

---

## Launching the Interactive Session

The script is designed to be run **section by section**, not end-to-end.

### Option A: Interactive Python (`-i` flag)

```bash
python -i user-guide-example-run.py
```

The interpreter drops into a REPL after the script completes, with all variables in scope. Paste sections one at a time.

### Option B: Jupyter / VS Code Notebook

Copy and paste each `# SECTION` block into its own cell.

> **Recommended:** Option A for live demos; Option B for exploratory analysis with inline output.

<!--
Speaker notes: The -i flag is the key insight here: you get a live REPL with all variables already defined.
This means dataset IDs, branch names, and DataFrames from earlier sections are available in later sections.
-->

---

## Session Lifecycle at a Glance

```
Launch python -i user-guide-example-run.py
        │
        ▼
Section 1  →  Upload first file, get dataset_id
        │
        ▼
Section 2  →  Upload scenario blueprint + companions
        │       bind to scenarios (at upload or retrospectively)
        │
        ▼
Section 3  →  Upload sub-scenario delta (auto-inflated)
        │
        ▼
Section 4  →  Upload simulation results + record provenance
        │
        ▼
Sections 5–8  →  Query, audit, explore, NL search
        │
        ▼
Section 9  →  Multi-repository patterns + tenant isolation
```

<!--
Speaker notes: Each section builds on the previous one. dataset_id values from earlier uploads
are used as arguments in later sections, so sections must be run in order on the first pass.
-->

---

<!-- _class: lead -->

# Part 4: Code Deep-Dive

---

## Section 1. Getting Started: Upload & Retrieve

```python
REPOSITORY = "tutorial-project"   # required on every call that reaches the gateway

result_simple = cesdh.upload_raw(
    file_path="cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/simple_hierarchical.yaml",
    owner="FEN-team",
    repository=REPOSITORY,
    branch="test_tutorial",
    version="1.0",
    force=True,
    description="Tutorial: V4 simple 3-bus multi-carrier demo system",
)
print("Uploaded:", result_simple["dataset_id"])
```

- `upload_raw()` returns a dict with `dataset_id`, `lakefs_uri`, `lakefs_commit_id` - no `branch` or `commit_sha` key (the branch is embedded in `lakefs_uri`)
- `dataset_id` is your **stable handle** for all downstream operations
- `force=True` supersedes any previous upload on the same branch
- `repository` is **required** on every call that reaches the gateway - the platform is multi-repository native, with no server-side default (see Section 9)

<!--
Speaker notes: The dataset_id is a UUID assigned at ingestion time.
It never changes even if the file is re-uploaded with force=True - the old entry is marked supersededBy.
The V4 simple demo model now lives under cesdm/sweet-cosi-cesdm/output/simple/cesdm/yaml/ - the
pre-V4 flat path output/simple/simple.yaml no longer exists.
-->

---

## Section 1 (cont.). Download Back as a DataFrame

```python
df_simple = cesdh.download_to_dataframe(result_simple["dataset_id"], repository=REPOSITORY)
print(df_simple.head())
```

> `download_to_dataframe()` auto-detects format: YAML, JSON, CSV, and HDF5 are all supported. It loads the file fully into RAM - use `download_to_file()` for large HDF5 grids (see Section 6).

<!--
Speaker notes: This round-trip verify pattern (upload then download) is a good smoke test
that the file made it through the gateway, was committed in LakeFS, and is retrievable.
-->

---

## Section 2. Scenario Lifecycle: Core Concepts

**Three binding patterns - all produce `energy:belongsToScenario` triples:**

| Pattern | When to use |
|---|---|
| `scenario_ids=` at upload time | You know the scenario ID upfront |
| `relate_data_to_scenarios()` | Retrospective - file already uploaded |
| Branch-inference (auto) | No `scenario_ids` passed; platform checks branch |

> **Explicit `scenario_ids=` always wins.** Passing it bypasses branch-inference entirely, making upload order irrelevant.

<!--
Speaker notes: The explicit binding pattern is the recommended approach for TYNDP workflows
because it makes provenance auditable and doesn't depend on what's already on the branch.
-->

---

## Section 2.1. Upload a Scenario Blueprint (Tier 3)

```python
example_TYNDP_scenario = cesdh.upload_raw(
    file_path=".../baseline_SC_NT_SY_2030_WY_2009.yaml",
    owner="FEN-team",
    repository=REPOSITORY,
    branch="test_tyndp_DE_SY_2030_WY_2009",
    version="1.0",
    force=True,
    force_tier="scenario",          # bypass fingerprinting, treat as Tier 3
    scenario_ids="baseline_SC_NT_SY_2030_WY_2009",
)
```

- `force_tier="scenario"` skips structural fingerprinting and forces Tier 3 treatment
- The gateway shreds the YAML into a named graph in Fuseki at ingestion time
- Three tiers: **Tier 3** = Scenario Blueprint, **Tier 2** = CESDM-Aligned, **Tier 1** = Generic

<!--
Speaker notes: Structural fingerprinting uses key-pattern matching to auto-classify files.
force_tier is an escape hatch for files that don't match the expected patterns
(e.g., non-standard topology keys or CESDM files structured unusually).
-->

---

## Section 2.2 & 2.3. Companion File + Multi-Scenario HDF5

**Tier 2 companion (order-independent):**
```python
cesdh.upload_raw(
    ...,
    repository=REPOSITORY,
    force_tier="cesdm",
    scenario_ids="baseline_SC_NT_SY_2030_WY_2009",  # same scenario as blueprint
)
```

**HDF5 shared across TWO scenarios simultaneously:**
```python
cesdh.upload_raw(
    ...,
    repository=REPOSITORY,
    force_tier="generic",
    scenario_ids=[                           # list = multi-scenario binding
        "baseline_SC_NT_SY_2030_WY_2009",
        "baseline_SC_DE_SY_2030_WY_2009",
    ],
)
```

> One physical file can belong to **multiple scenarios** with zero duplication. Each entry writes one independent triple.

<!--
Speaker notes: The multi-scenario binding is key for shared profile files like HDF5 matrices
that are used identically by multiple scenario variants. No need to duplicate the file.
-->

---

## Section 2.4. Retrospective Binding

Add scenario links **after** the file is already uploaded:

```python
# Single scenario
cesdh.relate_data_to_scenarios(profile_did, "baseline_SC_NT_SY_2030_WY_2040", repository=REPOSITORY)

# Multiple scenarios in one call
cesdh.relate_data_to_scenarios(
    profile_did,
    ["baseline_SC_NT_SY_2035_WY_2012", "baseline_SC_DE_SY_2035_WY_2012"],
    repository=REPOSITORY,
)
```

> **Idempotent:** Passing an already-linked scenario ID is a no-op. SPARQL `INSERT DATA` never duplicates triples.

<!--
Speaker notes: Retrospective binding is useful when the scenario plan evolves after initial ingestion.
Researchers can bind files to newly created scenarios without re-uploading anything.
-->

---

## Section 2.5. Scoped Correction: Unlink a Scenario

Undo a single mistaken binding without touching anything else:

```python
cesdh.unlink_data_from_scenario(
    profile_did,
    "baseline_SC_NT_SY_2030_WY_2040",   # typo - remove this one triple only
    repository=REPOSITORY,
)
```

**What this touches:**
- Removes exactly **one** `energy:belongsToScenario` triple
- Physical file in LakeFS: **untouched**
- All other scenario links: **untouched**
- The scenario graph itself: **untouched**

> Bulk relationship wipes are **prohibited** to preserve lineage integrity.

<!--
Speaker notes: The scoped correction design is intentional - it prevents accidental data loss
while still allowing targeted fixes. The DELETE DATA SPARQL is idempotent so repeating the call is safe.
-->

---

## Section 3 - Sub-Scenarios: Delta Inflation

A sub-scenario YAML stores **only a delta** (not a full model):

```yaml
# sub_SC_DE_SY_2030_WY_2009.yaml
added_components:   [...]
modified_components: [...]
deleted_components:  [...]
```

The gateway **inflates** the delta at ingestion time:

```
1. Load parent baseline from SCENARIO_BASE_DIR on disk
2. Apply delta via build_model_from_sub_scenario()
3. Shred the full inflated model into Fuseki named graph
```

```python
cesdh.upload_raw(..., repository=REPOSITORY, force_tier="scenario")  # triggers delta inflation

nodes_subscenario = cesdh.get_system_nodes(sub_did, repository=REPOSITORY)
print(nodes_subscenario.groupby("entity_class").size())
```

> **Requirement:** parent baseline must be uploaded **before** the sub-scenario.

<!--
Speaker notes: The raw delta YAML is never stored in Fuseki - only the full inflated model.
This means sub-scenarios are queried identically to baselines: no special handling needed downstream.
-->

---

## Section 4 - Data Provenance: Recording Simulation Results

Link outputs back to the inputs that produced them:

```python
result_buses = cesdh.upload_raw(
    file_path=".../resources/BaseEntities/ElectricalBus.csv",
    owner="FEN-team",
    repository=REPOSITORY,
    branch="test_tyndp_DE_SY_2030_WY_2009",
    force_tier="generic",                    # analysis output, not a CESDM shape to validate
    derived_from=[                           # input dataset IDs
        example_TYNDP["dataset_id"],
        example_TYNDP_h5["dataset_id"],
    ],
    run_id="tutorial_run_20260623",          # groups outputs from same run
)
```

- `derived_from=` writes `prov:wasDerivedFrom` triples to Fuseki
- `run_id=` groups multiple outputs under a single **PROV-O Activity** node
- `force_tier="generic"` avoids re-triggering CESDM schema validation on what is now an analysis output, not raw input data
- Query "what files did run X produce?" using `get_scenario_lineage()`

<!--
Speaker notes: The run_id is a free-form string - use a date or experiment identifier.
It enables post-hoc auditing: "show me all outputs from the Friday calibration run."
-->

---

## Section 5.1 & 5.2 - SDK Helpers: Explore Without Writing SPARQL

**All active scenarios:**
```python
scenarios = cesdh.scenario_summary(repository=REPOSITORY)
print(scenarios[["scenario_id", "target_year", "geographic_region", "dataset_count"]])
```

**Entity inventory for any dataset:**
```python
base_nodes = cesdh.get_system_nodes(baseline_did, repository=REPOSITORY)
print(base_nodes.groupby("entity_class").size().sort_values(ascending=False))
```

> `get_system_nodes()` works for both baselines **and** sub-scenarios. The raw `list_entities()` returns empty for sub-scenario deltas - always prefer `get_system_nodes()`.

<!--
Speaker notes: These helpers return Pandas DataFrames immediately - researchers can use
standard DataFrame operations (groupby, merge, query) without learning SPARQL.
-->

---

## Section 5.3 & 5.4 - Comparing Baseline vs Sub-Scenario

**Entity diff:**
```python
added   = set(sub_nodes["entity_id"]) - set(base_nodes["entity_id"])
removed = set(base_nodes["entity_id"]) - set(sub_nodes["entity_id"])
print(f"Added: {len(added)}, Removed: {len(removed)}")
```

**Attribute comparison (long-format):**
```python
# annual_energy_demand lives on the Demand.DispatchView representation entity in
# V4, not on the DemandUnit asset itself - pass repository= (required) and target
# the view class that actually carries the operational attribute.
base_attrs = cesdh.get_entity_attributes(baseline_did, repository=REPOSITORY, entity_class="Demand.DispatchView")
sub_attrs  = cesdh.get_entity_attributes(sub_did,      repository=REPOSITORY, entity_class="Demand.DispatchView")

changed = (
    base_attrs.query("attribute == 'annual_energy_demand'")
    .merge(sub_attrs.query("attribute == 'annual_energy_demand'"),
           on="entity_id", suffixes=("_base", "_sub"))
    .query("value_base != value_sub")
)
```

<!--
Speaker notes: The attribute comparison pattern is the standard way to validate
that a sub-scenario delta changed exactly the entities it was supposed to change.
-->

---

## Section 5.5 - Full Lineage Query

```python
lineage = cesdh.get_scenario_lineage("baseline_SC_NT_SY_2030_WY_2009", repository=REPOSITORY)
print(lineage[["dataset_id", "title", "scenario_id",
               "parent_scenario_id", "parent_dataset_ids",
               "activity_id"]].to_string(index=False))
```

**Columns returned:**

| Column | Description |
|---|---|
| `scenario_id` | Which scenario this dataset belongs to |
| `parent_scenario_id` | Baseline for sub-scenario rows; `None` for root |
| `parent_dataset_ids` | Pipe-separated inputs from `derived_from=` |
| `activity_id` | PROV-O Activity (from `run_id=`) |

<!--
Speaker notes: This single call gives a complete picture of who uploaded what,
what it was derived from, and which run produced it. Key for reproducibility audits.
-->

---

## Section 5.6 - Cross-Branch File Audit

```python
# Extract the repository-relative path from the LakeFS URI
lakefs_uri = example_TYNDP_scenario["lakefs_uri"]
# "lakefs://energy-repository/{branch}/raw/{dataset_id}/{filename}"
baseline_lakefs_path = "/".join(lakefs_uri.split("/")[4:])

history = cesdh.get_file_branches_history(baseline_lakefs_path, repository=REPOSITORY)
print(history[["branch", "owner", "checksum", "size_bytes", "last_modified"]])

# Include superseded (force=True re-uploads) in the full chain
history_full = cesdh.get_file_branches_history(
    baseline_lakefs_path, repository=REPOSITORY, include_superseded=True
)
```

> **Use this to detect accidental re-uploads:** rows with identical `checksum` values are bitwise-identical copies across branches.

<!--
Speaker notes: The checksum-based deduplication check is useful for storage audits
and for catching cases where the same file was uploaded redundantly to multiple branches.
-->

---

## Section 5.7 - Branch Changes Summary

```python
changes = cesdh.get_branch_changes(branch="test_tyndp_DE_SY_2030_WY_2009", repository=REPOSITORY, base="main")
print(changes)

added_files = changes[changes["type"] == "added"]
print(added_files[["path", "size_bytes", "last_modified"]])
```

**Columns:**

| Column | Description |
|---|---|
| `path` | LakeFS object path (`raw/{dataset_id}/{filename}`) |
| `type` | Always `"added"` (active, non-superseded uploads) |
| `size_bytes` | Physical file size |
| `last_modified` | ISO-8601 ingestion timestamp |

<!--
Speaker notes: This function reads from the Fuseki semantic catalog rather than a raw LakeFS diff.
It shows what researchers intentionally uploaded to this branch - not internal LakeFS commit metadata.
-->

---

## Section 6 - Working with Large HDF5 Files

> For HDF5 files too large to load into RAM, **never use `download_to_dataframe()`**. Stream to disk first.

```python
# Step 1: stream to disk in chunks
cesdh.download_to_file(
    example_TYNDP_h5["dataset_id"],
    destination="./cache_local.h5",
    repository=REPOSITORY,
)

# Step 2: open only the arrays you need with h5py
with h5py.File("./cache_local.h5", "r") as f:
    print("Top-level keys:", list(f.keys()))
    sample = f["series_names"][:10]   # slice - don't load the full grid
    print("Sample series names:", sample)
```

`h5py` slicing (`[start:end]`) reads only the requested rows from disk.

<!--
Speaker notes: TYNDP hourly profile matrices can be hundreds of MB to several GB.
The h5py lazy-slice pattern avoids OOM errors by reading only what's needed.
Always profile memory before calling download_to_dataframe() on an unknown HDF5 file.
-->

---

## Section 7 - Direct SPARQL (Advanced)

Use `cesdh.sparql()` when the SDK helpers don't cover your query:

```python
results = cesdh.sparql(f"""
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?cls (COUNT(?entity) AS ?n) WHERE {{
  GRAPH <http://energy.ethz.ch/graph/dataset/{baseline_did}> {{
    ?entity rdf:type ?cls .
  }}
}} GROUP BY ?cls ORDER BY DESC(?n)""", repository=REPOSITORY)

df_counts = pd.DataFrame(results["results"])
print(df_counts)
```

**Three rules for raw SPARQL:**

1. Declare **all** prefixes - Fuseki never injects defaults (missing prefix → 503)
2. Dataset IRI pattern: `energy:{dataset_id}` (not `energy:dataset/{id}`)
3. `results["results"]` is already a flat list of dicts - no `["bindings"]` unwrap

<!--
Speaker notes: The most common raw SPARQL mistake is forgetting the rdf: prefix declaration.
Fuseki returns a 503 with a "prefix not declared" message in the logs - check there first.
-->

---

## Section 8 - Natural Language Search (Experimental)

```python
results_nl = cesdh.search(
    "hydrogen bus and fuel cell conversion unit in this repository",
    repository=REPOSITORY,
    limit=5,
    timeout=180,    # first call: model cold-start can take 2-3 min
)
for hit in results_nl.get("results", []):
    print(" -", hit)
```

> **Powered by `llama3.1:8b` via Ollama.** The first call in a session is slow (up to 3 minutes) while the model loads. Subsequent calls in the same session are fast.

**When to use NL search vs. alternatives:**

| Approach | Best for |
|---|---|
| NL search | Exploratory discovery, imprecise queries |
| SDK helpers (Section 5) | Known query patterns, DataFrame output |
| Direct SPARQL (Section 7) | Precise, complex graph queries |

<!--
Speaker notes: NL search uses a prefix-injection safety net for small models to reduce hallucinated SPARQL.
For production analytical workflows, prefer SDK helpers or direct SPARQL for reliability and speed.
-->

---

## Section 9 - Multi-Repository Architecture

Every research project gets its own isolated LakeFS repository + dedicated MinIO bucket (autoprovisioned as `{repository}-bucket` on first use). There is **no server-side default** - `repository` is required everywhere.

**Two equivalent ways to specify it:**

```python
# A. One client bound to one project for its whole lifetime
from cesdh import CESDHClient
client_alpha = CESDHClient(repository="project-alpha")

# B. repository= on every function call in the cesdh functional API
cesdh.upload_raw(file_path, owner="alice", repository="project-beta")
```

> All repositories share one Fuseki knowledge graph, but every catalog, search, and dataset endpoint requires `X-CESDH-Repository` and scopes its results to that one repository.

<!--
Speaker notes: There is no per-call override on a CESDHClient instance - to work with two
projects, construct two clients, or use the functional API's repository= argument twice.
-->

---

## Section 9 (cont.) - Tenant Isolation

```python
beta_ids = {d["dataset_id"] for d in client_beta.list_datasets(limit=50)}
assert dataset_alpha not in beta_ids   # never leaks across projects

client_beta.download_to_dataframe(dataset_alpha, file_type="yaml")
# → 404, even though dataset_alpha is a real, existing dataset_id
```

- A caller scoped to `project-beta` gets a **404** on `project-alpha`'s `dataset_id` - not silently empty results
- There is no cross-repository / "all projects" query mode through the normal endpoints
- Every dataset also gets a canonical alias IRI: `<.../resource/repository/{repo}/dataset/{id}>`

<!--
Speaker notes: This is the guarantee to demonstrate live if time allows - it is the platform's
strongest security property and the reason every SDK call takes repository as a required,
non-optional argument rather than a convenience default.
-->

---

<!-- _class: lead -->

# Part 5: Troubleshooting & Tips

---

## Common Pitfalls

### Gateway / stack not reachable
```bash
# Check all services are healthy
docker compose ps

# Tail gateway logs
docker compose logs -f gateway
```

> If `POST /ingress/upload` returns 503, Fuseki is likely still starting up. Wait 30 seconds and retry.

### SDK import error
```bash
pip install -e src/sdk
# or
export PYTHONPATH="$(pwd)/src:$PYTHONPATH"
```

<!--
Speaker notes: The most common first-run issue is Fuseki taking longer than expected to initialize.
The gateway has a health check on GET /health - wait until it returns 200 before running the script.
-->

---

## Common Pitfalls (cont.)

### SPARQL prefix 503 error
```python
# WRONG - rdf: not declared
SELECT ?type WHERE { ?x rdf:type ?type }

# CORRECT - always declare every prefix you use
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?type WHERE { ?x rdf:type ?type }
```

### Sub-scenario upload succeeds but the graph holds zero entities
- Parent resolution is a **filesystem lookup**, not a catalog lookup - uploading the baseline via `cesdh` does NOT make it resolvable
- The gateway globs `SCENARIO_BASE_DIR` (mounted read-only at `/app/scenarios`) for `{reference_scenario_id}.yaml`
- `docker-compose.yml` maps `./cesdm/sweet-cosi-cesdm/data -> /app/scenarios:ro`, and that directory ships empty - **stage the baseline blueprint into it yourself first** (`shutil.copyfile(...)`), a one-time, idempotent infrastructure step

### `download_to_dataframe()` returns empty DataFrame for a sub-scenario
- Sub-scenario YAMLs contain only a delta; use `get_system_nodes()` instead

<!--
Speaker notes: This is the single most common stumbling block in the whole tutorial. The upload
call itself never errors - it returns success and logs "raw delta injection blocked" instead. Check
docker exec dlm-gateway ls /app/scenarios to confirm the staged file is actually visible in the container.
-->

---

## Tips for a Smooth Session

> **Keep `dataset_id` values.** They are your stable handles. If you lose them, run `cesdh.get_branch_changes(branch="your-branch", repository=REPOSITORY)` to recover them.

> **Use `force=True` freely during development.** It marks the old upload as superseded - it does not delete the physical file. You can always recover earlier versions.

> **Run sections independently.** Each section's variables are scoped; paste only what you need into the REPL.

> **NL search warmup.** Run a throwaway `cesdh.search("test", repository=REPOSITORY, timeout=180)` at session start so the model is warm before your real query.

> **Check `result["results"]` shape before calling `pd.DataFrame()`.** An empty result set is `{"results": [], "result_count": 0}` - not `None`.

<!--
Speaker notes: The "keep dataset_id values" tip is the most important operational advice.
Consider logging them to a file or notebook cell output at the top of each session.
-->

---

## Quick Reference Card

```python
# repository is REQUIRED on every call below - no server-side default (Section 9)

# Upload
result = cesdh.upload_raw(file_path, owner, repository, branch, version,
                           force=True, description="...",
                           force_tier="generic"|"cesdm"|"scenario",
                           scenario_ids="id" | ["id1","id2"],
                           derived_from=[did1, did2], run_id="...")

# Download
df    = cesdh.download_to_dataframe(dataset_id, repository=repository)
cesdh.download_to_file(dataset_id, destination="./local.h5", repository=repository)

# Scenario management
cesdh.relate_data_to_scenarios(dataset_id, scenario_ids, repository=repository)
cesdh.unlink_data_from_scenario(dataset_id, scenario_id, repository=repository)

# Explore
cesdh.scenario_summary(repository=repository)
cesdh.get_system_nodes(dataset_id, repository=repository)
cesdh.get_entity_attributes(dataset_id, repository=repository, entity_class="...")
cesdh.get_scenario_lineage(scenario_id, repository=repository)
cesdh.get_file_branches_history(lakefs_path, repository=repository, include_superseded=False)
cesdh.get_branch_changes(branch, repository=repository, base="main")

# Power user
cesdh.sparql("PREFIX ... SELECT ...", repository=repository)
cesdh.search("plain text question", repository=repository, limit=5, timeout=180)

# Multi-repository client (one client bound to one project for its lifetime)
from cesdh import CESDHClient
client = CESDHClient(repository="project-alpha")
```

<!--
Speaker notes: Print this slide and keep it handy during the session.
Every function shown here returns either a dict or a Pandas DataFrame.
-->

---

<!-- _class: lead -->

# Thank You

**Questions?**

---
Script: `user-guide-example-run.py`
Docs: `http://localhost:8008`
Swagger: `http://localhost:8080/docs`
Dashboard: `http://localhost:8501`

<!--
Speaker notes: Point the team to the local docs server for the full API reference
and to the Streamlit dashboard for a visual view of the catalog without writing code.
-->

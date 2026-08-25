# Energy Systems Data Hub

**A semantic lakehouse for energy systems research data.** Upload a model or a raw profile once;
get back a permanent identifier that anyone on FEN team can use to retrieve the exact bytes, see
who produced them and from what, and query what is *inside* the file without downloading it.

![Overview of the Energy Systems Data Hub. CESDM, the Common Energy Systems Data Model, sits
upstream as a separately maintained authority that validates every upload. Files enter in three
tiers detected from their own structure: raw assets (CSV, JSON, YAML, HDF5, ZIP), CESDM data
(JSON, YAML, CSV), and scenario blueprints (YAML). The Data Hub exposes one API and writes each
upload two ways in a single transaction: LakeFS over MinIO keeps the bytes as versioned,
checksummed commits, while Apache Jena Fuseki keeps the meaning as DCAT, PROV-O and CESDM triples
queryable with SPARQL. What comes back out is a dataset_id, a DataFrame, SPARQL or plain-English
search, PROV-O lineage, and the byte-identical
file.](assets/illustrations/illustration_0_platform_overview.svg)

**How to read this:** files come in on the left, the Hub splits every upload into *bytes* and
*meaning*, and you get both back on the right by `dataset_id` alone. CESDM sits above in dashed
outline because it is **not** part of the Hub - it is the upstream model the Hub validates against
and never modifies.

---

## Why it exists

Energy research runs on files that outlive the person who made them. A typical lab accumulates:

- `scenario_v3_final_REVISED_useThis.yaml` - and four siblings, indistinguishable by name.
- A published figure whose inputs live in someone's `~/work/` from two years ago.
- Twelve sensitivity variants of one baseline, each a full copy, none recording what changed.
- A shared drive where "does anyone have Swiss hourly irradiation?" is answered by asking around.

Object storage alone does not fix this - an S3 bucket is opaque about what is *in* a file. A
database does not fix it either - energy models are multi-GB, deeply nested, and their
relationships are graph traversals, not SQL joins. The Data Hub separates the three concerns into
three specialised layers behind one API:

| Layer | Service | What it answers |
|---|---|---|
| Validation gate | CESDM Toolbox | *Is this a valid energy system model?* |
| Object storage + version control | MinIO + LakeFS | *Which exact bytes, on which branch, at which commit?* |
| Knowledge graph | Apache Jena Fuseki | *What is inside it, and where did it come from?* |
| API | FastAPI gateway | The single entry point that coordinates all three |
| Natural-language search | Ollama (`llama3.1:8b`, local) | Plain-English questions, translated to SPARQL |
| Dashboard | Streamlit | Catalog browsing, entity charts, a SPARQL console |

---

## Who it is for

- **Researchers and modellers** who work in the energy systems domain to ensure data integrity, provenance and
  reproducibility without a naming convention nobody enforces.
- **Data curators** who publish raw profiles (irradiation series, generation curves, demand
  profiles) that others will build on.

You do **not** need prior LakeFS, SPARQL or graph-database experience. You do need Python and
Docker.

---

## What it can do

- **Ingest** YAML, JSON, CSV, HDF5 and Frictionless DataPackage ZIPs, validating CESDM models
  against the domain schema before anything is stored.
- **Classify automatically** into three tiers - generic asset, CESDM-aligned data, scenario
  blueprint - from the file's own structure, with no schema tags required from you.
- **Version everything** as immutable LakeFS commits on named branches, with SHA-256 checksums and
  soft supersession that never deletes an old version.
- **Store scenario variants as deltas**, inflating them against their parent baseline at ingestion
  so a two-line change reconstructs a complete, queryable system.
- **Query across datasets** with SPARQL 1.1 or plain English, joining model contents to version and
  provenance metadata in a single query.
- **Track lineage** in W3C PROV-O: which inputs produced which outputs, under which run, by whom.
- **Isolate projects** - every project gets its own LakeFS repository and MinIO bucket, and no
  query crosses that boundary unscoped.

## What it cannot do

Stated plainly, because finding out later is worse:

- **No server-side partial reads.** `download_to_file()` streams a whole object to disk. There is
  no column or row-range projection over stored objects.
- **No attribute-level shredding for CSV/HDF5/ZIP.** Those formats get entity-class membership in
  the knowledge graph, not values. Full shredding is YAML and JSON only.
- **No merge endpoint.** Branch merges go through the LakeFS API directly.
- **No branch archival.** A project that spawns fifty experiment branches has a noisy catalog;
  delete branches you are done with.
- **No metadata editing after upload.** `/search/sparql` refuses writes by design. Whatever should
  be findable must travel with the upload - the one exception being scenario bindings, which have
  their own endpoint.
- **No authentication.** The gateway has no API keys or user accounts yet. It is a local pilot,
  not a hardened multi-user service.
- **Entity-level model state is per-session.** The `/models/{dataset_id}/…` endpoints work on an
  in-memory registry that is empty after a gateway restart. Files and catalog entries persist;
  loaded models do not.

Several of these are on the [roadmap](contributing/roadmap.md); none of them is a blocker for the
workflows this documentation describes.

---

## Shortest path to a working result

Three commands from a fresh clone:

```bash
cp .env.example .env
make up                              # build + start + wait for healthy (3–6 min first time)
python -m pip install -e ./src/sdk
```

Then upload, find and retrieve a file in four calls:

```python
import cesdh

r  = cesdh.upload_raw("data.csv", owner="me", repository="my-project", force_tier="generic")
df = cesdh.download_to_dataframe(r["dataset_id"], "my-project")
```

**→ [Getting Started](getting-started/index.md)** walks through this properly, including what each
step should print.

---

## Where to go next

| If you want to… | Read |
|---|---|
| Get running and upload your first file | [Getting Started](getting-started/index.md) |
| Understand the design before committing to it | [Concepts](concepts/index.md) → [Capabilities](concepts/capabilities/index.md) |
| Learn by doing, in order | [Tutorials](tutorials/index.md) |
| Do one specific thing | [How-to guides](how-to/index.md) |
| Look up a signature, predicate or variable | [Reference](reference/index.md) |
| Contribute, or understand the internals | [Contributing](contributing/index.md) |

**Recommended reading path for a new user:**
[Getting Started](getting-started/index.md) →
[Your first upload](getting-started/your-first-upload.md) →
[Concepts: architecture](concepts/architecture.md) →
a [tutorial](tutorials/index.md) that matches your work →
[how-to guides](how-to/index.md) and the [reference](reference/index.md) as needed.

---

## Service endpoints

Once the stack is running:

| Service | URL |
|---|---|
| Gateway API (Swagger) | <http://localhost:8080/docs> |
| Dashboard | <http://localhost:8501> |
| LakeFS UI | <http://localhost:8000> |
| MinIO console | <http://localhost:9001> |
| Documentation (this site) | <http://localhost:8008> |
| Fuseki SPARQL API | <http://localhost:3030> (API only - no web UI) |

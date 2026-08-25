# Glossary

Every term this documentation assumes. Ordered by how early you are likely to meet it.

---

## Core objects

**Repository** - one research project. It is the tenant boundary: its own LakeFS repository, its
own MinIO bucket (`{repository}-bucket`), and an `energy:inRepository` stamp on every dataset it
holds. Required on every call; no default exists. Created automatically on first use.

**Dataset** - one uploaded file, with one validation result and one permanent `dataset_id`
(`dataset_` + 12 hex characters). Uploading the same file twice mints two datasets.

**`dataset_id`** - the permanent handle. It resolves to exactly those bytes forever, even after the
dataset has been superseded. Fetch by `dataset_id`, never by path: paths encode a branch and a
moment; ids survive both.

**Branch** - a LakeFS working line, like a git branch, unique within a repository. `main` is the
default. Named branches are created implicitly on first upload, or explicitly with
`create_branch()`. Letters, digits, `_` and `-` only - **no slashes**.

**Tag** - an immutable pointer to a branch head or commit. Re-creating an existing tag is refused
rather than silently repointed, so a published citation cannot change meaning. This is what you
hand someone who will build on your data.

**Scenario** - a named set of modelling assumptions (target year, region, weather year, …). A
scenario is *not* a branch: they are orthogonal, and every combination is valid. One scenario spans
many datasets; one dataset can belong to many scenarios.

**Baseline** - a scenario carrying a complete, self-contained system model.

**Sub-scenario** - a scenario stored as a *delta* against a parent: `added_components`,
`modified_components`, `deleted_components`. Never queried as a delta - see *inflation*.

---

## Ingestion

**Tier** - the ingestion class inferred from a file's own structure, with no declaration from you:

| Tier | Name | Formats | Meaning |
|---|---|---|---|
| 1 | Generic Asset | JSON, YAML, CSV | Not a CESDM model. Stored and catalogued; schema validation skipped |
| 2 | CESDM-Aligned Data | JSON, YAML, CSV | A CESDM system model. Fully validated; always treated as a complete baseline |
| 3 | Scenario Blueprint | YAML only | A scenario envelope or delta. Full validation plus delta inflation |

**Structural fingerprinting** - the classifier. It scores a file's top-level keys, block arrays and
column headers against known CESDM vocabulary. Below **60 % confidence** the file falls to Tier 1
with a diagnostic warning, never a hard error.

**`force_tier`** - the manual override (`"generic"` / `"cesdm"` / `"scenario"`) that bypasses
fingerprinting entirely. Use it for raw data (`"generic"`) and for CESDM files with non-standard
topology keys (`"cesdm"`).

**`scenario_content` marker** - the top-level key that splits a Tier 3 YAML file in two. Everything
above it is scenario metadata and goes to the catalog graph; everything below it is the CESDM
system model and goes to the dataset's own system graph.

**Validation gate** - CESDM `model.validate()`. Hard errors (missing required fields, type
mismatches) abort ingestion before any storage is touched. Warnings are reported but do not block.

**Inflation** - reconstructing a sub-scenario's complete system by applying its delta to its parent
baseline. It happens **at ingestion**, not at query time, so every read is a plain graph lookup.

**Baseline-first guardrail** - the rule that a raw, uninflated delta is never written to the
knowledge graph. If the parent cannot be resolved, the catalog entry is still created but the
semantic content is deferred. Upload baselines before their sub-scenarios.

---

## Storage and versioning

**Storage tier** - the path segment every object carries: `raw/` (your uploaded bytes),
`transformed/` (RDF shredding artefacts), `analytics/` (downstream derived outputs). Full key:
`{branch}/raw/{dataset_id}/{filename}`.

**Commit SHA** (`energy:lakefsCommitId`) - the immutable LakeFS commit for an upload. The
reproducibility handle: pin a published result to it and it always resolves to the same bytes.

**Checksum** (`energy:checksum`) - SHA-256 of the raw bytes, computed before parsing. Together with
the commit SHA it gives a two-layer guarantee: which version was committed, and that the bytes have
not changed.

**Uniqueness key** - `(repository, branch, filename)`. At most one *active* dataset per combination.
A second upload returns `409` unless `force=True`. The identical `(branch, filename)` in a different
repository never conflicts.

**Supersession** - what `force=True` does: writes the new version first, then marks the old catalog
entry `energy:supersededBy`. The old file is **never deleted** and stays downloadable by its
`dataset_id` indefinitely. Exclude superseded rows with
`FILTER NOT EXISTS { ?dataset energy:supersededBy ?successor . }`.

---

## The knowledge graph

**Catalog graph** - `http://energy.ethz.ch/graph/catalog`. One entry per dataset: DCAT descriptors,
PROV-O attribution, LakeFS coordinates, entity-class counts, validation status.

**System graph** - `http://energy.ethz.ch/graph/dataset/{dataset_id}`. One isolated graph per
dataset, holding the CESDM model itself. Isolation means entities from different scenarios never
collide, and dropping one dataset is a single `DROP GRAPH`.

**Scenario graph** - `http://energy.ethz.ch/graph/scenario/{scenario_id}`. Per-scenario metadata.

**Shredding** - translating a file's contents into RDF triples. Depth depends on format:

- **Full shredding** (YAML, JSON) - every entity, attribute, unit and relation.
- **Stub shredding** (CSV, HDF5, DataPackage ZIP) - entity-class membership only. A time-series
  grid would yield tens of millions of literals with no useful query semantics.

**Representation view** - a CESDM V4 entity that carries operational parameters *about* an asset
rather than the asset itself: `nominal_power_capacity` lives on
`ThermalGenerationUnit.DispatchView`, not on `ThermalGenerationUnit`. Join back through
`cesdm:representsAsset`. Topology moved the same way - `atNode` on `SinglePort.TopologyView`,
`fromNode` / `toNode` on `TwoPort.TopologyView`.

**Repository guard** - the rewrite that scopes every incoming query to the caller's project before
it reaches Fuseki. In catalog blocks it injects `?dataset energy:inRepository "…"` - hence the rule
that catalog subjects must be named `?dataset`. A query with no `GRAPH` clause cannot be scoped and
is rejected with `400`.

---

## Provenance

**PROV-O** - the W3C provenance vocabulary. `prov:wasAttributedTo` (who), `prov:generatedAtTime`
(when), `prov:wasDerivedFrom` (from what), `prov:wasGeneratedBy` / `prov:used` (by which activity).

**Activity** - a `prov:Activity` node representing one processing or simulation run.
`energy:run_{run_id}` when you pass a `run_id`, otherwise `energy:run_{dataset_id}`.

**`run_id`** - the identifier that groups several outputs of one run under a single activity, so
"give me everything that run produced" is one query.

**Lineage manifest** - a JSON record pinning every input **twice**: by `dataset_id` (where it lives)
and by `sha256` (that the bytes have not changed). An id alone is not provenance - a `force=True`
re-upload supersedes the old entry, and a stale reference would resolve to different content without
complaint.

---

## Components

**CESDM** - the Common Energy Systems Data Model: the schema and toolbox this platform validates
against. Maintained upstream at `cesdm/sweet-cosi-cesdm`; the gateway treats it as read-only.

**`ScenarioManager`** - CESDM's own high-level API for deriving one scenario from another with a
logged operation trail. → [Reference](../reference/scenario-manager.md)

**LakeFS** - Git-for-data over object storage: branches, commits, immutable SHAs.

**MinIO** - the S3-compatible object store LakeFS writes into.

**Fuseki** - Apache Jena Fuseki, the SPARQL 1.1 triple store. API only in the local build; use the
dashboard's Query Console for interactive queries.

**Gateway** - the FastAPI service at `:8080`. The only component that talks to all three stores, and
the only one you need credentials for (you do not - it holds them).

**`cesdh`** - the Python client package, installed from `src/sdk/`. The name stands for **Common
Energy Systems Data Hub**, deliberately parallel to **CESDM**, the Common Energy Systems Data
*Model* it validates against. The same abbreviation appears across the API surface: the
`X-CESDH-Repository` header, the `CESDH_DATA_HUB_ENDPOINT` environment variable, the `CESDHClient`
class and the `CesDHQueryError` exception.

In prose this documentation calls the product the **Energy Systems Data Hub** (short form: *the
Data Hub*). `cesdh` is the code-level identifier for the same thing - you will not see a package
called `esdh`.

---

## Next steps

- [Architecture](architecture.md) - why the layers are arranged this way.
- [RDF vocabulary](../reference/rdf-vocabulary.md) - the predicates behind every term above.
- [Tutorials](../tutorials/index.md) - these ideas applied to real work.

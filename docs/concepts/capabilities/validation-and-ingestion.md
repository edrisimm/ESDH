# Capability 1: Automated Model-Driven Validation & Ingestion

## What This Capability Provides

Every file uploaded to the platform is automatically validated against the CESDM energy domain model before it is committed to storage or registered in the knowledge graph. Validation is not a post-hoc check, it is a blocking gate. A file with structural errors never reaches the versioned store or the SPARQL endpoint.

---

## The Problem It Solves

Energy system models are domain-specific artefacts. A file that is syntactically valid YAML or a well-formed HDF5 archive can still be semantically meaningless; for instance, an entity that references a non-existent energy carrier, or a scenario that specifies a `nominal_power_capacity` as a string instead of a number. Without a domain-aware validation gate, these errors silently propagate into downstream simulation runs and published results.

The platform treats the CESDM toolbox as an authoritative, upstream validation oracle. The toolbox is maintained by the FEN team and the gateway treats it as read-only. This design means:

- **Validation rules evolve with the standard**, not with the platform's release cycle.
- **No custom energy domain logic lives in the gateway**. The toolbox is the single source of truth for what constitutes a valid CESDM model.
- **Schema failures are surfaced before any I/O**. The pipeline aborts before touching LakeFS or Fuseki if the model contains hard errors.

---

## How the Platform Delivers This

The ingestion pipeline runs as an ordered sequence of non-reversible steps. Each step's output is the prerequisite for the next:

**Step 1: Format detection and per-file routing**
The platform identifies each file's format from its extension and routes it to the matching parser: structured CESDM YAML, JSON, tabular CSV, HDF5 time-series, or a Frictionless Data Package ZIP.

ZIP archives are unpacked and every inner file is processed. Two paths apply:

- **Frictionless DataPackage** (ZIP contains a `datapackage.json` manifest): all enclosed CSV resources are imported together using the DataPackage schema.
- **Generic ZIP** (no manifest): every file inside the archive is extracted and routed to its own native parser. HDF5 files each undergo structural group-name validation and contribute their entity counts independently. YAML and JSON files are each imported into the shared CESDM model for full attribute and relation validation. CSV files are collected and imported together via the class-wide CSV reader. A heterogeneous bundle containing HDF5 matrices alongside YAML scenario definitions is fully processed: the time-series payload is validated by the HDF5 parser while the structural metadata is parsed by the YAML parser in the same ingestion transaction, and their entity counts are merged into a single aggregated result. Unknown file types such as README or LICENSE files are silently skipped.

**Step 2: Domain parsing**
The file is imported into an in-memory CESDM model using the toolbox's parser for that format. The model resolves entity inheritance, validates attribute types and constraints and checks cross-entity relation targets against the CESDM schema loaded at platform startup.

**Step 3: Error classification**
Validation errors are classified into two tiers:

- *Hard errors*: missing required fields, type mismatches. These abort the pipeline immediately. The file is rejected with a structured error response listing each violation.
- *Warnings*: non-critical deviations (unexpected fields, unknown but tolerated values). These are surfaced to the caller but do not block ingestion.

A hard-error response looks like this:

```json
{
  "status": "validation_failed",
  "validation_hard_errors": [
    "co2_emission_intensity: expected float, got str - EnergyCarrier 'carrier.electricity'",
    "nominal_power_capacity: required field missing - ThermalGenerationUnit.DispatchView 'tech.gas_ocgt.ch00'"
  ],
  "validation_warnings": []
}
```

**Step 4: Implicit structural fingerprinting and scenario classification**
Before any CESDM schema validation runs, the platform classifies each file into one of three ingestion tiers based on its structural topology. No explicit format declarations or schema tags are required.

| Tier | Name | Format scope | Detection signatures | Pipeline action |
| --- | --- | --- | --- | --- |
| 3 | Scenario Blueprint | Strictly `.yaml` / `.yml` | `scenario_content` or `scenario_metadata` (high-signal, confidence 1.0); two or more delta markers (`added_components`, `modified_components`, `deleted_components`) | Full CESDM validation + baseline-first guardrail + sub-scenario delta inflation |
| 2 | CESDM-Aligned Data | JSON, YAML, CSV | Two or more known CESDM entity class names or network topology vocabulary keys (`nodes`, `buses`, `transformers`, `lines`, `generators`, `loads`, `storage_units`); CSV filename or ≥2 column headers matching entity class conventions | Full CESDM structural validation; always treated as a complete baseline. No delta inflation |
| 1 | Generic Asset | JSON, YAML, CSV | Fallback: no Tier 3 or Tier 2 structural fingerprint, or a partial match below the confidence threshold (< 60%) | Bypass all schema validation; store raw file in LakeFS and index minimal metadata attributes without blocking ingestion |

Tier assignment is entirely implicit. The engine inspects the file's structural topology at ingestion time (key trees, block arrays, column headers, CSV filenames) and computes a confidence score for each candidate tier. Files that show partial CESDM indicators but score below the 60% confidence threshold are routed to Tier 1 with a diagnostic warning, but they are never blocked.

For Tier 3 files, scenario type is further refined:

- *Baseline*: a complete, self-contained CESDM system model. Stored and indexed immediately.
- *Sub-scenario*: a delta blueprint (added, modified, or deleted components relative to a parent). The platform enforces a baseline-first rule: a sub-scenario is never stored as a raw delta. It is inflated against its parent baseline at ingestion time, producing a complete inflated model before any triples are written to the knowledge graph.

**Step 5: Staged persistence**
Only after passing validation does the file move to permanent storage (LakeFS), catalog registration (Fuseki DCAT graph), and semantic shredding (Fuseki system graph). Each step is individually non-fatal after the file has landed in LakeFS and a partial Fuseki write does not un-commit the file.

---

## Key Design Patterns

**Format-depth separation.** Full semantic shredding (entity attributes, units, relations) is applied to YAML and JSON. For HDF5 and CSV formats, only entity-class membership is written to the knowledge graph. This reflects the data's nature: structured CESDM models carry semantics that map directly to RDF; tabular matrices and time-series grids do not.

**Baseline-first guardrail.** The platform refuses to write a partial sub-scenario graph (deltas only, parent entities absent) to Fuseki under any circumstances. A corrupted or incomplete system graph would silently corrupt cross-dataset queries. If the parent baseline cannot be resolved, the system graph write is deferred and the catalog entry is still created. The dataset is registered but not yet semantically queryable.

**Integrity checksums at the gate.** A SHA-256 checksum is computed from the raw file bytes before any parsing. It is stored in the catalog graph alongside the LakeFS commit SHA, providing a cryptographic link between the physical file and its semantic representation.

**Structured storage hierarchy and branch isolation.** Every file lands in a governed path tier: `raw/` for ingested source files, `transformed/` for RDF shredding artefacts, and `analytics/` for downstream derived outputs. Uploads to the main branch are automatically isolated in a transient `ingest-{dataset_id}` feature branch, committed there, then merged back thus preventing unreviewed direct writes to the production branch while maintaining a clean, atomic commit history.

---

## When the fingerprint gets it wrong

Because tier routing relies on structure rather than declarations, a file with non-standard or
abbreviated topology keys can be misclassified in either direction - a real CESDM model routed to
Tier 1, or a generic config that trips CESDM validation. The `force_tier` parameter
(`"generic"` / `"cesdm"` / `"scenario"`) bypasses fingerprinting entirely.

The symptoms, the diagnostic warning to look for, and the override for each case are in
[Fix a tier misclassification](../../how-to/fix-tier-misclassification.md).

---

> **Go Deeper**
>
> - [Tutorial: CESDM YAML Data Lifecycle](../../tutorials/06-cesdm-lifecycle.md): walk through an end-to-end ingestion, including sub-scenario delta handling.
> - [How to Manage Large Files](../../how-to/work-with-large-files.md): upload patterns for HDF5, DataPackage ZIPs, and files above the multipart threshold.
> - [How to Manage Datasets](../../how-to/manage-datasets.md): upload, version, force-supersede, and delete workflows.
> - [Architecture & Semantics: Hybrid Semantic Shredding](../architecture.md#hybrid-semantic-shredding): why YAML/JSON receive full shredding while CSV/HDF5 receive only membership triples.

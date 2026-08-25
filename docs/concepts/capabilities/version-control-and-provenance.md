# Capability 2: Zero-Copy Version Control & Provenance Tracking

## What This Capability Provides

Every dataset the platform ingests is committed as an immutable snapshot on a named branch. Branches can be created, compared, and merged exactly like a code repository; and, the underlying files are never duplicated. Every version is independently addressable, downloadable, and traceable back to a specific upload event and a specific person.

---

## The Problem It Solves

Energy research teams routinely maintain many parallel variants of the same scenario: different weather years, sensitivity analyses, updated cost assumptions. Without structured version control, this produces an unmanageable proliferation of files with names like `scenario_v3_final_REVISED_useThis.yaml`, each indistinguishable in terms of when it was created, what changed, or which results it produced.

Beyond internal team hygiene, scientific reproducibility requires a harder guarantee: a result published in a paper must be traceable to the exact bytes of the dataset that produced it, even years later. A timestamp in a filename does not provide this; an immutable content hash does.

---

## How the Platform Delivers This

**Git semantics over object storage.**
LakeFS wraps the underlying MinIO object store with Git-style version control primitives. Every upload becomes a commit on a branch. Commits carry structured metadata (dataset identity, owner, format, ingestion timestamp) alongside the commit message. The resulting commit SHA is both immutable and globally unique, so it stands for the reproducibility handle the platform stores in the knowledge graph alongside every catalog entry.

**Branch-per-scenario isolation.**
Each research scenario, sensitivity run, or team experiment lives on its own LakeFS branch. Uploading a new version of a file to a branch does not overwrite the previous version so the old commit chain remains intact. Parallel streams of work on the same file never interfere because the storage path always embeds the dataset identity, preventing object-level collisions even on the same branch.

**Supersession without deletion.**
When a dataset needs to be replaced (a corrected model, an updated simulation input), the platform's `force` upload mode writes the new version first, then soft-supersedes the old catalog entry. The old dataset is never physically removed from LakeFS as it retains its full catalog entry, remains downloadable, and is simply marked as superseded by the newer version. The full version chain is reconstructable via SPARQL at any time.

**W3C PROV-O lineage graph.**
When a dataset was derived from earlier datasets (a processed output, a simulation result, an aggregated scenario), the platform records a machine-readable W3C PROV-O derivation record. This covers three relationship types:

- *Direct derivation*: which datasets a result was derived from, as a flat entity-to-entity link.
- *Activity-centred model*: a `prov:Activity` node that groups all inputs and outputs of a single processing run, with a timestamp and attribution to the responsible agent.
- *Run grouping*: multiple outputs from the same computation can be grouped under one activity by sharing a `run_id`, making it straightforward to retrieve every output of a simulation run with a single query.

Lineage is best-effort: a failed lineage write does not block dataset registration. The dataset is always stored, even if the provenance graph is incomplete.

---

## Key Design Patterns

**The SHA is the contract.** The platform stores both the LakeFS commit SHA and the SHA-256 file checksum in the knowledge graph. Together they provide a two-layer cryptographic guarantee: the LakeFS SHA proves which version of the object was committed, and the file checksum proves the bytes have not been tampered with since upload.

**Repository and branch as namespace.** Each project's repository is the outermost isolation boundary; branches are the uniqueness namespace within it. The catalog enforces that a given filename can appear at most once as an active (non-superseded) entry on any given branch of a given repository. This makes each `(repository, branch, filename)` triple a stable, unambiguous identifier for a logical dataset - the identical filename and branch name in a different repository is a different, non-conflicting dataset.

**Transitive ancestry via property paths.** The PROV-O derivation graph supports arbitrary-depth ancestry queries using SPARQL 1.1 property paths. A chain of derived datasets (raw upload → cleaned model → simulation input → published result) can be traversed end-to-end in a single query without recursive calls or application-side graph walking.

**Automated data governance.** The platform enforces a tiered storage hierarchy and branch isolation by default. Every object is stored under a strict `[branch]/[raw|transformed|analytics]/[dataset_id]/` path, so no flat, unorganized root-level keys are permitted. Direct pushes to the `main` branch are blocked: the gateway automatically creates an ephemeral feature branch for each ingestion, writes data to the structured `raw/` tier, persists the shredded semantic output to the `transformed/` tier, and merges to `main` only after validation clears. This guarantees that the mainline always contains schema-conformant, fully auditable data.

**Cross-branch file audit.** The SDK exposes `cesdh.get_file_branches_history(file_path)` to trace all historical snapshots of a specific storage path across every active branch. Each row in the returned DataFrame carries the branch name, content checksum (for variance and duplication audits), physical file size, owner identity, and ISO-8601 modification timestamp. Ownership is resolved directly from the LakeFS object metadata injected at ingestion time (`owner`/`author` keys), falling back to the branch HEAD committer when no explicit attribution is stored. By default, snapshots whose parent dataset is marked `energy:supersededBy` in the knowledge graph are silently excluded; pass `include_superseded=True` to surface the full version chain including retired entries.

---

> **Go Deeper**
>
> - [Tutorial: Data Versioning](../../tutorials/04-versioning.md): hands-on walkthrough of branching, supersession, and version comparison.
> - [Tutorial: Data Lineage](../../tutorials/05-lineage.md): declaring derived datasets and querying the PROV-O ancestry graph.
> - [How to Version and Branch](../../how-to/version-and-branch.md): LakeFS branch operations, force-upload patterns, and the supersession model.
> - [How to Track Lineage](../../how-to/track-lineage.md): recording derivation chains and running transitive provenance queries.
> - [Architecture & Semantics: PROV-O Lineage Model](../architecture.md#prov-o-w3c-provenance-ontology): the activity-centred model and the derivation triple patterns.

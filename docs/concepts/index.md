# Concepts

What the pieces are and why they are arranged this way. Read this before writing anything more
complicated than an upload - most confusion later traces back to one of the five ideas below.

**If you have five minutes**, read [Glossary](glossary.md) and the *Semantic Lakehouse* section of
[Architecture](architecture.md). That is enough to follow every tutorial.

---

## The five ideas

### 1. A repository is a project, and it is the isolation boundary

Every project gets its own LakeFS repository and its own MinIO bucket, created automatically on
first use. Every call names one. No query crosses the boundary unscoped.
→ [Repositories and branches](repositories-and-branches.md)

### 2. A branch is a working line, and it is independent of scenarios

Branches isolate work in progress; scenarios describe modelling assumptions. Every combination of
the two is valid, and neither implies the other.
→ [Repositories and branches](repositories-and-branches.md)

### 3. Files are classified by their own structure, not by what you declare

Three tiers - generic asset, CESDM-aligned data, scenario blueprint - are inferred from the file's
key trees, block arrays and column headers. You never supply a schema tag, and a file that only
partially matches falls back rather than failing.
→ [Capability: validation and ingestion](capabilities/validation-and-ingestion.md)

### 4. A dataset lands in two places at once

The bytes go to versioned object storage; the *contents* go to a knowledge graph. The catalog graph
holds one entry per dataset; each dataset also gets its own isolated system graph. They share a
`dataset_id`, which is how one query joins model contents to version and provenance.
→ [Architecture](architecture.md) · [Storage and metadata](storage-and-metadata.md)

### 5. A scenario variant is a delta, inflated at write time

A sub-scenario stores only what changed. The platform reconstructs the complete system against its
parent baseline **at ingestion**, so every read is a plain graph lookup and a two-line change
yields a fully queryable model.
→ [Capability: research workflows](capabilities/research-workflows.md)

---

## Pages in this section

| Page | What it covers |
|---|---|
| [Glossary](glossary.md) | Every term this documentation assumes |
| [Architecture](architecture.md) | Why three layers, why SPARQL, why CESDM is upstream, how shredding depth is decided |
| [Repositories and branches](repositories-and-branches.md) | Project isolation, branch semantics, the uniqueness key, scenario binding |
| [Storage layout](storage-layout.md) | The `raw` / `transformed` / `analytics` tiers and how to navigate them |
| [Storage and metadata topology](storage-and-metadata.md) | Bucket autoprovisioning, the repository-scoped URI schema, two-phase write atomicity |
| [Capabilities](capabilities/index.md) | What the platform delivers, at an operational level, for people evaluating it |

---

## Next steps

- **[Tutorials](../tutorials/index.md)** - apply these ideas to a real workflow.
- **[Reference: RDF vocabulary](../reference/rdf-vocabulary.md)** - the predicates behind idea 4.
- **[How-to guides](../how-to/index.md)** - one task at a time.

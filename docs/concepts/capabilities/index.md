# Platform capabilities

This section answers the "what" and "why" for research managers, scientists and new users evaluating the Energy Systems Data Hub. It describes what the platform can do at an operational level and why each capability matters for energy systems research.

---

## Who This Is For

- **Research managers** assessing whether the platform fits a data infrastructure need.
- **New team members** who need a mental model of the platform before diving into tutorials.
- **Scientists** designing pipelines that will feed or consume the platform's outputs.

If you are ready to run commands, start with the [Tutorials](../../tutorials/02-first-cesdm-model.md). If you want to understand the engineering decisions behind the platform, read [Architecture & Semantics](../architecture.md).

---

## Core Capabilities

### [1. Automated Model-Driven Validation & Ingestion](validation-and-ingestion.md)

Every file the platform accepts is validated against the CESDM energy domain model before it touches permanent storage. The platform rejects structurally invalid uploads and classifies ambiguous ones so the knowledge graph is never polluted with malformed or incomplete models.

**Relevant if you are** uploading energy system models in mixed formats, enforcing schema compliance across a team, or building automated ingestion pipelines.

---

### [2. Zero-Copy Version Control & Provenance Tracking](version-control-and-provenance.md)

The platform versions every dataset as an immutable, Git-style commit on a named branch without duplicating the underlying files. Every upload is traceable: who uploaded it, when, from what source datasets, and which exact bytes were stored.

**Relevant if you are** managing scenario variants across parallel research streams, publishing results that require audit trails or tracing how a derived dataset was produced.

---

### [3. Cross-Dataset Semantic Searching](semantic-search.md)

The platform translates the internal content of uploaded models into a queryable knowledge graph. Researchers can ask questions that span many datasets at once (filtering by entity type, scenario year, branch, or provenance) and receive structured results they can pull directly into analytical workflows. Every search runs under mandatory multi-repository tenant isolation: a query is always scoped to one research project's data unless a caller deliberately asks for the cross-project catalog aggregate, which merges each project's scoped results server-side rather than ever running a single unscoped query.

**Relevant if you are** running cross-scenario comparisons, querying the structural properties of energy models, or consuming SPARQL results from a downstream analysis tool.

---

### [4. Research Workflows & Reproducibility](research-workflows.md)

The platform treats every scenario variant as an explicit, minimal delta against a baseline rather than an independent copy, and reconstructs the complete system from that delta at query time by dataset identifier alone - no access to the original derivation script or session required.

**Relevant if you are** running sensitivity studies that spawn many variants from one baseline, need to audit exactly what changed between two scenarios, or want simulation outputs traceable back to their exact inputs without a manual log.

---

## How the Capabilities Relate

The first three capabilities are layered, not independent:

```
                    ┌──────────────────────────────────────┐
                    │   Semantic Searching (Capability 3)  │
                    │     What is inside each dataset?     │
                    └─────────────────┬────────────────────┘
                                      │ depends on
                    ┌─────────────────▼────────────────────┐
                    │   Version Control (Capability 2)     │
                    │     Which version of which dataset?  │
                    └─────────────────┬────────────────────┘
                                      │ depends on
                    ┌─────────────────▼────────────────────┐
                    │   Validation & Ingestion (Cap. 1)    │
                    │     Does this file meet the schema?  │
                    └──────────────────────────────────────┘
```

A file that fails validation never enters version control. A dataset that is not versioned cannot be semantically queried with provenance context. The stack is intentionally ordered so that only trusted, schema-conformant data ever reaches the knowledge graph.

[Research Workflows & Reproducibility](research-workflows.md) is not a fourth layer on top of these three - it is what all three add up to for a research team: validated data, versioned by delta, queryable by provenance.

To see these three layers in action, follow the [guided tour for energy modellers](../../tutorials/01-guided-tour.md).

---

## Next steps

- [Architecture](../architecture.md) - the engineering reasoning behind these capabilities.
- [Getting Started](../../getting-started/index.md) - if you are ready to run commands.
- [Tutorials](../../tutorials/index.md) - each capability demonstrated end to end.

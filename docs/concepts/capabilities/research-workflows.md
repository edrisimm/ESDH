# Capability 4: Research Workflows & Reproducibility

## What This Capability Provides

The platform is designed around a specific research bottleneck: energy systems research produces many scenario variants from a small number of baselines, and the value of that research depends entirely on whether a colleague - or the same researcher, six months later - can reconstruct exactly which variant produced a given result. The platform makes that reconstruction automatic rather than a documentation discipline the team has to maintain by hand.

---

## The Problem It Solves

A lab running CESDM-based scenario studies typically produces far more derived scenarios than baselines: one national baseline might spawn dozens of sensitivity runs, each changing a handful of parameters. Two failure modes recur without infrastructure support:

- **Silent scope creep in "small" changes.** A scenario variant is created by copying a full model file and hand-editing a few values. Nothing records which values changed relative to the baseline, so a reviewer - or the original author later - has no way to audit the delta without a manual file diff.
- **Reproduction requires the original session.** Reconstructing a derived scenario means re-running whoever's script produced it, on their machine, with their local file layout. If that script or those files are gone, so is the ability to regenerate the scenario.

## How the Platform Delivers This

**Change tracking is structural, not procedural.** A sub-scenario is never stored as a full duplicated model - it is stored as exactly the components that changed (`added_components`, `modified_components`, `deleted_components`), inflated against its parent baseline at ingestion time. The platform enforces this: a raw, uninflated delta is never written to the knowledge graph, so there is no code path that produces an unauditable, partially-applied scenario.

**Minimal input, complete output.** Deriving a scenario variant requires stating only what changed - typically a handful of explicit, logged operations - not re-specifying the system. A recent verified run derived a variant of a 3,269-entity national grid baseline by declaring exactly two changes (one new asset, one renamed demand point); the platform reconstructed a complete, independently queryable 3,270-entity system from that delta alone, with the reconstruction driven entirely by `dataset_id`, not by re-running the derivation script.

```python
# The only two lines a researcher writes to produce a full scenario variant:
mgr.add_entity("StorageUnit", "BAT_DEMO")
mgr.add_attribute("demand.electricity.al00", "name", "MODIFIED: demand.electricity.al00")
# → after upload, cesdh.get_system_nodes(sub_did) returns the complete 3,270-entity
#   inflated system - the same count the derivation tool itself reported locally.
```

**Provenance is a first-class query, not a side channel.** Every derived dataset carries a queryable, immutable record of its reference scenario, its baseline, and - for simulation outputs - the exact input `dataset_id`s and run identifier that produced it (`prov:wasDerivedFrom`, `prov:wasGeneratedBy`). "What produced this result?" and "what changed between these two scenario variants?" are answered by a query against the catalog, not by asking a team member to remember.

**Interoperates with existing modelling ecosystems, rather than replacing them.** CESDM's own import tooling accepts models built in other widely-used open energy modelling frameworks (for example, PyPSA network files), meaning a network someone already built outside the CESDM/Data Hub ecosystem gains versioning, provenance, and semantic querying without a rebuild from scratch.

---

## Key Design Patterns

**Delta-first derivation.** The platform treats a baseline as the unit of truth and every variant as a function of a baseline plus an explicit, minimal delta - never as an independent full copy. This is enforced at the storage layer (the baseline-first guardrail), not left as a team convention.

**Reconstruction by identifier, not by session.** Any team member with a `dataset_id` and repository access reconstructs the full, inflated system state - no access to the original derivation script, its dependencies, or the researcher's machine is required.

**Provenance queries compose.** Derivation chains (`prov:wasDerivedFrom+`) and simulation lineage (`prov:wasGeneratedBy` / `run_id`) share one namespace, so "which of our published results ultimately depend on this baseline assumption?" is a single traversal query, not a manual cross-reference across several team members' notes.

> **Go Deeper**
>
> - [5-Minute Proof](../../tutorials/07-scenario-deltas.md): the full, verified walkthrough this capability's numbers are drawn from.
> - [Capability: Zero-Copy Version Control & Provenance Tracking](version-control-and-provenance.md): the versioning and lineage mechanics underneath this workflow.
> - [Capability: Automated Validation & Ingestion](validation-and-ingestion.md): the baseline-first guardrail that makes delta-only storage safe.
> - [Reference: Scenario Manager](../../reference/scenario-manager.md): the toolbox API used to produce the tracked delta in the example above.

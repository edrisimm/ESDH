# Tutorials

Learning-oriented walkthroughs, in ascending order of scope. Each assumes the stack is running and
`cesdh` is installed - see [Getting Started](../getting-started/index.md).

You do not need to do all of them. Pick the entry point that matches your work and follow its
"Next steps".

---

## The path

| # | Tutorial | Time | You will learn |
|---|---|---|---|
| 1 | [Guided tour for energy modellers](01-guided-tour.md) | 45 min | All three storage layers in one sitting, in modelling vocabulary |
| 2 | [Your first CESDM model](02-first-cesdm-model.md) | 30 min | Generate a sample model, upload it, watch it pass validation, find it in every layer |
| 3 | [Raw data lifecycle](03-raw-data-lifecycle.md) | 20 min | Publish raw profiles with DCAT metadata and search them by attribute, not filename |
| 4 | [Dataset versioning](04-versioning.md) | 25 min | The 409 conflict guard, supersession, and why old versions stay downloadable |
| 5 | [Tracking data lineage](05-lineage.md) | 20 min | `derived_from`, `run_id`, and three shapes of provenance query |
| 6 | [The CESDM YAML lifecycle](06-cesdm-lifecycle.md) | 30 min | Ingest → shred → version-aware SPARQL → sub-scenario deltas, all from Python |
| 7 | [Scenario deltas: the 5-minute proof](07-scenario-deltas.md) | 5 min | Derive a variant with `ScenarioManager`, prove the Data Hub reconstructs it exactly |
| 8 | [A multi-country model, catalogued](08-multi-country-model.md) | 15 min | A real 5-country CESDM model exported seven ways and ingested on a per-run branch |
| 9 | [Multi-researcher lineage and governance](09-multi-researcher.md) | 30 min | The A → B → C handoff: what to commit, lineage manifests, chained sub-scenarios |

---

## Choosing a starting point

**"I model energy systems and have never used a data platform."**
→ [1. Guided tour](01-guided-tour.md), then [7. Scenario deltas](07-scenario-deltas.md).

**"I want to see it work before I commit to it."**
→ [7. Scenario deltas](07-scenario-deltas.md). Five minutes, and the proof is a number you can check.

**"I curate raw data others will use."**
→ [3. Raw data lifecycle](03-raw-data-lifecycle.md), then [9. Multi-researcher](09-multi-researcher.md).

**"I need reproducible results for a publication."**
→ [4. Versioning](04-versioning.md), then [5. Lineage](05-lineage.md).

**"I write CESDM YAML and want it queryable."**
→ [2. First CESDM model](02-first-cesdm-model.md), then [6. CESDM lifecycle](06-cesdm-lifecycle.md).

---

## Runnable companions

Several tutorials have a script you can run instead of reading:

| Script | Companion tutorial |
|---|---|
| `examples_cesdh/quickstart.py` | [Your first upload](../getting-started/your-first-upload.md) |
| `examples_cesdh/raw_data_hub_lifecycle.py` | [3. Raw data lifecycle](03-raw-data-lifecycle.md) |
| `examples_cesdh/multi_researcher_cesdm_workflow.py` | [9. Multi-researcher](09-multi-researcher.md) |
| `examples_cesdh/project_tutorial_ch_neighbours.py` | [8. Multi-country model](08-multi-country-model.md) |
| `user-guide-example-run.py` | The full API surface, section by section |

---

## Next steps

- [How-to guides](../how-to/index.md) - once you know what you are doing and need one specific thing.
- [Concepts](../concepts/index.md) - if a tutorial used a term you did not recognise.
- [Reference](../reference/index.md) - exact signatures and predicates.

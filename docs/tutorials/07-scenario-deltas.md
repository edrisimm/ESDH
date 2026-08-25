# Scenario deltas: the 5-minute proof

**Time**: ~5 minutes, assuming the Docker stack is already running (see [Getting Started](02-first-cesdm-model.md) or the root `README.md` for the one-time setup).
**Audience**: scientists and lab leads who already trust the CESDM toolbox and want to verify - by running code, not reading marketing copy - what the Data Hub does on top of it.

---

## What This Does and Does Not Prove

**This does not re-validate CESDM.** The `cesdm/sweet-cosi-cesdm` toolbox - the schema, the entity model, `ScenarioManager`, sub-scenario delta inflation - is already built and validated. This guide treats it as a trusted dependency and uses it exactly as-is.

**This proves the Data Hub adds three things CESDM alone does not give you:**

1. **Version-controlled, checksummed storage** for every scenario file, with no manual file-naming discipline required.
2. **Automatic delta inflation at ingestion time** - you hand the Data Hub a small, auditable delta file; it hands back a fully queryable, complete system, with zero reference-resolution code in your analysis scripts.
3. **A queryable knowledge graph** - the same completeness check you can run locally with the toolbox (`get_scenario_data()`) is available remotely, by dataset ID alone, months later, from any machine, without the original files.

The proof below does exactly one thing per point: derive a sub-scenario with the toolbox's own `ScenarioManager` (explicit change tracking, nothing new to learn), hand both the baseline and the delta to the Data Hub, then query the *inflated* result back out and confirm the numbers match.

**The four steps below, end to end:**

![Illustration 2: 5-Minute Quickstart Pipeline Execution](../assets/illustrations/illustration_2_quickstart_5min_pipeline.svg)

<p align="center"><em>Illustration 2: 5-Minute Quickstart Pipeline Execution</em></p>

**Node reference** (so every box maps to real, runnable code - nothing here is aspirational):

| Node | Real call |
|---|---|
| Baseline YAML | `baseline_SC_NT_SY_2030_WY_2009.yaml` (3,269 entities) |
| ScenarioManager | `ScenarioManager.from_yaml(reference_yaml_path=REF_YAML, scenario_id="sub_demo_test", target_year=2035, schema_path="schemas")` |
| Add Entity | `mgr.add_entity("StorageUnit", "BAT_DEMO")` + `mgr.add_attribute(...)` |
| Update Entity | `mgr.add_attribute("demand.electricity.al00", "name", "MODIFIED: ...")` - updating an existing ID's attribute *is* the update path; there is no separate `update_entity()` |
| Delete Entity | `mgr.del_entity(entity_id)` - available on every `ScenarioManager`, not exercised in this walkthrough |
| Export Blueprint | `mgr.sync_from_model()` then `mgr.export_blueprint_yaml("sub_demo_test_blueprint.yaml")` |
| Upload to Hub | `cesdh.upload_raw(...)` called twice - once for the baseline, once for the blueprint delta |
| Delta Inflation | Data Hub's baseline-first guardrail resolves the parent, then inflates automatically at ingestion time - see [How to Query Sub-Scenarios](../how-to/query-sub-scenarios.md) |
| Query Proof | `cesdh.get_system_nodes(sub_did)` → 3,270 entities, matching `ScenarioManager`'s own count exactly |

The CESDM toolbox (pale, top) does everything it already does today - nothing new to learn. The Data Hub (dark blue) is the only new layer: it resolves the baseline automatically and inflates the delta into a complete system at ingestion time. The proof (green, bottom) is that querying the result back by `dataset_id` alone reproduces the exact entity count `ScenarioManager` reported locally.

---

## Step 1 - Derive a Sub-Scenario the Way You Already Do

`ScenarioManager` is `cesdm/sweet-cosi-cesdm`'s own high-level API for scenario derivation. It wraps the CESDM `Model`, and every mutation is recorded in an operation log (`self.operations`) - this *is* the toolbox's built-in explicit change tracking; nothing below is Data Hub-specific yet.

```python
import sys, os
sys.path.insert(0, "cesdm/sweet-cosi-cesdm")
os.chdir("cesdm/sweet-cosi-cesdm")

from tools.scenario_manager import ScenarioManager

REF_YAML = "examples/output/cesdm_scenarios/base_NT_2030_WY_2009.yaml/baseline_SC_NT_SY_2030_WY_2009.yaml"

# Real TYNDP National Trends 2030 baseline - not a toy example. 3,269 entities.
mgr = ScenarioManager.from_yaml(
    reference_yaml_path=REF_YAML,
    scenario_id="sub_demo_test",
    scenario_name="Demo sub-scenario for docs",
    description="5-minute proof test",
    target_year=2035,
    schema_path="schemas",
)

# Two explicit, tracked changes: add a new storage asset, modify an existing demand's name.
mgr.add_entity("StorageUnit", "BAT_DEMO")
mgr.add_attribute("BAT_DEMO", "name", "Demo battery added via ScenarioManager")
mgr.add_attribute("demand.electricity.al00", "name", "MODIFIED: demand.electricity.al00")

mgr.sync_from_model()   # required: pushes Model changes back into the scenario dict

print(mgr.get_diff_summary())
out = mgr.export_blueprint_yaml("sub_demo_test_blueprint.yaml")
print("Wrote:", out)
```

> **Expected output** (captured from an actual run against `cesdm/sweet-cosi-cesdm`):
> ```
> 2026-08-18 20:02:00 - blueprint_scenario_generator - INFO - Reference entities: 3269
> 2026-08-18 20:02:00 - blueprint_scenario_generator - INFO - New scenario entities: 3270
> 2026-08-18 20:02:00 - blueprint_scenario_generator - INFO - Changes detected: Added=1, Deleted=0, Modified=1
> 2026-08-18 20:02:00 - blueprint_scenario_generator - INFO - Exported blueprint YAML to: sub_demo_test_blueprint.yaml
> {'total_operations': 3, 'component_changes': {'create_component': 1, 'add_attribute': 1, 'modify_component': 1}, 'reference_scenario': 'baseline_SC_NT_SY_2030_WY_2009', 'new_scenario': 'sub_demo_test', 'created_at': '2026-08-18T20:02:00.734323'}
> Wrote: sub_demo_test_blueprint.yaml
> ```

Note the two numbers to carry forward: **3,269** reference entities, **3,270** in the new scenario (one net addition - the modified attribute doesn't change the count). We'll check the Data Hub reproduces both exactly.

`export_blueprint_yaml()` writes exactly the delta - not the full 3,270-entity model:

```yaml
scenario_metadata:
  scenario_id: sub_demo_test
  reference_scenario_id: baseline_SC_NT_SY_2030_WY_2009
  baseline_scenario_id: baseline_SC_NT_SY_2030_WY_2009
  target_year: 2035
  modifications_count: 3
scenario_content:
  added_components:
    StorageUnit:
      BAT_DEMO:
        attributes:
        - id: name
          value: Demo battery added via ScenarioManager
        relations: []
  modified_components:
    DemandUnit:
      demand.electricity.al00:
        attributes:
          name:
            value: 'MODIFIED: demand.electricity.al00'
```

**This is where CESDM's job ends.** You have a tiny, auditable, human-readable diff. Reconstructing the full 3,270-entity system from it - and keeping that reconstruction queryable without re-running this script - is what the Data Hub does next.

---

## Step 2 - Hand Both Files to the Data Hub

The Data Hub resolves a sub-scenario's parent by filesystem lookup: it globs `SCENARIO_BASE_DIR` (mounted read-only at `/app/scenarios` in the gateway container, mapped from `./cesdm/sweet-cosi-cesdm/data` in `docker-compose.yml`) for a file named `{reference_scenario_id}.yaml`. Stage the baseline there once:

```python
import shutil
shutil.copyfile(REF_YAML, "data/baseline_SC_NT_SY_2030_WY_2009.yaml")
```

Now upload both files. `repository` is required on every call - the platform is multi-repository native:

```python
import cesdh

REPOSITORY = "project-alpha"
BRANCH = "tyndp_nt_2030_demo"

baseline = cesdh.upload_raw(
    file_path=REF_YAML,
    owner="FEN-team",
    repository=REPOSITORY,
    branch=BRANCH,
    force_tier="scenario",
    scenario_ids="baseline_SC_NT_SY_2030_WY_2009",
    description="TYNDP National Trends 2030 baseline",
)
baseline_did = baseline["dataset_id"]

sub = cesdh.upload_raw(
    file_path="sub_demo_test_blueprint.yaml",
    owner="FEN-team",
    repository=REPOSITORY,
    branch=BRANCH,
    force_tier="scenario",             # states Tier-3 intent explicitly
    scenario_ids="sub_demo_test",
    description="Demo sub-scenario: +1 storage asset, 1 renamed demand",
)
sub_did = sub["dataset_id"]

print("baseline_did:", baseline_did, "| validation:", baseline["validation_status"])
print("sub_did:     ", sub_did, "| validation:", sub["validation_status"])
```

> **Expected response shape** (fields verified against `UploadResponse` in `src/gateway/models/ingress.py` - exact values depend on your stack; run this against your own instance to see live output):
> ```python
> {
>   "status": "success",
>   "dataset_id": "dataset_<hash>",
>   "lakefs_uri": "lakefs://project-alpha/tyndp_nt_2030_demo/raw/dataset_<hash>/<filename>",
>   "lakefs_commit_id": "<sha>",
>   "format_detected": "yaml",
>   "validation_status": "passed",
>   "validation_hard_errors": [],
>   "validation_warnings": [],
>   "entity_counts": {"...": "..."},
>   "entity_total": 3269,          # baseline upload; sub-scenario shows the delta's own file, not the inflated count
>   "file_size_bytes": "...",
>   "checksum": "<sha256>",
>   "lineage_activity_id": None
> }
> ```
>
> **Do not use `result["commit_sha"]` or `result["branch"]`** - those keys don't exist on this response. The real fields are `lakefs_commit_id` and `lakefs_uri` (which embeds the branch). If you see the old keys anywhere, trust the `UploadResponse` model in `src/gateway/models/ingress.py` instead.

---

## Step 3 - Prove the Inflation: Query the Complete System Back Out

No reference-resolution code, no re-running the toolbox, no local files needed from here - just the `dataset_id`:

```python
sub_nodes = cesdh.get_system_nodes(sub_did, repository=REPOSITORY)

print(f"Entities in the inflated sub-scenario: {len(sub_nodes)}")
assert len(sub_nodes) == 3270, "expected the toolbox's own reported count"

battery = sub_nodes[sub_nodes["entity_id"].str.contains("BAT_DEMO")]
print(battery)

demand_attrs = cesdh.get_entity_attributes(sub_did, repository=REPOSITORY, entity_class="DemandUnit")
renamed = demand_attrs[
    (demand_attrs["entity_id"].str.contains("demand.electricity.al00"))
    & (demand_attrs["attribute"] == "name")
]
print(renamed[["entity_id", "attribute", "value"]])
```

> **Expected output:**
> ```
> Entities in the inflated sub-scenario: 3270
>
>          entity_id entity_class name
> 0    dataset_<hash>#BAT_DEMO  StorageUnit  Demo battery added via ScenarioManager
>
>                            entity_id attribute                              value
> 0  dataset_<hash>#demand.electricity.al00      name  MODIFIED: demand.electricity.al00
> ```

**That `3270` is the whole proof.** You changed exactly two things using CESDM's own tracked-operations API. You handed the Data Hub a delta file containing only those two changes. It reconstructed the identical entity count the toolbox itself reported locally - and it did so from a `dataset_id`, remotely, without your `ScenarioManager` session, your reference YAML, or your Python process still being alive.

---

## What Just Happened, and Why It Matters for Research

| CESDM toolbox alone | + Data Hub |
|---|---|
| You resolve the parent baseline yourself (`reference_scenario_dir`, `baseline_scenario_dir` arguments) | Parent resolution happens automatically at ingestion time |
| The full 3,270-entity model exists only in your Python process / local export | The full model is a permanent, versioned, checksummed LakeFS object |
| Re-deriving the same scenario later means re-running your script | `get_system_nodes(dataset_id)` reconstructs it from any machine, indefinitely |
| No record of *when* or *by whom* a scenario was produced | Every upload carries an immutable LakeFS commit, an owner, and a PROV-O timestamp |
| Comparing two scenario variants means diffing files by hand | Both variants are queryable side-by-side via SPARQL or `get_scenario_lineage()` |

This is the reproducibility guarantee a multi-scientist lab actually needs: the *derivation logic* stays exactly where it already lives - in `ScenarioManager`, in FEN team's existing conventions - and the Data Hub's only job is to make every version of every derived scenario permanently addressable and queryable by everyone on the team, without anyone re-running anyone else's script.

---

## Next Steps

- [How to Query Sub-Scenarios](../how-to/query-sub-scenarios.md) - the gateway-side mechanics of delta inflation and the baseline-first guardrail.
- [CESDM Ingestion & Query](06-cesdm-lifecycle.md) - the full YAML lifecycle, including hand-authored delta blueprints (no `ScenarioManager` required).
- [How to Track Lineage](../how-to/track-lineage.md) - recording and querying `derived_from=` / `run_id=` provenance for simulation outputs built on top of a scenario like this one.
- [Reference: API & SDK](../reference/api.md) - full `UploadResponse` schema and every SDK method signature.

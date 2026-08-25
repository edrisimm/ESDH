# ScenarioManager reference

`ScenarioManager` (`cesdm/sweet-cosi-cesdm/tools/scenario_manager.py`) is the CESDM toolbox's high-level API for deriving one scenario from another with explicit, logged change tracking. It wraps the same `Model`/`CesdmModel` engine used everywhere else in the toolbox - every mutation you make through `ScenarioManager` is also a mutation on a real `Model` instance, so `validate()` runs the identical CESDM schema checks as any other model.

This page documents the class as-is. For a full, verified worked example (build → derive → hand to the Data Hub → prove the inflation), see [5-Minute Proof](../tutorials/07-scenario-deltas.md).

---

## Constructing a Manager

### `ScenarioManager.from_yaml()` - recommended for single-file derivation

```python
@classmethod
def from_yaml(
    cls,
    reference_yaml_path: str,          # a Tier-3 blueprint (has a top-level scenario_content key)
    scenario_id: str,                  # unique ID for the NEW scenario you're deriving
    scenario_name: str,
    reference_scenario_id: str = "",   # defaults to the filename stem of reference_yaml_path
    description: str = "",
    target_year: Optional[int] = None,
    system_reference_year: Optional[int] = None,
    baseline_scenario_id: str = "",
    weather_year: Optional[int] = None,
    schema_path: Optional[str] = None,
) -> "ScenarioManager":
    ...
```

> **Requirement:** `reference_yaml_path` must be a Tier-3-style blueprint - a file with a top-level `scenario_content` key (as produced by `TYNDP_scenarios_declaration.py` or any hand-authored blueprint). A bare CESDM export like `simple_flat.yaml` (entity classes directly at the top level, no `scenario_content` wrapper) will fail - the file loaded internally is re-derived from `baseline_scenario_id`, not the literal object passed in.

### `ScenarioManager(reference_scenario_dir, baseline_scenario_dir, metadata, schema_path=None, verbose=False)` - full constructor

Used when reference blueprints and the baseline live in different directories (the layered-scenario layout under `examples/output/cesdm_scenarios/`). `metadata` is a `ScenarioMetadata` instance (see [Scenario Metadata Fields](#scenario-metadata-fields) below). Pass the *same* directory for both arguments when the reference scenario **is** the baseline.

---

## Making Tracked Changes

Every mutation method below does two things: applies the change to the underlying `Model`, and appends a `ComponentOperation` to `self.operations`. This operation log **is** the toolbox's explicit change-tracking mechanism - there is no separate diffing step to opt into.

| Method | Signature | Effect |
|---|---|---|
| `add_entity` | `(entity_class: str, entity_id: str) -> None` | Creates a new entity; inherited attribute defaults are applied automatically |
| `add_attribute` | `(entity_id: str, attribute_id: str, value: Any, unit: Optional[str] = None, provenance_ref: Optional[str] = None) -> None` | Sets an attribute; automatically classified as `ADD_ATTRIBUTE` (new) or `MODIFY_COMPONENT` (value changed) in the operation log |
| `add_relation` | `(entity_id: str, relation_id: str, target_entity_id: str) -> None` | Adds a relation edge (e.g. `hasInputCarrier`, `atNode`) |
| `del_entity` | `(entity_id: str) -> None` | Removes an entity |
| `sync_from_model` | `() -> None` | **Required after any of the above** before reading `get_scenario_data()` - pushes `Model` state back into the internal scenario dict. Nothing above updates that dict automatically. |

> **Attribute IDs must already exist in the global registry.** `add_attribute("X", "brand_new_attr", ...)` for an `attribute_id` never registered under `schemas/attributes/` fails at the `Model.add_entity()` call, not at schema load time - see [How to Extend the CESDM Schema](../how-to/extend-the-cesdm-schema.md) for the registration step and the exact failure mode.


### There is no `update_entity()` or `delete_entity()`

Neither method exists on `ScenarioManager` or on the underlying `Model`. The mechanism for changing
a value is **`add_attribute()` on an existing entity id** - re-adding overwrites, and the operation
log classifies it as `MODIFY_COMPONENT` rather than `ADD_ATTRIBUTE`:

```python
mgr.add_attribute("pf.ntc.ch.de", "maximum_power_flow_1_to_2", 8000.0)
# the exported blueprint reports:
#   modified_components: ['Interconnector.PowerFlowView']
```

Removal is different. `del_entity(entity_id)` exists and removes an entity from the model, but
nothing in the public API emits a `deleted_components` block directly - that block is produced by
the diff when an entity present in the reference is absent from the new model. Build the model
without the entity and let the diff detect it.


---

## Reading Back What Changed

| Method | Returns |
|---|---|
| `get_operations()` | `List[ComponentOperation]` - the full, timestamped log of every `add_*`/`del_entity` call |
| `get_diff_summary()` | `{"total_operations": int, "component_changes": {"create_component": n, "add_attribute": n, "modify_component": n, ...}, "reference_scenario": str, "new_scenario": str, "created_at": iso8601}` |
| `get_scenario_data()` | `Dict[str, Any]` - the **complete** new scenario (reference + all applied changes), the same shape as a bare CESDM export. Requires `sync_from_model()` first. |
| `get_metadata()` | Deep copy of the `ScenarioMetadata` |
| `component_exists(entity_class, entity_id)` | `bool` |
| `validate()` | `List[str]` - runs the underlying `Model.validate()`; empty list means schema-clean |

---

## Exporting

| Method | Output |
|---|---|
| `export_blueprint_yaml(output_path)` | **The delta only** - `scenario_metadata` + `scenario_content.{added_components, modified_components, deleted_components}`. This is what you hand to the Data Hub as a sub-scenario upload. See [shape below](#exported-blueprint-shape). |
| `export_yaml(output_path)` | The complete new scenario (same content as `get_scenario_data()`), written to disk |
| `export_blueprint_csv(output_path)` | Delta as one CSV table |
| `export_manifest(output_path)` | Machine-readable summary of what changed |
| `export_summary_markdown(output_path=None)` | Human-readable Markdown changelog |

### Exported blueprint shape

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
          name:                              # note: dict keyed by attribute id here,
            value: 'MODIFIED: demand.electricity.al00'   # not a list - see below
```

> **The attribute shape is asymmetric by design, not a typo.** `added_components` entities use the full entity export format - a **list** of `{id, value, unit?}` objects (the same shape `export_yaml()` produces for any entity). `modified_components` entities use a **dict** keyed by attribute id, containing only the changed value - because a modification only needs to say *what changed*, not restate the whole entity. Relations follow the same rule: `relations: [{id, target_entity_ids}]` when present in either block.

This is exactly the format `src/gateway/routers/ingress.py`'s sub-scenario inflation path (`build_model_from_sub_scenario`) expects - no translation layer between `ScenarioManager`'s output and the Data Hub's input.

---

## Scenario Metadata Fields

`ScenarioMetadata` / `SystemMetadata` fields are identical whether you build them via `ScenarioManager.from_yaml()`'s keyword arguments or hand-author a blueprint's `scenario_metadata` block directly. Full field table (including the gateway-facing JSON shape for `POST /ingress/upload`'s `scenario_metadata` form field): [Reference: API & SDK - Scenario Metadata Schema](api.md#scenario-metadata-schema).

---

## See Also

- [5-Minute Proof](../tutorials/07-scenario-deltas.md) - the full worked example this reference page is drawn from, run end-to-end against a real 3,269-entity TYNDP baseline.
- [How to Query Sub-Scenarios](../how-to/query-sub-scenarios.md) - what happens to an exported blueprint after it reaches the gateway (parent resolution, inflation, the baseline-first guardrail).
- [How to Extend the CESDM Schema](../how-to/extend-the-cesdm-schema.md) - registering new attribute/relation/entity types that `ScenarioManager` can then reference.

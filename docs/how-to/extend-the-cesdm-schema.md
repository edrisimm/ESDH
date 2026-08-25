# Extend the CESDM schema

This guide shows how to add a new energy carrier, asset class, or custom entity type to the CESDM V4 schema that `cesdm/sweet-cosi-cesdm` and the Data Hub gateway both load - without touching gateway code.

> **Scope note:** this is about extending the *schema* (what classes/attributes exist), not the Data Hub platform. The schema lives entirely in `cesdm/sweet-cosi-cesdm/schemas/` and is owned by the CESDM toolbox; the gateway only reads it at startup (`ModelRegistry.load_schema()` in `src/gateway/services/cesdm_store.py`) and never modifies it.

---

## The Two Discovery Mechanisms - and Why the Distinction Matters

The schema loader (`Model.load_classes_from_yaml()` in `ear_toolbox.py`) treats **entity classes** and **attributes/relations** differently:

| Component | Discovery | Where new files go |
|---|---|---|
| **Entity classes** (`schemas/entities/**/*.yaml`) | **Automatic, recursive.** `entities_dir.rglob("*.y*ml")` walks every subfolder. Any new `.yaml` file anywhere under `schemas/entities/` is picked up - no registration step. | Any subfolder, including a new one you create (e.g. `schemas/entities/Assets/` or your own `schemas/entities/_MyVectors/`) |
| **Attributes** (`schemas/attributes/`) and **relations** (`schemas/relations/`) | **Explicit, via `_index.yaml`.** Each folder has an `_index.yaml` with an `imports:` list naming the files to load. A new attributes/relations file that isn't listed there is silently never loaded. | A new file under `schemas/attributes/` or `schemas/relations/`, **plus** an added line in the corresponding `_index.yaml` |

> **The gotcha this catches:** an entity file can reference an attribute `id` that isn't in the global registry, and `load_classes_from_yaml()` will **not** raise an error - the class loads and reports itself present in `Model.classes`. The failure surfaces later and less obviously: `model.add_entity(...)` raises `AttributeError: 'NoneType' object has no attribute 'default'` the first time you try to instantiate that class. Register the attribute first; don't rely on the loader to catch a missing one for you.

---

## Step 1 - Register the New Attribute

Add a file under `schemas/attributes/` (one attribute or a related group per file is the existing convention - see `carrier.yaml`, `generator.yaml`, `economics.yaml`):

```yaml
# schemas/attributes/custom_vector.yaml
attributes:

  ammonia_purity_pct:
    description: Purity of the ammonia stream, percent.
    label: Ammonia Purity
    value:
      type: decimal
      default: 99.5
      constraints:
        minimum: 0.0
        maximum: 100.0
    unit:
      constraints:
        enum:
          - percent
```

Register it in `schemas/attributes/_index.yaml`:

```yaml
imports:
  - attributes.yaml
  - carrier.yaml
  - economics.yaml
  - demand_flex.yaml
  - generator.yaml
  - dynamic.yaml
  - custom_vector.yaml    # ← added
```

New relations follow the identical pattern under `schemas/relations/` and `schemas/relations/_index.yaml` - same loader function, same `imports:` mechanism.

---

## Step 2 - Add the New Entity Class

Drop a new YAML file anywhere under `schemas/entities/` (a new subfolder is fine - the loader doesn't care about directory naming):

```yaml
# schemas/entities/_CustomVectors/AmmoniaCarrier.yaml
name: AmmoniaCarrier
parents:
- EnergyCarrier          # inherits co2_emission_intensity, energy_carrier_cost, etc.
description: A custom energy vector - green ammonia.
attributes:
- id: ammonia_purity_pct  # must already exist in the global attribute registry (Step 1)
  required: false
```

`parents:` uses the same single-inheritance mechanism as every other V4 class - `resolve_inheritance()` merges the parent's attributes and relations into your new class automatically, including its defaults.

---

## Step 3 - Verify It Loads and Validates

This is the exact sequence used to verify this guide before publishing it - copy-paste it against your own added files:

```python
import sys
sys.path.insert(0, "cesdm/sweet-cosi-cesdm")

from cesdm_toolbox import Model

m = Model()
m.load_classes_from_yaml("cesdm/sweet-cosi-cesdm/schemas")
m.resolve_inheritance()
m.build_class_indexes()
print("Total classes:", len(m.classes))

m.add_entity("AmmoniaCarrier", "NH3_TEST")
m.add_attribute("NH3_TEST", "ammonia_purity_pct", 99.8)
m.add_attribute("NH3_TEST", "name", "Green ammonia test carrier")

print("Validation errors:", m.validate())
print(m.entities["AmmoniaCarrier"]["NH3_TEST"].data)
```

> **Expected output** (captured from an actual run - 105 pre-existing classes + 1 new one):
> ```
> Total classes: 106
> Validation errors: []
> {'co2_emission_intensity': {'value': 0.0, 'unit': 'tCO2/MWh'}, 'energy_carrier_cost': {'value': 0.0, 'unit': 'MU/MWh'}, 'ammonia_purity_pct': {'value': 99.8, 'unit': 'percent'}, 'name': {'value': 'Green ammonia test carrier'}}
> ```
>
> Note `co2_emission_intensity` and `energy_carrier_cost` appear with their **inherited defaults** from `EnergyCarrier` - you didn't set them, `resolve_inheritance()` did.

---

## Step 4 - The Gateway Needs Zero Changes

The gateway's `ModelRegistry.load_schema()` (`src/gateway/services/cesdm_store.py`) points at the identical `cesdm/sweet-cosi-cesdm/schemas` directory (mounted into the container at `/app/schemas` - see [Configuration](../reference/configuration.md)) and calls the same `load_classes_from_yaml()` you just tested. Restart the gateway (`docker compose restart gateway`) and:

- `GET /health`'s `cesdm_classes_loaded` count increases by however many new classes you added.
- `POST /ingress/upload` accepts YAML/JSON files containing your new class at Tier 2 or Tier 3 with full schema validation - no router, model, or validator code changes anywhere in `src/gateway/` or `src/ingestion/`.
- `energy:containsEntityClass "AmmoniaCarrier"` becomes a valid catalog filter the moment the first dataset containing it is ingested.

This is the direct consequence of the architecture described in [Architecture and semantics](../concepts/architecture.md): *"CESDM evolves independently. A new version of the toolbox... requires only updating the file in the container: gateway code does not change."*

---

## See Also

- [Reference: Scenario Manager](../reference/scenario-manager.md) - the higher-level API for deriving whole scenarios (not just individual classes) with explicit change tracking.
- [Capability: Automated Validation & Ingestion](../concepts/capabilities/validation-and-ingestion.md) - how Tier 1/2/3 fingerprinting decides whether your new class triggers full schema validation.
- [Architecture and Semantics](../concepts/architecture.md#why-cesdm-is-an-upstream-validation-gate) - why the schema is deliberately decoupled from gateway code.

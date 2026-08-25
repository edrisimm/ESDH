# Fix a tier misclassification

**Problem:** a file was routed to the wrong ingestion tier - your CESDM model skipped validation, or
your generic config was rejected for failing a CESDM schema it was never meant to satisfy.

**Solution:** `force_tier`, which bypasses automatic fingerprinting entirely.

---

## How classification works

The gateway inspects each file's own structure - key trees, block arrays, CSV column headers - and
scores it against known CESDM vocabulary. No schema tags or format declarations are required from
you.

| Tier | Name | Formats | Detected by | Pipeline action |
|---|---|---|---|---|
| 3 | Scenario Blueprint | `.yaml` / `.yml` only | `scenario_content` or `scenario_metadata` (confidence 1.0); or ≥2 delta markers (`added_components`, `modified_components`, `deleted_components`) | Full CESDM validation + baseline-first guardrail + delta inflation |
| 2 | CESDM-Aligned Data | JSON, YAML, CSV | ≥2 known CESDM entity class names, or network topology keys (`nodes`, `buses`, `transformers`, `lines`, `generators`, `loads`, `storage_units`); CSV filename or ≥2 column headers matching class conventions | Full CESDM structural validation; always treated as a complete baseline, never a delta |
| 1 | Generic Asset | JSON, YAML, CSV | Fallback: no Tier 2/3 fingerprint, **or a partial match below 60 % confidence** | Skip schema validation; store the raw file and index minimal metadata |

A partial match below the threshold falls to Tier 1 with a **diagnostic warning, never a hard
error** - the platform prefers storing your file to rejecting it.

---

## The two failure cases

Because routing relies on structure rather than declarations, files with non-standard or
domain-specific topology keys can be misclassified in either direction.

### Case 1: CESDM file routed as Generic Asset (false negative)
A CESDM model file whose top-level keys are custom or abbreviated (e.g. `EB` instead of `ElectricalBus`) will score below the 60% confidence threshold and land in Tier 1. The console log will include a warning like:

```text
WARNING  Partial structural match: candidate Tier 2 with 50% confidence (threshold 60%).
         Routed to Tier 1 (Generic Asset) to avoid false validation failures.
         Override with force_tier='cesdm' or force_tier='scenario' if this file
         uses non-standard topology keys that the fingerprinter does not recognise.
```

### Case 2: Generic config accidentally triggering CESDM validation (false positive)
A generic simulation config that happens to contain a key like `nodes` or `carriers` alongside other config keys may score ≥ 60% and land in Tier 2, resulting in unexpected CESDM validation errors.

## Overriding with `force_tier`

Pass the `force_tier` keyword argument to `cesdh.upload_raw()` to bypass automatic fingerprinting entirely:

```python
import cesdh

# Force a CESDM file with non-standard keys through full schema validation
cesdh.upload_raw(
    "my_model_custom_keys.yaml",
    owner="alice",
    repository="project-alpha",
    branch="scenario_CH_2040",
    force_tier="cesdm",       # "generic" | "cesdm" | "scenario"
)

# Force a generic config to skip validation even if it matches some CESDM keys
cesdh.upload_raw(
    "simulation_config.yaml",
    owner="alice",
    repository="project-alpha",
    branch="main",
    force_tier="generic",
)

# Force a YAML scenario file through Tier 3 (full validation + delta inflation)
cesdh.upload_raw(
    "scenario_delta.yaml",
    owner="alice",
    repository="project-alpha",
    branch="scenario_CH_2040",
    force_tier="scenario",
)
```

The `force_tier` values map directly to the three ingestion tiers: `"generic"` → Tier 1 (bypass validation), `"cesdm"` → Tier 2 (CESDM structural validation, treated as baseline), `"scenario"` → Tier 3 (full scenario validation + delta inflation). For Tier 3 YAML files the gateway automatically extracts `scenario_metadata` from the file's embedded `scenario_metadata` section, so the dataset is always discoverable via the Scenarios catalog without requiring explicit `scenario_metadata` in the upload call.

Scenario binding is independent of tier. See
[Manage datasets - scenarios hold multiple datasets](manage-datasets.md#scenarios-hold-multiple-datasets)
for `scenario_ids`, branch inference, and retrospective binding.

---

## Which value to use

| Your file is… | Pass | Effect |
|---|---|---|
| Raw measurements, a config, anything not a CESDM model | `force_tier="generic"` | Stored and catalogued; no schema validation |
| A CESDM system model with unusual key names | `force_tier="cesdm"` | Full CESDM structural validation, treated as a complete baseline |
| A scenario envelope or delta blueprint | `force_tier="scenario"` | Full validation, plus delta inflation against the parent baseline |

**The most common case by far is `"generic"`.** Raw profiles, time series and simulation configs are
not CESDM models, and Tier 2 validation would reject them for failing a schema they were never meant
to satisfy.

---

## Next steps

- [Capability: validation and ingestion](../concepts/capabilities/validation-and-ingestion.md) - the full pipeline and its design rules.
- [Manage datasets](manage-datasets.md) - scenario binding, versioning, deletion.
- [Query sub-scenarios](query-sub-scenarios.md) - what Tier 3 delta inflation actually does.
- [Troubleshooting](troubleshooting.md) - other ingestion failures.

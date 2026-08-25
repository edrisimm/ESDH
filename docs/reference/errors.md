# Error reference

What each failure means and what to do about it. For diagnosis walkthroughs see
[Troubleshooting](../how-to/troubleshooting.md).

---

## HTTP status codes

### `400 Bad Request`

| Cause | Fix |
|---|---|
| SPARQL contains a blocked keyword | Only read operations are permitted. Blocked: `INSERT`, `DELETE`, `DROP`, `CLEAR`, `LOAD`, `CREATE`, `COPY`, `MOVE`, `ADD`, `SERVICE` |
| SPARQL has no `GRAPH` clause (`UnscopableQueryError`) | A query targeting the default graph cannot be scoped to one project. Wrap all triple patterns in an explicit `GRAPH` block |
| SPARQL has unbalanced braces | The scoping guard needs to match braces to inject the filter |
| `confirm` does not match the repository name on `DELETE /versioning/repository` | Pass `?confirm=<repository-name>` exactly |
| LakeFS rejected a branch or tag name | Letters, digits, `_` and `-` only; no leading dash, no slashes |

### `404 Not Found`

| Cause | Fix |
|---|---|
| `dataset_id` not in Fuseki | Check the id; it may have been deleted |
| The file is no longer in LakeFS | The catalog row survived a storage failure - see [Delete a whole project](../how-to/manage-datasets.md#delete-a-whole-project) |
| **The dataset belongs to a different repository** | Deliberate. A caller in `project-beta` gets `404` for a `project-alpha` dataset even holding a valid `dataset_id` - never another tenant's data |

### `409 Conflict`

| Cause | Fix |
|---|---|
| An active dataset with the same `(repository, branch, filename)` exists | Use a different filename or branch, or `force=True` to supersede. `detail.existing_dataset_ids` names what is already there |
| The repository already exists (`POST /versioning/repository`) | Strict by design, so a typo fails loudly. Uploads still autoprovision |
| The branch already exists (`POST /versioning/branches`) | Same |
| The tag already exists (`POST /versioning/tags`) | Tags are immutable and are never silently repointed |
| Other scenarios reference this one (`DELETE /scenarios/{id}`) | Pass `?force=true` to proceed anyway |

### `422 Unprocessable Entity`

| Cause | Fix |
|---|---|
| `X-CESDH-Repository` missing | Mandatory on every dataset-touching route. The SDK sends it automatically |
| Repository name fails the bucket-safe check | Must match `^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$` |
| CESDM hard validation errors | Type errors or missing required attributes; the detail body lists each one |
| Unrecognised `dcat_metadata` key | Rejected rather than dropped. Use a curated alias, a CURIE in a declared prefix, or a full IRI - see [RDF vocabulary](rdf-vocabulary.md#key-forms). The LakeFS write is rolled back first |
| `scenario_ids` empty or all blank | Supply at least one non-blank id |
| Unrecognised file format | Only `.yaml`, `.yml`, `.json`, `.csv`, `.h5`, `.hdf5`, `.zip` are accepted |

### `500 Internal Server Error`

| Cause | What happened |
|---|---|
| Fuseki catalog write failed, LakeFS rollback **succeeded** | The transaction aborted cleanly. Nothing was stored; retry |
| Fuseki catalog write failed, LakeFS rollback **also failed** | Orphaned storage state. The log carries `"LakeFS rollback FAILED - orphaned storage state"`. An operator must inspect the branch for uncommitted objects |
| NL-to-SPARQL failure | Usually the Ollama model is not loaded - see [Troubleshooting](../how-to/troubleshooting.md) |

### `502 Bad Gateway`

LakeFS returned an unexpected error: upload failed, deletion failed, or a commit failed. Fuseki
metadata is untouched at this point.

### `503 Service Unavailable`

Fuseki or LakeFS is unreachable. On `DELETE /datasets/{id}` it can also mean the Fuseki update
failed *after* the LakeFS deletion succeeded - a partial state, described in the detail message.

---

## Upload response statuses

`POST /ingress/upload` returns **`201` even when validation fails.** Validation failure is a
reported outcome, not an exception.

| `status` | Meaning |
|---|---|
| `"success"` | Stored and catalogued |
| `"validation_failed"` | Rejected. `validation_hard_errors` lists each violation |

| `validation_status` | Meaning |
|---|---|
| `"passed"` | Clean |
| `"warnings"` | Non-critical deviations; the file **was** stored. See `validation_warnings` |
| `"failed"` | Hard errors; nothing was stored |

```python
result = cesdh.upload_raw(...)
if result["status"] == "validation_failed":
    for err in result["validation_hard_errors"]:
        print(err)
```

### CESDM validation message format

```
[ClassName:entity_id] <message>
```

Classified as a **hard error** when the message contains `"required"` + `"missing"`, or `"type"` +
`"expected"` / `"invalid"`. Everything else is a warning.

```
co2_emission_intensity: expected float, got str - EnergyCarrier 'carrier.electricity'
nominal_power_capacity: required field missing - ThermalGenerationUnit.DispatchView 'tech.gas_ocgt.ch00'
```

---

## Python exceptions

| Exception | Raised by | Meaning |
|---|---|---|
| `TypeError` | Any `cesdh` function | `repository` was omitted. It has no default |
| `ValueError` | Any `cesdh` function | A required argument was blank or malformed: a whitespace `repository`, an invalid `branch` or `tag` name, an `owner` or `run_id` containing spaces, an empty `dataset_id` |
| `cesdh.CesDHQueryError` | The DataFrame helpers | The gateway call or SPARQL parse failed. Subclasses `RuntimeError` |
| `requests.HTTPError` | Everything else | Carries `.response.status_code` and `.response.json()["detail"]` |

---

## Gateway-side exceptions in logs

| Exception | Meaning |
|---|---|
| `SubScenarioInflationError` | A sub-scenario's parent baseline could not be resolved. The catalog entry is created; the system-graph write is **deferred**. Upload the baseline, then re-upload the sub-scenario |
| `UnscopableQueryError` | A query has no `GRAPH` clause and cannot be scoped to a repository → `400` |
| `MetadataValidationError` | Caller-supplied `dcat_metadata` cannot be expressed as RDF → `422` |
| `LakeFSConflictError` | Repository, branch or tag already exists → `409` |
| `LakeFSValidationError` | LakeFS rejected a name → `400` |
| `LakeFSError` | LakeFS unreachable or returned an unexpected error → `502` / `503` |
| `FusekiError` | Fuseki unreachable or returned an error → `503` |

---

## Messages worth recognising

**`Scenario 'X' is not published in repository 'Y'`** - a sub-scenario names a parent that was never
uploaded. Publishing a scenario others will build on means **uploading** it, not just referencing it
locally.

**`storage namespace already in use`** - from LakeFS when recreating a project whose MinIO bucket
still exists. Caused by deleting a LakeFS repository out of band; use
[`delete_repository()`](../how-to/manage-datasets.md#delete-a-whole-project) instead.

**`AttributeError: 'NoneType' object has no attribute 'default'`** - from the CESDM toolbox when
`add_entity()` instantiates a class referencing an attribute id that was never registered under
`schemas/attributes/`. The schema loader does not catch a missing attribute at load time; the
failure surfaces here. See [Extend the CESDM schema](../how-to/extend-the-cesdm-schema.md).

**`Partial structural match: candidate Tier 2 with 50% confidence (threshold 60%)`** - a warning,
not an error. The file was routed to Tier 1. See
[Fix a tier misclassification](../how-to/fix-tier-misclassification.md).

---

## Next steps

- [Troubleshooting](../how-to/troubleshooting.md) - symptom-first diagnosis.
- [First-run problems](../getting-started/first-run-problems.md) - the setup-stage failures.
- [Gateway HTTP API](api.md) - per-endpoint error tables.

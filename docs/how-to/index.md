# How-to guides

Task-oriented procedures. Each page assumes the stack is running and `cesdh` is installed - see
[Getting Started](../getting-started/index.md) if not.

---

## Working with data

| Guide | Task |
|---|---|
| [Browse the catalog](browse-the-catalog.md) | Find a dataset without writing SPARQL or knowing its id |
| [Query into DataFrames](query-into-dataframes.md) | Pull model contents into Pandas - the copy-paste cookbook |
| [Search with natural language](search-with-natural-language.md) | Ask in plain English; fall back to SPARQL when precision matters |
| [Query sub-scenarios](query-sub-scenarios.md) | Work with delta blueprints and their inflated system graphs |
| [Work with large files](work-with-large-files.md) | Upload and retrieve multi-GB HDF5, DataPackage ZIPs, and anything above the multipart threshold |

## Managing the lifecycle

| Guide | Task |
|---|---|
| [Manage datasets](manage-datasets.md) | Upload, bind to scenarios, version, supersede, delete - including whole-project teardown |
| [Version and branch](version-and-branch.md) | Isolate scenario work on branches, compare versions, merge to `main` |
| [Track lineage](track-lineage.md) | Declare `derived_from` / `run_id` and query the PROV-O ancestry graph |
| [Fix a tier misclassification](fix-tier-misclassification.md) | Override structural fingerprinting with `force_tier` |

## Extending and operating

| Guide | Task |
|---|---|
| [Extend the CESDM schema](extend-the-cesdm-schema.md) | Add an attribute, relation or entity class - with no gateway changes |
| [Operate the stack](operate-the-stack.md) | Start, stop, inspect, reset; `make` targets and the capability demo |
| [Troubleshooting](troubleshooting.md) | Symptom-first diagnosis when something misbehaves |

---

## Frequently needed

**Upload raw data that is not a CESDM model** → `force_tier="generic"`
([why](fix-tier-misclassification.md))

**Make a file findable by its properties** → `dcat_metadata=` at upload
([vocabulary](../reference/rdf-vocabulary.md#dcat-discovery-metadata))

**Replace a file but keep the old version** → `force=True`
([supersession](manage-datasets.md#superseding-a-dataset-forcetrue))

**Give someone a citable reference** → `cesdh.create_tag()`
([tags](../reference/sdk.md#create_tag-list_tags))

**Bind a dataset to a scenario after upload** → `cesdh.relate_data_to_scenarios()`
([retrospective binding](manage-datasets.md#retrospective-binding))

---

## Next steps

- [Tutorials](../tutorials/index.md) - if you want a guided path rather than a single task.
- [Reference](../reference/index.md) - exact signatures and predicates.

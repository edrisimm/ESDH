# Your first upload, end to end

[Getting Started](index.md) got the stack running. This page proves the round trip with a script
you can run, then points at the three larger examples that build on it.

**Prerequisites:** the stack is up and `cesdh` is installed.
**Result:** a file uploaded, found by its *contents*, downloaded back, and verified byte-for-byte.

---

## Run it

```bash
python examples_cesdh/quickstart.py
```

Two minutes. It creates a small CSV, uploads it with discovery metadata, finds it by carrier rather
than by filename, downloads it back, and compares SHA-256 hashes.

---

## The four calls everything else is built on

```python
import cesdh

cesdh.upload_raw("f.csv", owner="me", repository="my-project", force_tier="generic")
cesdh.sparql("SELECT ...", repository="my-project")
cesdh.download_to_dataframe(dataset_id, repository="my-project")
cesdh.download_to_file(dataset_id, destination="f.csv", repository="my-project")
```

Everything else in this documentation - scenarios, deltas, lineage, multi-researcher handoffs - is
elaboration on those four.

`repository` is required on every one of them. It is your project, and it is the isolation
boundary: a caller scoped to one repository cannot download another's files even with a valid
`dataset_id`. (Metadata isolation is weaker - see
[the limitation note](../concepts/capabilities/semantic-search.md#known-limitation-catalog-metadata-is-not-fully-isolated).)

---

## Making a file findable

The point of a catalog is asking *"which datasets are Swiss solar?"* without knowing what anyone
named the file. That only works if the facts travel with the upload:

```python
cesdh.upload_raw(
    "CH_solar_irradiation_2024.csv",
    owner="FEN-team",
    repository="my-project",
    force_tier="generic",
    description="Swiss hourly global horizontal irradiation",
    dcat_metadata={
        "carrier": "solar",
        "unit": "W/m2",
        "temporal_resolution": "PT1H",
        "spatial_coverage": "CH",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "source": {"iri": "https://re.jrc.ec.europa.eu/pvg_tools/en/"},
    },
)
```

Each field becomes a typed triple in a published vocabulary - QUDT for units, DCAT 3 for temporal
resolution, Dublin Core for licence and provenance - and is *also* emitted as a `dcat:keyword`, so
free-text discovery keeps working for people who never learn the predicate names. Full table:
[RDF Vocabulary - DCAT discovery metadata](../reference/rdf-vocabulary.md#dcat-discovery-metadata).

**Metadata cannot be added later.** `/search/sparql` refuses writes by design, so the catalog
cannot be retro-edited through the public API. Whatever should be findable must travel with the
upload. (Scenario bindings are the one exception - they have
[their own endpoint](../how-to/manage-datasets.md#retrospective-binding).)

---

## Where to go from here

Four runnable examples, in the order they make sense. Each assumes the previous. Stop when you have
what you need.

| # | Run this | Minutes | What you learn |
| :-- | :--- | :-- | :--- |
| 1 | `python examples_cesdh/quickstart.py` | 2 | upload → search → download → verify. The whole platform in four calls |
| 2 | `python examples_cesdh/raw_data_hub_lifecycle.py` | 5 | real open data (PVGIS / OPSD), DCAT metadata, catalog queries |
| 3 | `python examples_cesdh/multi_researcher_cesdm_workflow.py` | 10 | CESDM scenarios, delta blueprints, A → B → C lineage |
| 4 | `python user-guide-example-run.py` | 15 | the full API surface, section by section |

Each has a written companion:

- Example 2 → [Tutorial: Raw data lifecycle](../tutorials/03-raw-data-lifecycle.md)
- Example 3 → [Tutorial: Multi-researcher lineage](../tutorials/09-multi-researcher.md)
- Example 4 → the slide deck `energy-hub-tutorial-slides.md` at the repository root

---

## Next steps

- **[First-run problems](first-run-problems.md)** - the five things that trip people up, and what to do.
- **[Concepts](../concepts/index.md)** - repositories, branches, tiers, scenarios, shredding.
- **[Tutorials](../tutorials/index.md)** - the full learning path.
- **[Query into DataFrames](../how-to/query-into-dataframes.md)** - the SPARQL-to-Pandas cookbook.

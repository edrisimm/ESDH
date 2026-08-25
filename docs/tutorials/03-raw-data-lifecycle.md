# Raw data lifecycle

Most energy research does not begin with a model. It begins with a folder of
downloaded profiles: an irradiation series from a Zenodo deposit, a national
generation curve from OPSD, a load profile from a Dataverse record. Those files
are the raw material, and they usually live in a shared drive long before anyone
writes a CESDM model.

This tutorial walks through storing that raw material, describing it, making it findable, and
handing it back byte-for-byte - **without requiring a CESDM system model first**.

**Time:** ~20 minutes.
**Prerequisites:** the stack is running and `cesdh` is installed - see
[Getting Started](../getting-started/index.md).
**Result:** three real open-data profiles in the catalog, discoverable by carrier and country
rather than by filename, and a verified byte-for-byte round trip.

**Run it instead of reading it:**

```bash
python examples_cesdh/raw_data_hub_lifecycle.py
```

---

## The lifecycle at a glance

![Illustration 3: Raw data lifecycle](../assets/illustrations/illustration_3_esdh_raw_data_lifecycle.svg)

Four steps, each one SDK call away:

| Step | What happens | SDK surface |
| :--- | :--- | :--- |
| **1 - Upload & store** | Repository and research branch created, raw CSVs written to MinIO through LakeFS | `create_repository()`, `create_branch()`, `upload_raw()` |
| **2 - Annotate** | DCAT metadata attached at ingest: title, coverage, resolution, carrier, units, licence, provenance | `upload_raw(description=…, scenario_metadata=…)` |
| **3 - Search** | Catalog queried by DCAT attribute - country **and** carrier, not filename | `sparql()`, `search()` |
| **4 - Fetch** | Selected dataset streamed back into a clean workspace and verified | `download_to_file()` |

No LakeFS, MinIO or Fuseki credential ever reaches the researcher's script; the
gateway owns that boundary.

---

## Step 1 - Upload and store

A repository is one project; a branch is one revision of that project's data.
Both are created explicitly so a mistyped project name fails loudly instead of
silently provisioning a second repository:

```python
client = CESDHClient(repository="raw-energy-timeseries")
client.create_repository()                       # 409 if it already exists
client.create_branch("dev-2024-update", source="main")
```

!!! warning "Branch names cannot contain slashes"
    LakeFS rejects branch ids that are not letters, digits, underscores or
    dashes. `dev/2024-update` fails validation inside LakeFS itself; use
    `dev-2024-update`. The SDK rejects such names client-side before any HTTP
    call, and the gateway answers `422`/`400`. A `503` from these routes means
    LakeFS is genuinely unreachable.

## Step 2 - Annotate with DCAT

Metadata is attached **at ingest**, not afterwards: the `/search/sparql`
endpoint deliberately refuses `INSERT`/`DELETE`, so the catalog cannot be
retro-edited through the public API. Everything a dataset should be findable by
has to travel with the upload.

```python
client.upload_model(
    "data/raw_staging/CH_solar_irradiation_2024.csv",
    owner="FEN-team",
    branch="dev-2024-update",
    force_tier="generic",                       # raw measurements, not a CESDM model
    description="Swiss hourly global horizontal irradiation · carrier: solar · "
                "units: W/m2 · temporal_resolution: PT1H · spatial_coverage: CH · "
                "licence: CC-BY-4.0 · observed_period: … · provenance: pvgis:JRC/…",
    scenario_metadata={"geographic_region": "Switzerland"},
)
```

`force_tier="generic"` matters. Raw profiles are not CESDM system models, and
Tier 2 validation would reject them for failing a schema they were never meant
to satisfy. Tier 1 stores the bytes and skips schema validation.

### How the fields land in the catalog

Each field maps onto a published vocabulary rather than a bespoke predicate:

| Field | Predicate | Vocabulary | Notes |
| :--- | :--- | :--- | :--- |
| `carrier` | `energy:energyCarrier` | platform-local | no cross-domain standard exists; mirrors CESDM's `EnergyCarrier` |
| `unit` | `qudt:hasUnit` | **QUDT** | the RDF standard for units of measure |
| `temporal_resolution` | `dcat:temporalResolution` | **DCAT 3** | typed `xsd:duration`, e.g. `"PT1H"` |
| `license` | `dcterms:license` | **DCAT / DC** | emitted as a dereferenceable IRI when given a URL |
| `spatial_coverage` | `dcterms:spatial` | **DCAT / DC** | |
| `temporal_start` / `_end` | `dcterms:temporal` → `dcat:startDate` / `dcat:endDate` | **DCAT 3** | a proper `dcterms:PeriodOfTime` node, typed `xsd:dateTime` |
| `publisher` | `dcterms:publisher` | **DCAT / DC** | |
| `source` | `dcterms:source` | **DC** | the upstream record or API the bytes came from |
| `theme` | `dcat:theme` | **DCAT** | |
| `accrual_periodicity` | `dcterms:accrualPeriodicity` | **DCAT / DC** | update frequency |
| `measurement_type` | `energy:measurementType` | platform-local | the measured quantity, e.g. `ghi_w_per_m2` |
| `keywords` | `dcat:keyword` | **DCAT** | explicit caller tags |

Two properties make this worth the extra vocabulary:

**Every field is optional and additive.** A dataset uploaded without
`dcat_metadata` produces byte-identical triples to before, so nothing that
already worked changed.

**Domain fields double as keywords.** Setting `carrier="solar"` also emits
`dcat:keyword "solar"`, so free-text discovery keeps working for people who
never learn that `energy:energyCarrier` exists. You get precision when you want
it and forgiveness when you don't.

### Extending the vocabulary without changing code

The shorthand fields above are conveniences, not the whole vocabulary - a catalog that needs a code
change and a gateway rebuild per new field is not a catalog. Metadata keys therefore accept three
forms:

| Key form | Example | Use when |
| :--- | :--- | :--- |
| shorthand alias | `"carrier": "solar"` | it is one of the curated energy fields |
| CURIE | `"dcterms:conformsTo": "https://…"` | the predicate lives in a declared prefix (`dcat`, `dcterms`, `prov`, `qudt`, `skos`, `energy`, `cesdm`, `owl`, `rdf`, `xsd`) |
| full IRI | `"<http://example.org/o#archetype>": "SFH-1980"` | any other vocabulary, no registration needed |

Values are equally open:

```python
dcat_metadata={
    "energy:biddingZone": "DE-LU",                                   # plain literal
    "energy:voltageLevel": {"value": 380, "datatype": "xsd:double"}, # typed literal
    "dcterms:source": {"iri": "https://zenodo.org/record/1"},        # forced IRI
    "theme": ["energy", "climate"],                                  # multi-valued
}
```

**Unknown keys are rejected, never dropped.** A bare key that is not a shorthand
alias, an undeclared prefix, or a malformed IRI returns `422` naming the problem
and listing the alternatives. The upload is rolled back out of LakeFS first, so
a rejected write leaves no orphaned object - the same atomicity contract as a
failed catalog write.

!!! warning "Why keys are validated so strictly"
    A CURIE or IRI key lands in the *predicate* position of a SPARQL `INSERT`.
    That is the one place caller-controlled text could alter query structure, so
    prefixes are checked against the declared set and local names against a
    conservative pattern - rejected outright rather than escaped, because no
    legitimate predicate needs a space or a quote. Values remain escaped
    literals: a value containing `" . energy:x energy:pwn "` is emitted as one
    literal, and the resulting update still parses cleanly under `rdflib`.

## Step 3 - Search by attribute, not by filename

The point of a catalog is asking *"which datasets are Swiss solar?"* without
knowing what anyone named the file:

```sparql
SELECT DISTINCT ?dataset_id ?title ?carrier ?unit ?resolution ?licence WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
             dcterms:identifier ?dataset_id ;
             dcat:title ?title ;
             energy:energyCarrier ?carrier ;
             dcterms:spatial ?spatial ;
             energy:lakefsBranch "dev-2024-update" .
    OPTIONAL { ?dataset qudt:hasUnit ?unit . }
    OPTIONAL { ?dataset dcat:temporalResolution ?resolution . }
    OPTIONAL { ?dataset dcterms:license ?licence . }
    FILTER(LCASE(?carrier) = "solar")
    FILTER(LCASE(?spatial) = "ch")
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} ORDER BY ?title
```

Both filters are exact equality on typed predicates, so the result carries the
units and resolution alongside the match:

```text
1 hit(s):
  - CH_solar_irradiation_2024.csv (Switzerland)  [solar · W/m2 · PT1H]
```

!!! note "Bind the subject to `?dataset`"
    The gateway splices `?dataset energy:inRepository "…"` into every catalog
    `GRAPH` block to enforce tenant isolation. If your query never binds
    `?dataset`, that injected pattern is a free variable and cross-joins every
    dataset in the project - you get each real row back once per dataset.

A natural-language path (`client.search("solar irradiation for Switzerland")`)
runs the same catalog through a local LLM translator. It is convenient but
non-deterministic; the SPARQL above is the reliable path.

## Step 4 - Fetch and verify

```python
client.download_to_file(dataset_id, "data/downloaded_from_esdh/CH_solar_irradiation_2024.csv")
```

The example hashes the staged file before upload and the retrieved file after
download, and compares. A lifecycle that cannot prove the bytes survived is not
a data platform.

---

## Comparison: the Data Hub vs traditional raw-data sharing

| Evaluation Feature | Traditional Cloud / S3 | ZIP File Sharing | Energy Systems Data Hub |
| :--- | :--- | :--- | :--- |
| **Metadata Search** | Manual file naming / external DB | None (read local files) | **Native DCAT + QUDT querying** (typed predicates, not filename conventions) |
| **Version Control** | Object versioning (basic) | Manual filename tags | **Git-like repositories & branches** |
| **Data Fetching** | Full object download | Extract full archive | **Selective profile stream & download** |
| **Traceability** | Low | Very low | **High (immutable commits & hashes)** |
| **Tool Integration** | Custom I/O scripts required | Manual unzip routines | **Direct linking to CESDM models** |

### Reading the table honestly

The rows above are capability claims, so they deserve the caveats:

- **Metadata search.** S3 can be indexed - with a DynamoDB table, a Glue
  catalog, or a naming convention nobody enforces. The difference is not that
  S3 *cannot*, it is that the Data Hub ships the index, keeps it consistent with the
  bytes (the same gateway call writes both), and expresses it in published
  vocabularies - DCAT 3, Dublin Core, QUDT - so the catalog is interoperable
  rather than a private schema.
- **Version control.** S3 object versioning gives you *previous copies of one
  key*. It does not give you a branch you can build on, review, and merge.
  The Data Hub's soft-supersede model keeps old `dataset_id`s downloadable while
  marking exactly one entry active per `(repository, branch, filename)`.
- **Selective fetching.** This one cuts both ways. The Data Hub streams a whole object
  to disk; it does not yet do column or row-range projection server-side. The
  example demonstrates selective *ingest* (OPSD's 130 MB hourly series is
  byte-capped mid-stream), which is a real win, but "selective profile stream"
  should not be read as server-side partial reads over stored objects.
- **Traceability.** SHA-256 per dataset, an immutable LakeFS commit per upload,
  `prov:wasAttributedTo` for the owner, plus `derived_from` / `run_id` when one
  dataset produces another. This is the row where the gap is genuinely large.
- **Tool integration.** `download_to_dataframe()` yields a pandas frame; the
  same catalog holds CESDM models, so a raw profile and the model that consumes
  it are one query apart.

A ZIP on a shared drive beats both on one axis worth naming: it needs no
infrastructure. For a three-file, one-off exchange it remains the right tool.
The Data Hub earns its keep when the same profiles are reused across runs, people and
years.

---

## Provenance and data honesty

The example fetches from live open portals, and open portals are not uniformly
reliable. Each slot therefore declares an ordered chain of sources and falls
back to a deterministic synthetic profile only when every source fails:

| Slot | Source chain | Typical outcome |
| :--- | :--- | :--- |
| `CH_solar_irradiation_2024.csv` | Zenodo API → **PVGIS** (JRC) → synthetic | PVGIS: real hourly GHI for Bern |
| `DE_wind_onshore_generation_2024.csv` | **OPSD** datapackage → synthetic | OPSD: real onshore wind actuals |
| `CH_household_demand_profiles.csv` | Dataverse API → synthetic | usually synthetic |

Zenodo's free-text search reliably returns *records*, but their CSVs are often
not time series at all (a `README.csv`, a table of unrelated measurements), so
the solar slot falls through to PVGIS - a key-free JRC API that always answers
with a real modelled series.

Three rules keep this honest:

1. **Provenance is recorded everywhere** - in the CSV comment header, in the
   DCAT description, and in the run summary. The catalog never claims a
   synthetic series came from Zenodo.
2. **Filenames are slot names, not assertions.** Where a live source covers a
   different period than the slot implies (OPSD's capped stream starts in 2015,
   PVGIS returns 2020), the true span is recorded as `observed_period` in the
   description rather than the file being relabelled.
3. **Synthetic means synthetic.** The residential profile is seeded on its
   filename so offline runs are byte-identical and the SHA-256 check stays
   meaningful - but it is a stand-in, and it says so.

---

## Verified run

Against a live stack (`make up`), the example completes end-to-end:

```text
  datasets staged    : 3 (2 live-fetched, 1 synthetic)
  time-series rows   : 18,141
  uploaded           : 3 / 3
  search CH+solar    : 1 hit(s)
  search DE+wind     : 1 hit(s)
  search DE+solar    : 0 hit(s) (negative control)
  round-trip SHA-256 : OK - lossless
  verification: ALL CHECKS PASSED
```

The negative control matters as much as the positive ones: a search that
returns a hit for every query is not a search. `DE + solar` must come back
empty, because no such dataset was uploaded.

## Next steps

- [Multi-researcher lineage](09-multi-researcher.md) - handing this data to a colleague who will build on it.
- [Query into DataFrames](../how-to/query-into-dataframes.md) - the SPARQL-to-Pandas cookbook.
- [RDF vocabulary - DCAT discovery metadata](../reference/rdf-vocabulary.md#dcat-discovery-metadata) - the full field table.
- [Storage layout](../concepts/storage-layout.md) - where the bytes actually land.
- [Search with natural language](../how-to/search-with-natural-language.md) - the non-deterministic alternative to SPARQL.

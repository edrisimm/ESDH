# RDF vocabulary reference

Every predicate, named graph and namespace prefix the platform writes. This page is the source of
truth for hand-written SPARQL: if a predicate is not listed here, the gateway does not emit it and
a query using it returns zero rows.

Generated triples come from `build_dataset_sparql()` in `src/gateway/services/rdf_builder.py` and
`shred_to_graphs()` in `src/ingestion/cesdm_yaml_to_ttl.py`.

---

## Namespace prefixes

The gateway prepends this exact block to every query it constructs. Apache Jena Fuseki injects no
default prefixes, so **you must declare every prefix you use** in queries you write yourself.

| Prefix | IRI |
|---|---|
| `rdf` | `http://www.w3.org/1999/02/22-rdf-syntax-ns#` |
| `owl` | `http://www.w3.org/2002/07/owl#` |
| `dcat` | `http://www.w3.org/ns/dcat#` |
| `prov` | `http://www.w3.org/ns/prov#` |
| `dcterms` | `http://purl.org/dc/terms/` |
| `xsd` | `http://www.w3.org/2001/XMLSchema#` |
| `energy` | `http://energy.ethz.ch/schema#` |
| `cesdm` | `http://www.fen-ethz.ch/ontology/2026/cesdm#` |
| `qudt` | `http://qudt.org/schema/qudt/` |
| `skos` | `http://www.w3.org/2004/02/skos/core#` |

Two more appear inside the shredded system and metadata layers: `scm`
(`http://www.fen-ethz.ch/ontology/2026/ScenarioManagement#`) and `fdb`.

---

## Named graphs

| Graph URI | Contents |
|---|---|
| `http://energy.ethz.ch/graph/catalog` | Every dataset's DCAT catalog entry, PROV-O provenance, entity-class counts, validation status, and the scenario **metadata layer** (`scm:` / `fdb:`) split out during shredding |
| `http://energy.ethz.ch/graph/dataset/{dataset_id}` | One isolated graph per dataset, holding the **CESDM system model** - entities, attributes, units, relations - shredded from the file below its `scenario_content` marker |
| `http://energy.ethz.ch/graph/scenario/{scenario_id}` | Per-scenario `ScenarioMetadata` / `SystemMetadata` triples |

The catalog entry and the system graph share the same `dataset_id`, which is how a single query
joins a dataset's *contents* to its *version*:

```sparql
BIND(IRI(CONCAT("http://energy.ethz.ch/graph/dataset/",
                STRAFTER(STR(?dataset), "schema#"))) AS ?systemGraph)
GRAPH ?systemGraph { ?node a cesdm:ElectricalBus . }
```

Every non-catalog graph carries `energy:inRepository` **on its own IRI**, which is what lets the
repository guard scope a query that touches it. See
[Repositories and branches](../concepts/repositories-and-branches.md).

---

## Catalog predicates on `dcat:Dataset`

Written on every dataset node, unconditionally, at ingestion time.

| Predicate | Object | Meaning |
|---|---|---|
| `rdf:type` | `dcat:Dataset` | |
| `dcat:title` | literal | **A composed human-facing summary**, not the filename: `"topology.yaml · ElectricalBus(3), DemandUnit(5) (Switzerland; 2040)"` |
| `energy:fileName` | literal | **The verbatim filename.** This is what the `(repository, branch, filename)` uniqueness check matches on. Filter on this, not on `dcat:title`. |
| `dcterms:identifier` | literal | The bare `dataset_id` (`dataset_ab12cd34ef56`) |
| `dcat:description` | literal | The caller's description, or a generated one (`"Contains 3 ElectricalBus, 5 DemandUnit"`), extended with the geographic region when known |
| `dcat:issued` | `xsd:dateTime` | Ingestion timestamp |
| `dcat:modified` | `xsd:dateTime` | Same value at ingest |
| `dcat:version` | literal | The `version` form field. Descriptive metadata only - **not** part of the uniqueness key |
| `dcat:format` | literal | `yaml` \| `json` \| `csv` \| `hdf5` \| `datapackage` \| `unknown` |
| `dcat:mediaType` | literal | MIME type for the format |
| `dcat:conformsTo` | IRI | `<http://www.fen-ethz.ch/ontology/2026/cesdm#>` - a machine-readable CESDM conformance declaration |
| `dcat:keyword` | literal (repeatable) | Discovery tags derived at ingest from entity classes, scenario region / target year, format, and any `dcat_metadata` supplied |
| `energy:storedIn` | `xsd:anyURI` | `lakefs://{repo}/{branch}/raw/{dataset_id}/{filename}` |
| `energy:lakefsBranch` | literal | Branch the file was committed to |
| `energy:lakefsCommitId` | literal | LakeFS commit SHA - the reproducibility handle |
| `energy:checksum` | literal | SHA-256 hex digest of the raw bytes |
| `energy:fileSize` | `xsd:long` | Bytes at upload time |
| `energy:validationStatus` | literal | `passed` \| `warnings` \| `failed` |
| `energy:validationWarningCount` | `xsd:integer` | |
| `energy:entityCount` | `xsd:integer` | Sum of all entity counts |
| `energy:containsEntityClass` | literal (repeatable) | One triple per CESDM class present |
| `energy:inRepository` | literal | The project this dataset belongs to. Every scoped query filters on this |
| `prov:wasAttributedTo` | IRI | `energy:agent_{owner}` - **owner is an agent IRI, not a literal** |
| `prov:generatedAtTime` | `xsd:dateTime` | Upload time |
| `owl:sameAs` | IRI | Repository-scoped canonical IRI, `<http://energy.ethz.ch/resource/repository/{repo}/dataset/{id}>` |

Written conditionally:

| Predicate | Written when |
|---|---|
| `energy:belongsToScenario` | `scenario_ids` was supplied, branch inference matched, or `relate_data_to_scenarios()` was called. Object: `energy:scenario_{id}`. Repeatable - one dataset can belong to many scenarios |
| `energy:definesScenario` | The dataset **is** a Tier 3 scenario blueprint. Distinguishes the file that defines a scenario from companions merely bound to it; this is how the gateway resolves a parent scenario out of the catalog |
| `energy:supersededBy` | A later `force=True` upload replaced this dataset. Object: the new dataset IRI |
| `energy:supersededAt` | `xsd:dateTime` of the supersession |
| `prov:wasDerivedFrom` | `derived_from=` was supplied. One triple per source dataset |
| `prov:wasGeneratedBy` | `derived_from=` was supplied. Object: `energy:run_{run_id}` or `energy:run_{dataset_id}` |

Also written: `energy:agent_{owner} a prov:Agent`, and `energy:catalog a dcat:Catalog ;
dcat:dataset energy:{dataset_id}`.

### Getting the owner as a plain string

There is no `energy:owner` predicate. Traverse the agent IRI and strip its prefix:

```sparql
?dataset prov:wasAttributedTo ?agent .
BIND(STRAFTER(STR(?agent), "#agent_") AS ?owner)
```

### Predicates that do not exist

These appear in older notes and hand-written queries. None is emitted; a query using one returns
zero rows without any error.

| Not a predicate | Use instead |
|---|---|
| `energy:ingestedAt` | `dcat:issued` (or `prov:generatedAtTime`) |
| `energy:owner` | `prov:wasAttributedTo` + the `BIND` above |
| `energy:version` | `dcat:version` |
| `energy:sha256` | `energy:checksum` |
| `dcterms:title` / `dct:title` | `dcat:title` (summary) or `energy:fileName` (filename) |

---

## Provenance activity nodes

Written only when `derived_from` is supplied. The Activity IRI is `energy:run_{run_id}` when a
`run_id` is given, otherwise `energy:run_{dataset_id}` - so passing the same `run_id` to several
uploads groups every output of one simulation run under a single node.

| Predicate | Subject | Object |
|---|---|---|
| `rdf:type` | activity | `prov:Activity` |
| `prov:wasAssociatedWith` | activity | `energy:agent_{owner}` |
| `prov:startedAtTime` | activity | `xsd:dateTime` |
| `prov:used` | activity | each source dataset IRI |

`prov:wasDerivedFrom` is the direct entity-to-entity shortcut; `prov:wasGeneratedBy` / `prov:used`
is the full activity-centred model. Both are written, so simple and audit-grade queries both work.
`prov:wasDerivedFrom+` traverses a derivation chain to any depth in one query.

Source IDs in `derived_from` are **not** validated against Fuseki. Under the RDF open-world
assumption a dangling reference is legal; it simply returns no results until the referenced dataset
is also uploaded.

---

## Scenario graph predicates

In `http://energy.ethz.ch/graph/scenario/{scenario_id}`:

| Predicate | Meaning |
|---|---|
| `rdf:type` `energy:Scenario` | |
| `energy:baselineScenario` | The root baseline this scenario descends from. **This is the working predicate**, not `scm:baselineScenario` |
| `energy:referenceScenario` | The immediate parent a delta was applied to. **This is the working predicate**, not `scm:referenceScenario`. A baseline lists itself |
| `energy:geographicRegion`, `energy:targetYear`, `energy:weatherYear`, `energy:spatialResolution`, `energy:temporalResolution` | From `SystemMetadata` |
| `energy:inRepository` | Stamped on the graph IRI itself, for query scoping |

The metadata layer split out of a Tier 3 file above its `scenario_content` marker also writes
`scm:graphURI` into the catalog graph, pointing at the dataset's system graph.

The same layer also emits `scm:referenceScenario`, `scm:baselineScenario` and
`scm:universalScenarioCode` when the blueprint records them, plus an `rdf:type` of
`scm:BaselineScenario` or `scm:SubScenario`.

> **`scm:` parent links exist only on recently-ingested data.** The shredder used to look for the
> metadata keys `reference_scenario` / `baseline_scenario` only, while `ScenarioManager` blueprints
> record `reference_scenario_id` / `baseline_scenario_id` - so for a long period those two triples
> were never written. That is fixed, and new uploads carry them, but datasets ingested before the
> fix have `scm:graphURI` and nothing else. **A query over `scm:referenceScenario` therefore
> under-returns on historical data without erroring.**
>
> For parent lookups use `energy:referenceScenario` in the scenario graph, joined via
> `energy:definesScenario` in the catalog - populated for every scenario, old and new. See
> [Query sub-scenarios](../how-to/query-sub-scenarios.md#discovering-a-sub-scenario-and-its-parent).
> Treat `scm:` as the interoperability layer for the FEN scenario-management ontology, not as an
> internal query index.

---

## System graph predicates

In `http://energy.ethz.ch/graph/dataset/{dataset_id}`. Depth depends on format:

| Format | What is written |
|---|---|
| YAML, JSON | **Full shredding** - every entity, attribute (with unit), and relation as typed triples in the `cesdm:` namespace |
| CSV, HDF5, DataPackage ZIP | **Stub shredding** - `rdf:type` and `fdb:belongsTo` membership only |

```turtle
cesdm:LOAD_node1  rdf:type       cesdm:DemandUnit .
cesdm:LOAD_node1  fdb:belongsTo  <http://energy.ethz.ch/graph/dataset/dataset_abc123> .
```

Stub shredding is a scale decision, not a limitation of the format: an HDF5 grid with 8760
timesteps across thousands of nodes would produce tens of millions of literals with no useful query
semantics. Entity class names and counts stay discoverable through `energy:containsEntityClass` in
the catalog graph regardless of format.

> **Operational attributes live on representation views, not on assets.** In CESDM V4,
> `nominal_power_capacity` is on `ThermalGenerationUnit.DispatchView`, not on
> `ThermalGenerationUnit`; flow limits are on `Interconnector.PowerFlowView`. Join back to the
> asset through `cesdm:representsAsset`.

---

## DCAT discovery metadata

The `dcat_metadata` upload parameter writes typed, standards-aligned triples instead of encoding
facts in a description string. Every field is optional and additive: an upload without
`dcat_metadata` produces byte-identical triples to one from before the feature existed.

### Curated aliases

| Alias | Predicate | Vocabulary | Notes |
|---|---|---|---|
| `carrier` | `energy:energyCarrier` | platform-local | No cross-domain standard exists; mirrors CESDM's `EnergyCarrier` |
| `unit` | `qudt:hasUnit` | **QUDT** | The RDF standard for units of measure |
| `temporal_resolution` | `dcat:temporalResolution` | **DCAT 3** | Typed `xsd:duration`, e.g. `"PT1H"` |
| `spatial_coverage` | `dcterms:spatial` | **DCAT / DC** | |
| `publisher` | `dcterms:publisher` | **DCAT / DC** | |
| `theme` | `dcat:theme` | **DCAT** | |
| `accrual_periodicity` | `dcterms:accrualPeriodicity` | **DCAT / DC** | Update frequency |
| `measurement_type` | `energy:measurementType` | platform-local | The measured quantity, e.g. `ghi_w_per_m2` |
| `license` | `dcterms:license` | **DCAT / DC** | Emitted as a dereferenceable IRI when given a URL |
| `source` | `dcterms:source` | **DC** | The upstream record or API the bytes came from |
| `keywords` | `dcat:keyword` | **DCAT** | Explicit caller tags |

Temporal extent is written as a proper `dcterms:PeriodOfTime` node:
`dcterms:temporal` → `dcat:startDate` / `dcat:endDate`, both typed `xsd:dateTime`.

**Domain fields double as keywords.** Setting `carrier="solar"` also emits `dcat:keyword "solar"`,
so free-text discovery keeps working for people who never learn that `energy:energyCarrier` exists.

### Key forms

The aliases are conveniences, not the whole vocabulary. Three key forms are accepted:

| Form | Example | Use when |
|---|---|---|
| Shorthand alias | `"carrier": "solar"` | It is one of the curated fields above |
| CURIE | `"dcterms:conformsTo": "https://…"` | The predicate lives in a declared prefix (`dcat`, `dcterms`, `prov`, `qudt`, `skos`, `energy`, `cesdm`, `owl`, `rdf`, `xsd`) |
| Full IRI | `"<http://example.org/o#archetype>": "SFH-1980"` | Any other vocabulary - no registration needed |

### Value forms

```python
dcat_metadata={
    "energy:biddingZone": "DE-LU",                                   # plain literal
    "energy:voltageLevel": {"value": 380, "datatype": "xsd:double"}, # typed literal
    "dcterms:source": {"iri": "https://zenodo.org/record/1"},        # forced IRI
    "theme": ["energy", "climate"],                                  # multi-valued
}
```

### Unknown keys are rejected, never dropped

A key that is neither a shorthand alias, nor a CURIE in a declared prefix, nor a well-formed IRI
returns **`422`**, naming the problem and listing the alternatives. The LakeFS write is rolled back
first, so a rejected upload leaves no orphaned object - the same atomicity contract as a failed
catalog write.

> **Why keys are validated so strictly.** A CURIE or IRI key lands in the *predicate* position of a
> SPARQL `INSERT`. That is the one place caller-controlled text could alter query structure, so
> prefixes are checked against the declared set and local names against a conservative pattern -
> rejected outright rather than escaped, because no legitimate predicate needs a space or a quote.
> Values remain escaped literals: a value containing `" . energy:x energy:pwn "` is emitted as one
> literal and the update still parses cleanly.

---

## Next steps

- [Query into DataFrames](../how-to/query-into-dataframes.md) - worked SPARQL recipes using these predicates.
- [Track lineage](../how-to/track-lineage.md) - the provenance query patterns.
- [Gateway HTTP API](api.md) - the endpoints that write these triples.
- [Configuration](configuration.md) - Fuseki endpoints, credentials and graph store URLs.

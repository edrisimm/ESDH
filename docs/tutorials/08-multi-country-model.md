# A multi-country model, built and catalogued

**Time**: ~15 minutes, assuming the Docker stack is already running (see [Getting Started](02-first-cesdm-model.md)).
**Audience**: energy system modellers who want to see a full, multi-country CESDM model - not the toy example - land in the Data Hub with version control, provenance, and a searchable catalogue.

---

## What This Tutorial Covers

This walkthrough runs in two stages, backed by two real scripts in this repository:

1. **Build** - `cesdm/sweet-cosi-cesdm/examples/tutorial_ch_neighbours.py` builds a 5-country electricity model (Switzerland, Germany, France, Italy, Austria) directly against the CESDM schema and the shared technology library. This is pure CESDM - no Data Hub involved, and nothing here is a scenario delta.
2. **Ingest** - `examples_cesdh/project_tutorial_ch_neighbours.py` imports that model *unchanged*, serializes it into several export formats, and pushes each one through the Data Hub gateway onto an isolated per-run LakeFS branch, catalogued in Fuseki along the way.

![Illustration 1: Data Flow for CH & Neighbours Scenario](../assets/illustrations/illustration_1_ch_neighbours_data_flow.svg)

<p align="center"><em>Illustration 1: Data Flow for CH & Neighbours Scenario</em></p>

**Node reference** (every box maps to a real call in the two scripts):

| Node | Real call |
|---|---|
| Schema + Library | `build_model_from_yaml(schema_dir)` + `m.import_library(library_path)` |
| Regions & Buses | Steps 1–3: `CarrierDomain`, 5 `GeographicalRegion`, 5 `ElectricalBus` + `BusLocationView` |
| Generation & Hydro | Steps 4–6: `DemandUnit` × 5, 11 generation units via `hasTechnology`, full hydro portfolio (RoR / reservoir / open+closed PHS) |
| Interconnectors | Step 7: 8 cross-border `Interconnector` entities with `TwoPort.TopologyView` + `PowerFlowView` |
| Validated Model | `m.validate()` on the finished `CesdmModel` |
| **IN →** 7 export formats | `export_yaml_hierarchical`, `export_yaml`, `export_json`, `export_long_csv`, `export_hdf5`, `export_json_schema`, `export_frictionless` (+ `export_parquet` if `pyarrow` is installed) - this is the payload that actually crosses into the Data Hub |
| Branch | `prepare_repository()`: `client.create_repository()` + `client.create_branch(run-<timestamp>)` |
| Validate | The CESDM schema gate every upload passes through - YAML/JSON land in Tier 2 (full shred), tabular/binary exports are pinned Tier 1 |
| Store | `client.upload_model(...)` writes each artifact's bytes to **MinIO** and makes a versioned commit in **LakeFS** |
| Catalog | **Fuseki** records DCAT + PROV-O triples per artifact; `client.create_tag(ch-neighbours-<timestamp>)` closes the run with one immutable, citable reference |
| **OUT →** dataset_id · lakefs_uri · tag | What the gateway hands back for every upload - this is the other half of the exchange, not just a one-way push |
| Search | `client.search('Switzerland hydro reservoir')` (NL → SPARQL) → dataset metadata |
| List | `client.list_datasets(branch=run_branch)` → deterministic listing, no LLM involved |
| Reuse | `client.download_to_file()` (SHA-256 verified) hands the compiled model back to a researcher, who feeds it into PyPSA, Calliope, OSeMOSYS, or any custom solver - this is what closes the loop |

The CESDM toolbox (pale grey, top) models a real 5-country system with no Data Hub awareness at all. **The exchange happens at the gateway** (dark blue, centre): the highlighted **IN** arrow is what CESDM pushes across - seven serialized export formats - and the highlighted **OUT** arrow is what the gateway hands back - a `dataset_id`, a `lakefs_uri`, and a citable tag. Verification & Reuse (green, bottom) is that other half of the exchange in action: a search, a deterministic listing, and a byte-verified download that puts the compiled model back into a researcher's hands for whatever solver they use next - not a one-way upload into a black box.

---

## Phase 1 - What the CESDM Tutorial Builds

`build_model(schema_dir, library_path)` loads the CESDM schema and the shared technology library, then constructs the system step by step:

- **Step 0** - `build_model_from_yaml(schema_dir)` loads the entity classes; `m.import_library(library_path)` pre-loads library `GeneratorType` and `StorageType` entities (standard efficiency, cost, and dispatch type drawn from ENTSO-E/TYNDP technology classes) so every generator can reference one via `hasTechnology` instead of repeating numbers.
- **Step 1** - the `domain.electricity` `CarrierDomain`, plus 2030 fuel cost assumptions (gas, nuclear, hard coal) and a CO2 price on the `EnergySystemModel`.
- **Step 2** - five `GeographicalRegion` entities: Switzerland, Germany, France, Italy, Austria.
- **Step 3** - five `ElectricalBus` entities (one per country), each with a `BusLocationView` carrying latitude/longitude.
- **Step 4** - five `DemandUnit` entities, each paired with a `SinglePort.TopologyView` (which bus) and a `Demand.DispatchView` (`annual_energy_demand`).
- **Step 5** - eleven generation units (gas CCGT, nuclear, wind, solar across the five countries), each linked via `hasTechnology` to a library `GeneratorType` so efficiency and variable cost come for free.
- **Step 6** - a full hydro portfolio: run-of-river (`HydroGenerationUnit` with `hasRunOfRiverInflowProfile`), reservoir/pondage (`ReservoirStorageUnit` + a `HydroGenerationUnit` that `drawsFromReservoir`), and both open-loop and closed-loop pumped hydro storage.
- **Step 7** - eight cross-border `Interconnector` entities (NTC) connecting Switzerland to each direct neighbour and neighbour-to-neighbour, via `TwoPort.TopologyView` (`fromNode`/`toNode`) and an `Interconnector.PowerFlowView` carrying `maximum_power_flow_1_to_2` / `_2_to_1`.

Run it standalone to see the step-by-step log and the exported YAML/Frictionless package:

```bash
cd cesdm/sweet-cosi-cesdm
python examples/tutorial_ch_neighbours.py
```

---

## Phase 2 - What the Data Hub Adds

`project_tutorial_ch_neighbours.py` does not re-implement the model - it imports `tutorial_ch_neighbours.build_model()` directly and calls it, then:

1. **Serializes the same `CesdmModel` seven ways** (`export_yaml_hierarchical`, `export_yaml`, `export_json`, `export_long_csv`, `export_hdf5`, `export_json_schema`, `export_frictionless`, and `export_parquet` when `pyarrow` is available), each held in memory as an `Artifact`.
2. **Opens an isolated per-run branch** - `prepare_repository()` calls `client.create_repository()` and `client.create_branch(run-<timestamp>)`, so a re-run never collides with a previous one.
3. **Uploads every artifact** through `client.upload_model(...)`. The YAML/JSON payloads are genuine CESDM system models, so structural fingerprinting routes them to Tier 2 (full semantic shred into the knowledge graph); the derived tabular/binary exports are pinned to Tier 1 (`force_tier="generic"`) since they are outputs, not system models.
4. **Tags the finished run** - `client.create_tag(ch-neighbours-<timestamp>)` gives you one immutable, citable reference: `lakefs://{repository}/{tag}`.
5. **Verifies it landed** - a natural-language catalogue search (`client.search("Switzerland hydro reservoir")`), a deterministic `client.list_datasets(branch=run_branch)` listing, and a byte-for-byte SHA-256 round-trip download.

Run it against a live stack:

```bash
docker compose up --build
python examples_cesdh/project_tutorial_ch_neighbours.py
```

---

## Next Steps

- [5-Minute Proof](07-scenario-deltas.md) - the same "CESDM builds it, the Data Hub adds value" pattern, applied to a `ScenarioManager` sub-scenario delta instead of a from-scratch model.
- [How to Track Lineage](../how-to/track-lineage.md) - recording `derived_from=`/`run_id=` provenance for anything built on top of this run.
- [How to Version and Branch](../how-to/version-and-branch.md) - promoting a `run-<timestamp>` branch to `main`, or comparing two runs.
- [Reference: API & SDK](../reference/api.md) - full `UploadResponse` schema and every SDK method signature used above.

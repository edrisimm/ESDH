# Migration notes

!!! warning "Historical - for readers who knew an earlier version"
    These notes describe what **changed**, not how the platform works. If you are new, everything
    here is already the way things are; read
    [Repositories and branches](../concepts/repositories-and-branches.md) instead.

---

## Single-repository → multi-repository

The platform originally used one shared LakeFS repository for all data, with an
`energy-repository` default baked into configuration. It is now multi-repository native: one
isolated LakeFS repository and MinIO bucket per project.

**There is no compatibility mode.** No legacy fallback path, no un-prefixed dataset IRI, no
implicit default repository.

### What was removed

| Removed | Replacement |
|---|---|
| `LAKEFS_REPO` / `LAKEFS_DEFAULT_REPOSITORY` settings | Nothing. `src/gateway/config.py`'s `Settings` has no repository field at all |
| `ensure_repository()` at gateway startup (`main.py` lifespan) | On-demand autoprovisioning on the first upload naming a project |
| `legacy_dataset_uri()` in `src/knowledge_graph/indexer.py` | `build_repo_aware_uri()` - `http://energy.ethz.ch/resource/repository/{repo}/dataset/{id}`, attached with `owl:sameAs` |
| `settings.lakefs_repo` fallback in `lakefs_client.py` | `repo` is now the explicit first argument of every function (`ensure_repository`, `ensure_branch`, `commit`, `merge_branch`, `delete_branch`, `delete_object`, `commit_deletion`, `rollback_upload`) |
| Optional / defaulted `repository` in the SDK | Required on every function and on the client constructor. Omitting it raises `TypeError`; a blank string raises `ValueError` |
| Un-scoped SPARQL passthrough | `inject_repo_filter()` rewrites every query; one with no `GRAPH` clause is rejected with `400` |

### What callers must change

- Add `repository=` to every `cesdh` call, or construct a `CESDHClient(repository=…)`.
- Add `X-CESDH-Repository` to every direct HTTP call that touches a dataset, the catalog or search.
- Bind catalog SPARQL subjects to `?dataset` - that is the variable the repository guard injects.
- Expect `422`, not a silent default, when the header is missing or malformed.

### Where the old name still appears

`scripts/live_capability_demo.py` defaults `LAKEFS_REPO` to `energy-repository`. That is the demo
script's own project name and nothing more - it is not a platform default. Override it with
`--repository` or `DEMO_REPOSITORY`.

---

## CESDM V3 → V4

The vendored toolbox at `cesdm/sweet-cosi-cesdm` is **CESDM V4**, which restructured the entity
vocabulary. V3 names do not resolve.

| V3 (removed) | V4 |
|---|---|
| `ElectricityNode` / `EnergyNode` | `ElectricalBus` / `GasBus` / `HeatBus` / `HydrogenBus` / `WaterBus` - carrier-typed buses |
| `EnergyDomain` | `CarrierDomain`; buses join via `belongsToCarrierDomain` |
| `EnergyConversionTechnology*` | `ConversionUnit` with explicit `ConversionPort` entities, one per physical port |
| Plain string profile attributes | First-class `Profile` entities (`hasDemandProfile`, `hasAvailabilityProfile`) |
| `instanceOf` | `hasTechnology` |
| Topology on the asset itself | Topology on representation views: `atNode` on `SinglePort.TopologyView`, `fromNode` / `toNode` on `TwoPort.TopologyView` |

The engine also split in two: `ear_toolbox.py` holds the generic, domain-agnostic
Entity-Attribute-Relation engine (`Model`, `Entity`, `EntityClass`, `AttributeDef`, `RelationDef`),
and `cesdm_toolbox.py` adds the energy-domain layer (`CesdmModel`, `add_bus`,
`add_thermal_generator`, importers and exporters). `build_model_from_yaml(schema_path)` returns a
`CesdmModel`.

Packaging moved to `pyproject.toml`: `pip install -e .`, with extras `[pypsa]`, `[excel]`,
`[parquet]`, `[docs]`, `[dev]`, `[all]`.

**The practical consequence for queries:** operational and physical parameters live on
representation views, not on assets. `nominal_power_capacity` is on
`ThermalGenerationUnit.DispatchView`; flow limits are on `Interconnector.PowerFlowView`. Join back
through `cesdm:representsAsset`.

---

## Documentation restructure

The documentation was reorganised around user goals. Old paths do not resolve.

Broadly: `user_guide/` and `explanation/` were dissolved into `getting-started/`, `concepts/`,
`tutorials/` and `how-to/`; `how_to/` became `how-to/` with task-shaped filenames; the combined API
and SDK reference split into `reference/api.md` and `reference/sdk.md`; and development history moved
here, out of the main learning path.

---

## See also

- [Design history](design-history.md) - why individual behaviours are the way they are.
- [Repositories and branches](../concepts/repositories-and-branches.md) - the current model.

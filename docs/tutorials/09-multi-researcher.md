# Multi-researcher lineage and governance

Two researchers, one dataset, six months apart. Researcher A curates open
profiles. Researcher B builds a scenario on them, runs a solver, and publishes a
figure. Then a reviewer asks the only question that matters:

> Which exact bytes produced this number?

This tutorial is the governance layer that makes that answerable. It is written to be useful rather
than aspirational - where the platform cannot yet do something, it says so.

**Time:** ~30 minutes.
**Prerequisites:** [Raw data lifecycle](03-raw-data-lifecycle.md) and
[Tracking data lineage](05-lineage.md), or equivalent familiarity with uploads and `derived_from`.
**Result:** a three-person handoff - curate, model, re-analyse - where every published number traces
back to the exact bytes that produced it, with no one re-running anyone else's script.

**Run it instead of reading it:**

```bash
python examples_cesdh/multi_researcher_cesdm_workflow.py
```

![Illustration 4: Multi-researcher lineage](../assets/illustrations/illustration_4_multi_researcher_lineage.svg)

---

## 1. Branch or new repository? A decision matrix

The default is **branch**. New repositories are a governance event, not a
convenience - they fragment the catalog, duplicate storage, and break the
`derived_from` chain that makes provenance queryable.

| Situation | Action | Why |
| :--- | :--- | :--- |
| Sensitivity sweep on an existing study | **Branch** | Same schema, same inputs, one variable moves |
| Tweaking scenario capacities (+5 GW PV) | **Branch** | This is the canonical case |
| Adding a target year to an existing pathway | **Branch** | Sub-scenario delta off the same baseline |
| A second researcher extends the first's work | **Branch** | Keeps one lineage graph; `derived_from` still resolves |
| Re-running with a newer solver version | **Branch** | Record the version in the manifest, not the repo name |
| Breaking CESDM schema compatibility | **New repository** | Entity classes no longer validate against the shared schema |
| A genuinely independent multi-national framework | **New repository** | Different governance owner, different access boundary |
| Different data licence or access-rights regime | **New repository** | Repositories are the tenant-isolation boundary |

**The honest caveat.** Branching is cheap in LakeFS but *not free in the
catalog*: every branch's datasets appear in repository-scoped queries. A project
that spawns fifty experiment branches will have a noisy catalog, because there
is no first-class "archive this branch" operation yet. Delete branches you are
finished with, or accept the noise.

**Branch names are constrained.** LakeFS ref ids allow letters, digits,
underscores and dashes only, and cannot start with a dash. The conventional
`experiment/ch-res-expansion-2030` is **rejected** - use
`experiment-ch-res-expansion-2030`. The SDK now catches this client-side before
any HTTP call.

---

## 2. Upload policy: what goes in, what stays out

The test is not "is this file important?" It is: **can this be regenerated from
what is already committed?** If yes, commit the recipe, not the output.

### Commit to the Data Hub

| Artifact | Why |
| :--- | :--- |
| CESDM sub-scenario **delta** blueprints | The scientific contribution. 2 KB vs 68 KB for the full model in the worked example - a 97 % reduction |
| `lineage_manifest.json` | The back-trace record; see §3 |
| DCAT metadata (at upload time) | The catalog is not retro-editable - `/search/sparql` refuses writes |
| Run scripts / solver configs | The recipe. Small, and worthless if lost |
| Result summaries (aggregate metrics) | Small, and what people actually cite |

### Do not commit

| Artifact | Instead |
| :--- | :--- |
| Copies of inputs you fetched from the Data Hub | Reference the `dataset_id` - a second copy can silently diverge from the one your manifest pins |
| The full modified model | Commit the delta; the baseline plus delta reconstructs it exactly |
| Solver intermediate files, LP dumps, caches | Record the solver version and re-run |
| Uncompressed binary caches, `.pkl`, scratch HDF5 | Regenerable; they bloat every future clone |
| Full unedited duplicates of a baseline | Branch from it instead |

**The duplication trap is the important one.** Re-uploading Researcher A's
profiles into Researcher B's branch feels harmless. It is the single most
common way lineage rots: two dataset_ids now hold the same bytes, the manifest
pins one, someone later fixes a bug in the other, and the two silently diverge
with nothing flagging it.

---

## 3. The lineage manifest

Every input is pinned **twice** - by `dataset_id` and by `sha256`. The id says
where it lives; the hash says the bytes have not changed since. An id alone is
not provenance: a `force=True` re-upload supersedes the old entry, and a stale
reference would resolve to different content without complaint.

```json
{
  "experiment_id": "EXP-2030-CH-SOLAR-001",
  "created_utc": "2026-08-23T15:20:49+00:00",
  "researcher": "researcher-b",
  "repository": "multi-researcher-demo",
  "branch": "experiment-ch-res-expansion-2030",
  "base_dataset_commit": "075dc8b6554621b1…",
  "base_dataset_tag": "v1-0-0-raw-data",
  "curated_by": "researcher-a",

  "input_datasets": [
    {
      "filename": "CH_solar_irradiation_2024.csv",
      "dataset_id": "dataset_a8290659e91d",
      "sha256": "f48054a10b6b6f2a…",
      "rows": 8784,
      "carrier": "solar",
      "units": "W/m2",
      "provenance": "pvgis:JRC/seriescalc lat=46.95 lon=7.45 (PVGIS-SARAH2, 2020)",
      "esdh_uri": "esdh://multi-researcher-demo/dataset_a8290659e91d"
    }
  ],

  "cesdm_blueprint": {
    "filename": "sub_CH_RES_expansion_2030.yaml",
    "sha256": "e5f6…",
    "delta_counts": { "added_components": 3, "modified_components": 1, "deleted_components": 0 }
  },

  "scenario_edits": {
    "added":    [{ "entity": "pv.ch.expansion_2030", "class": "SolarGenerationUnit",
                   "nominal_power_capacity_mw": 5000.0 }],
    "modified": [{ "entity": "pf.ntc.ch.de", "attribute": "maximum_power_flow_1_to_2",
                   "from": 6000.0, "to": 8000.0 }],
    "profiles_bound": [{ "profile_id": "profile.esdh.dataset_a8290659e91d",
                         "dataset_id": "dataset_a8290659e91d", "sha256": "f48054a1…" }]
  },

  "solver": { "version": "pypsa-v0.26.0", "executed": false,
              "note": "mock run - metrics are illustrative, not solver output" },

  "output_summary": {
    "total_cost_eur": 1.23e9,
    "co2_emissions_mton": 12.4,
    "curtailment_rate": 0.024
  }
}
```

### What the manifest does *not* give you

Being blunt, because half-trusted provenance is worse than none:

- **It does not pin the CESDM schema version.** The blueprint validates against
  whatever schema the gateway has loaded. Change the schema and an old blueprint
  may inflate differently. Record `cesdm_schema_version` yourself until the
  platform stamps it.
- **`solver.executed: false` is load-bearing.** The worked example mocks the
  solve. A manifest claiming metrics from a run that never happened is exactly
  the failure this whole document exists to prevent - so the flag is explicit
  rather than implied.
- **It does not capture the Python environment.** No lockfile, no container
  digest. Two runs of the same blueprint under different library versions can
  differ, and nothing here would show it.
- **Hashes verify integrity, not correctness.** A hash match proves the bytes
  are the ones you used. It says nothing about whether they were the *right*
  ones.

---

## 4. The handoff in practice

```text
PHASE A - Researcher A (Data Curator)
  A3. uploading to 'main' with DCAT metadata
      OK CH_solar_irradiation_2024.csv          -> dataset_a8290659e91d
      OK DE_wind_onshore_generation_2024.csv    -> dataset_20093c9e3add
      OK CH_household_demand_profiles.csv       -> dataset_98dc4492bf60
  A4. tagging the immutable baseline 'v1-0-0-raw-data'

PHASE B - Researcher B (Modeler & Analyst)
  B2. fetching Researcher A's profiles from ESDH (by dataset_id)
      OK CH_solar_irradiation_2024.csv          sha256 matches
  B3. building the CESDM model and applying scenario edits
      added pv.ch.expansion_2030 (+5,000 MW)
      updated pf.ntc.ch.de: 6000.0 -> 8000.0 MW  (via add_attribute)
      delta blueprint: 2.0 KB vs 68.0 KB for the full model
  B6. committing - blueprint + manifest only

VERIFICATION - back-tracing the published result
     OK CH_solar_irradiation_2024.csv          hash matches manifest
  back-trace : OK - every input hash re-verified
```

## 4b. Researcher C: building on someone else's experiment

C never spoke to A or B. Everything needed is discoverable: B's manifest names
the inputs and the blueprint hash, and B's blueprint names its own parent. C
branches off B, re-verifies the inputs, adds a storage sensitivity, and
publishes a **chained** sub-scenario - a delta whose reference is itself a delta.

```text
PHASE C - Researcher C (Third-Party Re-Analyst)
  C1. experiment EXP-2030-CH-SOLAR-001 by researcher-b, built on v1-0-0-raw-data
  C3. re-verifying B's inputs before trusting them
      OK CH_solar_irradiation_2024.csv    hash matches B
  C4. reference_scenario_id = sub_CH_RES_expansion_2030 (a sub-scenario - chain depth 2)
  C7. entities in C's system graph: 207
      full system reconstructed through the chain
```

### Parents resolve through the catalog

C references B's scenario by id. The gateway finds it by querying the catalog
for the dataset stamped `energy:definesScenario "<id>"` - a marker written at
ingest for Tier 3 uploads, which distinguishes the dataset that *is* the
scenario from companions merely bound to it - then reads that blueprint back out
of LakeFS and folds it in.

Two properties matter:

- **No shared filesystem.** C needs nothing but the repository name and the
  scenario id. Publishing a scenario to the Data Hub is sufficient to make it a usable
  parent. Verified with `SCENARIO_BASE_DIR` completely empty: a three-level
  chain still reconstructs 207 entities.
- **Repository-scoped.** The lookup requires `energy:inRepository`, so one
  project cannot resolve a parent out of another's catalog even knowing its
  scenario id.

The `SCENARIO_BASE_DIR` mount still works as a fallback, consulted after the
catalog, so baselines staged on disk keep resolving. New work should not need it.

!!! note "Publish your chain root"
    The corollary: a scenario others will build on must be **uploaded**, not just
    referenced. If B declares a baseline locally and only publishes the delta,
    C's chain breaks at the root with
    `Scenario 'X' is not published in repository 'Y'`. The example publishes its
    baseline blueprint for exactly this reason.

### Chain depth: how deep is too deep?

Nothing enforces a policy below the 16-hop safety cap, but two things degrade
with depth:

- **Reconstruction cost.** Every read of a depth-*n* scenario folds *n* deltas.
  Ingestion-time materialisation means this is paid once per upload, not per
  query - but a deep chain still makes ingestion slower and failure harder to
  localise.
- **Comprehensibility.** At depth 2 a reviewer can hold the story. At depth 6,
  "what changed relative to what?" needs tooling nobody has written.

Practical guidance: **flatten at depth 3**. Reconstruct the full model, declare
a new baseline, and start a fresh chain. You lose the incremental narrative and
gain a model a human can reason about.

## 5. Rules of thumb

1. **Tag before you hand off.** A branch name is mutable; a tag is not. If
   someone else will build on your data, give them a tag to cite.
2. **Fetch by `dataset_id`, never by path.** Paths encode a branch and a
   moment. Ids survive both.
3. **Verify the hash after fetching.** Two lines of code; it turns "I used A's
   data" from a claim into a fact.
4. **Commit the delta, not the model.** 97 % smaller here, and it makes the
   scientific change reviewable in a diff.
5. **Write the manifest even when it feels redundant.** The run you do not
   document is the one someone asks about.

## Next steps

- [Track lineage](../how-to/track-lineage.md) - the provenance query patterns referenced above.
- [Query sub-scenarios](../how-to/query-sub-scenarios.md) - the inflation mechanics behind chained deltas.
- [Manage datasets](../how-to/manage-datasets.md) - scenario binding, supersession, project teardown.
- [Repositories and branches](../concepts/repositories-and-branches.md) - the decision matrix in §1, in full.
- [ScenarioManager reference](../reference/scenario-manager.md) - the toolbox API used for the deltas.

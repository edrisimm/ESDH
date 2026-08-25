"""
Energy Systems Data Hub: Hands-On Tutorial  (CESDM V4)
=======================================================
Run this script section by section in an interactive Python session
(python -i user-guide-example-run.py) or paste blocks into a notebook.

Prerequisites
-------------
- Docker stack running: docker compose up --build
- SDK installed: pip install -e src/sdk  (or src/ is on PYTHONPATH)
- Ollama model pulled: docker exec dlm-ollama ollama pull llama3.1:8b

CESDM V4 model
--------------
Every file this tutorial uploads is a CESDM **V4** export. The V4 schema
replaced the generic node/domain vocabulary of earlier revisions:

- ``ElectricalBus`` / ``GasBus`` / ``HeatBus`` / ``HydrogenBus`` replace the
  generic node classes with carrier-specific typed buses.
- ``CarrierDomain`` replaces the old domain class; buses join a domain through
  ``belongsToCarrierDomain`` and sit in a region through ``locatedIn``.
- ``ConversionUnit`` exposes explicit ``ConversionPort`` entities (Tier 2 MIMO),
  one per physical port, each carrying its own ``hasCarrier`` and ``atNode``.
- Profiles are first-class ``Profile`` entities linked by ``hasDemandProfile`` /
  ``hasAvailabilityProfile`` — no longer plain string attributes.
- Topology moved onto representation views: ``atNode`` on
  ``SinglePort.TopologyView`` and ``fromNode`` / ``toNode`` on
  ``TwoPort.TopologyView``. ``hasTechnology`` replaces the old type relation.

On-disk layout
--------------
Two trees under ``cesdm/sweet-cosi-cesdm/`` feed this tutorial:

    output/simple/cesdm/yaml/         simple_hierarchical.yaml, simple_flat.yaml
    output/simple/cesdm/frictionless/ datapackage.json + resources/{BaseEntities,Assets,Representations}
    output/TYNDP2024/<SCENARIO>/cesdm/{yaml,frictionless,profiles}/
    examples/output/cesdm_scenarios/  Tier 3 scenario blueprints (baseline + sub-scenarios)

The ``output/`` tree holds bare CESDM system models — entity classes at the top
level, no scenario envelope. The ``examples/output/cesdm_scenarios/`` tree holds
the scenario ecosystem produced by ``examples/TYNDP_scenarios_declaration.py``:
proper Tier 3 blueprints wrapping ``scenario_metadata`` + ``scenario_content``,
with a real reference chain:

    baseline_SC_NT_SY_2030_WY_2009            (complete system)
      ├── sub_SC_NT_SY_2040_WY_2009           (delta)
      ├── sub_SC_GA_SY_2030_WY_2009           (delta)
      └── sub_SC_DE_SY_2030_WY_2009           (delta)
            └── sub_SC_DE_SY_2040_WY_2009
                  └── sub_SC_DE_SY_2050_WY_2009

Sections 2 and 3 use those blueprints. The older ``data/scenarios_system/`` and
``data/layered_scenarios/`` trees referenced by previous revisions of this
tutorial are not part of the current build.

Multi-Repository Architecture
------------------------------
The platform is multi-repository native: every project gets its own isolated
LakeFS repository backed by its own dedicated MinIO bucket, and `repository`
is a REQUIRED argument on every cesdh call that reaches the gateway. There is
no server-side default and no legacy unscoped mode.

    import cesdh
    cesdh.upload_raw("model.yaml", owner="alice", repository="project-alpha")

For a client bound to one project for its whole lifetime, use CESDHClient:

    from cesdh import CESDHClient
    client = CESDHClient(repository="project-alpha")
    result = client.upload_model("model.yaml", owner="alice")

Section 9 of this tutorial demonstrates multi-repository patterns end-to-end,
including the tenant-isolation guarantee: a dataset uploaded to project-alpha
is completely invisible to project-beta's scoped queries, even if the caller
somehow learns its dataset_id.
"""

import shutil
from pathlib import Path

import cesdh
import h5py
import pandas as pd

# Wider console output so the DataFrames below are not truncated to "..."
pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 40)

# ─────────────────────────────────────────────────────────────────────────────
# REPOSITORY - required on every call that reaches the gateway
# ─────────────────────────────────────────────────────────────────────────────
#
# The platform is multi-repository native: there is no server-side default and
# no legacy unscoped mode. Sections 1-8 all target this one project; Section 9
# introduces a second project (project-beta) to demonstrate tenant isolation.

REPOSITORY = "tutorial-project"

# ── Source files ─────────────────────────────────────────────────────────────

CESDM_ROOT = "cesdm/sweet-cosi-cesdm"

# V4 simple demo model, two serializations of the same system
SIMPLE_MODEL = f"{CESDM_ROOT}/output/simple/cesdm/yaml/simple_hierarchical.yaml"
SIMPLE_FLAT = f"{CESDM_ROOT}/output/simple/cesdm/yaml/simple_flat.yaml"

# Tier 3 scenario blueprints (scenario_metadata + scenario_content envelopes)
SCENARIO_DIR = f"{CESDM_ROOT}/examples/output/cesdm_scenarios"
BASELINE_BLUEPRINT = (
    f"{SCENARIO_DIR}/base_NT_2030_WY_2009.yaml/baseline_SC_NT_SY_2030_WY_2009.yaml"
)
SUB_BLUEPRINT = f"{SCENARIO_DIR}/sub_SC_DE_SY_2030_WY_2009.yaml"

# Bare CESDM system models and companion data for one TYNDP horizon
TYNDP_ROOT = f"{CESDM_ROOT}/output/TYNDP2024/SC_DE_SY_2030_WY_2009"
TYNDP_CESDM = f"{TYNDP_ROOT}/cesdm/yaml/tyndp_de_2030_2009_flat.yaml"
TYNDP_PROFILES = f"{TYNDP_ROOT}/cesdm/profiles/profiles.h5"
TYNDP_BUS_CSV = f"{TYNDP_ROOT}/cesdm/frictionless/resources/BaseEntities/ElectricalBus.csv"
TYNDP_LINK_CSV = f"{TYNDP_ROOT}/cesdm/frictionless/resources/Assets/Interconnector.csv"

# Host-side source of the gateway's SCENARIO_BASE_DIR bind mount
# (docker-compose.yml maps ./cesdm/sweet-cosi-cesdm/data -> /app/scenarios:ro).
SCENARIO_BASE_DIR = Path(f"{CESDM_ROOT}/data")

# ── Scenario identifiers (read from the blueprints; no spaces — used in IRIs) ─

TUTORIAL_BRANCH = "test_tyndp_DE_SY_2030_WY_2009"

BASELINE_SCENARIO = "baseline_SC_NT_SY_2030_WY_2009"
SUB_SCENARIO_DE_2030 = "sub_SC_DE_SY_2030_WY_2009"
SUB_SCENARIO_NT_2040 = "sub_SC_NT_SY_2040_WY_2009"
SUB_SCENARIO_GA_2030 = "sub_SC_GA_SY_2030_WY_2009"

# Deliberate typo, bound in Step 2.4 and surgically removed in Step 2.5.
SCENARIO_TYPO = "sub_SC_DE_SY_2055_WY_2009"


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 1 - Getting Started: Upload and Retrieve Your First Dataset
# ─────────────────────────────────────────────────────────────────────────────
#
# Every file you upload is stored in LakeFS (version-controlled object store)
# and its metadata is indexed in the knowledge graph (Fuseki triple store).
# The SDK hides both systems and you only interact with cesdh.
#
# upload_raw() returns a dict with dataset_id, lakefs_uri, lakefs_commit_id, etc.
# (there is no "branch" or "commit_sha" key - the branch is embedded in lakefs_uri).
# Keep the result: dataset_id is the stable handle for all downstream calls.
#
# ABOUT THIS FILE: simple_hierarchical.yaml is the V4 simple demo model produced
# by cesdm/sweet-cosi-cesdm/examples/example_simple.py. It is a deliberately tiny
# system (3 electricity buses) that still exercises every core V4 entity class:
#
#   EnergySystemModel, EnergyCarrier, CarrierDomain, GeographicalRegion,
#   ElectricalBus / GasBus / HeatBus / HydrogenBus,
#   DemandUnit (+ Demand.DispatchView, SinglePort.TopologyView),
#   ThermalGenerationUnit / HydroGenerationUnit (+ their .DispatchViews),
#   StorageUnit (+ Storage.DispatchView),
#   Interconnector (+ Interconnector.PowerFlowView, TwoPort.TopologyView),
#   ConversionUnit (+ ConversionPort x3 for Tier 2 MIMO, Conversion.DispatchView)
#
# NOTE ON THE PATH: the on-disk location is now
# output/simple/cesdm/yaml/simple_hierarchical.yaml. The pre-V4 flat path
# output/simple/simple.yaml no longer exists.
#
# No force_tier is passed here: structural fingerprinting sees 15 top-level keys
# that are all known CESDM entity classes and routes the file to Tier 2
# (CESDM-Aligned Data) with full confidence.

result_simple = cesdh.upload_raw(
    file_path=SIMPLE_MODEL,
    owner="FEN-team",
    repository=REPOSITORY,
    branch="test_tutorial",
    version="1.0",
    force=True,
    description="Tutorial: V4 simple 3-bus multi-carrier demo system",
)
simple_did = result_simple["dataset_id"]
print("Uploaded:", simple_did)

# Download the same file back as a Pandas DataFrame.
# Works for YAML, JSON, CSV, and HDF5. Format is detected automatically.
df_simple = cesdh.download_to_dataframe(simple_did, repository=REPOSITORY)
print(df_simple.head())

# The knowledge graph now holds the shredded model. get_system_nodes() returns
# the entity inventory straight from Fuseki, so you can confirm the V4 classes
# landed without re-reading the file.
simple_nodes = cesdh.get_system_nodes(simple_did, repository=REPOSITORY)
print("\nV4 entity inventory of the simple model (hierarchical export):")
print(simple_nodes.groupby("entity_class").size().sort_values(ascending=False))

# ── 1.2: the same model, exported flat ──────────────────────────────────────
#
# example_simple.py writes two YAML serializations of one model:
#
#   simple_hierarchical.yaml  representation views nested inside each asset
#   simple_flat.yaml          one top-level section per class, views included
#
# They are not interchangeable once they reach the knowledge graph. The shredder
# emits one graph entity per top-level (class, id) pair and reads only that
# entity's `attributes` and `relations` — it does not descend into a nested
# `representations:` block. So the hierarchical export contributes only the asset
# identity layer, while the flat export also makes every DispatchView,
# TopologyView and PowerFlowView a first-class, queryable entity.
#
# Upload both: Section 5.3 quantifies the difference.

result_simple_flat = cesdh.upload_raw(
    file_path=SIMPLE_FLAT,
    owner="FEN-team",
    repository=REPOSITORY,
    branch="test_tutorial",
    version="1.0",
    force=True,
    description="Tutorial: V4 simple demo system (flat export, representation views included)",
)
simple_flat_did = result_simple_flat["dataset_id"]
print("\nUploaded flat export:", simple_flat_did)

simple_flat_nodes = cesdh.get_system_nodes(simple_flat_did, repository=REPOSITORY)
print("\nV4 entity inventory of the simple model (flat export):")
print(simple_flat_nodes.groupby("entity_class").size().sort_values(ascending=False))


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 2 - Scenario Lifecycle: Explicit, Order-Independent Binding
# ─────────────────────────────────────────────────────────────────────────────
#
# WHERE THE TYNDP FILES COME FROM
# --------------------------------
# Two trees are in play, and the distinction matters:
#
#   examples/output/cesdm_scenarios/   Tier 3 blueprints — scenario_metadata +
#                                      scenario_content envelopes, produced by
#                                      examples/TYNDP_scenarios_declaration.py
#   output/TYNDP2024/<SCENARIO>/cesdm/ bare CESDM system models, frictionless
#                                      resource CSVs, and hourly profile grids
#
# The previous data/scenarios_system/ and data/layered_scenarios/ trees are not
# part of the current build — cesdm/sweet-cosi-cesdm/data/ is empty and serves
# only as the gateway's scenario mount (Section 3 uses it).
#
# HOW SCENARIO BINDING WORKS
# --------------------------
# Data-to-scenario mapping is explicit, order-independent and non-exclusive:
#
#   - Pass scenario_ids= to any upload_raw() call to pin the dataset directly
#     to one or many scenarios at ingestion time.  Upload order does not
#     matter. The gateway uses the explicit list instead of branch inference.
#
#   - A single physical file can belong to multiple scenarios simultaneously
#     by passing a list of scenario IDs.  Each entry produces one
#     energy:belongsToScenario triple in the catalog graph.
#
#   - Use cesdh.relate_data_to_scenarios() to add scenario links to a dataset
#     that has already been uploaded (retrospective binding).
#
# NOTE ON scenario_metadata: because the blueprint carries a real
# scenario_metadata block, the gateway auto-extracts it at upload time. You do
# not pass scenario_metadata= by hand — target year, region, resolution, author
# and the reference chain all come from the file itself.

# Step 2.1: Scenario blueprint: Tier 3 YAML.
# The envelope keys (scenario_metadata / scenario_content) would fingerprint as
# Tier 3 on their own; force_tier="scenario" states the intent explicitly.
example_TYNDP_scenario = cesdh.upload_raw(
    file_path=BASELINE_BLUEPRINT,
    owner="FEN-team",
    repository=REPOSITORY,
    branch=TUTORIAL_BRANCH,  # branch must have no spaces — LakeFS rejects them
    version="1.0",
    force=True,
    description="Scenario Upload Tutorial: TYNDP 2024 National Trends 2030 baseline blueprint",
    force_tier="scenario",
    scenario_ids=BASELINE_SCENARIO,
)
baseline_did = example_TYNDP_scenario["dataset_id"]
print("\nTYNDP National Trends 2030 baseline blueprint uploaded:", baseline_did)

# The blueprint's scenario_content is a complete system model, so it shreds into
# a full graph — including the representation views, because the content is a
# flat export.
baseline_nodes = cesdh.get_system_nodes(baseline_did, repository=REPOSITORY)
print(f"Entities shredded from the baseline blueprint: {len(baseline_nodes)}")

# Step 2.2: CESDM-aligned companion file (Tier 2): can be uploaded before
# or after the Tier 3 blueprint; explicit scenario_ids make order irrelevant.
#
# THE TIER 2 GATE IS REAL, AND THIS FILE TRIPS IT. Tier 2 runs full CESDM schema
# validation. Every TYNDP2024 flat export currently ships one invalid
# offshore-wind view — a Wind.DispatchView missing its required
# hasAvailabilityProfile relation. The gateway refuses to catalogue the file:
# nothing is written to LakeFS, nothing is written to Fuseki, and the response
# comes back with status "validation_failed".
#
# Note that upload_raw() does NOT raise here. A rejected upload is a normal,
# reportable outcome, so the gateway answers 201 with a failure body. Always
# check the returned status rather than assuming success — this is the single
# most important habit when scripting against the ingestion API.
#
# The Tier 3 blueprint in Step 2.1 is unaffected: for an enveloped file the
# validator inspects the envelope, and the system model inside scenario_content
# is shredded rather than schema-validated entity by entity.

example_TYNDP = cesdh.upload_raw(
    file_path=TYNDP_CESDM,
    owner="FEN-team",
    repository=REPOSITORY,
    branch=TUTORIAL_BRANCH,
    version="1.0",
    force=True,
    description="Scenario Upload Tutorial: TYNDP DE 2030 system topology (flat CESDM export)",
    force_tier="cesdm",
    scenario_ids=BASELINE_SCENARIO,
)
print("\nTier 2 upload status:", example_TYNDP.get("status"))
print("Tier 2 validation   :", example_TYNDP.get("validation_status"))
for err in example_TYNDP.get("validation_hard_errors", []):
    print("   rejected:", err)

# Two fields report the outcome: status == "validation_failed" on the envelope,
# and validation_status == "failed" on the validation block. Keying on the
# presence of validation_hard_errors covers both without guessing.
tier2_rejected = (
    bool(example_TYNDP.get("validation_hard_errors"))
    or example_TYNDP.get("status") == "validation_failed"
    or example_TYNDP.get("validation_status") == "failed"
)

# The documented mitigation for a file the CESDM validator rejects but that you
# still need stored is force_tier="generic" (Tier 1). Tier 1 skips schema
# validation entirely and keeps the physical asset — you trade queryable
# entity-level triples for the ability to archive the file at all.
if tier2_rejected:
    print("\nRe-uploading the same file as a Tier 1 generic asset instead...")
    example_TYNDP = cesdh.upload_raw(
        file_path=TYNDP_CESDM,
        owner="FEN-team",
        repository=REPOSITORY,
        branch=TUTORIAL_BRANCH,
        version="1.0",
        force=True,
        description="Scenario Upload Tutorial: TYNDP DE 2030 topology (Tier 1 - schema validation bypassed)",
        force_tier="generic",
        scenario_ids=BASELINE_SCENARIO,
    )

companion_did = example_TYNDP["dataset_id"]
print("CESDM companion stored as:", companion_did)

df_tyndp = cesdh.download_to_dataframe(companion_did, repository=REPOSITORY)
print(df_tyndp.head())

# Step 2.3: Shared HDF5 profile matrix: bound to TWO scenarios simultaneously.
# A single physical file can support multiple scenario horizons without duplication.
# Both scenario_ids entries produce individual energy:belongsToScenario triples.
#
# profiles.h5 holds 478 hourly Profile series (8760 values each) for the DE 2030
# horizon. force_tier="generic" routes it to Tier 1, which skips HDF5 structural
# validation and stores it as an opaque asset — the right call for a bulk numeric
# matrix that carries no CESDM entity structure of its own.
example_TYNDP_h5 = cesdh.upload_raw(
    file_path=TYNDP_PROFILES,
    owner="FEN-team",
    repository=REPOSITORY,
    branch=TUTORIAL_BRANCH,
    version="1.0",
    force=True,
    description="Tutorial: TYNDP hourly demand and availability profiles (shared across scenarios)",
    force_tier="generic",
    scenario_ids=[BASELINE_SCENARIO, SUB_SCENARIO_DE_2030],
)
profile_did = example_TYNDP_h5["dataset_id"]
print("\nHDF5 profile matrix uploaded:", profile_did)

# Step 2.4: Retrospective binding, add scenario links to an existing dataset
# without re-uploading the file.  The SPARQL INSERT DATA is strictly additive:
# existing energy:belongsToScenario triples are never overwritten, so the call
# is safe to repeat (idempotent) and does not affect triples written at upload time.

# Single-ID form: link to one additional scenario horizon after the fact.
# This one is deliberately misspelled (2055 is not a TYNDP horizon) so Step 2.5
# has something real to correct.
cesdh.relate_data_to_scenarios(profile_did, SCENARIO_TYPO, repository=REPOSITORY)
print(f"Retrospectively linked {profile_did} → {SCENARIO_TYPO}")

# List form: extend the binding set to several scenarios in a single call.
# Each entry produces one energy:belongsToScenario triple in the catalog graph.
# Passing IDs that are already linked is a no-op (INSERT DATA is idempotent).
cesdh.relate_data_to_scenarios(
    profile_did,
    [SUB_SCENARIO_NT_2040, SUB_SCENARIO_GA_2030],
    repository=REPOSITORY,
)
print(f"Retrospectively linked {profile_did} → NT 2040 / GA 2030 horizons")

# Verification: confirm all expected triples exist in the catalog graph.
# At this point the HDF5 profile should be bound to five distinct scenarios:
#   - baseline_SC_NT_SY_2030_WY_2009  (written at upload time, Step 2.3)
#   - sub_SC_DE_SY_2030_WY_2009       (written at upload time, Step 2.3)
#   - sub_SC_DE_SY_2055_WY_2009       (retrospective typo, single-ID call above)
#   - sub_SC_NT_SY_2040_WY_2009       (retrospective, list call above)
#   - sub_SC_GA_SY_2030_WY_2009       (retrospective, list call above)
#
# NAMING THE SUBJECT ?dataset IS NOT COSMETIC. The gateway scopes catalog
# queries by splicing `?dataset energy:inRepository "{repo}" .` into the GRAPH
# block. If your query never binds ?dataset, that spliced pattern is a free
# variable and joins against every dataset in the repository — you get each
# real row back once per dataset in the project. Binding ?dataset via
# dcterms:identifier makes the injected filter land on the intended node.
scenario_links = cesdh.sparql(
    f"""
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX energy:  <http://energy.ethz.ch/schema#>
SELECT DISTINCT ?scenario WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    ?dataset dcterms:identifier "{profile_did}" ;
             energy:belongsToScenario ?scenario .
  }}
}} ORDER BY ?scenario""",
    repository=REPOSITORY,
)

linked_scenarios = pd.DataFrame(scenario_links.get("results", []))
print(f"\nScenario bindings for {profile_did} ({len(linked_scenarios)} total):")
if not linked_scenarios.empty:
    print(linked_scenarios["scenario"].str.split("#").str[-1].to_string(index=False))

# Step 2.5: Scoped correction, unlink a single scenario from a dataset.
# If a scenario ID was bound by mistake (e.g., the typo in Step 2.4), use
# unlink_data_from_scenario() to remove exactly that one relationship triple.
# - Only the energy:belongsToScenario predicate for this (dataset, scenario) pair
#   is deleted; all other triples, the physical file in LakeFS, and the scenario
#   graph itself are untouched.
# - SPARQL DELETE DATA on an already-absent triple is a no-op, so this call is
#   safe to repeat without side effects.
# - This is the only supported correction path: bulk relationship wipes are
#   prohibited to preserve data lineage integrity.
cesdh.unlink_data_from_scenario(profile_did, SCENARIO_TYPO, repository=REPOSITORY)
print(f"\nUnlinked {profile_did} from {SCENARIO_TYPO} (typo correction)")

# Verify the triple is gone: the 2055 "horizon" should no longer appear.
updated_links = cesdh.sparql(
    f"""
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX energy:  <http://energy.ethz.ch/schema#>
SELECT DISTINCT ?scenario WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    ?dataset dcterms:identifier "{profile_did}" ;
             energy:belongsToScenario ?scenario .
  }}
}} ORDER BY ?scenario""",
    repository=REPOSITORY,
)

after_rows = pd.DataFrame(updated_links.get("results", []))
after_ids = (
    after_rows["scenario"].str.split("#").str[-1].tolist()
    if not after_rows.empty
    else []
)
assert not any("2055" in s for s in after_ids), "Unlink did not remove the typo triple"
print(f"Confirmed: {len(after_ids)} bindings remain, typo triple removed.")


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 3 - Sub-Scenarios: Delta Inflation
# ─────────────────────────────────────────────────────────────────────────────
#
# A sub-scenario blueprint stores only a *delta* relative to a parent baseline:
# added_components, modified_components, and deleted_components. The gateway
# inflates the delta at ingestion time:
#
#   1. Resolves the parent named in scenario_metadata.reference_scenario_id
#   2. Applies the delta via build_model_from_sub_scenario()
#   3. Shreds the resulting *full* model into the dataset's isolated graph
#
# The raw delta is never stored in Fuseki, so sub-scenarios are queried exactly
# like baselines — Section 5's helpers need no special casing for them.
#
# HOW THE PARENT IS RESOLVED — AND WHY THE COPY BELOW EXISTS
# -----------------------------------------------------------
# Parent resolution is a filesystem lookup, not a catalog lookup: the gateway
# globs SCENARIO_BASE_DIR (mounted read-only at /app/scenarios) for a file named
# {reference_scenario_id}.yaml. Uploading the baseline in Step 2.1 does NOT make
# it resolvable — the blueprint has to be present on that mount.
#
# docker-compose.yml maps ./cesdm/sweet-cosi-cesdm/data -> /app/scenarios:ro, and
# that directory ships empty, so the one line below stages the baseline into it.
# This is a pre-flight infrastructure operation not exposed by the SDK, which is
# the one documented exception to the SDK-as-Standard rule. It is idempotent and
# writes into a gitignored directory.
#
# WITHOUT THIS STEP the upload still returns success, but the gateway logs
# "raw delta injection blocked (semantic storage deferred)" and writes ZERO
# entities — the guardrail deliberately refuses to inject a partial graph,
# because delta-only triples would corrupt cross-dataset queries.

SCENARIO_BASE_DIR.mkdir(parents=True, exist_ok=True)
staged_baseline = SCENARIO_BASE_DIR / Path(BASELINE_BLUEPRINT).name
shutil.copyfile(BASELINE_BLUEPRINT, staged_baseline)
print(f"\n[infrastructure] Staged parent baseline for inflation: {staged_baseline}")

# Now upload the delta. sub_SC_DE_SY_2030_WY_2009 declares
# reference_scenario_id = baseline_SC_NT_SY_2030_WY_2009, which the gateway
# resolves against the file just staged.
example_TYNDP_subscenario = cesdh.upload_raw(
    file_path=SUB_BLUEPRINT,
    owner="FEN-team",
    repository=REPOSITORY,
    branch=TUTORIAL_BRANCH,
    version="1.0",
    force=True,
    description="Tutorial: TYNDP Distributed Energy 2030 sub-scenario (delta blueprint)",
    force_tier="scenario",  # force Tier 3: scenario blueprint + delta inflation
    scenario_ids=SUB_SCENARIO_DE_2030,
)
sub_did = example_TYNDP_subscenario["dataset_id"]
print("Sub-scenario uploaded:", sub_did)

# Verify inflation succeeded: the system graph should hold the FULL model, not
# just the delta rows. The delta file on disk describes only what changed
# relative to National Trends 2030; the graph holds the whole Distributed
# Energy 2030 system.
sub_nodes = cesdh.get_system_nodes(sub_did, repository=REPOSITORY)
delta_kb = Path(SUB_BLUEPRINT).stat().st_size / 1024

print(f"\nDelta blueprint on disk : {delta_kb:,.0f} KB")
print(f"Entities in the graph   : {len(sub_nodes)}")
if sub_nodes.empty:
    print("Inflation did NOT run — the parent baseline was not resolvable.")
    print("Check that the staged file above is visible at /app/scenarios inside")
    print("the gateway container (docker exec dlm-gateway ls /app/scenarios).")
else:
    print("\nEntity classes in the inflated sub-scenario:")
    print(sub_nodes.groupby("entity_class").size().sort_values(ascending=False).head(10))

# The payoff: a delta blueprint and a full baseline are queried identically.
# Compare the inflated sub-scenario against the baseline it derives from.
if not sub_nodes.empty and not baseline_nodes.empty:
    base_ids = set(baseline_nodes["entity_id"])
    sub_ids = set(sub_nodes["entity_id"])
    print(f"\nBaseline entities              : {len(base_ids)}")
    print(f"Inflated sub-scenario entities : {len(sub_ids)}")
    print(f"  added by the delta           : {len(sub_ids - base_ids)}")
    print(f"  removed by the delta         : {len(base_ids - sub_ids)}")


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 4 - Data Provenance: Uploading Simulation Results
# ─────────────────────────────────────────────────────────────────────────────
#
# Once the input datasets are in the catalog, the next real step is to run a
# simulation or analysis against them and upload the results.  Recording what
# inputs produced each output is done with two upload_raw() parameters:
#
#   derived_from= list of dataset_ids that were used as inputs.
#                   The gateway writes prov:wasDerivedFrom triples so the
#                   derivation chain is permanently queryable.
#
#   run_id=       optional string that groups multiple outputs from the same
#                   simulation run under a single PROV-O Activity node.
#                   This lets you ask "what files did run X produce?" later.
#
# These two CSVs stand in for post-processing results computed from the TYNDP
# CESDM model and its HDF5 profiles (the inputs uploaded in Section 2). They are
# real Frictionless resource exports from the same scenario folder:
#
#   resources/BaseEntities/ElectricalBus.csv   58 electricity buses
#   resources/Assets/Interconnector.csv        113 cross-border interconnectors
#
# force_tier="generic" is deliberate. Fingerprinting would match these filenames
# against known CESDM classes and route them to Tier 2, which runs full schema
# validation on a single detached table. As analysis outputs they are Tier 1
# assets, and Tier 1 stores them without imposing a CESDM shape on them.
#
# Note that neither call passes scenario_ids=. With no explicit list and no
# scenario_metadata, the gateway falls back to branch-based companion binding:
# it finds the most recent active Tier 3 scenario on this branch and links both
# results to it automatically.

result_buses = cesdh.upload_raw(
    file_path=TYNDP_BUS_CSV,
    owner="FEN-team",
    repository=REPOSITORY,
    branch=TUTORIAL_BRANCH,
    version="1.0",
    force=True,
    description="Tutorial: electricity bus inventory result - TYNDP DE 2030",
    force_tier="generic",
    derived_from=[companion_did, profile_did],
    run_id="tutorial_run_20260816",
)
print("\nBus inventory result uploaded:", result_buses["dataset_id"])

# A second output from the same run: the same run_id groups them under one Activity
result_links = cesdh.upload_raw(
    file_path=TYNDP_LINK_CSV,
    owner="FEN-team",
    repository=REPOSITORY,
    branch=TUTORIAL_BRANCH,
    version="1.0",
    force=True,
    description="Tutorial: interconnector transfer capacity result - TYNDP DE 2030",
    force_tier="generic",
    derived_from=[companion_did],
    run_id="tutorial_run_20260816",
)
print("Interconnector result uploaded:", result_links["dataset_id"])


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 5 - Exploring the Knowledge Graph with High-Level SDK Helpers
# ─────────────────────────────────────────────────────────────────────────────
#
# These helpers return ready-to-use DataFrames without writing any SPARQL.
# Use them before reaching for cesdh.sparql(): they handle prefix declarations,
# graph federation, and response parsing automatically.

# 5.1  scenario_summary(): all active scenarios with metadata
#      target_year / geographic_region are populated straight from the
#      blueprints' scenario_metadata blocks — nothing was passed by hand.
#      Scenarios that are only referenced by a binding (the horizons the profile
#      matrix points at) appear too, with those columns empty: no blueprint has
#      declared them in this repository yet.
#
#      Results are scoped to this repository: the gateway injects
#      `?dataset energy:inRepository "{repo}"` into the helper's catalog query,
#      so scenarios belonging to other projects never appear here.
print("\n--- All scenarios ---")
scenarios = cesdh.scenario_summary(repository=REPOSITORY)
print(scenarios[["scenario_id", "target_year", "geographic_region", "dataset_count"]])

# A scenario can appear on more than one row here. Scenario graphs are written
# with additive INSERT DATA, so re-uploading a blueprint whose metadata text has
# changed (a renamed region, a reformatted timestamp) leaves BOTH values in the
# graph, and the helper's GROUP BY then splits them into separate rows. It is an
# artefact of a long-lived development store, not of the current upload — a
# freshly initialised Fuseki shows one row per scenario.
if scenarios["scenario_id"].duplicated().any():
    print("\nDistinct scenarios (collapsing accumulated metadata variants):")
    print(sorted(scenarios["scenario_id"].unique()))

# 5.2  get_system_nodes(): structural entity inventory for any dataset
print("\n--- Baseline blueprint entity inventory (V4 classes) ---")
print(baseline_nodes.groupby("entity_class").size().sort_values(ascending=False).head(12))

# 5.3  Hierarchical vs flat: the same system, two CESDM serializations.
#
# Both Section 1 uploads describe the identical simple demo system, but the
# knowledge graph does not see them identically. The shredder emits one graph
# entity per top-level (class, id) pair and reads only that entity's attributes
# and relations — it does not descend into a nested `representations:` block.
#
#   hierarchical  → representation views live *inside* each asset, so only the
#                   asset identity layer reaches Fuseki (29 entities / 15 classes)
#   flat          → every view is its own top-level section, so DispatchViews,
#                   TopologyViews and PowerFlowViews become first-class,
#                   queryable graph entities (44 entities / 23 classes)
#
# Practical rule: export flat when you intend to query operational attributes
# through the graph. Export hierarchical when the YAML is meant to be read by a
# human or round-tripped through the toolbox.

hier_classes = set(simple_nodes["entity_class"])
flat_classes = set(simple_flat_nodes["entity_class"])
view_only = sorted(flat_classes - hier_classes)

print(f"\nSimple model, hierarchical: {len(simple_nodes)} entities, {len(hier_classes)} classes")
print(f"Simple model, flat:         {len(simple_flat_nodes)} entities, {len(flat_classes)} classes")
print(f"Classes present only in the flat export ({len(view_only)}):")
for cls in view_only:
    print("   -", cls)

# 5.4  get_entity_attributes(): attribute values in long format
#      (entity_id | entity_class | attribute | value).
#      Use entity_class to restrict results for large datasets.
#
#      V4 puts identity on the asset and operations on its representation view,
#      so which class you ask for decides what you get back. The baseline
#      blueprint wraps a flat export, so both layers are queryable from it.

# Identity layer: an ElectricalBus carries its name plus the V4 relations
# locatedIn and belongsToCarrierDomain (relation targets come back as IRI values).
bus_attrs = cesdh.get_entity_attributes(
    baseline_did, repository=REPOSITORY, entity_class="ElectricalBus"
)
print(f"\n--- ElectricalBus attributes ({len(bus_attrs)} rows) ---")
print(bus_attrs.head(9))
print("\nPredicates seen on ElectricalBus:")
print(bus_attrs["attribute"].value_counts())

# Operational layer: Storage.DispatchView holds the numbers a dispatch model
# actually needs — the V4 view hierarchy in action.
storage_attrs = cesdh.get_entity_attributes(
    baseline_did, repository=REPOSITORY, entity_class="Storage.DispatchView"
)
print(f"\n--- Storage.DispatchView attributes ({len(storage_attrs)} rows) ---")
if storage_attrs.empty:
    print("(no Storage.DispatchView entities in this dataset)")
else:
    print("Predicates:", storage_attrs["attribute"].value_counts().to_dict())
    print(storage_attrs.head(8).to_string(index=False))

# A second view class, showing the topology layer is queryable the same way:
# SinglePort.TopologyView carries the V4 atNode relation that replaced the
# per-direction node-attachment relations of earlier CESDM revisions.
topo_attrs = cesdh.get_entity_attributes(
    baseline_did, repository=REPOSITORY, entity_class="SinglePort.TopologyView"
)
print(f"\n--- SinglePort.TopologyView attributes ({len(topo_attrs)} rows) ---")
if not topo_attrs.empty:
    print(topo_attrs.head(6).to_string(index=False))

# 5.5  get_scenario_lineage(): full scenario hierarchy + provenance
#
#      Returns one row per dataset across the scenario and all sub-scenarios
#      derived from it. Because Section 3 uploaded a real sub-scenario whose
#      blueprint declares baseline_scenario_id, the child rows now carry a
#      populated parent_scenario_id — a genuine two-level hierarchy.
#
#      scenario_id        : which scenario the dataset belongs to
#      parent_scenario_id : baseline scenario for sub-scenario rows; None for root
#      parent_dataset_ids : pipe-separated list of input dataset IDs from
#                           derived_from= (populated for Section 4 results);
#                           None for raw uploads
#      activity_id        : PROV-O Activity grouping all outputs of one run
#                           (populated because we passed run_id= in Section 4)
lineage = cesdh.get_scenario_lineage(BASELINE_SCENARIO, repository=REPOSITORY)
print("\n--- Scenario lineage with provenance ---")
if lineage.empty:
    print("(no datasets bound to this scenario yet)")
else:
    cols = [
        "dataset_id",
        "title",
        "scenario_id",
        "parent_scenario_id",
        "parent_dataset_ids",
        "activity_id",
    ]
    view = lineage[[c for c in cols if c in lineage.columns]]

    # The baseline blueprint names ITSELF in baseline_scenario_id:
    #
    #     scenario_id:          baseline_SC_NT_SY_2030_WY_2009
    #     baseline_scenario_id: baseline_SC_NT_SY_2030_WY_2009
    #
    # so it satisfies both halves of the helper's UNION — the "root scenario"
    # branch and the "sub-scenario of X" branch — and every dataset bound to it
    # comes back twice, once with parent_scenario_id None and once with the
    # scenario pointing at itself. Real children (sub_SC_DE_SY_2030_WY_2009) are
    # unaffected and appear once, correctly parented.
    #
    # This is a quirk of the generated blueprint metadata, not of the query: the
    # fix is to leave baseline_scenario_id empty on a root scenario in
    # examples/TYNDP_scenarios_declaration.py. Until then, drop the
    # self-referential rows for display.
    self_parented = view["parent_scenario_id"] == view["scenario_id"]
    if self_parented.any():
        print(f"(dropping {int(self_parented.sum())} self-referential baseline rows)")
        view = view[~self_parented]
    print(view.drop_duplicates().to_string(index=False))

# 5.6  get_file_branches_history(): cross-branch file audit
#
# Scans every active LakeFS branch for a specific storage path and returns
# a DataFrame with one row per branch where the file is present.
#
# Each row carries:
#   branch        : LakeFS branch name
#   path          : repository-relative storage path as stored in LakeFS
#   owner         : researcher or team identifier; extracted from object
#                   metadata (owner/author keys injected at upload time),
#                   with a fallback to the branch HEAD commit committer
#   checksum      : content hash (MD5/ETag) for variance and duplication audits
#   size_bytes    : physical file size in bytes
#   last_modified : ISO-8601 UTC timestamp of the object modification
#
# Rows whose parent dataset is tagged energy:supersededBy in the Fuseki
# catalog are silently excluded by default.  Pass include_superseded=True
# to surface the full version chain including retired snapshots.
#
# The file_path argument is the repository-relative LakeFS path:
#   raw/{dataset_id}/{filename}
# Extract it from the lakefs_uri returned by upload_raw():
#   lakefs://{repository}/{branch}/raw/{dataset_id}/{filename}

lakefs_uri = example_TYNDP_scenario["lakefs_uri"]
# Strip "lakefs://{repository}/{branch}/" to get the relative path
baseline_lakefs_path = "/".join(lakefs_uri.split("/")[4:])

print("\n--- Cross-branch file audit: TYNDP baseline blueprint ---")
history = cesdh.get_file_branches_history(baseline_lakefs_path, repository=REPOSITORY)
if history.empty:
    print("(file not found on any active branch)")
else:
    print(history[["branch", "owner", "checksum", "size_bytes", "last_modified"]])

# Pass include_superseded=True to include retired snapshots in the result.
# The active-only and full counts diverge when force=True has been used to
# supersede an earlier upload on the same branch.
history_full = cesdh.get_file_branches_history(
    baseline_lakefs_path, repository=REPOSITORY, include_superseded=True
)
print(
    f"\nActive snapshots: {len(history)}, "
    f"Full chain (incl. superseded): {len(history_full)}"
)

# Practical use: detect unchanged re-uploads across branches.
# Rows sharing a checksum are bitwise-identical; differing checksums mean
# the file was genuinely modified between uploads.
if len(history) > 1:
    dup_mask = history.duplicated(subset=["checksum"], keep=False)
    n_dups = dup_mask.sum()
    if n_dups:
        print(f"\nBitwise duplicate branches ({n_dups} rows share a checksum):")
        print(history[dup_mask][["branch", "checksum"]])
    else:
        print("\nNo bitwise duplicates: each branch holds a distinct revision.")

# 5.7  get_branch_changes(): active datasets on a branch
#
# Returns all non-superseded datasets uploaded to a branch as a DataFrame.
# The platform stores branch labels in Fuseki (energy:lakefsBranch), so the
# result reflects the semantic catalog rather than a raw LakeFS object diff.
#
# This means the function reliably shows what researchers uploaded to this
# branch, regardless of how the underlying LakeFS commit graph evolved.
#
# Each row carries:
#   path          : LakeFS object path relative to the repository root
#                   (e.g. 'raw/dataset_abc123/profiles.h5')
#   type          : always "added" (active, non-superseded upload on branch)
#   size_bytes    : physical file size in bytes
#   last_modified : ISO-8601 ingestion timestamp
#
# The base parameter is accepted for future diff functionality but is not
# used in the current catalog-backed implementation.
#
# After Sections 2-4 this branch holds six active datasets: the baseline
# blueprint, the TYNDP topology companion, the HDF5 profile matrix, the
# sub-scenario blueprint, and the two derived CSV results.

print(f"\n--- Active datasets on branch: {TUTORIAL_BRANCH} ---")
changes = cesdh.get_branch_changes(TUTORIAL_BRANCH, repository=REPOSITORY, base="main")
print(changes.to_string(index=False))

# Branch names are per-repository, not global. Another project can hold a branch
# with this exact name and its objects will never appear here — the helper's
# catalog query is repository-scoped.

# Summarise by change type.
if not changes.empty:
    print("\nChange summary by type:")
    print(changes.groupby("type").size().rename("file_count"))

    # All active branch uploads are type "added".
    added = changes[changes["type"] == "added"]
    print(f"\nFiles on this branch ({len(added)}):")
    print(added[["path", "size_bytes", "last_modified"]].to_string(index=False))


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 6 - Working with Large HDF5 Files
# ─────────────────────────────────────────────────────────────────────────────
#
# download_to_dataframe() loads the whole file into RAM which is unsuitable for
# large HDF5 time-series grids. Use download_to_file() instead: it streams
# the file to disk in chunks, then open only the arrays you need with h5py.
#
# LAYOUT OF profiles.h5 (V4 Profile export, ~14 MB):
#
#   /profiles/<profile_id>/values     float64, shape (8760,)  — one hourly year
#   /profiles/<profile_id>            group attrs: profile_type, profile_unit,
#                                     hasTimestampSeries, data_reference
#   /timestamps/<series_id>           group attrs: start_datetime, resolution,
#                                     length, timezone, name
#
# Each /profiles member corresponds to a Profile entity in the CESDM model — the
# V4 relations hasDemandProfile / hasAvailabilityProfile point at these ids.

cesdh.download_to_file(
    profile_did,
    destination="./cache_local.h5",
    repository=REPOSITORY,
)

with h5py.File("./cache_local.h5", "r") as f:
    print("\nHDF5 top-level groups:", list(f.keys()))

    profile_names = list(f["profiles"].keys())
    print(f"Profile series in file: {len(profile_names)}")
    print("First 10:", profile_names[:10])

    # Read only the first 24 hours of one series, not the full 8760-value year.
    first = profile_names[0]
    series = f["profiles"][first]["values"]
    print(f"\n{first}: shape={series.shape}, dtype={series.dtype}")
    print("Metadata:", dict(f["profiles"][first].attrs))
    print("First 24 hours:", series[:24])

    # The timestamp series is stored once and shared by every profile.
    for ts_name in f["timestamps"]:
        print(f"\nTimestamp series '{ts_name}':", dict(f["timestamps"][ts_name].attrs))


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 7 - Direct SPARQL (Advanced)
# ─────────────────────────────────────────────────────────────────────────────
#
# Use cesdh.sparql() when the built-in helpers do not cover your query.
# Rules:
#   - Declare ALL prefixes explicitly and Fuseki never injects defaults,
#     including the standard rdf: prefix. A missing prefix returns 503.
#   - Dataset identifier predicate: dcterms:identifier (not energy:datasetId)
#   - Dataset node IRI: energy:{dataset_id}  (not energy:dataset/{dataset_id})
#   - cesdh.sparql() returns {"results": [...], "result_count": N, ...}
#     where results is already a flat list of dicts without ["bindings"] unwrap.
#
# NAMESPACES: the shredder writes CESDM entity types and every attribute and
# relation predicate under
#     cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
# so V4 classes are cesdm:ElectricalBus, cesdm:CarrierDomain, cesdm:ConversionPort,
# and so on. The energy: namespace (http://energy.ethz.ch/schema#) is reserved for
# platform-level catalog metadata: dataset nodes, branches, scenario bindings.

# Example: count V4 entity types in the inflated sub-scenario's isolated graph.
# This is the clearest demonstration that inflation worked — the delta file has
# no ElectricalBus section at all, yet the graph holds the complete system.
results = cesdh.sparql(
    f"""
PREFIX rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
SELECT ?entity_class (COUNT(?entity) AS ?n) WHERE {{
  GRAPH <http://energy.ethz.ch/graph/dataset/{sub_did}> {{
    ?entity rdf:type ?cls .
    FILTER(STRSTARTS(STR(?cls), "http://www.fen-ethz.ch/ontology/2026/cesdm#"))
    BIND(STRAFTER(STR(?cls), "cesdm#") AS ?entity_class)
  }}
}} GROUP BY ?entity_class ORDER BY DESC(?n)""",
    repository=REPOSITORY,
)

df_counts = pd.DataFrame(results.get("results", []))
print("\nV4 entity counts via direct SPARQL (inflated sub-scenario):")
print(df_counts)

# Example: join EnergyCarrier to CarrierDomain through the V4 hasCarrier relation.
#
# CarrierDomain replaced the old domain class in V4, and the grouping is now an
# explicit relation rather than an attribute: a domain points at its carrier with
# cesdm:hasCarrier, and buses join the domain with cesdm:belongsToCarrierDomain.
# The simple model from Section 1 has three domains (ELEC / HEAT / GAS) over six
# carriers, so it shows the shape more clearly than the single-domain TYNDP model.
carriers = cesdh.sparql(
    f"""
PREFIX rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX cesdm: <http://www.fen-ethz.ch/ontology/2026/cesdm#>
SELECT ?domain ?domain_name ?carrier ?carrier_name ?co2 WHERE {{
  GRAPH <http://energy.ethz.ch/graph/dataset/{simple_did}> {{
    ?domainIri  rdf:type         cesdm:CarrierDomain ;
                cesdm:hasCarrier ?carrierIri .
    ?carrierIri rdf:type         cesdm:EnergyCarrier .
    OPTIONAL {{ ?domainIri  cesdm:name ?domain_name . }}
    OPTIONAL {{ ?carrierIri cesdm:name ?carrier_name . }}
    OPTIONAL {{ ?carrierIri cesdm:co2_emission_intensity ?co2 . }}
    BIND(STRAFTER(STR(?domainIri),  "cesdm#") AS ?domain)
    BIND(STRAFTER(STR(?carrierIri), "cesdm#") AS ?carrier)
  }}
}} ORDER BY ?domain""",
    repository=REPOSITORY,
)

print("\nV4 carrier domains and their energy carriers:")
print(pd.DataFrame(carriers.get("results", [])))

# Example: list all active datasets on the tutorial branch.
# The subject is named ?dataset for the reason explained in Step 2.4 — the
# gateway's injected repository filter binds to that exact variable name.
datasets = cesdh.sparql(
    f"""
PREFIX dcat:    <http://www.w3.org/ns/dcat#>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX energy:  <http://energy.ethz.ch/schema#>
SELECT DISTINCT ?dataset_id ?title WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    ?dataset a dcat:Dataset ;
        dcterms:identifier ?dataset_id ;
        dcat:title ?title ;
        energy:lakefsBranch "{TUTORIAL_BRANCH}" .
    FILTER NOT EXISTS {{ ?dataset energy:supersededBy ?newer . }}
  }}
}} ORDER BY ?title""",
    repository=REPOSITORY,
)

print("\nDatasets on tutorial branch:")
print(pd.DataFrame(datasets.get("results", [])))


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 8 - Natural Language Search (Experimental)
# ─────────────────────────────────────────────────────────────────────────────
#
# cesdh.search() translates a plain-text question into SPARQL via a local
# Ollama model (llama3.1:8b). Results quality depends on the model and the
# specificity of your question. For precise queries, prefer the SDK helpers
# in Section 5 or direct SPARQL in Section 7.
#
# NOTE: The first call is slow (up to 2-3 minutes) because Ollama loads the
# model into memory on demand. Pass timeout=180 to avoid a ReadTimeout.
# Subsequent calls in the same session are much faster (model stays loaded).
# If you see a timeout, wait ~30 seconds and retry and the model will be warm.
#
# The prompt below targets V4 vocabulary that only the simple model from
# Section 1 contains: HydrogenBus, ConversionUnit and its ConversionPort
# entities (the PEM fuel cell). The TYNDP models are electricity-only.
#
# THIS STEP IS NON-DETERMINISTIC AND IS HANDLED AS SUCH. An 8B model does not
# emit valid, repository-scopable SPARQL every time; when it does not, Fuseki
# rejects the query and the gateway surfaces HTTP 503. That is a property of the
# translation layer, not a platform fault, so the call is wrapped rather than
# allowed to abort the tutorial eight sections in. Re-run the cell to retry, or
# use the deterministic helpers in Section 5 / the direct SPARQL in Section 7
# when you need a guaranteed answer.

try:
    results_nl = cesdh.search(
        "hydrogen bus and fuel cell conversion unit in this repository",
        repository=REPOSITORY,
        limit=5,
        timeout=180,
    )
    hits = results_nl.get("results", [])
    print(f"\nNatural language search results ({len(hits)}):")
    for hit in hits:
        print(" -", hit)
except Exception as exc:
    print(f"\nNL search unavailable this run: {exc}")
    print("The local model produced SPARQL the store rejected — retry, or use")
    print("cesdh.sparql() (Section 7) for a deterministic query.")


# ─────────────────────────────────────────────────────────────────────────────
# SECTION 9 - Multi-Repository Architecture
# ─────────────────────────────────────────────────────────────────────────────
#
# The platform is multi-repository native: each research project gets its own
# isolated LakeFS repository backed by a dedicated MinIO bucket (autoprovisioned
# as {repository-name}-bucket on first use). There is no server-side default
# repository and no legacy unscoped mode — repository is REQUIRED everywhere.
#
# All repositories share a single Fuseki knowledge graph, but every catalog,
# search, and dataset endpoint requires the X-CESDH-Repository header and
# scopes its results to that one repository. A caller in project-beta gets a
# 404 (not project-alpha's data) even if it somehow learns a project-alpha
# dataset_id — Section 9.6 below demonstrates this tenant-isolation guarantee.
#
# There are two ways to specify repository context, both mandatory:
#
#   A. CESDHClient(repository=...)     → one client bound to one project for
#                                         its whole lifetime; no per-call override
#   B. repository= / positional arg    → required on every cesdh.* function
#                                         that reaches the gateway
#
# The X-CESDH-Repository header is forwarded to the gateway automatically;
# the gateway stamps energy:inRepository unconditionally and also mints the
# canonical IRI: <http://energy.ethz.ch/resource/repository/{repo}/dataset/{id}>

# ── Pattern A: one client per project ───────────────────────────────────────
#
# repository is the required first constructor argument. Omitting it raises
# TypeError; a blank/whitespace string raises ValueError. To work with two
# projects, construct two clients — there is no per-call override on either.

from cesdh import CESDHClient

client_alpha = CESDHClient(
    gateway_url="http://localhost:8080",
    repository="project-alpha",
)

client_beta = CESDHClient(
    gateway_url="http://localhost:8080",
    repository="project-beta",
)

# ── 9.1: Upload to project-alpha ──────────────────────────────────────────
#
# The gateway:
#   1. Checks if the MinIO bucket "project-alpha-bucket" exists; creates it if not.
#   2. Checks if the LakeFS repository "project-alpha" exists; creates it if not.
#   3. Writes the file to LakeFS and stamps energy:inRepository "project-alpha"
#      plus an owl:sameAs alias IRI in Fuseki.
#   4. If the Fuseki write fails, the gateway automatically rolls back the LakeFS
#      object (delete + commit) and returns HTTP 500 — no orphaned storage state.

result_alpha = client_alpha.upload_model(
    file_path=SIMPLE_MODEL,
    owner="FEN-team",
    branch="project-alpha",  # dedicated branch — avoids (filename, branch) collision with project-beta
    version="1.0",
    force=True,
    description="Multi-repo tutorial: project-alpha V4 simple system",
)
dataset_alpha = result_alpha["dataset_id"]
print(f"\n[project-alpha] Uploaded: {dataset_alpha}")
print(f"  LakeFS URI : {result_alpha['lakefs_uri']}")

# ── 9.2: Upload to project-beta via the functional API ────────────────────
#
# Pattern B: pass repository= directly to cesdh.upload_raw() — required, not
# optional. Internally _client_for("project-beta") caches its own client.

result_beta = cesdh.upload_raw(
    file_path=SIMPLE_MODEL,
    owner="FEN-team",
    repository="project-beta",
    branch="project-beta",  # different branch — each project keeps its own branch namespace
    version="1.0",
    force=True,
    description="Multi-repo tutorial: project-beta V4 simple system",
)
dataset_beta = result_beta["dataset_id"]
print(f"[project-beta]  Uploaded: {dataset_beta}")

# ── 9.3: Repository-scoped catalog queries ────────────────────────────────
#
# list_datasets(), list_scenarios(), and other catalog helpers forward the
# repository context as X-CESDH-Repository.  The gateway injects an
#   energy:inRepository "{repo}"
# filter so results are scoped to that project only.

alpha_datasets = client_alpha.list_datasets(limit=10)
beta_datasets = client_beta.list_datasets(limit=10)
print(f"\n[project-alpha] Catalog size: {len(alpha_datasets)} datasets")
print(f"[project-beta]  Catalog size: {len(beta_datasets)} datasets")

# ── 9.4: Repository-scoped branch inventory ────────────────────────────────

alpha_changes = client_alpha.get_branch_changes(branch="project-alpha")
beta_changes = client_beta.get_branch_changes(branch="project-beta")
print(f"\n[project-alpha] Active datasets on its branch: {len(alpha_changes)}")
print(f"[project-beta]  Active datasets on its branch:  {len(beta_changes)}")

# ── 9.5: Repository-scoped SPARQL (automatic filter injection) ────────────
#
# POST /search/sparql requires X-CESDH-Repository just like every other
# endpoint. The gateway makes a best-effort attempt to auto-inject an
# energy:inRepository filter into the query text before execution, so this
# plain query — with no inRepository clause written by hand — still only
# returns project-alpha's datasets.

alpha_only = cesdh.sparql(
    """
PREFIX dcat:   <http://www.w3.org/ns/dcat#>
PREFIX dcterms:<http://purl.org/dc/terms/>
PREFIX energy: <http://energy.ethz.ch/schema#>
SELECT DISTINCT ?dataset_id ?title WHERE {
  GRAPH <http://energy.ethz.ch/graph/catalog> {
    ?dataset a dcat:Dataset ;
        dcterms:identifier ?dataset_id ;
        dcat:title ?title .
    FILTER NOT EXISTS { ?dataset energy:supersededBy ?newer . }
  }
} ORDER BY ?title""",
    repository="project-alpha",
)

print("\n[project-alpha] Repository-scoped SPARQL results:")
print(pd.DataFrame(alpha_only.get("results", [])))

# ── 9.6: Tenant isolation — project-beta cannot see project-alpha's data ──
#
# There is no cross-repository / "all projects" query mode through the
# normal endpoints. A caller scoped to project-beta gets a 404 on
# project-alpha's dataset_id, and it never appears in project-beta's
# catalog listing — even though both datasets share the same underlying
# Fuseki graph and the id is a fully valid, existing dataset_id.

beta_ids = {d.get("dataset_id") for d in client_beta.list_datasets(limit=50)}
assert dataset_alpha not in beta_ids, (
    "project-alpha's dataset leaked into project-beta's scope"
)
print(
    f"\nConfirmed: {dataset_alpha} (project-alpha) is absent from project-beta's catalog."
)

try:
    client_beta.download_to_dataframe(dataset_alpha, file_type="yaml")
    raise AssertionError("Expected a 404 — cross-tenant download should be rejected")
except AssertionError:
    raise
except Exception as exc:  # requests.HTTPError in practice
    print(f"Cross-tenant download correctly rejected: {exc}")

# ── 9.7: Canonical repository-aware IRI lookup ────────────────────────────
#
# Every new dataset also gets an owl:sameAs alias IRI of the form:
#   <http://energy.ethz.ch/resource/repository/{repo}/dataset/{id}>
# Use this in cross-system integrations or when constructing external links.

canonical_iri = (
    f"http://energy.ethz.ch/resource/repository/project-alpha/dataset/{dataset_alpha}"
)
print("\nCanonical IRI for project-alpha dataset:")
print(f"  {canonical_iri}")

# Verify the alias exists in the graph.
#
# Two constraints shape this query, and both are easy to trip over:
#
#   1. It MUST name a GRAPH. The gateway scopes every query by splicing a
#      repository filter into each GRAPH block; a query with no GRAPH clause
#      reads the unstamped default graph, cannot be scoped, and is rejected
#      with a 400. A bare `ASK { <iri> owl:sameAs ... }` fails for this reason.
#   2. For the catalog graph the injected filter is `?dataset energy:inRepository
#      "{repo}"`, so binding the dataset node to ?dataset lets the filter land on
#      exactly the right subject instead of a free variable.
#
# Selecting the alias rather than ASKing for it also returns the IRI itself,
# which is more useful than a boolean.
alias_check = cesdh.sparql(
    f"""
PREFIX owl:     <http://www.w3.org/2002/07/owl#>
PREFIX dcterms: <http://purl.org/dc/terms/>
PREFIX energy:  <http://energy.ethz.ch/schema#>
SELECT ?alias WHERE {{
  GRAPH <http://energy.ethz.ch/graph/catalog> {{
    ?dataset dcterms:identifier "{dataset_alpha}" .
    ?alias owl:sameAs ?dataset .
  }}
}}""",
    repository="project-alpha",
)
aliases = [row.get("alias") for row in alias_check.get("results", [])]
print(f"  owl:sameAs alias present in Fuseki: {canonical_iri in aliases}")
for a in aliases:
    print(f"    {a}")

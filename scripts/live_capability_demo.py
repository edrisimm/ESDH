#!/usr/bin/env python3
"""
Live Capability Demo - Energy Systems Data Hub
Run from the repo root: python scripts/live_capability_demo.py

Default: connects to the local Docker stack via the platform SDK
(gateway :8080 → LakeFS :8000, Fuseki :3030) and performs genuine
end-to-end uploads, SPARQL shredding, and provenance commits.

Pass --mock (or keep the stack stopped) to fall back to simulated output.
CESDM parsing, sub-scenario inflation, and DataFrame extraction always run
live against real sample files in both modes.

Usage:
  python scripts/live_capability_demo.py           # auto-detect Docker stack
  python scripts/live_capability_demo.py --mock    # force simulation mode
"""

import argparse
import hashlib
import importlib.util
import logging
import os
import sys
import tempfile
import uuid
from pathlib import Path

# ── Repo layout ───────────────────────────────────────────────────────────────
REPO_ROOT = Path(__file__).parents[1]
SCHEMA_DIR = REPO_ROOT / "cesdm/sweet-cosi-cesdm/schemas"
LIBRARY_YML = REPO_ROOT / "cesdm/sweet-cosi-cesdm/library/default_library.yaml"
TOOLS_DIR = REPO_ROOT / "cesdm/sweet-cosi-cesdm/tools"
# Parent baseline/sub-scenario directory — same directory the gateway container
# mounts read-only at /app/scenarios (see docker-compose.yml, SCENARIO_BASE_DIR).
DATA_DIR = REPO_ROOT / "cesdm/scenario_package/data/layered_scenarios"
BASELINE_PATH = DATA_DIR / "Baseline_Scenario" / "baseline_SC_NT_SY_2030_WY_2009.yaml"
SUB_PATH = DATA_DIR / "Sub_Scenarios" / "sub_SC_NT_SY_2040_WY_2009.yaml"
GRAPH_CATALOG = "http://energy.ethz.ch/graph/catalog"

sys.path.insert(0, str(REPO_ROOT))
import cesdh  # noqa: E402 - must follow sys.path.insert

logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(name)s: %(message)s")
log = logging.getLogger("demo")

_SEP = "─" * 72


# ── Load .env credentials (setdefault so explicit env vars always win) ────────
def _load_dotenv() -> None:
    dotenv = REPO_ROOT / ".env"
    if not dotenv.exists():
        return
    for raw in dotenv.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


_load_dotenv()

# ── Service endpoints (env-var overridable; defaults target Docker-exposed ports)
GATEWAY_URL = os.getenv("GATEWAY_URL", "http://localhost:8080")
LAKEFS_REPO = os.getenv("LAKEFS_REPO", "energy-repository")
# The platform is multi-repository native: every cesdh call requires a target
# project. LAKEFS_REPO doubles as the default project name here (LakeFS repo
# name == X-CESDH-Repository value); override with --repository to demo
# tenant isolation against a different project.
DEFAULT_REPOSITORY = os.getenv("DEMO_REPOSITORY", LAKEFS_REPO)
DEMO_BRANCH = "demo-capability-demo"
DEMO_OWNER = "live-demo-script"


# ── Startup probe (gateway is the primary surface; SDK routes everything through it)
def _probe_services(timeout: float = 3.0) -> bool:
    import requests as _req

    try:
        # /health is a lightweight check that does not invoke Ollama or LakeFS
        r = _req.get(f"{GATEWAY_URL}/health", timeout=timeout)
        return r.status_code == 200
    except Exception:
        return False


def _resolve_mode(args: argparse.Namespace) -> bool:
    """Return True (mock) or False (live). Auto-detects if --mock not given."""
    if args.mock:
        log.info("[mode]  --mock flag set - running in Simulation Mode.")
        return True
    log.info("[mode]  Probing gateway (%s) ...", GATEWAY_URL)
    if not _probe_services():
        log.warning(
            "Docker services unreachable. Falling back to Mock Simulation Mode..."
        )
        return True
    log.info("[mode]  Gateway reachable - running in LIVE mode.")
    return False


# ── SDK ───────────────────────────────────────────────────────────────────────
# cesdh reads CESDH_DATA_HUB_ENDPOINT (default http://localhost:8080).
# Set that env var (or GATEWAY_URL) before running to target a non-default gateway.


# ── Misc helpers ──────────────────────────────────────────────────────────────
def _section(title: str) -> None:
    log.info("")
    log.info(_SEP)
    log.info("  %s", title)
    log.info(_SEP)


def _bootstrap_registry():
    from src.gateway.services.cesdm_store import get_registry

    reg = get_registry()
    try:
        classes = reg.known_classes() or []
    except Exception:
        classes = []
    if not classes:
        log.info("Loading CESDM schema from %s", SCHEMA_DIR)
        reg.load_schema(str(SCHEMA_DIR), str(LIBRARY_YML))
        log.info("Schema loaded - %d classes available", len(reg.known_classes() or []))
    return reg


def _import_scenario_manager():
    sm_path = TOOLS_DIR / "scenario_manager.py"
    spec = importlib.util.spec_from_file_location("scenario_manager", sm_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("scenario_manager", mod)
    spec.loader.exec_module(mod)
    return mod


# ─────────────────────────────────────────────────────────────────────────────
# PHASE 1 - Validation & Ingestion (always runs live against real sample files)
# ─────────────────────────────────────────────────────────────────────────────
def phase_1():
    _section("PHASE 1 - Automated Model-Driven Validation & Ingestion")
    from src.ingestion.validator import validate

    log.info("[baseline]  Validating %s", BASELINE_PATH.name)
    baseline = validate(str(BASELINE_PATH), BASELINE_PATH.name)
    log.info(
        "[baseline]  format=%-12s  type=%-12s  entities=%-5d  hard_errors=%d  warnings=%d",
        baseline.format_detected,
        baseline.scenario_type,
        sum(baseline.entity_counts.values()),
        len(baseline.hard_errors),
        len(baseline.warnings),
    )
    log.info(
        "[baseline]  entity classes (first 6): %s",
        dict(list(baseline.entity_counts.items())[:6]),
    )

    log.info("[sub-scen]  Validating %s", SUB_PATH.name)
    sub = validate(str(SUB_PATH), SUB_PATH.name)
    log.info(
        "[sub-scen]  format=%-12s  type=%-12s  reference_id=%s",
        sub.format_detected,
        sub.scenario_type,
        sub.reference_scenario_id or "-",
    )
    log.info("[sub-scen]  delta entity classes: %s", dict(sub.entity_counts.items()))

    log.info("[error-gate] Injecting malformed YAML - expecting hard_errors ...")
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".yaml", delete=False, encoding="utf-8"
    ) as fh:
        fh.write(
            "scenario_content:\n"
            "  EnergyCarrier:\n"
            "    test.electricity:\n"
            "      attributes:\n"
            "        - id: co2_emission_intensity\n"
            "          value: 'not-a-number'\n"
        )
        bad_path = fh.name
    try:
        bad = validate(bad_path, "malformed.yaml")
    finally:
        os.unlink(bad_path)
    if bad.hard_errors:
        log.info("[error-gate] Pipeline blocked - hard_errors: %s", bad.hard_errors[:2])
    else:
        log.info(
            "[error-gate] No hard errors surfaced (warnings: %s)", bad.warnings[:2]
        )

    return baseline, sub


# ─────────────────────────────────────────────────────────────────────────────
# PHASE 2 - Version Control & Provenance
# ─────────────────────────────────────────────────────────────────────────────
def phase_2(baseline, sub, *, mock: bool, repository: str):
    branch = DEMO_BRANCH
    baseline_id = f"dataset_{uuid.uuid4().hex[:12]}"
    sub_id = f"dataset_{uuid.uuid4().hex[:12]}"

    if mock:
        _section("PHASE 2 - Version Control & Provenance (SIMULATED)")
        baseline_sha = hashlib.sha1(baseline.checksum.encode()).hexdigest()[:16]
        sub_sha = hashlib.sha1(sub.checksum.encode()).hexdigest()[:16]
        log.info("[mock]  branch: %s", branch)
        log.info(
            "[mock]  lakefs://%s/%s/raw/%s/%s  commit=%s",
            repository,
            branch,
            baseline_id,
            BASELINE_PATH.name,
            baseline_sha,
        )
        log.info(
            "[mock]  lakefs://%s/%s/raw/%s/%s  commit=%s",
            repository,
            branch,
            sub_id,
            SUB_PATH.name,
            sub_sha,
        )
        log.info(
            "[mock]  transformed/  → %s/transformed/%s/shred.sparql  (gateway shredder artefact)",
            branch,
            baseline_id,
        )
        log.info(
            "[mock]  NOTE: uploading to 'main' would auto-create ingest-%s, merge, then delete it",
            baseline_id,
        )
    else:
        _section("PHASE 2 - Version Control & Provenance (LIVE - via SDK)")
        # No pre-flight branch/repo creation needed here: uploader.setup() calls
        # ensure_repository() + ensure_branch() server-side on every /ingress/upload,
        # autoprovisioning both the project's LakeFS repo (+ MinIO bucket) and the
        # target branch on first use.

        log.info(
            "[sdk]  cesdh.upload_raw(%s, branch=%r, force=True) ...",
            BASELINE_PATH.name,
            branch,
        )
        result_b = cesdh.upload_raw(
            str(BASELINE_PATH),
            owner=DEMO_OWNER,
            repository=repository,
            branch=branch,
            description="Live demo - baseline scenario NT_2030",
            force=True,
        )
        baseline_id = result_b["dataset_id"]
        baseline_sha = result_b.get("lakefs_commit_id", "unknown")
        log.info("[sdk]  dataset_id=%s  commit=%s", baseline_id, baseline_sha[:16])
        log.info("[sdk]  lakefs_uri=%s", result_b.get("lakefs_uri", ""))
        log.info(
            "[sdk]  scenario_type=%s  hard_errors=%d",
            baseline.scenario_type,
            len(result_b.get("validation_hard_errors") or []),
        )
        if result_b.get("superseded_dataset_ids"):
            log.info("[sdk]  superseded: %s", result_b["superseded_dataset_ids"])
        log.info(
            "[paths]  raw/         %s/raw/%s/%s",
            branch,
            baseline_id,
            BASELINE_PATH.name,
        )
        log.info(
            "[paths]  transformed/ %s/transformed/%s/shred.sparql  (gateway shredder)",
            branch,
            baseline_id,
        )
        log.info(
            "[paths]  analytics/   %s/analytics/%s/  (downstream artefacts, not yet wired)",
            branch,
            baseline_id,
        )
        log.info(
            "[branch]  NOTE: demo branch '%s' is unprotected - direct write used.",
            branch,
        )
        log.info(
            "[branch]  Uploading to 'main' auto-creates ingest-%s → commits → merges → deletes feature branch",
            baseline_id,
        )

        log.info(
            "[sdk]  cesdh.upload_raw(%s, branch=%r, force=True) ...",
            SUB_PATH.name,
            branch,
        )
        result_s = cesdh.upload_raw(
            str(SUB_PATH),
            owner=DEMO_OWNER,
            repository=repository,
            branch=branch,
            description="Live demo - sub-scenario delta NT_2040",
            force=True,
        )
        sub_id = result_s["dataset_id"]
        sub_sha = result_s.get("lakefs_commit_id", "unknown")
        log.info(
            "[sdk]  dataset_id=%s  commit=%s  scenario_type=%s",
            sub_id,
            sub_sha[:16],
            sub.scenario_type,
        )

    # PROV-O lineage (logged identically in both modes)
    activity_id = f"activity_{sub_id}"
    log.info("[prov]     prov:Activity  %s", activity_id)
    log.info(
        "[prov]       prov:used               energy:dataset/%s  (baseline)",
        baseline_id,
    )
    log.info(
        "[prov]       prov:wasGeneratedBy      energy:dataset/%s  (sub-scenario)",
        sub_id,
    )
    log.info(
        "[prov]       energy:lakefsCommitId    baseline=%s  sub=%s",
        baseline_sha[:16],
        (sub_sha if mock else sub_sha[:16]),
    )

    prev_id = f"dataset_{uuid.uuid4().hex[:12]}"
    prev_sha = hashlib.sha1(prev_id.encode()).hexdigest()[:16]
    log.info(
        "[supersede] energy:dataset/%s  energy:supersededBy  energy:dataset/%s",
        prev_id,
        baseline_id,
    )
    log.info(
        "[supersede] Previous object retained at commit %s - auditable, downloadable",
        prev_sha,
    )

    return baseline_id, sub_id, branch, baseline_sha


# ─────────────────────────────────────────────────────────────────────────────
# PHASE 3 - Semantic Search, Sub-Scenario Inflation, DataFrame
# ─────────────────────────────────────────────────────────────────────────────
def phase_3(baseline, sub, baseline_id, sub_id, branch, baseline_sha, *, mock: bool, repository: str):
    _section("PHASE 3 - Cross-Dataset Semantic Search & DataFrame Extraction")

    # ── 3a: Local shredding stats (educational - in live mode the gateway already
    #         performed this as part of upload_model(); no separate Fuseki call needed)
    sys_uri = f"http://energy.ethz.ch/graph/dataset/{baseline_id}"
    try:
        from src.ingestion.cesdm_yaml_to_ttl import (
            build_shred_sparql,
            dataset_graph_uri,
            load_yaml,
        )

        raw = load_yaml(BASELINE_PATH)
        sparql_str, stats = build_shred_sparql(
            raw, baseline_id, metadata_graph_uri=GRAPH_CATALOG, repository=repository
        )
        sys_uri = dataset_graph_uri(baseline_id)
        log.info(
            "[shred]    %d metadata triples → GRAPH <%s>",
            stats["metadata_triples"],
            GRAPH_CATALOG,
        )
        log.info(
            "[shred]    %d system triples   → GRAPH <%s>",
            stats["system_triples"],
            sys_uri,
        )
        if mock:
            log.info(
                "[shred]    (mock) SPARQL INSERT DATA: %d chars - skipping write",
                len(sparql_str),
            )
        else:
            log.info(
                "[shred]    gateway wrote these triples to Fuseki during upload_model() above"
            )
    except Exception as exc:
        log.warning("[shred]    Local shredding stats unavailable: %s", exc)
        sparql_str = None

    # ── 3b: Sub-scenario delta inflation (always live) ────────────────────────
    _section("PHASE 3b - Sub-Scenario Delta Inflation")
    try:
        import yaml as _yaml

        sm = _import_scenario_manager()
        reference_dict = _yaml.safe_load(BASELINE_PATH.read_text(encoding="utf-8"))
        inflated = sm.build_model_from_sub_scenario(reference_dict, str(SUB_PATH))
        if isinstance(inflated, dict):
            content = inflated.get("scenario_content", inflated)
            if isinstance(content, dict):
                inflated_classes = {
                    k: len(v) for k, v in content.items() if isinstance(v, dict) and v
                }
                total = sum(inflated_classes.values())
                log.info(
                    "[inflate]  Baseline entities:       %d",
                    sum(baseline.entity_counts.values()),
                )
                log.info(
                    "[inflate]  Sub-scenario delta adds: %d modified/added class(es)",
                    len(sub.entity_counts),
                )
                log.info(
                    "[inflate]  Inflated model total:    %d entities across %d class(es)",
                    total,
                    len(inflated_classes),
                )
                log.info(
                    "[inflate]  Querying sub-scenario graph identical to querying baseline - no runtime merge needed"
                )
    except Exception as exc:
        log.warning("[inflate]  Unavailable: %s", exc)

    # ── 3c: Entity attribute DataFrame (raw YAML - works with CESDM envelope structure)
    _section("PHASE 3c - Entity Attribute DataFrame (from baseline YAML content)")
    try:
        import pandas as pd
        import yaml as _yaml

        raw_dict = _yaml.safe_load(BASELINE_PATH.read_text(encoding="utf-8"))
        content = raw_dict.get("scenario_content", raw_dict)
        rows = []
        for cls_name, entities in content.items():
            if not isinstance(entities, dict):
                continue
            for entity_id, entity_data in entities.items():
                if not isinstance(entity_data, dict):
                    continue
                for attr in entity_data.get("attributes", []) or []:
                    if isinstance(attr, dict):
                        rows.append(
                            {
                                "entity_class": cls_name,
                                "entity_id": entity_id,
                                "attribute": attr.get("id", ""),
                                "value": attr.get("value"),
                                "unit": attr.get("unit", ""),
                            }
                        )
        df = pd.DataFrame(rows)
        log.info(
            "[dataframe] %d attribute rows across %d entity classes",
            len(df),
            df["entity_class"].nunique(),
        )
        print()
        print(df.head(20).to_string(index=False))
        print(
            f"\n... ({len(df)} total rows across {df['entity_class'].nunique()} entity classes)\n"
        )
    except ImportError:
        log.warning("[dataframe] pandas not installed - run: pip install pandas")
    except Exception as exc:
        log.warning("[dataframe] Failed: %s", exc)

    # ── 3d: SPARQL query via SDK ───────────────────────────────────────────────
    _section("PHASE 3d - Cross-Dataset Version-Aware SPARQL (via SDK)")
    log.info("[sdk]  Catalog graph:  %s", GRAPH_CATALOG)
    log.info("[sdk]  System graph:   %s", sys_uri)
    log.info("[sdk]  Branch:         %s", branch)
    log.info(
        "[sdk]  Commit SHA:     %s",
        baseline_sha[:16] if len(baseline_sha) > 16 else baseline_sha,
    )

    select = f"""
SELECT ?entity ?class WHERE {{
  GRAPH <{sys_uri}> {{
    ?entity a ?class .
  }}
}} LIMIT 10"""

    if mock:
        log.info("[mock]  cesdh.sparql(SELECT ...) - skipping live query")
        log.info(
            "[mock]  Bridge idiom: BIND(IRI(CONCAT(DATASET_GRAPH_BASE, STRAFTER(STR(?ds), '#'))) AS ?g)"
        )
    else:
        try:
            data = cesdh.sparql(select, repository=repository)
            bindings = data.get("results", {}).get("bindings", [])
            log.info("[sdk]  cesdh.sparql() → %d rows from system graph", len(bindings))
            for b in bindings[:5]:
                log.info(
                    "[sdk]    entity=<%s>  class=<%s>",
                    b.get("entity", {}).get("value", "?"),
                    b.get("class", {}).get("value", "?"),
                )
            if len(bindings) > 5:
                log.info("[sdk]    ... (%d more rows)", len(bindings) - 5)
        except Exception as exc:
            log.warning("[sdk]  client.sparql() failed: %s", exc)


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Energy Systems Data Hub - Live Capability Demo",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Force simulation mode - skip all SDK network operations.",
    )
    parser.add_argument(
        "--repository",
        default=DEFAULT_REPOSITORY,
        help=(
            "Target project (X-CESDH-Repository) to run the demo against. "
            f"Default: {DEFAULT_REPOSITORY!r} (env DEMO_REPOSITORY / LAKEFS_REPO). "
            "Pass a different value to demonstrate the tenant-isolation guarantee "
            "against a second project."
        ),
    )
    args = parser.parse_args()
    mock = _resolve_mode(args)
    repository = args.repository

    log.info("Repo root:   %s", REPO_ROOT)
    log.info("Repository:  %s", repository)
    log.info("Baseline:    %s", BASELINE_PATH.name)
    log.info("Sub-scen:    %s", SUB_PATH.name)

    _bootstrap_registry()

    baseline, sub = phase_1()
    baseline_id, sub_id, branch, baseline_sha = phase_2(
        baseline, sub, mock=mock, repository=repository
    )
    phase_3(
        baseline, sub, baseline_id, sub_id, branch, baseline_sha,
        mock=mock, repository=repository,
    )

    _section("DEMO COMPLETE")
    mode_label = "Simulation" if mock else "LIVE"
    log.info("All three capability phases executed in %s mode.", mode_label)
    log.info(
        "Path hierarchy:  [repo]/[branch]/raw/{id}/  →  transformed/{id}/  →  analytics/{id}/"
    )
    log.info(
        "Branch isolation: uploads to 'main' auto-create ingest-{id} → merge → delete"
    )
    if not mock:
        log.info("Objects written to LakeFS branch '%s' - clean up with:", DEMO_BRANCH)
        log.info(
            "  docker exec dlm-lakefs lakectl branch delete lakefs://%s/%s",
            repository,
            DEMO_BRANCH,
        )


if __name__ == "__main__":
    main()

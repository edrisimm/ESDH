import hashlib
import json
import logging
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.gateway.services.cesdm_store import Model, get_registry

logger = logging.getLogger(__name__)

KNOWN_CESDM_CLASSES = None  # populated lazily from registry

# Structural fingerprint constants for three-tier ingestion classification.
#   Tier 3 - Scenario Blueprint: YAML files with a scenario envelope or delta markers.
#   Tier 2 - CESDM-Aligned Data: files whose top-level keys match CESDM entity classes
#             or established network topology vocabulary.
#   Tier 1 - Generic Asset: no recognisable CESDM structural pattern; bypass validation.
_SCENARIO_BLUEPRINT_KEYS: frozenset = frozenset(
    {
        "scenario_content",
        "scenario_metadata",
        "added_components",
        "modified_components",
        "deleted_components",
        "reference_scenario_id",
        "reference_scenario",
        "referenceScenario",
    }
)

_NETWORK_TOPOLOGY_KEYS: frozenset = frozenset(
    {
        "nodes",
        "buses",
        "transformers",
        "lines",
        "generators",
        "loads",
        "storage_units",
        "links",
        "carriers",
    }
)

_CESDM_CSV_COLUMN_INDICATORS: frozenset = frozenset(
    {
        "entity_id",
        "entity_class",
        "carrier",
        "unit",
        "value",
        "attribute",
    }
)

# High-signal Tier 3 keys: unambiguous scenario envelope markers that justify Tier 3
# even when present alone.  Delta keys (added_/modified_/deleted_components) are
# lower-signal and require two or more to reach the confidence threshold.
_TIER3_HIGH_SIGNAL_KEYS: frozenset = frozenset(
    {
        "scenario_content",
        "scenario_metadata",
    }
)

# Minimum confidence level (0.0–1.0) required to apply a detected tier.
# Files that score below this threshold on partial structural matches are routed
# to Tier 1 (Generic Asset) with a diagnostic warning instead of a hard error.
_FINGERPRINT_CONFIDENCE_THRESHOLD: float = 0.6


@dataclass
class ValidationResult:
    model: Model
    hard_errors: List[str]
    warnings: List[str]
    entity_counts: Dict[str, int]
    format_detected: str
    checksum: str
    file_size_bytes: int
    # Baseline-first routing guardrail (see _classify_scenario):
    #   "baseline"     - complete CESDM model; the source of truth, shredded directly.
    #   "sub_scenario" - delta blueprint; must be inflated against its parent before
    #                    any semantic information is tracked in Fuseki.
    scenario_type: str = "baseline"
    reference_scenario_id: Optional[str] = None
    ingestion_tier: int = 2  # 1=generic_asset  2=cesdm_data  3=scenario_blueprint


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _detect_format(filename: str) -> str:
    name = filename.lower()
    if name.endswith(".json"):
        return "json"
    if name.endswith((".yaml", ".yml")):
        return "yaml"
    if name.endswith((".h5", ".hdf5")):
        return "hdf5"
    if name.endswith(".csv"):
        return "csv"
    if name.endswith(".zip"):
        return "datapackage"
    return "unknown"


def _categorize_errors(errors: List[str]):
    hard, warnings = [], []
    for e in errors:
        low = e.lower()
        # missing required fields and type errors are hard; everything else is a warning
        if "required" in low and "missing" in low:
            hard.append(e)
        elif "type" in low and ("expected" in low or "invalid" in low):
            hard.append(e)
        else:
            warnings.append(e)
    return hard, warnings


def _entity_counts(model: Model) -> Dict[str, int]:
    return {cls: len(ents) for cls, ents in model.entities.items() if ents}


def _fingerprint_structure(fmt: str, file_path: str) -> Tuple[int, float]:
    """Return ``(candidate_tier, confidence)`` via implicit structural fingerprinting.

    ``candidate_tier`` is the best-matching tier (3 > 2 > 1).
    ``confidence`` is 0.0–1.0; the caller applies a tier only when confidence
    reaches ``_FINGERPRINT_CONFIDENCE_THRESHOLD`` - a partial match (0 < confidence <
    threshold) signals a potential misclassification risk and is downgraded to
    Tier 1 with a diagnostic warning instead of triggering a hard validation error.

    Scoring rules:
    - Tier 3 (YAML only): high-signal keys (``scenario_content``, ``scenario_metadata``)
      → confidence 1.0; delta keys only → confidence = len(delta_matches) / 2, max 1.0.
    - Tier 2: confidence = min(1.0, len(cesdm_key_matches) / 2).
    - Tier 1 (generic): confidence 0.0.
    """
    if fmt == "hdf5":
        return 2, 1.0  # group-name validation always CESDM - unambiguous
    if fmt == "datapackage":
        return 2, 1.0  # exhaustive per-file parsing preserves existing ZIP flow
    if fmt == "unknown":
        return 1, 0.0

    if fmt in ("yaml", "json"):
        try:
            try:
                import yaml as _yaml

                raw = _yaml.safe_load(
                    Path(file_path).read_text(encoding="utf-8", errors="replace")
                )
            except ImportError:
                raw = json.loads(
                    Path(file_path).read_text(encoding="utf-8", errors="replace")
                )
            if not isinstance(raw, dict):
                return 1, 0.0
            top_keys = frozenset(raw.keys())
            # Tier 3 (YAML only): high-signal envelope keys → unambiguous
            if fmt == "yaml" and (top_keys & _TIER3_HIGH_SIGNAL_KEYS):
                return 3, 1.0
            # Tier 3 (YAML only): delta markers alone - need ≥2 for full confidence
            if fmt == "yaml":
                delta_matches = top_keys & (
                    _SCENARIO_BLUEPRINT_KEYS - _TIER3_HIGH_SIGNAL_KEYS
                )
                if delta_matches:
                    return 3, min(1.0, len(delta_matches) / 2)
            # Tier 2: network topology vocabulary + known CESDM entity class names
            known = frozenset(get_registry().known_classes() or [])
            cesdm_matches = (top_keys & _NETWORK_TOPOLOGY_KEYS) | (top_keys & known)
            if cesdm_matches:
                return 2, min(1.0, len(cesdm_matches) / 2)
            return 1, 0.0
        except Exception:
            return 1, 0.0

    if fmt == "csv":
        try:
            first_line = (
                Path(file_path)
                .read_text(encoding="utf-8", errors="replace")
                .split("\n")[0]
            )
            headers = {h.strip().strip('"').lower() for h in first_line.split(",")}
            col_matches = headers & _CESDM_CSV_COLUMN_INDICATORS
            if col_matches:
                return 2, min(1.0, len(col_matches) / 2)
            # Filename is an exact entity class name - unambiguous
            stem = Path(file_path).stem
            known = frozenset(get_registry().known_classes() or [])
            if known and stem in known:
                return 2, 1.0
            return 1, 0.0
        except Exception:
            return 1, 0.0

    return 1, 0.0


def _classify_scenario(file_path: str, fmt: str):
    """Classify a CESDM upload as a full baseline or a delta sub-scenario.

    Baseline scenarios are the platform's source of truth: they carry a complete
    system model and are shredded into Fuseki directly. Sub-scenarios carry only a
    delta (``added_/modified_/deleted_components``) and must be inflated against
    their parent baseline before any semantic information is stored - they are never
    injected raw. Non-YAML formats are complete models by construction, so they are
    always treated as baselines.

    Returns ``(scenario_type, reference_scenario_id)``.
    """
    if fmt != "yaml":
        return "baseline", None
    try:
        from src.ingestion.cesdm_yaml_to_ttl import (
            detect_content_format,
            detect_envelope,
            load_yaml,
        )

        metadata, content = detect_envelope(load_yaml(Path(file_path)))
        if detect_content_format(content) == "delta":
            ref = (
                metadata.get("reference_scenario_id")
                or metadata.get("reference_scenario")
                or metadata.get("referenceScenario")
            )
            return "sub_scenario", (str(ref) if ref else None)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Scenario classification failed for %s; treating as baseline: %s",
            file_path,
            exc,
        )
    return "baseline", None


def _validate_hdf5(path: str, model: Model) -> ValidationResult:
    try:
        import h5py
    except ImportError:
        return ValidationResult(
            model=model,
            hard_errors=["h5py not installed; cannot validate HDF5 files"],
            warnings=[],
            entity_counts={},
            format_detected="hdf5",
            checksum=_sha256(path),
            file_size_bytes=os.path.getsize(path),
        )

    known = get_registry().known_classes()
    counts: Dict[str, int] = {}
    hard_errors: List[str] = []

    with h5py.File(path, "r") as f:
        for top_key in f.keys():
            if known and top_key not in known:
                hard_errors.append(
                    f"HDF5 top-level group '{top_key}' is not a known CESDM class"
                )
            item = f[top_key]
            # Groups contain entity sub-keys; Datasets are flat arrays (count as 1).
            counts[top_key] = len(item.keys()) if isinstance(item, h5py.Group) else 1

    return ValidationResult(
        model=model,
        hard_errors=hard_errors,
        warnings=[],
        entity_counts=counts,
        format_detected="hdf5",
        checksum=_sha256(path),
        file_size_bytes=os.path.getsize(path),
    )


def _validate_zip_contents(
    tmpdir: Path,
    model: Model,
) -> Tuple[List[str], List[str], Dict[str, int], Optional[Tuple[str, Optional[str]]]]:
    """Validate every file in an unpacked ZIP using its native parser.

    Mutates *model* in-place with entities from YAML, JSON, and CSV members.
    Returns ``(hard_errors, warnings, hdf5_entity_counts, scenario_type_override)``.

    Every file type found in the archive is processed independently - HDF5 files
    undergo structural group-name validation and their entity counts are returned
    separately so the caller can merge them with model-derived counts. YAML and JSON
    files are each imported into the shared model. CSV files are collected and
    imported together via the class-wide CSV reader. Unknown file types (README,
    LICENSE, etc.) are silently skipped.
    """
    hard_errors: List[str] = []
    hdf5_counts: Dict[str, int] = {}
    scenario_type_override: Optional[Tuple[str, Optional[str]]] = None

    hdf5_files = sorted(tmpdir.rglob("*.h5")) + sorted(tmpdir.rglob("*.hdf5"))
    yaml_files = sorted(tmpdir.rglob("*.yaml")) + sorted(tmpdir.rglob("*.yml"))
    json_files = [
        f for f in sorted(tmpdir.rglob("*.json")) if f.name != "datapackage.json"
    ]
    csv_files = sorted(tmpdir.rglob("*.csv"))

    # HDF5 - structural validation of every HDF5 member in the archive
    if hdf5_files:
        try:
            import h5py
        except ImportError:
            hard_errors.append(
                "h5py not installed; cannot validate HDF5 files inside ZIP"
            )
        else:
            known = get_registry().known_classes()
            for hf in hdf5_files:
                try:
                    with h5py.File(str(hf), "r") as f:
                        for top_key in f.keys():
                            if known and top_key not in known:
                                hard_errors.append(
                                    f"HDF5 '{hf.name}': "
                                    f"top-level group '{top_key}' is not a known CESDM class"
                                )
                            item = f[top_key]
                            hdf5_counts[top_key] = hdf5_counts.get(top_key, 0) + (
                                len(item.keys()) if isinstance(item, h5py.Group) else 1
                            )
                except Exception as exc:  # noqa: BLE001
                    hard_errors.append(f"Cannot read HDF5 '{hf.name}': {exc}")

    # YAML - import each scenario file into the shared model
    for yf in yaml_files:
        try:
            model.import_yaml(str(yf), strict_unknown=False)
        except Exception as exc:  # noqa: BLE001
            hard_errors.append(f"Cannot import YAML '{yf.name}': {exc}")
    if yaml_files:
        # Classify from the first YAML for sub-scenario detection
        try:
            scenario_type_override = _classify_scenario(str(yaml_files[0]), "yaml")
        except Exception:  # noqa: BLE001
            pass

    # JSON - import each JSON scenario file into the shared model
    for jf in json_files:
        try:
            model.import_json(str(jf), strict_unknown=False)
        except Exception as exc:  # noqa: BLE001
            hard_errors.append(f"Cannot import JSON '{jf.name}': {exc}")

    # CSV - collect all CSV files and import via class-wide reader
    if csv_files:
        csv_tmp = tempfile.mkdtemp()
        try:
            for cf in csv_files:
                shutil.copy(str(cf), os.path.join(csv_tmp, cf.name))
            model.import_csv_by_class_wide(csv_tmp)
        except Exception as exc:  # noqa: BLE001
            hard_errors.append(f"Cannot import CSV files from ZIP: {exc}")
        finally:
            shutil.rmtree(csv_tmp, ignore_errors=True)

    return hard_errors, [], hdf5_counts, scenario_type_override


def validate(
    file_path: str,
    filename: str,
    force_tier: Optional[int] = None,
) -> ValidationResult:
    fmt = _detect_format(filename)
    model = get_registry().new_model()
    checksum = _sha256(file_path)
    size = os.path.getsize(file_path)

    # force_tier=1 (generic) bypasses HDF5 structural validation just like any other format.
    if fmt == "hdf5" and force_tier != 1:
        return _validate_hdf5(file_path, model)

    # Three-tier ingestion routing.  force_tier (1/2/3) bypasses fingerprinting
    # entirely when provided.  Otherwise, structural fingerprinting determines the
    # tier and a confidence score decides whether the match is high enough to apply.
    _partial_match_warning: Optional[str] = None
    if force_tier is not None:
        tier = force_tier
    else:
        candidate_tier, confidence = _fingerprint_structure(fmt, file_path)
        if candidate_tier != 1 and confidence < _FINGERPRINT_CONFIDENCE_THRESHOLD:
            tier = 1
            _partial_match_warning = (
                f"Partial structural match: candidate Tier {candidate_tier} with "
                f"{confidence:.0%} confidence (threshold {_FINGERPRINT_CONFIDENCE_THRESHOLD:.0%}). "
                "Routed to Tier 1 (Generic Asset) to avoid false validation failures. "
                "Override with force_tier='cesdm' or force_tier='scenario' if this file "
                "uses non-standard topology keys that the fingerprinter does not recognise."
            )
        else:
            tier = candidate_tier

    if tier == 1:
        _tier1_warnings: List[str] = (
            [_partial_match_warning]
            if _partial_match_warning
            else [
                "No CESDM structural fingerprint detected; stored as generic asset without schema validation."
            ]
        )
        return ValidationResult(
            model=model,
            hard_errors=[],
            warnings=_tier1_warnings,
            entity_counts={},
            format_detected=fmt,
            checksum=checksum,
            file_size_bytes=size,
            ingestion_tier=1,
        )

    # Populated inside the datapackage branch when the zip contains YAML so that
    # _classify_scenario can run on the extracted file before tmpdir is cleaned up.
    _scenario_type_override: Optional[Tuple[str, Optional[str]]] = None
    # HDF5 structural errors and entity counts aggregated from _validate_zip_contents.
    _zip_hard_extra: List[str] = []
    _zip_counts_extra: Dict[str, int] = {}

    if fmt == "datapackage":
        tmpdir = tempfile.mkdtemp()
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                zf.extractall(tmpdir)
            # Support both flat and nested Frictionless DataPackage layouts.
            candidates = list(Path(tmpdir).rglob("datapackage.json"))
            if candidates:
                model.import_csv_by_class_wide(str(candidates[0].parent))
            else:
                # Generic ZIP - validate every inner file with its native parser.
                _zip_hard_extra, _, _zip_counts_extra, _scenario_type_override = (
                    _validate_zip_contents(Path(tmpdir), model)
                )
        except Exception as exc:
            return ValidationResult(
                model=model,
                hard_errors=[f"Cannot unpack/import Data Package: {exc}"],
                warnings=[],
                entity_counts={},
                format_detected=fmt,
                checksum=checksum,
                file_size_bytes=size,
            )
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    elif fmt == "csv":
        tmpdir = tempfile.mkdtemp()
        try:
            dest = os.path.join(tmpdir, filename)
            shutil.copy(file_path, dest)
            model.import_csv_by_class_wide(tmpdir)
        except Exception as exc:
            return ValidationResult(
                model=model,
                hard_errors=[f"Cannot import CSV: {exc}"],
                warnings=[],
                entity_counts={},
                format_detected=fmt,
                checksum=checksum,
                file_size_bytes=size,
            )
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    elif fmt == "json":
        try:
            model.import_json(file_path, strict_unknown=False)
        except Exception as exc:
            return ValidationResult(
                model=model,
                hard_errors=[f"Cannot import JSON: {exc}"],
                warnings=[],
                entity_counts={},
                format_detected=fmt,
                checksum=checksum,
                file_size_bytes=size,
            )

    elif fmt == "yaml":
        try:
            model.import_yaml(file_path, strict_unknown=False)
        except Exception as exc:
            return ValidationResult(
                model=model,
                hard_errors=[f"Cannot import YAML: {exc}"],
                warnings=[],
                entity_counts={},
                format_detected=fmt,
                checksum=checksum,
                file_size_bytes=size,
            )

    else:
        return ValidationResult(
            model=model,
            hard_errors=[f"Unrecognised format for file '{filename}'"],
            warnings=[],
            entity_counts={},
            format_detected=fmt,
            checksum=checksum,
            file_size_bytes=size,
        )

    raw_errors = model.validate()
    hard, warnings = _categorize_errors(raw_errors)

    # Prepend any HDF5 structural errors collected from the ZIP branch.
    hard = _zip_hard_extra + hard

    # Merge entity counts: YAML/JSON/CSV model entities + HDF5 structural counts.
    counts = _entity_counts(model)
    for cls, cnt in _zip_counts_extra.items():
        counts[cls] = counts.get(cls, 0) + cnt

    # Scenario classification applies only to Tier 3 (Scenario Blueprint) files.
    # ZIP-embedded YAML overrides are honoured regardless of the outer tier.
    if _scenario_type_override is not None:
        scenario_type, reference_scenario_id = _scenario_type_override
    elif tier == 3:
        scenario_type, reference_scenario_id = _classify_scenario(file_path, fmt)
    else:
        # Tier 2 CESDM-aligned data files are complete models by construction.
        scenario_type, reference_scenario_id = "baseline", None

    return ValidationResult(
        model=model,
        hard_errors=hard,
        warnings=warnings,
        entity_counts=counts,
        format_detected=fmt,
        checksum=checksum,
        file_size_bytes=size,
        scenario_type=scenario_type,
        reference_scenario_id=reference_scenario_id,
        ingestion_tier=tier,
    )

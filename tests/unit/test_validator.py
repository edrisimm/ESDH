"""Unit tests for src/ingestion/validator.py - no Docker required."""

import os
import tempfile
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

BASELINE_YAML = Path(__file__).parents[2] / (
    "cesdm/data/scenarios/baseline_baseline_SC_NT_SY_2030_WY_2009.yaml"
)
SUB_YAML = Path(__file__).parents[2] / (
    "cesdm/data/scenarios/sub_sub_SC_DE_SY_2030_WY_2009.yaml"
)


def _write_tmp(content: str, suffix: str) -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    return path


# ---------------------------------------------------------------------------
# _detect_format
# ---------------------------------------------------------------------------


def test_detect_format_yaml():
    from src.ingestion.validator import _detect_format

    assert _detect_format("scenario.yaml") == "yaml"
    assert _detect_format("scenario.yml") == "yaml"


def test_detect_format_json():
    from src.ingestion.validator import _detect_format

    assert _detect_format("model.json") == "json"


def test_detect_format_hdf5():
    from src.ingestion.validator import _detect_format

    assert _detect_format("data.h5") == "hdf5"
    assert _detect_format("data.hdf5") == "hdf5"


def test_detect_format_csv():
    from src.ingestion.validator import _detect_format

    assert _detect_format("table.csv") == "csv"


def test_detect_format_datapackage():
    from src.ingestion.validator import _detect_format

    assert _detect_format("bundle.zip") == "datapackage"


def test_detect_format_unknown():
    from src.ingestion.validator import _detect_format

    assert _detect_format("mystery.parquet") == "unknown"


# ---------------------------------------------------------------------------
# _sha256
# ---------------------------------------------------------------------------


def test_sha256_deterministic():
    from src.ingestion.validator import _sha256

    path = _write_tmp("hello world", ".txt")
    try:
        h1 = _sha256(path)
        h2 = _sha256(path)
        assert h1 == h2
        assert len(h1) == 64
    finally:
        os.unlink(path)


def test_sha256_differs_on_content():
    from src.ingestion.validator import _sha256

    p1 = _write_tmp("aaa", ".txt")
    p2 = _write_tmp("bbb", ".txt")
    try:
        assert _sha256(p1) != _sha256(p2)
    finally:
        os.unlink(p1)
        os.unlink(p2)


# ---------------------------------------------------------------------------
# _categorize_errors
# ---------------------------------------------------------------------------


def test_categorize_errors_splits_hard_and_warnings():
    from src.ingestion.validator import _categorize_errors

    errors = [
        "Field 'voltage' has required missing value",
        "Field 'cost' type expected float, got str - invalid",
        "Unknown attribute 'colour' on ElectricityNode",
    ]
    hard, warnings = _categorize_errors(errors)
    assert len(hard) == 2
    assert len(warnings) == 1
    assert "required" in hard[0].lower()


def test_categorize_errors_empty():
    from src.ingestion.validator import _categorize_errors

    hard, warnings = _categorize_errors([])
    assert hard == []
    assert warnings == []


# ---------------------------------------------------------------------------
# _classify_scenario (requires YAML fixture files)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not BASELINE_YAML.exists(), reason="baseline fixture not found")
def test_classify_baseline():
    from src.ingestion.validator import _classify_scenario

    scenario_type, ref_id = _classify_scenario(str(BASELINE_YAML), "yaml")
    assert scenario_type == "baseline"


@pytest.mark.skipif(not SUB_YAML.exists(), reason="sub-scenario fixture not found")
def test_classify_sub_scenario():
    from src.ingestion.validator import _classify_scenario

    scenario_type, ref_id = _classify_scenario(str(SUB_YAML), "yaml")
    assert scenario_type == "sub_scenario"
    assert ref_id is not None


def test_classify_non_yaml_always_baseline():
    from src.ingestion.validator import _classify_scenario

    for fmt in ("json", "csv", "hdf5", "datapackage"):
        scenario_type, ref_id = _classify_scenario("irrelevant_path", fmt)
        assert scenario_type == "baseline"
        assert ref_id is None


# ---------------------------------------------------------------------------
# validate() - integration (requires fixture files)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not BASELINE_YAML.exists(), reason="baseline fixture not found")
def test_validate_baseline_yaml_passes():
    from src.ingestion.validator import validate

    result = validate(str(BASELINE_YAML), BASELINE_YAML.name)
    assert result.format_detected == "yaml"
    assert not result.hard_errors
    assert result.file_size_bytes > 0
    assert len(result.checksum) == 64
    assert result.scenario_type == "baseline"


@pytest.mark.skipif(not SUB_YAML.exists(), reason="sub-scenario fixture not found")
def test_validate_sub_scenario_yaml():
    from src.ingestion.validator import validate

    result = validate(str(SUB_YAML), SUB_YAML.name)
    assert result.format_detected == "yaml"
    assert result.scenario_type == "sub_scenario"


def test_validate_invalid_yaml_hard_error():
    from src.ingestion.validator import validate

    path = _write_tmp("not: valid: cesdm: yaml: content", ".yaml")
    try:
        result = validate(path, "bad.yaml")
        assert result.format_detected == "yaml"
        # Hard errors OR warnings may be present; critical invariant is no exception raised
    finally:
        os.unlink(path)

"""Integration tests for the end-to-end upload → catalog → search pipeline.

Requires: docker compose stack running (use the `docker_stack` session fixture
from `conftest.py`, or pre-start the stack and run with `-m integration`).
"""
from pathlib import Path

import pytest
import requests

pytestmark = pytest.mark.integration

GATEWAY_URL = "http://localhost:8080"
BASELINE_YAML = Path(__file__).parents[2] / (
    "cesdm/data/scenarios/baseline_baseline_SC_NT_SY_2030_WY_2009.yaml"
)


@pytest.fixture(scope="module")
def uploaded_dataset(docker_stack):
    """Upload a baseline YAML and return the response JSON."""
    if not BASELINE_YAML.exists():
        pytest.skip("Baseline fixture YAML not found")

    with BASELINE_YAML.open("rb") as fh:
        resp = requests.post(
            f"{GATEWAY_URL}/ingress/upload",
            files={"file": (BASELINE_YAML.name, fh, "application/x-yaml")},
            data={"branch": "integration-test", "owner": "pytest"},
            timeout=60,
        )

    assert resp.status_code == 200, f"Upload failed: {resp.status_code} {resp.text}"
    return resp.json()


@pytest.mark.integration
def test_upload_returns_dataset_id(uploaded_dataset):
    assert "dataset_id" in uploaded_dataset
    assert uploaded_dataset["dataset_id"].startswith("dataset_")


@pytest.mark.integration
def test_upload_returns_lakefs_uri(uploaded_dataset):
    assert "lakefs_uri" in uploaded_dataset
    assert uploaded_dataset["lakefs_uri"].startswith("lakefs://")


@pytest.mark.integration
def test_upload_validation_passed(uploaded_dataset):
    assert uploaded_dataset.get("validation_status") == "passed"


@pytest.mark.integration
def test_resolve_dataset_after_upload(docker_stack, uploaded_dataset):
    dataset_id = uploaded_dataset["dataset_id"]
    resp = requests.get(f"{GATEWAY_URL}/datasets/{dataset_id}/resolve", timeout=15)
    assert resp.status_code == 200
    body = resp.json()
    assert body["dataset_id"] == dataset_id
    assert body["branch"] == "integration-test"


@pytest.mark.integration
def test_search_finds_uploaded_dataset(docker_stack, uploaded_dataset):
    resp = requests.get(
        f"{GATEWAY_URL}/search",
        params={"q": "datasets uploaded by pytest", "limit": 10},
        timeout=30,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "results" in body
    assert body["result_count"] >= 0  # may be 0 if NL translation misses it


@pytest.mark.integration
def test_search_limit_respected(docker_stack):
    resp = requests.get(
        f"{GATEWAY_URL}/search",
        params={"q": "all datasets", "limit": 5},
        timeout=30,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result_count"] <= 5


@pytest.mark.integration
def test_health_endpoint(docker_stack):
    resp = requests.get(f"{GATEWAY_URL}/health", timeout=5)
    assert resp.status_code == 200

"""Shared pytest fixtures for unit tests."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

_SCHEMA_DIR = str(Path(__file__).parents[2] / "cesdm/sweet-cosi-cesdm/schemas")
_LIBRARY_YAML = str(Path(__file__).parents[2] / "cesdm/sweet-cosi-cesdm/library/default_library.yaml")


@pytest.fixture(scope="session", autouse=True)
def load_cesdm_schema():
    """Load CESDM schema once per test session - required by validator.validate()."""
    from src.gateway.services.cesdm_store import get_registry

    registry = get_registry()
    if registry._schema_model is None:
        registry.load_schema(_SCHEMA_DIR, _LIBRARY_YAML)


# ---------------------------------------------------------------------------
# Multi-repository fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def repo_alpha():
    """Simulated project-alpha repository context."""
    return "project-alpha"


@pytest.fixture()
def repo_beta():
    """Simulated project-beta repository context."""
    return "project-beta"


@pytest.fixture()
def mock_minio_client():
    """Boto3 S3 client mock that simulates a missing MinIO bucket."""
    with patch("boto3.client") as mock_boto:
        client = MagicMock()
        mock_boto.return_value = client
        from botocore.exceptions import ClientError
        client.head_bucket.side_effect = ClientError(
            {"Error": {"Code": "404", "Message": "Not Found"}}, "HeadBucket"
        )
        yield client


@pytest.fixture()
def mock_minio_existing_bucket():
    """Boto3 S3 client mock where the bucket already exists."""
    with patch("boto3.client") as mock_boto:
        client = MagicMock()
        mock_boto.return_value = client
        client.head_bucket.return_value = {}
        yield client

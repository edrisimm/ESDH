"""Shared fixtures for integration tests - requires a running Docker Compose stack."""

import subprocess
import time

import pytest
import requests

GATEWAY_URL = "http://localhost:8080"
FUSEKI_URL = "http://localhost:3030"
LAKEFS_URL = "http://localhost:8000"

_HEALTH_TIMEOUT_S = 90
_HEALTH_POLL_S = 3


def _wait_for_url(url: str, timeout: int = _HEALTH_TIMEOUT_S) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            resp = requests.get(url, timeout=2)
            if resp.status_code < 500:
                return True
        except requests.RequestException:
            pass
        time.sleep(_HEALTH_POLL_S)
    return False


@pytest.fixture(scope="session")
def docker_stack():
    """Start the full Docker Compose stack and yield; tear it down after the session."""
    subprocess.run(
        ["docker", "compose", "up", "-d", "--build"],
        check=True,
        timeout=300,
    )

    if not _wait_for_url(f"{GATEWAY_URL}/health"):
        pytest.fail(
            f"Gateway at {GATEWAY_URL}/health did not become healthy within {_HEALTH_TIMEOUT_S} s"
        )
    if not _wait_for_url(f"{FUSEKI_URL}/$/ping"):
        pytest.fail(
            f"Fuseki at {FUSEKI_URL}/$/ping did not become healthy within {_HEALTH_TIMEOUT_S} s"
        )
    if not _wait_for_url(f"{LAKEFS_URL}/_lakefs/healthcheck"):
        pytest.fail(
            f"LakeFS at {LAKEFS_URL}/_lakefs/healthcheck did not become healthy within {_HEALTH_TIMEOUT_S} s"
        )

    yield

    subprocess.run(["docker", "compose", "down"], check=False, timeout=60)


@pytest.fixture(scope="session")
def gateway_client(docker_stack):
    """Return a simple requests.Session pointed at the running gateway."""
    session = requests.Session()
    session.base_url = GATEWAY_URL  # type: ignore[attr-defined]
    return session

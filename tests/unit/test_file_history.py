"""Unit tests for EnergyDLMClient.get_file_branches_history.

All LakeFS and Fuseki I/O is mocked — no running stack required.
Patches requests.get and requests.post individually (not the whole module)
so that requests.HTTPError remains the real exception class inside client.py.
"""
import pytest
from unittest.mock import MagicMock, patch

from src.sdk.client import CesDHQueryError, EnergyDLMClient

_GATEWAY = "http://localhost:8080"
_LAKEFS = "http://localhost:8000"
_REPO = "energy-repository"
_COLUMNS = ["branch", "path", "owner", "checksum", "size_bytes", "last_modified"]


@pytest.fixture
def client():
    return EnergyDLMClient(
        gateway_url=_GATEWAY,
        lakefs_url=_LAKEFS,
        lakefs_access_key="test-key",
        lakefs_secret_key="test-secret",
        repository=_REPO,
    )


def _ok(json_data):
    m = MagicMock()
    m.status_code = 200
    m.json.return_value = json_data
    m.raise_for_status = MagicMock()
    return m


def _not_found():
    m = MagicMock()
    m.status_code = 404
    m.raise_for_status = MagicMock()
    return m


def _stat(path, checksum, size, mtime, owner=None):
    return {
        "path": path,
        "checksum": checksum,
        "size_bytes": size,
        "mtime": mtime,
        "metadata": {"owner": owner} if owner else {},
    }


def _make_get_router(branches, stats_by_branch, commits_by_branch=None):
    """Build a side_effect callable for requests.get covering all URL patterns."""
    commits_by_branch = commits_by_branch or {}

    def _route(url, **kwargs):
        if "catalog/branches" in url:
            return _ok(branches)
        for branch, stat in stats_by_branch.items():
            if f"/refs/{branch}/objects/stat" in url:
                return _ok(stat) if stat is not None else _not_found()
        for branch, committer in commits_by_branch.items():
            if f"/refs/{branch}/commits" in url:
                return _ok({"results": [{"committer": committer}]})
        return _ok({})

    return _route


class TestGetFileBranchesHistoryColumns:
    """Verify the exact output schema on a successful multi-branch match."""

    FILE = "raw/dataset_abc123/model.yaml"

    def test_returns_correct_columns(self, client):
        branches = [{"branch": "main"}, {"branch": "feature/CH_2040"}]
        stats = {
            "main": _stat(self.FILE, "aaa111", 1024, 1_700_000_000, owner="FEN-team"),
            "feature/CH_2040": _stat(self.FILE, "bbb222", 2048, 1_700_001_000, owner="alice"),
        }
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)), \
             patch("src.sdk.client.requests.post", return_value=_ok({"results": []})):
            df = client.get_file_branches_history(self.FILE, include_superseded=False)

        assert list(df.columns) == _COLUMNS

    def test_both_branches_present(self, client):
        branches = [{"branch": "main"}, {"branch": "feature/CH_2040"}]
        stats = {
            "main": _stat(self.FILE, "aaa111", 1024, 1_700_000_000, owner="FEN-team"),
            "feature/CH_2040": _stat(self.FILE, "bbb222", 2048, 1_700_001_000, owner="alice"),
        }
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)), \
             patch("src.sdk.client.requests.post", return_value=_ok({"results": []})):
            df = client.get_file_branches_history(self.FILE, include_superseded=False)

        assert set(df["branch"].tolist()) == {"main", "feature/CH_2040"}
        assert len(df) == 2

    def test_sorted_newest_first(self, client):
        branches = [{"branch": "main"}, {"branch": "archive"}]
        stats = {
            "main": _stat(self.FILE, "new", 100, 1_700_002_000, owner="alice"),
            "archive": _stat(self.FILE, "old", 100, 1_700_000_000, owner="alice"),
        }
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)), \
             patch("src.sdk.client.requests.post", return_value=_ok({"results": []})):
            df = client.get_file_branches_history(self.FILE)

        assert df.iloc[0]["branch"] == "main"
        assert df.iloc[1]["branch"] == "archive"

    def test_owner_falls_back_to_committer(self, client):
        branches = [{"branch": "main"}]
        stats = {"main": _stat(self.FILE, "ccc", 512, 1_700_000_000)}  # no owner in metadata
        with patch("src.sdk.client.requests.get",
                   side_effect=_make_get_router(branches, stats,
                                                commits_by_branch={"main": "SPARQL-pipeline"})), \
             patch("src.sdk.client.requests.post", return_value=_ok({"results": []})):
            df = client.get_file_branches_history(self.FILE)

        assert df.iloc[0]["owner"] == "SPARQL-pipeline"


class TestGetFileBranchesHistoryMissing:
    """Verify the empty-DataFrame contract when the path is absent everywhere."""

    FILE = "raw/does_not_exist/model.yaml"

    def test_empty_dataframe_on_no_match(self, client):
        branches = [{"branch": "main"}, {"branch": "dev"}]
        stats = {"main": None, "dev": None}
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)):
            df = client.get_file_branches_history(self.FILE)

        assert list(df.columns) == _COLUMNS
        assert len(df) == 0

    def test_empty_dataframe_on_no_branches(self, client):
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router([], {})):
            df = client.get_file_branches_history(self.FILE)

        assert list(df.columns) == _COLUMNS
        assert len(df) == 0


class TestGetFileBranchesHistorySuperseded:
    """Verify the energy:supersededBy lifecycle filter."""

    def test_superseded_rows_dropped_by_default(self, client):
        FILE = "raw/dataset_old/model.yaml"
        branches = [{"branch": "main"}, {"branch": "archive"}]
        stats = {
            "main": None,
            "archive": _stat(FILE, "ddd", 100, 1_700_001_000, owner="bob"),
        }
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)), \
             patch("src.sdk.client.requests.post",
                   return_value=_ok({"results": [{"datasetId": "dataset_old"}]})):
            df = client.get_file_branches_history(FILE, include_superseded=False)

        assert len(df) == 0
        assert list(df.columns) == _COLUMNS

    def test_superseded_rows_kept_when_flag_set(self, client):
        FILE = "raw/dataset_old/model.yaml"
        branches = [{"branch": "archive"}]
        stats = {"archive": _stat(FILE, "ddd", 100, 1_700_001_000, owner="bob")}
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)) as mock_get, \
             patch("src.sdk.client.requests.post") as mock_post:
            df = client.get_file_branches_history(FILE, include_superseded=True)

        # SPARQL must NOT be called when bypassing the filter
        mock_post.assert_not_called()
        assert len(df) == 1
        assert df.iloc[0]["branch"] == "archive"

    def test_partial_supersession_keeps_live_rows(self, client):
        branches = [{"branch": "live"}, {"branch": "archive"}]
        stats = {
            "live": _stat("raw/dataset_new/model.yaml", "new", 100, 1_700_002_000, owner="alice"),
            "archive": _stat("raw/dataset_old/model.yaml", "old", 100, 1_700_000_000, owner="alice"),
        }
        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)), \
             patch("src.sdk.client.requests.post",
                   return_value=_ok({"results": [{"datasetId": "dataset_old"}]})):
            df = client.get_file_branches_history(
                "raw/dataset_new/model.yaml", include_superseded=False
            )

        assert "live" in df["branch"].tolist()
        assert "archive" not in df["branch"].tolist()


class TestGetFileBranchesHistoryErrors:
    """Verify error propagation and graceful degradation."""

    def test_raises_query_error_on_branch_scan_failure(self, client):
        from requests import HTTPError

        fail = MagicMock()
        fail.raise_for_status.side_effect = HTTPError("503")
        fail.status_code = 503

        with patch("src.sdk.client.requests.get", return_value=fail):
            with pytest.raises(CesDHQueryError, match="branch scan failed"):
                client.get_file_branches_history("raw/any/path.yaml")

    def test_fuseki_failure_returns_unfiltered(self, client):
        from requests import HTTPError

        FILE = "raw/dataset_abc/model.yaml"
        branches = [{"branch": "main"}]
        stats = {"main": _stat(FILE, "eee", 200, 1_700_000_000, owner="alice")}
        fail = MagicMock()
        fail.raise_for_status.side_effect = HTTPError("503")

        with patch("src.sdk.client.requests.get", side_effect=_make_get_router(branches, stats)), \
             patch("src.sdk.client.requests.post", return_value=fail):
            df = client.get_file_branches_history(FILE, include_superseded=False)

        # Fuseki failure is non-fatal for the filter step — row is preserved
        assert len(df) == 1

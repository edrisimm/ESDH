"""Unit tests for EnergyDLMClient.get_branch_changes.

Mocks requests.post individually so requests.HTTPError stays the real class.
The implementation queries Fuseki via self.sparql(); no running stack required.
"""
import pytest
from unittest.mock import MagicMock, patch

from src.sdk.client import CesDHQueryError, EnergyDLMClient

_GATEWAY = "http://localhost:8080"
_REPO = "energy-repository"
_COLUMNS = ["path", "type", "size_bytes", "last_modified"]
_BRANCH = "feature/CH_2040"
_LAKEFS_PREFIX = f"lakefs://{_REPO}/{_BRANCH}/"


@pytest.fixture
def client():
    return EnergyDLMClient(gateway_url=_GATEWAY, repository=_REPO)


def _ok(json_data):
    m = MagicMock()
    m.status_code = 200
    m.json.return_value = json_data
    m.raise_for_status = MagicMock()
    return m


def _sparql_results(rows):
    """Wrap a list of dicts in the gateway SPARQL response envelope."""
    return {"results": rows}


def _dataset_row(filename, dataset_id="dataset_abc123", size="2048",
                 issued="2026-06-24T08:46:31Z", branch=_BRANCH):
    return {
        "storedIn": f"lakefs://{_REPO}/{branch}/raw/{dataset_id}/{filename}",
        "fileSize": size,
        "issued": issued,
    }


class TestGetBranchChangesEmptyDiff:
    """Verify the empty-DataFrame contract when no active datasets exist."""

    def test_empty_results_returns_correct_schema(self, client):
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([]))):
            df = client.get_branch_changes(_BRANCH, base="main")

        assert list(df.columns) == _COLUMNS
        assert len(df) == 0

    def test_empty_schema_matches_populated(self, client):
        """Column order is consistent regardless of result count."""
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([]))):
            empty = client.get_branch_changes("feature/empty", base="main")

        row = _dataset_row("model.yaml", branch="feature/populated")
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([row]))):
            populated = client.get_branch_changes("feature/populated", base="main")

        assert list(empty.columns) == list(populated.columns)


class TestGetBranchChangesPopulated:
    """Verify column values from a Fuseki catalog result set."""

    def test_correct_columns_returned(self, client):
        rows = [
            _dataset_row("model.yaml", "dataset_aaa"),
            _dataset_row("data.csv", "dataset_bbb"),
        ]
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results(rows))):
            df = client.get_branch_changes(_BRANCH)

        assert list(df.columns) == _COLUMNS
        assert len(df) == 2

    def test_type_is_always_added(self, client):
        """All catalog results represent files added to this branch."""
        rows = [
            _dataset_row("model.yaml", "dataset_aaa"),
            _dataset_row("data.csv", "dataset_bbb"),
        ]
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results(rows))):
            df = client.get_branch_changes(_BRANCH)

        assert list(df["type"].unique()) == ["added"]

    def test_path_strips_lakefs_prefix(self, client):
        """LakeFS URI prefix is stripped to give the relative object path."""
        row = _dataset_row("profile_data.h5", "dataset_ccc")
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([row]))):
            df = client.get_branch_changes(_BRANCH)

        assert df.iloc[0]["path"] == "raw/dataset_ccc/profile_data.h5"

    def test_path_falls_back_to_full_uri_on_prefix_mismatch(self, client):
        """If storedIn doesn't match the expected branch prefix, use full URI."""
        row = {
            "storedIn": "lakefs://energy-repository/other-branch/raw/dataset_x/f.yaml",
            "fileSize": "100",
            "issued": "2026-06-24T08:00:00Z",
        }
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([row]))):
            df = client.get_branch_changes(_BRANCH)

        assert df.iloc[0]["path"].startswith("lakefs://")

    def test_size_bytes_parsed_as_int(self, client):
        row = _dataset_row("model.yaml", "dataset_aaa", size="98765")
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([row]))):
            df = client.get_branch_changes(_BRANCH)

        assert df.iloc[0]["size_bytes"] == 98765

    def test_none_file_size_produces_none_size_bytes(self, client):
        row = _dataset_row("model.yaml", "dataset_aaa")
        row["fileSize"] = None
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([row]))):
            df = client.get_branch_changes(_BRANCH)

        assert df.iloc[0]["size_bytes"] is None

    def test_last_modified_is_iso_issued_timestamp(self, client):
        issued = "2026-06-24T08:46:31Z"
        row = _dataset_row("model.yaml", "dataset_aaa", issued=issued)
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([row]))):
            df = client.get_branch_changes(_BRANCH)

        assert df.iloc[0]["last_modified"] == issued


class TestGetBranchChangesErrors:
    """Verify error propagation on Fuseki/gateway API failures."""

    def test_raises_query_error_on_http_failure(self, client):
        from requests import HTTPError

        fail = MagicMock()
        fail.raise_for_status.side_effect = HTTPError("503 Service Unavailable")
        fail.status_code = 503

        with patch("src.sdk.client.requests.post", return_value=fail):
            with pytest.raises(CesDHQueryError, match="get_branch_changes"):
                client.get_branch_changes("nonexistent-branch")

    def test_error_message_includes_branch_name(self, client):
        from requests import HTTPError

        fail = MagicMock()
        fail.raise_for_status.side_effect = HTTPError("403 Forbidden")
        fail.status_code = 403

        with patch("src.sdk.client.requests.post", return_value=fail):
            with pytest.raises(CesDHQueryError, match="feature/test"):
                client.get_branch_changes("feature/test", base="main")

    def test_base_parameter_does_not_affect_result(self, client):
        """base is accepted for API compatibility but not used in the query."""
        row = _dataset_row("model.yaml")
        with patch("src.sdk.client.requests.post",
                   return_value=_ok(_sparql_results([row]))):
            df_main = client.get_branch_changes(_BRANCH, base="main")
            df_other = client.get_branch_changes(_BRANCH, base="some-other-branch")

        assert list(df_main.columns) == list(df_other.columns)

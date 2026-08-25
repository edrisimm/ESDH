"""Unit tests for relate_data_to_scenarios SDK method — no Docker required."""

import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from src.sdk.client import EnergyDLMClient


_CLIENT = EnergyDLMClient(gateway_url="http://testhost:8080", repository="project-alpha")


def _mock_post(status_code=200, payload=None):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.json.return_value = payload or {"linked": True, "scenario_count": 1}
    resp.raise_for_status = MagicMock()
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.HTTPError(response=resp)
    return resp


# ---------------------------------------------------------------------------
# relate_data_to_scenarios — payload structure
# ---------------------------------------------------------------------------


def test_relate_single_string_id_sends_list():
    with patch("requests.post", return_value=_mock_post()) as mock:
        _CLIENT.relate_data_to_scenarios("dataset_abc", "scenario_X")
    call_kwargs = mock.call_args
    body = call_kwargs.kwargs.get("json") or call_kwargs.args[1] if len(call_kwargs.args) > 1 else call_kwargs.kwargs["json"]
    assert body["scenario_ids"] == ["scenario_X"]


def test_relate_list_of_ids_sends_all():
    ids = ["sc_2030", "sc_2035", "sc_2040"]
    with patch("requests.post", return_value=_mock_post(payload={"linked": True, "scenario_count": 3})) as mock:
        result = _CLIENT.relate_data_to_scenarios("dataset_abc", ids)
    call_kwargs = mock.call_args
    body = call_kwargs.kwargs["json"]
    assert body["scenario_ids"] == ids
    assert result is True


def test_relate_calls_correct_endpoint():
    with patch("requests.post", return_value=_mock_post()) as mock:
        _CLIENT.relate_data_to_scenarios("dataset_xyz123", ["sc_A"])
    url = mock.call_args.args[0] if mock.call_args.args else mock.call_args.kwargs["url"]
    # Accept both positional and keyword url argument
    if not url:
        url = mock.call_args[0][0]
    assert "dataset_xyz123" in url
    assert "/scenarios" in url


def test_relate_returns_true_on_success():
    with patch("requests.post", return_value=_mock_post(payload={"linked": True, "scenario_count": 2})):
        result = _CLIENT.relate_data_to_scenarios("dataset_abc", ["sc_A", "sc_B"])
    assert result is True


def test_relate_raises_on_http_error():
    with patch("requests.post", return_value=_mock_post(status_code=503)):
        with pytest.raises(requests.HTTPError):
            _CLIENT.relate_data_to_scenarios("dataset_abc", ["sc_A"])


# ---------------------------------------------------------------------------
# relate_data_to_scenarios — triple count assertions via rdf_builder
# ---------------------------------------------------------------------------


def test_multiple_scenario_ids_each_produce_distinct_triples():
    """Verify that three scenario IDs produce three energy:belongsToScenario triples."""
    from src.gateway.services.rdf_builder import build_dataset_sparql

    sparql = build_dataset_sparql(
        dataset_id="dataset_shared_profile",
        filename="profile_data.h5",
        owner="FEN-team",
        version="1.0",
        branch="test_branch",
        description="Shared HDF5 profile",
        lakefs_uri="lakefs://energy-repository/test_branch/raw/dataset_shared_profile/profile_data.h5",
        commit_sha="deadbeef",
        fmt="hdf5",
        file_size=204800,
        checksum="cafebabe" * 8,
        validation_status="passed",
        validation_warning_count=0,
        entity_counts={},
        ingested_at="2026-06-25T08:00:00Z",
        repository="project-alpha",
        scenario_ids=["sc_baseline_2030", "sc_variant_2030", "sc_baseline_2035"],
    )
    assert sparql.count("energy:belongsToScenario") == 3
    assert "scenario_sc_baseline_2030" in sparql
    assert "scenario_sc_variant_2030" in sparql
    assert "scenario_sc_baseline_2035" in sparql


def test_single_scenario_id_produces_exactly_one_triple():
    from src.gateway.services.rdf_builder import build_dataset_sparql

    sparql = build_dataset_sparql(
        dataset_id="dataset_one",
        filename="data.yaml",
        owner="alice",
        version="1.0",
        branch="main",
        description="",
        lakefs_uri="lakefs://energy-repository/main/raw/dataset_one/data.yaml",
        commit_sha="abc",
        fmt="yaml",
        file_size=512,
        checksum="a" * 64,
        validation_status="passed",
        validation_warning_count=0,
        entity_counts={},
        ingested_at="2026-06-25T08:00:00Z",
        repository="project-alpha",
        scenario_ids=["sc_single"],
    )
    assert sparql.count("energy:belongsToScenario") == 1


# ---------------------------------------------------------------------------
# Retroactive binding — build_scenario_bind_sparql (gateway SPARQL helper)
# ---------------------------------------------------------------------------
# These tests exercise the exact UPDATE string sent to Fuseki for post-upload
# retroactive binding, independent of the HTTP layer.


def test_retroactive_two_scenario_ids_write_exactly_two_triples():
    """Core retroactive binding contract: two IDs → two distinct triples."""
    from src.gateway.services.rdf_builder import build_scenario_bind_sparql

    existing_dataset = "dataset_abc123def456"
    sparql = build_scenario_bind_sparql(
        existing_dataset, ["SC_CH_2040_highRE", "SC_CH_2040_lowRE"]
    )
    assert sparql.count("energy:belongsToScenario") == 2
    assert "scenario_SC_CH_2040_highRE" in sparql
    assert "scenario_SC_CH_2040_lowRE" in sparql
    assert existing_dataset in sparql
    assert "INSERT DATA" in sparql


def test_retroactive_binding_is_insert_data_not_delete():
    """Retroactive update must never carry DELETE — only additive INSERT DATA."""
    from src.gateway.services.rdf_builder import build_scenario_bind_sparql

    sparql = build_scenario_bind_sparql("dataset_xyz", ["sc_A", "sc_B"])
    assert "DELETE" not in sparql.upper().replace("INSERT DATA", "")
    assert "GRAPH <http://energy.ethz.ch/graph/catalog>" in sparql


def test_retroactive_binding_empty_ids_raises():
    """Empty scenario_ids must raise ValueError, not silently write a broken triple."""
    from src.gateway.services.rdf_builder import build_scenario_bind_sparql

    with pytest.raises(ValueError, match="non-empty"):
        build_scenario_bind_sparql("dataset_abc", [])


def test_retroactive_binding_blank_ids_filtered_raises():
    from src.gateway.services.rdf_builder import build_scenario_bind_sparql

    with pytest.raises(ValueError):
        build_scenario_bind_sparql("dataset_abc", ["", "   "])


# ---------------------------------------------------------------------------
# unlink_data_from_scenario — SPARQL DELETE DATA contract
# ---------------------------------------------------------------------------


def test_unbind_sparql_targets_exact_triple():
    """DELETE DATA must reference exactly the supplied (dataset_id, scenario_id) pair."""
    from src.gateway.services.rdf_builder import build_scenario_unbind_sparql

    sparql = build_scenario_unbind_sparql("dataset_abc123", "SC_CH_2040_highRE")
    assert "DELETE DATA" in sparql
    assert "energy:dataset_abc123 energy:belongsToScenario" in sparql
    assert "energy:scenario_SC_CH_2040_highRE" in sparql
    assert f"GRAPH <http://energy.ethz.ch/graph/catalog>" in sparql


def test_unbind_sparql_removes_only_one_triple():
    """The DELETE body must contain exactly one triple pattern."""
    from src.gateway.services.rdf_builder import build_scenario_unbind_sparql

    sparql = build_scenario_unbind_sparql("dataset_xyz", "sc_to_remove")
    assert sparql.count("energy:belongsToScenario") == 1


def test_unbind_sparql_no_insert_no_drop():
    """Unbind must not carry INSERT, DROP, or WHERE clauses — pure DELETE DATA."""
    from src.gateway.services.rdf_builder import build_scenario_unbind_sparql

    sparql = build_scenario_unbind_sparql("dataset_xyz", "sc_A").upper()
    assert "INSERT" not in sparql
    assert "DROP" not in sparql
    assert "WHERE" not in sparql


def test_unbind_sparql_empty_dataset_id_raises():
    from src.gateway.services.rdf_builder import build_scenario_unbind_sparql

    with pytest.raises(ValueError, match="dataset_id"):
        build_scenario_unbind_sparql("", "sc_A")


def test_unbind_sparql_empty_scenario_id_raises():
    from src.gateway.services.rdf_builder import build_scenario_unbind_sparql

    with pytest.raises(ValueError, match="scenario_id"):
        build_scenario_unbind_sparql("dataset_abc", "")


def test_unbind_sparql_blank_scenario_id_raises():
    from src.gateway.services.rdf_builder import build_scenario_unbind_sparql

    with pytest.raises(ValueError):
        build_scenario_unbind_sparql("dataset_abc", "   ")


# ---------------------------------------------------------------------------
# unlink_data_from_scenario — SDK client contract
# ---------------------------------------------------------------------------


def test_unlink_calls_correct_delete_endpoint():
    with patch("requests.delete", return_value=_mock_post(payload={"unlinked": True})) as mock:
        _CLIENT.unlink_data_from_scenario("dataset_xyz123", "sc_bad_typo")
    url = mock.call_args.args[0] if mock.call_args.args else mock.call_args.kwargs["url"]
    assert "dataset_xyz123" in url
    assert "sc_bad_typo" in url
    assert "/scenarios/" in url


def test_unlink_returns_true_on_success():
    with patch("requests.delete", return_value=_mock_post(payload={"unlinked": True})):
        result = _CLIENT.unlink_data_from_scenario("dataset_abc", "sc_A")
    assert result is True


def test_unlink_raises_on_http_error():
    with patch("requests.delete", return_value=_mock_post(status_code=503)):
        with pytest.raises(requests.HTTPError):
            _CLIENT.unlink_data_from_scenario("dataset_abc", "sc_A")


def test_unlink_does_not_use_post_or_put():
    """Unbind must route through DELETE, not POST or any other verb."""
    with patch("requests.delete", return_value=_mock_post(payload={"unlinked": True})) as mock_del, \
         patch("requests.post") as mock_post:
        _CLIENT.unlink_data_from_scenario("dataset_abc", "sc_A")
    mock_del.assert_called_once()
    mock_post.assert_not_called()

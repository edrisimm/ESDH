"""Chained sub-scenarios: a delta may reference another delta.

Before chain resolution, `materialize_dataset_graph` called `reference_loader`
exactly once. If that reference was itself a sub-scenario,
`build_model_from_sub_scenario` deep-copied the *delta* and applied the next
delta to it — producing a partial graph that reported success. Measured on a
real 3-level chain: 1 entity landed instead of 207, with status "success",
validation "passed" and no warning.

These tests pin the walker and, just as importantly, the refusals: an
unresolvable chain must raise so the router defers, never inflate against a
delta.
"""

import pytest

from src.gateway.services.scenario_inflation import (
    SubScenarioInflationError,
    _resolve_reference_chain,
)


def baseline(scenario_id="base"):
    """A flat baseline: scenario_content holds entities, not delta buckets."""
    return {
        "scenario_metadata": {"scenario_id": scenario_id,
                              "reference_scenario_id": scenario_id,
                              "baseline_scenario_id": scenario_id},
        "scenario_content": {"ElectricalBus": {"bus.a": {"attributes": []}}},
    }


def delta(scenario_id, reference_id, added=("x",)):
    """A sub-scenario: scenario_content holds delta buckets."""
    return {
        "scenario_metadata": {"scenario_id": scenario_id,
                              "reference_scenario_id": reference_id,
                              "baseline_scenario_id": "base"},
        "scenario_content": {
            "added_components": {"StorageUnit": {e: {"attributes": []} for e in added}}
        },
    }


def loader_for(store: dict):
    return lambda ref_id: store.get(ref_id)


class TestChainWalking:
    def test_direct_baseline_reference_has_no_intermediates(self):
        store = {"base": baseline()}
        found, deltas = _resolve_reference_chain("base", loader_for(store))
        assert found == store["base"]
        assert deltas == []

    def test_one_intermediate_delta_is_collected(self):
        """C -> B -> baseline: B must be folded in before C's own delta."""
        store = {"base": baseline(), "b": delta("b", "base")}
        found, deltas = _resolve_reference_chain("b", loader_for(store))
        assert found["scenario_metadata"]["scenario_id"] == "base"
        assert [d["scenario_metadata"]["scenario_id"] for d in deltas] == ["b"]

    def test_deltas_are_ordered_baseline_first(self):
        """Application order matters: apply b, then c, then the caller's own."""
        store = {"base": baseline(), "b": delta("b", "base"), "c": delta("c", "b")}
        _, deltas = _resolve_reference_chain("c", loader_for(store))
        assert [d["scenario_metadata"]["scenario_id"] for d in deltas] == ["b", "c"]

    def test_deep_chain_resolves(self):
        store = {"base": baseline()}
        prev = "base"
        for i in range(6):
            sid = f"s{i}"
            store[sid] = delta(sid, prev)
            prev = sid
        found, deltas = _resolve_reference_chain(prev, loader_for(store))
        assert found["scenario_metadata"]["scenario_id"] == "base"
        assert len(deltas) == 6


class TestRefusals:
    """Every refusal path must raise — a deferred graph beats a wrong one."""

    def test_broken_link_raises(self):
        store = {"b": delta("b", "missing-parent")}
        with pytest.raises(SubScenarioInflationError) as err:
            _resolve_reference_chain("b", loader_for(store))
        assert "broken" in str(err.value).lower()

    def test_missing_root_raises(self):
        with pytest.raises(SubScenarioInflationError):
            _resolve_reference_chain("nothing", loader_for({}))

    def test_cycle_is_detected(self):
        store = {"b": delta("b", "c"), "c": delta("c", "b")}
        with pytest.raises(SubScenarioInflationError) as err:
            _resolve_reference_chain("b", loader_for(store))
        assert "cycle" in str(err.value).lower()

    def test_self_referencing_sub_scenario_raises(self):
        """A baseline may self-reference; a delta that does has no path home."""
        store = {"b": delta("b", "b")}
        with pytest.raises(SubScenarioInflationError):
            _resolve_reference_chain("b", loader_for(store))

    def test_runaway_chain_hits_the_depth_cap(self):
        store = {}
        for i in range(40):
            store[f"s{i}"] = delta(f"s{i}", f"s{i+1}")
        with pytest.raises(SubScenarioInflationError) as err:
            _resolve_reference_chain("s0", loader_for(store))
        assert "exceeded" in str(err.value).lower()

    def test_error_names_the_chain_walked_so_far(self):
        """Diagnosability: the message must show where the walk stopped."""
        store = {"b": delta("b", "c"), "c": delta("c", "gone")}
        with pytest.raises(SubScenarioInflationError) as err:
            _resolve_reference_chain("b", loader_for(store))
        text = str(err.value)
        assert "b" in text and "c" in text

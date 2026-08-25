"""LakeFS branch/tag names: validate up front, and report input errors as 4xx.

A slash in a branch name is the caller's mistake. Before this, it reached
LakeFS, came back as a generic failure, and surfaced as 503 "LakeFS
unavailable" — sending people to check container health for a one-character
typo. These tests pin both the rule and the classification.
"""

import pytest

from src.gateway.services.lakefs_client import (
    LakeFSError,
    LakeFSValidationError,
    validate_ref_name,
)


class TestValidNames:
    @pytest.mark.parametrize(
        "name", ["main", "dev-2024-update", "scenario_CH_2040", "a", "A1_b-2", "_leading"]
    )
    def test_accepted(self, name):
        assert validate_ref_name(name) == name


class TestRejectedNames:
    @pytest.mark.parametrize(
        "name",
        [
            "dev/2024-update",   # slash — the original bug
            "scenario/CH_2040",  # the example the docs used to advertise
            "-leading-dash",
            "has space",
            "dot.separated",
            "",
            "   ",
        ],
    )
    def test_rejected(self, name):
        with pytest.raises(LakeFSValidationError):
            validate_ref_name(name)

    def test_message_names_the_offender_and_shows_a_fix(self):
        with pytest.raises(LakeFSValidationError) as err:
            validate_ref_name("scenario/CH_2040")
        text = str(err.value)
        assert "scenario/CH_2040" in text
        assert "scenario_CH_2040" in text


class TestErrorClassification:
    def test_validation_error_is_a_lakefs_error(self):
        """Existing `except LakeFSError` handlers keep catching it."""
        assert issubclass(LakeFSValidationError, LakeFSError)

    def test_routers_can_distinguish_input_from_outage(self):
        """The distinction that turns a 503 into a 400."""
        try:
            validate_ref_name("bad/name")
        except LakeFSValidationError:
            pass
        else:  # pragma: no cover
            pytest.fail("expected LakeFSValidationError")


class TestSdkSideValidation:
    """The SDK rejects the same names client-side, before any HTTP call."""

    def test_sdk_mirrors_the_gateway_rule(self):
        from src.sdk import _validate_branch

        assert _validate_branch("dev-2024-update") == "dev-2024-update"
        for bad in ("dev/2024-update", "-x", "has space", ""):
            with pytest.raises(ValueError):
                _validate_branch(bad)

    def test_sdk_error_suggests_a_valid_form(self):
        from src.sdk import _validate_branch

        with pytest.raises(ValueError) as err:
            _validate_branch("scenario/CH_2040")
        assert "scenario_CH_2040" in str(err.value)

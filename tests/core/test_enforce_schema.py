"""Tests for src/core/enforce_schema.py: which schema map a request resolves to."""
# pylint: disable=missing-function-docstring
import pytest

from core.enforce_schema import get_scheme
from core.models import RUNTIME_REGISTRY, VALIDATION_REGISTRY, DataTier


@pytest.mark.parametrize("tier", [DataTier.BRONZE, DataTier.SILVER, DataTier.GOLD])
def test_validation_request_resolves_by_tier(tier):
    assert get_scheme(tier=tier) == VALIDATION_REGISTRY[tier]


def test_runtime_request_resolves_by_mode():
    assert get_scheme(mode="dev") == RUNTIME_REGISTRY["dev"]


def test_request_without_mode_or_tier_is_refused():
    with pytest.raises(ValueError, match="Invalid scheme request"):
        get_scheme()

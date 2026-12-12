"""The ``<`` operators on ``RiskLevel`` compared against plain strings (issue #6).

``RiskLevel`` inherits from ``str``, so when its own ``__lt__`` returned
``NotImplemented`` Python fell back to ``str``'s comparison and the mixed case
was ordered alphabetically instead of by risk rank. These tests exercise the
real operators, not the dunder calls that ``tests/test_models.py`` already
covers.
"""

import pytest

from tfdrift.models import RiskLevel


def test_high_is_not_less_than_the_plain_string_low():
    assert (RiskLevel.HIGH < "LOW") is False


def test_the_plain_string_low_is_less_than_high():
    assert ("LOW" < RiskLevel.HIGH) is True


def test_the_plain_string_high_is_not_less_than_low():
    assert ("HIGH" < RiskLevel.LOW) is False
    assert (RiskLevel.LOW < "HIGH") is True


def test_a_mixed_sort_follows_rank_not_the_alphabet():
    assert sorted([RiskLevel.HIGH, "LOW", RiskLevel.MEDIUM]) == [
        RiskLevel.LOW,
        RiskLevel.MEDIUM,
        RiskLevel.HIGH,
    ]
    # A second shape: the plain string sorts into the right place between two
    # levels (two plain strings can only compare with each other, as strings).
    assert sorted([RiskLevel.MEDIUM, "HIGH", RiskLevel.LOW]) == [
        RiskLevel.LOW,
        RiskLevel.MEDIUM,
        "HIGH",
    ]


def test_the_other_comparisons_follow_rank_for_a_plain_string():
    assert (RiskLevel.HIGH > "MEDIUM") is True
    assert ("MEDIUM" > RiskLevel.HIGH) is False
    assert (RiskLevel.LOW <= "LOW") is True
    assert ("LOW" <= RiskLevel.LOW) is True
    assert (RiskLevel.HIGH >= "HIGH") is True
    assert ("MEDIUM" >= RiskLevel.HIGH) is False


@pytest.mark.parametrize("operand", ["not a risk level", "high", ""])
def test_a_string_that_is_not_a_risk_level_is_not_coerced(operand):
    # Only an exact level name is coerced; the dunder keeps its contract and
    # the existing test in tests/test_models.py still holds.
    assert RiskLevel.HIGH.__lt__(operand) is NotImplemented
    assert RiskLevel.HIGH.__gt__(operand) is NotImplemented

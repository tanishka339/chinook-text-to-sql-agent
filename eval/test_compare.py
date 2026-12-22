"""Checks on the comparison code itself. No model or database needed."""
from decimal import Decimal

import pytest

from compare import is_correct

REPS = {"expected": [["Jane Peacock", 21], ["Steve Johnson", 18]]}
TIED = {"expected_any": [["Song A"], ["Song B"]]}


@pytest.mark.parametrize("case, got, ok", [
    ({"expected": [[156.48]]}, [(Decimal("156.480000"),)], True),
    ({"expected": [[156.48]]}, [(Decimal("15648"),)], False),       # cents, not dollars
    ({"expected": [[35]]}, [], False),
    ({"expected": [[35]]}, [(None,)], False),
    (REPS, [("Steve", "Johnson", 18), ("Jane", "Peacock", 21)], True),  # split names, any order
    (REPS, [(3, "Jane Peacock", 21), (5, "Steve Johnson", 18)], True),  # extra id column
    (REPS, [("Jane Peacock", 18), ("Steve Johnson", 21)], False),   # right numbers, wrong people
    (REPS, [("Jane Peacock", 21)], False),                          # missing row
    ({"expected": [[5, 5]]}, [(5, "x")], False),                    # one 5 is not two
    (TIED, [("Song B", 5)], True),
    (TIED, [("Song A", 5), ("Song B", 5)], True),
    (TIED, [("Song C", 5)], False),
])
def test_is_correct(case, got, ok):
    assert is_correct(case, got) is ok

"""Compare a query result with a saved answer. We judge results, not SQL text."""
from decimal import Decimal

TOLERANCE = 0.01


def is_number(v):
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def row_matches(want, got):
    """True if every expected value is somewhere in the result row.
    Extra columns are fine, and a name may be split over several columns."""
    numbers = [float(v) for v in got if is_number(v)]
    text = " ".join(str(v) for v in got if v is not None and not is_number(v)).lower()
    for v in want:
        if is_number(v):
            hit = next((n for n in numbers if abs(n - float(v)) <= TOLERANCE), None)
            if hit is None:
                return False
            numbers.remove(hit)     # one result number cannot satisfy two expected ones
        elif str(v).lower() not in text:
            return False
    return True


def rows_match(want, got):
    """Same number of rows, and each expected row pairs with its own result row.
    Row order is ignored."""
    if len(want) != len(got):
        return False
    left = list(got)
    for w in want:
        hit = next((i for i, g in enumerate(left) if row_matches(w, g)), None)
        if hit is None:
            return False
        del left[hit]
    return True


def is_correct(case, got):
    """`expected` lists every row of the answer. `expected_any` lists tied rows:
    returning any one of them, or all of them, is correct."""
    if "expected_any" in case:
        ties = case["expected_any"]
        return (len(got) == 1 and any(row_matches(w, got[0]) for w in ties)) or rows_match(ties, got)
    return rows_match(case["expected"], got)

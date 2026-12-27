"""Grouped folds and the acceptance rule used to choose v4 rules. No request is made."""
from __future__ import annotations

from research.dev_cv import accept, folds, highest_recall_threshold, limit_ok


def test_a_group_is_never_in_two_folds_and_folds_are_balanced():
    groups = {f"w{i}": i // 3 for i in range(300)}
    listed = {f"w{i}" for i in range(0, 300, 2)}
    got = folds(groups, listed, 5)
    assert got == folds(groups, listed, 5)
    assert all(len({got[w] for w in groups if groups[w] == g}) == 1 for g in set(groups.values()))
    sizes = [sum(f == k for f in got.values()) for k in range(5)]
    assert max(sizes) - min(sizes) <= 6


def test_limit_applies_to_each_family_of_controls():
    assert limit_ok({"fair": (3, 100), "older": (3, 100)})
    assert not limit_ok({"fair": (0, 100), "older": (4, 100)})


def test_threshold_keeps_every_family_within_the_limit():
    listed = [0.9, 0.8, 0.7, 0.2]
    fair = [0.75] + [0.1] * 49          # one of 50 is 2%
    older = [0.65, 0.6] + [0.1] * 48    # two of 50 would be 4%
    t = highest_recall_threshold(listed, {"fair": fair, "older": older})
    assert 0.6 < t <= 0.65 and sum(x >= t for x in listed) == 3


def test_a_change_must_catch_more_and_stay_within_the_limit():
    ok = {"fair": (3, 100), "older": (2, 100)}
    assert accept(gained=5, lost=1, controls=ok)
    assert not accept(gained=1, lost=1, controls=ok)
    assert not accept(gained=9, lost=0, controls={"fair": (4, 100), "older": (0, 100)})

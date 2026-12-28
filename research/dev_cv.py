"""Grouped cross-validation and the rule for keeping a change. Development wallets only.

Fixed before any v4 rule was tried:

* Wallets of one campaign (``dev_groups_v4.json``) are always in the same fold.
* The limit is 3% false alarms in each of three families: the fair controls (matched and deposit-like together),
  those of them that sent something, and the older controls (block senders and quiet wallets together).
  A change that breaks a limit is not kept.
* A change is kept only if it catches more listed wallets than it loses.
* Anything fitted, a threshold included, is fitted on four folds and counted on the fifth.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence

LIMIT = 0.03
FOLDS = 5


def folds(groups: Mapping[str, int], listed: Collection[str], k: int = FOLDS) -> dict[str, int]:
    """Fold of every wallet. Whole groups, largest first, go to the fold that has the fewest of their label."""
    members: dict[int, list[str]] = defaultdict(list)
    for w in sorted(groups):
        members[groups[w]].append(w)
    count = [[0, 0] for _ in range(k)]
    out: dict[str, int] = {}
    order = sorted(members, key=lambda g: (-len(members[g]), hashlib.sha256(members[g][0].encode()).hexdigest()))
    for g in order:
        n = [0, 0]
        for w in members[g]:
            n[w in listed] += 1
        label = int(n[1] >= n[0])
        best = min(range(k), key=lambda f: (count[f][label], sum(count[f]), f))
        for w in members[g]:
            out[w] = best
        count[best][0] += n[0]
        count[best][1] += n[1]
    return out


def limit_ok(controls: Mapping[str, tuple[int, int]]) -> bool:
    """``controls`` maps a family of controls to (falsely flagged, all)."""
    return all(k <= LIMIT * n for k, n in controls.values())


def accept(gained: int, lost: int, controls: Mapping[str, tuple[int, int]]) -> bool:
    return gained > lost and limit_ok(controls)


def highest_recall_threshold(listed: Sequence[float], controls: Mapping[str, Sequence[float]]) -> float:
    """Lowest score that may count as a flag (score >= threshold) with every family within the limit."""
    good = [t for t in sorted({*listed, *(s for ss in controls.values() for s in ss)})
            if limit_ok({f: (sum(s >= t for s in ss), len(ss)) for f, ss in controls.items()})]
    return good[0] if good else float("inf")

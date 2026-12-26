"""Pure statistics for the held-out comparison (no I/O, standard library only)."""
from __future__ import annotations

import math
import random
from typing import Any, Sequence

Z95 = 1.959963984540054
BOOTSTRAP_REPS = 10_000
BOOTSTRAP_SEED = 20261228


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Wilson score interval for ``k`` successes in ``n`` trials; None if ``n`` is 0."""
    if n == 0:
        return None
    if not 0 <= k <= n:
        raise ValueError("need 0 <= k <= n")
    p, z2 = k / n, z * z
    mid = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return (0.0 if k == 0 else mid - half, 1.0 if k == n else mid + half)


def mcnemar_exact(only_old: int, only_new: int) -> float:
    """Two-sided exact McNemar p-value from the two discordant counts."""
    if min(only_old, only_new) < 0:
        raise ValueError("counts must not be negative")
    n = only_old + only_new
    tail = sum(math.comb(n, i) for i in range(min(only_old, only_new) + 1))
    return min(1.0, 2 * tail / 2 ** n)


def share(k: int, n: int) -> dict[str, Any]:
    """A proportion with its raw counts and 95% Wilson interval."""
    ci = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None,
            "wilson95": [round(x, 4) for x in ci] if ci else None}


def scores(drainers: Sequence[bool], controls: Sequence[bool]) -> dict[str, Any]:
    """Raw counts, recall, precision and false-positive rate from per-wallet flags."""
    tp, fp = sum(drainers), sum(controls)
    return {"tp": tp, "fp": fp, "fn": len(drainers) - tp, "tn": len(controls) - fp,
            "recall": share(tp, len(drainers)), "precision": share(tp, tp + fp),
            "false_positive_rate": share(fp, len(controls))}


def paired(old: Sequence[bool], new: Sequence[bool]) -> dict[str, Any]:
    """Discordant counts and exact McNemar for one group flagged by both versions."""
    if len(old) != len(new):
        raise ValueError("paired samples differ in length")
    only_old = sum(o and not n for o, n in zip(old, new))
    only_new = sum(n and not o for o, n in zip(old, new))
    return {"both": sum(o and n for o, n in zip(old, new)), "only_old": only_old, "only_new": only_new,
            "neither": sum(not o and not n for o, n in zip(old, new)),
            "mcnemar_exact_p": round(mcnemar_exact(only_old, only_new), 6)}


def _interval(values: list[float]) -> list[float] | None:
    """95% percentile interval (nearest rank)."""
    if not values:
        return None
    v = sorted(values)
    return [round(v[max(0, math.ceil(q * len(v)) - 1)], 4) for q in (0.025, 0.975)]


def bootstrap_differences(drainers: Sequence[tuple[bool, bool]], control_strata: Sequence[Sequence[tuple[bool, bool]]],
                          reps: int = BOOTSTRAP_REPS, seed: int = BOOTSTRAP_SEED) -> dict[str, Any]:
    """New minus old, resampling wallets as (old, new) pairs; controls are resampled within each era.

    A replicate in which either version flags nothing has no precision; it is left out of the precision
    interval only and counted in ``replicates_without_precision``.
    """
    strata = [s for s in control_strata if s]
    n_controls = sum(len(s) for s in strata)
    if not drainers or not n_controls:
        raise ValueError("both groups need at least one wallet")

    def stats(d: Sequence[tuple[bool, bool]], c: Sequence[tuple[bool, bool]]) -> tuple[float, float, float | None]:
        tp_o, tp_n = sum(o for o, _ in d), sum(n for _, n in d)
        fp_o, fp_n = sum(o for o, _ in c), sum(n for _, n in c)
        prec = tp_n / (tp_n + fp_n) - tp_o / (tp_o + fp_o) if tp_o + fp_o and tp_n + fp_n else None
        return (tp_n - tp_o) / len(d), (fp_n - fp_o) / len(c), prec

    rng = random.Random(seed)  # nosec B311 - reproducible resampling, not security
    draws = [stats(rng.choices(drainers, k=len(drainers)),
                   [x for s in strata for x in rng.choices(s, k=len(s))]) for _ in range(reps)]
    point = stats(drainers, [x for s in strata for x in s])
    precision = [d[2] for d in draws if d[2] is not None]
    out: dict[str, Any] = {"replicates": reps, "seed": seed, "replicates_without_precision": reps - len(precision)}
    for i, name in enumerate(("recall", "false_positive_rate")):
        out[name] = {"new_minus_old": round(float(point[i] or 0.0), 4), "bootstrap95": _interval([d[i] or 0.0 for d in draws])}
    out["precision"] = {"new_minus_old": None if point[2] is None else round(point[2], 4),
                        "bootstrap95": _interval(precision)}
    return out

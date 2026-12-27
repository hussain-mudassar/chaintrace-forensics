"""Fit the wallet profile score and measure it honestly. Offline; development wallets only.

    python -m research.profile_lab            # prints the tables, writes research/results/profile_v4.json

Needs numpy, scikit-learn and lightgbm, which are not project dependencies: nothing here runs in the product.
The facts come from ``backend.wallet_profile``, so the lab and the product cannot differ.

How the numbers are made. The wallets are in five folds and one campaign never spans two folds (``dev_cv.py``). For
each fold: fit the points on the other four; find the threshold on those four as well, with points fitted without the
wallets they score; then count the fold that was left out. What is counted is the whole decision, so a wallet that
another rule flags uses up part of the 3% limit. The shipped points use all wallets and the same recipe, and
the numbers to quote are the ones from the folds left out.

One thing stays optimistic: the other rules were chosen by looking at all development wallets.
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

import lightgbm as lgb
import networkx as nx
import numpy as np
from sklearn.linear_model import LogisticRegression

from backend import wallet_profile as wp
from backend.heuristics import RISK_THRESHOLD, Finding, analyze, compute_risk_score, edges_of
from research.dev_cv import FOLDS, folds
from research.dev_eval import DevTrace, families, group, load_traces
from research.dev_groups import load_groups
from research.evasion import EVASIONS
from research.live import ROOT, clean_registry

OUT = ROOT / "research" / "results" / "profile_v4.json"
NAMES = list(wp.POINTS)
SCALE = 10  # points = 10 x coefficient, rounded, so that they are small whole numbers
STRENGTH = 0.01  # L2 penalty per wallet; 0.003 to 0.03 gave the same catches within the noise
MARGIN = 0.03  # the threshold allows 3% in the four folds, the other rules' false alarms included
MARGINS = (0.02, 0.0225, 0.025, 0.0275, 0.03)
FAMILIES = ("fair controls", "fair controls that sent something", "older controls")
CLASS_WEIGHT = {"listed": 1.0, "fair": 0.6, "old": 0.4}  # both labels weigh the same; fair controls count for more
SWEEPS = ("COLLECT_SWEEP", "SPLIT_SWEEP")
CROWD = ("CROWD_COLLECTOR",)
LOWEST = 1  # a wallet that shows no sign at all has 0 points and must never be flagged
NEVER = -1e6  # score of a wallet that the profile does not judge
Flags = np.ndarray
Score = Callable[[np.ndarray], np.ndarray]
Fit = Callable[[np.ndarray, np.ndarray, np.ndarray], Score]


@dataclass
class Row:
    facts: dict[str, float] | None  # None without any payment in, or if the history was not read in full
    senders: int
    received: float
    extra: dict[str, float]
    findings: list[Finding]  # of the other rules


def extra_facts(a: str, edges: list[wp.Edge]) -> dict[str, float]:
    """More facts than a reader can follow, only to see whether they hold signal that the profile misses."""
    own = [e for e in edges if a in (e.from_addr, e.to_addr) and e.from_addr != e.to_addr and e.value > 0]
    ins = [e for e in own if e.asset == "ETH" and e.to_addr == a and e.value >= wp.MIN_ETH]
    outs = [e for e in own if e.asset == "ETH" and e.from_addr == a]
    got: dict[str, float] = {}
    paid: dict[str, float] = {}
    by_amount: dict[float, set[str]] = {}
    for e in ins:
        got[e.from_addr] = got.get(e.from_addr, 0.0) + float(e.value)
        by_amount.setdefault(round(float(e.value), 4), set()).add(e.from_addr)
    for e in outs:
        paid[e.to_addr] = paid.get(e.to_addr, 0.0) + float(e.value)
    total_in, total_out = sum(got.values()), sum(paid.values())
    top = sorted(paid.values(), reverse=True)
    amounts = sorted(float(e.value) for e in ins)
    times = Counter(e.from_addr for e in ins)

    def after(first: wp.Edge, days: int) -> list[wp.Edge]:
        return [e for e in ins if 0 <= e.timestamp - first.timestamp <= days * wp.DAY_S]

    return {
        "eth_received": min(1.0, max(0.0, math.log10(total_in) + 1) / 2) if ins else 0.0,  # 0.1 ETH: 0, 10 ETH: 1
        "recipients": float(len(paid)),
        "share_passed_on": min(1.2, total_out / total_in) if ins else 0.0,
        "share_to_top_recipient": top[0] / total_out if top else 0.0,
        "share_to_top_three": sum(top[:3]) / total_out if top else 0.0,
        "share_from_top_sender": max(got.values()) / total_in if ins else 0.0,
        "senders_in_busiest_month": float(max((len({x.from_addr for x in after(e, 30)}) for e in ins), default=0)),
        "share_in_busiest_week": max((sum(float(x.value) for x in after(e, 7)) for e in ins), default=0.0)
        / total_in if ins else 0.0,
        "senders_of_one_amount": float(max(map(len, by_amount.values()), default=0)),
        "median_payment": amounts[len(amounts) // 2] if ins else 0.0,
        "one_time_payers": sum(n == 1 for n in times.values()) / len(got) if ins else 0.0,
        "paid_back_senders": len(set(got) & set(paid)) / len(got) if ins else 0.0,
        "average_payment_out": total_out / len(outs) if outs else 0.0,
        "eth_into_apps": sum(float(e.value) for e in outs if e.to_contract) / total_out if outs else 0.0,
        "tokens_in": float(sum(e.asset != "ETH" and e.to_addr == a for e in own)),
        "tokens_out": float(sum(e.asset != "ETH" and e.from_addr == a for e in own)),
    }


def _rows(traces: list[DevTrace]) -> list[Row]:
    registry, out = clean_registry(), []
    for t in traces:
        a, edges = t.wallet.address, edges_of(t.graph)
        p = wp.wallet_profile(t.graph, edges, a, min_senders=1, min_received=wp.MIN_ETH)
        ins = [e for e in edges if e.to_addr == a and e.from_addr != a and e.asset == "ETH" and e.value >= wp.MIN_ETH]
        findings = [f for f in analyze(t.graph, a, registry, 2, edges).findings if f.heuristic_id != "WALLET_PROFILE"]
        out.append(Row(p.facts if p else None, len({e.from_addr for e in ins}), float(sum(e.value for e in ins)),
                       extra_facts(a, edges), findings))
    return out


def in_parallel(work: Callable[[list[DevTrace]], list[Any]], traces: list[DevTrace], workers: int = 2) -> list[Any]:
    out: list[Any] = [None] * len(traces)
    with ProcessPoolExecutor(workers) as pool:
        for i, part in enumerate(pool.map(work, [traces[i::workers] for i in range(workers)])):
            out[i::workers] = part
    return out


def coefficients(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> np.ndarray:
    """L2-regularised logistic regression (scikit-learn 1.10 or newer)."""
    m = LogisticRegression(alpha=STRENGTH * w.sum(), solver="newton-cholesky", max_iter=200, tol=1e-9)
    return np.asarray(m.fit(x, y, sample_weight=w).coef_[0]) * SCALE


def readable(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> Score:
    """Whole points, as in the product."""
    points = np.round(coefficients(x, y, w))
    return lambda z: np.asarray(np.round(z @ points, 6))


def unrounded(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> Score:
    points = coefficients(x, y, w)
    return lambda z: np.asarray(z @ points)


def trees(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> Score:
    """LightGBM: how much would a model find that nobody can read?"""
    m = lgb.LGBMClassifier(n_estimators=150, learning_rate=0.05, num_leaves=8, min_child_samples=20, subsample=0.8,
                           subsample_freq=1, colsample_bytree=0.6, reg_lambda=5, random_state=0, n_jobs=1,
                           deterministic=True, force_col_wise=True, verbose=-1).fit(x, y, sample_weight=w)
    return lambda z: np.asarray(m.predict_proba(z)[:, 1]) * 1000


class Lab:
    def __init__(self, traces: list[DevTrace], rows: list[Row]) -> None:
        self.rows = rows
        self.listed = np.array([t.wallet.listed for t in traces])
        by = folds(load_groups(), {t.wallet.address for t in traces if t.wallet.listed})
        self.fold = np.array([by[t.wallet.address] for t in traces])
        self.family = {f: np.array([f in families(t) for t in traces]) for f in FAMILIES}
        kinds = np.where(self.listed, "listed", np.where(self.family["fair controls"], "fair", "old")).tolist()
        size = Counter(kinds)
        self.weight = np.array([CLASS_WEIGHT[k] / size[k] * len(traces) / 2 for k in kinds])
        self.senders = np.array([r.senders for r in rows])
        self.received = np.array([r.received for r in rows])
        self.known = np.array([r.facts is not None for r in rows])
        self.x = np.array([[(r.facts or {}).get(n, 0.0) for n in NAMES] for r in rows])
        self.extra = np.array([list(r.extra.values()) for r in rows])
        self.nobody = np.zeros(len(traces), dtype=bool)

    def fact(self, rules: Sequence[str]) -> np.ndarray:
        """1 if one of ``rules`` fired; a sweep that was lowered because it ends at a service does not count."""
        return np.array([float(any(f.heuristic_id in rules and f.severity != "low" for f in r.findings))
                         for r in self.rows])

    def base(self, leads: Sequence[str] = (), off: Sequence[str] = ()) -> Flags:
        """Wallets flagged without the profile, with ``leads`` lowered to high (25 points, no flag alone)."""
        out = []
        for r in self.rows:
            kept = [replace(f, severity="high") if f.heuristic_id in leads and f.severity == "critical" else f
                    for f in r.findings if f.heuristic_id not in off]
            out.append(compute_risk_score(kept) >= RISK_THRESHOLD)
        return np.array(out)

    def threshold(self, score: np.ndarray, base: Flags, part: Flags, margin: float) -> float:
        """Lowest whole number, 1 or more, that keeps every family of controls in ``part`` within ``margin``."""
        low = NEVER + 1
        for f in self.family.values():
            room = math.floor(margin * int((part & f).sum()) + 1e-9) - int((base & part & f).sum())
            s = np.sort(score[part & f & ~base])[::-1]
            if room < 0:
                return math.inf
            if room < len(s):
                low = max(low, float(s[room]))
        return float(max(LOWEST, math.floor(low) + 1))

    def held_out(self, x: np.ndarray, judge: Flags, fit: Fit, parts: Sequence[int]) -> np.ndarray:
        """Score of each wallet in the folds ``parts``, from a model fitted on the others of these folds."""
        out = np.full(len(x), NEVER)
        inside = np.isin(self.fold, list(parts))
        for k in parts:
            learn, test = inside & (self.fold != k) & judge, (self.fold == k) & judge
            out[test] = fit(x[learn], self.listed[learn], self.weight[learn])(x[test])
        return out

    def one_fold(self, x: np.ndarray, judge: Flags, base: Flags, k: int, margins: Sequence[float],
                 fit: Fit) -> dict[float, Flags]:
        """Which wallets of fold ``k`` the profile flags, learned from the other four folds only."""
        rest = self.fold != k
        inner = self.held_out(x, judge, fit, [j for j in range(FOLDS) if j != k])
        learn, test = rest & judge, ~rest & judge
        score = np.full(len(x), NEVER)
        score[test] = fit(x[learn], self.listed[learn], self.weight[learn])(x[test])
        return {m: test & (score >= self.threshold(inner, base, rest, m)) for m in margins}

    def nested(self, x: np.ndarray, judge: Flags, base: Flags, margins: Sequence[float] = MARGINS,
               fit: Fit = readable) -> dict[float, Flags]:
        flags = {m: base.copy() for m in margins}
        for k in range(FOLDS):
            for m, f in self.one_fold(x, judge, base, k, margins, fit).items():
                flags[m] |= f
        return flags

    def chosen_inside(self, judge: Flags, base: Flags, size: int) -> tuple[dict[float, Flags], list[list[str]]]:
        """The same test, but the facts too are chosen inside the four folds, from the profile's and the extra ones."""
        names = NAMES + list(self.rows[0].extra)
        full = np.maximum(1.0, np.quantile(self.extra, 0.9, axis=0))
        x = np.clip(np.column_stack([self.x, self.extra / full]), 0, 1)
        flags, chosen = {m: base.copy() for m in MARGINS}, []
        for k in range(FOLDS):
            parts, rest = [j for j in range(FOLDS) if j != k], self.fold != k

            def catches(cols: list[int]) -> float:
                s = self.held_out(x[:, cols], judge, readable, parts)
                return float(np.mean([((s >= self.threshold(s, base, rest, m)) | base)[self.listed & rest].sum()
                                      for m in (0.0275, 0.03, 0.035, 0.04)]))
            picked: list[int] = []
            for _ in range(size):
                picked.append(max((c for c in range(len(names)) if c not in picked),
                                  key=lambda c: (catches([*picked, c]), -c)))
            for m, f in self.one_fold(x[:, picked], judge, base, k, MARGINS, readable).items():
                flags[m] |= f
            chosen.append([names[c] for c in picked])
        return flags, chosen

    def count(self, flags: Flags) -> dict[str, Any]:
        return {"listed": int(flags[self.listed].sum()),
                "listed_per_fold": [int(flags[self.listed & (self.fold == k)].sum()) for k in range(FOLDS)],
                "false_alarms": {f: int(flags[m].sum()) for f, m in self.family.items()}}


def app_calls(graph: nx.MultiDiGraph, root: str) -> nx.MultiDiGraph:
    """Evasion: ten empty calls to a contract after everything else."""
    g = graph.copy()
    last = max((d["timestamp"] for *_, d in g.edges(data=True)), default=0)
    for i in range(10):
        g.add_edge(root, "0x" + "c" * 40, key=f"call{i}", tx_hash=f"0xcall{i}", timestamp=last + i, value="0",
                   asset="ETH", hop=0, is_error=False, to_contract=True)
    return g


def late_payment(graph: nx.MultiDiGraph, root: str) -> nx.MultiDiGraph:
    """Evasion: one of the payers sends 0.001 ETH again a year after the last payment."""
    g = graph.copy()
    paid = [(d["timestamp"], u) for u, _, d in g.in_edges(root, data=True)]
    if paid:
        when, who = max(paid)
        g.add_edge(who, root, key="late", tx_hash="0xlate", timestamp=when + 365 * wp.DAY_S, value="0.001",
                   asset="ETH", hop=0, is_error=False, to_contract=False)
    return g


CHANGES = {**EVASIONS, "ten_app_calls": app_calls, "late_payment": late_payment}


def _evaded(traces: list[DevTrace]) -> list[dict[str, bool]]:
    """Does the shipped rule fire on the wallet as it is, and after each cheap change?"""
    registry = clean_registry()

    def fires(g: nx.MultiDiGraph, a: str) -> bool:
        return bool(wp.detect_wallet_profile(g, edges_of(g), a, registry))
    return [{"unchanged": fires(t.graph, t.wallet.address)}
            | {n: fires(change(t.graph, t.wallet.address), t.wallet.address) for n, change in CHANGES.items()}
            for t in traces]


def kind(t: DevTrace) -> str:
    if t.contract:
        return "contract"
    if not t.facts.inbound and not t.facts.outbound:
        return "nothing of value moved"
    return "outflow" if t.facts.outbound else "receive-only"


def split(keys: list[str], flags: Flags) -> dict[str, list[int]]:
    """Flagged and all, per key."""
    return {k: [sum(bool(f) for x, f in zip(keys, flags) if x == k), keys.count(k)] for k in sorted(set(keys))}


def run() -> dict[str, Any]:
    traces = load_traces()
    lab = Lab(traces, in_parallel(_rows, traces))
    everyone = ~lab.nobody

    def judged(senders: int = wp.MIN_SENDERS, received: float = float(wp.MIN_RECEIVED)) -> Flags:
        return lab.known & (lab.senders >= senders) & (lab.received >= received)

    judge = judged()
    base = lab.base()
    tables: dict[str, dict[str, Any]] = {}

    def show(name: str, flags: dict[float, Flags]) -> None:
        tables[name] = {f"{m:.2%}": lab.count(f) for m, f in flags.items()}
        print(f"{name:58s}" + "  ".join(f"{c['listed']:3d} ({'/'.join(map(str, c['false_alarms'].values()))})"
                                        for c in tables[name].values()), flush=True)

    def plus(*rules: Sequence[str]) -> np.ndarray:
        return np.column_stack([lab.x, *(lab.fact(r) for r in rules)])

    print("listed caught (false alarms: fair / fair that sent / older); threshold picked for "
          + ", ".join(f"{m:.2%}" for m in MARGINS))
    leads = lab.base(leads=SWEEPS + CROWD)
    show("other rules, no profile", {MARGIN: base})
    show("other rules, sweeps and crowd as leads, no profile", {MARGIN: leads})
    chosen = lab.nested(lab.x, judge, base)
    show("A: other rules OR profile", chosen)
    show("B: profile decides, sweep is a fact", lab.nested(plus(SWEEPS), judge, leads))
    show("B: profile decides, sweep and crowd are facts", lab.nested(plus(SWEEPS, CROWD), judge, leads))
    show("B: profile decides, no rule is a fact", lab.nested(lab.x, judge, leads))
    show("profile with sweep fact, sweeps lead, crowd still flags", lab.nested(plus(SWEEPS), judge, lab.base(leads=SWEEPS)))
    show("profile only, no other rule at all", lab.nested(lab.x, judge, lab.nobody))
    show("A: points not rounded", lab.nested(lab.x, judge, base, fit=unrounded))
    for n in (1, 3, 4):
        show(f"A: at least {n} senders", lab.nested(lab.x, judged(senders=n), base))
    more = np.column_stack([lab.x, lab.extra[:, 0]])
    show("A: with ETH received as a fact", lab.nested(more, judge, base))
    for eth in (0.0, 0.5, 2.0):
        show(f"A: at least {eth} ETH, ETH received as a fact", lab.nested(more, judged(received=eth), base))
    show("A: the same, any amount, at least 1 sender", lab.nested(more, judged(1, 0.0), base))
    show("A: the same, any amount, at least 3 senders", lab.nested(more, judged(3, 0.0), base))
    for i, name in enumerate(NAMES):
        show(f"A: without {name}", lab.nested(np.delete(lab.x, i, axis=1), judge, base))
    volume = np.column_stack([lab.x[:, NAMES.index("senders")], lab.extra[:, 0]])
    show("A: volume only (senders, ETH received)", lab.nested(volume, judge, base))
    inside, picked = lab.chosen_inside(judge, base, len(NAMES))
    show("A: seven facts chosen inside the folds, out of 23", inside)
    show("A: LightGBM, the same facts", lab.nested(lab.x, judge, base, fit=trees))
    show("A: LightGBM, 16 more facts", lab.nested(np.column_stack([lab.x, lab.extra]), judge, base, fit=trees))
    show("B: LightGBM, 16 more facts, sweep and crowd",
         lab.nested(np.column_stack([plus(SWEEPS, CROWD), lab.extra]), judge, leads, fit=trees))
    seen = np.array([[min(1.0, math.log2(1 + t.facts.transactions) / 10), float(t.facts.receive_only),
                      ((t.facts.year or 2019) - 2015) / 10] for t in traces])
    active = np.array([t.facts.transactions > 0 for t in traces])  # controls have at least one by construction
    show("sampling only: transactions, receive-only", lab.nested(seen[:, :2], active, lab.nobody))
    show("sampling only: and first-active year", lab.nested(seen, active, lab.nobody))
    show("sampling only: the same three with LightGBM", lab.nested(seen, active, lab.nobody, fit=trees))

    def points(part: Flags, x: np.ndarray = lab.x) -> dict[str, int]:
        c = coefficients(x[part], lab.listed[part], lab.weight[part])
        return {n: int(round(v)) for n, v in zip([*NAMES, "eth_received"], c)}

    def limit_of(part: Flags, x: np.ndarray) -> int:
        return int(lab.threshold(lab.held_out(x, part, readable, range(FOLDS)), base, everyone, MARGIN))

    final = points(judge)
    limit = limit_of(judge, lab.x)
    score = np.where(judge, np.round(lab.x @ np.array(list(final.values())), 6), NEVER)
    flags = chosen[MARGIN]
    fair, old = lab.family["fair controls"], lab.family["older controls"]
    good = [t for t in traces if t.wallet.listed]
    bins = ["0" if n == 0 else str(n) if n < 4 else "4 to 10" if n <= 10 else "11 or more" for n in lab.senders.tolist()]
    by_senders = {name: split([b for b, m in zip(bins, part) if m], flags[part])
                  for name, part in (("listed", lab.listed), ("controls", ~lab.listed))}
    evaded = in_parallel(_evaded, good)
    if (dict(wp.POINTS), wp.PROFILE_THRESHOLD) != (final, limit):
        print("backend/wallet_profile.py holds other points: copy these, then run again for the evasion numbers")
    return {
        "note": "Development wallets. Quote 'nested', never 'fitted_on_all', which has seen its own answers.",
        "wallets": {"listed": int(lab.listed.sum()), **{f: int(m.sum()) for f, m in lab.family.items()}},
        "points": final, "threshold": limit, "margin": MARGIN, "min_senders": wp.MIN_SENDERS,
        "min_received_eth": float(wp.MIN_RECEIVED),
        "before": lab.count(base),
        "nested": lab.count(flags),
        "fitted_on_all": lab.count(base | (score >= limit)),
        "nested_listed_by_kind": split([kind(t) for t in good], flags[lab.listed]),
        "before_listed_by_kind": split([kind(t) for t in good], base[lab.listed]),
        "nested_listed_by_first_active_year": split([str(t.facts.year or "none") for t in good], flags[lab.listed]),
        "nested_by_senders": by_senders,
        "nested_by_control_group": split([group(t.wallet) for t in traces if not t.wallet.listed], flags[~lab.listed]),
        "points_without_each_fold": [points(judge & (lab.fold != k)) for k in range(FOLDS)],
        "points_with_fair_controls_only": points(judge & (lab.listed | fair)),
        "points_with_older_controls_only": points(judge & (lab.listed | old)),
        "alternative_any_amount": {"points": points(judged(received=0.0), more),
                                   "threshold": limit_of(judged(received=0.0), more)},
        "facts_chosen_inside_the_folds": picked,
        "profile_fires_on_listed": {n: sum(e[n] for e in evaded) for n in evaded[0]},
        "variants": tables,
    }


def main() -> int:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    result = run()
    OUT.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "variants"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

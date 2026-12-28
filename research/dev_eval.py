"""Score every development wallet offline and show what a change gains and costs.

    python -m research.dev_eval build            # traces from data/dev_v4.db to data/dev_traces.pkl
    python -m research.dev_eval score            # current rules, per group
    python -m research.dev_eval score --save F   # also write every score to F (JSON)
    python -m research.dev_eval score --base F   # also show what changed since F was saved
    python -m research.dev_eval screen backend.my_rule:detect_mine [--show]   # one new rule, before it is merged

``screen`` adds the rule's findings to the current score. The rule is called as (graph, edges, root, registry) and
returns findings. It prints what is newly flagged, the limits of ``dev_cv.py`` and the gain in each fold.

These numbers are for choosing rules. They are optimistic by construction and never a result.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import pickle  # nosec B403 - reads only the file this script wrote, in the git-ignored data folder
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.heuristics import RISK_THRESHOLD, analyze, compute_risk_score, edges_of
from research.dev_cv import accept, folds, limit_ok
from research.dev_groups import load_groups
from research.dev_wallets import DevWallet, load_dev
from research.live import ROOT, clean_registry, offline_fetcher, trace
from research.wallet_facts import Facts, facts

TRACES = ROOT / "data" / "dev_traces.pkl"
FAIR = ("v4_matched", "v4_deposit")


@dataclass
class DevTrace:
    wallet: DevWallet
    graph: Any
    contract: bool
    facts: Facts  # first_seen is wrong if the seed's history was cut off; use only for grouping
    stop_reason: str | None
    api_requests: int


def _build(wallets: list[DevWallet]) -> list[DevTrace]:
    async def go() -> list[DevTrace]:
        asyncio.get_running_loop().set_exception_handler(lambda *_: None)  # wallets not fetched yet
        reg, out = clean_registry(), []
        f = offline_fetcher()
        asked = 0
        get = f.cache.get

        def counted(*a: Any, **k: Any) -> Any:
            nonlocal asked
            asked += 1
            return get(*a, **k)

        f.cache.get = counted  # type: ignore[method-assign]
        for w in wallets:
            asked = 0
            try:
                r = await trace(f, reg, w.address)
                contract = await f.is_contract(w.address)
            except RuntimeError:
                continue  # not fetched yet
            n = asked
            own = [t for t in r.transfers if w.address in (t.from_addr, t.to_addr) and t.hop == 0]
            out.append(DevTrace(w, r.graph, contract, facts(w.address, own), r.stop_reason, n))
        await f.aclose()
        return out
    return asyncio.run(go())


def build(workers: int = 4) -> list[DevTrace]:
    wallets = load_dev()
    with ProcessPoolExecutor(workers) as pool:
        parts = list(pool.map(_build, [wallets[i::workers] for i in range(workers)]))
    by = {t.wallet.address: t for p in parts for t in p}
    return [by[w.address] for w in wallets if w.address in by]


def load_traces(path: Path = TRACES) -> list[DevTrace]:
    with path.open("rb") as fh:
        return list(pickle.load(fh))  # nosec B301


def group(w: DevWallet) -> str:
    """Listed wallets together; controls by how they were sampled."""
    if w.listed:
        return "listed"
    return {"v2": "old, block senders", "v3": "old, block senders", "quiet": "quiet"}.get(
        w.source.split("_")[0], w.source.replace("v4_", "fair, "))


def current_score(t: DevTrace) -> int:
    return analyze(t.graph, t.wallet.address, clean_registry(), 2).risk_score


def _with_darklists(traces: list[DevTrace]) -> list[int]:
    """Scores when the scam lists are labels too. The wallet's own entry is hidden, those of its counterparties not."""
    out = []
    reg = clean_registry()
    clean = dict(reg._by_addr)
    reg.load_json(ROOT / "data" / "lists" / "mew_addresses-darklist.json")
    reg.load_csv(ROOT / "data" / "lists" / "forta_phishing_scams.csv")
    everything = dict(reg._by_addr)
    for t in traces:
        a = t.wallet.address
        reg._by_addr = {k: e for k, e in everything.items() if k != a} | ({a: clean[a]} if a in clean else {})
        out.append(analyze(t.graph, a, reg, 2).risk_score)
    return out


def table(traces: list[DevTrace], flagged: Callable[[DevTrace], bool]) -> dict[str, tuple[int, int]]:
    hit, n = Counter[str](), Counter[str]()
    for t in traces:
        g = group(t.wallet)
        n[g] += 1
        hit[g] += flagged(t)
    return {g: (hit[g], n[g]) for g in sorted(n)}


def _scores(traces: list[DevTrace]) -> list[int]:
    return [current_score(t) for t in traces]


def score_all(traces: list[DevTrace], workers: int = 4, darklists: bool = False) -> dict[str, int]:
    with ProcessPoolExecutor(workers) as pool:
        parts = pool.map(_with_darklists if darklists else _scores, [traces[i::workers] for i in range(workers)])
        by = {t.wallet.address: s for i, p in enumerate(parts) for t, s in zip(traces[i::workers], p)}
    return {t.wallet.address: by[t.wallet.address] for t in traces}


def show_change(traces: list[DevTrace], old: dict[str, int], new: dict[str, int]) -> None:
    """Wallets that crossed the threshold in either direction, per group."""
    for g in sorted({group(t.wallet) for t in traces}):
        ws = [t.wallet.address for t in traces if group(t.wallet) == g]
        up = sum(old[a] < RISK_THRESHOLD <= new[a] for a in ws)
        down = sum(new[a] < RISK_THRESHOLD <= old[a] for a in ws)
        print(f"{g:22s} newly flagged {up:4d}, no longer flagged {down:4d}")


def families(t: DevTrace) -> list[str]:
    """The control families the 3% limit applies to (``dev_cv.py``)."""
    if t.wallet.listed:
        return []
    if t.wallet.source not in FAIR:
        return ["older controls"]
    return ["fair controls"] + (["fair controls that sent something"] if t.facts.outbound else [])


def control_counts(traces: list[DevTrace], flagged: Callable[[DevTrace], bool]) -> dict[str, tuple[int, int]]:
    hit, n = Counter[str](), Counter[str]()
    for t in traces:
        for f in families(t):
            n[f] += 1
            hit[f] += flagged(t)
    return {f: (hit[f], n[f]) for f in sorted(n)}


def _screen(job: tuple[list[DevTrace], str]) -> list[tuple[int, int, list[str]]]:
    module, name = job[1].split(":")
    rule, registry = getattr(importlib.import_module(module), name), clean_registry()
    out = []
    for t in job[0]:
        edges = edges_of(t.graph)
        now = analyze(t.graph, t.wallet.address, registry, 2, edges)
        new = rule(t.graph, edges, t.wallet.address, registry)
        if any(not f.evidence for f in new):
            raise ValueError("a finding must cite at least one transfer")
        out.append((now.risk_score, compute_risk_score([*now.findings, *new]), [f.description for f in new]))
    return out


def screen(traces: list[DevTrace], rule: str, show: bool, workers: int = 4) -> None:
    with ProcessPoolExecutor(workers) as pool:
        parts = list(pool.map(_screen, [(traces[i::workers], rule) for i in range(workers)]))
    by = {t.wallet.address: x for i, p in enumerate(parts) for t, x in zip(traces[i::workers], p)}
    old = {a: x[0] >= RISK_THRESHOLD for a, x in by.items()}
    new = {a: x[1] >= RISK_THRESHOLD for a, x in by.items()}
    groups = load_groups()
    fold = folds(groups, {t.wallet.address for t in traces if t.wallet.listed})
    for g in sorted({group(t.wallet) for t in traces}):
        ws = [t.wallet.address for t in traces if group(t.wallet) == g]
        print(f"{g:22s} fires {sum(bool(by[a][2]) for a in ws):4d}  flagged {sum(old[a] for a in ws):4d} -> "
              f"{sum(new[a] for a in ws):4d} of {len(ws)}")
    counts = control_counts(traces, lambda t: new[t.wallet.address])
    for f, (k, n) in counts.items():
        print(f"{f:34s} {k:3d} of {n}  {k / n:.1%}")
    listed = [t.wallet.address for t in traces if t.wallet.listed]
    gained = [a for a in listed if new[a] and not old[a]]
    lost = sum(old[a] and not new[a] for a in listed)
    print("gain per fold", [sum(fold[a] == k for a in gained) for k in range(5)],
          "from", len({groups[a] for a in gained}), "campaigns")
    print(f"gained {len(gained)} lost {lost}; within the limits: {limit_ok(counts)}; "
          f"keep: {accept(len(gained), lost, counts)}")
    if show:
        for t in traces:
            a = t.wallet.address
            if not t.wallet.listed and new[a] and not old[a]:
                print(f"FALSE ALARM {group(t.wallet)}: {'; '.join(by[a][2])}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["build", "score", "screen"])
    p.add_argument("rule", nargs="?", help="module:function, for screen")
    p.add_argument("--show", action="store_true", help="describe each new false alarm")
    p.add_argument("--darklists", action="store_true", help="for score: scam lists as labels; never a headline number")
    p.add_argument("--save", type=Path)
    p.add_argument("--base", type=Path)
    a = p.parse_args(argv)
    if a.step == "build":
        got = build()
        with TRACES.open("wb") as fh:
            pickle.dump(got, fh)
        print(f"{len(got)} of {len(load_dev())} wallets traced offline")
        return 0
    traces = load_traces()
    if a.step == "screen":
        if not a.rule:
            p.error("screen needs module:function")
        screen(traces, a.rule, a.show)
        return 0
    new = score_all(traces, darklists=a.darklists)
    for g, (k, n) in table(traces, lambda t: new[t.wallet.address] >= RISK_THRESHOLD).items():
        print(f"{g:22s} {k:4d} of {n:4d}  {k / n:.3f}")
    if a.save:
        a.save.write_text(json.dumps(new, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    if a.base:
        show_change(traces, json.loads(a.base.read_text(encoding="utf-8")), new)
    return 0


if __name__ == "__main__":
    from research import dev_eval  # so the saved traces belong to this module and other scripts can open them
    raise SystemExit(dev_eval.main())

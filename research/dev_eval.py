"""Score every development wallet offline and show what a change gains and costs.

    python -m research.dev_eval build            # traces from data/dev_v4.db to data/dev_traces.pkl
    python -m research.dev_eval score            # current rules, per group
    python -m research.dev_eval score --save F   # also write every score to F (JSON)
    python -m research.dev_eval score --base F   # also show what changed since F was saved

These numbers are for choosing rules. They are optimistic by construction and never a result.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import pickle  # nosec B403 - reads only the file this script wrote, in the git-ignored data folder
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.heuristics import RISK_THRESHOLD, analyze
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


def table(traces: list[DevTrace], flagged: Callable[[DevTrace], bool]) -> dict[str, tuple[int, int]]:
    hit, n = Counter[str](), Counter[str]()
    for t in traces:
        g = group(t.wallet)
        n[g] += 1
        hit[g] += flagged(t)
    return {g: (hit[g], n[g]) for g in sorted(n)}


def _scores(traces: list[DevTrace]) -> list[int]:
    return [current_score(t) for t in traces]


def score_all(traces: list[DevTrace], workers: int = 4) -> dict[str, int]:
    with ProcessPoolExecutor(workers) as pool:
        parts = pool.map(_scores, [traces[i::workers] for i in range(workers)])
        by = {t.wallet.address: s for i, p in enumerate(parts) for t, s in zip(traces[i::workers], p)}
    return {t.wallet.address: by[t.wallet.address] for t in traces}


def show_change(traces: list[DevTrace], old: dict[str, int], new: dict[str, int]) -> None:
    """Wallets that crossed the threshold in either direction, per group."""
    for g in sorted({group(t.wallet) for t in traces}):
        ws = [t.wallet.address for t in traces if group(t.wallet) == g]
        up = sum(old[a] < RISK_THRESHOLD <= new[a] for a in ws)
        down = sum(new[a] < RISK_THRESHOLD <= old[a] for a in ws)
        print(f"{g:22s} newly flagged {up:4d}, no longer flagged {down:4d}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["build", "score"])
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
    new = score_all(traces)
    for g, (k, n) in table(traces, lambda t: new[t.wallet.address] >= RISK_THRESHOLD).items():
        print(f"{g:22s} {k:4d} of {n:4d}  {k / n:.3f}")
    if a.save:
        a.save.write_text(json.dumps(new, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    if a.base:
        show_change(traces, json.loads(a.base.read_text(encoding="utf-8")), new)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Score every development wallet offline and show what a change gains and costs.

    python -m research.dev_eval build            # traces from data/dev_v4.db to data/dev_traces.pkl
    python -m research.dev_eval score            # current rules, per group
    python -m research.dev_eval score --old DIR  # also the rules of another checkout, e.g. ../ct-old

These numbers are for choosing rules. They are optimistic by construction and never a result.
"""
from __future__ import annotations

import argparse
import asyncio
import pickle  # nosec B403 - reads only the file this script wrote, in the git-ignored data folder
import subprocess  # nosec B404 - runs this script again with other code
import sys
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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["build", "score"])
    p.add_argument("--old", type=Path)
    a = p.parse_args(argv)
    if a.step == "build":
        got = build()
        with TRACES.open("wb") as fh:
            pickle.dump(got, fh)
        print(f"{len(got)} of {len(load_dev())} wallets traced offline")
        return 0
    traces = load_traces()
    for g, (k, n) in table(traces, lambda t: current_score(t) >= RISK_THRESHOLD).items():
        print(f"{g:22s} {k:4d} of {n:4d}  {k / n:.3f}")
    if a.old:
        code = ("import sys; sys.path[:0] = [sys.argv[1], sys.argv[2]]; sys.argv = ['x', 'score']; "
                "from research.dev_eval import main; main()")
        subprocess.run([sys.executable, "-c", code, str(a.old.resolve()), str(ROOT)], check=True)  # nosec B603
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

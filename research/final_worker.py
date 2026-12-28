"""Trace and score wallets with the code in one git tree, for research/final_run.py. Not started by hand.

One address per line arrives on standard input; one JSON object per line leaves on standard output, without the
address. ``backend`` comes from ``--code-root`` only. Next to the score it returns what the report needs: the score
without each rule, the score after each simple evasion, and the group facts (year, receive-only, contract).
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime as dt
import importlib.util
import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def _evasions() -> dict[str, Any]:
    """research/evasion.py next to this file, never the one in ``--code-root``: both versions face the same changes."""
    spec = importlib.util.spec_from_file_location("final_evasion", Path(__file__).with_name("evasion.py"))
    if spec is None or spec.loader is None:
        raise SystemExit("evasion.py is missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return dict(module.EVASIONS)


# The function behind each rule, in both versions. A rule that is not listed here has only its findings deleted.
DETECTORS = {"FANOUT": "detect_fan_out", "PEELING_CHAIN": "detect_peeling_chain", "RAPID_EXIT": "detect_rapid_exit",
             "COLLECT_SWEEP": "detect_collect_sweep", "SPLIT_SWEEP": "detect_split_sweep",
             "CROWD_COLLECTOR": "detect_receive_only", "WALLET_PROFILE": "detect_wallet_profile"}


@contextlib.contextmanager
def switched_off(rule: str) -> Iterator[None]:
    """Replace a detector by one that finds nothing, wherever ``backend`` uses it: another rule may ask it too."""
    name = DETECTORS.get(rule, "")
    places = [m for n, m in sorted(sys.modules.items()) if n.startswith("backend.") and name and hasattr(m, name)]
    kept = [getattr(m, name) for m in places]
    try:
        for m in places:
            setattr(m, name, lambda *_a, **_k: [])
        yield
    finally:
        for m, f in zip(places, kept):
            setattr(m, name, f)


def describe(graph: Any, root: str, registry: Any, hops: int) -> dict[str, Any]:
    from backend.heuristics import analyze, compute_risk_score

    report = analyze(graph, root, registry, hops)
    rules = sorted({f.heuristic_id for f in report.findings})
    without: dict[str, int] = {}
    for r in rules:
        with switched_off(r):
            rest = analyze(graph, root, registry, hops).findings
        without[r] = compute_risk_score([f for f in rest if f.heuristic_id != r])
    own = [(u, v, d) for u, v, d in graph.edges(data=True) if root in (u, v)]
    live = [(u, v, d) for u, v, d in own if not d.get("is_error") and float(d["value"]) > 0 and u != v]
    first = min((d["timestamp"] for _, _, d in own), default=None)
    return {
        "risk_score": int(report.risk_score), "heuristics": rules,
        "uncited_findings": sum(not f.evidence or any(not e.get("tx_hash") for e in f.evidence)
                                for f in report.findings),
        "score_without": without,
        "score_after": {name: int(analyze(change(graph, root), root, registry, hops).risk_score)
                        for name, change in _evasions().items()},
        "inbound": sum(v == root for _, v, _ in live), "outbound": sum(u == root for u, _, _ in live),
        "year": None if first is None else dt.datetime.fromtimestamp(first, dt.timezone.utc).year}


async def trace_wallet(address: str, labels: Path, cache: Any, limiter: Any, hops: int, max_nodes: int,
                       time_budget_s: float, transport: Any = None, api_key: str | None = None) -> dict[str, Any]:
    from backend.entities import EntityRegistry
    from backend.fetcher import EtherscanFetcher

    registry = EntityRegistry()
    registry.load_json(labels)
    async with EtherscanFetcher(api_key=api_key, cache=cache, transport=transport, limiter=limiter,
                                read_internal=True) as f:
        r = await f.trace(address, max_hops=hops, max_nodes=max_nodes, time_budget_s=time_budget_s,
                          is_terminal=lambda x: registry.lookup(x) is not None)
        try:  # after the timed trace, so it cannot use up the budget
            contract: bool | None = await f.is_contract(address)
        except Exception:  # noqa: BLE001 - only a subgroup label
            contract = None
    return {**describe(r.graph, r.root, registry, hops), "is_contract": contract, "stop_reason": r.stop_reason,
            "internal_status": r.internal_status, "elapsed_s": round(r.elapsed_s, 2), "api_calls": r.api_calls}


async def serve(a: argparse.Namespace) -> None:
    from backend.cache import ResponseCache
    from backend.fetcher import RateLimiter, redact

    limiter, cache = RateLimiter(a.rate), ResponseCache(a.cache)
    for line in sys.stdin:
        try:
            out = await trace_wallet(line.strip(), a.labels, cache, limiter, a.hops, a.max_nodes, a.time_budget)
        except Exception as exc:  # noqa: BLE001 - reported to the runner, which retries
            text = redact(f"{type(exc).__name__}: {exc}", os.getenv("ETHERSCAN_API_KEY"))
            out = {"error": re.sub(r"0x[0-9a-fA-F]{40,}", "<hex>", text)[:200]}
        print(json.dumps(out), flush=True)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--code-root", type=Path, required=True)
    p.add_argument("--labels", type=Path, required=True)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--hops", type=int, required=True)
    p.add_argument("--max-nodes", type=int, required=True)
    p.add_argument("--time-budget", type=float, required=True)
    p.add_argument("--rate", type=float, required=True)
    a = p.parse_args()
    root = a.code_root.resolve()
    sys.path.insert(0, str(root))
    import backend.fetcher as fetcher

    if root not in Path(fetcher.__file__).resolve().parents:
        raise SystemExit("backend was not imported from --code-root")
    asyncio.run(serve(a))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

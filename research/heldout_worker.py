"""Trace and score one wallet with the code in one git tree. Started by research/heldout_run.py, not by hand.

The address arrives on standard input and one JSON object leaves on standard output, so it appears in no
process list or log. ``backend`` is imported from ``--code-root`` only; the script stops if it came from
anywhere else. It uses nothing but the interface both versions share: ``EntityRegistry.load_json``,
``EtherscanFetcher.trace`` as the API calls it, and ``build_case``. The one difference is
``--read-internal``, which the runner sets for the new code only: the old code has no such option.

A wallet whose own history fills the page cap is scored like any other. Hubs were removed from the
controls before the run, so nothing is dropped here.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


# Privacy tools with many legitimate users. Each wallet is also scored without these labels, on the same graph.
PRIVACY_TOOL_LABELS = ("RAILGUN:", "Privacy Pools:")


async def trace_wallet(address: str, labels: Path, cache_path: Path, hops: int, max_nodes: int,
                       time_budget_s: float, rate: float, transport: Any = None,
                       api_key: str | None = None, read_internal: bool = False) -> dict[str, Any]:
    from backend.cache import ResponseCache
    from backend.entities import EntityRegistry
    from backend.fetcher import EtherscanFetcher
    from backend.report import build_case

    class CountingCache(ResponseCache):
        """Counts what the trace asked for, whether or not another version had fetched it already."""

        asked = hits = 0

        def get(self, *args: Any, **kwargs: Any) -> Any:
            found = super().get(*args, **kwargs)
            self.asked += 1
            self.hits += found is not None
            return found

    entries = json.loads(labels.read_text(encoding="utf-8"))["entities"]
    registry, without_privacy = EntityRegistry(), EntityRegistry()
    registry.load_json(labels)
    for e in entries:
        if not e["label"].startswith(PRIVACY_TOOL_LABELS):
            without_privacy.add(e["address"], e["label"], e["category"], e["source"])
    options: dict[str, Any] = {"read_internal": True} if read_internal else {}
    cache = CountingCache(cache_path)
    try:
        async with EtherscanFetcher(api_key=api_key, cache=cache, transport=transport, rate_per_sec=rate,
                                    **options) as f:
            result = await f.trace(address, max_hops=hops, max_nodes=max_nodes,
                                   is_terminal=lambda x: registry.lookup(x) is not None,
                                   time_budget_s=time_budget_s)
            case = build_case(result.graph, result.root, hops, registry)
            other = case if len(without_privacy) == len(registry) else build_case(
                result.graph, result.root, hops, without_privacy)
            asked, hits = cache.asked, cache.hits
            try:  # after the timed trace, so it cannot use up the budget
                contract: bool | None = await f.is_contract(address)
            except Exception:  # noqa: BLE001 - only a subgroup label
                contract = None
    finally:
        cache.close()
    return {"risk_score": int(case["risk_score"]), "risk_score_without_privacy_tools": int(other["risk_score"]),
            "heuristics": sorted({x["heuristic_id"] for x in case["findings"]}),
            "outbound_transfers": int(case["seed_profile"].get("outbound_transfers", 0)),
            "is_contract": contract, "stop_reason": result.stop_reason,
            "root_saturated": bool(result.root_saturated), "rows_rejected": int(result.rows_rejected),
            "internal_status": str(result.meta().get("internal_status", "not_read")),
            "elapsed_s": round(result.elapsed_s, 2), "requests": asked,
            "from_cache": hits, "api_calls": result.api_calls}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--code-root", type=Path, required=True)
    p.add_argument("--labels", type=Path, required=True)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--hops", type=int, required=True)
    p.add_argument("--max-nodes", type=int, required=True)
    p.add_argument("--time-budget", type=float, required=True)
    p.add_argument("--rate", type=float, required=True)
    p.add_argument("--read-internal", action="store_true")
    a = p.parse_args()
    root = a.code_root.resolve()
    sys.path.insert(0, str(root))
    import backend.fetcher as fetcher

    if root not in Path(fetcher.__file__).resolve().parents:
        raise SystemExit("backend was not imported from --code-root")
    try:
        out = asyncio.run(trace_wallet(sys.stdin.read().strip(), a.labels, a.cache, a.hops, a.max_nodes,
                                       a.time_budget, a.rate, read_internal=a.read_internal))
    except Exception as exc:  # noqa: BLE001 - reported to the runner, which retries
        text = fetcher.redact(f"{type(exc).__name__}: {exc}", os.getenv("ETHERSCAN_API_KEY"))
        print(json.dumps({"error": re.sub(r"0x[0-9a-fA-F]{40,}", "<hex>", text)[:200]}))
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

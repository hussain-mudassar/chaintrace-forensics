"""CLI entrypoint: ``python -m backend.cli trace <address> --hops 2``."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import TextIO

import httpx

from backend.cache import DEFAULT_CACHE_PATH, ResponseCache
from backend.fetcher import EtherscanFetcher, TraceResult, summarize


def _fmt_ts(ts: int | None) -> str:
    if ts is None:
        return "n/a"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _fmt_dec(v: Decimal) -> str:
    s = format(v.normalize(), "f")
    return s if s else "0"


def render_summary(result: TraceResult) -> str:
    s = summarize(result.root, result.transfers)
    hops = Counter(result.hop_of.values())
    lines = [
        "=" * 64,
        "CHAINTRACE DFIR :: PHASE 1 TRACE",
        "=" * 64,
        f"Target address        : {s.address}",
        f"Max hops              : {result.max_hops}",
        f"Total transactions    : {s.total_transactions}",
        f"Unique counterparties : {s.unique_counterparties}",
        f"ETH outflow           : {_fmt_dec(s.eth_outflow)} ETH",
        f"ETH inflow            : {_fmt_dec(s.eth_inflow)} ETH",
        "Token outflow         :" + ("" if s.token_outflow else " none"),
    ]
    for sym, amt in s.token_outflow.items():
        lines.append(f"  - {sym:<18}: {_fmt_dec(amt)}")
    lines += [
        f"First activity        : {_fmt_ts(s.first_activity)}",
        f"Last activity         : {_fmt_ts(s.last_activity)}",
        "-" * 64,
        f"Graph                 : {result.graph.number_of_nodes()} addresses, "
        f"{result.graph.number_of_edges()} transfers",
    ]
    for h in sorted(hops):
        lines.append(f"  hop {h}               : {hops[h]} address(es) expanded")
    lines.append("=" * 64)
    return "\n".join(lines)


async def run_trace(
    address: str,
    hops: int,
    cache_path: str,
    api_key: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    rate_per_sec: float = 4.0,
) -> TraceResult:
    cache = ResponseCache(cache_path)
    try:
        async with EtherscanFetcher(
            api_key=api_key, cache=cache, transport=transport, rate_per_sec=rate_per_sec
        ) as f:
            return await f.trace(address, max_hops=hops)
    finally:
        cache.close()


def main(argv: list[str] | None = None, out: TextIO = sys.stdout, transport: httpx.AsyncBaseTransport | None = None) -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    parser = argparse.ArgumentParser(prog="chaintrace", description="ChainTrace DFIR")
    sub = parser.add_subparsers(dest="command", required=True)
    t = sub.add_parser("trace", help="Trace fund flow from an address")
    t.add_argument("address")
    t.add_argument("--hops", type=int, default=2, choices=[1, 2, 3])
    t.add_argument("--cache", default=str(DEFAULT_CACHE_PATH))
    args = parser.parse_args(argv)

    api_key = os.getenv("ETHERSCAN_API_KEY", "")
    if not api_key and transport is None:
        print("warning: ETHERSCAN_API_KEY not set; only cached data will succeed", file=sys.stderr)
    result = asyncio.run(run_trace(args.address, args.hops, args.cache, api_key, transport))
    print(render_summary(result), file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

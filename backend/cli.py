"""CLI entrypoint: ``python -m backend.cli trace <address> --hops 2``."""

from __future__ import annotations

import argparse
import json
import asyncio
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Callable, TextIO

import httpx

from backend.cache import DEFAULT_CACHE_PATH, ResponseCache
from backend.entities import DEFAULT_ENTITY_DIR, load_default_registry
from backend.fetcher import EtherscanError, EtherscanFetcher, TraceResult, is_address, redact, summarize
from backend.heuristics import AnalysisReport, analyze
from backend.report import build_case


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
        "CHAINTRACE :: TRACE",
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
    if result.partial:
        m = result.meta()
        lines.append(f"PARTIAL TRACE         : stop_reason={m['stop_reason']}, {m['elapsed_s']}s, "
                     f"{m['nodes_expanded']} expanded, {m['nodes_not_expanded']} not expanded "
                     f"({m['hubs_not_expanded']} hub(s))")
    if result.internal_status in ("failed", "timed_out"):
        lines.append(f"INCOMPLETE            : internal transactions {result.internal_status.replace('_', ' ')}; "
                     "ETH sent by contract code may be missing")
    for h in sorted(hops):
        lines.append(f"  hop {h}               : {hops[h]} address(es) expanded")
    lines.append("=" * 64)
    return "\n".join(lines)


def render_analysis(report: AnalysisReport) -> str:
    lines = [f"RISK SCORE            : {report.risk_score}/100",
             f"Findings              : {len(report.findings)}"]
    for f in report.findings:
        lines.append(f"  [{f.severity.upper():<8}] {f.heuristic_id:<13} hop {f.hop_depth} "
                     f"conf {f.confidence:.2f} :: {f.description}")
        for ev in f.evidence[:5]:
            lines.append(f"      {_fmt_ts(ev['timestamp'])}  {ev['tx_hash']}  {ev['value']} {ev['asset']}  ({ev['role']})")
        if len(f.evidence) > 5:
            lines.append(f"      ... {len(f.evidence) - 5} more evidence transfer(s)")
    lines.append("Entity hits           :" + ("" if report.entity_hits else " none"))
    for h in report.entity_hits:
        t = f"{h['time_from_seed_s']}s from seed" if h["time_from_seed_s"] is not None else "timing n/a"
        lines.append(f"  - {h['category']:<8} {h['label']} ({h['address']}) hop {h['hop_depth']}, {t}")
    lines.append("=" * 64)
    return "\n".join(lines)


async def run_trace(
    address: str,
    hops: int,
    cache_path: str,
    api_key: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    rate_per_sec: float | None = None,
    is_terminal: Callable[[str], bool] | None = None,
) -> TraceResult:
    cache = ResponseCache(cache_path)
    try:
        async with EtherscanFetcher(
            api_key=api_key, cache=cache, transport=transport, rate_per_sec=rate_per_sec, read_internal=True
        ) as f:
            return await f.trace(address, max_hops=hops, is_terminal=is_terminal)
    finally:
        cache.close()


def _address_arg(value: str) -> str:
    if not is_address(value):
        raise argparse.ArgumentTypeError("address must match ^0x[0-9a-fA-F]{40}$")
    return value.lower()


def main(argv: list[str] | None = None, out: TextIO = sys.stdout, transport: httpx.AsyncBaseTransport | None = None) -> int:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    parser = argparse.ArgumentParser(prog="chaintrace", description="ChainTrace")
    sub = parser.add_subparsers(dest="command", required=True)
    t = sub.add_parser("trace", help="Trace fund flow from an address")
    t.add_argument("address", type=_address_arg)
    t.add_argument("--hops", type=int, default=2, choices=[1, 2, 3, 4],
                   help="trace depth (default 2; up to 4 locally, same time and node budgets)")
    t.add_argument("--cache", default=str(DEFAULT_CACHE_PATH))
    t.add_argument("--entities", default=str(DEFAULT_ENTITY_DIR), help="entity label directory")
    t.add_argument("--out", default=None, help="write full JSON forensic case report here")
    args = parser.parse_args(argv)

    api_key = os.getenv("ETHERSCAN_API_KEY", "")
    if not api_key and transport is None:
        print("warning: ETHERSCAN_API_KEY not set; only cached data will succeed", file=sys.stderr)
    registry = load_default_registry(args.entities)
    try:
        result = asyncio.run(run_trace(args.address, args.hops, args.cache, api_key, transport,
                                       is_terminal=lambda a: registry.lookup(a) is not None))
    except EtherscanError as exc:
        print(f"error: Etherscan request failed ({redact(str(exc), api_key)}). "
              "Check ETHERSCAN_API_KEY and network access; cached data is used when available.", file=sys.stderr)
        return 2
    report = analyze(result.graph, result.root, registry, result.max_hops)
    print(render_summary(result), file=out)
    print(render_analysis(report), file=out)
    if args.out:
        case = build_case(result.graph, result.root, result.max_hops, registry,
                          meta={"source": "etherscan-v2", **result.meta()}, analysis=report)
        Path(args.out).write_text(json.dumps(case, indent=2, sort_keys=True) + "\n")
        print(f"Case report written to {args.out}", file=out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

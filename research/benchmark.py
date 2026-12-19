"""Benchmark the ChainTrace pipeline on drainer vs control wallets.

    python -m research.benchmark --synthetic
    python -m research.benchmark --live --controls research/control_addresses.txt

Both modes write ``research/results/benchmark_metrics.csv`` and
``research/results/summary_stats.json`` with the same schema.

``--synthetic`` builds 30 drainer and 30 control wallets from a seeded random
generator and runs the real heuristic engine on their trace graphs. The
behaviour mixes and timing distributions below are modelling ASSUMPTIONS
chosen to resemble commonly reported drainer/laundering patterns; they are not
fitted to a measured dataset. Results from this mode demonstrate the pipeline
and must be labelled synthetic wherever they are reported.

``--live`` traces real addresses through Etherscan (cached): drainer seeds are
darklisted addresses from ``data/entities/`` (run ``scripts/fetch_datasets.py``
first); control addresses must be supplied in a file, one per line, because
there is no trustworthy public list of benign wallets to default to.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import random
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from backend.cache import DEFAULT_CACHE_PATH, ResponseCache
from backend.entities import DEFAULT_ENTITY_DIR, EntityRegistry, load_default_registry
from backend.fetcher import EtherscanFetcher, redact
from backend.report import build_case
from backend.synthetic import Transfer, addr, build_graph
from research.metrics import (DETECTION_THRESHOLD, WalletMetrics, metrics_from_case, summarize,
                              write_metrics_csv, write_summary)

RESULTS_DIR = Path("research/results")
METRICS_FILE = "benchmark_metrics.csv"
SUMMARY_FILE = "summary_stats.json"
N_PER_GROUP = 30
TRACE_HOPS = 2  # same depth as the live product (nodes at most 2 transfers from the seed)
DEFAULT_SEED = 20261210
_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")

# Verified exits from data/entities/known_entities.json
TORNADO = {"0.1": "0x12d66f87a04a9e220743712ce6d9bb1b5616b8fc", "1": "0x47ce0c6ed5b0ce3d3a51fdb1c52dc66a7c3c2936",
           "10": "0x910cbd523d972eb0a6f4cae4618ad62622b39dbf", "100": "0xa160cdab225685da1d56aa342ad8841c3b53f291"}
BRIDGES = ("0x5c7bcd6e7de5423a257d81b442095a1a6ced35c5", "0xb8901acb165ed027e32754e0ffe830802919727f")
# Synthetic-only labels (sha256-derived addresses): there is no verified CEX deposit in the seed file.
SYNTH_CEX = tuple(addr(f"bench-cex-deposit-{i}") for i in range(4))
SYNTH_DARK = tuple(addr(f"bench-darklist-{i}") for i in range(3))

# ---- synthetic behaviour model (assumptions, see module docstring) -------------------------
DRAINER_MIX: tuple[tuple[str, float], ...] = (
    ("split_to_mixer", 0.30), ("peel_to_bridge", 0.20), ("direct_cex", 0.20),
    ("darklist_handoff", 0.15), ("slow_hold", 0.15))
CONTROL_MIX: tuple[tuple[str, float], ...] = (
    ("retail", 0.45), ("cex_user", 0.25), ("defi_bridge", 0.15), ("payroll", 0.15))
MIN, HOUR, DAY = 60, 3600, 86_400


def synthetic_registry(entity_dir: Path = DEFAULT_ENTITY_DIR) -> EntityRegistry:
    # Committed seed labels only: downloaded darklists must not change synthetic results.
    reg = EntityRegistry()
    known = Path(entity_dir) / "known_entities.json"
    if known.is_file():
        reg.load_json(known)
    for i, a in enumerate(SYNTH_CEX):
        reg.add(a, f"SYNTHETIC CEX deposit {i}", "cex", "synthetic benchmark label")
    for i, a in enumerate(SYNTH_DARK):
        reg.add(a, f"SYNTHETIC darklisted drainer {i}", "darklist", "synthetic benchmark label")
    return reg


def _pick(rng: random.Random, mix: tuple[tuple[str, float], ...]) -> str:
    x, acc = rng.random(), 0.0
    for name, w in mix:
        acc += w
        if x < acc:
            return name
    return mix[-1][0]


def _lognormal_s(rng: random.Random, median_s: float, sigma: float) -> int:
    return max(5, int(rng.lognormvariate(math.log(median_s), sigma)))


def _eth(x: float) -> str:
    return f"{max(x, 0.0001):.4f}".rstrip("0").rstrip(".")


@dataclass
class _Builder:
    prefix: str
    transfers: list[Transfer]

    def add(self, ts: int, frm: str, to: str, value: float | str, asset: str = "ETH") -> None:
        v = value if isinstance(value, str) else _eth(value)
        self.transfers.append((f"{self.prefix}-{len(self.transfers)}", ts, frm, to, v, asset))


def _tornado_pool(amount: float) -> tuple[str, float]:
    for denom in ("100", "10", "1", "0.1"):
        if amount >= float(denom):
            return TORNADO[denom], float(denom)
    return TORNADO["0.1"], 0.1


def synth_drainer(i: int, seed: int) -> tuple[str, list[Transfer], str]:
    # Seeded PRNG for reproducible synthetic data, not a security use.
    rng = random.Random(f"{seed}-drainer-{i}")  # nosec B311
    d = addr(f"bench-drainer-{i}")
    b = _Builder(f"bd{i}", [])
    t = 1_672_531_200 + rng.randint(0, 700 * DAY)  # 2023-01-01 .. late 2024
    total = 0.0
    for v in range(rng.randint(1, 5)):  # victims drained in a burst
        amt = round(rng.lognormvariate(math.log(1.5), 1.0), 4)
        b.add(t, addr(f"bench-d{i}-victim{v}"), d, amt)
        if rng.random() < 0.4:
            b.add(t + 15, addr(f"bench-d{i}-victim{v}"), d, str(rng.randint(500, 40_000)), "USDT")
        total += amt
        t += rng.randint(30, 20 * MIN)
    kind = _pick(rng, DRAINER_MIX)
    if kind == "split_to_mixer":
        k = rng.randint(4, 8)
        t += _lognormal_s(rng, 4 * MIN, 0.8)
        mules = [addr(f"bench-d{i}-mule{m}") for m in range(k)]
        share = total * 0.97 / k
        for m in mules:
            b.add(t, d, m, share)
            t += rng.randint(20, 150)
        for m in mules:
            tm = t + _lognormal_s(rng, 25 * MIN, 1.0)
            left = share
            while left >= 0.1:
                pool, denom = _tornado_pool(left)
                b.add(tm, m, pool, denom)
                left -= denom
                tm += rng.randint(30, 10 * MIN)
    elif kind == "peel_to_bridge":
        # sweep to a fresh wallet, then each hop forwards 85-95% and peels off the rest
        t += _lognormal_s(rng, 30 * MIN, 1.0)
        amt = total * 0.99
        cur = addr(f"bench-d{i}-peel0")
        b.add(t, d, cur, amt)
        steps = rng.randint(2, 4)
        for step in range(1, steps + 1):
            t += _lognormal_s(rng, 2 * HOUR, 0.7)
            fwd = amt * rng.uniform(0.85, 0.95)
            nxt = rng.choice(BRIDGES) if step == steps else addr(f"bench-d{i}-peel{step}")
            b.add(t, cur, nxt, fwd)
            b.add(t + 40, cur, addr(f"bench-d{i}-side{step}"), amt - fwd)
            cur, amt = nxt, fwd
    elif kind == "direct_cex":
        t += _lognormal_s(rng, 15 * MIN, 1.0)
        if rng.random() < 0.5:
            mid = addr(f"bench-d{i}-relay")
            b.add(t, d, mid, total * 0.99)
            t += _lognormal_s(rng, 6 * MIN, 0.8)
            b.add(t, mid, rng.choice(SYNTH_CEX), total * 0.985)
        else:
            b.add(t, d, rng.choice(SYNTH_CEX), total * 0.99)
    elif kind == "darklist_handoff":
        t += _lognormal_s(rng, 3 * MIN, 0.8)
        b.add(t, d, rng.choice(SYNTH_DARK), total * 0.8)
        b.add(t + 30, d, addr(f"bench-d{i}-fee"), total * 0.19)
    else:  # slow_hold: evasive, waits days and moves to fresh wallets only
        t += rng.randint(3, 20) * DAY
        for m in range(rng.randint(1, 2)):
            b.add(t, d, addr(f"bench-d{i}-cold{m}"), total * 0.49)
            t += rng.randint(2, 30) * HOUR
    return d, b.transfers, kind


def synth_control(i: int, seed: int) -> tuple[str, list[Transfer], str]:
    # Seeded PRNG for reproducible synthetic data, not a security use.
    rng = random.Random(f"{seed}-control-{i}")  # nosec B311
    w = addr(f"bench-control-{i}")
    b = _Builder(f"bc{i}", [])
    t = 1_672_531_200 + rng.randint(0, 700 * DAY)
    kind = _pick(rng, CONTROL_MIX)
    exchange_out = addr("bench-exchange-withdrawals")  # unlabelled hot wallet
    months = rng.randint(2, 6)
    for mth in range(months):
        b.add(t + mth * 30 * DAY, exchange_out, w, rng.uniform(0.5, 4))
    for p in range(rng.randint(3, 10)):
        b.add(t + rng.randint(1, months * 30) * DAY + rng.randint(0, DAY),
              w, addr(f"bench-c{i}-merchant{p % 4}"), rng.uniform(0.01, 0.4))
    if kind == "cex_user":
        b.add(t + rng.randint(5, 60) * DAY, w, rng.choice(SYNTH_CEX), rng.uniform(0.3, 2))
    elif kind == "defi_bridge":
        ts = t + rng.randint(5, 60) * DAY
        router = addr(f"bench-c{i}-dex-router")
        b.add(ts, w, router, 1.0)
        b.add(ts + 12, router, w, str(rng.randint(1000, 3000)), "USDC")
        b.add(ts + rng.randint(1, 10) * DAY, w, rng.choice(BRIDGES), rng.uniform(0.2, 1.5))
    elif kind == "payroll":
        ts = t + rng.randint(5, 60) * DAY
        for e in range(rng.randint(4, 10)):
            b.add(ts + e * rng.randint(20, 90), w, addr(f"bench-c{i}-employee{e}"), rng.uniform(0.2, 0.6))
    return w, b.transfers, kind


def run_synthetic(seed: int = DEFAULT_SEED, n: int = N_PER_GROUP,
                  entity_dir: Path = DEFAULT_ENTITY_DIR) -> tuple[list[WalletMetrics], dict[str, Any]]:
    registry = synthetic_registry(entity_dir)
    rows: list[WalletMetrics] = []
    archetypes: dict[str, dict[str, int]] = {"drainer": {}, "control": {}}
    gens: tuple[tuple[str, Callable[[int, int], tuple[str, list[Transfer], str]]], ...] = (
        ("drainer", synth_drainer), ("control", synth_control))
    for group, gen in gens:
        for i in range(n):
            root, transfers, kind = gen(i, seed)
            archetypes[group][kind] = archetypes[group].get(kind, 0) + 1
            case = build_case(build_graph(root, transfers, TRACE_HOPS), root, TRACE_HOPS, registry)
            rows.append(metrics_from_case(case, group))
    meta = {"mode": "synthetic", "synthetic": True, "seed": seed, "trace_hops": TRACE_HOPS,
            "archetypes": {g: dict(sorted(a.items())) for g, a in archetypes.items()},
            "note": "Synthetic wallets from an assumed behaviour model; not measured on-chain data."}
    return rows, meta


def _read_addresses(path: Path) -> list[str]:
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        a = line.split("#", 1)[0].strip()
        if a and _ADDR_RE.match(a) and a.lower() not in out:
            out.append(a.lower())
    return out


async def run_live(controls_file: Path, n: int = N_PER_GROUP, hops: int = 2,
                   entity_dir: Path = DEFAULT_ENTITY_DIR, cache_path: Path = DEFAULT_CACHE_PATH,
                   api_key: str | None = None, transport: Any = None,
                   rate_per_sec: float = 4.0) -> tuple[list[WalletMetrics], dict[str, Any]]:
    registry = load_default_registry(entity_dir)
    darklist = sorted(a for a in registry._by_addr if registry._by_addr[a].category == "darklist")
    if not darklist:
        raise SystemExit("no darklisted addresses in data/entities/; run scripts/fetch_datasets.py first")
    seeds = darklist[:n]
    controls = _read_addresses(controls_file)[:n]
    rows: list[WalletMetrics] = []
    failures: list[dict[str, str]] = []
    cache = ResponseCache(cache_path)
    try:
        async with EtherscanFetcher(api_key=api_key, cache=cache, transport=transport,
                                    rate_per_sec=rate_per_sec) as f:
            for group, addrs in (("drainer", seeds), ("control", controls)):
                for a in addrs:
                    try:
                        result = await f.trace(a, max_hops=hops)
                    except Exception as exc:  # noqa: BLE001 - one bad wallet must not sink the run
                        failures.append({"address": a, "group": group, "error": redact(str(exc), api_key)[:200]})
                        continue
                    case = build_case(result.graph, result.root, hops, registry)
                    rows.append(metrics_from_case(case, group))
    finally:
        cache.close()
    meta = {"mode": "live", "synthetic": False, "trace_hops": hops, "chain_id": 1,
            "drainer_source": "darklist entries in data/entities/ (sorted, first n)",
            "control_source": str(controls_file), "failures": failures}
    return rows, meta


def save(rows: list[WalletMetrics], meta: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    write_metrics_csv(rows, out_dir / METRICS_FILE)
    summary = summarize(rows, meta, DETECTION_THRESHOLD)
    write_summary(summary, out_dir / SUMMARY_FILE)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChainTrace research benchmark")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--synthetic", action="store_true", help="offline, deterministic 60-wallet dataset")
    mode.add_argument("--live", action="store_true", help="trace real addresses via Etherscan V2")
    parser.add_argument("--controls", type=Path, help="(live) file of control addresses, one per line")
    parser.add_argument("--hops", type=int, default=2, choices=[1, 2], help="(live) trace depth")
    parser.add_argument("--n", type=int, default=N_PER_GROUP, help="wallets per group")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="(synthetic) generator seed")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    if args.synthetic:
        rows, meta = run_synthetic(args.seed, args.n)
    else:
        try:
            from dotenv import load_dotenv

            load_dotenv()
        except ImportError:
            pass
        if not os.getenv("ETHERSCAN_API_KEY"):
            parser.error("--live needs ETHERSCAN_API_KEY in .env")
        if args.controls is None:
            parser.error("--live needs --controls FILE (one control address per line)")
        rows, meta = asyncio.run(run_live(args.controls, args.n, args.hops))
    summary = save(rows, meta, args.out)
    c = summary["classification"]
    print(f"[{meta['mode']}] {len(rows)} wallets -> {args.out / METRICS_FILE}, {args.out / SUMMARY_FILE}")
    print(f"threshold risk>={DETECTION_THRESHOLD}: precision {c['precision']:.3f}  recall {c['recall']:.3f}  "
          f"F1 {c['f1']:.3f}  (TP {c['tp']} FP {c['fp']} FN {c['fn']} TN {c['tn']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

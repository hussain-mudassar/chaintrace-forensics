"""Benchmark the ChainTrace pipeline on drainer vs control wallets.

    python -m research.benchmark --synthetic
    python -m research.benchmark --live [--controls research/control_addresses.txt]

``--synthetic`` writes ``research/results/benchmark_metrics.csv`` and
``summary_stats.json``; ``--live`` writes ``live_metrics.json`` and
``live_metrics.csv`` next to them and never overwrites the synthetic files.

``--synthetic`` builds 30 drainer and 30 control wallets from a seeded random
generator and runs the real heuristic engine on their trace graphs. The
behaviour mixes and timing distributions below are modelling ASSUMPTIONS
chosen to resemble commonly reported drainer/laundering patterns; they are not
fitted to a measured dataset. Results from this mode demonstrate the pipeline
and must be labelled synthetic wherever they are reported.

``--live`` traces real addresses through Etherscan (cached) with the API's
budgets: positives are a seeded sample of darklisted addresses from
``data/entities/`` (run ``scripts/fetch_datasets.py`` first); controls come
from a file, one per line, selected by the criteria in ``research/CONTROLS.md``
(there is no trustworthy public list of benign wallets to default to) and
screened automatically for exchanges, labelled entities and hubs.

``--labels clean`` (the default) gives the detector ``known_entities.json`` only; the darklists, which are
the ground truth, then serve only to pick positives and screen controls. ``--labels with-darklists`` is what
every live run up to live_metrics_v2 used. The choice and the SHA-256 of each file are recorded in the results.
The held-out test set has its own one-run protocol: research/heldout_run.py and research/HELDOUT.md.
"""

from __future__ import annotations

import argparse
import dataclasses
import asyncio
import json
import math
import os
import random
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from backend.cache import DEFAULT_CACHE_PATH, ResponseCache
from backend.entities import (DEFAULT_ENTITY_DIR, EntityRegistry, label_file_hashes, load_default_registry,
                              load_detection_registry)
from backend.fetcher import EtherscanFetcher, default_rate_per_sec, redact
from types import SimpleNamespace

from backend.heuristics import RISK_WEIGHTS, compute_risk_score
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


# Why a synthetic drainer of each archetype goes undetected (reported per miss, by archetype).
MISS_REASONS: dict[str, str] = {
    "direct_cex": "CEX-only exit (medium weight stays below the threshold)",
    "slow_hold": "Slow drainer (waits days; no heuristic fires)",
    "peel_to_bridge": "Exit beyond traced depth (bridge past hop 2)",
    "split_to_mixer": "Mules reach no mixer within traced depth",
    "darklist_handoff": "Darklist hand-off below threshold",
}


SENSITIVITY_FILE = "sensitivity.json"
SENSITIVITY_THRESHOLDS: tuple[int, ...] = (25, 40, 55)


def _f1_at(scored: list[tuple[str, int]], threshold: int) -> dict[str, Any]:
    tp = sum(1 for g, r in scored if g == "drainer" and r >= threshold)
    fp = sum(1 for g, r in scored if g == "control" and r >= threshold)
    fn = sum(1 for g, r in scored if g == "drainer" and r < threshold)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"threshold": threshold, "precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4),
            "tp": tp, "fp": fp, "fn": fn}


# what compute_risk_score reads from a finding
SCORED_FIELDS: tuple[str, ...] = ("heuristic_id", "severity", "confidence", "evidence")


def sensitivity(cases: list[tuple[str, list[dict[str, Any]]]]) -> dict[str, Any]:
    """F1 at thresholds 25/40/55, and at the detection threshold with every weight (and each one) scaled by +-20%."""
    def score_all(weights: dict[str, float]) -> list[tuple[str, int]]:
        return [(g, compute_risk_score([SimpleNamespace(**f) for f in fs], weights)) for g, fs in cases]

    base = score_all(RISK_WEIGHTS)
    variants: list[dict[str, Any]] = []
    for factor in (0.8, 1.2):
        variants.append({"weights": f"all x{factor}",
                         **_f1_at(score_all({k: v * factor for k, v in RISK_WEIGHTS.items()}), DETECTION_THRESHOLD)})
        for sev in RISK_WEIGHTS:
            w = {**RISK_WEIGHTS, sev: RISK_WEIGHTS[sev] * factor}
            variants.append({"weights": f"{sev} x{factor}", **_f1_at(score_all(w), DETECTION_THRESHOLD)})
    return {"note": "Synthetic benchmark only; rescored from the same findings.",
            "weights": dict(RISK_WEIGHTS),
            "thresholds": [_f1_at(base, t) for t in SENSITIVITY_THRESHOLDS],
            "weight_variants_at_threshold": variants}


def run_synthetic(seed: int = DEFAULT_SEED, n: int = N_PER_GROUP,
                  entity_dir: Path = DEFAULT_ENTITY_DIR) -> tuple[list[WalletMetrics], dict[str, Any]]:
    registry = synthetic_registry(entity_dir)
    rows: list[WalletMetrics] = []
    archetypes: dict[str, dict[str, int]] = {"drainer": {}, "control": {}}
    misses: dict[str, int] = {}
    false_pos: dict[str, int] = {}
    scored: list[tuple[str, list[dict[str, Any]]]] = []
    gens: tuple[tuple[str, Callable[[int, int], tuple[str, list[Transfer], str]]], ...] = (
        ("drainer", synth_drainer), ("control", synth_control))
    for group, gen in gens:
        for i in range(n):
            root, transfers, kind = gen(i, seed)
            archetypes[group][kind] = archetypes[group].get(kind, 0) + 1
            case = build_case(build_graph(root, transfers, TRACE_HOPS), root, TRACE_HOPS, registry)
            row = metrics_from_case(case, group)
            rows.append(row)
            scored.append((group, [{k: f[k] for k in SCORED_FIELDS} for f in case["findings"]]))
            if group == "drainer" and not row.detected:
                misses[MISS_REASONS[kind]] = misses.get(MISS_REASONS[kind], 0) + 1
            elif group == "control" and row.detected:
                false_pos[kind] = false_pos.get(kind, 0) + 1
    meta = {"mode": "synthetic", "synthetic": True, "seed": seed, "trace_hops": TRACE_HOPS,
            "archetypes": {g: dict(sorted(a.items())) for g, a in archetypes.items()},
            "misses_by_reason": dict(sorted(misses.items(), key=lambda kv: (-kv[1], kv[0]))),
            "false_positives_by_archetype": dict(sorted(false_pos.items())),
            "sensitivity": sensitivity(scored),
            "note": "Synthetic wallets from an assumed behaviour model; not measured on-chain data."}
    return rows, meta


def _read_addresses(path: Path) -> list[str]:
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        a = line.split("#", 1)[0].strip()
        if a and _ADDR_RE.match(a) and a.lower() not in out:
            out.append(a.lower())
    return out


LIVE_JSON = "live_metrics.json"
LIVE_CSV = "live_metrics.csv"
LIVE_TIME_BUDGET_S = 35.0  # same budget as the deployed API
LIVE_MAX_NODES = 150
LABEL_MODES: tuple[str, ...] = ("clean", "with-darklists")
HEURISTIC_IDS: tuple[str, ...] = ("FANOUT", "PEELING_CHAIN", "RAPID_EXIT", "COLLECT_SWEEP", "SPLIT_SWEEP",
                                  "CROWD_COLLECTOR", "WALLET_PROFILE", "ENTITY_MATCH")


def sample_positives(registry: EntityRegistry, n: int, seed: int = DEFAULT_SEED) -> list[str]:
    """A seeded random sample of darklisted addresses (not just the lowest-sorted ones)."""
    darklist = sorted(a for a, e in registry._by_addr.items() if e.category == "darklist")
    if len(darklist) <= n:
        return darklist
    return sorted(random.Random(f"{seed}-live-positives").sample(darklist, n))  # nosec B311


def _rate(k: int, n: int) -> float:
    return round(k / n, 4) if n else 0.0


async def run_live(controls_file: Path, n: int = N_PER_GROUP, hops: int = 2,
                   entity_dir: Path = DEFAULT_ENTITY_DIR, cache_path: Path = DEFAULT_CACHE_PATH,
                   api_key: str | None = None, transport: Any = None,
                   rate_per_sec: float | None = None, seed: int = DEFAULT_SEED,
                   time_budget_s: float = LIVE_TIME_BUDGET_S, drainers: list[str] | None = None,
                   control_list: list[str] | None = None,
                   split: str | None = None,
                   labels: str = "with-darklists", read_internal: bool = True) -> tuple[list[WalletMetrics], dict[str, Any]]:
    """Trace real addresses: darklisted positives vs. an analyst-supplied control list.

    Controls are screened: an address in the entity registry (exchange, bridge,
    mixer, darklist) or one whose own history fills its page cap (a hub) is
    excluded and logged, so the control group holds ordinary wallets only.
    The seed's own darklist label never contributes to its score
    (ENTITY_MATCH skips the root), so positives are not detected by lookup.

    ``labels``: which labels the detector sees (see the module docstring). The
    command line defaults to ``clean``; this function keeps the historical mode.
    ``rate_per_sec``: None means ``CHAINTRACE_RATE_PER_SEC`` or 2.8.
    ``read_internal``: read the seed's internal transactions, as the API and CLI do.
    A full internal list counts as a full history, so it can also exclude a control.
    """
    rate = default_rate_per_sec() if rate_per_sec is None else rate_per_sec
    if labels not in LABEL_MODES:
        raise ValueError(f"labels must be one of {LABEL_MODES}")
    registry = load_default_registry(entity_dir)  # ground truth and control screening
    detection = load_detection_registry(entity_dir) if labels == "clean" else registry
    seeds = drainers if drainers is not None else sample_positives(registry, n, seed)
    if not seeds:
        raise SystemExit("no darklisted addresses in data/entities/; run scripts/fetch_datasets.py first")
    controls = control_list if control_list is not None else _read_addresses(controls_file)
    rows: list[WalletMetrics] = []
    traces: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    excluded: list[dict[str, str]] = []
    cache = ResponseCache(cache_path)
    try:
        async with EtherscanFetcher(api_key=api_key, cache=cache, transport=transport,
                                    rate_per_sec=rate, read_internal=read_internal) as f:
            for group, addrs in (("drainer", seeds), ("control", controls)):
                kept = 0
                for a in addrs:
                    if kept >= n:
                        break
                    if group == "control" and registry.lookup(a) is not None:
                        excluded.append({"address": a, "reason": f"in registry ({registry.lookup(a).category})"})  # type: ignore[union-attr]
                        continue
                    try:
                        result = await f.trace(a, max_hops=hops, max_nodes=LIVE_MAX_NODES,
                                               is_terminal=lambda x: detection.lookup(x) is not None,
                                               time_budget_s=time_budget_s)
                    except Exception as exc:  # noqa: BLE001 - one bad wallet must not sink the run
                        failures.append({"address": a, "group": group, "error": redact(str(exc), api_key)[:200]})
                        continue
                    if group == "control" and result.root_saturated:
                        excluded.append({"address": a, "reason": "hub: own history fills the page cap"})
                        continue
                    kept += 1
                    print(f"[{group} {kept}/{len(addrs)}] {a} {result.elapsed_s:.1f}s calls={result.api_calls} "
                          f"stop={result.stop_reason}", file=sys.stderr, flush=True)
                    case = build_case(result.graph, result.root, hops, detection)
                    rows.append(metrics_from_case(case, group))
                    fired = sorted({fd["heuristic_id"] for fd in case["findings"]})
                    outbound = int(case["seed_profile"].get("outbound_transfers", 0))
                    traces.append({"address": a, "group": group, "elapsed_s": round(result.elapsed_s, 2),
                                   "api_calls": result.api_calls, "stop_reason": result.stop_reason,
                                   "nodes": len(result.hop_of), "risk_score": case["risk_score"],
                                   "heuristics": fired, "outbound_transfers": outbound,
                                   "internal_status": result.meta()["internal_status"],
                                   "rows_rejected": result.rows_rejected,
                                   "receive_only": outbound == 0})
    finally:
        cache.close()
    meta = {"mode": "live", "synthetic": False, "trace_hops": hops, "chain_id": 1, "seed": seed,
            "time_budget_s": time_budget_s, "max_nodes": LIVE_MAX_NODES,
            "drainer_source": "seeded random sample of darklist entries in data/entities/ (MEW + forta)",
            "control_source": str(controls_file), "controls_excluded": excluded, "failures": failures,
            "split": split, "labels": labels, "read_internal": read_internal, "rate_per_sec": rate,
            "label_file_sha256": label_file_hashes(entity_dir, detection_only=labels == "clean"),
            "screening_file_sha256": label_file_hashes(entity_dir)}
    return rows, {**meta, "traces": traces}


SWEEP_THRESHOLDS: tuple[int, ...] = tuple(range(5, 100, 5))


def threshold_sweep(traces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Precision, recall, F1 and false-positive rate at each candidate threshold (drainer = positive)."""
    out = []
    for t in SWEEP_THRESHOLDS:
        tp = sum(1 for x in traces if x["group"] == "drainer" and x["risk_score"] >= t)
        fp = sum(1 for x in traces if x["group"] == "control" and x["risk_score"] >= t)
        fn = sum(1 for x in traces if x["group"] == "drainer" and x["risk_score"] < t)
        tn = sum(1 for x in traces if x["group"] == "control" and x["risk_score"] < t)
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        out.append({"threshold": t, "precision": round(p, 4), "recall": round(r, 4),
                    "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
                    "false_positive_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0})
    return out


def live_report(rows: list[WalletMetrics], meta: dict[str, Any],
                threshold: int = DETECTION_THRESHOLD) -> dict[str, Any]:
    """The live_metrics.json payload: classification plus timing, partial-trace and firing rates."""
    traces: list[dict[str, Any]] = meta["traces"]
    rows = [dataclasses.replace(r, detected=r.risk_score >= threshold) for r in rows]
    summary = summarize(rows, {k: v for k, v in meta.items() if k != "traces"}, threshold)
    groups: dict[str, Any] = {}
    for g in ("drainer", "control"):
        ts = [t for t in traces if t["group"] == g]
        secs = sorted(t["elapsed_s"] for t in ts)
        stops: dict[str, int] = {}
        for t in ts:
            key = t["stop_reason"] or "complete"
            stops[key] = stops.get(key, 0) + 1
        groups[g] = {
            "n": len(ts),
            "elapsed_s": {"mean": round(sum(secs) / len(secs), 2) if secs else None,
                          "median": secs[len(secs) // 2] if secs else None,
                          "max": secs[-1] if secs else None},
            "partial_trace_rate": _rate(sum(1 for t in ts if t["stop_reason"]), len(ts)),
            "time_budget_rate": _rate(sum(1 for t in ts if t["stop_reason"] == "time_budget"), len(ts)),
            "stop_reasons": dict(sorted(stops.items())),
            "internal_status": dict(sorted(Counter(t.get("internal_status", "not_recorded") for t in ts).items())),
            "rows_rejected": sum(t.get("rows_rejected", 0) for t in ts),
            "wallets_with_rejected_rows": sum(1 for t in ts if t.get("rows_rejected", 0)),
            "heuristic_firing_rate": {h: _rate(sum(1 for t in ts if h in t["heuristics"]), len(ts))
                                      for h in HEURISTIC_IDS},
        }
    drainers = [t for t in traces if t["group"] == "drainer"]
    with_out = [t for t in drainers if not t.get("receive_only")]
    c = summary["classification"]
    extra = {
        "false_positive_rate": _rate(c["fp"], c["fp"] + c["tn"]),
        "receive_only_drainers": sum(1 for t in drainers if t.get("receive_only")),
        "recall_all_drainers": _rate(sum(1 for t in drainers if t["risk_score"] >= threshold), len(drainers)),
        "recall_drainers_with_outflows": _rate(sum(1 for t in with_out if t["risk_score"] >= threshold),
                                               len(with_out)),
        "drainers_with_outflows": len(with_out),
    }
    return {"mode": "live", "synthetic": False, "threshold": threshold,
            "classification": {**c, **extra}, "groups": groups,
            "threshold_sweep": threshold_sweep(traces),
            "meta": {k: v for k, v in meta.items() if k != "traces"}, "traces": traces}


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
    parser.add_argument("--controls", type=Path, default=Path("research/control_addresses.txt"),
                        help="(live) file of control addresses, one per line (see research/CONTROLS.md)")
    parser.add_argument("--hops", type=int, default=2, choices=[1, 2, 3, 4], help="(live) trace depth")
    parser.add_argument("--n", type=int, default=N_PER_GROUP, help="wallets per group")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="(synthetic) generator seed")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    parser.add_argument("--split", choices=["tune", "test"],
                        help="(live) trace one half of research/splits.json instead of --controls/--n")
    parser.add_argument("--splits-file", type=Path, default=Path("research/splits.json"))
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE_PATH,
                        help="(live) response cache file; a new empty file gives network timings")
    parser.add_argument("--out-name", default=LIVE_JSON, help="(live) JSON file name in --out")
    parser.add_argument("--threshold", type=int, default=DETECTION_THRESHOLD, help="(live) detection threshold")
    parser.add_argument("--rate", type=float, default=None,
                        help="(live) max Etherscan requests per second (match your API plan, e.g. 2.5 for 3/s); "
                             "default CHAINTRACE_RATE_PER_SEC or 2.8")
    parser.add_argument("--labels", choices=LABEL_MODES, default="clean",
                        help="(live) labels the detector sees: known_entities.json only, or also the darklists")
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
        if args.split:
            sp = json.loads(args.splits_file.read_text(encoding="utf-8"))[args.split]
            rows, meta = asyncio.run(run_live(args.splits_file, len(sp["drainer"]) + len(sp["control"]), args.hops,
                                              cache_path=args.cache, drainers=sp["drainer"],
                                              control_list=sp["control"], split=args.split,
                                              rate_per_sec=args.rate, labels=args.labels))
        else:
            if not args.controls.is_file() or not _read_addresses(args.controls):
                parser.error(f"--live needs control addresses in {args.controls} (see research/CONTROLS.md)")
            rows, meta = asyncio.run(run_live(args.controls, args.n, args.hops, cache_path=args.cache,
                                              rate_per_sec=args.rate, labels=args.labels))
        report = live_report(rows, meta, args.threshold)
        args.out.mkdir(parents=True, exist_ok=True)
        out_json = args.out / args.out_name
        write_metrics_csv([dataclasses.replace(r, detected=r.risk_score >= args.threshold)
                           for r in rows], out_json.with_suffix(".csv"))
        out_json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        c = report["classification"]
        print(f"[live] {len(rows)} wallets -> {out_json}")
        print(f"recall on drainers with outflows {c['recall_drainers_with_outflows']:.3f} "
              f"({c['drainers_with_outflows']}; receive-only {c['receive_only_drainers']}), FPR {c['false_positive_rate']:.3f}")
        print(f"threshold risk>={args.threshold}: precision {c['precision']:.3f}  recall {c['recall']:.3f}  "
              f"F1 {c['f1']:.3f}  (TP {c['tp']} FP {c['fp']} FN {c['fn']} TN {c['tn']})")
        for g, x in report["groups"].items():
            print(f"  {g}: n={x['n']} partial={x['partial_trace_rate']:.2f} median {x['elapsed_s']['median']}s "
                  f"firing {x['heuristic_firing_rate']} internal {x['internal_status']}")
        return 0
    sens = meta.pop("sensitivity", None)
    summary = save(rows, meta, args.out)
    if sens is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / SENSITIVITY_FILE).write_text(json.dumps(sens, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print("sensitivity (F1): " + "  ".join(f"t={t['threshold']}: {t['f1']:.3f}" for t in sens["thresholds"])
              + f"  weights +-20%: {min(v['f1'] for v in sens['weight_variants_at_threshold']):.3f}.."
              + f"{max(v['f1'] for v in sens['weight_variants_at_threshold']):.3f}")
    c = summary["classification"]
    print(f"[{meta['mode']}] {len(rows)} wallets -> {args.out / METRICS_FILE}, {args.out / SUMMARY_FILE}")
    print(f"threshold risk>={DETECTION_THRESHOLD}: precision {c['precision']:.3f}  recall {c['recall']:.3f}  "
          f"F1 {c['f1']:.3f}  (TP {c['tp']} FP {c['fp']} FN {c['fn']} TN {c['tn']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

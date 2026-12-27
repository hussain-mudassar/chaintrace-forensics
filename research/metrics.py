"""Per-wallet benchmark metrics and aggregate statistics, computed from case reports."""

from __future__ import annotations

import csv
import json
import statistics
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from backend.heuristics import RISK_THRESHOLD

DETECTION_THRESHOLD = RISK_THRESHOLD  # 40, chosen on the live tune split (backend.heuristics)
EXIT_CATEGORIES: tuple[str, ...] = ("cex", "bridge", "mixer")
ENTITY_PRIORITY: tuple[str, ...] = ("darklist", "mixer", "bridge", "cex")
MOTIFS: dict[str, str] = {
    "fan_out_count": "Rapid Fan-Out",
    "peeling_chain_count": "Peeling Chain",
    "rapid_exit_count": "Rapid Exit",
    "collect_sweep_count": "Collect & Sweep",
    "entity_hit": "Known Entity Hit",
}


@dataclass(frozen=True)
class WalletMetrics:
    wallet_address: str
    group: str  # "drainer" | "control"
    risk_score: int
    time_to_first_exit_sec: int | None
    max_hop_depth: int
    fan_out_count: int
    peeling_chain_count: int
    rapid_exit_count: int
    entity_hit_type: str  # mixer | bridge | cex | darklist | none
    detected: bool
    collect_sweep_count: int = 0  # last, and optional when reading: earlier result files do not have it


CSV_COLUMNS: tuple[str, ...] = tuple(f.name for f in fields(WalletMetrics))


def metrics_from_case(case: dict[str, Any], group: str, threshold: int = DETECTION_THRESHOLD) -> WalletMetrics:
    """Reduce a ``backend.report.build_case`` report to one benchmark row.

    * ``time_to_first_exit_sec``: earliest seconds from the seed's first outflow
      to funds reaching a CEX, bridge or mixer; ``None`` if no such exit.
    * ``max_hop_depth``: hop of that first exit if there is one, otherwise the
      deepest hop the seed's outflow reached in the traced graph.
    """
    counts = {"FANOUT": 0, "PEELING_CHAIN": 0, "RAPID_EXIT": 0, "COLLECT_SWEEP": 0}
    for f in case["findings"]:
        if f["heuristic_id"] in counts:
            counts[f["heuristic_id"]] += 1
    hits = case["entity_hits"]
    exits = sorted((h for h in hits if h["category"] in EXIT_CATEGORIES and h["time_from_seed_s"] is not None),
                   key=lambda h: (h["time_from_seed_s"], h["hop_depth"], h["address"]))
    downstream = _downstream(case)  # once per case, not once per node
    hop_values = [n["hop"] for n in case["graph"]["nodes"] if n["id"] in downstream]
    max_hop = exits[0]["hop_depth"] if exits else max(hop_values, default=0)
    categories = {h["category"] for h in hits}
    hit_type = next((c for c in ENTITY_PRIORITY if c in categories), "none")
    score = int(case["risk_score"])
    return WalletMetrics(
        wallet_address=case["root"],
        group=group,
        risk_score=score,
        time_to_first_exit_sec=int(exits[0]["time_from_seed_s"]) if exits else None,
        max_hop_depth=int(max_hop),
        fan_out_count=counts["FANOUT"],
        peeling_chain_count=counts["PEELING_CHAIN"],
        rapid_exit_count=counts["RAPID_EXIT"],
        entity_hit_type=hit_type,
        detected=score >= threshold,
        collect_sweep_count=counts["COLLECT_SWEEP"],
    )


def _downstream(case: dict[str, Any]) -> set[str]:
    """Addresses reachable from the seed by following transfers forward."""
    out: dict[str, list[str]] = {}
    for e in case["graph"]["edges"]:
        out.setdefault(e["source"], []).append(e["target"])
    seen: set[str] = set()
    stack = [case["root"]]
    while stack:
        for nxt in out.get(stack.pop(), []):
            if nxt not in seen and nxt != case["root"]:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def write_metrics_csv(rows: list[WalletMetrics], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
        w.writeheader()
        for r in rows:
            d = asdict(r)
            d["time_to_first_exit_sec"] = "" if r.time_to_first_exit_sec is None else r.time_to_first_exit_sec
            d["detected"] = "true" if r.detected else "false"
            w.writerow(d)


def read_metrics_csv(path: Path) -> list[WalletMetrics]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = set(CSV_COLUMNS) - {"collect_sweep_count"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} is missing columns: {sorted(missing)}")
        return [WalletMetrics(
            wallet_address=r["wallet_address"], group=r["group"], risk_score=int(r["risk_score"]),
            time_to_first_exit_sec=int(r["time_to_first_exit_sec"]) if r["time_to_first_exit_sec"] else None,
            max_hop_depth=int(r["max_hop_depth"]), fan_out_count=int(r["fan_out_count"]),
            peeling_chain_count=int(r["peeling_chain_count"]), rapid_exit_count=int(r["rapid_exit_count"]),
            entity_hit_type=r["entity_hit_type"], detected=r["detected"].strip().lower() == "true",
            collect_sweep_count=int(r.get("collect_sweep_count") or 0),
        ) for r in reader]


def has_motif(r: WalletMetrics, motif: str) -> bool:
    if motif == "entity_hit":
        return r.entity_hit_type != "none"
    return int(getattr(r, motif)) > 0


def _describe(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"n": 0, "mean": None, "median": None, "min": None, "max": None}
    return {"n": len(values), "mean": round(statistics.fmean(values), 3),
            "median": round(statistics.median(values), 3), "min": min(values), "max": max(values)}


def confusion(rows: list[WalletMetrics]) -> dict[str, float | int]:
    """Drainer is the positive class."""
    tp = sum(r.detected and r.group == "drainer" for r in rows)
    fp = sum(r.detected and r.group == "control" for r in rows)
    fn = sum(not r.detected and r.group == "drainer" for r in rows)
    tn = sum(not r.detected and r.group == "control" for r in rows)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    accuracy = (tp + tn) / len(rows) if rows else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(precision, 4),
            "recall": round(recall, 4), "f1": round(f1, 4), "accuracy": round(accuracy, 4)}


def summarize(rows: list[WalletMetrics], meta: dict[str, Any], threshold: int = DETECTION_THRESHOLD) -> dict[str, Any]:
    groups: dict[str, Any] = {}
    for g in ("drainer", "control"):
        sub = [r for r in rows if r.group == g]
        exits = [r.time_to_first_exit_sec for r in sub if r.time_to_first_exit_sec is not None]
        groups[g] = {
            "n": len(sub),
            "risk_score": _describe([r.risk_score for r in sub]),
            "time_to_first_exit_min": _describe([round(s / 60, 3) for s in exits]),
            "exit_rate": round(len(exits) / len(sub), 4) if sub else 0.0,
            "max_hop_depth": _describe([r.max_hop_depth for r in sub]),
            "motif_wallet_rate": {MOTIFS[m]: round(sum(has_motif(r, m) for r in sub) / len(sub), 4) if sub else 0.0
                                  for m in MOTIFS},
            "entity_hit_type": {t: sum(r.entity_hit_type == t for r in sub)
                                for t in ("mixer", "bridge", "cex", "darklist", "none")},
            "detection_rate": round(sum(r.detected for r in sub) / len(sub), 4) if sub else 0.0,
        }
    return {"meta": {**meta, "n_wallets": len(rows), "detection_threshold": threshold},
            "groups": groups, "classification": confusion(rows)}


def write_summary(summary: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")

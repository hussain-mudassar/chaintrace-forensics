"""Explainable laundering detectors over the trace graph built by ``backend.fetcher``.

The graph is a ``networkx.MultiDiGraph`` whose edges carry ``tx_hash``,
``timestamp``, ``value`` (decimal string, human units), ``asset`` and ``hop``;
nodes may carry ``hop``. Every finding cites exact transfers as evidence.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

import networkx as nx

from backend.entities import EntityRegistry

FANOUT_WINDOW_S = 15 * 60
FANOUT_MIN_COUNTERPARTIES = 4
PEEL_MIN_RATIO = Decimal("0.80")
PEEL_MAX_RATIO = Decimal("0.98")
PEEL_MIN_STEPS = 2
RAPID_EXIT_WINDOW_S = 10 * 60

# ---- False-positive controls (added after the first live run; see README "What changed") ----
# FANOUT: a burst must be unusual for its own sender. Baseline = median distinct recipients per
# active 15-min bucket in the sender's traced history outside the burst; with fewer than
# FANOUT_MIN_HISTORY such buckets the baseline is 1 (no history to compare with).
FANOUT_BASELINE_RATIO = 3.0
FANOUT_MIN_HISTORY = 3
# More unusual bursts than this from one sender is a habit (token distributions, payouts),
# not a one-off split: such a sender gets no FANOUT finding. Set from the live tune split, where
# controls fired FANOUT 4x as often as darklisted addresses, mostly with 5-30 recurring bursts.
FANOUT_MAX_BURSTS = 2
# Recipients that are not "splitting" destinations: registry DEX routers and exchanges,
# contracts (a normal tx with calldata), and hubs are ignored when counting fan-out recipients.
FANOUT_IGNORED_CATEGORIES: frozenset[str] = frozenset({"dex", "cex"})
# RAPID_EXIT: only value that came from the seed or a darklisted address counts. Within the
# window, at least half of the recipient's same-asset inflow must be that tainted value, and the
# recipient must forward between RAPID_EXIT_MIN_SHARE and RAPID_EXIT_MAX_RATIO of what came in
# (a pass-through), not move unrelated money of its own.
RAPID_EXIT_MIN_SHARE = Decimal("0.5")
# On the live tune split RAPID_EXIT fired on as many controls as darklisted addresses (quick
# forwards are also what exchange deposit addresses do), so on its own it is a lead: medium at most.
RAPID_EXIT_MAX_SEVERITY = "medium"
RAPID_EXIT_MAX_RATIO = Decimal("1.5")
# Hubs: a non-seed address with at least this many outgoing transfers in its traced history (or
# one that filled its page cap) is high-volume infrastructure: it is not expanded, and findings
# about it are kept as low-severity, low-confidence leads (score effect <= 0.05 x 0.3 each).
HUB_MIN_OUT_TRANSFERS = 300
HUB_CONFIDENCE = 0.3

# ---- Risk scoring: the single source of truth for weights ----------------------------------
# A finding contributes probability-like evidence p = weight[severity] * confidence, and
#     score = round(100 * (1 - prod(1 - p_i)))
# so independent findings add up with diminishing returns and the score stays in 0..100
# (two confident mixer hits give ~64, not 100). The detection threshold is RISK_THRESHOLD (40).
# Why each value (also in README and the Methodology view):
RISK_WEIGHTS: dict[str, float] = {
    # mixer or darklist exit: one confident hit (0.40 x 0.99 = 39.6 -> 40) reaches the threshold alone
    "critical": 0.40,
    # bridge exit, unusual >=8-way fan-out, >=3-step peel: one hit (25) needs one more signal
    "high": 0.25,
    # CEX deposit, rapid exit, weaker structural signals: leads (12) that need corroboration
    "medium": 0.12,
    # leads such as a peel that continues beyond the traced depth: never decisive (5)
    "low": 0.05,
}
# Chosen on the live TUNE split only (research/splits.json), before any test-split run, by a rule
# fixed in advance: the highest F1 among thresholds whose tune false-positive rate is <= 10%.
# Tune sweep (5..95): F1 peaks at 5 (0.454) with FPR 0.56; under FPR <= 0.10 the best is 40
# (precision 0.917, recall 0.22, F1 0.355, FPR 0.022). With 40, one confident critical hit
# (darklist or mixer exit) still detects on its own; a bridge (25) or a lead needs corroboration.
RISK_THRESHOLD = 40

ENTITY_SEVERITY: dict[str, str] = {"darklist": "critical", "mixer": "critical", "bridge": "high", "cex": "medium"}


@dataclass(frozen=True)
class Edge:
    tx_hash: str
    timestamp: int
    from_addr: str
    to_addr: str
    value: Decimal
    asset: str
    hop: int
    to_contract: bool = False

    def evidence(self, role: str = "transfer") -> dict[str, Any]:
        return {"role": role, "tx_hash": self.tx_hash, "timestamp": self.timestamp,
                "from": self.from_addr, "to": self.to_addr, "value": str(self.value),
                "asset": self.asset, "hop": self.hop}


@dataclass
class Finding:
    heuristic_id: str
    severity: str
    confidence: float
    description: str
    hop_depth: int
    evidence: list[dict[str, Any]] = field(default_factory=list)
    subject: str = ""
    continues_beyond_depth: bool = False  # PEELING_CHAIN: last forward lands on an unexpanded boundary address

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AnalysisReport:
    root: str
    findings: list[Finding]
    entity_hits: list[dict[str, Any]]
    risk_score: int
    timeline: list[dict[str, Any]]
    seed_profile: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"root": self.root, "risk_score": self.risk_score,
                "risk_scope": RISK_SCOPE,
                "findings": [f.to_dict() for f in self.findings],
                "entity_hits": self.entity_hits, "timeline": self.timeline,
                "seed_profile": self.seed_profile}


def edges_of(graph: nx.MultiDiGraph) -> list[Edge]:
    out = [
        Edge(str(d["tx_hash"]), int(d["timestamp"]), str(u), str(v), Decimal(str(d["value"])),
             str(d.get("asset", "ETH")), int(d.get("hop", 0)), bool(d.get("to_contract", False)))
        for u, v, d in graph.edges(data=True)
        if not d.get("is_error", False)  # reverted txs moved no value
    ]
    return sorted(out, key=lambda e: (e.timestamp, e.tx_hash, e.from_addr, e.to_addr, e.asset))


def _node_hop(graph: nx.MultiDiGraph, node: str, fallback: int) -> int:
    h = graph.nodes[node].get("hop") if node in graph else None
    return int(h) if h is not None else fallback


def _median(xs: list[int]) -> float:
    ys = sorted(xs)
    n = len(ys)
    return float(ys[n // 2]) if n % 2 else (ys[n // 2 - 1] + ys[n // 2]) / 2.0


def is_hub(graph: nx.MultiDiGraph, node: str, edges: list[Edge] | None = None) -> bool:
    """Page-capped or high-volume address (see HUB_MIN_OUT_TRANSFERS)."""
    if node in graph and graph.nodes[node].get("hub"):
        return True
    if edges is None:
        return False
    return sum(1 for e in edges if e.from_addr == node and e.value > 0) >= HUB_MIN_OUT_TRANSFERS


def detect_fan_out(graph: nx.MultiDiGraph, edges: list[Edge],
                   registry: EntityRegistry | None = None) -> list[Finding]:
    """>= 4 distinct recipients from one sender within 15 minutes, unusual for that sender.

    Recipients that are DEX routers, exchanges, contracts or hubs are not counted. A burst
    fires only if its recipient count is at least FANOUT_BASELINE_RATIO x the sender's own
    median per active 15-min bucket elsewhere in its traced history. All firing bursts of
    one sender form ONE finding (severity and confidence from its largest burst).
    """
    contracts = {e.to_addr for e in edges if e.to_contract}

    def ignored(a: str) -> bool:
        if a in contracts or is_hub(graph, a) or (a in graph and graph.nodes[a].get("contract")):
            return True
        ent = registry.lookup(a) if registry is not None else None
        return ent is not None and ent.category in FANOUT_IGNORED_CATEGORIES

    by_sender: dict[str, list[Edge]] = defaultdict(list)
    for e in edges:
        if e.value > 0 and e.to_addr and not ignored(e.to_addr):
            by_sender[e.from_addr].append(e)
    findings: list[Finding] = []
    for sender in sorted(by_sender):
        outs = by_sender[sender]
        buckets: dict[int, set[str]] = defaultdict(set)
        for e in outs:
            buckets[e.timestamp // FANOUT_WINDOW_S].add(e.to_addr)
        bursts: list[tuple[list[Edge], float]] = []
        i = 0
        while i < len(outs):
            j = i
            while j + 1 < len(outs) and outs[j + 1].timestamp - outs[i].timestamp <= FANOUT_WINDOW_S:
                j += 1
            window = outs[i:j + 1]
            n = len({e.to_addr for e in window})
            if n >= FANOUT_MIN_COUNTERPARTIES:
                lo, hi = window[0].timestamp // FANOUT_WINDOW_S, window[-1].timestamp // FANOUT_WINDOW_S
                other = [len(r) for b, r in buckets.items() if not lo <= b <= hi]
                baseline = _median(other) if len(other) >= FANOUT_MIN_HISTORY else 1.0
                if n >= FANOUT_BASELINE_RATIO * baseline:
                    bursts.append((window, baseline))
                i = j + 1
            else:
                i += 1
        if not bursts or len(bursts) > FANOUT_MAX_BURSTS:
            continue  # nothing unusual, or a recurring habit of this sender
        # largest burst by distinct recipients; earliest wins ties (bursts are in time order)
        top, baseline = max(bursts, key=lambda b: len({e.to_addr for e in b[0]}))
        n = len({e.to_addr for e in top})
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for e in top:
            totals[e.asset] += e.value
        span = top[-1].timestamp - top[0].timestamp
        amounts = ", ".join(f"{v} {a}" for a, v in sorted(totals.items()))
        base = f" (sender's usual: {baseline:g} recipient(s) per 15 min)"
        desc = f"{sender} split {amounts} to {n} distinct addresses within {span}s{base}"
        if len(bursts) > 1:
            all_rcpt = len({e.to_addr for w, _ in bursts for e in w})
            desc = (f"{sender} fanned out in {len(bursts)} bursts to {all_rcpt} distinct addresses "
                    f"in total; largest burst: {amounts} to {n} addresses within {span}s{base}")
        findings.append(Finding(
            "FANOUT", "high" if n >= 8 else "medium",
            round(min(0.95, 0.55 + 0.08 * (n - FANOUT_MIN_COUNTERPARTIES)), 2),
            desc, _node_hop(graph, sender, bursts[0][0][0].hop),
            [e.evidence("split_out") for w, _ in bursts for e in w], sender))
    return findings


def _peel_step(node: str, edges: list[Edge], inbound: dict[str, list[Edge]],
               outbound: dict[str, list[Edge]], first_seen: dict[str, int]) -> tuple[Edge, list[Edge], list[Edge]] | None:
    """Return (forward, peels, inflows) if ``node`` forwards 80-98% of its inflow to a fresh address."""
    outs = outbound.get(node, [])
    for fwd in sorted(outs, key=lambda e: (-e.value, e.timestamp, e.tx_hash)):
        inflows = [e for e in inbound.get(node, []) if e.asset == fwd.asset and e.timestamp <= fwd.timestamp]
        total_in = sum((e.value for e in inflows), Decimal(0))
        if total_in <= 0 or first_seen.get(fwd.to_addr, fwd.timestamp) < fwd.timestamp:
            continue  # recipient not fresh
        ratio = fwd.value / total_in
        if not PEEL_MIN_RATIO <= ratio <= PEEL_MAX_RATIO:
            continue
        peels = [e for e in outs if e is not fwd and e.asset == fwd.asset
                 and e.to_addr != fwd.to_addr and e.timestamp >= inflows[0].timestamp]
        if peels:
            return fwd, peels, inflows
    return None


def _at_boundary(graph: nx.MultiDiGraph, node: str, max_hops: int | None,
                 registry: EntityRegistry | None) -> bool:
    """``node`` sits at the traced depth limit (a leaf whose history was never fetched)."""
    if max_hops is None or node not in graph or graph.nodes[node].get("hop") is None:
        return False
    if registry is not None and registry.lookup(node) is not None:
        return False  # a known exit ends the chain; nothing continues
    return int(graph.nodes[node]["hop"]) >= max_hops


def detect_peeling_chain(graph: nx.MultiDiGraph, edges: list[Edge], max_hops: int | None = None,
                         registry: EntityRegistry | None = None) -> list[Finding]:
    """Chains of >= 2 peel steps; a chain still peeling at the depth limit is flagged as continuing.

    A single peel step whose forward lands on a boundary leaf is reported at low
    severity: the chain may continue, but only one step is visible at this depth.
    """
    inbound: dict[str, list[Edge]] = defaultdict(list)
    outbound: dict[str, list[Edge]] = defaultdict(list)
    first_seen: dict[str, int] = {}
    for e in edges:
        if e.value <= 0:
            continue
        inbound[e.to_addr].append(e)
        outbound[e.from_addr].append(e)
        first_seen.setdefault(e.to_addr, e.timestamp)
    steps = {n: s for n in sorted(outbound) if (s := _peel_step(n, edges, inbound, outbound, first_seen))}
    # chain heads: peel nodes not reached by another peel step's forward edge
    targets = {s[0].to_addr for s in steps.values()}
    findings: list[Finding] = []
    for head in sorted(n for n in steps if n not in targets):
        chain: list[str] = []
        node = head
        while node in steps and node not in chain:
            chain.append(node)
            node = steps[node][0].to_addr
        end = steps[chain[-1]][0].to_addr
        continues = _at_boundary(graph, end, max_hops, registry)
        if len(chain) < PEEL_MIN_STEPS and not continues:
            continue
        evidence: list[dict[str, Any]] = []
        peeled = Decimal(0)
        ratios: list[str] = []
        for n in chain:
            fwd, peels, inflows = steps[n]
            total_in = sum((e.value for e in inflows), Decimal(0))
            ratios.append(f"{(fwd.value / total_in * 100).quantize(Decimal('0.1'))}%")
            evidence += [e.evidence("inflow") for e in inflows]
            evidence.append(fwd.evidence("forward"))
            evidence += [p.evidence("peel") for p in peels]
            peeled += sum((p.value for p in peels), Decimal(0))
        asset = steps[head][0].asset
        path = " -> ".join(chain + [end])
        tail = (f"; chain continues beyond traced depth (last forward reaches an unexpanded hop-{max_hops} "
                f"address)" if continues else "")
        if len(chain) >= PEEL_MIN_STEPS:
            sev, conf = ("high" if len(chain) >= 3 else "medium"), round(min(0.95, 0.6 + 0.1 * len(chain)), 2)
        else:  # one visible step at the depth limit: a lead, not a confirmed chain
            sev, conf = "low", 0.5
        findings.append(Finding(
            "PEELING_CHAIN", sev, conf,
            f"{len(chain)}-step peeling chain in {asset} ({', '.join(ratios)} forwarded; "
            f"{peeled} {asset} peeled off): {path}{tail}",
            _node_hop(graph, head, steps[head][0].hop), evidence, head, continues))
    return findings


def detect_rapid_exit(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                      registry: EntityRegistry | None = None) -> list[Finding]:
    """A recipient of seed funds that passes most of them on within 10 minutes.

    For each seed inflow to X (asset A, value v, time t), over the window [t - W, t + W]:
    tainted = X's A-inflows from the seed or darklisted addresses, total = all A-inflows,
    out = X's A-outflows in [t, t + W] (not back to the seed). Fires when tainted is at
    least half of total (X is not mostly moving other people's money), out >= half of v,
    and out <= RAPID_EXIT_MAX_RATIO x total (X is forwarding what came in, not spending a
    balance of its own). One finding per ``(address, hop_depth)``.
    """
    root = root.lower()
    W = RAPID_EXIT_WINDOW_S
    outbound: dict[str, list[Edge]] = defaultdict(list)
    inbound: dict[str, list[Edge]] = defaultdict(list)
    for e in edges:
        if e.value > 0:
            outbound[e.from_addr].append(e)
            inbound[e.to_addr].append(e)

    def tainted_src(a: str) -> bool:
        if a == root:
            return True
        ent = registry.lookup(a) if registry is not None else None
        return ent is not None and ent.category == "darklist"

    groups: dict[tuple[str, int], tuple[list[Edge], dict[tuple[str, str, str], Edge], list[int]]] = {}
    for inflow in outbound.get(root, []):
        x, t, asset = inflow.to_addr, inflow.timestamp, inflow.asset
        if x == root or not x:
            continue  # a self-transfer is not an exit
        ins = [e for e in inbound.get(x, []) if e.asset == asset and t - W <= e.timestamp <= t + W]
        total_in = sum((e.value for e in ins), Decimal(0))
        tainted_in = sum((e.value for e in ins if tainted_src(e.from_addr)), Decimal(0))
        quick = [e for e in outbound.get(x, [])
                 if e.asset == asset and t <= e.timestamp <= t + W
                 and e.tx_hash != inflow.tx_hash and e.to_addr != root]  # returns (e.g. swaps) are not exits
        out_v = sum((e.value for e in quick), Decimal(0))
        if not quick or total_in <= 0:
            continue
        if (tainted_in < RAPID_EXIT_MIN_SHARE * total_in or out_v < RAPID_EXIT_MIN_SHARE * inflow.value
                or out_v > RAPID_EXIT_MAX_RATIO * total_in):
            continue
        key = (x, _node_hop(graph, x, inflow.hop + 1))
        inflows, exits, delays = groups.setdefault(key, ([], {}, []))
        inflows.append(inflow)
        for e in quick:
            exits[(e.tx_hash, e.to_addr, e.asset)] = e
        delays.append(quick[0].timestamp - t)
    findings: list[Finding] = []
    for (x, hop), (inflows, exits, delays) in sorted(groups.items()):
        delay = min(delays)
        exit_list = sorted(exits.values(), key=lambda e: (e.timestamp, e.tx_hash, e.to_addr, e.asset))
        received = ", ".join(f"{v} {a}" for a, v in sorted(_totals(inflows).items()))
        findings.append(Finding(
            "RAPID_EXIT", RAPID_EXIT_MAX_SEVERITY,
            0.9 if delay <= 120 else 0.75,  # faster exit = more confident; severity stays a lead
            f"{x} received {received} from seed and moved funds out {delay}s later "
            f"({len(exit_list)} transfer(s) within {RAPID_EXIT_WINDOW_S}s)",
            hop,
            [e.evidence("seed_inflow") for e in inflows] + [e.evidence("exit") for e in exit_list], x))
    return findings


def _totals(edges: list[Edge]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for e in edges:
        out[e.asset] += e.value
    return dict(out)


def detect_entity_matches(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                          registry: EntityRegistry) -> tuple[list[Finding], list[dict[str, Any]]]:
    root = root.lower()
    seed_outs = [e.timestamp for e in edges if e.from_addr == root and e.value > 0]
    seed_time = min(seed_outs) if seed_outs else None
    findings: list[Finding] = []
    hits: list[dict[str, Any]] = []
    for node in sorted(graph.nodes):
        if node == root:
            continue
        ent = registry.lookup(node)
        if ent is None:
            continue
        if ent.category not in ENTITY_SEVERITY:  # e.g. dex routers: attribution only, never an exit
            hits.append({**ent.to_dict(), "hop_depth": _node_hop(graph, node, 0), "first_exit_tx": None,
                         "first_exit_timestamp": None, "time_from_seed_s": None, "total_in": {}})
            continue
        into = [e for e in edges if e.to_addr == node and e.value > 0
                and (seed_time is None or e.timestamp >= seed_time)]
        first = into[0] if into else None
        hop = _node_hop(graph, node, first.hop + 1 if first else 0)
        delta = first.timestamp - seed_time if first and seed_time is not None else None
        hit = {**ent.to_dict(), "hop_depth": hop,
               "first_exit_tx": first.tx_hash if first else None,
               "first_exit_timestamp": first.timestamp if first else None,
               "time_from_seed_s": delta,
               "total_in": {a: str(sum((e.value for e in into if e.asset == a), Decimal(0)))
                            for a in sorted({e.asset for e in into})}}
        hits.append(hit)
        if not into:
            # only seen as a sender (or before the seed's first outflow): an attribution, not an
            # exit. A finding must cite a transfer, so no ENTITY_MATCH and no score contribution.
            continue
        timing = f", {delta}s after first seed outflow" if delta is not None else ""
        findings.append(Finding(
            "ENTITY_MATCH", ENTITY_SEVERITY[ent.category], 0.99,
            f"Funds reached {ent.category} '{ent.label}' ({node}) at hop {hop}{timing}",
            hop, [e.evidence("entity_inflow") for e in into], node))
    return findings, hits


# The risk score only measures outgoing laundering / exit behaviour from the seed. Indicators
# below are informational: they never change the score (and so never change the benchmark).
RISK_SCOPE = ("outgoing laundering & exit risk: how funds left the seed address; "
              "not a general reputation score")
COLLECTOR_MIN_SENDERS = 10
COLLECTOR_MAX_OUT_RATIO = Decimal("0.05")


def profile_seed(edges: list[Edge], root: str, registry: EntityRegistry | None) -> dict[str, Any]:
    """Seed attribution plus unscored indicators (known entity, collector/sink pattern)."""
    root = root.lower()
    live = [e for e in edges if e.value > 0]
    inbound = [e for e in live if e.to_addr == root and e.from_addr != root]
    outbound = [e for e in live if e.from_addr == root and e.to_addr != root]
    senders = sorted({e.from_addr for e in inbound})
    recipients = sorted({e.to_addr for e in outbound})
    ent = registry.lookup(root) if registry is not None else None
    seed_entity = ent.to_dict() if ent is not None else None
    indicators: list[dict[str, Any]] = []
    if ent is not None:
        sev = ENTITY_SEVERITY[ent.category]
        indicators.append({
            "id": "SEED_ENTITY_MATCH", "severity": sev,
            "description": (f"The seed address itself is a known {ent.category}: '{ent.label}'. "
                            "Treat it as attributed regardless of the exit-risk score.")})
    ratio = (Decimal(len(outbound)) / Decimal(len(inbound))) if inbound else Decimal(0)
    if len(senders) >= COLLECTOR_MIN_SENDERS and ratio <= COLLECTOR_MAX_OUT_RATIO:
        indicators.append({
            "id": "INBOUND_COLLECTOR", "severity": "medium" if not outbound else "low",
            "description": (f"{len(senders)} unique senders sent {len(inbound)} transfers in, but "
                            + ("none went out" if not outbound else f"only {len(outbound)} transfer(s) went out")
                            + ". No outgoing laundering path was "
                            "observed; this pattern fits a collector/sink (e.g. a phishing or drainer "
                            "receiving address) and a low exit-risk score does not mean the address is safe.")})
    return {"address": root, "entity": seed_entity, "unique_senders": len(senders),
            "unique_recipients": len(recipients), "inbound_transfers": len(inbound),
            "outbound_transfers": len(outbound), "indicators": indicators}


def compute_risk_score(findings: list[Finding], weights: dict[str, float] | None = None) -> int:
    """Diminishing-returns combination of findings, bounded 0..100 and order-independent."""
    w = RISK_WEIGHTS if weights is None else weights
    keep = 1.0
    # sorted product: float multiplication order is fixed, so the score is deterministic
    for p in sorted(min(1.0, max(0.0, w[f.severity] * f.confidence)) for f in findings):
        keep *= 1.0 - p
    # +1e-9 rounds exact halves up (24.5 -> 25) despite float noise
    return max(0, min(100, int(round(100.0 * (1.0 - keep) + 1e-9))))


def build_timeline(findings: list[Finding]) -> list[dict[str, Any]]:
    events: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for f in findings:
        for ev in f.evidence:
            key = (ev["tx_hash"], ev["from"], ev["to"], ev["asset"])
            entry = events.setdefault(key, {**{k: ev[k] for k in ("timestamp", "tx_hash", "from", "to",
                                                                   "value", "asset", "hop")},
                                            "flags": []})
            flag = f"{f.heuristic_id}:{ev['role']}"
            if flag not in entry["flags"]:
                entry["flags"].append(flag)
    return sorted(events.values(), key=lambda e: (e["timestamp"], e["tx_hash"], e["from"], e["to"]))


def _downgrade_hub(f: Finding) -> Finding:
    """Findings about high-volume infrastructure stay visible as leads but barely move the score."""
    if f.heuristic_id == "ENTITY_MATCH":
        return f
    return Finding(f.heuristic_id, "low", min(f.confidence, HUB_CONFIDENCE),
                   f.description + " [high-volume address: treated as a hub, low weight]",
                   f.hop_depth, f.evidence, f.subject, f.continues_beyond_depth)


def analyze(graph: nx.MultiDiGraph, root: str, registry: EntityRegistry | None = None,
            max_hops: int | None = None) -> AnalysisReport:
    """Run every detector. ``max_hops`` (the trace depth) lets peeling chains report continuation."""
    root = root.lower()
    edges = edges_of(graph)
    findings = detect_fan_out(graph, edges, registry)
    findings += detect_peeling_chain(graph, edges, max_hops, registry)
    findings += detect_rapid_exit(graph, edges, root, registry)
    findings = [_downgrade_hub(f) if f.subject != root and is_hub(graph, f.subject, edges) else f
                for f in findings]
    findings = [f for f in findings if f.evidence]  # every finding must cite a transfer
    hits: list[dict[str, Any]] = []
    if registry is not None:
        ent_findings, hits = detect_entity_matches(graph, edges, root, registry)
        findings += ent_findings
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda f: (order[f.severity], f.heuristic_id, f.hop_depth, f.subject))
    return AnalysisReport(root, findings, hits, compute_risk_score(findings), build_timeline(findings),
                          profile_seed(edges, root, registry))

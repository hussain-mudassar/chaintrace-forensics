"""Collect and sweep, extended: many people pay one wallet, and the wallet passes the money on.

* ``detect_split_sweep``: the money goes on to two or more ordinary addresses.
* ``detect_collect_sweep_v2``: a stricter copy of COLLECT_SWEEP (one address), meant to replace it.
* ``detect_token_sweep``: the same with one ERC-20 token. A lead only: ordinary wallets do this as often.

What separates a scam collection from ordinary life is mostly time: a scam wallet gets its money in one short
campaign, while a person or a shop is paid all year. How long the money waits before it leaves is not limited.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

import networkx as nx

from backend.entities import EntityRegistry
from backend.rule_service_destination import looks_like_service
from backend.transfers import Edge, Finding, is_hub, out_counts

DUST_ETH = Decimal("0.001")         # smaller payments in are ignored: anyone can send them
DUST_TOKEN_SHARE = Decimal("0.001")  # tokens have no common price, so dust is a share of all that came in
CAMPAIGN_S = 30 * 86_400
CAMPAIGN_SHARE = Decimal("0.75")    # of the money collected, inside the busiest 30 days
MAX_OUT_RATIO = Decimal("1.05")     # more out than in: part of the history is missing, do not judge

SINGLE_MIN_SENDERS = 3
SINGLE_MIN_SHARE = Decimal("0.95")  # of the money collected, sent on to the one address
SPLIT_MIN_SENDERS = 5
SPLIT_MIN_SHARE = Decimal("0.90")   # of the money collected, sent on to ordinary addresses, all together
FIRST_PAYMENT_SHARE = Decimal("0.50")  # of the money collected, from each sender's first payment
MAX_REFUND_SHARE = Decimal("0.50")  # of the money collected, sent back to people who had paid in


@dataclass(frozen=True)
class _Flow:
    """One asset of the traced wallet: what it collected up to its last payment, and what it sent."""
    ins: list[Edge]
    outs: list[Edge]
    collected: Decimal

    @property
    def senders(self) -> set[str]:
        return {e.from_addr for e in self.ins}

    @property
    def paid(self) -> dict[str, Decimal]:
        total: dict[str, Decimal] = defaultdict(Decimal)
        for e in self.outs:
            total[e.to_addr] += e.value
        return dict(total)


def _sum(edges: Sequence[Edge]) -> Decimal:
    return sum((e.value for e in edges), Decimal(0))


def _flow(edges: Sequence[Edge], root: str, dust: Decimal, outs: list[Edge], until: int | None = None) -> _Flow:
    """``edges`` hold one asset, in time order. Money that came after ``until`` (or the last payment) is left out."""
    end = until if until is not None else max((e.timestamp for e in outs), default=0)
    ins = [e for e in edges if e.to_addr == root and e.from_addr != root and e.value >= dust and e.timestamp <= end]
    return _Flow(ins, [e for e in outs if e.timestamp <= end], _sum(ins))


def _payments(edges: Sequence[Edge], root: str, asset: str) -> list[Edge]:
    return [e for e in edges
            if e.asset == asset and e.value > 0 and e.from_addr == root and e.to_addr not in ("", root)]


def _ordinary(graph: nx.MultiDiGraph, edges: Sequence[Edge], addresses: set[str],
              registry: EntityRegistry | None) -> set[str]:
    """Those addresses that were looked at and are no contract, no busy service and no known entity."""
    sent = out_counts(list(edges))
    called = {e.to_addr for e in edges if e.to_contract}
    out: set[str] = set()
    for a in addresses:
        seen = graph.nodes[a] if a in graph else {}
        if not (a in called or seen.get("contract") or seen.get("checked") is False or is_hub(graph, a, sent)
                or (registry is not None and registry.lookup(a) is not None)):
            out.add(a)
    return out


def _busiest(ins: Sequence[Edge], window_s: int = CAMPAIGN_S) -> Decimal:
    """The most money that came in within any ``window_s`` seconds."""
    best = now = Decimal(0)
    start = 0
    for e in ins:
        now += e.value
        while e.timestamp - ins[start].timestamp > window_s:
            now -= ins[start].value
            start += 1
        best = max(best, now)
    return best


def _one_campaign(flow: _Flow) -> bool:
    return flow.collected > 0 and _busiest(flow.ins) >= CAMPAIGN_SHARE * flow.collected


def _first_payments(ins: Sequence[Edge]) -> Decimal:
    seen: set[str] = set()
    total = Decimal(0)
    for e in ins:
        if e.from_addr not in seen:
            seen.add(e.from_addr)
            total += e.value
    return total


def _split_recipients(graph: nx.MultiDiGraph, edges: Sequence[Edge], flow: _Flow,
                      registry: EntityRegistry | None) -> set[str]:
    """The ordinary addresses that got the money, or none if the flow is not a collection that was passed on."""
    total, paid = flow.collected, flow.paid
    if (len(flow.senders) < SPLIT_MIN_SENDERS or not _one_campaign(flow)
            or _sum(flow.outs) > MAX_OUT_RATIO * total
            or _first_payments(flow.ins) < FIRST_PAYMENT_SHARE * total
            or sum((v for a, v in paid.items() if a in flow.senders), Decimal(0)) > MAX_REFUND_SHARE * total):
        return set()
    good = _ordinary(graph, edges, set(paid), registry)
    if sum((paid[a] for a in good), Decimal(0)) < SPLIT_MIN_SHARE * total:
        return set()
    # A busy wallet paid by a crowd, such as an exchange, is not where a scam splits its money between its own wallets.
    good = {a for a in good if looks_like_service(graph, list(edges), a) is None}
    return good if sum((paid[a] for a in good), Decimal(0)) >= SPLIT_MIN_SHARE * total else set()


def _evidence(sweeps: Sequence[Edge], ins: Sequence[Edge]) -> list[dict[str, object]]:
    return [e.evidence("sweep") for e in sweeps] + [e.evidence("collected") for e in ins]


def detect_collect_sweep_v2(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                            registry: EntityRegistry | None = None) -> list[Finding]:
    """COLLECT_SWEEP with one more condition: 75% of all money the wallet collected and used came within some 30 days.

    As before: ETH from 3 or more others, 95% of it sent on to one address that was looked at and is no contract,
    busy service or known entity. Payments in below 0.001 ETH no longer count as senders. The new condition looks at
    the wallet's whole life, up to its last payment to anyone: a wallet that is used for years after the sweep is an
    everyday wallet. Whether the address is an exchange is left to ``downgrade_service_sweep``.
    """
    root = root.lower()
    outs = _payments(edges, root, "ETH")
    if graph.graph.get("root_incomplete") or not outs:
        return []
    paid = _Flow([], outs, Decimal(0)).paid
    dest = min(paid, key=lambda a: (-paid[a], a))
    sweeps = [e for e in outs if e.to_addr == dest]
    eth = [e for e in edges if e.asset == "ETH"]
    flow = _flow(eth, root, DUST_ETH, outs, sweeps[-1].timestamp)
    senders = len(flow.senders - {dest})
    if (senders < SINGLE_MIN_SENDERS or _sum(flow.outs) > MAX_OUT_RATIO * flow.collected
            or paid[dest] < SINGLE_MIN_SHARE * flow.collected
            or not _one_campaign(_flow(eth, root, DUST_ETH, outs))
            or not _ordinary(graph, edges, {dest}, registry)):
        return []
    return [Finding(
        "COLLECT_SWEEP", "critical", 0.99,
        f"{root} collected {flow.collected} ETH from {senders} senders, most of it within 30 days, and sent "
        f"{paid[dest]} ETH in {len(sweeps)} transfer(s) to one address, {dest}",
        0, _evidence(sweeps, flow.ins), root)]


def detect_split_sweep(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                       registry: EntityRegistry | None = None) -> list[Finding]:
    """The traced wallet collects ETH from 5 or more people in one short campaign and splits it over several addresses.

    All of this must hold for the ETH collected before the last payment:
    75% came within some 30 days; at least half came from people paying for the first time; 90% went on to ordinary
    addresses that were looked at and are not paid by a crowd; and at most half went back to people who had paid in.
    A wallet that ``detect_collect_sweep_v2`` reports is not reported again.
    """
    root = root.lower()
    outs = _payments(edges, root, "ETH")
    if graph.graph.get("root_incomplete") or not outs:
        return []
    flow = _flow([e for e in edges if e.asset == "ETH"], root, DUST_ETH, outs)
    good = _split_recipients(graph, edges, flow, registry)
    if len(good) < 2 or detect_collect_sweep_v2(graph, edges, root, registry):
        return []
    sweeps = [e for e in outs if e.to_addr in good]
    return [Finding(
        "SPLIT_SWEEP", "critical", 0.99,
        f"{root} collected {flow.collected} ETH from {len(flow.senders)} senders, most of it within 30 days, and "
        f"sent {_sum(sweeps)} ETH in {len(sweeps)} transfer(s) to {len(good)} addresses",
        0, _evidence(sweeps, flow.ins), root)]


def detect_token_sweep(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                       registry: EntityRegistry | None = None) -> list[Finding]:
    """The split rule for one ERC-20 token, to one or more addresses. A low lead that must not decide a verdict.

    A token contract can announce transfers "from" anyone, so a payment counts only if the traced wallet itself sent
    a transaction with the same hash. Tokens are told apart by contract, never by symbol.
    """
    root = root.lower()
    if graph.graph.get("root_incomplete"):
        return []
    own = {e.tx_hash for e in edges if e.from_addr == root and e.asset == "ETH"}
    by_asset: dict[str, list[Edge]] = defaultdict(list)
    for e in edges:
        if e.asset != "ETH" and e.value > 0 and root in (e.from_addr, e.to_addr):
            by_asset[e.asset].append(e)
    findings: list[Finding] = []
    for asset in sorted(by_asset):
        rows = by_asset[asset]
        outs = [e for e in _payments(rows, root, asset) if e.tx_hash in own]
        if not outs:
            continue
        flow = _flow(rows, root, DUST_TOKEN_SHARE * _sum([e for e in rows if e.to_addr == root]), outs)
        good = _split_recipients(graph, edges, flow, registry)
        if not good:
            continue
        sweeps = [e for e in outs if e.to_addr in good]
        findings.append(Finding(
            "TOKEN_SWEEP", "low", 0.3,
            f"{root} collected {flow.collected} {asset} from {len(flow.senders)} senders, most of it within 30 days, "
            f"and sent {_sum(sweeps)} in {len(sweeps)} transfer(s) to {len(good)} address(es)",
            0, _evidence(sweeps, flow.ins), root))
    return findings

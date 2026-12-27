"""CROWD_COLLECTOR: many people each paid the traced wallet once, close together, and it made hardly any payment.

A wallet that takes money from victims is paid by many strangers who never come back. It either keeps the money
or moves it on in a few large payments. An ordinary busy wallet pays out about as often as it is paid.
"""
from __future__ import annotations

from collections import Counter
from decimal import Decimal

import networkx as nx

from backend.entities import EntityRegistry
from backend.transfers import Edge, Finding

CROWD_MIN_SENDERS = 20
CROWD_MIN_ONE_TIME = Decimal("0.7")  # share of the senders who paid exactly once
CROWD_MAX_PAYOUTS = Decimal("0.2")  # payments out, as a share of payments in (numbers of payments, not amounts)
CROWD_WINDOW_S = 7 * 86_400
CROWD_MIN_TOGETHER = Decimal("0.25")  # share of the senders who paid within one window of 7 days
CROWD_DUST_ETH = Decimal("0.001")  # smaller transfers are noise and are ignored in both directions
CROWD_MIN_ETH = Decimal("1")  # received in total: otherwise strangers could flag anyone with a few cents


def _most_senders_in_window(payments: list[Edge]) -> int:
    """Largest number of different senders within any 7 days; ``payments`` is in time order."""
    inside: Counter[str] = Counter()
    best = start = 0
    for p in payments:
        inside[p.from_addr] += 1
        while p.timestamp - payments[start].timestamp > CROWD_WINDOW_S:
            oldest = payments[start].from_addr
            inside[oldest] -= 1
            if not inside[oldest]:
                del inside[oldest]
            start += 1
        best = max(best, len(inside))
    return best


def detect_receive_only(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                        registry: EntityRegistry | None = None) -> list[Finding]:
    """The traced wallet was paid >= 1 ETH by >= 20 senders, most of them once, and paid out rarely or never.

    Tokens are not counted, because anyone can push worthless tokens to any wallet. Nothing is reported if the
    wallet's own history was not read in full, or if the wallet is a known entity. A real public collection
    that fills up within days looks the same, so the finding is a reason to look, not proof.
    """
    root = root.lower()
    if graph.graph.get("root_incomplete") or (registry is not None and registry.lookup(root) is not None):
        return []
    eth = [e for e in edges if e.asset == "ETH" and e.value >= CROWD_DUST_ETH and e.from_addr != e.to_addr]
    ins = [e for e in eth if e.to_addr == root]
    outs = [e for e in eth if e.from_addr == root]
    payments = Counter(e.from_addr for e in ins)
    senders = len(payments)
    one_time = sum(n == 1 for n in payments.values())
    if (senders < CROWD_MIN_SENDERS or one_time < CROWD_MIN_ONE_TIME * senders
            or len(outs) > CROWD_MAX_PAYOUTS * len(ins)):
        return []
    together = _most_senders_in_window(ins)
    if together < CROWD_MIN_TOGETHER * senders:
        return []
    total = sum((e.value for e in ins), Decimal(0))
    if total < CROWD_MIN_ETH:
        return []
    return [Finding(
        "CROWD_COLLECTOR", "critical", 0.99,
        f"{root} was paid {total} ETH by {senders} senders, {one_time} of them only once and {together} of them "
        f"within 7 days, and made {len(outs)} payment(s) out",
        0, [e.evidence("collected") for e in ins] + [e.evidence("paid_out") for e in outs], root)]

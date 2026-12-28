"""Does the money end at a busy service wallet, such as an exchange, instead of at a person's wallet?

A shop that collects from its customers and pays into its exchange account looks like a COLLECT_SWEEP. The difference
is the destination: a service is paid by a crowd. This file recognises that crowd and lowers the finding. It never
names a service, because the transfers alone cannot say which one it is, and it never says that a wallet is innocent.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

import networkx as nx

from backend.transfers import HUB_CONFIDENCE, Edge, Finding, is_hub, out_counts

DAY_S = 24 * 60 * 60
MIN_ETH = Decimal("0.001")  # smaller payments are often spam, so they prove nothing
SERVICE_MIN_PAYERS = 50  # different addresses that pay the wallet ...
SERVICE_WINDOW_S = 8 * DAY_S  # ... within this time (a trace reads about a week of the destination's history)
SERVICE_SIGN = "service_sign"  # role of the payments that show the crowd
HUB_EXAMPLES = 5  # transfers cited for an address that the trace already marked as high-volume

DEPOSIT_MIN_FORWARDS = 5
DEPOSIT_MIN_SHARE = Decimal("0.95")  # of the ETH received, sent on to one address
DEPOSIT_MAX_WAIT_S = DAY_S  # at least half of the incoming payments are sent on within this time


@dataclass(frozen=True)
class Reason:
    """A plain sentence and the transfers that show it."""
    text: str
    transfers: tuple[Edge, ...]


def _payments(edges: Sequence[Edge]) -> list[Edge]:
    """ETH payments worth looking at. ``edges_of`` already left out reverted transfers."""
    return [e for e in edges if e.asset == "ETH" and e.value >= MIN_ETH and e.from_addr != e.to_addr]


def looks_like_service(graph: nx.MultiDiGraph, edges: list[Edge], address: str) -> Reason | None:
    """Why ``address`` looks like a high-volume service wallet, or None. ``edges`` must be in time order."""
    if is_hub(graph, address, out_counts(edges)):
        some = [e for e in edges if address in (e.from_addr, e.to_addr) and e.value > 0][:HUB_EXAMPLES]
        if some:
            return Reason(f"{address} is a high-volume address with a very large number of transfers", tuple(some))
    window: list[Edge] = []
    start = 0
    payers: Counter[str] = Counter()
    for e in _payments(edges):
        if e.to_addr != address:
            continue
        window.append(e)
        payers[e.from_addr] += 1
        while e.timestamp - window[start].timestamp > SERVICE_WINDOW_S:
            old = window[start].from_addr
            payers[old] -= 1
            if not payers[old]:
                del payers[old]
            start += 1
        if len(payers) >= SERVICE_MIN_PAYERS:
            first: dict[str, Edge] = {}  # one payment from each payer is enough to show the crowd
            for p in window[start:]:
                first.setdefault(p.from_addr, p)
            return Reason(f"{address} was paid by at least {len(first)} different addresses within "
                          f"{SERVICE_WINDOW_S // DAY_S} days", tuple(first.values()))
    return None


def behaves_like_deposit_address(graph: nx.MultiDiGraph, edges: list[Edge], root: str) -> Reason | None:
    """Why ``root`` itself looks like an exchange deposit address, or None.

    Such an address passes on everything it gets to the same address, soon after each payment, again and again.
    Only a note, not a reason to lower a score: on the development wallets this cleared 3 controls (1 fair) but
    lost 12 listed scams, because a working scam wallet is emptied again and again too.
    """
    root = root.lower()
    if graph.graph.get("root_incomplete"):
        return None
    eth = _payments(edges)
    ins = [e for e in eth if e.to_addr == root]
    sent: dict[str, list[Edge]] = defaultdict(list)
    for e in eth:
        if e.from_addr == root:
            sent[e.to_addr].append(e)
    if not ins or not sent:
        return None
    total = {a: sum((e.value for e in es), Decimal(0)) for a, es in sent.items()}
    dest = min(total, key=lambda a: (-total[a], a))
    forwards = sent[dest]
    if (len(forwards) < DEPOSIT_MIN_FORWARDS
            or total[dest] < DEPOSIT_MIN_SHARE * sum((e.value for e in ins), Decimal(0))):
        return None
    times = [e.timestamp for e in forwards]
    soon = sum(any(0 <= t - e.timestamp <= DEPOSIT_MAX_WAIT_S for t in times) for e in ins)
    if 2 * soon < len(ins):
        return None
    return Reason(f"{root} sent its ETH on to the same address, {dest}, {len(forwards)} times, and {soon} of "
                  f"{len(ins)} incoming payments left within {DEPOSIT_MAX_WAIT_S // 3600} hours. Exchange deposit "
                  "addresses work like this, but so do scam wallets that are emptied regularly", tuple(forwards))


def downgrade_service_sweep(findings: list[Finding], graph: nx.MultiDiGraph, edges: list[Edge]) -> list[Finding]:
    """The same findings, with each COLLECT_SWEEP into a service wallet lowered to a weak lead that says why."""
    out: list[Finding] = []
    for f in findings:
        dest = next((str(e["to"]) for e in f.evidence if e["role"] == "sweep"), None)
        reason = looks_like_service(graph, edges, dest) if f.heuristic_id == "COLLECT_SWEEP" and dest else None
        if reason is not None:
            f = replace(
                f, severity="low", confidence=min(f.confidence, HUB_CONFIDENCE),
                description=(f"{f.description}. Lowered to a weak lead: {reason.text}, as an exchange or another busy "
                             "service would be. This is not proof of where the money went, and a scam can cash out "
                             "at a service too"),
                evidence=[*f.evidence, *(e.evidence(SERVICE_SIGN) for e in reason.transfers)])
        out.append(f)
    return out

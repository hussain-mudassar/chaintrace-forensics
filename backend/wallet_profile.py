"""Does the traced wallet, as a whole, behave like a wallet that collects money from victims?

The other rules each look for one pattern. This one adds up six simple facts about the wallet's own history. Each
fact is a number from 0 (absent) to 1 (fully present, never more), multiplied by a fixed number of points:

    score = sum of (fact x its points);    PROFILE_THRESHOLD points or more is a finding

So every point can be read off the list, and an extreme value adds no more than a large one. The points were fitted
once, offline, on development wallets (research/profile_lab.py, results in research/results/profile_v4.json); nothing
is fitted when the tool runs.

The facts never use dates, the age of the wallet compared with today, addresses, tokens (anyone can create a fake token
transfer), whether the wallet is a contract, or how many transactions it has sent in total.
"""
from __future__ import annotations

from collections import Counter, deque
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

import networkx as nx

from backend.entities import EntityRegistry
from backend.rule_service_destination import looks_like_service
from backend.rule_split_sweep import MAX_REFUND_SHARE, busiest
from backend.transfers import Edge, Finding

DAY_S = 24 * 60 * 60
MIN_ETH = Decimal("0.001")  # smaller payments in are ignored: strangers send them for free as spam
MIN_SENDERS = 2  # one payer is no pattern. With two, none of 146 ordinary development wallets was flagged
MIN_RECEIVED = Decimal("1")  # ETH; a small collection, such as friends paying for a gift, is not judged
MIN_CAMPAIGN = Decimal("0.5")  # of the ETH, within some 30 days; people and shops are paid all year

# Where each fact reaches 1.
FULL_SENDERS = 20
FULL_LIFE_DAYS = 365
FULL_PAYMENTS_PER_SENDER = 5
ROUND_DECIMALS = 2  # an amount with at most two decimals, such as 0.5 or 1.25 ETH, as people type it

# Points for a fact that is fully present. Copied from research/results/profile_v4.json (a test compares them).
POINTS: Mapping[str, int] = {
    "senders": 12,
    "round_amounts": 10,
    "repeat_payers": -13,
    "long_life": -12,
    "contract_calls": -11,
    "gone_in_a_day": -7,
}
PROFILE_THRESHOLD = 1

CITED_IN = 10  # largest payments in, one per sender
CITED_OUT = 5  # largest payments out


@dataclass(frozen=True)
class Profile:
    facts: dict[str, float]  # each 0..1
    texts: dict[str, str]  # what was seen, in words
    evidence: tuple[tuple[str, Edge], ...]  # (role, transfer)

    @property
    def points(self) -> dict[str, float]:
        return {name: self.facts[name] * p for name, p in POINTS.items()}

    @property
    def score(self) -> float:
        return round(sum(self.points.values()), 6)


def _part(value: float, low: float, high: float) -> float:
    """0 at ``low`` or less, 1 at ``high`` or more, a straight line between."""
    return min(1.0, max(0.0, (value - low) / (high - low)))


def _is_round(value: Decimal) -> bool:
    """No digit other than 0 after ROUND_DECIMALS decimals. Read off the digits: arithmetic would round long numbers."""
    _, digits, exponent = value.as_tuple()
    extra = -int(exponent) - ROUND_DECIMALS
    return extra <= 0 or not any(digits[-extra:])


def _gone_in_a_day(ins: list[Edge], outs: list[Edge]) -> Decimal:
    """ETH that left within a day of its arrival, if the money that came first also leaves first."""
    waiting = deque((e.timestamp, e.value) for e in ins)
    gone = Decimal(0)
    for e in outs:
        left = e.value
        while left > 0 and waiting and waiting[0][0] <= e.timestamp:
            arrived, amount = waiting.popleft()
            used = min(left, amount)
            left -= used
            if e.timestamp - arrived <= DAY_S:
                gone += used
            if amount > used:
                waiting.appendleft((arrived, amount - used))
    return gone


def _main_destination(outs: list[Edge]) -> str:
    paid: dict[str, Decimal] = {}
    for e in outs:
        paid[e.to_addr] = paid.get(e.to_addr, Decimal(0)) + e.value
    return min(paid, key=lambda a: (-paid[a], a))


def _largest_first(edges: list[Edge]) -> list[Edge]:
    return sorted(edges, key=lambda e: (-e.value, e.timestamp, e.tx_hash, e.from_addr, e.to_addr))


def _evidence(ins: list[Edge], outs: list[Edge]) -> tuple[tuple[str, Edge], ...]:
    per_sender: dict[str, Edge] = {}
    for e in _largest_first(ins):
        per_sender.setdefault(e.from_addr, e)
    return (*(("collected", e) for e in list(per_sender.values())[:CITED_IN]),
            *(("paid_out", e) for e in _largest_first(outs)[:CITED_OUT]))


def wallet_profile(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                   min_senders: int = MIN_SENDERS, min_received: Decimal = MIN_RECEIVED) -> Profile | None:
    """The facts, or None if the wallet is not judged.

    It is judged only if at least ``min_senders`` addresses paid it ``min_received`` ETH, half of that within some 30
    days, if it sent something on, not mostly back to the payers, and if its history was read in full. A wallet that
    sends most of its ETH to a busy service, such as an exchange, is not judged either: shops and savers do that.

    ``edges`` is ``edges_of(graph)``: successful transfers in time order.
    """
    root = root.lower()
    if graph.graph.get("root_incomplete"):
        return None  # half a history gives wrong facts; this is never a reason to flag
    eth = [e for e in edges if e.asset == "ETH" and e.from_addr != e.to_addr and root in (e.from_addr, e.to_addr)]
    ins = [e for e in eth if e.to_addr == root and e.value >= MIN_ETH]
    outs = [e for e in eth if e.from_addr == root and e.value > 0]
    senders = Counter(e.from_addr for e in ins)
    if len(senders) < max(1, min_senders):
        return None
    received = sum((e.value for e in ins), Decimal(0))
    refunded = sum((e.value for e in outs if e.to_addr in senders), Decimal(0))
    if (received < min_received or not outs or refunded > MAX_REFUND_SHARE * received
            or busiest(ins) < MIN_CAMPAIGN * received
            or looks_like_service(graph, edges, _main_destination(outs)) is not None):
        return None
    times = [e.timestamp for e in (*ins, *outs)]
    days = (max(times) - min(times)) / DAY_S
    per_sender = len(ins) / len(senders)
    round_share = sum((e.value for e in ins if _is_round(e.value)), Decimal(0)) / received
    gone = _gone_in_a_day(ins, outs) / received
    sent = {e.tx_hash for e in eth if e.from_addr == root}  # a call to a contract may carry no ETH
    calls = {e.tx_hash for e in eth if e.from_addr == root and e.to_contract}
    facts = {
        "senders": _part(len(senders), 0, FULL_SENDERS),
        "round_amounts": float(round_share),
        "repeat_payers": _part(per_sender, 1, FULL_PAYMENTS_PER_SENDER),
        "long_life": _part(days, 0, FULL_LIFE_DAYS),
        "contract_calls": len(calls) / len(sent) if sent else 0.0,
        "gone_in_a_day": float(gone),
    }
    texts = {
        "senders": f"{len(senders)} different addresses paid it",
        "round_amounts": f"{round_share:.0%} of the ETH came in round amounts, as people type them",
        "repeat_payers": f"the same addresses paid again, {per_sender:.1f} payments each on average",
        "long_life": f"its payments are spread over {days:.0f} days",
        "contract_calls": f"{len(calls)} of its {len(sent)} own transactions used an app (a contract)",
        "gone_in_a_day": f"{gone:.0%} of the ETH left within a day of arriving",
    }
    return Profile(facts, texts, _evidence(ins, outs))


def _listed(points: dict[str, float], texts: dict[str, str], sign: int) -> str:
    """The facts that added (sign 1) or removed (sign -1) points, strongest first."""
    names = sorted((n for n, p in points.items() if p * sign >= 0.05), key=lambda n: (-abs(points[n]), n))
    return "; ".join(f"{texts[n]} ({points[n]:+.1f})" for n in names) or "nothing"


def detect_wallet_profile(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                          registry: EntityRegistry | None = None) -> list[Finding]:
    """At most one finding: the traced wallet's own history adds up to PROFILE_THRESHOLD points or more."""
    root = root.lower()
    if registry is not None and registry.lookup(root) is not None:
        return []  # a known service is attributed by name, not judged by its pattern
    p = wallet_profile(graph, edges, root)
    if p is None or p.score < PROFILE_THRESHOLD:
        return []
    return [Finding(
        "WALLET_PROFILE", "critical", 0.99,
        f"{root} behaves like a wallet that collects money from victims: {p.score:.1f} points, and "
        f"{PROFILE_THRESHOLD} or more is a warning. Added points: {_listed(p.points, p.texts, 1)}. "
        f"Removed points: {_listed(p.points, p.texts, -1)}. This is a pattern, not proof: "
        "a fundraiser can look the same",
        0, [e.evidence(role) for role, e in p.evidence], root)]

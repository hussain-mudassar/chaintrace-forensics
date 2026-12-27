"""CROWD_COLLECTOR: many one-time payers within a short time, and hardly any payment out."""
from __future__ import annotations

import networkx as nx
import pytest

from backend.entities import EntityRegistry
from backend.heuristics import RISK_THRESHOLD, analyze, compute_risk_score
from backend.rule_receive_only import detect_receive_only
from backend.transfers import Finding, edges_of

T0, DAY = 1_700_000_000, 86_400
SEED = "0x" + "aa" * 20


def addr(i: int) -> str:
    return f"0x{i:040x}"


class Wallet:
    """Builds the history of SEED one transfer at a time."""

    def __init__(self) -> None:
        self.g = nx.MultiDiGraph()

    def move(self, src: str, dst: str, value: str, day: float, asset: str = "ETH", error: bool = False) -> None:
        h = f"0x{self.g.number_of_edges():064x}"
        self.g.add_edge(src, dst, key=h, tx_hash=h, timestamp=T0 + int(day * DAY), value=value, asset=asset, hop=0,
                        is_error=error)

    def got(self, sender: int, value: str, day: float, asset: str = "ETH", error: bool = False) -> None:
        self.move(addr(sender), SEED, value, day, asset, error)

    def paid(self, recipient: int, value: str, day: float) -> None:
        self.move(SEED, addr(recipient), value, day)

    def findings(self, registry: EntityRegistry | None = None) -> list[Finding]:
        return detect_receive_only(self.g, edges_of(self.g), SEED, registry)


def crowd(senders: int = 25, days: float = 5, value: str = "0.2") -> Wallet:
    w = Wallet()
    for i in range(senders):
        w.got(100 + i, value, i * days / senders)
    return w


def test_fires_when_nothing_was_sent_and_cites_every_payment() -> None:
    w = crowd()
    (f,) = w.findings()
    assert (f.subject, f.hop_depth) == (SEED, 0)
    assert [e["role"] for e in f.evidence] == ["collected"] * 25
    real = {(d["tx_hash"], u, v) for u, v, d in w.g.edges(data=True)}
    assert all((e["tx_hash"], e["from"], e["to"]) in real for e in f.evidence)
    assert "25 senders" in f.description
    assert compute_risk_score([f]) >= RISK_THRESHOLD


def test_fires_when_the_money_left_in_a_few_large_payments() -> None:
    w = crowd()
    w.paid(1, "3", 6)
    w.paid(2, "1.9", 7)
    (f,) = w.findings()
    assert [e["role"] for e in f.evidence] == ["collected"] * 25 + ["paid_out"] * 2


# ---- innocent wallets that look similar -------------------------------------------------------------

def shop() -> Wallet:
    """Sixty customers in a year; two in three come back. The owner empties the till once a month."""
    w = Wallet()
    for i in range(60):
        for visit in range(1 if i % 3 == 0 else 3):
            w.got(100 + i, "0.05", i * 6 + visit * 20)
    for month in range(12):
        w.paid(1, "0.5", 31 + month * 30)
    return w


def group_gift() -> Wallet:
    """Twelve friends pay once in two days; the present has not been bought yet."""
    return crowd(senders=12, days=2, value="0.03")


def donations() -> Wallet:
    """Eighty one-time donors spread over two years, nothing spent."""
    return crowd(senders=80, days=730, value="0.02")


def savings() -> Wallet:
    """One person puts money aside every week and never spends it."""
    w = Wallet()
    for week in range(100):
        w.got(100, "0.5", week * 7)
    return w


def airdrops() -> Wallet:
    """Forty unknown addresses push tokens that nobody asked for."""
    w = Wallet()
    w.got(100, "0.5", 0)
    for i in range(40):
        w.got(200 + i, "1000", i / 10, asset="FREE:" + addr(900 + i % 3))
    return w


def exchange_deposit() -> Wallet:
    """A few customers' wallets pay in and every deposit is forwarded."""
    w = Wallet()
    for i in range(30):
        w.got(100 + i % 5, "1", i)
        w.paid(1, "0.999", i + 0.01)
    return w


def busy_deposit() -> Wallet:
    """Many one-time payers, but each payment is forwarded separately."""
    w = crowd(senders=40, days=5)
    for i in range(40):
        w.paid(1, "0.199", i / 8 + 0.01)
    return w


@pytest.mark.parametrize("make", [shop, group_gift, donations, savings, airdrops, exchange_deposit, busy_deposit])
def test_innocent_wallets_are_not_flagged(make) -> None:  # type: ignore[no-untyped-def]
    assert make().findings() == []


def test_known_limit_a_one_week_fundraiser_looks_the_same() -> None:
    """Honest limit: a public collection that fills up in a week cannot be told apart from a fake one."""
    assert len(crowd(senders=60, days=7, value="0.05").findings()) == 1


# ---- what counts as a payment ------------------------------------------------------------------------

def test_dust_reverted_token_zero_and_own_transfers_are_not_payers() -> None:
    w = crowd(senders=19)
    w.got(301, "0.0009", 1)
    w.got(302, "5", 1, error=True)
    w.got(303, "5", 1, asset="ETH:" + addr(7))  # a token that calls itself ETH
    w.got(304, "0", 1)
    w.move(SEED, SEED, "1", 1)
    assert w.findings() == []
    w.got(305, "0.2", 1)
    (f,) = w.findings()
    assert len(f.evidence) == 20


def test_tiny_payments_out_do_not_hide_the_pattern() -> None:
    w = crowd()
    for i in range(20):
        w.paid(500 + i, "0.0001", 6)
    assert len(w.findings()) == 1


@pytest.mark.parametrize(("payouts", "fires"), [(5, True), (6, False)])
def test_payments_out_are_at_most_a_fifth_of_payments_in(payouts: int, fires: bool) -> None:
    w = crowd(senders=25)
    for i in range(payouts):
        w.paid(1, "0.1", 6 + i)
    assert bool(w.findings()) is fires


@pytest.mark.parametrize(("returning", "fires"), [(6, True), (7, False)])
def test_seven_in_ten_payers_paid_only_once(returning: int, fires: bool) -> None:
    w = crowd(senders=20)
    for i in range(returning):
        w.got(100 + i, "0.2", 5)
    assert bool(w.findings()) is fires


def test_silent_if_the_history_is_incomplete_or_the_wallet_is_a_known_entity() -> None:
    w = crowd()
    reg = EntityRegistry()
    reg.add(SEED, "known exchange", "cex", "test")
    assert w.findings(reg) == []
    w.g.graph["root_incomplete"] = True
    assert w.findings() == []


def test_only_the_traced_wallet_is_judged_and_case_does_not_matter() -> None:
    w = crowd()
    edges = edges_of(w.g)
    assert detect_receive_only(w.g, edges, addr(100)) == []
    assert detect_receive_only(w.g, edges, "0x" + "AA" * 20) == w.findings()
    assert detect_receive_only(nx.MultiDiGraph(), [], SEED) == []


def test_analyze_runs_the_rule() -> None:
    report = analyze(crowd().g, SEED, EntityRegistry())
    assert [f.heuristic_id for f in report.findings] == ["CROWD_COLLECTOR"]
    assert report.risk_score >= RISK_THRESHOLD and len(report.timeline) == 25

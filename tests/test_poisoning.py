"""Cheap tricks found in review: strangers who make an innocent wallet look guilty, and scams that hide for a few cents."""
from __future__ import annotations

import networkx as nx

from backend.entities import EntityRegistry
from backend.heuristics import RISK_THRESHOLD, analyze
from backend.rule_receive_only import detect_receive_only
from backend.transfers import clean_edges, edges_of

T0, DAY = 1_700_000_000, 86_400
SEED, DEST, MIXER = "0x" + "aa" * 20, "0x" + "bb" * 20, "0x" + "cc" * 20
FAKE = "USDT:0x" + "dd" * 20
TOKEN = "0x" + "dd" * 20


def person(i: int) -> str:
    return f"0x{i + 1000:040x}"


class Trace:
    """A graph as a live trace leaves it: ``checked`` says whose own history was read and is a plain wallet."""

    def __init__(self) -> None:
        self.g = nx.MultiDiGraph()

    def pay(self, day: float, src: str, dst: str, value: str, asset: str = "ETH", tx: str = "", call: bool = False) -> str:
        n = self.g.number_of_edges()
        h = tx or f"0x{n:064x}"
        self.g.add_edge(src, dst, key=n, tx_hash=h, timestamp=T0 + int(day * DAY), value=value, asset=asset, hop=0,
                        is_error=False, to_contract=call)
        return h

    def read(self, *wallets: str) -> Trace:
        for n in self.g.nodes:
            self.g.nodes[n]["checked"] = n in wallets
        return self

    def score(self, reg: EntityRegistry | None = None) -> int:
        return analyze(self.g, SEED, reg or EntityRegistry(), 2).risk_score


def mixer() -> EntityRegistry:
    reg = EntityRegistry()
    reg.add(MIXER, "a mixer", "mixer", "test")
    return reg


def innocent() -> Trace:
    t = Trace()
    t.pay(0, person(1), SEED, "5.4321")
    t.pay(3, SEED, person(2), "1")
    return t


def scam(call: bool = False) -> Trace:
    t = Trace()
    for i in range(6):
        t.pay(i, person(i), SEED, "1.0033")
    t.pay(8, SEED, DEST, "6", call=call)
    return t


def test_a_forged_token_transfer_to_a_mixer_flags_nobody() -> None:
    """A token contract can announce a transfer "from" any wallet. That wallet did not send the transaction."""
    t = innocent()
    t.pay(4, SEED, MIXER, "1000", FAKE)
    report = analyze(t.read(SEED).g, SEED, mixer(), 2)
    assert report.risk_score == 0 and report.findings == []


def test_a_forged_fan_out_flags_nobody() -> None:
    t = innocent()
    for i in range(8):
        t.pay(4, SEED, person(50 + i), "1000", FAKE)
        t.pay(4.0001, person(50 + i), person(90 + i), "1000", FAKE)
    assert t.read(SEED, *(person(50 + i) for i in range(8))).score() == 0


def test_a_token_payment_the_wallet_sent_itself_still_counts() -> None:
    t = innocent()
    tx = t.pay(4, SEED, TOKEN, "0", call=True)
    t.pay(4, SEED, MIXER, "1000", FAKE, tx=tx)
    assert t.read(SEED).score(mixer()) == RISK_THRESHOLD


def test_transfers_of_a_wallet_nobody_read_are_kept() -> None:
    t = innocent()
    t.pay(4, person(7), person(8), "5", FAKE)
    assert len(clean_edges(t.read(SEED).g, edges_of(t.g))) == 3


def test_data_attached_to_a_payment_does_not_hide_a_sweep() -> None:
    """``to_contract`` only says that data was attached. ``checked`` says that the address holds no contract code."""
    assert scam(call=True).read(SEED, DEST).score() == RISK_THRESHOLD == scam().read(SEED, DEST).score()
    assert scam(call=True).read(SEED).score() < RISK_THRESHOLD  # nobody looked at DEST: it may be a contract


def test_a_tiny_payment_from_the_destination_does_not_make_a_sweep_a_refund() -> None:
    t = Trace()
    t.pay(-1, DEST, SEED, "0.001")
    t.pay(-1, person(99), SEED, "0.001")
    for i in range(12):
        t.pay(i / 2, person(i), SEED, "1")
    t.pay(9, SEED, DEST, "7")
    t.pay(9, SEED, person(99), "4.9")
    found = {f.heuristic_id for f in analyze(t.read(SEED, DEST, person(99)).g, SEED, EntityRegistry(), 2).findings}
    assert {"SPLIT_SWEEP", "WALLET_PROFILE"} <= found


def test_a_hundred_tiny_payments_are_not_a_crowd() -> None:
    """Strangers could otherwise flag anyone for 0.02 ETH."""
    t = Trace()
    for i in range(100):
        t.pay(i / 50, person(i), SEED, "0.0011")
    assert detect_receive_only(t.g, edges_of(t.g), SEED) == []
    t.pay(3, person(500), SEED, "0.9")
    assert len(detect_receive_only(t.g, edges_of(t.g), SEED)) == 1

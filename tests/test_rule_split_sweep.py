"""Collect-and-sweep, extended: money split over several addresses, tokens, and a stricter single-address rule.

Every test wallet is SEED. Times are in days after T0. Half of the tests are innocent wallets that look similar.
"""
from __future__ import annotations

from collections.abc import Callable

import networkx as nx
import pytest

from backend.entities import EntityRegistry
from backend.rule_split_sweep import detect_collect_sweep_v2, detect_split_sweep, detect_token_sweep
from backend.transfers import Finding, edges_of

T0, DAY = 1_700_000_000, 86_400
SEED = "0x" + "aa" * 20
A, B, C = "0x" + "b1" * 20, "0x" + "b2" * 20, "0x" + "b3" * 20
USDT, CONTRACT = "USDT:0x" + "dd" * 20, "0x" + "dd" * 20
Rule = Callable[[nx.MultiDiGraph, list, str, EntityRegistry], list[Finding]]
RULES: list[Rule] = [detect_collect_sweep_v2, detect_split_sweep, detect_token_sweep]


def person(i: int) -> str:
    return f"0x{i + 1000:040x}"


class Wallet:
    """Builds a trace graph one payment at a time."""

    def __init__(self) -> None:
        self.g, self.n = nx.MultiDiGraph(), 0

    def pay(self, day: float, src: str, dst: str, value: str, asset: str = "ETH", tx: str = "", **attrs: object) -> str:
        self.n += 1
        h = tx or f"0x{self.n:064x}"
        self.g.add_edge(src, dst, key=f"{h}:{self.n}", tx_hash=h, timestamp=T0 + int(day * DAY), value=value,
                        asset=asset, hop=0, **{"is_error": False, **attrs})
        return h

    def send_token(self, day: float, dst: str, value: str) -> None:
        """A real token payment: SEED calls the token contract, which moves the token in the same transaction."""
        tx = self.pay(day, SEED, CONTRACT, "0", to_contract=True)
        self.pay(day, SEED, dst, value, USDT, tx=tx)

    def collect(self, people: int = 6, days: float = 6, value: str = "1", asset: str = "ETH") -> Wallet:
        for i in range(people):
            self.pay(i * days / people, person(i), SEED, value, asset)
        return self

    def run(self, rule: Rule, reg: EntityRegistry | None = None) -> list[Finding]:
        return rule(self.g, edges_of(self.g), SEED, reg or EntityRegistry())


def split(people: int = 6, days: float = 6) -> Wallet:
    w = Wallet().collect(people, days)
    w.pay(days + 1, SEED, A, str(people / 2))
    w.pay(days + 2, SEED, B, str(people / 2 - 0.01))
    return w


def single(people: int = 6, days: float = 6) -> Wallet:
    w = Wallet().collect(people, days)
    w.pay(days + 1, SEED, A, str(people - 0.01))
    return w


# ---- what the rules are for ----

def test_split_sweep_fires_and_cites_the_exact_transfers() -> None:
    w = split()
    w.pay(3, person(50), SEED, "0")        # zero value
    w.pay(3, person(51), SEED, "0.0001")   # dust
    w.pay(3, person(52), SEED, "5", is_error=True)
    w.pay(3, SEED, SEED, "5")
    (f,) = w.run(detect_split_sweep)
    assert (f.heuristic_id, f.subject, f.hop_depth) == ("SPLIT_SWEEP", SEED, 0)
    assert [e["role"] for e in f.evidence] == ["sweep"] * 2 + ["collected"] * 6
    real = {(d["tx_hash"], u, v, d["value"]) for u, v, d in w.g.edges(data=True)}
    assert all((e["tx_hash"], e["from"], e["to"], e["value"]) in real for e in f.evidence)
    assert "6 senders" in f.description and "2 addresses" in f.description
    assert w.run(detect_collect_sweep_v2) == []


def test_single_sweep_is_reported_by_one_rule_only() -> None:
    w = single()
    w.pay(8, SEED, B, "0.005")
    (f,) = w.run(detect_collect_sweep_v2)
    assert f.heuristic_id == "COLLECT_SWEEP" and [e["role"] for e in f.evidence] == ["sweep"] + ["collected"] * 6
    assert w.run(detect_split_sweep) == []


def test_a_slow_sweep_still_counts() -> None:
    """The money may wait for a year: only how it came in is limited in time."""
    w = Wallet().collect()
    w.pay(380, SEED, A, "3")
    w.pay(400, SEED, B, "2.99")
    assert len(w.run(detect_split_sweep)) == 1
    w = Wallet().collect()
    w.pay(400, SEED, A, "5.99")
    assert len(w.run(detect_collect_sweep_v2)) == 1


def test_token_sweep_fires_on_tokens_the_owner_sent() -> None:
    w = Wallet().collect(asset=USDT)
    w.send_token(7, A, "3")
    w.send_token(8, B, "3")
    (f,) = w.run(detect_token_sweep)
    assert f.heuristic_id == "TOKEN_SWEEP" and f.severity == "low" and f.evidence
    assert {e["asset"] for e in f.evidence} == {USDT}
    assert w.run(detect_split_sweep) == [] == w.run(detect_collect_sweep_v2)


def test_forged_token_payments_are_ignored() -> None:
    """A fake token can announce transfers "from" anyone. The wallet itself sent no such transaction."""
    w = Wallet().collect(asset=USDT)
    w.pay(7, SEED, A, "3", USDT)
    w.pay(8, SEED, B, "3", USDT)
    assert w.run(detect_token_sweep) == []


def test_tokens_with_the_same_symbol_are_not_added_up() -> None:
    w = Wallet()
    for i in range(6):
        w.pay(i, person(i), SEED, "1", f"USDT:{person(100 + i)}")
    w.send_token(7, A, "3")
    w.send_token(8, B, "3")
    assert w.run(detect_token_sweep) == []


# ---- innocent wallets ----

def shop_with_suppliers() -> Wallet:
    """Customers all year, four suppliers every month."""
    w = Wallet()
    for i in range(48):
        w.pay(i * 7.5, person(i), SEED, "1")
        if i % 4 == 3:
            for s in range(4):
                w.pay(i * 7.5 + 1 + s, SEED, person(500 + s), "0.98")
    return w


def shop_with_one_supplier() -> Wallet:
    w = Wallet()
    for i in range(48):
        w.pay(i * 7.5, person(i), SEED, "1")
        if i % 4 == 3:
            w.pay(i * 7.5 + 1, SEED, A, "3.95")
    return w


def shop_with_regulars() -> Wallet:
    """Open for a month, eight customers who come back every week."""
    w = Wallet()
    for i in range(32):
        w.pay(i * 0.8, person(i % 8), SEED, "1")
    w.pay(27, SEED, A, "16")
    w.pay(28, SEED, B, "15.9")
    return w


def group_gift() -> Wallet:
    """Four friends chip in, the organiser buys from two people."""
    w = Wallet().collect(4, 3, "0.1")
    w.pay(4, SEED, A, "0.25")
    w.pay(4, SEED, B, "0.149")
    return w


def group_gift_from_an_everyday_wallet() -> Wallet:
    """The organiser was paid 2 ETH a month before and kept spending it."""
    w = Wallet()
    for m in range(6):
        w.pay(-200 + 30 * m, person(90), SEED, "2")
        w.pay(-190 + 30 * m, SEED, A, "2")
    w.collect(8, 3, "0.1")
    w.pay(4, SEED, A, "0.79")
    return w


def cancelled_party() -> Wallet:
    """Eight friends paid in and all got their money back."""
    w = Wallet().collect(8, 3)
    for i in range(8):
        w.pay(5, SEED, person(i), "0.999")
    return w


def exchange_deposit(mark: str) -> Wallet:
    """An address an exchange gave to one customer: everything goes on to the exchange's own busy wallets."""
    w = split(8)
    for x in (A, B):
        w.g.add_node(x, hop=1, **({"checked": False} if mark == "not looked at" else {mark: True}))
    return w


def shop_paying_into_two_exchanges() -> Wallet:
    """The exchange wallets are not marked as busy, but the trace shows that a crowd pays them."""
    w = split(8)
    for i in range(60):
        w.pay(7 + i / 60, person(3000 + i), A, "1")
        w.pay(7 + i / 60, person(4000 + i), B, "1")
    return w


def sweep_before_an_everyday_life() -> Wallet:
    """A gift was passed on once; the wallet then went on for a year with other money."""
    w = single(5)
    for m in range(12):
        w.pay(30 * m + 40, person(90), SEED, "2")
        w.pay(30 * m + 41, SEED, person(600 + m), "0.1")
    return w


def salaries() -> Wallet:
    """Two owners put money in, twelve employees are paid."""
    w = Wallet()
    w.pay(0, person(1), SEED, "6")
    w.pay(1, person(2), SEED, "6")
    for i in range(12):
        w.pay(3, SEED, person(500 + i), "0.99")
    return w


def moving_wallets() -> Wallet:
    """Two old wallets of the same person are emptied into two new ones. Strangers added dust."""
    w = Wallet().collect(2, 1, "3").collect(20, 5, "0.0005")
    w.pay(7, SEED, A, "3")
    w.pay(7, SEED, B, "2.99")
    return w


INNOCENT = {
    "shop paying suppliers": shop_with_suppliers(), "shop with one supplier": shop_with_one_supplier(),
    "shop with regular customers": shop_with_regulars(), "group gift": group_gift(),
    "group gift, everyday wallet": group_gift_from_an_everyday_wallet(), "cancelled party": cancelled_party(),
    "exchange deposit, busy": exchange_deposit("hub"), "exchange deposit, contract": exchange_deposit("contract"),
    "exchange deposit, not looked at": exchange_deposit("not looked at"), "salaries": salaries(),
    "shop paying into two exchanges": shop_paying_into_two_exchanges(), "everyday life": sweep_before_an_everyday_life(),
    "moving wallets": moving_wallets(),
}


@pytest.mark.parametrize("rule", RULES)
@pytest.mark.parametrize("who", INNOCENT)
def test_innocent_wallets_are_not_flagged(who: str, rule: Rule) -> None:
    assert INNOCENT[who].run(rule) == []


@pytest.mark.parametrize("rule", RULES[:2])
def test_nothing_is_judged_on_half_a_history(rule: Rule) -> None:
    w = split() if rule is detect_split_sweep else single()
    assert len(w.run(rule)) == 1
    w.g.graph["root_incomplete"] = True
    assert w.run(rule) == []


def test_more_out_than_in_means_missing_history() -> None:
    w = split()
    w.pay(9, SEED, C, "3")
    assert w.run(detect_split_sweep) == []


@pytest.mark.parametrize("category", ["cex", "dex", "mixer", "bridge"])
def test_known_recipients_are_left_to_the_entity_rule(category: str) -> None:
    reg = EntityRegistry()
    reg.add(A, "known", category, "test")
    assert split().run(detect_split_sweep, reg) == [] == single().run(detect_collect_sweep_v2, reg)


@pytest.mark.parametrize("w", [
    split(4),            # four senders
    split(12, 150),      # collected over five months
], ids=["few senders", "collected slowly"])
def test_limits_of_the_split_rule(w: Wallet) -> None:
    assert w.run(detect_split_sweep) == []


def test_money_that_was_kept() -> None:
    w = Wallet().collect(10)
    w.pay(8, SEED, A, "4")
    w.pay(8, SEED, B, "4")
    assert w.run(detect_split_sweep) == []


def test_known_weakness_a_short_collection_for_two_sellers_looks_the_same() -> None:
    """Documented, not wanted: six friends, one week, a new wallet and two private sellers cannot be told apart."""
    assert len(split(6, 5).run(detect_split_sweep)) == 1

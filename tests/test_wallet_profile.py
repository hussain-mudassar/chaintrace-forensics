"""The wallet profile score: six capped facts about the traced wallet's own ETH history."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import networkx as nx
import pytest

from backend import wallet_profile as wp
from backend.entities import EntityRegistry
from backend.transfers import Finding, edges_of
from backend.wallet_profile import PROFILE_THRESHOLD, POINTS, detect_wallet_profile, wallet_profile
from research.evasion import dust_senders

SEED = "0x" + "a" * 40
T0 = 1_600_000_000
DAY = 86_400
SAFE, EXCHANGE, APP = ("0x" + c * 40 for c in "bcd")
RESULTS = Path(__file__).resolve().parents[1] / "research" / "results" / "profile_v4.json"


def person(n: int) -> str:
    return "0x" + f"{n + 1:040x}"


class Wallet:
    def __init__(self) -> None:
        self.g = nx.MultiDiGraph()
        self.n = 0

    def pay(self, day: float, frm: str, to: str, eth: str, *, app: bool = False, asset: str = "ETH",
            failed: bool = False) -> Wallet:
        self.n += 1
        self.g.add_edge(frm, to, key=str(self.n), tx_hash=f"0x{self.n:064x}", timestamp=T0 + int(day * DAY), value=eth,
                        asset=asset, hop=0, is_error=failed, to_contract=app)
        return self

    def busy(self, address: str, day: float = 0) -> Wallet:
        """A crowd of 60 strangers pays ``address`` in one day, as at an exchange."""
        for i in range(60):
            self.pay(day + i / 60, person(5000 + i), address, "0.7")
        return self

    def profile(self) -> wp.Profile:
        p = wallet_profile(self.g, edges_of(self.g), SEED)
        assert p is not None
        return p

    def run(self, registry: EntityRegistry | None = None) -> list[Finding]:
        return detect_wallet_profile(self.g, edges_of(self.g), SEED, registry)


def scam() -> Wallet:
    """Twelve people pay round amounts within a week; two weeks later the money leaves in two payments."""
    w = Wallet()
    for i in range(12):
        w.pay(i / 2, person(i), SEED, "0.5")
    return w.pay(20, SEED, SAFE, "4").pay(21, SEED, person(900), "1.99")


# ---- What the finding says -------------------------------------------------------------------

def test_a_collecting_wallet_is_flagged_once_and_explained() -> None:
    [f] = scam().run()
    assert (f.heuristic_id, f.severity, f.confidence) == ("WALLET_PROFILE", "critical", 0.99)
    assert (f.hop_depth, f.subject) == (0, SEED)
    assert "12 different addresses paid it (+7.2)" in f.description
    assert "100% of the ETH came in round amounts" in f.description
    assert "Removed points: its payments are spread over 21 days (-0.7)" in f.description
    assert "not proof" in f.description


def test_evidence_is_the_largest_payments_and_is_bounded() -> None:
    w = Wallet()
    for i in range(40):
        w.pay(i / 10, person(i), SEED, f"{i + 1}")
        w.pay(i / 10 + 0.01, person(39), SEED, "0.01")
    for i in range(9):
        w.pay(10 + i, SEED, person(800 + i), f"{i + 1}")
    [f] = w.run()
    got = [e for e in f.evidence if e["role"] == "collected"]
    paid = [e for e in f.evidence if e["role"] == "paid_out"]
    assert [e["value"] for e in got] == [str(40 - i) for i in range(wp.CITED_IN)]
    assert len({e["from"] for e in got}) == wp.CITED_IN
    assert [e["value"] for e in paid] == [str(9 - i) for i in range(wp.CITED_OUT)]
    assert all(e["tx_hash"] and SEED in (e["from"], e["to"]) for e in f.evidence)


def test_a_wallet_that_pays_mostly_into_a_busy_service_is_not_judged() -> None:
    w = scam().pay(22, person(700), SEED, "6").pay(23, SEED, EXCHANGE, "6")
    assert len(w.run()) == 1
    assert w.busy(EXCHANGE, 20).run() == []


def test_the_result_does_not_depend_on_the_order_of_the_graph_or_on_letter_case() -> None:
    w, g = scam(), nx.MultiDiGraph()
    for u, v, k, d in reversed(list(w.g.edges(keys=True, data=True))):
        g.add_edge(u, v, key=k, **d)
    again = detect_wallet_profile(g, edges_of(g), SEED.upper().replace("0X", "0x"))
    assert [f.to_dict() for f in again] == [f.to_dict() for f in w.run()]


# ---- The facts -------------------------------------------------------------------------------

def test_each_fact_is_measured_as_described() -> None:
    w = Wallet().pay(0, person(1), SEED, "1").pay(0.5, SEED, SAFE, "0.25").pay(10, person(1), SEED, "1")
    w.pay(10, person(2), SEED, "1.0033").pay(73, SEED, APP, "0", app=True).pay(73, SEED, SAFE, "0.5")
    f = w.profile().facts
    assert f["senders"] == pytest.approx(2 / 20)
    assert f["round_amounts"] == pytest.approx(2 / 3.0033)
    assert f["repeat_payers"] == pytest.approx(0.5 / 4)
    assert f["long_life"] == pytest.approx(73 / 365)
    assert f["contract_calls"] == pytest.approx(1 / 3)
    assert f["gone_in_a_day"] == pytest.approx(0.25 / 3.0033)


def test_no_fact_counts_for_more_than_its_points() -> None:
    w = Wallet()
    for i in range(300):
        for k in range(8):
            w.pay(i / 20 + k / 1000, person(i), SEED, "1000")
        w.pay(i / 20 + 0.02, SEED, APP, "8000", app=True)
    w.pay(4000, SEED, APP, "0", app=True).pay(4000, SEED, SAFE, "1")
    p = w.profile()
    assert all(0 <= v <= 1 for v in p.facts.values())
    assert all(abs(v) <= abs(POINTS[n]) for n, v in p.points.items())


def test_one_huge_payment_cannot_flag_a_wallet_with_calm_facts() -> None:
    assert salary_earner().pay(300, person(77), SEED, "100000").run() == []


# ---- What never counts -----------------------------------------------------------------------

def test_twenty_dust_senders_change_nothing() -> None:
    for w in (scam(), salary_earner(), shop_with_many_small_customers()):
        dusted = dust_senders(w.g, SEED)
        before = w.run()
        after = detect_wallet_profile(dusted, edges_of(dusted), SEED)
        assert [f.to_dict() for f in after] == [f.to_dict() for f in before]
    two = Wallet().pay(0, person(1), SEED, "5")
    assert detect_wallet_profile(dust_senders(two.g, SEED), edges_of(dust_senders(two.g, SEED)), SEED) == []


def test_tokens_failed_empty_and_own_transfers_change_nothing() -> None:
    w = scam()
    want = w.run()
    for i in range(30):
        w.pay(i * 30, person(100 + i), SEED, "1000", asset="USDT:0x1")
        w.pay(i * 30, person(100 + i), SEED, "5", failed=True)
        w.pay(i * 30, person(100 + i), SEED, "0")
    w.pay(800, SEED, SEED, "1")
    assert [f.to_dict() for f in w.run()] == [f.to_dict() for f in want]


def test_no_inflow_of_value_is_never_flagged() -> None:
    assert Wallet().run() == []
    assert detect_wallet_profile(nx.MultiDiGraph(), [], SEED) == []
    only_out = Wallet().pay(0, SEED, SAFE, "5").pay(1, SEED, person(2), "5")
    assert only_out.run() == []
    only_tokens = Wallet()
    for i in range(30):
        only_tokens.pay(i / 10, person(i), SEED, "100", asset="USDT:0x1")
    assert only_tokens.run() == []


def test_one_sender_or_less_than_one_eth_is_not_judged() -> None:
    one = Wallet().pay(0, person(1), SEED, "50").pay(5, SEED, SAFE, "49")
    assert one.run() == []
    small = Wallet()
    for i in range(9):
        small.pay(i / 10, person(i), SEED, "0.1")
    assert small.pay(8, SEED, SAFE, "0.8").run() == []
    assert len(small.pay(1, person(9), SEED, "0.1").run()) == 1  # exactly 1 ETH is judged


def test_a_wallet_that_sent_nothing_on_is_not_judged() -> None:
    w = Wallet()
    for i in range(12):
        w.pay(i / 2, person(i), SEED, "0.5")
    assert w.run() == []
    assert len(w.pay(9, SEED, SAFE, "1").run()) == 1


def test_half_a_history_and_known_entities_are_not_judged() -> None:
    w = scam()
    known = EntityRegistry()
    known.add(SEED, "Some exchange", "cex", "test")
    assert len(w.run(EntityRegistry())) == 1
    assert w.run(known) == []
    w.g.graph["root_incomplete"] = True
    assert w.run() == []


# ---- Ordinary wallets that look similar --------------------------------------------------------

def shop_with_many_small_customers() -> Wallet:
    """A year of sales at odd prices to 80 customers, some of whom come back; the owner pays suppliers."""
    w = Wallet()
    for i in range(160):
        w.pay(i * 2.2, person(i % 80), SEED, f"{Decimal('0.0137') + Decimal(i) / 3000:.5f}")
        if i % 20 == 19:
            w.pay(i * 2.2 + 1, SEED, person(600 + i % 3), "0.5")
    return w


def group_gift() -> Wallet:
    """Eight friends pay 0.1 ETH each, the organiser buys the present."""
    w = Wallet()
    for i in range(8):
        w.pay(i / 3, person(i), SEED, "0.1")
    return w.pay(4, SEED, SAFE, "0.79")


def exchange_deposit() -> Wallet:
    """One customer's address at an exchange: paid from three own wallets, passed on within minutes to a busy wallet."""
    w = Wallet()
    for i in range(12):
        w.pay(i * 9, person(i % 3), SEED, "2")
        w.pay(i * 9 + 0.01, SEED, EXCHANGE, "1.999")
    return w.busy(EXCHANGE, 50)


def salary_earner() -> Wallet:
    """Paid monthly by one employer, now and then by a friend; pays rent and cashes out."""
    w = Wallet()
    for m in range(14):
        w.pay(30 * m, person(1), SEED, "1.5")
        w.pay(30 * m + 2, SEED, person(2), "0.6")
        w.pay(30 * m + 5, SEED, person(3), "0.5")
    return w.pay(45, person(4), SEED, "0.1").pay(200, person(5), SEED, "0.05")


def new_user_trying_defi() -> Wallet:
    """Buys at two exchanges, then only uses apps, for two weeks."""
    w = Wallet().pay(0, person(1), SEED, "0.99412").pay(1, person(2), SEED, "0.5031")
    for i in range(9):
        w.pay(2 + i, SEED, APP, "0.1" if i % 3 == 0 else "0", app=True)
    return w


def freelancer() -> Wallet:
    """Six clients pay odd amounts about once a quarter; the money goes to an exchange."""
    w = Wallet()
    for i in range(24):
        w.pay(i * 15, person(i % 6), SEED, f"{Decimal('0.4123') + Decimal(i) / 1000:.4f}")
        if i % 4 == 3:
            w.pay(i * 15 + 3, SEED, EXCHANGE, "1.6")
    return w.busy(EXCHANGE, 60)


def own_wallets() -> Wallet:
    """Someone moves money between three own wallets and an exchange for half a year."""
    w = Wallet()
    for i in range(18):
        w.pay(i * 10, person(i % 3), SEED, "1").pay(i * 10 + 4, SEED, person((i + 1) % 3), "0.9")
    return w


def shop_with_round_prices() -> Wallet:
    """New customers all year at 1 ETH each; one supplier is paid every month."""
    w = Wallet()
    for i in range(48):
        w.pay(i * 7.5, person(i), SEED, "1")
        if i % 4 == 3:
            w.pay(i * 7.5 + 1, SEED, SAFE, "3.95")
    return w


def shop_paying_into_its_exchange_account() -> Wallet:
    """A new shop: twelve customers in two weeks, round prices, everything goes to the exchange."""
    w = Wallet()
    for i in range(12):
        w.pay(i, person(i), SEED, "1")
    return w.pay(30, SEED, EXCHANGE, "11.9").busy(EXCHANGE, 29)


def cancelled_party() -> Wallet:
    """Eight friends paid 1 ETH each and all got their money back."""
    w = Wallet()
    for i in range(8):
        w.pay(i / 3, person(i), SEED, "1").pay(5, SEED, person(i), "0.999")
    return w


def rent_payer() -> Wallet:
    """Withdraws a round sum from an exchange every month, pays the rent, and gets a small debt back."""
    w = Wallet()
    for m in range(3):
        w.pay(31 * m, person(1), SEED, "2.5").pay(31 * m + 3, SEED, person(2), "0.8")
    return w.pay(40, SEED, person(3), "0.3").pay(70, person(3), SEED, "0.3")


@pytest.mark.parametrize("make", [shop_with_many_small_customers, group_gift, exchange_deposit, salary_earner,
                                  new_user_trying_defi, freelancer, own_wallets, shop_with_round_prices,
                                  shop_paying_into_its_exchange_account, cancelled_party, rent_payer])
def test_innocent_wallets_are_not_flagged(make) -> None:  # type: ignore[no-untyped-def]
    assert make().run() == []


def ico(amount: str, days: float) -> Wallet:
    """Forty backers pay once each, then the team moves the money to its safe."""
    w = Wallet()
    for i in range(40):
        w.pay(i * days / 40, person(i), SEED, amount)
    return w.pay(days + 20, SEED, SAFE, str(Decimal(amount) * 40 - 1))


def test_known_limit_a_fundraiser_or_a_larger_gift_looks_the_same() -> None:
    """Not wanted, but true: the wallet's own payments do not show whether the backers were cheated."""
    [f] = ico("1", 14).run()
    assert "a fundraiser can look the same" in f.description
    assert ico("1", 300).run() == []  # money that comes in all year is not one campaign
    gift = Wallet()
    for i in range(8):
        gift.pay(i / 3, person(i), SEED, "0.2")
    assert len(gift.pay(4, SEED, SAFE, "1.59").run()) == 1


def test_known_limit_two_own_wallets_moved_together_look_the_same() -> None:
    """Not wanted: one person empties two old wallets, in round amounts, through a new one that is then left unused."""
    w = Wallet().pay(0, person(1), SEED, "3").pay(1, person(2), SEED, "3").pay(7, SEED, SAFE, "5.99")
    assert len(w.run()) == 1


# ---- The shipped numbers -----------------------------------------------------------------------

def test_points_are_the_fitted_ones_and_the_honest_numbers_are_within_the_limit() -> None:
    r = json.loads(RESULTS.read_text(encoding="utf-8"))
    assert r["points"] == dict(POINTS) and r["threshold"] == PROFILE_THRESHOLD
    assert (r["min_senders"], Decimal(str(r["min_received_eth"]))) == (wp.MIN_SENDERS, wp.MIN_RECEIVED)
    assert r["nested"]["listed"] > r["before"]["listed"]
    for family, flagged in r["nested"]["false_alarms"].items():
        assert flagged <= 0.03 * r["wallets"][family]


def test_the_sign_of_every_fact_is_the_expected_one_in_every_fold() -> None:
    r = json.loads(RESULTS.read_text(encoding="utf-8"))
    for fitted in [r["points"], *r["points_without_each_fold"], r["points_with_fair_controls_only"],
                   r["points_with_older_controls_only"]]:
        assert {n for n, p in fitted.items() if p > 0} == {"senders", "round_amounts"}


def test_a_wallet_without_any_sign_has_no_points() -> None:
    assert PROFILE_THRESHOLD >= 1


def test_an_absurd_amount_does_not_crash() -> None:
    w = scam().pay(3, person(50), SEED, "1" + "0" * 59 + ".123456789012345678")
    assert w.profile().facts["round_amounts"] < 0.001  # it dwarfs the round payments and is not round itself

"""A sweep into a busy service wallet is a weaker sign than a sweep into an ordinary wallet."""
from __future__ import annotations

import networkx as nx
import pytest

from backend.entities import EntityRegistry
from backend.heuristics import RISK_THRESHOLD, analyze, compute_risk_score, detect_collect_sweep
from backend.rule_service_destination import (DAY_S, SERVICE_MIN_PAYERS, behaves_like_deposit_address,
                                              downgrade_service_sweep, looks_like_service)
from backend.transfers import Finding, edges_of

T0 = 1_700_000_000
SEED, DEST, HUB = "0x" + "aa" * 20, "0x" + "bb" * 20, "0x" + "cc" * 20


def addr(i: int) -> str:
    return f"0x{i:040x}"


def pay(g: nx.MultiDiGraph, src: str, dst: str, value: str, t: int, asset: str = "ETH", is_error: bool = False) -> None:
    h = f"0x{g.number_of_edges():064x}"
    g.add_edge(src, dst, key=h, tx_hash=h, timestamp=t, value=value, asset=asset, hop=0, is_error=is_error)


def sweep(senders: int = 4) -> nx.MultiDiGraph:
    """``senders`` people pay the seed, which sends everything to DEST once."""
    g = nx.MultiDiGraph()
    for i in range(senders):
        pay(g, addr(100 + i), SEED, "1", T0 + i * DAY_S)
    pay(g, SEED, DEST, str(senders), T0 + 30 * DAY_S)
    return g


def crowd(g: nx.MultiDiGraph, n: int, value: str = "0.5", every: int = 3600, asset: str = "ETH",
          is_error: bool = False, first: int = 1000) -> nx.MultiDiGraph:
    """``n`` other addresses pay DEST after the sweep."""
    for i in range(n):
        pay(g, addr(first + i), DEST, value, T0 + 30 * DAY_S + 60 + i * every, asset, is_error)
    return g


def lowered(g: nx.MultiDiGraph) -> tuple[list[Finding], list[Finding]]:
    before = detect_collect_sweep(g, edges_of(g), SEED, EntityRegistry())  # as found, before analyze() lowers it
    return before, downgrade_service_sweep(before, g, edges_of(g))


def test_sweep_into_an_ordinary_wallet_stays_critical() -> None:
    before, after = lowered(crowd(sweep(), 5))
    assert len(before) == 1 and after == before
    assert compute_risk_score(after) >= RISK_THRESHOLD


def test_shop_paying_into_its_exchange_account_is_lowered_with_a_reason() -> None:
    g = crowd(sweep(12), SERVICE_MIN_PAYERS)
    before, (f,) = lowered(g)
    assert before[0].severity == "critical"  # the finding given is not changed in place
    assert f.severity == "low" and compute_risk_score([f]) < RISK_THRESHOLD
    assert f"{SERVICE_MIN_PAYERS} different addresses" in f.description
    assert "not proof" in f.description
    cited = [e for e in f.evidence if e["role"] == "service_sign"]
    assert len({e["from"] for e in cited}) == SERVICE_MIN_PAYERS and {e["to"] for e in cited} == {DEST}
    real = {(d["tx_hash"], u, v) for u, v, d in g.edges(data=True)}
    assert all((e["tx_hash"], e["from"], e["to"]) in real for e in f.evidence)
    assert f.evidence[:len(before[0].evidence)] == before[0].evidence


def test_scam_that_cashes_out_at_a_service_is_lowered_too() -> None:
    """The known price of this rule: the same picture as the shop, so the text must not call the wallet innocent."""
    _, (f,) = lowered(crowd(sweep(25), SERVICE_MIN_PAYERS))
    assert f.severity == "low" and "scam can cash out" in f.description


@pytest.mark.parametrize("extra", [
    {"value": "0.0009"}, {"value": "0"}, {"is_error": True}, {"asset": "USDT:" + addr(7)},
    {"every": DAY_S},  # as many payers, but spread over months: a popular person, not a service
], ids=["dust", "zero", "reverted", "token", "slow"])
def test_payments_that_do_not_make_a_service(extra: dict) -> None:
    g = crowd(sweep(), SERVICE_MIN_PAYERS, **extra)
    assert looks_like_service(g, edges_of(g), DEST) is None


def test_one_payer_many_times_is_not_a_crowd() -> None:
    g = sweep()
    for i in range(200):
        pay(g, addr(5), DEST, "1", T0 + 30 * DAY_S + i)
        pay(g, DEST, DEST, "1", T0 + 30 * DAY_S + i)
    assert looks_like_service(g, edges_of(g), DEST) is None


def test_group_gift_goes_to_a_person() -> None:
    before, after = lowered(sweep(10))  # still a false alarm of the old rule; this rule cannot clear it
    assert after == before


def test_hub_is_a_service() -> None:
    g = sweep()
    g.add_node(DEST, hub=True)
    found = looks_like_service(g, edges_of(g), DEST)
    assert found is not None and "high-volume" in found.text and found.transfers
    assert looks_like_service(g, edges_of(g), addr(9)) is None  # nothing known about it


def test_other_findings_are_left_alone() -> None:
    g = crowd(sweep(), SERVICE_MIN_PAYERS)
    other = Finding("RAPID_EXIT", "medium", 0.9, "x", 1, [{"role": "sweep", "to": DEST}], DEST)
    assert downgrade_service_sweep([other], g, edges_of(g)) == [other]


def deposit(times: int = 6, delay: int = 1800, senders: int = 2, share: float = 1.0) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for i in range(times):
        t = T0 + i * 5 * DAY_S
        pay(g, addr(100 + i % senders), SEED, "2", t)
        pay(g, SEED, HUB, str(2 * share), t + delay)
    return g


def test_exchange_deposit_address_is_recognised_and_cited() -> None:
    g = deposit()
    found = behaves_like_deposit_address(g, edges_of(g), SEED)
    assert found is not None and HUB in found.text and "6 times" in found.text
    assert len(found.transfers) == 6 and all(e.to_addr == HUB for e in found.transfers)


@pytest.mark.parametrize("g", [
    deposit(times=2), deposit(delay=3 * DAY_S), deposit(share=0.5), sweep(), nx.MultiDiGraph(),
], ids=["twice", "slow", "keeps half", "one sweep", "empty"])
def test_not_a_deposit_address(g: nx.MultiDiGraph) -> None:
    assert behaves_like_deposit_address(g, edges_of(g), SEED) is None


def test_no_exchange_is_ever_named() -> None:
    g = crowd(sweep(), SERVICE_MIN_PAYERS)
    texts = [lowered(g)[1][0].description, behaves_like_deposit_address(deposit(), edges_of(deposit()), SEED).text]
    assert not any(n in t.lower() for t in texts for n in ("binance", "coinbase", "kraken", "okx", "huobi"))


def test_analyze_applies_the_downgrade_and_keeps_strangers_out_of_the_timeline() -> None:
    report = analyze(crowd(sweep(12), SERVICE_MIN_PAYERS), SEED, EntityRegistry())
    (f,) = [f for f in report.findings if f.heuristic_id == "COLLECT_SWEEP"]
    assert f.severity == "low" and report.risk_score < RISK_THRESHOLD
    assert report.timeline and not any("service_sign" in flag for e in report.timeline for flag in e["flags"])

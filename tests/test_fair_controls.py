"""Sampling helpers of the v4 test sets. No request is made."""
from __future__ import annotations

import random
from decimal import Decimal

from backend.fetcher import Transfer
from research.sample_fair_controls import candidates, deposit_target, quotas
from research.wallet_facts import facts

W = "0x" + "aa" * 20
A, B, C, HOT = ("0x" + c * 40 for c in "1234")


def t(frm: str, to: str, value: str, ts: int, asset: str = "ETH", err: bool = False) -> Transfer:
    return Transfer(f"0x{ts:064x}", ts, ts, frm, to, Decimal(value), asset, None, "txlist", err, 0)


def test_quotas_add_up_and_follow_the_shares():
    q = quotas([(2018, 1, False)] * 6 + [(2018, 1, True)] * 3 + [(2022, 2, False)], 25)
    assert sum(q.values()) == 25
    assert q == {(2018, 1, False): 15, (2018, 1, True): 8, (2022, 2, False): 2} or q[(2018, 1, False)] == 15


def test_candidates_decode_token_recipients_and_are_distinct():
    data = "0xa9059cbb" + "0" * 24 + "2" * 40 + "0" * 64
    txs = [{"from": A, "to": HOT, "hash": "0x1", "input": data}] * 40
    got = candidates(txs, random.Random(1))
    assert {(a, s) for a, s, _ in got} == {(A, "sender"), (B, "token recipient")}


def test_facts_find_the_payer_the_collector_and_receive_only():
    x = facts(W, [t(A, W, "1", 10), t(B, W, "2", 20), t(W, C, "0.1", 30), t(W, HOT, "2.8", 40)])
    assert (x.funder, x.collector, x.senders, x.recipients, x.receive_only) == (A, HOT, 2, 2, False)
    assert facts(W, [t(A, W, "1", 10), t(W, C, "1", 30, err=True)]).receive_only
    assert facts(W, []).stratum is None


def test_deposit_target_needs_two_payments_and_one_destination():
    ins = [t(A, W, "1", 10), t(B, W, "2", 20)]
    assert deposit_target(W, [*ins, t(W, HOT, "2.9", 40)]) == HOT
    assert deposit_target(W, [ins[0], t(W, HOT, "1", 40)]) is None
    assert deposit_target(W, [*ins, t(W, HOT, "1.5", 40), t(W, C, "1.4", 41)]) is None
    assert deposit_target(W, [*ins, t(W, HOT, "2.9", 40), t(W, C, "5", 41, "USDT:0x1")]) is None


def test_when_only_receive_only_places_are_left_only_recipients_are_looked_at():
    from research.sample_fair_controls import only_receivers_left

    assert only_receivers_left({(2019, 0, True): 2, (2020, 1, False): 0}, 0)
    assert not only_receivers_left({(2019, 0, True): 2, (2020, 1, False): 1}, 0)
    assert not only_receivers_left({(2019, 0, True): 2}, 1)
    assert not only_receivers_left({}, 0)
    txs = [{"from": A, "to": HOT, "hash": "0x1"}, {"from": B, "to": C, "hash": "0x2"}] * 20
    got = candidates(txs, random.Random(1), 20, receivers=True)
    assert {(a, s) for a, s, _ in got} == {(HOT, "recipient"), (C, "recipient")}


def test_a_worker_that_finds_everything_full_skips_instead_of_crashing():
    import asyncio
    import io

    from research.sample_fair_controls import PLANS, Sampler

    class NoRequests:
        async def fetch_page(self, *_: object, **__: object) -> list[dict[str, str]]:
            return [{"timeStamp": "1500000000"}]

    s = Sampler(NoRequests(), PLANS["dev"], {}, set(), set(), io.StringIO(), [])  # type: ignore[arg-type]
    s.deposit_left = 0
    assert asyncio.run(s.judge(A)) == ("stratum full or not needed", None)


def test_a_half_written_last_line_is_cut_before_continuing(tmp_path):
    from research.sample_fair_controls import read_progress

    p = tmp_path / "p.jsonl"
    p.write_text('{"h": 1}\n{"block": 5, "verdicts": {}}\n{"block": 6, "ver')
    assert read_progress(p) == [{"h": 1}, {"block": 5, "verdicts": {}}]
    assert p.read_text() == '{"h": 1}\n{"block": 5, "verdicts": {}}\n'

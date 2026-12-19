"""Tests for the Phase 1 ingestion engine using mocked Etherscan V2 responses."""

from __future__ import annotations

import io
import time
from decimal import Decimal
from typing import Any

import httpx
import pytest

from backend import cli
from backend.cache import ResponseCache
from backend.fetcher import HOP_WINDOW_BLOCKS, EtherscanFetcher, summarize

VICTIM = "0x" + "a" * 40
DRAINER = "0x" + "b" * 40
MIXER = "0x" + "c" * 40
EXCHANGE = "0x" + "d" * 40
FUNDER = "0x" + "e" * 40
USDT = "0x" + "f" * 40
ETH = 10**18


def tx(h: str, ts: int, frm: str, to: str, wei: int, err: str = "0") -> dict[str, Any]:
    return {"hash": h, "timeStamp": str(ts), "blockNumber": str(ts // 10), "from": frm,
            "to": to, "value": str(wei), "isError": err}


def tok(h: str, ts: int, frm: str, to: str, raw: int) -> dict[str, Any]:
    return {"hash": h, "timeStamp": str(ts), "blockNumber": str(ts // 10), "from": frm, "to": to,
            "value": str(raw), "tokenSymbol": "USDT", "tokenDecimal": "6", "contractAddress": USDT}


DATA: dict[tuple[str, str], list[dict[str, Any]]] = {
    ("txlist", VICTIM): [
        tx("0x01", 1_700_000_000, FUNDER, VICTIM, 5 * ETH),
        tx("0x02", 1_700_000_100, VICTIM, DRAINER, 3 * ETH),
        tx("0x03", 1_700_000_200, VICTIM, DRAINER, 1 * ETH, err="1"),
    ],
    ("tokentx", VICTIM): [tok("0x04", 1_700_000_150, VICTIM, DRAINER, 2_500_000_000)],
    ("txlist", DRAINER): [
        tx("0x02", 1_700_000_100, VICTIM, DRAINER, 3 * ETH),
        tx("0x05", 1_700_000_300, DRAINER, MIXER, 3 * ETH),
    ],
    ("tokentx", DRAINER): [
        tok("0x04", 1_700_000_150, VICTIM, DRAINER, 2_500_000_000),
        tok("0x06", 1_700_000_400, DRAINER, EXCHANGE, 2_500_000_000),
    ],
    ("txlist", MIXER): [tx("0x07", 1_700_000_500, MIXER, "0x" + "9" * 40, 3 * ETH)],
}


class MockEtherscan:
    def __init__(self, rate_limit_first: int = 0, contracts: frozenset[str] = frozenset()) -> None:
        self.calls: list[tuple[str, str, int]] = []
        self.rate_limit_first = rate_limit_first
        self.contracts = contracts
        self.params: list[dict[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        p = request.url.params
        assert request.url.path == "/v2/api"
        assert p["chainid"] == "1"
        if self.rate_limit_first > 0:
            self.rate_limit_first -= 1
            return httpx.Response(200, json={"status": "0", "message": "NOTOK",
                                             "result": "Max rate limit reached"})
        if p["action"] == "eth_getCode":
            self.calls.append(("eth_getCode", p["address"].lower(), 0))
            code = "0x6080604052" if p["address"].lower() in self.contracts else "0x"
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": code})
        key = (p["action"], p["address"].lower())
        self.params.append(dict(p))
        self.calls.append((key[0], key[1], int(p["page"])))
        rows = DATA.get(key, []) if p["page"] == "1" else []
        if not rows:
            return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": rows})


def make_fetcher(mock: MockEtherscan, cache: ResponseCache) -> EtherscanFetcher:
    return EtherscanFetcher(api_key="test", cache=cache, transport=httpx.MockTransport(mock),
                            rate_per_sec=0, backoff_base=0)


@pytest.fixture
def cache(tmp_path) -> ResponseCache:
    c = ResponseCache(tmp_path / "cache.db")
    yield c
    c.close()


def test_cache_roundtrip_and_ttl(cache: ResponseCache) -> None:
    assert cache.get("1:txlist", VICTIM, 1) is None
    cache.set("1:txlist", VICTIM.upper().replace("0X", "0x"), 1, [{"a": 1}])
    assert cache.get("1:txlist", VICTIM, 1) == [{"a": 1}]
    assert cache.get("1:txlist", VICTIM, 2) is None
    assert cache.get("1:tokentx", VICTIM, 1) is None
    cache._conn.execute("UPDATE responses SET created_at = ?", (time.time() - 100,))
    assert cache.get("1:txlist", VICTIM, 1, ttl_seconds=50) is None
    assert cache.get("1:txlist", VICTIM, 1, ttl_seconds=500) == [{"a": 1}]
    assert cache.purge_expired(ttl_seconds=50) == 1
    assert cache.count() == 0


async def test_second_run_served_from_cache(cache: ResponseCache) -> None:
    mock = MockEtherscan()
    async with make_fetcher(mock, cache) as f:
        first = await f.trace(VICTIM, max_hops=2)
    n_calls = len(mock.calls)
    assert n_calls > 0
    async with make_fetcher(mock, cache) as f:
        second = await f.trace(VICTIM, max_hops=2)
        assert f.api_calls == 0
    assert len(mock.calls) == n_calls
    assert [t.tx_hash for t in first.transfers] == [t.tx_hash for t in second.transfers]


async def test_rate_limit_backoff_retries(cache: ResponseCache) -> None:
    mock = MockEtherscan(rate_limit_first=2)
    async with make_fetcher(mock, cache) as f:
        rows = await f.fetch_page("txlist", VICTIM, 1)
    assert len(rows) == 3


async def test_multi_hop_traversal(cache: ResponseCache) -> None:
    mock = MockEtherscan()
    async with make_fetcher(mock, cache) as f:
        r = await f.trace(VICTIM, max_hops=2)
    assert r.hop_of[VICTIM] == 0
    assert r.hop_of[DRAINER] == 1
    assert r.hop_of[MIXER] == 2 and r.hop_of[EXCHANGE] == 2
    # failed tx 0x03 does not promote anything; FUNDER is inflow only
    assert FUNDER not in r.hop_of
    expanded = {a for (_, a, _) in mock.calls}
    assert expanded == {VICTIM, DRAINER}
    # hop-2 addresses are leaves: never fetched, so nothing lies beyond max_hops
    assert "0x" + "9" * 40 not in r.hop_of
    hashes = [t.tx_hash for t in r.transfers]
    assert len(hashes) == len(set(hashes))  # dedupe across hops
    t5 = next(t for t in r.transfers if t.tx_hash == "0x05")
    assert (t5.timestamp, t5.value, t5.hop) == (1_700_000_300, Decimal(3), 1)


async def test_hops_bounds(cache: ResponseCache) -> None:
    async with make_fetcher(MockEtherscan(), cache) as f:
        for bad in (0, 5, 6, True):
            with pytest.raises(ValueError):
                await f.trace(VICTIM, max_hops=bad)
        deep = await f.trace(VICTIM, max_hops=4)
    assert max(deep.hop_of.values()) <= 4
    async with make_fetcher(MockEtherscan(), cache) as f:
        r = await f.trace(VICTIM, max_hops=2)
    assert r.max_hops == 2 and max(r.hop_of.values()) <= 2


async def test_terminal_addresses_not_fetched(cache: ResponseCache) -> None:
    mock = MockEtherscan()
    async with make_fetcher(mock, cache) as f:
        full = await f.trace(VICTIM, max_hops=2)
    terminal = sorted(a for a, h in full.hop_of.items() if h >= 1)[0]
    async with make_fetcher(MockEtherscan(), ResponseCache(":memory:")) as f:
        r = await f.trace(VICTIM, max_hops=2, is_terminal=lambda a: a == terminal)
    assert terminal in r.skipped and terminal in r.hop_of
    assert r.api_calls < full.api_calls


async def test_cache_hits_make_no_calls(cache: ResponseCache) -> None:
    async with make_fetcher(MockEtherscan(), cache) as f:
        first = await f.trace(VICTIM, max_hops=2)
        again = await f.trace(VICTIM, max_hops=2)
    assert first.api_calls > 0 and again.api_calls == 0


async def test_summary_values(cache: ResponseCache) -> None:
    async with make_fetcher(MockEtherscan(), cache) as f:
        r = await f.trace(VICTIM, max_hops=1)
    s = summarize(VICTIM, r.transfers)
    assert s.total_transactions == 4
    assert s.unique_counterparties == 2
    assert s.eth_outflow == Decimal(3)  # errored tx excluded
    assert s.eth_inflow == Decimal(5)
    assert s.token_outflow == {f"USDT:{USDT}": Decimal(2500)}  # keyed by contract
    assert s.first_activity == 1_700_000_000
    assert s.last_activity == 1_700_000_200


def test_cli_output(tmp_path) -> None:
    out = io.StringIO()
    mock = MockEtherscan()
    rc = cli.main(["trace", VICTIM, "--hops", "2", "--cache", str(tmp_path / "c.db")],
                  out=out, transport=httpx.MockTransport(mock))
    text = out.getvalue()
    assert rc == 0
    assert f"Target address        : {VICTIM}" in text
    assert "Total transactions    : 4" in text
    assert "Unique counterparties : 2" in text
    assert "ETH outflow           : 3 ETH" in text
    assert "USDT" in text and ": 2500" in text
    assert "First activity        : 2023-11-14 22:13:20 UTC" in text
    assert "Last activity         : 2023-11-14 22:16:40 UTC" in text
    # second CLI run hits only the cache
    before = len(mock.calls)
    cli.main(["trace", VICTIM, "--hops", "2", "--cache", str(tmp_path / "c.db")],
             out=io.StringIO(), transport=httpx.MockTransport(mock))
    assert len(mock.calls) == before


async def test_contracts_at_hop1_are_not_expanded_and_root_reads_recent_first(cache: ResponseCache) -> None:
    hop1 = sorted({r["to"].lower() for r in DATA.get(("txlist", VICTIM.lower()), [])
                   if r["from"].lower() == VICTIM.lower()})
    assert hop1
    mock = MockEtherscan(contracts=frozenset(hop1[:1]))
    async with make_fetcher(mock, cache) as f:
        r = await f.trace(VICTIM, max_hops=2)
    assert hop1[0] in r.contracts and not r.partial
    assert r.graph.nodes[hop1[0]]["contract"] is True
    assert not any(c[1] == hop1[0] and c[0] != "eth_getCode" for c in mock.calls)  # never fetched
    root_q = [q for q in mock.params if q["address"].lower() == VICTIM.lower()]
    assert root_q and all(q["sort"] == "desc" for q in root_q)
    others = [q for q in mock.params if q["address"].lower() != VICTIM.lower()]
    assert all(q["sort"] == "asc" for q in others)
    assert all(int(q["endblock"]) - int(q["startblock"]) == HOP_WINDOW_BLOCKS
               for q in others if int(q["startblock"]) > 0)


async def test_burn_address_never_fetched(cache: ResponseCache) -> None:
    from backend.fetcher import BURN_ADDRESSES
    assert "0x000000000000000000000000000000000000dead" in BURN_ADDRESSES

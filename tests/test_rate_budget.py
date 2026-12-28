"""The request rate fits Etherscan's free tier (3/s, 100,000 a day) and a timeout costs the least important reads."""
from __future__ import annotations

from typing import Any

import httpx
import pytest

from backend.cache import ResponseCache
from backend.fetcher import DEFAULT_RATE_PER_SEC, EtherscanError, EtherscanFetcher

SEED = "0x" + "f" * 40
SMALL, BIG = "0x" + "1" * 40, "0x" + "e" * 40  # SMALL sorts first, BIG gets the most
ETH = 10**18


def test_default_rate_leaves_room_below_the_free_tier() -> None:
    assert 2.5 <= DEFAULT_RATE_PER_SEC < 3.0  # at exactly 3.0, four requests can land in one server second


def make(handler: Any) -> EtherscanFetcher:
    return EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"), rate_per_sec=0, backoff_base=0,
                            transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("call", ["fetch_transfers", "is_contract"])
async def test_used_up_daily_quota_is_not_retried(call: str) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params["action"])
        return httpx.Response(200, json={"status": "0", "message": "NOTOK",
                                         "result": "Max daily rate limit reached. 100000 (100%) of 100000"})

    async with make(handler) as f:
        with pytest.raises(EtherscanError, match="daily"):
            await getattr(f, call)(SEED)
    assert len(seen) == len(set(seen))  # each list was asked for once


async def test_the_largest_recipient_is_read_first() -> None:
    order: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        a = p["address"].lower()
        if p["action"] == "eth_getCode":
            order.append(("code", a))
            return httpx.Response(200, json={"result": "0x"})
        if a != SEED:
            order.append((p["action"], a))
        rows = [{"hash": f"0x{i:064x}", "timeStamp": str(1000 + i), "blockNumber": str(i), "from": SEED, "to": to,
                 "value": str(v), "isError": "0"} for i, (to, v) in enumerate([(SMALL, ETH), (BIG, 9 * ETH)], 1)]
        ok = a == SEED and p["action"] == "txlist"
        return httpx.Response(200, json={"status": "1" if ok else "0", "result": rows if ok else [],
                                         "message": "OK" if ok else "No transactions found"})

    async with make(handler) as f:
        r = await f.trace(SEED, max_hops=2)
    assert [a for kind, a in order if kind == "code"] == [BIG, SMALL]
    assert [a for kind, a in order if kind == "txlist"] == [BIG, SMALL]
    assert list(r.hop_of) == [SEED, BIG, SMALL]

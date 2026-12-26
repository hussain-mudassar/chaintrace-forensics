"""Internal transactions (ETH sent by contract code), the shared request limiter and its rate setting."""

from __future__ import annotations

import asyncio
import io
import logging
import time
from decimal import Decimal
from typing import Any

import httpx
import pytest

from backend import cli, fetcher as fetcher_mod
from backend.api import create_app
from backend.cache import ResponseCache
from backend.fetcher import (HOP_WINDOW_BLOCKS, INTERNAL_MAX_HOP, PAGES_BY_HOP, EtherscanError, EtherscanFetcher,
                             RateLimiter, TraceResult, default_rate_per_sec, summarize)
from backend.report import build_case
from tests.test_fetcher import DATA, VICTIM, MockEtherscan

ROOT = "0x" + "1" * 40  # the contract being traced
CALLER = "0x" + "2" * 40
OUT = "0x" + "3" * 40
OUT2 = "0x" + "4" * 40
NEXT = "0x" + "5" * 40
ETH = 10**18
T0 = 1_700_000_000
SECRET = "SECRETKEY0123456789"
Row = dict[str, Any]


def tx(h: int, frm: str, to: str, wei: int, ts: int = T0, **over: Any) -> Row:
    return {"hash": f"0x{h:064x}", "timeStamp": str(ts), "blockNumber": str(ts // 10), "from": frm, "to": to,
            "value": str(wei), "isError": "0", **over}


def itx(h: int, frm: str, to: str, wei: int, trace: str = "0", ts: int = T0, **over: Any) -> Row:
    """Row shape documented by Etherscan for txlistinternal."""
    return tx(h, frm, to, wei, ts, **{"contractAddress": "", "input": "", "type": "call", "gas": "2300",
                                      "gasUsed": "0", "traceId": trace, "errCode": "", **over})


class Mock:
    def __init__(self, data: dict[tuple[str, str], list[Row]], internal: Any = None) -> None:
        self.data, self.internal = data, internal  # internal: async override for the optional list
        self.params: list[dict[str, str]] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        p = dict(request.url.params)
        self.params.append(p)
        if p["action"] == "eth_getCode":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "0x"})
        if p["action"] == "txlistinternal" and self.internal is not None:
            return await self.internal(p)
        size, page = int(p["offset"]), int(p["page"])
        rows = self.data.get((p["action"], p["address"]), [])[(page - 1) * size:page * size]
        if not rows:
            return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": rows})

    def count(self, action: str) -> int:
        return sum(p["action"] == action for p in self.params)


def fetcher(mock: Any, **kw: Any) -> EtherscanFetcher:
    return EtherscanFetcher(**{"api_key": SECRET, "cache": ResponseCache(":memory:"), "rate_per_sec": 0,
                               "backoff_base": 0, "read_internal": True,
                               "transport": httpx.MockTransport(mock), **kw})


async def trace(internal: list[Row], txlist: list[Row] | None = None, hops: int = 1) -> TraceResult:
    async with fetcher(Mock({("txlistinternal", ROOT): internal, ("txlist", ROOT): txlist or []})) as f:
        return await f.trace(ROOT, max_hops=hops)


async def test_contract_outflow_is_found_ranked_and_followed() -> None:
    late = T0 + 1000
    mock = Mock({("txlist", ROOT): [tx(1, CALLER, ROOT, 5 * ETH)],
                 ("txlistinternal", ROOT): [itx(1, ROOT, OUT, 1 * ETH, "0"), itx(2, ROOT, OUT2, 4 * ETH, ts=late)],
                 ("txlist", OUT2): [tx(3, OUT2, NEXT, 4 * ETH, late + 60)]})
    async with fetcher(mock) as f:
        r = await f.trace(ROOT, max_hops=2, max_fanout=1)
    assert r.internal_status == "ok" and r.meta()["internal_status"] == "ok" and not r.partial
    assert r.hop_of == {ROOT: 0, OUT2: 1, NEXT: 2}  # larger share of outflow wins the single place
    assert r.graph.has_edge(OUT2, NEXT)
    hop1 = [p for p in mock.params if p["address"] == OUT2 and p["action"] == "txlist"]
    assert [(int(p["startblock"]), int(p["endblock"])) for p in hop1] == [
        (late // 10, late // 10 + HOP_WINDOW_BLOCKS)]  # entry block comes from the internal row
    s = summarize(ROOT, r.transfers)
    assert (s.eth_inflow, s.eth_outflow) == (Decimal(5), Decimal(5))
    assert build_case(r.graph, ROOT, 2, None)["summary"]["outflow"] == {"ETH": "5"}


async def test_without_the_list_the_same_contract_looks_silent() -> None:
    mock = Mock({("txlist", ROOT): [tx(1, CALLER, ROOT, ETH)], ("txlistinternal", ROOT): [itx(1, ROOT, OUT, ETH)]})
    async with fetcher(mock, read_internal=False) as f:
        r = await f.trace(ROOT)
    assert r.hop_of == {ROOT: 0} and mock.count("txlistinternal") == 0
    assert r.meta()["internal_status"] == "not_read"


async def test_root_only_newest_first() -> None:
    assert INTERNAL_MAX_HOP == 0
    mock = Mock({("txlist", ROOT): [tx(1, ROOT, OUT, ETH)], ("txlist", OUT): [tx(2, OUT, NEXT, ETH)]})
    async with fetcher(mock) as f:
        await f.trace(ROOT, max_hops=3)
    got = [p for p in mock.params if p["action"] == "txlistinternal"]
    assert [(p["address"], p["sort"], p["page"], p["module"]) for p in got] == [(ROOT, "desc", "1", "account")]


async def test_wallet_without_internal_rows_only_costs_one_extra_request() -> None:
    runs = []
    for read in (False, True):
        mock = MockEtherscan()
        async with fetcher(mock, read_internal=read) as f:
            r = await f.trace(VICTIM, max_hops=2)
        meta = {k: v for k, v in r.meta().items() if k not in ("elapsed_s", "internal_status")}
        runs.append((r.transfers, r.hop_of, sorted(r.graph.edges(keys=True, data=True), key=str),
                     sorted(r.graph.nodes(data=True)), meta, build_case(r.graph, VICTIM, 2, None), len(mock.calls)))
    assert DATA and runs[0][:-1] == runs[1][:-1]
    assert runs[1][-1] == runs[0][-1] + 1


async def test_several_transfers_of_one_transaction_stay_apart() -> None:
    rows = [itx(1, ROOT, OUT, ETH, "0"), itx(1, ROOT, OUT, ETH, "1"), itx(1, ROOT, OUT, ETH, "0_1"),
            itx(1, ROOT, OUT, ETH, "1")]  # the last one repeats a row, as when pages shift
    r = await trace(rows)
    assert r.graph.number_of_edges(ROOT, OUT) == 3
    assert [t.trace_id for t in r.transfers] == ["0", "0_1", "1"]
    assert summarize(ROOT, r.transfers).eth_outflow == 3


async def test_missing_trace_id_keeps_different_amounts() -> None:
    rows = [itx(1, ROOT, OUT, ETH), itx(1, ROOT, OUT, 2 * ETH)]
    for row in rows:
        del row["traceId"]
    r = await trace(rows)
    assert r.graph.number_of_edges(ROOT, OUT) == 2 and r.rows_rejected == 0


async def test_not_merged_with_normal_row_and_top_level_not_counted_twice() -> None:
    top = tx(1, ROOT, OUT, ETH)  # an account with delegated code can appear as both
    r = await trace([itx(1, ROOT, OUT, ETH, "0"), itx(1, ROOT, OUT, 2 * ETH, "1")], [top])
    assert sorted((t.kind, t.value) for t in r.transfers) == [("txlist", 1), ("txlistinternal", 2)]
    assert r.graph.number_of_edges(ROOT, OUT) == 2


async def test_self_destruct_payout_is_an_outflow() -> None:
    r = await trace([itx(1, ROOT, OUT, 3 * ETH, type="suicide")])
    assert r.hop_of.get(OUT) == 1 and summarize(ROOT, r.transfers).eth_outflow == 3


async def test_reverted_rows_are_kept_but_never_followed() -> None:
    rows = [itx(1, ROOT, OUT, ETH, isError="1"), itx(2, ROOT, OUT2, ETH)]  # 2: only its parent says it failed
    r = await trace(rows, [tx(2, CALLER, ROOT, ETH, isError="1")])
    assert r.hop_of == {ROOT: 0} and all(t.is_error for t in r.transfers) and len(r.transfers) == 3
    assert summarize(ROOT, r.transfers).eth_outflow == 0
    assert build_case(r.graph, ROOT, 1, None)["graph"]["edges"] == []


async def test_rows_that_move_no_eth_are_ignored() -> None:
    r = await trace([itx(1, ROOT, OUT, ETH, type="delegatecall"), itx(2, ROOT, OUT, ETH, type="callcode"),
                     itx(3, ROOT, OUT, 0), itx(4, ROOT, ROOT, ETH), itx(5, ROOT, OUT, 0, type="staticcall")])
    assert r.transfers == [] and r.hop_of == {ROOT: 0} and r.rows_rejected == 0


async def test_create_uses_the_new_contract_as_recipient() -> None:
    r = await trace([itx(1, ROOT, "", ETH, type="create2", contractAddress=OUT)])
    (t,) = r.transfers
    assert (t.to_addr, t.to_contract, t.asset) == (OUT, True, "ETH")


async def test_malformed_rows_are_rejected_and_counted() -> None:
    bad = [itx(1, ROOT, OUT, ETH, "0' OR 1=1"), itx(1, ROOT, OUT, ETH, "0\n"), itx(1, ROOT, "", ETH),
           itx(1, ROOT, OUT, ETH, type="<img>"), itx(1, ROOT, OUT, ETH, type=["call"]),
           itx(1, ROOT, OUT, ETH, traceId=7), itx(1, ROOT, OUT, ETH, value="NaN"), "not-a-dict"]
    r = await trace([*bad, itx(9, ROOT, OUT, ETH)])  # type: ignore[list-item]
    assert len(r.transfers) == 1 and r.rows_rejected == len(bad)


async def test_page_budget_and_saturation_match_the_other_lists() -> None:
    mock = Mock({("txlistinternal", ROOT): [itx(i, ROOT, OUT, ETH) for i in range(100)]})
    async with fetcher(mock, page_size=10) as f:
        r = await f.trace(ROOT, max_hops=1)
    assert mock.count("txlistinternal") == PAGES_BY_HOP[0]
    assert r.root_saturated and r.stop_reason == "page_budget" and len(r.transfers) == 10 * PAGES_BY_HOP[0]


@pytest.mark.parametrize("message", ["No transactions found", "No internal transactions found"])
async def test_empty_reply_is_ok_and_cached(message: str) -> None:
    async def empty(p: dict[str, str]) -> httpx.Response:
        return httpx.Response(200, json={"status": "0", "message": message, "result": []})

    mock = Mock({}, empty)
    async with fetcher(mock) as f:
        r = await f.trace(ROOT, max_hops=1)
        again = await f.trace(ROOT, max_hops=1)
    assert r.internal_status == again.internal_status == "ok"
    assert again.api_calls == 0 and mock.count("txlistinternal") == 1


async def test_unsupported_action_is_marked_not_fatal(caplog: pytest.LogCaptureFixture) -> None:
    async def refuse(p: dict[str, str]) -> httpx.Response:
        return httpx.Response(200, json={"status": "0", "message": "NOTOK",
                                         "result": f"Error! Missing Or invalid Action name apikey={SECRET}"})

    mock = Mock({("txlist", ROOT): [tx(1, ROOT, OUT, ETH)]}, refuse)
    async with fetcher(mock) as f:
        with caplog.at_level(logging.WARNING):
            r = await f.trace(ROOT)
        await f.trace(ROOT)
    assert r.hop_of == {ROOT: 0, OUT: 1} and r.meta()["internal_status"] == "failed"
    assert mock.count("txlistinternal") == 2  # an error is never cached
    assert "internal transactions not read" in caplog.text and SECRET not in caplog.text


async def test_hanging_list_leaves_time_for_the_next_hop() -> None:
    async def hang(p: dict[str, str]) -> httpx.Response:
        await asyncio.sleep(30)
        raise AssertionError("not cancelled")

    mock = Mock({("txlist", ROOT): [tx(1, ROOT, OUT, ETH)], ("txlist", OUT): [tx(2, OUT, NEXT, ETH)]}, hang)
    async with fetcher(mock) as f:
        t0 = time.monotonic()
        r = await f.trace(ROOT, max_hops=2, time_budget_s=1.0)
    assert time.monotonic() - t0 < 1.0
    assert r.internal_status == "timed_out" and r.hop_of.get(NEXT) == 2 and not r.time_exhausted


async def test_required_list_failure_still_raises_and_leaves_no_task() -> None:
    async def hang(p: dict[str, str]) -> httpx.Response:
        await asyncio.sleep(30)
        raise AssertionError("not cancelled")

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["action"] == "txlistinternal":
            return await hang({})
        return httpx.Response(403, text="forbidden")

    async with fetcher(handler) as f:
        with pytest.raises(EtherscanError):
            await f.trace(ROOT, max_hops=1, time_budget_s=20)
    assert asyncio.all_tasks() == {asyncio.current_task()}


def test_cli_reads_internal_and_says_when_it_could_not(tmp_path) -> None:
    async def refuse(p: dict[str, str]) -> httpx.Response:
        return httpx.Response(200, json={"status": "0", "message": "NOTOK", "result": "invalid Action name"})

    for name, override in (("ok", None), ("bad", refuse)):
        mock, out = Mock({("txlistinternal", ROOT): [itx(1, ROOT, OUT, ETH)]}, override), io.StringIO()
        assert cli.main(["trace", ROOT, "--hops", "1", "--cache", str(tmp_path / name)], out=out,
                        transport=httpx.MockTransport(mock)) == 0
        assert ("internal transactions failed" in out.getvalue()) is (override is not None)
        assert ("ETH outflow           : 1 ETH" in out.getvalue()) is (override is None)


# ---- Request rate ------------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    (None, 4.0), ("", 4.0), ("3", 3.0), (" 2.5 ", 2.5), ("0.1", 0.5), ("999", 20.0),
    ("0", 4.0), ("-1", 4.0), ("nan", 4.0), ("inf", 4.0), ("abc", 4.0),
])
def test_rate_env(monkeypatch: pytest.MonkeyPatch, raw: str | None, expected: float) -> None:
    if raw is None:
        monkeypatch.delenv("CHAINTRACE_RATE_PER_SEC", raising=False)
    else:
        monkeypatch.setenv("CHAINTRACE_RATE_PER_SEC", raw)
    assert default_rate_per_sec() == expected
    f = EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"))
    assert f.limiter.interval == pytest.approx(1 / expected)
    assert EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"),
                            rate_per_sec=10).limiter.interval == pytest.approx(0.1)  # explicit wins


async def test_two_api_traces_share_one_rate(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAINTRACE_RATE_PER_SEC", "20")
    stamps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        stamps.append(time.monotonic())
        return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})

    app = create_app(cache_path=tmp_path / "c.db", entity_dir=tmp_path, samples_dir=tmp_path, api_key="k",
                     transport=httpx.MockTransport(handler))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        rs = await asyncio.gather(*(c.post("/api/trace", json={"address": a, "hops": 1}) for a in (ROOT, OUT)))
    assert [r.status_code for r in rs] == [200, 200]
    assert [r.json()["case"]["internal_status"] for r in rs] == ["ok", "ok"]
    assert len(stamps) == 6  # txlist, tokentx and txlistinternal for each
    assert stamps[-1] - stamps[0] >= 5 * 0.05 * 0.9  # two separate limiters would take about 0.10 s


def test_limiter_works_across_event_loops() -> None:
    lim = RateLimiter(50)

    async def burst() -> None:
        await asyncio.gather(*(lim.acquire() for _ in range(4)))

    t0 = time.monotonic()
    asyncio.run(burst())
    asyncio.run(burst())  # an asyncio.Lock shared between loops would raise here
    assert time.monotonic() - t0 >= 7 * 0.02


async def test_cancelled_waiters_do_not_use_up_slots() -> None:
    lim = fetcher_mod.RateLimiter(10)
    await lim.acquire()
    waiting = [asyncio.ensure_future(lim.acquire()) for _ in range(20)]
    await asyncio.sleep(0.01)
    for t in waiting:
        t.cancel()
    await asyncio.gather(*waiting, return_exceptions=True)
    t0 = time.monotonic()
    await lim.acquire()
    assert time.monotonic() - t0 < 0.2

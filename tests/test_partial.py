"""Time/page/node budgets: a slow or huge upstream yields a partial trace, never a 504."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
import time
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.cache import ResponseCache
from backend.fetcher import EtherscanFetcher

SEED = "0x" + "1" * 40
SLOW = "0x" + "2" * 40
FAST = "0x" + "3" * 40
HUB = "0x" + "4" * 40
SINK = "0x" + "5" * 40
ETH = 10**18
REPO = Path(__file__).resolve().parent.parent


def tx(h: int, ts: int, frm: str, to: str, wei: int) -> dict[str, Any]:
    return {"hash": f"0x{h:064x}", "timeStamp": str(ts), "blockNumber": str(ts // 10),
            "from": frm, "to": to, "value": str(wei), "isError": "0"}


def make_handler(slow_s: float = 0.0, page_size: int = 1000):
    """Seed pays SLOW, FAST and HUB. SLOW's history hangs; HUB has endless full pages."""
    seed_rows = [tx(1, 1_700_000_000, SEED, SLOW, ETH), tx(2, 1_700_000_010, SEED, FAST, ETH),
                 tx(3, 1_700_000_020, SEED, HUB, ETH)]

    async def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        addr, action, page = p["address"].lower(), p["action"], int(p["page"])
        rows: list[dict[str, Any]] = []
        if action == "txlist":
            if addr == SEED and page == 1:
                rows = seed_rows
            elif addr == SLOW:
                await asyncio.sleep(slow_s)
                rows = [tx(10, 1_700_000_100, SLOW, SINK, ETH)] if page == 1 else []
            elif addr == FAST and page == 1:
                rows = [tx(20, 1_700_000_100, FAST, SINK, ETH)]
            elif addr == HUB:  # every page is full: a high-volume hub
                rows = [tx(100_000 * page + i, 1_700_000_200 + i, HUB, f"0x{i + 1:040x}", 1)
                        for i in range(page_size)]
        if not rows:
            return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": rows})

    return handler


def fetcher(tmp_path, handler, page_size: int = 1000) -> EtherscanFetcher:
    return EtherscanFetcher(api_key="test", cache=ResponseCache(tmp_path / "c.db"),
                            transport=httpx.MockTransport(handler), rate_per_sec=0,
                            backoff_base=0, page_size=page_size)


async def test_slow_address_returns_partial_within_budget(tmp_path) -> None:
    async with fetcher(tmp_path, make_handler(slow_s=30)) as f:
        t0 = time.monotonic()
        res = await f.trace(SEED, max_hops=2, time_budget_s=0.5)
        elapsed = time.monotonic() - t0
    assert elapsed < 2.0  # well inside the budget plus cancellation, not 30 s
    assert res.partial and res.stop_reason == "time_budget"
    assert SLOW in res.unexpanded
    m = res.meta()
    assert m["partial"] is True and m["stop_reason"] == "time_budget"
    assert m["nodes_expanded"] >= 1 and m["unexpanded_by_time"] >= 1
    # what finished is kept: the seed's outflows and FAST's exit are in the graph
    assert res.graph.has_edge(SEED, SLOW) and res.graph.has_edge(FAST, SINK)
    assert not res.graph.has_edge(SLOW, SINK)


async def test_budget_exhausted_on_seed_still_returns(tmp_path) -> None:
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": []})

    async with fetcher(tmp_path, hang) as f:
        res = await f.trace(SEED, max_hops=2, time_budget_s=0.3)
    assert res.stop_reason == "time_budget" and res.unexpanded == [SEED]
    assert list(res.graph.nodes) == [SEED]


async def test_huge_address_is_hub_not_expanded(tmp_path) -> None:
    async with fetcher(tmp_path, make_handler(), page_size=50) as f:
        res = await f.trace(SEED, max_hops=2, time_budget_s=10)
    assert HUB in res.hubs
    assert res.stop_reason == "page_budget" and res.partial
    m = res.meta()
    assert m["hubs_not_expanded"] == 1 and m["hub_addresses"] == [HUB]
    assert m["root_saturated"] is False  # the hub, not the seed, filled its page cap
    # the hub's own counterparties never became hop-2 nodes
    assert all(h <= 1 for a, h in res.hop_of.items() if a.startswith("0x00000"))
    assert not any(res.hop_of.get(f"0x{i + 1:040x}") == 2 for i in range(50))


async def test_complete_trace_is_not_partial(tmp_path) -> None:
    async with fetcher(tmp_path, make_handler()) as f:
        res = await f.trace(FAST, max_hops=2, time_budget_s=10)
    assert res.stop_reason is None and res.partial is False
    assert res.meta()["nodes_not_expanded"] == 0


async def test_time_budget_env(tmp_path, monkeypatch) -> None:
    from backend.fetcher import default_time_budget

    monkeypatch.setenv("CHAINTRACE_TIME_BUDGET_S", "12.5")
    assert default_time_budget() == 12.5
    for bad in ("abc", "-1", "0", "nan", "1e9"):
        monkeypatch.setenv("CHAINTRACE_TIME_BUDGET_S", bad)
        assert default_time_budget() == 35.0


def test_api_returns_200_partial_not_504(tmp_path) -> None:
    app = create_app(cache_path=tmp_path / "c.db", entity_dir=tmp_path, samples_dir=tmp_path,
                     api_key="test", transport=httpx.MockTransport(make_handler(slow_s=30)),
                     rate_per_sec=0, trace_timeout_s=5.0, time_budget_s=0.5)
    client = TestClient(app)
    t0 = time.monotonic()
    r = client.post("/api/trace", content=json.dumps({"address": SEED, "hops": 2}),
                    headers={"Content-Type": "application/json"})
    assert time.monotonic() - t0 < 4.0
    assert r.status_code == 200, r.text
    meta = r.json()["case"]
    assert meta["partial"] is True and meta["stop_reason"] == "time_budget"
    assert meta["unexpanded_by_time"] >= 1 and "nodes_expanded" in meta


NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_frontend_error_and_banner_text() -> None:
    script = """
    import { friendlyError, partialSummary } from "./frontend/src/format.js";
    console.log(JSON.stringify({
      e503: friendlyError(503, "x"), e504: friendlyError(504), e429: friendlyError(429, "rate limit"),
      e422: friendlyError(422, "body.address bad"), e0: friendlyError(0),
      banner: partialSummary({partial: true, stop_reason: "time_budget", elapsed_s: 35.4,
                              nodes_not_expanded: 41, hubs_not_expanded: 2}),
      none: partialSummary({partial: false}),
      root: partialSummary({partial: true, stop_reason: "page_budget", elapsed_s: 24.9, nodes_not_expanded: 0,
                            hubs_not_expanded: 0, root_saturated: true}) }));
    """
    out = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=REPO, capture_output=True,
                         text=True, timeout=60, check=True)
    r = json.loads(out.stdout)
    for k in ("e503", "e504", "e429", "e422", "e0"):
        assert not any(code in r[k] for code in ("503", "504", "422")), r[k]  # never a bare status
    assert "API key" in r["e503"] and "address" in r["e422"] and "Rate limit" in r["e429"]
    assert r["banner"].startswith("Partial trace: stopped after 35s, 41 addresses not expanded")
    assert r["none"] is None
    # a seed whose own history fills the page cap: say so, not "0 addresses not expanded ... hubs"
    assert "most recent" in r["root"] and "hub" not in r["root"] and "0 addresses" not in r["root"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_graph_edges_aggregated_and_laid_out_by_hop() -> None:
    script = """
    import { aggregateEdges, hopLayout } from "./frontend/src/format.js";
    const S = "0xs", D = "0xd", M = "0xm";
    const edges = [
      { source: S, target: D, tx_hash: "0x1", value: "6.4", asset: "ETH", hop: 0 },
      { source: S, target: D, tx_hash: "0x2", value: "12500", asset: "USDT:0xc", hop: 0 },
      { source: D, target: M, tx_hash: "0x3", value: "1", asset: "ETH", hop: 1 },
      { source: D, target: M, tx_hash: "0x4", value: "0.5", asset: "ETH", hop: 1 }];
    const agg = aggregateEdges(edges, (v, a) => `${Number(v)} ${a.split(":")[0]}`);
    const pos = hopLayout([{ id: S, hop: 0, role: "seed" }, { id: D, hop: 1, role: "flagged" },
                           { id: M, hop: 2, role: "mixer" }, { id: "0xz", hop: 1, role: "hop" },
                           { id: "0xf", hop: 0, role: "hop" }],
                          { edges: [...agg, { source: "0xf", target: S }, { source: S, target: "0xz" }] });
    console.log(JSON.stringify({ agg, pos }));
    """
    out = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=REPO, capture_output=True,
                         text=True, timeout=60, check=True)
    r = json.loads(out.stdout)
    assert [a["display"] for a in r["agg"]] == ["1.5 ETH (2 tx)", "6.4 ETH + 12500 USDT (2 tx)"]
    assert sorted(r["agg"][1]["txs"]) == ["0x1", "0x2"]
    pos = r["pos"]
    assert pos["0xs"]["x"] < pos["0xd"]["x"] == pos["0xz"]["x"] < pos["0xm"]["x"]  # left to right by hop
    assert pos["0xd"]["y"] != pos["0xz"]["y"]
    assert pos["0xf"]["x"] < pos["0xs"]["x"]  # the seed's funder sits upstream, not beside the seed


def test_cli_reports_upstream_failure_cleanly(tmp_path, capsys) -> None:
    from backend import cli

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    code = cli.main(["trace", SEED, "--hops", "1", "--cache", str(tmp_path / "c.db")],
                    transport=httpx.MockTransport(down))
    err = capsys.readouterr().err
    assert code == 2 and "Etherscan request failed" in err and "Traceback" not in err

"""COLLECT_SWEEP: the traced wallet gathers ETH from several senders and sends nearly all of it to one ordinary address."""
from __future__ import annotations

import networkx as nx
import pytest

from backend.entities import EntityRegistry
from backend.heuristics import RISK_THRESHOLD, analyze

T0 = 1_700_000_000
SEED, DEST = "0x" + "aa" * 20, "0x" + "bb" * 20


def addr(i: int) -> str:
    return f"0x{i:040x}"


def pay(g: nx.MultiDiGraph, n: int, src: str, dst: str, value: str, asset: str = "ETH", t: int | None = None,
        **attrs: object) -> None:
    h = f"0x{n:064x}"
    g.add_edge(src, dst, key=f"{h}:{asset}", tx_hash=h, timestamp=T0 + n * 5000 if t is None else t, value=value,
               asset=asset, hop=0, is_error=False, **attrs)


def collected(senders: int = 3, out: str | None = None, asset: str = "ETH", **attrs: object) -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    for i in range(senders):
        pay(g, i, addr(100 + i), SEED, "1", asset)
    pay(g, 50, SEED, DEST, out or str(senders - 0.01), asset, **attrs)
    return g


def fired(g: nx.MultiDiGraph, reg: EntityRegistry | None = None) -> list:
    return [f for f in analyze(g, SEED, reg or EntityRegistry()).findings if f.heuristic_id == "COLLECT_SWEEP"]


def test_fires_and_cites_every_transfer() -> None:
    g = collected()
    pay(g, 60, addr(100), SEED, "0")  # zero-value noise is never cited
    (f,) = fired(g)
    assert (f.subject, f.hop_depth) == (SEED, 0)
    assert [e["role"] for e in f.evidence] == ["sweep"] + ["collected"] * 3
    real = {(d["tx_hash"], u, v) for u, v, d in g.edges(data=True)}
    assert all((e["tx_hash"], e["from"], e["to"]) in real for e in f.evidence)
    assert "3 senders" in f.description and DEST in f.description
    assert analyze(g, SEED, EntityRegistry()).risk_score >= RISK_THRESHOLD


def test_small_side_payments_do_not_hide_the_sweep() -> None:
    g = collected(4, out="3.9")
    pay(g, 51, SEED, addr(9), "0.05")
    assert len(fired(g)) == 1


@pytest.mark.parametrize("g", [
    collected(2),                              # two senders: a person's own wallets
    collected(4, out="3"),                     # a quarter of the money stayed
    collected(3, asset="USDT:" + addr(7)),     # tokens leave through ordinary swaps
    collected(3, to_contract=True),            # a deposit into a contract
    collected(3, out="30"),                    # history incomplete: far more went out than came in
], ids=["two senders", "kept a balance", "token", "contract", "incomplete"])
def test_ordinary_patterns_do_not_fire(g: nx.MultiDiGraph) -> None:
    assert fired(g) == []


def test_money_split_between_recipients_does_not_fire() -> None:
    g = collected(4, out="2")
    pay(g, 51, SEED, addr(9), "1.99")
    assert fired(g) == []


@pytest.mark.parametrize("mark", ["hub", "contract"])
def test_exchange_style_destination_does_not_fire(mark: str) -> None:
    """A deposit address forwards to its exchange's busy wallet: normal, not a sweep."""
    g = collected()
    g.add_node(DEST, hop=1, **{mark: True})
    assert fired(g) == []


@pytest.mark.parametrize("category", ["cex", "dex", "mixer", "bridge"])
def test_known_destination_is_left_to_entity_match(category: str) -> None:
    reg = EntityRegistry()
    reg.add(DEST, "known", category, "test")
    assert fired(collected(), reg) == []


def test_only_money_that_came_before_the_sweep_counts() -> None:
    g = nx.MultiDiGraph()
    pay(g, 1, addr(100), SEED, "1")
    pay(g, 2, SEED, DEST, "3")
    for i in (3, 4):
        pay(g, i, addr(100 + i), SEED, "1")
    assert fired(g) == []


def test_only_the_traced_wallet_is_judged() -> None:
    g = collected()
    g.add_edge(addr(5), SEED, key="x", tx_hash="0x" + "9" * 64, timestamp=T0, value="0", asset="ETH", hop=0, is_error=False)
    other = analyze(g, DEST, EntityRegistry())
    assert not [f for f in other.findings if f.heuristic_id == "COLLECT_SWEEP"]


def test_repeated_leads_of_one_rule_count_once() -> None:
    """Paying ten exchange deposit addresses gives ten rapid exits; that is one habit, not ten pieces of evidence."""
    from backend.heuristics import Finding, compute_risk_score

    rapid = Finding("RAPID_EXIT", "medium", 0.9, "", 1, [], addr(1))
    weaker = Finding("RAPID_EXIT", "medium", 0.75, "", 1, [], addr(2))
    peel = Finding("PEELING_CHAIN", "medium", 0.8, "", 1, [], addr(3))
    mixer = Finding("ENTITY_MATCH", "critical", 0.99, "", 1, [], addr(4))
    assert compute_risk_score([weaker, rapid] + [weaker] * 8) == compute_risk_score([rapid]) == 11
    assert compute_risk_score([rapid, peel]) > compute_risk_score([rapid])  # different rules still add up
    assert compute_risk_score([mixer, mixer]) == 64  # separate exits to known entities still add up


def test_many_rapid_exits_alone_do_not_flag() -> None:
    g = nx.MultiDiGraph()
    for i in range(10):
        t = T0 + i * 86_400
        pay(g, i, SEED, addr(200 + i), "1", t=t)
        pay(g, 100 + i, addr(200 + i), addr(900), "0.99", t=t + 60)
    rep = analyze(g, SEED, EntityRegistry())
    assert len([f for f in rep.findings if f.heuristic_id == "RAPID_EXIT"]) == 10
    assert rep.risk_score == 11


def test_rapid_exits_of_one_coordinated_split_each_count() -> None:
    g = nx.MultiDiGraph()
    for i in range(6):
        pay(g, i, SEED, addr(200 + i), "1", t=T0 + i * 30)
        pay(g, 100 + i, addr(200 + i), addr(300 + i), "0.99", t=T0 + i * 30 + 60)
    assert analyze(g, SEED, EntityRegistry()).risk_score >= RISK_THRESHOLD


@pytest.mark.parametrize("change", ["unchecked", "incomplete"])
def test_nothing_is_assumed_about_what_was_not_read(change: str) -> None:
    g = collected()
    g.add_node(DEST, hop=1, checked=change != "unchecked")
    g.graph["root_incomplete"] = change == "incomplete"
    assert fired(g) == []


def test_destination_is_not_one_of_the_senders() -> None:
    g = collected(2, out="2.9")
    pay(g, 10, DEST, SEED, "1")
    assert fired(g) == []


def test_95_percent_means_of_everything_collected() -> None:
    g = collected(4, out="3.7")  # 92.5% to one address, 5% elsewhere
    pay(g, 49, SEED, addr(9), "0.2")
    assert fired(g) == []


def test_rapid_exits_only_count_apart_within_the_same_split() -> None:
    """A stranger's fan-out to the same people says nothing about the traced wallet's scattered payments."""
    g = nx.MultiDiGraph()
    pay(g, 1, addr(7), SEED, "5", t=T0)
    for i in range(4):
        pay(g, 10 + i, addr(7), addr(200 + i), "1", t=T0 + i)
        t = T0 + (i + 1) * 86_400
        pay(g, 20 + i, SEED, addr(200 + i), "1", t=t)
        pay(g, 30 + i, addr(200 + i), addr(900 + i), "0.99", t=t + 60)
    rep = analyze(g, SEED, EntityRegistry())
    assert {f.heuristic_id for f in rep.findings} >= {"FANOUT", "RAPID_EXIT"} and rep.risk_score < 20


# ---- the same rule on graphs that the fetcher builds ----

def row(n: int, src: str, dst: str, eth: float) -> dict[str, str]:
    return {"hash": f"0x{n:064x}", "timeStamp": str(T0 + n), "blockNumber": str(1000 + n), "from": src, "to": dst,
            "value": str(int(eth * 10**18)), "isError": "0", "input": "0x"}


def trace_report(internal: str = "ok", hops: int = 2, junk: int = 0, code: str = "0x", dest_out: int = 1):
    """Trace a wallet that collected 3 ETH and sent 2.99 on, against a mocked Etherscan."""
    import asyncio

    import httpx

    from backend.cache import ResponseCache
    from backend.fetcher import EtherscanFetcher

    def reply(request: httpx.Request) -> httpx.Response:
        q = request.url.params
        who, action = q["address"], q["action"]
        rows: list[dict[str, str]] = []
        if action == "eth_getCode":
            return httpx.Response(200, json={"result": code if who == DEST else "0x"})
        if action == "txlistinternal" and internal == "failed":
            return httpx.Response(200, json={"status": "0", "message": "NOTOK", "result": "broken"})
        if action == "txlist" and who == SEED:
            rows = [row(i, addr(100 + i), SEED, 1) for i in range(3)] + [row(9, SEED, DEST, 2.99)]
        elif action == "txlist" and who == DEST:
            rows = [row(1000 + i, DEST, addr(5000 + i), 0.001) for i in range(dest_out)]
        elif action == "tokentx" and who == SEED:
            rows = [{**row(100 + i, SEED, addr(1 + i), 0), "value": "1", "tokenDecimal": "0", "tokenSymbol": "J",
                     "contractAddress": addr(8000 + i)} for i in range(junk)]
        return httpx.Response(200, json={"status": "1" if rows else "0", "message": "OK" if rows else
                                         "No transactions found", "result": rows})

    async def go() -> object:
        async with EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"), rate_per_sec=1e6, backoff_base=0,
                                    transport=httpx.MockTransport(reply), read_internal=True) as f:
            return (await f.trace(SEED, max_hops=hops)).graph
    return analyze(asyncio.run(go()), SEED, EntityRegistry())


def sweep_count(**kw: object) -> int:
    return len([f for f in trace_report(**kw).findings if f.heuristic_id == "COLLECT_SWEEP"])  # type: ignore[arg-type]


def test_live_trace_fires_even_among_junk_tokens() -> None:
    assert sweep_count() == 1
    assert sweep_count(junk=40) == 1  # the real recipient is still looked at


def test_live_trace_does_not_fire_without_the_facts() -> None:
    assert sweep_count(junk=40, dest_out=400) == 0  # a busy destination, also when junk tokens crowd it
    assert sweep_count(code="0x6001") == 0
    assert sweep_count(code="broken") == 0  # contract check failed
    assert sweep_count(internal="failed") == 0
    assert sweep_count(hops=1) == 0  # the destination is never looked at

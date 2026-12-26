"""The indexed detectors must give exactly what the plain rescanning versions gave, only faster.

``ref_*`` below are compact copies of the original detectors, kept as the reference.
"""

from __future__ import annotations

import random
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import httpx
import networkx as nx
import pytest
from fastapi.testclient import TestClient

from backend import heuristics as H
from backend.api import create_app
from backend.entities import EntityRegistry
from backend.heuristics import Edge, analyze, edges_of
from backend.report import build_case

REPO = Path(__file__).resolve().parent.parent
T0 = 1_700_000_000
ZERO = Decimal(0)


def addr(n: int) -> str:
    return "0x" + f"{n:040x}"


ROOT = addr(1)
ENTITIES = {addr(900): "darklist", addr(901): "mixer", addr(902): "bridge", addr(903): "cex", addr(904): "dex"}
UNISWAP_V2_ROUTER = "0x7a250d5630b4cf539739df2c5dacb4c659f2488d"


@pytest.fixture(scope="module")
def registry() -> EntityRegistry:
    reg = EntityRegistry()
    for a, category in ENTITIES.items():
        reg.add(a, f"test {category}", category, "test")
    return reg


def category_of(reg: EntityRegistry, a: str) -> str | None:
    ent = reg.lookup(a)
    return ent.category if ent else None


# ---- Reference: the original, rescanning detectors -------------------------------------------

def ref_median(xs: list[int]) -> float:
    ys, n = sorted(xs), len(xs)
    return float(ys[n // 2]) if n % 2 else (ys[n // 2 - 1] + ys[n // 2]) / 2.0


def ref_fan_out(graph: nx.MultiDiGraph, edges: list[Edge], reg: EntityRegistry) -> list[H.Finding]:
    contracts = {e.to_addr for e in edges if e.to_contract}

    def ignored(a: str) -> bool:
        node = graph.nodes[a]
        return bool(a in contracts or node.get("hub") or node.get("contract")
                    or category_of(reg, a) in H.FANOUT_IGNORED_CATEGORIES)

    by_sender: dict[str, list[Edge]] = defaultdict(list)
    for e in edges:
        if e.value > 0 and not ignored(e.to_addr):
            by_sender[e.from_addr].append(e)
    W, found = H.FANOUT_WINDOW_S, []
    for sender, outs in sorted(by_sender.items()):
        buckets: dict[int, set[str]] = defaultdict(set)
        for e in outs:
            buckets[e.timestamp // W].add(e.to_addr)
        bursts, i = [], 0
        while i < len(outs):
            window = [e for e in outs[i:] if e.timestamp - outs[i].timestamp <= W]
            n = len({e.to_addr for e in window})
            if n < H.FANOUT_MIN_COUNTERPARTIES:
                i += 1
                continue
            lo, hi = window[0].timestamp // W, window[-1].timestamp // W
            other = [len(r) for b, r in buckets.items() if not lo <= b <= hi]
            baseline = ref_median(other) if len(other) >= H.FANOUT_MIN_HISTORY else 1.0
            if n >= H.FANOUT_BASELINE_RATIO * baseline:
                bursts.append((window, baseline))
            i += len(window)
        if not bursts or len(bursts) > H.FANOUT_MAX_BURSTS:
            continue
        top, baseline = max(bursts, key=lambda b: len({e.to_addr for e in b[0]}))
        n = len({e.to_addr for e in top})
        amounts = ", ".join(f"{v} {a}" for a, v in sorted(H._totals(top).items()))
        span = top[-1].timestamp - top[0].timestamp
        base = f" (sender's usual: {baseline:g} recipient(s) per 15 min)"
        desc = f"{sender} split {amounts} to {n} distinct addresses within {span}s{base}"
        if len(bursts) > 1:
            everyone = len({e.to_addr for w, _ in bursts for e in w})
            desc = (f"{sender} fanned out in {len(bursts)} bursts to {everyone} distinct addresses "
                    f"in total; largest burst: {amounts} to {n} addresses within {span}s{base}")
        found.append(H.Finding(
            "FANOUT", "high" if n >= 8 else "medium",
            round(min(0.95, 0.55 + 0.08 * (n - H.FANOUT_MIN_COUNTERPARTIES)), 2), desc,
            H._node_hop(graph, sender, bursts[0][0][0].hop),
            [e.evidence("split_out") for w, _ in bursts for e in w], sender))
    return found


def ref_peel_step(node: str, _edges: list[Edge], inbound: dict[str, list[Edge]],
                  outbound: dict[str, list[Edge]], first_seen: dict[str, int]):
    outs = outbound.get(node, [])
    for fwd in sorted(outs, key=lambda e: (-e.value, e.timestamp, e.tx_hash)):
        inflows = [e for e in inbound.get(node, []) if e.asset == fwd.asset and e.timestamp <= fwd.timestamp]
        total_in = sum((e.value for e in inflows), ZERO)
        if total_in <= 0 or first_seen.get(fwd.to_addr, fwd.timestamp) < fwd.timestamp:
            continue
        if not H.PEEL_MIN_RATIO <= fwd.value / total_in <= H.PEEL_MAX_RATIO:
            continue
        peels = [e for e in outs if e is not fwd and e.asset == fwd.asset
                 and e.to_addr != fwd.to_addr and e.timestamp >= inflows[0].timestamp]
        if peels:
            return fwd, peels, inflows
    return None


def ref_rapid_exit(graph: nx.MultiDiGraph, edges: list[Edge], root: str, reg: EntityRegistry) -> list[H.Finding]:
    W, live = H.RAPID_EXIT_WINDOW_S, [e for e in edges if e.value > 0]
    groups: dict = {}
    for inflow in [e for e in live if e.from_addr == root and e.to_addr != root]:
        x, t, asset = inflow.to_addr, inflow.timestamp, inflow.asset
        ins = [e for e in live if e.to_addr == x and e.asset == asset and t - W <= e.timestamp <= t + W]
        total_in = sum((e.value for e in ins), ZERO)
        tainted_in = sum((e.value for e in ins if e.from_addr == root
                          or category_of(reg, e.from_addr) == "darklist"), ZERO)
        quick = [e for e in live if e.from_addr == x and e.asset == asset and t <= e.timestamp <= t + W
                 and e.tx_hash != inflow.tx_hash and e.to_addr != root]
        out_v = sum((e.value for e in quick), ZERO)
        if (not quick or tainted_in < H.RAPID_EXIT_MIN_SHARE * total_in
                or out_v < H.RAPID_EXIT_MIN_SHARE * inflow.value or out_v > H.RAPID_EXIT_MAX_RATIO * total_in):
            continue
        inflows, exits, delays = groups.setdefault((x, H._node_hop(graph, x, inflow.hop + 1)), ([], {}, []))
        inflows.append(inflow)
        for e in quick:
            exits[(e.tx_hash, e.to_addr, e.asset)] = e
        delays.append(quick[0].timestamp - t)
    found = []
    for (x, hop), (inflows, exits, delays) in sorted(groups.items()):
        out = sorted(exits.values(), key=lambda e: (e.timestamp, e.tx_hash, e.to_addr, e.asset))
        received = ", ".join(f"{v} {a}" for a, v in sorted(H._totals(inflows).items()))
        found.append(H.Finding(
            "RAPID_EXIT", H.RAPID_EXIT_MAX_SEVERITY, 0.9 if min(delays) <= 120 else 0.75,
            f"{x} received {received} from seed and moved funds out {min(delays)}s later "
            f"({len(out)} transfer(s) within {W}s)", hop,
            [e.evidence("seed_inflow") for e in inflows] + [e.evidence("exit") for e in out], x))
    return found


def ref_entity_matches(graph: nx.MultiDiGraph, edges: list[Edge], root: str, reg: EntityRegistry):
    seed_time = min((e.timestamp for e in edges if e.from_addr == root and e.value > 0), default=None)
    found, hits = [], []
    for node in sorted(graph.nodes):
        ent = reg.lookup(node)
        if node == root or ent is None:
            continue
        if ent.category not in H.ENTITY_SEVERITY:
            hits.append({**ent.to_dict(), "hop_depth": H._node_hop(graph, node, 0), "first_exit_tx": None,
                         "first_exit_timestamp": None, "time_from_seed_s": None, "total_in": {}})
            continue
        into = [e for e in edges if e.to_addr == node and e.value > 0
                and (seed_time is None or e.timestamp >= seed_time)]
        first = into[0] if into else None
        hop = H._node_hop(graph, node, first.hop + 1 if first else 0)
        delta = first.timestamp - seed_time if first and seed_time is not None else None
        hits.append({**ent.to_dict(), "hop_depth": hop, "first_exit_tx": first.tx_hash if first else None,
                     "first_exit_timestamp": first.timestamp if first else None, "time_from_seed_s": delta,
                     "total_in": {a: str(sum((e.value for e in into if e.asset == a), ZERO))
                                  for a in sorted({e.asset for e in into})}})
        if into:
            timing = f", {delta}s after first seed outflow" if delta is not None else ""
            found.append(H.Finding(
                "ENTITY_MATCH", H.ENTITY_SEVERITY[ent.category], 0.99,
                f"Funds reached {ent.category} '{ent.label}' ({node}) at hop {hop}{timing}", hop,
                [e.evidence("entity_inflow") for e in into], node))
    return found, hits


# ---- Same output on random graphs ------------------------------------------------------------

def add(g: nx.MultiDiGraph, h: str, ts: int, frm: str, to: str, value: str, asset: str = "ETH",
        hop: int = 0, to_contract: bool = False) -> None:
    g.add_edge(frm, to, tx_hash=h, timestamp=ts, value=value, asset=asset, hop=hop, to_contract=to_contract)


def random_graph(seed: int) -> nx.MultiDiGraph:
    """A small, dense graph: few addresses, clashing times, shared hashes, peels, pass-throughs."""
    r = random.Random(seed)
    wallets = [ROOT] + [addr(10 + i) for i in range(r.randint(2, 9))]
    everyone = wallets + r.sample(sorted(ENTITIES), 3)
    span, step = r.choice([600, 2_000, 20_000, 400_000]), r.choice([1, 1, 60, 300])
    g = nx.MultiDiGraph()
    g.add_node(ROOT)

    def when() -> int:
        return T0 + r.randrange(0, span, step)

    def amount() -> str:
        return str(r.choice([ZERO, Decimal(1), Decimal(r.randint(1, 20)), Decimal(r.randint(80, 99)) / 100,
                             Decimal(r.randint(1, 10**24)).scaleb(-18),
                             Decimal(f"{r.randint(1, 10**34)}e-18")]))  # beyond 28 digits: sums round

    for i in range(r.randint(3, 80)):
        # hashes repeat, on purpose also with different timestamps
        h = f"0x{r.randint(0, 25):064x}" if r.random() < 0.3 else f"0x{1000 + i:064x}"
        sender = ROOT if r.random() < 0.4 else r.choice(everyone)
        add(g, h, when(), sender, r.choice(everyone), amount(), r.choice(["ETH", "ETH", "T:0x1"]),
            0 if sender == ROOT else 1, r.random() < 0.02)
    if seed % 3 == 0:  # a peeling chain, sometimes with a repeated forward
        t, value = T0 + r.randrange(span), Decimal(100)
        for k in range(min(r.randint(1, 4), len(wallets) - 1)):
            for _ in range(r.choice([1, 1, 2])):
                add(g, f"0xf{k}", t, wallets[k], wallets[k + 1], str(value), "P:0x2", k)
            add(g, f"0xe{k}", t + 20, wallets[k], addr(500 + k), str(value / 20), "P:0x2", k)
            value *= Decimal("0.9")
            t += r.randint(30, 900)
    if seed % 4 == 0:  # the seed pays one wallet repeatedly, which passes most of it on
        for k in range(r.randint(1, 8)):
            t, shared = when(), f"0xd{r.randint(0, 3)}"
            add(g, shared, t, ROOT, wallets[1], "2", "R:0x3")
            for _ in range(r.randint(1, 3)):
                add(g, r.choice([shared, f"0xc{k}"]), t + r.randint(0, 300), wallets[1], r.choice(wallets[1:]),
                    "0.9", "R:0x3", 1)
    if seed % 11 == 0:  # a busy sender, around the hub limit
        for k in range(r.choice([H.HUB_MIN_OUT_TRANSFERS - 1, H.HUB_MIN_OUT_TRANSFERS + 5])):
            add(g, f"0xb{k}", T0 + k // 40, wallets[-1], addr(600 + k % 12), "0.01", "ETH", 1)
    for i, n in enumerate(list(g)):
        if r.random() < 0.7:
            g.nodes[n]["hop"] = 0 if n == ROOT else 1 + i % 2
        if n != ROOT and r.random() < 0.05:
            g.nodes[n][r.choice(["hub", "contract"])] = True
    return g


def test_detectors_equal_the_rescanning_reference(registry: EntityRegistry,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    fired: Counter[str] = Counter()
    new_peel_step = H._peel_step
    for seed in range(400):
        g = random_graph(seed)
        edges = edges_of(g)
        fan_out, rapid = H.detect_fan_out(g, edges, registry), H.detect_rapid_exit(g, edges, ROOT, registry)
        entities = H.detect_entity_matches(g, edges, ROOT, registry)
        peeling = H.detect_peeling_chain(g, edges, 2, registry)
        monkeypatch.setattr(H, "_peel_step", ref_peel_step)
        assert peeling == H.detect_peeling_chain(g, edges, 2, registry), seed
        monkeypatch.setattr(H, "_peel_step", new_peel_step)
        assert fan_out == ref_fan_out(g, edges, registry), seed
        assert rapid == ref_rapid_exit(g, edges, ROOT, registry), seed
        assert entities == ref_entity_matches(g, edges, ROOT, registry), seed
        fired.update(f.heuristic_id for f in fan_out + rapid + peeling + entities[0])

        report = analyze(g, ROOT, registry, 2)
        assert report == analyze(g, ROOT, registry, 2, edges)
        for f in report.findings:
            busy = sum(1 for e in edges if e.from_addr == f.subject and e.value > 0) >= H.HUB_MIN_OUT_TRANSFERS
            is_hub = f.heuristic_id != "ENTITY_MATCH" and f.subject != ROOT and (
                busy or bool(g.nodes[f.subject].get("hub")))
            assert ("treated as a hub" in f.description) == is_hub, seed
            fired["hub"] += is_hub
    # the comparison means something only if every rule fires often
    assert all(fired[k] >= 20 for k in ("FANOUT", "RAPID_EXIT", "PEELING_CHAIN", "ENTITY_MATCH", "hub")), fired


def test_rapid_exit_one_hash_with_two_timestamps() -> None:
    """Exits are de-duplicated by hash; the transfer seen last in time is the one cited."""
    x, y = addr(10), addr(11)
    g = nx.MultiDiGraph()
    add(g, "0xin1", T0, ROOT, x, "1")
    add(g, "0xin2", T0 + 100, ROOT, x, "1")
    add(g, "0xout", T0 + 50, x, y, "0.9", hop=1)
    add(g, "0xout", T0 + 150, x, y, "0.8", hop=1)
    (f,) = H.detect_rapid_exit(g, edges_of(g), ROOT)
    assert [(e["timestamp"], e["value"]) for e in f.evidence if e["role"] == "exit"] == [(T0 + 150, "0.8")]


@pytest.mark.parametrize("digits,exact", [(20, True), (34, False)])
def test_window_totals_equal_plain_sums_even_when_they_round(digits: int, exact: bool) -> None:
    """Past 28 digits Decimal sums round, so subtracting running totals would drift."""
    r = random.Random(7)
    edges = [Edge(f"0x{i % 5}", T0 + i, ROOT, addr(10), Decimal(f"{r.randint(1, 10**digits)}e-18"), "T:0x1", 0)
             for i in range(40)]
    flow = H._Flow(edges)
    assert flow.exact is exact
    for lo in range(0, 40, 3):
        for hi in range(lo, 41, 4):
            assert flow.total(lo, hi) == sum((e.value for e in edges[lo:hi]), ZERO)
            assert flow.total_except_tx("0x2", lo, hi) == sum(
                (e.value for e in edges[lo:hi] if e.tx_hash != "0x2"), ZERO)


# ---- Scaling ---------------------------------------------------------------------------------

def bursty_wallet(n: int) -> nx.MultiDiGraph:
    """The seed sends n transfers to 3 recipients at 200 per minute (old cost: n x window)."""
    g = nx.MultiDiGraph()
    for i in range(n):
        add(g, f"0x{i:064x}", T0 + i * 3 // 10, ROOT, addr(10 + i % 3), "0.5")
    return g


def pass_through(n: int) -> nx.MultiDiGraph:
    """The seed pays one wallet n/2 times in quick succession and the wallet forwards each payment."""
    g = nx.MultiDiGraph()
    for i in range(n // 2):
        add(g, f"0xa{i:063x}", T0 + i // 4, ROOT, addr(10), "1")
        add(g, f"0xb{i:063x}", T0 + i // 4 + 30, addr(10), addr(100 + i), "0.9", hop=1)
    return g


@pytest.mark.parametrize("make", [bursty_wallet, pass_through])
def test_large_bursty_wallet_is_fast(make) -> None:
    """10,000 transfers took about 10 s of CPU before and take about 0.1 s now; the bound is generous."""
    g = make(10_000)
    start = time.process_time()
    case = build_case(g, ROOT, 2, None)
    assert time.process_time() - start < 3.0
    assert len(case["graph"]["edges"]) == 10_000


# ---- A labelled DEX router as the seed -------------------------------------------------------

def test_dex_seed_is_attributed_but_unscored(registry: EntityRegistry) -> None:
    dex = addr(904)
    g = nx.MultiDiGraph()
    add(g, "0x1", T0, dex, addr(10), "1")
    report = analyze(g, dex, registry)
    (ind,) = report.seed_profile["indicators"]
    assert ind["id"] == "SEED_ENTITY_MATCH" and ind["severity"] == "low"
    assert "known dex address: 'test dex'" in ind["description"] and "attribution only" in ind["description"]
    assert report.seed_profile["entity"]["category"] == "dex"
    assert report.risk_score == 0 and report.findings == []


@pytest.mark.parametrize("entity,severity", [(900, "critical"), (901, "critical"), (902, "high"), (903, "medium")])
def test_scored_seed_categories_keep_their_wording(registry: EntityRegistry, entity: int, severity: str) -> None:
    category = ENTITIES[addr(entity)]
    (ind,) = H.profile_seed([], addr(entity), registry)["indicators"]
    assert ind == {"id": "SEED_ENTITY_MATCH", "severity": severity,
                   "description": f"The seed address itself is a known {category}: 'test {category}'. "
                                  "Treat it as attributed regardless of the exit-risk score."}


def test_api_traces_a_dex_router_seed(tmp_path: Path) -> None:
    row = {"hash": "0x" + "1" * 64, "timeStamp": str(T0), "blockNumber": "1", "from": UNISWAP_V2_ROUTER,
           "to": addr(10), "value": str(10**18), "isError": "0"}

    def etherscan(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        if p["action"] == "txlist" and p["address"] == UNISWAP_V2_ROUTER and p.get("page", "1") == "1":
            return httpx.Response(200, json={"status": "1", "message": "OK", "result": [row]})
        return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})

    app = create_app(cache_path=tmp_path / "c.db", entity_dir=REPO / "data" / "entities", api_key="k",
                     transport=httpx.MockTransport(etherscan), rate_per_sec=0)
    r = TestClient(app).post("/api/trace", json={"address": UNISWAP_V2_ROUTER, "hops": 1})
    assert r.status_code == 200
    profile = r.json()["seed_profile"]
    assert profile["entity"]["category"] == "dex" and profile["outbound_transfers"] == 1
    assert [i["severity"] for i in profile["indicators"]] == ["low"]
    assert r.json()["risk_score"] == 0

"""Unit tests for the Phase 2 laundering detectors on synthetic trace graphs."""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal
from pathlib import Path

import httpx
import networkx as nx
import pytest

from backend import cli
from backend.entities import EntityRegistry, load_default_registry
from backend.heuristics import analyze

SEED = "0x" + "a" * 40
T0 = 1_700_000_000
TORNADO_10 = "0x910cbd523d972eb0a6f4cae4618ad62622b39dbf"


def addr(n: int) -> str:
    return "0x" + f"{n:040x}"


def g_add(g: nx.MultiDiGraph, h: str, ts: int, frm: str, to: str, value: str, hop: int = 0,
          asset: str = "ETH") -> None:
    g.add_edge(frm, to, key=f"{h}:{asset}", tx_hash=h, timestamp=ts, value=value, asset=asset, hop=hop)


def only(report, hid: str):
    return [f for f in report.findings if f.heuristic_id == hid]


def test_fan_out_detected_within_window() -> None:
    g = nx.MultiDiGraph()
    for i in range(5):
        g_add(g, f"0xf{i}", T0 + i * 120, SEED, addr(100 + i), "1")
    g_add(g, "0xlate", T0 + 3600, SEED, addr(200), "1")
    f = only(analyze(g, SEED), "FANOUT")
    assert len(f) == 1
    assert [e["tx_hash"] for e in f[0].evidence] == [f"0xf{i}" for i in range(5)]
    assert f[0].hop_depth == 0 and "5 distinct" in f[0].description


def test_fan_out_not_triggered_when_spread_out() -> None:
    g = nx.MultiDiGraph()
    for i in range(4):
        g_add(g, f"0xf{i}", T0 + i * 600, SEED, addr(100 + i), "1")  # spans 30 min
    assert only(analyze(g, SEED), "FANOUT") == []


def test_fan_out_routine_bursts_are_not_unusual() -> None:
    """45 identical bursts of 8 are this sender's normal behaviour, not an unusual split."""
    g = nx.MultiDiGraph()
    for b in range(45):
        for i in range(8):
            g_add(g, f"0xb{b}_{i}", T0 + b * 7200 + i * 10, SEED, addr(1000 + b * 8 + i), "1")
    assert only(analyze(g, SEED), "FANOUT") == []


def test_fan_out_unusual_bursts_grouped_per_sender() -> None:
    """Bursts far above the sender's usual 1 recipient per 15 min: one finding, all evidence."""
    g = nx.MultiDiGraph()
    for k in range(20):  # routine: one payment every 2 hours
        g_add(g, f"0xr{k}", T0 + k * 7200, SEED, addr(50 + k % 3), "1")
    for b in range(2):
        for i in range(10):
            g_add(g, f"0xb{b}_{i}", T0 + 200_000 + b * 7200 + i * 10, SEED, addr(1000 + b * 10 + i), "1")
    report = analyze(g, SEED)
    f = only(report, "FANOUT")
    assert len(f) == 1 and f[0].severity == "high"
    assert len(f[0].evidence) == 20 and "2 bursts" in f[0].description and "usual: 1" in f[0].description
    assert report.risk_score == round(100 * 0.25 * f[0].confidence)
    # a third unusual burst makes it a habit of this sender (FANOUT_MAX_BURSTS = 2): no finding
    for i in range(10):
        g_add(g, f"0xb2_{i}", T0 + 300_000 + i * 10, SEED, addr(2000 + i), "1")
    assert only(analyze(g, SEED), "FANOUT") == []


def test_fan_out_ignores_dex_routers_and_contracts() -> None:
    g = nx.MultiDiGraph()
    reg = EntityRegistry()
    routers = [addr(900 + i) for i in range(3)]
    for r in routers:
        reg.add(r, "router", "dex", "test")
    for i, r in enumerate(routers):
        g_add(g, f"0xd{i}", T0 + i * 30, SEED, r, "1")
    g.add_edge(SEED, addr(950), key="0xc:ETH", tx_hash="0xc", timestamp=T0 + 100, value="1", asset="ETH",
               hop=0, to_contract=True)
    g_add(g, "0xe", T0 + 130, SEED, addr(951), "1")
    assert only(analyze(g, SEED, reg), "FANOUT") == []  # only 1 counted recipient left


def test_busy_normal_wallet_scores_low() -> None:
    """An active trader: routine swaps through a router, payments to a few friends who later
    spend their own (larger) balances, a deposit to an exchange: it must score below 25."""
    g = nx.MultiDiGraph()
    reg = EntityRegistry()
    router, cex = addr(900), addr(901)
    reg.add(router, "router", "dex", "test")
    reg.add(cex, "exchange", "cex", "test")
    friends = [addr(10 + i) for i in range(6)]
    t = T0
    for day in range(30):
        for k in range(4):  # 4 router swaps a day
            g_add(g, f"0xs{day}_{k}", t + k * 60, SEED, router, "0.5")
            g_add(g, f"0xu{day}_{k}", t + k * 60 + 1, router, SEED, "1500", asset="USDC", hop=1)
        f = friends[day % 6]
        g_add(g, f"0xp{day}", t + 3000, SEED, f, "0.05")
        # the friend spends 3 ETH of its own money right after: not a pass-through of seed funds
        g_add(g, f"0xq{day}", t + 3100, addr(500 + day), f, "4", hop=1)
        g_add(g, f"0xx{day}", t + 3200, f, addr(700 + day), "3", hop=1)
        t += 86_400
    g_add(g, "0xcex", t, SEED, cex, "2")
    rep = analyze(g, SEED, reg)
    assert only(rep, "FANOUT") == [] and only(rep, "RAPID_EXIT") == []
    assert rep.risk_score < 25


def test_rapid_exit_needs_most_of_the_seed_value_to_leave() -> None:
    g = nx.MultiDiGraph()
    mule = addr(1)
    g_add(g, "0x01", T0, SEED, mule, "10")
    g_add(g, "0x02", T0 + 60, mule, addr(2), "1", hop=1)  # 10% leaves quickly, the rest stays
    assert only(analyze(g, SEED), "RAPID_EXIT") == []
    g_add(g, "0x03", T0 + 90, mule, addr(3), "8.5", hop=1)  # now 95% passes through
    f = only(analyze(g, SEED), "RAPID_EXIT")
    assert len(f) == 1 and f[0].severity == "medium" and f[0].confidence == 0.9  # a lead, at most medium


def test_rapid_exit_counts_darklisted_inflow_as_tainted() -> None:
    """A mule fed by the seed (1) and a darklisted wallet (9) that forwards 10 is a pass-through."""
    g = nx.MultiDiGraph()
    reg = EntityRegistry()
    bad, mule = addr(77), addr(1)
    reg.add(bad, "phish", "darklist", "test")
    g_add(g, "0x01", T0, SEED, mule, "1")
    g_add(g, "0x02", T0 + 20, bad, mule, "9", hop=1)
    g_add(g, "0x03", T0 + 60, mule, addr(2), "10", hop=1)
    assert len(only(analyze(g, SEED, reg), "RAPID_EXIT")) == 1
    assert only(analyze(g, SEED, EntityRegistry()), "RAPID_EXIT") == []  # 1 of 10 tainted


def test_hub_findings_are_low_weight() -> None:
    g = nx.MultiDiGraph()
    hub = addr(1)
    g_add(g, "0x01", T0, SEED, hub, "5")
    for i in range(12):
        g_add(g, f"0xh{i}", T0 + 30 + i, hub, addr(100 + i), "0.4", hop=1)
    g.add_node(hub, hop=1, hub=True)
    rep = analyze(g, SEED)
    fs = [f for f in rep.findings if f.subject == hub]
    assert fs and all(f.severity == "low" and f.confidence <= 0.3 and "hub" in f.description for f in fs)
    assert rep.risk_score < 25
    assert all(f.evidence and all(e["tx_hash"] for e in f.evidence) for f in rep.findings)


def test_dex_entity_is_attribution_only() -> None:
    g = nx.MultiDiGraph()
    reg = EntityRegistry()
    router = addr(900)
    reg.add(router, "router", "dex", "test")
    g_add(g, "0x01", T0, SEED, router, "1")
    rep = analyze(g, SEED, reg)
    assert only(rep, "ENTITY_MATCH") == [] and rep.risk_score == 0
    assert rep.entity_hits[0]["category"] == "dex"


def test_peeling_chain() -> None:
    g = nx.MultiDiGraph()
    a, b, c, d = addr(1), addr(2), addr(3), addr(4)
    g_add(g, "0x01", T0, SEED, a, "10")
    g_add(g, "0x02", T0 + 3600, a, b, "9")          # 90% forwarded
    g_add(g, "0x03", T0 + 3601, a, addr(50), "1")    # peel
    g_add(g, "0x04", T0 + 7200, b, c, "8.5", hop=1)  # 94.4%
    g_add(g, "0x05", T0 + 7201, b, addr(51), "0.5", hop=1)
    g_add(g, "0x06", T0 + 9000, c, d, "8.5", hop=2)  # 100% -> stops chain
    f = only(analyze(g, SEED), "PEELING_CHAIN")
    assert len(f) == 1
    roles = [(e["tx_hash"], e["role"]) for e in f[0].evidence]
    assert ("0x02", "forward") in roles and ("0x03", "peel") in roles
    assert ("0x04", "forward") in roles and ("0x05", "peel") in roles
    assert "2-step" in f[0].description and "1.5 ETH peeled" in f[0].description


def test_no_peel_when_forward_ratio_out_of_band() -> None:
    g = nx.MultiDiGraph()
    a, b = addr(1), addr(2)
    g_add(g, "0x01", T0, SEED, a, "10")
    g_add(g, "0x02", T0 + 10, a, b, "5")
    g_add(g, "0x03", T0 + 20, a, addr(9), "5")
    g_add(g, "0x04", T0 + 30, b, addr(3), "4.5")
    g_add(g, "0x05", T0 + 40, b, addr(4), "0.5")
    assert only(analyze(g, SEED), "PEELING_CHAIN") == []


def test_rapid_exit() -> None:
    g = nx.MultiDiGraph()
    fast, slow = addr(1), addr(2)
    g_add(g, "0x01", T0, SEED, fast, "3")
    g_add(g, "0x02", T0 + 90, fast, addr(3), "3", hop=1)
    g_add(g, "0x03", T0, SEED, slow, "3")
    g_add(g, "0x04", T0 + 3600, slow, addr(4), "3", hop=1)
    f = only(analyze(g, SEED), "RAPID_EXIT")
    assert len(f) == 1 and f[0].subject == fast
    assert f[0].severity == "medium" and f[0].confidence == 0.9 and "90s later" in f[0].description
    assert [e["tx_hash"] for e in f[0].evidence] == ["0x01", "0x02"]
    assert f[0].hop_depth == 1


def test_known_entity_match_and_timing() -> None:
    g = nx.MultiDiGraph()
    mid = addr(1)
    g_add(g, "0x01", T0, SEED, mid, "10")
    g_add(g, "0x02", T0 + 4000, mid, TORNADO_10, "10", hop=1)
    g.add_node(TORNADO_10, hop=2)
    reg = load_default_registry(Path(__file__).resolve().parent.parent / "data" / "entities")
    rep = analyze(g, SEED, reg)
    f = only(rep, "ENTITY_MATCH")
    assert len(f) == 1 and f[0].severity == "critical" and f[0].hop_depth == 2
    hit = rep.entity_hits[0]
    assert hit["category"] == "mixer" and hit["first_exit_tx"] == "0x02"
    assert hit["time_from_seed_s"] == 4000 and hit["total_in"] == {"ETH": "10"}
    assert rep.risk_score > 0
    assert [e["tx_hash"] for e in rep.timeline] == ["0x02"]


def test_entity_that_only_sent_to_seed_is_not_a_finding() -> None:
    """A darklisted inbound sender is attribution only: no evidence, so no finding and no score."""
    g = nx.MultiDiGraph()
    g_add(g, "0x01", T0, TORNADO_10, SEED, "10")
    g_add(g, "0x02", T0 + 50, SEED, addr(5), "1")
    reg = load_default_registry(Path(__file__).resolve().parent.parent / "data" / "entities")
    rep = analyze(g, SEED, reg)
    assert only(rep, "ENTITY_MATCH") == [] and rep.risk_score == 0
    assert [h["address"] for h in rep.entity_hits] == [TORNADO_10]
    assert rep.entity_hits[0]["first_exit_tx"] is None


def test_entity_loaders(tmp_path: Path) -> None:
    (tmp_path / "darklist.json").write_text(json.dumps(
        [{"address": addr(7), "comment": "Fake MEW phishing", "date": "2018"}, {"address": "bad"}]))
    with (tmp_path / "forta.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["banned_address", "wallet_tag", "data_source"])
        w.writerow([addr(8).upper().replace("0X", "0x"), "Inferno Drainer", "forta"])
    reg = EntityRegistry()
    assert reg.load_dir(tmp_path) == 2
    assert reg.lookup(addr(7)).category == "darklist"
    assert reg.lookup(addr(8)).label == "Inferno Drainer"
    with pytest.raises(ValueError):
        reg.add(addr(9), "x", "casino", "t")


def test_timeline_sorted_and_risk_capped() -> None:
    g = nx.MultiDiGraph()
    for i in range(12):
        g_add(g, f"0x{i:02x}", T0 + 600 - i * 10, SEED, addr(100 + i), "1")
        g_add(g, f"0xb{i:02x}", T0 + 650 - i * 10, addr(100 + i), addr(300 + i), "1", hop=1)
    rep = analyze(g, SEED)
    ts = [e["timestamp"] for e in rep.timeline]
    assert ts == sorted(ts)
    # 12 rapid exits (medium leads) plus a fan-out: diminishing returns, high but bounded
    assert 75 <= rep.risk_score <= 100


def test_cli_json_report_export(tmp_path: Path) -> None:
    from tests.test_fetcher import VICTIM, MockEtherscan

    out_path = tmp_path / "report.json"
    out = io.StringIO()
    rc = cli.main(["trace", VICTIM, "--hops", "2", "--cache", str(tmp_path / "c.db"),
                   "--entities", str(tmp_path / "none"), "--out", str(out_path)],
                  out=out, transport=httpx.MockTransport(MockEtherscan()))
    assert rc == 0
    text = out.getvalue()
    assert "RISK SCORE" in text and f"Case report written to {out_path}" in text
    report = json.loads(out_path.read_text())
    assert report["root"] == VICTIM
    assert report["summary"]["outflow"]["ETH"] == "3"
    assert {"findings", "entity_hits", "timeline", "risk_score", "graph"} <= report.keys()
    # victim -> drainer at T+100, drainer -> mixer at T+300: rapid exit within 10 min
    rapid = [f for f in report["findings"] if f["heuristic_id"] == "RAPID_EXIT"]
    assert rapid and rapid[0]["evidence"][0]["tx_hash"] == "0x02"
    assert Decimal(rapid[0]["evidence"][0]["value"]) == 3


def test_rapid_exit_consolidated_per_address_and_hop() -> None:
    g = nx.MultiDiGraph()
    d = addr(1)
    g_add(g, "0x01", T0, SEED, d, "6.1")
    g_add(g, "0x02", T0 + 24, SEED, d, "12500", asset="USDT")
    g_add(g, "0x03", T0 + 95, d, addr(2), "6", hop=1)
    g_add(g, "0x04", T0 + 130, d, addr(3), "12500", hop=1, asset="USDT")
    rep = analyze(g, SEED)
    f = only(rep, "RAPID_EXIT")
    assert len(f) == 1
    assert [(e["tx_hash"], e["role"]) for e in f[0].evidence] == [
        ("0x01", "seed_inflow"), ("0x02", "seed_inflow"), ("0x03", "exit"), ("0x04", "exit")]
    # delay is measured per asset (ETH in -> ETH out), not from a USDT inflow to an ETH exit
    assert "6.1 ETH, 12500 USDT" in f[0].description and "95s later" in f[0].description
    assert rep.risk_score == 11  # counted once, a medium lead: 100 * 0.12 * 0.9 = 10.8


def test_rapid_exit_ignores_funds_returned_to_seed() -> None:
    g = nx.MultiDiGraph()
    dex = addr(1)
    g_add(g, "0x01", T0, SEED, dex, "1")
    g_add(g, "0x02", T0 + 12, dex, SEED, "3100", hop=1, asset="USDC")
    assert only(analyze(g, SEED), "RAPID_EXIT") == []


def test_collector_seed_flagged_without_changing_score() -> None:
    g = nx.MultiDiGraph()
    for i in range(12):
        g_add(g, f"0xc{i}", T0 + i, addr(300 + i), SEED, "0.5")
    rep = analyze(g, SEED, EntityRegistry())
    prof = rep.seed_profile
    assert (prof["unique_senders"], prof["outbound_transfers"]) == (12, 0)
    assert [i["id"] for i in prof["indicators"]] == ["INBOUND_COLLECTOR"]
    assert "No outgoing laundering path" in prof["indicators"][0]["description"]
    assert rep.risk_score == 0 and rep.findings == []
    assert "outgoing laundering" in rep.to_dict()["risk_scope"]


def test_few_senders_or_real_outflow_is_not_collector() -> None:
    g = nx.MultiDiGraph()
    for i in range(12):
        g_add(g, f"0xc{i}", T0 + i, addr(300 + i), SEED, "0.5")
        g_add(g, f"0xd{i}", T0 + 5000 + i, SEED, addr(400 + i), "0.4")
    assert analyze(g, SEED, EntityRegistry()).seed_profile["indicators"] == []


def test_seed_entity_attributed() -> None:
    reg = EntityRegistry()
    reg.add(SEED, "Fake Phishing Collector", "darklist", "https://example.org/list")
    g = nx.MultiDiGraph()
    g_add(g, "0xa1", T0, addr(500), SEED, "1")
    prof = analyze(g, SEED, reg).seed_profile
    assert prof["entity"]["label"] == "Fake Phishing Collector"
    assert prof["indicators"][0]["id"] == "SEED_ENTITY_MATCH"
    assert prof["indicators"][0]["severity"] == "critical"


def test_peeling_chain_continues_beyond_depth() -> None:
    from backend.entities import EntityRegistry
    from backend.heuristics import detect_peeling_chain, edges_of
    from backend.synthetic import addr, build_graph

    v, p1, p2, p3 = (addr(f"pc-{n}") for n in ("v", "p1", "p2", "p3"))
    tx = [("in", 0, addr("pc-funder"), v, "100", "ETH"),
          ("f0", 100, v, p1, "90", "ETH"), ("s0", 110, v, addr("pc-s0"), "9", "ETH"),
          ("f1", 200, p1, p2, "81", "ETH"), ("s1", 210, p1, addr("pc-s1"), "8", "ETH"),
          ("f2", 300, p2, p3, "72", "ETH"), ("s2", 310, p2, addr("pc-s2"), "8", "ETH")]
    reg = EntityRegistry()
    # at 2 hops: steps v and p1 are visible, p1 forwards to p2, an unexpanded hop-2 leaf
    g2 = build_graph(v, tx, 2)
    f2 = detect_peeling_chain(g2, edges_of(g2), 2, reg)
    assert len(f2) == 1 and f2[0].continues_beyond_depth and "continues beyond traced depth" in f2[0].description
    # at 4 hops the whole chain (3 steps) is visible and ends inside the trace
    g4 = build_graph(v, tx, 4)
    f4 = detect_peeling_chain(g4, edges_of(g4), 4, reg)
    assert len(f4) == 1 and not f4[0].continues_beyond_depth and f4[0].severity == "high"
    # at 1 hop only v's step is visible: a low-severity lead, not a confirmed chain
    g1 = build_graph(v, tx, 1)
    f1 = detect_peeling_chain(g1, edges_of(g1), 1, reg)
    assert len(f1) == 1 and f1[0].severity == "low" and f1[0].continues_beyond_depth
    # without depth information nothing changes: one step is not a chain
    assert detect_peeling_chain(g1, edges_of(g1)) == []


def test_risk_score_diminishing_returns() -> None:
    from types import SimpleNamespace as F

    from backend.heuristics import RISK_THRESHOLD, RISK_WEIGHTS, compute_risk_score

    mixer = F(severity="critical", confidence=0.99)
    assert compute_risk_score([]) == 0
    assert compute_risk_score([mixer]) == 40
    assert compute_risk_score([mixer, mixer]) == 64  # not 79 (old sum) and not 100
    assert compute_risk_score([mixer] * 50) == 100  # bounded
    bridge, cex = F(severity="high", confidence=0.99), F(severity="medium", confidence=0.99)
    assert RISK_THRESHOLD == 40 and compute_risk_score([mixer]) >= RISK_THRESHOLD  # one critical hit detects
    assert compute_risk_score([bridge]) == 25 < RISK_THRESHOLD  # a bridge alone needs corroboration
    assert compute_risk_score([bridge, cex]) < RISK_THRESHOLD <= compute_risk_score([bridge, bridge])
    assert compute_risk_score([cex]) == 12 < RISK_THRESHOLD
    # order-independent and monotone
    assert compute_risk_score([cex, mixer, bridge]) == compute_risk_score([bridge, cex, mixer])
    assert compute_risk_score([mixer, cex]) > compute_risk_score([mixer])
    # custom weights are honoured (used by the benchmark sensitivity check)
    assert compute_risk_score([mixer], {**RISK_WEIGHTS, "critical": 0.32}) == 32


def test_rapid_exit_ignores_self_transfers() -> None:
    g = nx.MultiDiGraph()
    g_add(g, "0x01", T0, SEED, SEED, "0.0000001")
    g_add(g, "0x02", T0 + 60, SEED, addr(2), "0.0000001")
    assert only(analyze(g, SEED), "RAPID_EXIT") == []

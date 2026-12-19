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


def test_fan_out_bursts_of_one_sender_are_one_finding() -> None:
    """45 bursts from one busy sender must not saturate the score as 45 independent signals."""
    g = nx.MultiDiGraph()
    for b in range(45):
        for i in range(8):
            g_add(g, f"0xb{b}_{i}", T0 + b * 7200 + i * 10, SEED, addr(1000 + b * 8 + i), "1")
    report = analyze(g, SEED)
    f = only(report, "FANOUT")
    assert len(f) == 1 and f[0].severity == "high"
    assert len(f[0].evidence) == 45 * 8 and "45 bursts" in f[0].description
    assert report.risk_score == round(100 * 0.25 * f[0].confidence)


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
    assert f[0].severity == "high" and "90s later" in f[0].description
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
    # 12 high-severity rapid exits plus a fan-out: diminishing returns, high but bounded
    assert 90 <= rep.risk_score <= 100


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
    assert "6.1 ETH, 12500 USDT" in f[0].description and "71s later" in f[0].description
    assert rep.risk_score == 23  # counted once: 100 * 0.25 * 0.9 = 22.5, rounded half up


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
    assert compute_risk_score([bridge]) == RISK_THRESHOLD == 25  # a bridge alone sits on the threshold
    assert compute_risk_score([cex]) == 12 < RISK_THRESHOLD
    # order-independent and monotone
    assert compute_risk_score([cex, mixer, bridge]) == compute_risk_score([bridge, cex, mixer])
    assert compute_risk_score([mixer, cex]) > compute_risk_score([mixer])
    # custom weights are honoured (used by the benchmark sensitivity check)
    assert compute_risk_score([mixer], {**RISK_WEIGHTS, "critical": 0.32}) == 32

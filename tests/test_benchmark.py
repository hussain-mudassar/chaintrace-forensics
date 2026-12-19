"""Tests for the research benchmark metrics, runners and figure generation."""

from __future__ import annotations

import asyncio
import csv
import json
from pathlib import Path

import httpx
import networkx as nx
import pytest
from PIL import Image

from backend.entities import EntityRegistry
from backend.report import build_case
from research import benchmark
from research.generate_figures import FIGURE_FILES, generate
from research.metrics import (CSV_COLUMNS, WalletMetrics, confusion, metrics_from_case, read_metrics_csv,
                              summarize, write_metrics_csv)
from tests.test_fetcher import DRAINER, VICTIM, MockEtherscan

SEED = "0x" + "a" * 40
T0 = 1_700_000_000
MIXER = "0x910cbd523d972eb0a6f4cae4618ad62622b39dbf"
CEX = "0x" + "c" * 40


def a(n: int) -> str:
    return "0x" + f"{n:040x}"


def edge(g: nx.MultiDiGraph, h: str, ts: int, frm: str, to: str, value: str, hop: int,
         asset: str = "ETH") -> None:
    g.add_edge(frm, to, key=h, tx_hash=h, timestamp=ts, value=value, asset=asset, hop=hop)


def _registry() -> EntityRegistry:
    reg = EntityRegistry()
    reg.add(MIXER, "Tornado Cash: 10 ETH pool", "mixer", "test")
    reg.add(CEX, "Test CEX", "cex", "test")
    return reg


def _drain_case() -> dict:
    g = nx.MultiDiGraph()
    for i in range(4):  # fan-out within 4 minutes
        edge(g, f"0x1{i}", T0 + i * 60, SEED, a(10 + i), "2", 0)
    edge(g, "0x20", T0 + 300, a(10), a(20), "2", 1)        # rapid exit (300 s after receipt)
    edge(g, "0x30", T0 + 1800, a(20), MIXER, "2", 2)       # mixer at hop 3
    edge(g, "0x31", T0 + 7200, a(11), CEX, "2", 1)         # cex at hop 2, later
    for n, h in {SEED: 0, a(10): 1, a(11): 1, a(12): 1, a(13): 1, a(20): 2, MIXER: 3, CEX: 2}.items():
        g.add_node(n, hop=h)
    return build_case(g, SEED, 3, _registry())


def test_metrics_from_case_drainer() -> None:
    m = metrics_from_case(_drain_case(), "drainer")
    assert m.wallet_address == SEED and m.group == "drainer"
    assert m.time_to_first_exit_sec == 1800   # earliest exit (mixer), from first seed outflow at T0
    assert m.max_hop_depth == 3                # hop of that first exit
    assert (m.fan_out_count, m.peeling_chain_count, m.rapid_exit_count) == (1, 0, 1)
    assert m.entity_hit_type == "mixer"        # mixer outranks cex
    assert m.detected is True and m.risk_score >= 25


def test_metrics_from_case_no_exit() -> None:
    g = nx.MultiDiGraph()
    edge(g, "0x01", T0, SEED, a(1), "1", 0)
    edge(g, "0x02", T0 + 5 * 86_400, a(1), a(2), "1", 1)
    edge(g, "0x03", T0 - 86_400, a(99), SEED, "3", 0)  # inflow source is not downstream
    g.add_node(SEED, hop=0)
    g.add_node(a(1), hop=1)
    m = metrics_from_case(build_case(g, SEED, 2, EntityRegistry()), "control")
    assert m.time_to_first_exit_sec is None
    assert m.max_hop_depth == 2
    assert m.entity_hit_type == "none" and m.detected is False and m.risk_score == 0


def test_detection_threshold_boundary() -> None:
    case = _drain_case()
    case["risk_score"] = 40  # threshold chosen on the live tune split
    assert metrics_from_case(case, "drainer").detected is True
    case["risk_score"] = 39
    assert metrics_from_case(case, "drainer").detected is False


def _row(group: str, detected: bool, **kw) -> WalletMetrics:
    base = dict(wallet_address=a(len(kw) + (7 if detected else 3)), group=group, risk_score=50 if detected else 0,
                time_to_first_exit_sec=None, max_hop_depth=1, fan_out_count=0, peeling_chain_count=0,
                rapid_exit_count=0, entity_hit_type="none", detected=detected)
    base.update(kw)
    return WalletMetrics(**base)


def test_confusion_metrics() -> None:
    rows = [_row("drainer", True)] * 6 + [_row("drainer", False)] * 4 + [_row("control", True)] * 2 \
        + [_row("control", False)] * 8
    c = confusion(rows)
    assert (c["tp"], c["fp"], c["fn"], c["tn"]) == (6, 2, 4, 8)
    assert c["precision"] == 0.75 and c["recall"] == 0.6
    assert c["f1"] == round(2 * 0.75 * 0.6 / 1.35, 4) and c["accuracy"] == 0.7
    assert confusion([_row("control", False)])["precision"] == 0.0  # no division by zero


def test_csv_roundtrip(tmp_path: Path) -> None:
    rows = [_row("drainer", True, time_to_first_exit_sec=120, entity_hit_type="bridge"), _row("control", False)]
    p = tmp_path / "m.csv"
    write_metrics_csv(rows, p)
    with p.open() as fh:
        assert tuple(next(csv.reader(fh))) == CSV_COLUMNS
    assert read_metrics_csv(p) == rows


def test_synthetic_benchmark_deterministic(tmp_path: Path) -> None:
    rows1, meta1 = benchmark.run_synthetic()
    rows2, _ = benchmark.run_synthetic()
    assert rows1 == rows2
    assert sum(r.group == "drainer" for r in rows1) == 30 and sum(r.group == "control" for r in rows1) == 30
    assert len({r.wallet_address for r in rows1}) == 60
    assert meta1["synthetic"] is True
    s = summarize(rows1, meta1)
    # the engine must separate the cohorts on this data
    assert s["groups"]["drainer"]["risk_score"]["mean"] > s["groups"]["control"]["risk_score"]["mean"]
    assert s["classification"]["precision"] > 0.5
    assert benchmark.run_synthetic(seed=1)[0] != rows1


def test_cli_synthetic_writes_schema(tmp_path: Path) -> None:
    assert benchmark.main(["--synthetic", "--out", str(tmp_path)]) == 0
    rows = read_metrics_csv(tmp_path / benchmark.METRICS_FILE)
    assert len(rows) == 60
    summary = json.loads((tmp_path / benchmark.SUMMARY_FILE).read_text())
    assert summary["meta"]["mode"] == "synthetic" and summary["meta"]["detection_threshold"] == 40
    assert set(summary["groups"]) == {"drainer", "control"}
    assert {"precision", "recall", "f1", "tp", "fp", "fn", "tn"} <= summary["classification"].keys()


def test_committed_results_match_generator() -> None:
    root = Path(__file__).resolve().parent.parent
    committed = read_metrics_csv(root / "research" / "results" / "benchmark_metrics.csv")
    assert committed == benchmark.run_synthetic()[0]


def test_live_mode_mocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ent = tmp_path / "entities"
    ent.mkdir()
    (ent / "dark.json").write_text(json.dumps([{"address": VICTIM, "comment": "test drainer"}]))
    controls = tmp_path / "controls.txt"
    controls.write_text(f"# comment line\n{VICTIM}\n{DRAINER}\nnot-an-address\n")
    rows, meta = asyncio.run(benchmark.run_live(
        controls, n=30, hops=2, entity_dir=ent, cache_path=tmp_path / "c.db", api_key="test",
        transport=httpx.MockTransport(MockEtherscan()), rate_per_sec=0))
    assert [(r.wallet_address, r.group) for r in rows] == [(VICTIM, "drainer"), (DRAINER, "control")]
    assert rows[0].rapid_exit_count == 1
    assert meta["mode"] == "live" and meta["synthetic"] is False and meta["failures"] == []
    # a darklisted address is never accepted as a control
    assert meta["controls_excluded"] == [{"address": VICTIM, "reason": "in registry (darklist)"}]
    report = benchmark.live_report(rows, meta)
    d = report["groups"]["drainer"]
    assert d["n"] == 1 and d["heuristic_firing_rate"]["RAPID_EXIT"] == 1.0
    assert d["partial_trace_rate"] == 0.0 and d["elapsed_s"]["max"] is not None
    assert report["synthetic"] is False and "classification" in report


def test_live_main_writes_separate_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [benchmark.WalletMetrics(VICTIM, "drainer", 30, None, 1, 0, 0, 1, "none", True)]
    meta = {"mode": "live", "synthetic": False, "traces": [
        {"address": VICTIM, "group": "drainer", "elapsed_s": 1.0, "api_calls": 2, "stop_reason": "time_budget",
         "nodes": 3, "risk_score": 30, "heuristics": ["RAPID_EXIT"]}]}

    async def fake_run_live(*a: object, **k: object) -> tuple:
        return rows, meta

    monkeypatch.setattr(benchmark, "run_live", fake_run_live)
    monkeypatch.setenv("ETHERSCAN_API_KEY", "x")
    controls = tmp_path / "c.txt"
    controls.write_text(DRAINER + "\n")
    assert benchmark.main(["--live", "--controls", str(controls), "--out", str(tmp_path)]) == 0
    out = json.loads((tmp_path / benchmark.LIVE_JSON).read_text())
    assert out["groups"]["drainer"]["time_budget_rate"] == 1.0
    assert not (tmp_path / benchmark.SUMMARY_FILE).exists()  # synthetic results untouched


def test_live_requires_controls(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ETHERSCAN_API_KEY", "x")
    empty = tmp_path / "controls.txt"
    empty.write_text("# no addresses\n")
    with pytest.raises(SystemExit):
        benchmark.main(["--live", "--controls", str(empty)])


def test_generate_figures(tmp_path: Path) -> None:
    assert benchmark.main(["--synthetic", "--out", str(tmp_path)]) == 0
    paths = generate(tmp_path / benchmark.METRICS_FILE, tmp_path / benchmark.SUMMARY_FILE, tmp_path / "fig")
    assert [p.name for p in paths][:3] == list(FIGURE_FILES)  # + fig4 once a live tune run exists
    for p in paths:
        with Image.open(p) as im:
            dpi = im.info["dpi"]
            assert round(dpi[0]) == 300 and im.size[0] >= 900


def test_threshold_sweep_and_receive_only_recall() -> None:
    traces = [
        {"address": "a", "group": "drainer", "risk_score": 60, "receive_only": False, "stop_reason": None,
         "elapsed_s": 1.0, "heuristics": []},
        {"address": "b", "group": "drainer", "risk_score": 0, "receive_only": True, "stop_reason": None,
         "elapsed_s": 1.0, "heuristics": []},
        {"address": "c", "group": "control", "risk_score": 30, "receive_only": False, "stop_reason": None,
         "elapsed_s": 1.0, "heuristics": []},
        {"address": "d", "group": "control", "risk_score": 0, "receive_only": False, "stop_reason": None,
         "elapsed_s": 1.0, "heuristics": []},
    ]
    sweep = {s["threshold"]: s for s in benchmark.threshold_sweep(traces)}
    assert sweep[25]["precision"] == 0.5 and sweep[25]["recall"] == 0.5 and sweep[25]["false_positive_rate"] == 0.5
    assert sweep[35]["precision"] == 1.0 and sweep[35]["false_positive_rate"] == 0.0
    rows = [benchmark.WalletMetrics(t["address"], t["group"], t["risk_score"], None, 0, 0, 0, 0, "none", False)
            for t in traces]
    rep = benchmark.live_report(rows, {"traces": traces}, threshold=35)
    c = rep["classification"]
    assert c["receive_only_drainers"] == 1 and c["recall_all_drainers"] == 0.5
    assert c["recall_drainers_with_outflows"] == 1.0 and c["false_positive_rate"] == 0.0
    assert c["tp"] == 1 and c["fp"] == 0

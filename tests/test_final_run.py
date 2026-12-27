"""The one-shot final test: its evasions, its report and its refusal to run twice. Invented wallets, no network."""
from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import networkx as nx
import pytest

import research.final_run as fr
from backend.entities import EntityRegistry
from backend.heuristics import analyze
from research.evasion import EVASIONS, dust_senders, split_sweep
from research.final_worker import describe
from research.heldout_run import Wallet

W, DEST = "0x" + "aa" * 20, "0x" + "bb" * 20


def sweep_graph() -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()

    def edge(u: str, v: str, value: str, ts: int) -> None:
        g.add_edge(u, v, key=str(ts), tx_hash=f"0x{ts:064x}", timestamp=ts, value=value, asset="ETH", hop=0,
                   is_error=False, to_contract=False)
    for i in range(4):
        edge(f"0x{i + 1:040x}", W, "1.0033", 1_600_000_000 + i)  # no round amount: only COLLECT_SWEEP fires
    edge(W, DEST, "3.99", 1_600_001_000)
    for n in g.nodes:
        g.nodes[n].update(hop=0 if n == W else 1, hub=False, contract=False, checked=True)
    return g


def test_evasions_leave_the_graph_alone_and_keep_the_money() -> None:
    g = sweep_graph()
    before = sorted(map(str, g.edges(data=True)))
    for change in EVASIONS.values():
        out = change(g, W)
        sent = sum(Decimal(d["value"]) for _, _, d in out.out_edges(W, data=True))
        assert abs(sent - Decimal("3.99")) < Decimal("1e-20")
    assert sorted(map(str, g.edges(data=True))) == before
    assert len({v for _, v in split_sweep(g, W).out_edges(W)}) == 3
    assert len({u for u, _ in dust_senders(g, W).in_edges(W)}) == 24


def test_describe_scores_rule_removal_and_evasion() -> None:
    d = describe(sweep_graph(), W, EntityRegistry(), 2)
    assert d["risk_score"] >= 40 and d["year"] == 2020 and (d["inbound"], d["outbound"]) == (4, 1)
    assert d["score_without"]["COLLECT_SWEEP"] < 40
    assert set(d["score_after"]) == set(EVASIONS) and d["uncited_findings"] == 0


def test_precision_when_scams_are_rare() -> None:
    assert fr.at_prevalence(0.5, 0.03) == pytest.approx(0.005 / (0.005 + 0.0297))
    assert fr.at_prevalence(0, 0) is None
    x = fr.prevalence_interval(200, 400, 30, 1000)
    assert x["interval95"][0] < x["precision"] < x["interval95"][1]


def rec(score: int, **kw: Any) -> dict[str, Any]:
    return {"kind": "result", "risk_score": score, "heuristics": ["R"], "score_without": {"R": 0},
            "score_after": {"split_sweep": 0}, "inbound": 1, "outbound": 1, "year": 2018, "is_contract": False, **kw}


def test_report_counts_failures_as_misses_and_lists_changes() -> None:
    ws = [Wallet("a0", "0x1", "listed"), Wallet("a1", "0x2", "listed"), Wallet("b0", "0x3", "scamsniffer"),
          Wallet("c0", "0x4", "control", "matched"), Wallet("c1", "0x5", "control", "deposit")]
    done = {(w.id, a): rec(0) for w in ws for a in fr.ARMS}
    done[("a0", "new")] = rec(40, outbound=0)
    done[("a1", "old")] = rec(80)
    done[("a1", "new")] = {"kind": "failed"}
    done[("c1", "new")] = rec(41)
    r = fr.build_report(ws, done, {"old": 40, "new": 40})["test_a_mew_forta"]
    new = r["versions"]["new"]
    assert (new["tp"], new["fn"], new["fp"], new["tn"]) == (1, 1, 1, 1)
    assert new["traces"]["failed"] == 1 and new["controls_by_kind"]["deposit"]["k"] == 1
    assert new["subsets"]["receive_only"]["caught"]["k"] == 1
    assert new["without_rule"]["R"]["caught"]["k"] == 0 == new["after_evasion"]["split_sweep"]["caught"]["k"]
    assert r["changes"] == {"newly_caught": ["a0"], "newly_lost": ["a1"], "newly_false_flagged": ["c1"],
                            "no_longer_false_flagged": []}


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    root = tmp_path / "repo"

    def put(name: str, text: str) -> None:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)

    def git(*a: str, at: Path = root) -> str:
        return subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@example.org", *a],
                              check=True, capture_output=True, text=True).stdout.strip()
    sniffer = json.dumps([f"0x{i:040x}" for i in range(100, 105)])
    put(fr.SNIFFER_LIST, sniffer)
    put(".gitignore", "data/lists/\ndata/locked/\n")
    put(fr.LISTED, json.dumps({"listed": [f"0x{i:040x}" for i in range(3)]}))
    put(fr.SNIFFER, json.dumps({"list_sha256": {"x": hashlib.sha256(sniffer.encode()).hexdigest()},
                                "positions": [4, 1]}))
    put(fr.CONTROLS, json.dumps({"controls": [{"address": f"0x{i:040x}", "kind": "matched"} for i in range(50, 53)]}))
    put(fr.LABELS, json.dumps({"entities": []}))
    for f in fr.PROTOCOL:
        put(f, (fr.ROOT / f).read_text())
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    trees = {}
    for arm in fr.ARMS:
        put("version", arm)
        git("add", "-A")
        git("commit", "-qm", arm)
        trees[arm] = tmp_path / arm
        git("worktree", "add", "-q", "--detach", str(trees[arm]))
    m = fr.make_manifest(root, "HEAD~1", "HEAD", {"old": 40, "new": 40})
    put(fr.MANIFEST, json.dumps(m))
    git("add", "-A")
    git("commit", "-qm", "manifest")
    return root, trees


def test_runs_once_and_never_again(repo: tuple[Path, dict[str, Path]]) -> None:
    root, trees = repo
    seen: list[tuple[str, str]] = []

    def trace(arm: str, address: str) -> dict[str, Any]:
        seen.append((arm, address))
        return rec(40 if arm == "new" else 0)

    report = fr.run(root, trees, False, trace, lambda: True)
    assert len(seen) == len(set(seen)) == 2 * 8
    assert f"0x{104:040x}" in {a for _, a in seen}  # position 4 of the pinned list
    assert report["test_b_scamsniffer"]["versions"]["new"]["tp"] == 2
    for resume in (False, True):
        with pytest.raises(SystemExit, match="already been scored"):
            fr.run(root, trees, resume, trace, lambda: True)


def test_stops_on_changed_inputs(repo: tuple[Path, dict[str, Path]]) -> None:
    root, trees = repo
    fr.verify(root, trees)
    (trees["new"] / "extra.py").write_text("")
    with pytest.raises(SystemExit, match="uncommitted"):
        fr.verify(root, trees)
    (root / fr.LISTED).write_text("{}")
    with pytest.raises(SystemExit, match="differs from the manifest"):
        fr.verify(root, trees)


def test_a_stopped_run_continues_and_a_second_start_is_refused(repo: tuple[Path, dict[str, Path]]) -> None:
    root, trees = repo
    calls = 0

    def flaky(arm: str, address: str) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls == 5:
            raise KeyboardInterrupt
        return rec(0)

    with pytest.raises(KeyboardInterrupt):
        fr.run(root, trees, False, flaky, lambda: True)
    with pytest.raises(SystemExit, match="already started"):
        fr.run(root, trees, False, flaky, lambda: True)
    fr.run(root, trees, True, flaky, lambda: True)
    assert calls == 1 + 2 * 8


def test_analyze_is_unchanged_by_describe() -> None:
    g = sweep_graph()
    assert describe(g, W, EntityRegistry(), 2)["risk_score"] == analyze(g, W, EntityRegistry(), 2).risk_score

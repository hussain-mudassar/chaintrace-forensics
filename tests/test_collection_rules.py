"""Four rules can see the same collecting wallet. They must all run, and together count as one sign."""
from __future__ import annotations

import networkx as nx

from backend.entities import EntityRegistry
from backend.heuristics import COLLECTION_RULES, RISK_THRESHOLD, analyze, compute_risk_score
from backend.transfers import Finding

SEED, A, B = "0x" + "aa" * 20, "0x" + "b1" * 20, "0x" + "b2" * 20


def _finding(rule: str, severity: str = "critical", confidence: float = 0.99) -> Finding:
    return Finding(rule, severity, confidence, "", 0, [{}], SEED)


def test_rules_about_the_same_collection_count_once() -> None:
    assert COLLECTION_RULES == {"COLLECT_SWEEP", "SPLIT_SWEEP", "CROWD_COLLECTOR", "WALLET_PROFILE"}
    every = [_finding(r) for r in sorted(COLLECTION_RULES)]
    assert compute_risk_score(every) == compute_risk_score(every[:1]) == RISK_THRESHOLD


def test_the_strongest_counts_and_other_signs_still_add_up() -> None:
    weak = _finding("COLLECT_SWEEP", "low", 0.3)
    assert compute_risk_score([weak, _finding("WALLET_PROFILE")]) == RISK_THRESHOLD
    assert compute_risk_score([_finding("SPLIT_SWEEP"), _finding("ENTITY_MATCH")]) > RISK_THRESHOLD


def test_analyze_runs_the_profile_and_reports_every_rule_that_fits() -> None:
    g = nx.MultiDiGraph()

    def pay(src: str, dst: str, value: str, t: int) -> None:
        h = f"0x{g.number_of_edges():064x}"
        g.add_edge(src, dst, key=h, tx_hash=h, timestamp=1_700_000_000 + t, value=value, asset="ETH", hop=0, is_error=False)

    for i in range(24):
        pay(f"0x{i + 1:040x}", SEED, "0.5", i * 7_200)
    pay(SEED, A, "6", 500_000)
    pay(SEED, B, "5.9", 600_000)
    report = analyze(g, SEED, EntityRegistry())
    assert {f.heuristic_id for f in report.findings} == {"SPLIT_SWEEP", "CROWD_COLLECTOR", "WALLET_PROFILE"}
    assert report.risk_score == RISK_THRESHOLD
    assert all(e["tx_hash"] for f in report.findings for e in f.evidence)

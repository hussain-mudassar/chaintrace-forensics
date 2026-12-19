"""Display bounding of the case report returned by the API (backend.report.compact_case)."""

from __future__ import annotations

import copy
import json
from typing import Any

from backend.report import compact_case


def _addr(i: int) -> str:
    return f"0x{i:040x}"


def _big_case(n: int = 400) -> dict[str, Any]:
    root = _addr(1)
    nodes = [{"id": root, "role": "seed", "hop": 0, "label": None, "flags": []},
             {"id": _addr(2), "role": "mixer", "hop": 2, "label": "Mixer", "flags": []}]
    edges, findings = [], []
    for i in range(3, n):
        nodes.append({"id": _addr(i), "role": "flagged" if i % 7 == 0 else "hop", "hop": 1,
                      "label": None, "flags": []})
        edges.append({"id": f"0x{i:064x}:{i}", "source": root, "target": _addr(i), "tx_hash": f"0x{i:064x}",
                      "timestamp": 1000 + i, "value": str(i), "asset": "ETH", "hop": 1})
        ev = {"role": "transfer", "tx_hash": f"0x{i:064x}", "timestamp": 1000 + i, "from": root,
              "to": _addr(i), "value": str(i), "asset": "ETH", "hop": 1}
        findings.append({"heuristic_id": "RAPID_EXIT", "severity": "high" if i % 5 == 0 else "medium",
                         "confidence": 0.5 + (i % 4) / 10, "description": "x", "hop_depth": 1,
                         "evidence": [ev], "subject": _addr(i)})
    timeline = [{**{k: f["evidence"][0][k] for k in ("timestamp", "tx_hash", "from", "to", "value", "asset",
                                                      "hop")}, "flags": ["RAPID_EXIT:transfer"]}
                for f in findings]
    return {"report_version": 1, "case": {"root": root, "max_hops": 2}, "root": root, "risk_score": 100,
            "summary": {"outflow": {"ETH": "5", "SPAM:0xabc": "0.0000000001", "USDT:0xdef": "12"},
                        "inflow": {}},
            "graph": {"nodes": nodes, "edges": edges}, "findings": findings,
            "entity_hits": [], "timeline": timeline}


def test_caps_and_totals() -> None:
    case = _big_case()
    out = compact_case(case)
    assert len(out["graph"]["nodes"]) == 80 and len(out["graph"]["edges"]) <= 160
    assert len(out["findings"]) == 50 and len(out["timeline"]) == 100
    m = out["case"]
    assert (m["total_nodes_traced"], m["total_edges_traced"]) == (399, 397)
    assert (m["total_findings"], m["total_timeline_events"], m["display_truncated"]) == (397, 397, True)
    ids = {n["id"] for n in out["graph"]["nodes"]}
    assert {_addr(1), _addr(2)} <= ids
    assert all(e["source"] in ids and e["target"] in ids for e in out["graph"]["edges"])
    assert out["risk_score"] == case["risk_score"]
    assert all(f["severity"] == "high" for f in out["findings"][:50])
    ts = [e["timestamp"] for e in out["timeline"]]
    assert ts == sorted(ts)


def test_dust_split_and_no_mutation() -> None:
    case = _big_case(20)
    before = copy.deepcopy(case)
    out = compact_case(case)
    assert case == before
    assert out["summary"]["outflow"] == {"ETH": "5", "USDT:0xdef": "12"}
    assert out["summary"]["dust_assets_hidden"] == {"outflow": 1, "inflow": 0}
    assert out["case"]["display_truncated"] is False


def test_deterministic() -> None:
    a = json.dumps(compact_case(_big_case()), sort_keys=True)
    b = json.dumps(compact_case(_big_case()), sort_keys=True)
    assert a == b


def test_evidence_capped_per_finding() -> None:
    case = _big_case(60)
    big = copy.deepcopy(case["findings"][0])
    big["evidence"] = [dict(big["evidence"][0], tx_hash=f"0x{k:064x}") for k in range(500)]
    case["findings"] = [big]
    out = compact_case(case)
    f = out["findings"][0]
    assert len(f["evidence"]) == 50 and f["evidence_total"] == 500
    assert out["case"]["display_truncated"] is True
    assert len(case["findings"][0]["evidence"]) == 500  # input untouched

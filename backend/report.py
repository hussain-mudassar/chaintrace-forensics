"""Builds the JSON forensic case report shared by the CLI, the API and the sample cases."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import networkx as nx

from backend.entities import EntityRegistry
from backend.heuristics import AnalysisReport, Edge, analyze, edges_of

REPORT_VERSION = 1


def _summary(all_edges: list[Edge], root: str) -> dict[str, Any]:
    edges = [e for e in all_edges if root in (e.from_addr, e.to_addr)]
    cps = {e.to_addr if e.from_addr == root else e.from_addr for e in edges} - {root}
    outflow: dict[str, Decimal] = {}
    inflow: dict[str, Decimal] = {}
    for e in edges:
        bucket = outflow if e.from_addr == root else inflow
        bucket[e.asset] = bucket.get(e.asset, Decimal(0)) + e.value
    ts = [e.timestamp for e in edges]
    return {
        "total_transactions": len({e.tx_hash for e in edges}),
        "unique_counterparties": len(cps),
        "unique_senders": len({e.from_addr for e in edges if e.to_addr == root} - {root}),
        "unique_recipients": len({e.to_addr for e in edges if e.from_addr == root} - {root}),
        "outflow": {a: str(v) for a, v in sorted(outflow.items())},
        "inflow": {a: str(v) for a, v in sorted(inflow.items())},
        "first_activity": min(ts) if ts else None,
        "last_activity": max(ts) if ts else None,
    }


def _graph_payload(graph: nx.MultiDiGraph, edges: list[Edge], root: str,
                   analysis: AnalysisReport) -> dict[str, Any]:
    entity_by_addr = {h["address"]: h for h in analysis.entity_hits}
    flagged: dict[str, list[str]] = {}
    for f in analysis.findings:
        if f.heuristic_id != "ENTITY_MATCH" and f.subject:
            flagged.setdefault(f.subject, [])
            if f.heuristic_id not in flagged[f.subject]:
                flagged[f.subject].append(f.heuristic_id)
    hop_fallback: dict[str, int] = {}
    for e in edges:
        hop_fallback.setdefault(e.to_addr, e.hop + 1)
        hop_fallback.setdefault(e.from_addr, e.hop)
    nodes = []
    for n in sorted(graph.nodes):
        hop = graph.nodes[n].get("hop")
        hop = int(hop) if hop is not None else hop_fallback.get(n, 0)
        ent = entity_by_addr.get(n)
        if n == root:
            role = "seed"
        elif ent is not None:
            role = ent["category"]
        elif n in flagged:
            role = "flagged"
        else:
            role = "hop"
        nodes.append({"id": n, "role": role, "hop": 0 if n == root else hop,
                      "label": ent["label"] if ent else None, "flags": flagged.get(n, [])})
    edge_list = [{"id": f"{e.tx_hash}:{e.from_addr}:{e.to_addr}:{e.asset}:{i}", "source": e.from_addr,
                  "target": e.to_addr, "tx_hash": e.tx_hash, "timestamp": e.timestamp,
                  "value": str(e.value), "asset": e.asset, "hop": e.hop}
                 for i, e in enumerate(edges)]
    return {"nodes": nodes, "edges": edge_list}


def build_case(graph: nx.MultiDiGraph, root: str, max_hops: int,
               registry: EntityRegistry | None, meta: dict[str, Any] | None = None,
               analysis: AnalysisReport | None = None) -> dict[str, Any]:
    root = root.lower()
    edges = edges_of(graph)
    if analysis is None:
        analysis = analyze(graph, root, registry, max_hops, edges)
    return {
        "report_version": REPORT_VERSION,
        "case": {"tool": "ChainTrace", "root": root, "max_hops": max_hops, **(meta or {})},
        "summary": _summary(edges, root),
        "graph": _graph_payload(graph, edges, root, analysis),
        **analysis.to_dict(),
    }


# ---------------------------------------------------------------------------
# Display bounding for the API / dashboard. build_case() stays complete (CLI,
# samples, benchmark); compact_case() caps what the browser has to render.
# ---------------------------------------------------------------------------

UI_MAX_NODES = 80
UI_MAX_EDGES = 160
UI_MAX_FINDINGS = 50
UI_MAX_TIMELINE = 100
UI_MAX_EVIDENCE = 50  # per finding; a hub fan-out can cite thousands of transfers
DUST_THRESHOLD = Decimal("0.000001")
_SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_ROLE_RANK = {"seed": 0, "mixer": 1, "darklist": 1, "bridge": 2, "cex": 3, "flagged": 4, "dex": 5, "hop": 5}


def _dec(v: Any) -> Decimal:
    try:
        d = Decimal(str(v))
    except ArithmeticError:
        return Decimal(0)
    return d if d.is_finite() else Decimal(0)


def _split_dust(amounts: dict[str, str]) -> tuple[dict[str, str], int]:
    kept = {a: v for a, v in sorted(amounts.items()) if a == "ETH" or _dec(v) >= DUST_THRESHOLD}
    return kept, len(amounts) - len(kept)


def compact_case(case: dict[str, Any], max_nodes: int = UI_MAX_NODES, max_edges: int = UI_MAX_EDGES,
                 max_findings: int = UI_MAX_FINDINGS, max_timeline: int = UI_MAX_TIMELINE) -> dict[str, Any]:
    """Return a copy of ``case`` bounded for rendering; totals are kept in ``case.meta``.

    The risk score is computed upstream on every finding and is not changed here.
    """
    root = case["root"]
    graph = case["graph"]
    findings = case["findings"]
    timeline = case["timeline"]

    cited_tx: set[str] = set()
    node_hits: dict[str, int] = {}
    for f in findings:
        for ev in f["evidence"]:
            cited_tx.add(ev["tx_hash"])
            for a in (ev["from"], ev["to"]):
                node_hits[a] = node_hits.get(a, 0) + 1
        if f.get("subject"):
            node_hits[f["subject"]] = node_hits.get(f["subject"], 0) + 1
    max_val: dict[str, Decimal] = {}
    for e in graph["edges"]:
        v = _dec(e["value"]) if e["asset"] == "ETH" else Decimal(0)
        for a in (e["source"], e["target"]):
            if v > max_val.get(a, Decimal(-1)):
                max_val[a] = v

    def node_key(n: dict[str, Any]) -> tuple[Any, ...]:
        return (_ROLE_RANK.get(n["role"], 9), -node_hits.get(n["id"], 0),
                -max_val.get(n["id"], Decimal(0)), n["hop"], n["id"])

    ranked = sorted(graph["nodes"], key=node_key)
    keep = {n["id"] for n in ranked[:max_nodes]}
    keep.add(root)
    nodes = [n for n in graph["nodes"] if n["id"] in keep]

    def edge_key(e: dict[str, Any]) -> tuple[Any, ...]:
        return (e["tx_hash"] not in cited_tx, e["asset"] != "ETH", -_dec(e["value"]), e["hop"], e["id"])

    inner = [e for e in graph["edges"] if e["source"] in keep and e["target"] in keep]
    edge_ids = {e["id"] for e in sorted(inner, key=edge_key)[:max_edges]}
    edges = [e for e in graph["edges"] if e["id"] in edge_ids]

    top_findings = sorted(findings, key=lambda f: (_SEV_RANK.get(f["severity"], 9), -f["confidence"],
                                                   f["hop_depth"], f["heuristic_id"], f.get("subject", "")))
    top_findings = [{**f, "evidence": f["evidence"][:UI_MAX_EVIDENCE], "evidence_total": len(f["evidence"])}
                    if len(f["evidence"]) > UI_MAX_EVIDENCE else f for f in top_findings[:max_findings]]
    evidence_capped = any("evidence_total" in f for f in top_findings)

    def tl_key(ev: dict[str, Any]) -> tuple[Any, ...]:
        return (-len(ev["flags"]), ev["asset"] != "ETH", -_dec(ev["value"]), ev["timestamp"], ev["tx_hash"])

    tl = sorted(sorted(timeline, key=tl_key)[:max_timeline],
                key=lambda e: (e["timestamp"], e["tx_hash"], e["from"], e["to"]))

    summary = dict(case["summary"])
    summary["outflow"], dust_out = _split_dust(summary.get("outflow", {}))
    summary["inflow"], dust_in = _split_dust(summary.get("inflow", {}))
    summary["dust_assets_hidden"] = {"outflow": dust_out, "inflow": dust_in}

    meta = {**case["case"],
            "total_nodes_traced": len(graph["nodes"]), "total_edges_traced": len(graph["edges"]),
            "total_findings": len(findings), "total_timeline_events": len(timeline),
            "display_truncated": (len(nodes) < len(graph["nodes"]) or len(edges) < len(graph["edges"])
                                  or len(top_findings) < len(findings) or len(tl) < len(timeline)
                                  or evidence_capped)}
    return {**case, "case": meta, "summary": summary, "graph": {"nodes": nodes, "edges": edges},
            "findings": top_findings, "timeline": tl}

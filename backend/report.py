"""Builds the JSON forensic case report shared by the CLI, the API and the sample cases."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import networkx as nx

from backend.entities import EntityRegistry
from backend.heuristics import AnalysisReport, analyze, edges_of

REPORT_VERSION = 1


def _summary(graph: nx.MultiDiGraph, root: str) -> dict[str, Any]:
    edges = [e for e in edges_of(graph) if root in (e.from_addr, e.to_addr)]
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
        "outflow": {a: str(v) for a, v in sorted(outflow.items())},
        "inflow": {a: str(v) for a, v in sorted(inflow.items())},
        "first_activity": min(ts) if ts else None,
        "last_activity": max(ts) if ts else None,
    }


def _graph_payload(graph: nx.MultiDiGraph, root: str, analysis: AnalysisReport) -> dict[str, Any]:
    entity_by_addr = {h["address"]: h for h in analysis.entity_hits}
    flagged: dict[str, list[str]] = {}
    for f in analysis.findings:
        if f.heuristic_id != "ENTITY_MATCH" and f.subject:
            flagged.setdefault(f.subject, [])
            if f.heuristic_id not in flagged[f.subject]:
                flagged[f.subject].append(f.heuristic_id)
    edges = edges_of(graph)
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
    if analysis is None:
        analysis = analyze(graph, root, registry)
    return {
        "report_version": REPORT_VERSION,
        "case": {"tool": "ChainTrace DFIR", "root": root, "max_hops": max_hops, **(meta or {})},
        "summary": _summary(graph, root),
        "graph": _graph_payload(graph, root, analysis),
        **analysis.to_dict(),
    }

"""Deterministic synthetic trace graphs shaped like ``fetcher.trace()`` output.

Used by the bundled sample cases and the offline research benchmark. Addresses
and tx hashes are sha256-derived from names, so they never belong to real people.
"""

from __future__ import annotations

import hashlib
from collections import deque

import networkx as nx

# (tx name, timestamp, from, to, value, asset)
Transfer = tuple[str, int, str, str, str, str]


def addr(name: str) -> str:
    return "0x" + hashlib.sha256(f"chaintrace-sample-addr:{name}".encode()).hexdigest()[:40]


def txh(name: str) -> str:
    return "0x" + hashlib.sha256(f"chaintrace-sample-tx:{name}".encode()).hexdigest()


def build_graph(root: str, transfers: list[Transfer], max_hops: int) -> nx.MultiDiGraph:
    """Mimic fetcher.trace(): BFS hops over outgoing edges, edge hop = fetched node's hop."""
    out: dict[str, list[str]] = {}
    for _, _, f, t, _, _ in transfers:
        out.setdefault(f, []).append(t)
    hop_of = {root: 0}
    q = deque([root])
    while q:
        n = q.popleft()
        if hop_of[n] >= max_hops:
            continue
        for m in sorted(out.get(n, [])):
            if m not in hop_of:
                hop_of[m] = hop_of[n] + 1
                q.append(m)
    # Like the live trace, only addresses below max_hops have their history fetched;
    # addresses at max_hops are leaves, so no node is more than max_hops from the root.
    fetched = {n for n, h in hop_of.items() if h < max_hops}
    g = nx.MultiDiGraph()
    for name, ts, f, t, value, asset in transfers:
        if f not in fetched and t not in fetched:
            continue  # not in any fetched history
        hop = hop_of[f] if f in fetched else hop_of[t]
        g.add_edge(f, t, key=f"{txh(name)}:{asset}", tx_hash=txh(name), timestamp=ts, value=value,
                   asset=asset, hop=hop, is_error=False)
    for n, h in hop_of.items():
        if n in g and h <= max_hops:
            g.nodes[n]["hop"] = h
    return g

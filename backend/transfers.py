"""Transfers and findings: what every detector reads and returns. Kept apart so that a rule can live in its own file."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from typing import Any

import networkx as nx

# Hubs: a non-seed address with at least this many outgoing transfers in its traced history (or
# one that filled its page cap) is high-volume infrastructure: it is not expanded, and findings
# about it are kept as low-severity, low-confidence leads (score effect <= 0.05 x 0.3 each).
HUB_MIN_OUT_TRANSFERS = 300
HUB_CONFIDENCE = 0.3


@dataclass(frozen=True)
class Edge:
    tx_hash: str
    timestamp: int
    from_addr: str
    to_addr: str
    value: Decimal
    asset: str
    hop: int
    to_contract: bool = False

    def evidence(self, role: str = "transfer") -> dict[str, Any]:
        return {"role": role, "tx_hash": self.tx_hash, "timestamp": self.timestamp,
                "from": self.from_addr, "to": self.to_addr, "value": str(self.value),
                "asset": self.asset, "hop": self.hop}


@dataclass
class Finding:
    heuristic_id: str
    severity: str
    confidence: float
    description: str
    hop_depth: int
    evidence: list[dict[str, Any]] = field(default_factory=list)
    subject: str = ""
    continues_beyond_depth: bool = False  # PEELING_CHAIN: last forward lands on an unexpanded boundary address

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def edges_of(graph: nx.MultiDiGraph) -> list[Edge]:
    """Successful transfers in ascending time order; every detector relies on that order."""
    out = [
        Edge(str(d["tx_hash"]), int(d["timestamp"]), str(u), str(v), Decimal(str(d["value"])),
             str(d.get("asset", "ETH")), int(d.get("hop", 0)), bool(d.get("to_contract", False)))
        for u, v, d in graph.edges(data=True)
        if not d.get("is_error", False)  # reverted txs moved no value
    ]
    return sorted(out, key=lambda e: (e.timestamp, e.tx_hash, e.from_addr, e.to_addr, e.asset))


def clean_edges(graph: nx.MultiDiGraph, edges: list[Edge]) -> list[Edge]:
    """``edges`` without two tricks that cost a stranger or a scammer almost nothing. The order stays the same.

    * A token contract can announce a transfer "from" any wallet. If a wallet's own history was read (``checked``), a token
      transfer out of it counts only if the wallet itself sent that transaction. Payments that someone else makes with the
      wallet's permission are therefore not counted.
    * ``to_contract`` only means that data was attached to a payment. An address that was looked at and holds no contract
      code is a wallet, whatever was attached.
    """
    wallets = {n for n, d in graph.nodes(data=True) if d.get("checked")}
    sent: dict[str, set[str]] = {n: set() for n in wallets}
    for e in edges:
        if e.asset == "ETH" and e.from_addr in sent:
            sent[e.from_addr].add(e.tx_hash)
    kept = [e for e in edges if e.asset == "ETH" or e.from_addr not in sent or e.tx_hash in sent[e.from_addr]]
    return [replace(e, to_contract=False) if e.to_contract and e.to_addr in wallets else e for e in kept]


def _node_hop(graph: nx.MultiDiGraph, node: str, fallback: int) -> int:
    h = graph.nodes[node].get("hop") if node in graph else None
    return int(h) if h is not None else fallback


def out_counts(edges: list[Edge]) -> Counter[str]:
    """Outgoing value transfers per address, for ``is_hub``."""
    return Counter(e.from_addr for e in edges if e.value > 0)


def is_hub(graph: nx.MultiDiGraph, node: str, sent: Mapping[str, int] | None = None) -> bool:
    """Page-capped or high-volume address (see HUB_MIN_OUT_TRANSFERS); ``sent`` is ``out_counts(edges)``."""
    if node in graph and graph.nodes[node].get("hub"):
        return True
    return sent is not None and sent.get(node, 0) >= HUB_MIN_OUT_TRANSFERS

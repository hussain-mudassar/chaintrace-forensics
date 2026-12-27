"""What a scammer could cheaply do differently, applied to an already traced graph. No request is made.

Each function returns a changed copy; the original graph is not touched. The first three were fixed before any v4 rule
was written, and the rule authors knew them. The last two were added after the rules and before the final run, because
on development wallets they hurt the new rules most: without them the new version would look harder to evade than it is.

* ``split_sweep``: whatever the wallet paid to its main recipient (per asset) goes to three new wallets instead.
* ``delay``: the wallet waits three more days before each payment, and everyone after it waits as long again.
* ``dust_senders``: 20 strangers each send the wallet 0.00001 ETH, spread over its life.
* ``app_calls``: after everything else, the wallet calls a contract ten times without sending anything.
* ``late_payment``: whoever paid last sends 0.001 ETH again a year later.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal

import networkx as nx

DELAY_S = 3 * 86_400
DUST_SENDERS = 20
DUST = "0.00001"
SPLIT = 3
APP, APP_CALLS = "0x" + "c" * 40, 10
LATE, YEAR_S = "0.001", 365 * 86_400


def _fresh(root: str, tag: str, i: int) -> str:
    return "0x" + hashlib.sha256(f"{root}:{tag}:{i}".encode()).hexdigest()[:40]


def split_sweep(graph: nx.MultiDiGraph, root: str) -> nx.MultiDiGraph:
    g = graph.copy()
    paid: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for _, to, d in g.out_edges(root, data=True):
        if to != root and not d.get("is_error"):
            paid[d["asset"]][to] += Decimal(d["value"])
    mules = [_fresh(root, "mule", i) for i in range(SPLIT)]
    for asset, by in paid.items():
        top = min(by, key=lambda a: (-by[a], a))
        for _, to, key, d in list(g.out_edges(root, keys=True, data=True)):
            if to == top and d["asset"] == asset and Decimal(d["value"]) > 0:
                g.remove_edge(root, to, key)
                for i, mule in enumerate(mules):
                    g.add_edge(root, mule, key=f"{key}:{i}", **{
                        **d, "value": str(Decimal(d["value"]) / SPLIT), "timestamp": d["timestamp"] + 60 * i,
                        "tx_hash": "0x" + hashlib.sha256(f"{d['tx_hash']}:{i}".encode()).hexdigest(),
                        "to_contract": False})
    for mule in mules:
        if mule in g:
            g.nodes[mule].update(hop=1, hub=False, contract=False, checked=True)
    return g


def delay(graph: nx.MultiDiGraph, root: str) -> nx.MultiDiGraph:
    g = graph.copy()
    for frm, to, d in g.edges(data=True):
        if frm == root:
            d["timestamp"] += DELAY_S
        elif to != root:
            d["timestamp"] += 2 * DELAY_S
    return g


def dust_senders(graph: nx.MultiDiGraph, root: str) -> nx.MultiDiGraph:
    g = graph.copy()
    times = [d["timestamp"] for _, _, d in g.in_edges(root, data=True)]
    if not times:
        return g
    first, last = min(times), max(d["timestamp"] for u, v, d in g.edges(data=True) if root in (u, v))
    for i in range(DUST_SENDERS):
        a = _fresh(root, "dust", i)
        g.add_edge(a, root, key=f"dust:{i}", tx_hash="0x" + hashlib.sha256(f"{root}:{i}".encode()).hexdigest(),
                   timestamp=first + (last - first) * i // DUST_SENDERS, value=DUST, asset="ETH", hop=0,
                   is_error=False, to_contract=False)
        g.nodes[a].update(checked=False)
    return g


def app_calls(graph: nx.MultiDiGraph, root: str) -> nx.MultiDiGraph:
    g = graph.copy()
    last = max((d["timestamp"] for *_, d in g.edges(data=True)), default=0)
    for i in range(APP_CALLS):
        g.add_edge(root, APP, key=f"call{i}", tx_hash=f"0xcall{i}", timestamp=last + i, value="0", asset="ETH", hop=0,
                   is_error=False, to_contract=True)
    return g


def late_payment(graph: nx.MultiDiGraph, root: str) -> nx.MultiDiGraph:
    g = graph.copy()
    paid = [(d["timestamp"], u) for u, _, d in g.in_edges(root, data=True)]
    if paid:
        when, who = max(paid)
        g.add_edge(who, root, key="late", tx_hash="0xlate", timestamp=when + YEAR_S, value=LATE, asset="ETH", hop=0,
                   is_error=False, to_contract=False)
    return g


EVASIONS: dict[str, Callable[[nx.MultiDiGraph, str], nx.MultiDiGraph]] = {
    "split_sweep": split_sweep, "delay": delay, "dust_senders": dust_senders,
    "ten_app_calls": app_calls, "late_payment": late_payment}

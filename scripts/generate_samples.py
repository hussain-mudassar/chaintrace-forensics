"""Regenerate the bundled sample cases in data/samples/.

    python scripts/generate_samples.py

The cases are SYNTHETIC: wallet addresses and tx hashes are derived
deterministically from names (sha256), so they do not belong to real people.
Exit entities (Tornado Cash pools, Across SpokePool) use the verified addresses
from data/entities/known_entities.json so entity attribution runs for real.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import deque
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.entities import load_default_registry  # noqa: E402
from backend.report import build_case  # noqa: E402

TORNADO_1 = "0x47ce0c6ed5b0ce3d3a51fdb1c52dc66a7c3c2936"
TORNADO_01 = "0x12d66f87a04a9e220743712ce6d9bb1b5616b8fc"
TORNADO_10 = "0x910cbd523d972eb0a6f4cae4618ad62622b39dbf"
ACROSS_SPOKE = "0x5c7bcd6e7de5423a257d81b442095a1a6ced35c5"


def addr(name: str) -> str:
    return "0x" + hashlib.sha256(f"chaintrace-sample-addr:{name}".encode()).hexdigest()[:40]


def txh(name: str) -> str:
    return "0x" + hashlib.sha256(f"chaintrace-sample-tx:{name}".encode()).hexdigest()


Transfer = tuple[str, int, str, str, str, str]  # (tx name, ts, from, to, value, asset)


def build_graph(root: str, transfers: list[Transfer], max_hops: int) -> nx.MultiDiGraph:
    """Mimic fetcher.trace(): BFS hops over outgoing edges, edge hop = expanding node's hop."""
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
    g = nx.MultiDiGraph()
    for name, ts, f, t, value, asset in transfers:
        hop = hop_of.get(f, hop_of.get(t, 0))
        if f in hop_of and hop_of[f] > max_hops:
            continue
        g.add_edge(f, t, key=f"{txh(name)}:{asset}", tx_hash=txh(name), timestamp=ts, value=value,
                   asset=asset, hop=hop, is_error=False)
    for n, h in hop_of.items():
        if n in g and h <= max_hops:
            g.nodes[n]["hop"] = h
    return g


def case_drain() -> tuple[str, list[Transfer], int, dict[str, str]]:
    t0 = 1_717_400_000  # 2024-06-03
    v, d = addr("c1-victim"), addr("c1-drainer")
    fee, m1, m2, m3 = addr("c1-fee"), addr("c1-mule1"), addr("c1-mule2"), addr("c1-mule3")
    funder = addr("c1-victim-funder")
    tx: list[Transfer] = [
        ("c1-fund", t0 - 86_400 * 40, funder, v, "6.4", "ETH"),
        ("c1-usdt-in", t0 - 86_400 * 12, funder, v, "12500", "USDT"),
        # victim signs a malicious "claim" + prior unlimited approval: drainer pulls tokens and ETH
        ("c1-pull-usdt", t0, v, d, "12500", "USDT"),
        ("c1-claim-eth", t0 + 24, v, d, "6.1", "ETH"),
        # drainer splits within 6 minutes: operator fee + three mule wallets
        ("c1-split-fee", t0 + 95, d, fee, "1.22", "ETH"),
        ("c1-split-m1", t0 + 140, d, m1, "1.6", "ETH"),
        ("c1-split-m2", t0 + 210, d, m2, "1.6", "ETH"),
        ("c1-split-m3", t0 + 300, d, m3, "1.6", "ETH"),
        ("c1-usdt-m1", t0 + 360, d, m1, "12500", "USDT"),
        # mules enter Tornado Cash
        ("c1-tc-m1", t0 + 1_900, m1, TORNADO_1, "1", "ETH"),
        ("c1-tc-m1b", t0 + 2_050, m1, TORNADO_01, "0.5", "ETH"),
        ("c1-tc-m2", t0 + 2_600, m2, TORNADO_1, "1", "ETH"),
        ("c1-tc-m3", t0 + 3_400, m3, TORNADO_1, "1", "ETH"),
    ]
    meta = {"title": "Case 1: Approval drain -> Tornado Cash exit",
            "description": "Victim signs a malicious approval/claim; drainer pulls USDT and ETH, "
                           "splits to a fee wallet and three mules within 5 minutes, and the mules "
                           "deposit into Tornado Cash pools."}
    return v, tx, 3, meta


def case_peel() -> tuple[str, list[Transfer], int, dict[str, str]]:
    t0 = 1_719_800_000  # 2024-07-01
    v = addr("c2-compromised")
    p1, p2, p3 = addr("c2-peel1"), addr("c2-peel2"), addr("c2-peel3")
    s1, s2, s3 = addr("c2-side1"), addr("c2-side2"), addr("c2-side3")
    tx: list[Transfer] = [
        ("c2-fund", t0 - 86_400 * 200, addr("c2-employer"), v, "52", "ETH"),
        ("c2-sweep", t0, v, p1, "50", "ETH"),
        ("c2-p1-fwd", t0 + 5_400, p1, p2, "45", "ETH"),      # 90.0%
        ("c2-p1-peel", t0 + 5_460, p1, s1, "4.9", "ETH"),
        ("c2-p2-fwd", t0 + 13_000, p2, p3, "42", "ETH"),     # 93.3%
        ("c2-p2-peel", t0 + 13_100, p2, s2, "2.9", "ETH"),
        ("c2-p3-fwd", t0 + 21_600, p3, ACROSS_SPOKE, "39", "ETH"),  # 92.9% into the bridge
        ("c2-p3-peel", t0 + 21_700, p3, s3, "2.9", "ETH"),
    ]
    meta = {"title": "Case 2: Multi-hop peeling chain -> cross-chain bridge",
            "description": "A leaked-key wallet is swept, then the funds are walked through three fresh "
                           "wallets that each forward ~90% and peel off the rest, ending in the Across "
                           "bridge."}
    return v, tx, 3, meta


def case_benign() -> tuple[str, list[Transfer], int, dict[str, str]]:
    t0 = 1_704_100_000  # 2024-01-01
    w, ex = addr("c3-wallet"), addr("c3-exchange-withdrawals")
    rent, shop, friend, dex = addr("c3-landlord"), addr("c3-shop"), addr("c3-friend"), addr("c3-dex-router")
    day = 86_400
    tx: list[Transfer] = [
        ("c3-in1", t0, ex, w, "2.5", "ETH"),
        ("c3-rent1", t0 + 3 * day, w, rent, "0.8", "ETH"),
        ("c3-shop1", t0 + 9 * day, w, shop, "0.05", "ETH"),
        ("c3-in2", t0 + 31 * day, ex, w, "2.5", "ETH"),
        ("c3-rent2", t0 + 34 * day, w, rent, "0.8", "ETH"),
        ("c3-friend1", t0 + 40 * day, w, friend, "0.3", "ETH"),
        ("c3-swap", t0 + 45 * day, w, dex, "1", "ETH"),
        ("c3-usdc-back", t0 + 45 * day + 12, dex, w, "3100", "USDC"),
        ("c3-in3", t0 + 62 * day, ex, w, "2.5", "ETH"),
        ("c3-rent3", t0 + 65 * day, w, rent, "0.8", "ETH"),
        ("c3-friend-back", t0 + 70 * day, friend, w, "0.3", "ETH"),
    ]
    meta = {"title": "Case 3: Benign wallet (control)",
            "description": "Ordinary wallet: monthly exchange withdrawals, rent, shopping and one DEX "
                           "swap, spread over two months. Expected to raise no findings."}
    return w, tx, 2, meta


def main() -> int:
    registry = load_default_registry(ROOT / "data" / "entities")
    out_dir = ROOT / "data" / "samples"
    out_dir.mkdir(parents=True, exist_ok=True)
    for stem, fn in (("case1_approval_drain_tornado", case_drain),
                     ("case2_peeling_chain_bridge", case_peel),
                     ("case3_benign_control", case_benign)):
        root, transfers, hops, meta = fn()
        graph = build_graph(root, transfers, hops)
        case = build_case(graph, root, hops, registry, meta={**meta, "synthetic": True})
        (out_dir / f"{stem}.json").write_text(json.dumps(case, indent=2, sort_keys=True) + "\n")
        kinds = sorted({f["heuristic_id"] for f in case["findings"]})
        print(f"{stem}: risk {case['risk_score']}, findings {kinds}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Regenerate the bundled sample cases in data/samples/.

    python scripts/generate_samples.py

The cases are SYNTHETIC: wallet addresses and tx hashes are derived
deterministically from names (sha256), so they do not belong to real people.
Exit entities (Tornado Cash pools, Across SpokePool) use the verified addresses
from data/entities/known_entities.json so entity attribution runs for real.
"""

from __future__ import annotations

import json
import sys
from collections import deque
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.entities import EntityRegistry  # noqa: E402
from backend.report import build_case  # noqa: E402
from backend.synthetic import Transfer, addr, build_graph  # noqa: E402

TORNADO_1 = "0x47ce0c6ed5b0ce3d3a51fdb1c52dc66a7c3c2936"
TORNADO_01 = "0x12d66f87a04a9e220743712ce6d9bb1b5616b8fc"
TORNADO_10 = "0x910cbd523d972eb0a6f4cae4618ad62622b39dbf"
ACROSS_SPOKE = "0x5c7bcd6e7de5423a257d81b442095a1a6ced35c5"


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
        # within 7 minutes the drainer splits the ETH: operator fee, two mule wallets and two
        # direct Tornado Cash deposits; the USDT goes to a mule
        ("c1-split-fee", t0 + 95, d, fee, "1.22", "ETH"),
        ("c1-split-m1", t0 + 140, d, m1, "1.6", "ETH"),
        ("c1-split-m2", t0 + 210, d, m2, "1.6", "ETH"),
        ("c1-tc-1", t0 + 300, d, TORNADO_1, "1", "ETH"),
        ("c1-usdt-m1", t0 + 360, d, m1, "12500", "USDT"),
        ("c1-tc-01", t0 + 420, d, TORNADO_01, "0.5", "ETH"),
        # beyond the 2-hop trace (never fetched): the mules move on later
        ("c1-m1-on", t0 + 1_900, m1, m3, "1.5", "ETH"),
        ("c1-m2-tc", t0 + 2_600, m2, TORNADO_10, "1.5", "ETH"),
    ]
    meta = {"title": "Case 1: Approval drain -> Tornado Cash exit",
            "description": "Victim signs a malicious approval/claim; the drainer (hop 1) pulls USDT "
                           "and ETH, then within 7 minutes splits it to a fee wallet, two mules and "
                           "two Tornado Cash deposits (hop 2)."}
    return v, tx, 2, meta


def case_peel() -> tuple[str, list[Transfer], int, dict[str, str]]:
    t0 = 1_719_800_000  # 2024-07-01
    v = addr("c2-compromised")
    p1 = addr("c2-peel1")
    s0, s1 = addr("c2-side0"), addr("c2-side1")
    tx: list[Transfer] = [
        ("c2-fund", t0 - 86_400 * 200, addr("c2-employer"), v, "52", "ETH"),
        ("c2-sweep", t0, v, p1, "45", "ETH"),                 # 86.5% forwarded to a fresh wallet
        ("c2-v-peel", t0 + 60, v, s0, "4.9", "ETH"),
        ("c2-p1-fwd", t0 + 5_400, p1, ACROSS_SPOKE, "40.5", "ETH"),  # 90.0% into the bridge
        ("c2-p1-peel", t0 + 5_460, p1, s1, "4.4", "ETH"),
    ]
    meta = {"title": "Case 2: Peeling chain -> cross-chain bridge",
            "description": "A leaked-key wallet forwards ~87% of its balance to a fresh wallet and peels "
                           "off the rest; that wallet (hop 1) forwards 90% into the Across bridge "
                           "(hop 2) and peels again."}
    return v, tx, 2, meta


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
    # Only the committed seed labels, so downloaded darklists can't change the output.
    registry = EntityRegistry()
    registry.load_json(ROOT / "data" / "entities" / "known_entities.json")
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

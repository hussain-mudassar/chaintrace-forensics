"""Draw quiet ordinary wallets for TUNING only, to stress-test new rules. Needs an Etherscan key.

    python -m research.sample_quiet_controls --lists DIR

The controls in ``splits.json`` are senders of the first transaction of a block, so nearly all are very active.
A rule that fires on quiet wallets could look safe there and still flag ordinary people. This draws the other
kind: from a random transaction of a random block (4M to 21M), the sender in one half and the recipient in the
other (recipients include exchange deposit addresses). Kept if it has no contract code, sent 1 to 100
transactions, and is on no darklist, in no label file, in no split and in no held-out file.

This is a check for false alarms. It is never part of the held-out test or of a published result by itself.
"""
from __future__ import annotations

import argparse
import json
import os
import random
from pathlib import Path

import httpx

from backend.fetcher import is_address
from research.make_heldout import HELDOUT_PATH, ROOT, verified_list_hashes
from research.sample_heldout_controls import CONTROLS_PATH, forbidden_addresses, make_call

SEED = 20261231
LOW, HIGH = 4_000_000, 21_000_000
MAX_SENT = 100
OUT = ROOT / "research" / "quiet_controls_tune.json"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lists", type=Path, required=True)
    p.add_argument("--n", type=int, default=50, help="wallets per half")
    p.add_argument("--rate", type=float, default=2.5)
    a = p.parse_args(argv)
    key = os.environ.get("ETHERSCAN_API_KEY", "")
    if not key:
        raise SystemExit("ETHERSCAN_API_KEY is not set")
    if OUT.exists():
        raise SystemExit(f"{OUT.name} already exists")
    verified_list_hashes(ROOT, a.lists)
    banned = forbidden_addresses(ROOT, a.lists, HELDOUT_PATH)
    held = json.loads(CONTROLS_PATH.read_text(encoding="utf-8"))
    banned |= {x["address"].lower() for era in held["eras"].values() for x in era["control"] + era["reserve"]}
    rng = random.Random(SEED)  # nosec B311
    kept: dict[str, list[str]] = {"from": [], "to": []}
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        call = make_call(client, key, a.rate)

        def hex_of(action: str, address: str) -> str:
            return str(call({"module": "proxy", "action": action, "address": address, "tag": "latest"})["result"])

        while min(len(v) for v in kept.values()) < a.n:
            side = "from" if len(kept["from"]) <= len(kept["to"]) else "to"
            block, pick = rng.randint(LOW, HIGH), rng.random()
            txs = call({"module": "proxy", "action": "eth_getBlockByNumber", "tag": hex(block),
                        "boolean": "true"})["result"]["transactions"]
            if not txs:
                continue
            address = str(txs[int(pick * len(txs))].get(side) or "").lower()
            if not is_address(address) or address in banned or address in kept["from"] + kept["to"]:
                continue
            if not 1 <= int(hex_of("eth_getTransactionCount", address), 16) <= MAX_SENT:
                continue
            if hex_of("eth_getCode", address) != "0x":
                continue
            kept[side].append(address)
    OUT.write_text(json.dumps({"purpose": "tuning only: false-alarm check on quiet wallets", "seed": SEED,
                               "blocks": [LOW, HIGH], "max_sent": MAX_SENT, "sender": kept["from"],
                               "recipient": kept["to"]}, indent=1) + "\n", encoding="utf-8")
    print({k: len(v) for k, v in kept.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

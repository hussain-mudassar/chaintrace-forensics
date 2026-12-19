"""Reproducibly sample control addresses for the live benchmark (criteria in research/CONTROLS.md).

For N block numbers drawn with a fixed seed from [LOW, HIGH], take the sender of the block's first
transaction and keep it only if it is an EOA (no code), has sent fewer than MAX_NONCE transactions,
is not in the entity registry (data/entities/, incl. darklists) and is not already chosen.
Every kept address is written with its block number and transaction hash so anyone can re-check it.

Limitation: Etherscan name tags are not exposed by the free API, so criterion 2 is enforced only
through the local registry and the nonce cap (exchange/router hot wallets send far more than 5,000 txs).

    python -m research.sample_controls --n 100 --seed 20261219 --out research/control_addresses.txt
    python -m research.sample_controls --n 160 --seed 20261220 --append   # second batch, same filters

With ``--append`` the existing file is kept as is, its addresses count as already chosen (so a
second seed never duplicates them), and the new seed's lines are added as a new section.
"""
from __future__ import annotations

import argparse
import os
import random
import time
from pathlib import Path

import httpx

from backend.entities import load_default_registry
from backend.fetcher import is_address, redact

API = "https://api.etherscan.io/v2/api"
LOW, HIGH = 19_000_000, 21_000_000  # Jan 2024 – Oct 2024
MAX_NONCE = 5000


def _proxy(client: httpx.Client, key: str, action: str, **params: str) -> object:
    for attempt in range(5):
        r = client.get(API, params={"chainid": "1", "module": "proxy", "action": action, "apikey": key, **params})
        body = r.json()
        res = body.get("result")
        if isinstance(res, str) and "rate limit" in res.lower():
            time.sleep(1.0 + attempt)
            continue
        return res
    raise RuntimeError(f"rate limited on {action}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=60, help="blocks to sample")
    p.add_argument("--seed", type=int, default=20261219)
    p.add_argument("--out", type=Path, default=Path("research/control_addresses.txt"))
    p.add_argument("--append", action="store_true", help="keep the existing file and add a new seeded batch")
    a = p.parse_args()
    key = os.environ.get("ETHERSCAN_API_KEY", "")
    if not key:
        raise SystemExit("ETHERSCAN_API_KEY is not set")
    registry = load_default_registry()
    blocks = sorted(random.Random(a.seed).sample(range(LOW, HIGH + 1), a.n))  # nosec B311
    kept: list[str] = []
    previous = ""
    if a.append and a.out.exists():
        previous = a.out.read_text(encoding="utf-8").rstrip("\n") + "\n\n"
        for line in previous.splitlines():
            addr = line.split("#", 1)[0].strip().lower()
            if is_address(addr):
                kept.append(addr)
    already = len(kept)
    lines = [f"# Sampled by research/sample_controls.py --n {a.n} --seed {a.seed}",
             f"# Blocks drawn uniformly from [{LOW}, {HIGH}]; sender of each block's first tx; kept if",
             f"# EOA (no code), nonce < {MAX_NONCE}, not in data/entities/ registry, not a duplicate.",
             "# No claim is made about who owns any address."]
    with httpx.Client(timeout=30, follow_redirects=False) as c:
        for b in blocks:
            try:
                blk = _proxy(c, key, "eth_getBlockByNumber", tag=hex(b), boolean="true")
                txs = blk.get("transactions") if isinstance(blk, dict) else None
                if not txs:
                    lines.append(f"# block {b}: skipped (no transactions)")
                    continue
                tx = txs[0]
                sender = str(tx.get("from", "")).lower()
                why = None
                if not is_address(sender):
                    why = "bad sender"
                elif sender in kept:
                    why = "duplicate"
                elif registry.lookup(sender) is not None:
                    why = "in registry"
                else:
                    code = _proxy(c, key, "eth_getCode", address=sender, tag="latest")
                    if code not in ("0x", "0x0", None, ""):
                        why = "has code"
                    else:
                        nonce = int(str(_proxy(c, key, "eth_getTransactionCount", address=sender, tag="latest")), 16)
                        if nonce >= MAX_NONCE:
                            why = f"nonce {nonce} >= {MAX_NONCE}"
                if why:
                    lines.append(f"# block {b}: {sender} skipped ({why})")
                else:
                    kept.append(sender)
                    lines.append(f"{sender}  # block {b} tx {tx.get('hash')}")
            except Exception as exc:  # noqa: BLE001
                lines.append(f"# block {b}: error ({redact(str(exc), key)[:120]})")
            time.sleep(0.3)
    a.out.write_text(previous + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"kept {len(kept) - already} of {len(blocks)} sampled blocks ({len(kept)} in file) -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

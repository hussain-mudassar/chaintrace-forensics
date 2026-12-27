"""Lock the two listed halves of the final test. Prints counts and SHA-256 only, never an address.

    python -m research.draw_locked mew_forta      # research/locked/listed.json, 400 wallets
    python -m research.draw_locked scamsniffer    # research/locked/scamsniffer.json, 400 wallets

* Frame: the pinned MEW and Forta lists (contracts included, as in every earlier test), or the pinned ScamSniffer
  list without contracts. No wallet used before, none on more than one side, one per named campaign.
* A wallet is skipped if it, its first payer or its main recipient is also a payer, recipient or wallet of the
  development data, or of a wallet already locked, unless that address is a service (research/wallet_facts.py).
  So one scam campaign is never in both development and test, as far as these two links can show.
* Wallets without any transaction stay in. Nothing is dropped for being hard.
* The ScamSniffer list is GPL-3.0. The locked file holds positions in the pinned file, not its addresses.

The order is random with a seed made from the list hashes, so it could not be chosen. No score is computed.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

from research.dev_wallets import load_dev
from research.draw_dev_listed import fresh_campaigns
from research.live import ROOT, clean_registry, live_fetcher
from research.make_heldout import LISTS, load, used_addresses, verified_list_hashes
from research.sample_fair_controls import SCAMSNIFFER, dev_reference, is_service
from research.wallet_facts import Facts, read_facts

VERSION = "chaintrace-locked-v4"
LOCKED = ROOT / "research" / "locked"
CACHE = ROOT / "data" / "locked" / "sampling.db"
SCAMSNIFFER_COMMIT = "350c6436a6e9006134de034436ef4ea8d235736f"
OUT = {"mew_forta": LOCKED / "listed.json", "scamsniffer": LOCKED / "scamsniffer.json"}
BATCH = 24


def scamsniffer_order(lists: Path, banned: set[str]) -> tuple[list[str], dict[str, int], str]:
    raw = (lists / SCAMSNIFFER).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    listed = [a.lower() for a in json.loads(raw)]
    position = {a: i for i, a in reversed(list(enumerate(listed)))}
    order = sorted(set(listed) - banned)
    random.Random(hashlib.sha256(f"{VERSION}|{sha}".encode()).hexdigest()).shuffle(order)  # nosec B311
    return order, position, sha


async def draw(which: str, lists: Path, n: int) -> dict[str, Any]:
    out = OUT[which]
    if out.exists():
        raise SystemExit(f"{out.name} already exists; the test is locked")
    used = used_addresses(ROOT) | {w.address for w in load_dev()}
    shas = verified_list_hashes(ROOT, lists)
    position: dict[str, int] = {}
    if which == "mew_forta":
        order = fresh_campaigns(lists, used, "|".join([VERSION, *(shas[x] for x in LISTS)]))
    else:
        order, position, sha = scamsniffer_order(lists, used | set(load(lists)[0]))
        shas = {SCAMSNIFFER: sha}
    _, links = await dev_reference()
    registry = clean_registry()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    LOCKED.mkdir(parents=True, exist_ok=True)
    async with live_fetcher(CACHE) as f:
        if which == "scamsniffer":  # also apart from the first locked test
            for a in json.loads(OUT["mew_forta"].read_text(encoding="utf-8"))["listed"]:
                x = await read_facts(f, a)
                links |= {a, *(y for y in (x.funder, x.collector) if y)}
        picked: list[str] = []
        verdicts: Counter[str] = Counter()
        gate = asyncio.Semaphore(12)

        async def look(a: str) -> tuple[Facts, bool]:
            async with gate:
                return await read_facts(f, a), which == "scamsniffer" and await f.is_contract(a)

        for i in range(0, len(order), BATCH):
            batch = order[i:i + BATCH]
            for a, (x, contract) in zip(batch, await asyncio.gather(*(look(a) for a in batch))):
                if len(picked) == n:
                    break
                if contract:
                    verdicts["contract"] += 1
                    continue
                mine = {a, *(y for y in (x.funder, x.collector) if y)}
                if any([not await is_service(f, y, registry) or y == a for y in sorted(mine & links)]):
                    verdicts["linked to a used wallet"] += 1
                    continue
                verdicts["kept"] += 1
                picked.append(a)
                links |= mine
            print(f"{which}: {len(picked)}/{n} requests {f.api_calls}", flush=True)
            if len(picked) == n:
                break
    if len(picked) < n:
        raise SystemExit("the list is too small")
    body: dict[str, Any] = {"version": VERSION, "list_sha256": shas, "verdicts": dict(sorted(verdicts.items()))}
    if which == "mew_forta":
        body["listed"] = picked
    else:
        body |= {"source": "github.com/scamsniffer/scam-database blacklist/address.json, GPL-3.0",
                 "commit": SCAMSNIFFER_COMMIT, "positions": [position[a] for a in picked]}
    payload = (json.dumps(body, indent=1) + "\n").encode()
    with out.open("xb") as fh:
        fh.write(payload)
    return {"kept": len(picked), "verdicts": body["verdicts"], "sha256": hashlib.sha256(payload).hexdigest()}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("which", choices=sorted(OUT))
    p.add_argument("--lists", type=Path, default=ROOT / "data" / "lists")
    p.add_argument("--n", type=int, default=400)
    a = p.parse_args(argv)
    print(json.dumps(asyncio.run(draw(a.which, a.lists, a.n))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

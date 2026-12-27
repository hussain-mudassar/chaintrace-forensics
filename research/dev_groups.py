"""Development wallets that belong to one campaign, so that cross-validation keeps them in one fold.

    python -m research.dev_groups      # research/dev_groups_v4.json; asks Etherscan only about shared addresses

Two wallets are linked if they share their first payer or main recipient, or if one is the other's, unless that
address is a service (research/wallet_facts.py). A development wallet always counts as a link, whatever it is.
"""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from pathlib import Path

from research.dev_wallets import ROOT, load_dev
from research.live import DEV_CACHE, clean_registry, live_fetcher
from research.sample_fair_controls import is_service
from research.wallet_facts import read_facts

GROUPS = ROOT / "research" / "dev_groups_v4.json"


def connected(links: dict[str, set[str]]) -> dict[str, int]:
    """Group number of each wallet; wallets that share any address in ``links`` get the same number."""
    parent = {w: w for w in links}

    def top(w: str) -> str:
        while parent[w] != w:
            parent[w] = parent[parent[w]]
            w = parent[w]
        return w

    owner: dict[str, str] = {}
    for w in sorted(links):
        for a in sorted(links[w] | {w}):
            parent[top(w)] = top(owner.setdefault(a, w))
    number: dict[str, int] = {}
    return {w: number.setdefault(top(w), len(number)) for w in sorted(links)}


async def find() -> dict[str, int]:
    wallets = {w.address for w in load_dev()}
    registry = clean_registry()
    async with live_fetcher(DEV_CACHE) as f:
        links: dict[str, set[str]] = {}
        users: dict[str, int] = defaultdict(int)
        for a in sorted(wallets):
            x = await read_facts(f, a)
            links[a] = {y for y in (x.funder, x.collector) if y}
            for y in links[a]:
                users[y] += 1
        shared = {y for y, n in users.items() if n > 1 and y not in wallets}
        service = {y for y in sorted(shared) if await is_service(f, y, registry)}
        print(f"{len(shared)} shared addresses, {len(service)} are services, requests {f.api_calls}")
        kept = (shared - service) | wallets
    return connected({a: y & kept for a, y in links.items()})


def load_groups(path: Path = GROUPS) -> dict[str, int]:
    return {a: int(g) for a, g in json.loads(path.read_text(encoding="utf-8")).items()}


def main() -> int:
    groups = asyncio.run(find())
    GROUPS.write_text(json.dumps(groups, indent=0, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(groups)} wallets in {len(set(groups.values()))} groups")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

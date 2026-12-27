"""Draw extra listed wallets for DEVELOPMENT from the pinned MEW and Forta lists. Offline; prints counts only.

    python -m research.draw_dev_listed --lists data/lists

At most one wallet per named campaign, and none sharing a campaign with a wallet used before, so that the locked
test can still be drawn from campaigns nobody has looked at. The seed comes from the hashes of the lists.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from research.dev_wallets import LISTED_V4, load_dev
from research.make_heldout import LISTS, ROOT, cluster, load, used_addresses, verified_list_hashes

VERSION = "chaintrace-dev-listed-v4"


def fresh_campaigns(lists: Path, used: set[str], salt: str) -> list[str]:
    """One random address per named campaign that no address in ``used`` belongs to, in random order."""
    keys, _, _ = load(lists)
    root = cluster(keys)
    taken = {root[a] for a in used if a in root}
    order = sorted(a for a in keys if a not in used and root[a] not in taken)
    random.Random(hashlib.sha256(salt.encode()).hexdigest()).shuffle(order)  # nosec B311
    out: list[str] = []
    for a in order:
        if root[a] not in taken:
            taken.add(root[a])
            out.append(a)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lists", type=Path, required=True)
    p.add_argument("--n", type=int, default=300)
    a = p.parse_args(argv)
    if LISTED_V4.exists():
        raise SystemExit(f"{LISTED_V4.name} already exists")
    shas = verified_list_hashes(ROOT, a.lists)
    used = used_addresses(ROOT) | {w.address for w in load_dev()}
    salt = "|".join([VERSION, *(shas[n] for n in LISTS)])
    picked = fresh_campaigns(a.lists, used, salt)
    LISTED_V4.write_text(json.dumps({"version": VERSION, "purpose": "development only", "list_sha256": shas,
                                     "listed": picked[:a.n]}, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"drawn": len(picked[:a.n]), "campaigns_left_for_the_locked_test": len(picked) - a.n}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

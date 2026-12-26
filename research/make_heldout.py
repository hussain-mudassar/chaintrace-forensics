"""Freeze the darklisted half of the third held-out test set. Prints counts and a SHA-256 only.

    python -m research.make_heldout --lists DIR                  # writes research/heldout_v3.json
    python -m research.make_heldout --lists DIR --out OTHER      # rebuild elsewhere to check the hash

DIR holds the two darklist files, which are git-ignored and must match the SHA-256 in research/splits.json.

* Frame: every address on the two pinned lists (SHA-256 must equal research/splits.json), contracts
  included, i.e. the same population the published recall was measured on.
* Removed: every address in earlier splits, runs, control files and samples, and every address that
  shares a named campaign with one of them (MEW comment, domain in a comment, forta tag family).
* At most one address per named campaign. "Fake_Phishing<n>" tags and blank comments name no campaign.
* The seed is derived from the list hashes, so it cannot be shopped for.
* --out holds the primary sample then an ordered reserve; it is refused if it already exists.
Offline: this script never makes a request and never looks at what an address did. It never prints an
address, and neither should anyone else before the one run (research/HELDOUT.md).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HELDOUT_PATH = ROOT / "research" / "heldout_v3.json"
LISTS = ("forta_phishing_scams.csv", "mew_addresses-darklist.json")
ADDR = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")  # the lookahead skips transaction hashes
DOMAIN = re.compile(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b")
# Every file that named a wallet before this set was drawn. Fixed names, not globs, so later results
# cannot change what the script produces.
USED = ("research/splits.json", "research/control_addresses.txt",
        "research/results/live_metrics.json", "research/results/live_metrics_v2.json",
        "research/results/live_tune_v2.json", "research/results/live_v1heur_test.json",
        "data/samples/real_1_0059b14e.json", "data/samples/real_2_008f3db1.json",
        "data/samples/real_3_00e01a64.json", "data/entities/known_entities.json")
VERSION = "chaintrace-heldout-v1"


def campaign_keys(comment: str, tag: str) -> set[str]:
    keys: set[str] = set()
    c = " ".join(comment.lower().split())
    if c:
        keys.add("comment:" + c)
        keys |= {"domain:" + d.removeprefix("www.") for d in DOMAIN.findall(c)}
    family = " ".join(re.sub(r"[\s#]*\d+$", "", tag.strip().lower()).split())
    if family and family != "fake_phishing":
        keys.add("tag:" + family)
    return keys


def load(lists: Path) -> tuple[dict[str, set[str]], dict[str, set[str]], set[str]]:
    """address -> campaign keys, address -> source lists, addresses flagged as contracts."""
    keys: dict[str, set[str]] = {}
    src: dict[str, set[str]] = {}
    contracts: set[str] = set()
    for e in json.loads((lists / LISTS[1]).read_text(encoding="utf-8")):
        a = e["address"].strip().lower()
        keys.setdefault(a, set()).update(campaign_keys(e.get("comment") or "", ""))
        src.setdefault(a, set()).add("mew")
    with (lists / LISTS[0]).open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            a = r["address"].strip().lower()
            keys.setdefault(a, set()).update(campaign_keys("", r.get("etherscan_tag") or ""))
            src.setdefault(a, set()).add("forta")
            if r.get("is_contract") == "True":
                contracts.add(a)
    return keys, src, contracts


def cluster(keys: dict[str, set[str]]) -> dict[str, str]:
    """Union-find over shared campaign keys; an address with no key is its own cluster."""
    parent = {a: a for a in keys}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first: dict[str, str] = {}
    for a in sorted(keys):
        for k in sorted(keys[a]):
            r1, r2 = find(a), find(first.setdefault(k, a))
            if r1 != r2:
                parent[max(r1, r2)] = min(r1, r2)
    return {a: find(a) for a in keys}


def used_addresses(repo: Path) -> set[str]:
    """Every address in an earlier split, run, control file, sample or label file."""
    return {x.lower() for f in USED for x in ADDR.findall((repo / f).read_text(encoding="utf-8"))}


def verified_list_hashes(repo: Path, lists: Path) -> dict[str, str]:
    """SHA-256 of both darklists; stops unless they are the versions pinned in research/splits.json."""
    pinned = json.loads((repo / "research/splits.json").read_text(encoding="utf-8"))["entity_list_sha256"]
    shas = {n: hashlib.sha256((lists / n).read_bytes()).hexdigest() for n in LISTS}
    for n in LISTS:
        if shas[n] != pinned[n]:
            raise SystemExit(f"{n} differs from the version pinned in splits.json")
    return shas


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", type=Path, default=ROOT)
    p.add_argument("--lists", type=Path, required=True)
    p.add_argument("--out", type=Path, default=HELDOUT_PATH)
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--reserve", type=int, default=100)
    a = p.parse_args(argv)

    shas = verified_list_hashes(a.repo, a.lists)
    splits: dict[str, Any] = json.loads((a.repo / "research/splits.json").read_text(encoding="utf-8"))
    keys, src, contracts = load(a.lists)
    root = cluster(keys)
    used = used_addresses(a.repo)
    tune = set(splits["tune"]["drainer"])
    unused = sorted(x for x in keys if x not in used)
    used_roots = {root[x] for x in used if x in keys}
    frame = [x for x in unused if root[x] not in used_roots]
    near_tune = sum(root[x] in {root[t] for t in tune} for x in unused)
    tune_linked = sum(any(root[x] == root[t] for x in unused) for t in tune)

    seed = hashlib.sha256("|".join([VERSION, *(shas[n] for n in LISTS)]).encode()).hexdigest()
    rng = random.Random(seed)  # nosec B311 - reproducible sample, not security
    order = list(frame)
    rng.shuffle(order)
    picked: list[str] = []
    seen: set[str] = set()
    for x in order:
        if root[x] not in seen:
            seen.add(root[x])
            picked.append(x)
    n_clusters = len(picked)
    if n_clusters < a.n + a.reserve:
        raise SystemExit("frame too small")
    primary, reserve = picked[:a.n], picked[a.n:a.n + a.reserve]
    if set(picked[:a.n + a.reserve]) & used:
        raise SystemExit("internal error: overlap with used addresses")

    payload = json.dumps({"version": VERSION, "seed": seed, "list_sha256": shas,
                          "drainer": primary, "reserve": reserve}, indent=1).encode() + b"\n"
    fd = os.open(a.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)  # refuse to overwrite
    with os.fdopen(fd, "wb") as fh:
        fh.write(payload)

    sizes = Counter(root.values())
    print(json.dumps({
        "unique_listed": len(keys), "used_listed": len(used & set(keys)), "unused": len(unused),
        "unused_sharing_campaign_with_tune": near_tune, "tune_wallets_sharing_campaign_with_unused": tune_linked,
        "unused_sharing_campaign_with_any_used": len(unused) - len(frame),
        "frame": len(frame), "frame_contracts": sum(x in contracts for x in frame),
        "clusters_in_frame": n_clusters, "named_clusters_of_2_plus": sum(v > 1 for v in sizes.values()),
        "largest_cluster": max(sizes.values()), "tune_contracts": len(tune & contracts),
        "primary": len(primary), "reserve": len(reserve),
        "primary_contracts": sum(x in contracts for x in primary),
        "primary_by_list": dict(sorted(Counter("+".join(sorted(src[x])) for x in primary).items())),
        "sha256": hashlib.sha256(payload).hexdigest()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

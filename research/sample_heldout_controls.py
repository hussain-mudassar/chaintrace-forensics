"""Draw the control half of the third held-out test set. Needs an Etherscan key; prints only counts and a hash.

    python -m research.sample_heldout_controls --lists DIR     # run again with the same command to resume

Two eras, 100 controls and 50 ordered reserves each: blocks 19-21M (the era of every earlier control) and
blocks 4-16M (closer in age to the darklisted wallets). For each era the blocks are drawn once with a fixed
seed and taken in that order. The sender of a block's first transaction is kept if it

* has no contract code and a nonce below 5,000 (the same rules as research/sample_controls.py);
* is on neither darklist and in no label file, and was not used in any earlier split, run or sample,
  the darklisted held-out half, or this file;
* is not a hub: it has fewer than 5,000 rows on each of the history endpoints, which is the seed's page cap.

The hub rule used to be applied during the scored run. Here it is settled before any wallet is scored, so
both versions of the code face the same controls and nothing is dropped afterwards.

This script imports no detector and computes no score. Each decided block is appended to a progress file, so
an interrupted run continues where it stopped; an upstream error stops the run and never skips a block.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

import httpx

from backend.fetcher import is_address, redact
from research.make_heldout import ADDR, HELDOUT_PATH, LISTS, ROOT, used_addresses, verified_list_hashes
from research.sample_controls import API, MAX_NONCE

CONTROLS_PATH = ROOT / "research" / "heldout_v3_controls.json"
PROGRESS_PATH = ROOT / "research" / "heldout_v3_controls.progress.jsonl"
VERSION = "chaintrace-heldout-controls-v1"
ERAS: tuple[tuple[str, int, int, int], ...] = (  # name, first block, last block, seed
    ("blocks_19M_21M", 19_000_000, 21_000_000, 20261226),
    ("blocks_4M_16M", 4_000_000, 16_000_000, 20261227))
N_PRIMARY, N_RESERVE = 100, 50
POOL = 4000  # blocks drawn per era; far more than needed
HUB_ROWS = 5000  # 5 pages of 1,000 rows, the seed's budget in backend/fetcher.py
HISTORY_ACTIONS: tuple[str, ...] = ("txlist", "tokentx", "txlistinternal")
HEX = re.compile(r"0x[0-9a-fA-F]*")
Call = Callable[[dict[str, str]], Any]


class Upstream(RuntimeError):
    """A request that failed after its retries; the run stops and can be resumed."""


def make_call(client: httpx.Client, key: str, rate: float = 3.0, retries: int = 6, backoff: float = 1.0) -> Call:
    """One rate-limited Etherscan request, returning the decoded reply or raising ``Upstream``."""
    def call(params: dict[str, str]) -> Any:
        why = "no attempt"
        for attempt in range(retries):
            time.sleep(1 / rate if rate > 0 else 0)
            try:
                r = client.get(API, params={"chainid": "1", **params, "apikey": key})
                body = r.json() if r.status_code == 200 else None
            except (httpx.TransportError, ValueError) as exc:
                why, body = type(exc).__name__, None
            else:
                why = f"HTTP {r.status_code}"
            if isinstance(body, dict):
                result = body.get("result")
                if "error" not in body and not (isinstance(result, str) and "rate limit" in result.lower()):
                    return body
                why = redact(str(body.get("error") or result), key)[:120]
            time.sleep(backoff * 2 ** attempt)
        raise Upstream(ADDR.sub("<address>", f"{params.get('action')}: {why}"))
    return call


def _hex(call: Call, action: str, address: str) -> str:
    res = call({"module": "proxy", "action": action, "address": address, "tag": "latest"}).get("result")
    if not isinstance(res, str) or not HEX.fullmatch(res):
        raise Upstream(f"{action}: unexpected reply")
    return res.lower()


def is_hub(call: Call, address: str) -> bool:
    """True if any history endpoint has a 5,000th row (one row is requested, at that position)."""
    for action in HISTORY_ACTIONS:
        body = call({"module": "account", "action": action, "address": address, "startblock": "0",
                     "endblock": "99999999", "page": str(HUB_ROWS), "offset": "1", "sort": "desc"})
        rows = body.get("result")
        if not isinstance(rows, list) or not (rows or str(body.get("message", "")).startswith("No ")):
            raise Upstream(f"{action}: unexpected reply")
        if rows:
            return True
    return False


def judge(call: Call, block: int, forbidden: set[str], taken: set[str]) -> dict[str, Any]:
    """Decide one block. The verdict is ``kept`` or the reason the sender was skipped."""
    got = call({"module": "proxy", "action": "eth_getBlockByNumber", "tag": hex(block), "boolean": "true"}).get("result")
    if not isinstance(got, dict) or not isinstance(got.get("transactions"), list):
        raise Upstream("eth_getBlockByNumber: unexpected reply")
    if not got["transactions"]:
        return {"verdict": "no transactions"}
    tx = got["transactions"][0]
    sender = str(tx.get("from", "")).lower()
    if not is_address(sender):
        raise Upstream("eth_getBlockByNumber: bad sender")
    if sender in taken:
        return {"verdict": "duplicate"}
    if sender in forbidden:
        return {"verdict": "listed, labelled or used before"}
    if _hex(call, "eth_getCode", sender) not in ("0x", "0x0"):
        return {"verdict": "has code"}
    if int(_hex(call, "eth_getTransactionCount", sender), 16) >= MAX_NONCE:
        return {"verdict": "nonce too high"}
    if is_hub(call, sender):
        return {"verdict": "hub"}
    return {"verdict": "kept", "address": sender, "tx": str(tx.get("hash", ""))}


def forbidden_addresses(repo: Path, lists: Path, heldout: Path) -> set[str]:
    """Both full darklists, all label files, every address used before, and the darklisted held-out half."""
    out = used_addresses(repo)
    out |= {e["address"].strip().lower() for e in json.loads((lists / LISTS[1]).read_text(encoding="utf-8"))}
    with (lists / LISTS[0]).open(newline="", encoding="utf-8") as fh:
        out |= {r["address"].strip().lower() for r in csv.DictReader(fh)}
    ho = json.loads(heldout.read_text(encoding="utf-8"))
    return out | {x.lower() for x in ho["drainer"] + ho["reserve"]}


def read_progress(path: Path, header: dict[str, Any]) -> list[dict[str, Any]]:
    """Decisions so far; creates the file with its header if new. A half-written last line is dropped."""
    if not path.exists():
        path.write_text(json.dumps(header, sort_keys=True) + "\n", encoding="utf-8")
        return []
    text = path.read_text(encoding="utf-8")
    whole = text[:text.rfind("\n") + 1]
    if whole != text:
        path.write_text(whole, encoding="utf-8")
    rows = [json.loads(line) for line in whole.splitlines()]
    if not rows or rows[0] != header:
        raise SystemExit("the progress file belongs to a different configuration; not touching it")
    return rows[1:]


def sample(call: Call, forbidden: set[str], progress: Path, header: dict[str, Any],
           n: int = N_PRIMARY, reserve: int = N_RESERVE, pool: int = POOL) -> dict[str, Any]:
    rows = read_progress(progress, header)
    done = {(r["era"], r["block"]): r for r in rows}
    taken = {r["address"] for r in rows if r["verdict"] == "kept"}
    eras: dict[str, Any] = {}
    with progress.open("a", encoding="utf-8") as fh:
        for name, low, high, seed in ERAS:
            kept: list[dict[str, Any]] = []
            counts: Counter[str] = Counter()
            for block in random.Random(seed).sample(range(low, high + 1), pool):  # nosec B311
                if len(kept) == n + reserve:
                    break
                row = done.get((name, block))
                if row is None:
                    row = {"era": name, "block": block, **judge(call, block, forbidden, taken)}
                    fh.write(json.dumps(row, sort_keys=True) + "\n")
                    fh.flush()
                    if row["verdict"] == "kept":
                        taken.add(row["address"])
                counts[row["verdict"]] += 1
                if row["verdict"] == "kept":
                    kept.append({"address": row["address"], "block": block, "tx": row["tx"]})
            if len(kept) < n + reserve:
                raise SystemExit(f"{name}: only {len(kept)} controls in {pool} blocks")
            eras[name] = {"blocks": [low, high], "seed": seed, "verdicts": dict(sorted(counts.items())),
                          "control": kept[:n], "reserve": kept[n:]}
    return eras


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lists", type=Path, required=True, help="folder with the two pinned darklist files")
    p.add_argument("--rate", type=float, default=3.0, help="requests per second")
    a = p.parse_args(argv)
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    key = os.environ.get("ETHERSCAN_API_KEY", "")
    if not key:
        raise SystemExit("ETHERSCAN_API_KEY is not set")
    if CONTROLS_PATH.exists():
        raise SystemExit(f"{CONTROLS_PATH.name} already exists; the control half is frozen")
    header = {"version": VERSION, "list_sha256": verified_list_hashes(ROOT, a.lists),
              "heldout_sha256": hashlib.sha256(HELDOUT_PATH.read_bytes()).hexdigest(),
              "rules": {"max_nonce": MAX_NONCE, "hub_rows": HUB_ROWS, "hub_endpoints": list(HISTORY_ACTIONS),
                        "eras": [list(e) for e in ERAS], "n": N_PRIMARY, "reserve": N_RESERVE, "pool": POOL}}
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        try:
            eras = sample(make_call(client, key, a.rate), forbidden_addresses(ROOT, a.lists, HELDOUT_PATH),
                          PROGRESS_PATH, header)
        except Upstream as exc:
            raise SystemExit(f"stopped on an upstream error ({exc}); run the same command again to resume") from None
    payload = (json.dumps({**header, "eras": eras}, indent=1) + "\n").encode()
    with CONTROLS_PATH.open("xb") as fh:
        fh.write(payload)
    print(json.dumps({"verdicts": {k: v["verdicts"] for k, v in eras.items()},
                      "controls": {k: len(v["control"]) for k, v in eras.items()},
                      "reserve": {k: len(v["reserve"]) for k, v in eras.items()},
                      "sha256": hashlib.sha256(payload).hexdigest()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

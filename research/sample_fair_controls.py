"""Draw ordinary wallets that resemble the listed ones in first-active year, activity and receive-only share.

    python -m research.sample_fair_controls dev       # research/dev_controls_v4.json
    python -m research.sample_fair_controls locked    # research/locked/controls.json, prints counts only

Earlier controls were senders of the first transaction of a block, mostly from 2024 and mostly very active. Here a
candidate is the sender or the recipient (also of a plain ERC-20 ``transfer``) of a random transaction in a random
block. It is kept if its own history falls in a stratum that is not full yet. A stratum is (first-active year,
activity bucket, no outgoing transfer). The quotas follow the DEVELOPMENT listed wallets, never the locked ones.
Contracts among those are left out, because no control is a contract (the development draw still counted them,
which gave it too many receive-only places).

A second, smaller group are wallets that behave like exchange deposit addresses: paid at least twice, and at least
95% of what left went to one address that itself sent 10,000 or more transactions.

Skipped: contracts, wallets on any of the three scam lists or used before, wallets with 5,000 or more sent
transactions, and wallets whose first payer or main recipient is a non-service address shared with a wallet that
was used before. At most one wallet per block. Receive-only wallets are rare in blocks, so once only their places
are left, only recipients are looked at, more per block, and those that ever sent a transaction are skipped. No score is computed. Decisions go to a progress file, so the
same command continues an interrupted draw.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from backend.fetcher import EtherscanError, Transfer, is_address
from research.dev_wallets import CONTROLS_V4, load_dev
from research.live import CONCURRENCY, DEV_CACHE, ROOT, Live, clean_registry, live_fetcher, offline_fetcher
from research.make_heldout import LISTS, load, used_addresses
from research.wallet_facts import SERVICE_NONCE, Facts, earliest_seen, facts, read_facts, read_root

VERSION = "chaintrace-fair-controls-v1"
SCAMSNIFFER = "scamsniffer_address.json"
MAX_NONCE = 5000
DEPOSIT_NONCE = 10_000
DEPOSIT_SHARE = Decimal("0.95")
PER_BLOCK = 6  # candidates looked at per block; at most one is kept
RECEIVERS_PER_BLOCK = 20  # the same, when only receive-only places are left (one request rules most of them out)
# First block of each year, rounded; only used to aim. The year of a wallet always comes from its timestamps.
YEAR_BLOCK = {2015: 50_000, 2016: 780_000, 2017: 2_912_000, 2018: 4_832_000, 2019: 6_988_000, 2020: 9_193_000,
              2021: 11_565_000, 2022: 13_916_000, 2023: 16_308_000, 2024: 18_909_000, 2025: 21_525_000}
Stratum = tuple[int, int, bool]


@dataclass(frozen=True)
class Plan:
    seed: int
    matched: int
    deposit: int
    out: Path
    progress: Path
    cache: Path


PLANS = {
    "dev": Plan(20270101, 500, 60, CONTROLS_V4, ROOT / "data" / "dev_controls_v4.progress.jsonl", DEV_CACHE),
    "locked": Plan(20270102, 900, 100, ROOT / "research" / "locked" / "controls.json",
                   ROOT / "data" / "locked" / "controls.progress.jsonl", ROOT / "data" / "locked" / "sampling.db"),
}


def quotas(strata: list[Stratum], n: int) -> dict[Stratum, int]:
    """``n`` places shared out in proportion to ``strata`` (largest remainder; ties by stratum)."""
    if not strata:
        raise ValueError("no listed wallets to match")
    counts = Counter(strata)
    exact = {s: n * c / len(strata) for s, c in counts.items()}
    out = {s: int(x) for s, x in exact.items()}
    for s in sorted(exact, key=lambda s: (out[s] - exact[s], s))[:n - sum(out.values())]:
        out[s] += 1
    return {s: k for s, k in sorted(out.items()) if k}


def candidates(txs: list[dict[str, Any]], rng: random.Random, limit: int = PER_BLOCK,
               receivers: bool = False) -> list[tuple[str, str, str]]:
    """Up to ``limit`` distinct (address, side, transaction hash) from one block, in random order."""
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for tx in rng.sample(txs, len(txs)):
        side = "recipient" if receivers else rng.choice(("sender", "recipient"))
        address = str(tx.get("from" if side == "sender" else "to") or "").lower()
        data = str(tx.get("input") or "")
        if side == "recipient" and data.startswith("0xa9059cbb") and len(data) >= 74:
            side, address = "token recipient", "0x" + data[34:74].lower()
        if is_address(address) and address not in seen:
            seen.add(address)
            out.append((address, side, str(tx.get("hash", ""))))
            if len(out) == limit:
                break
    return out


def only_receivers_left(left: Mapping[Stratum, int], deposit_left: int) -> bool:
    open_places = [s for s, k in left.items() if k > 0]
    return deposit_left <= 0 and bool(open_places) and all(no_outflow for _, _, no_outflow in open_places)


def deposit_target(address: str, transfers: list[Transfer]) -> str | None:
    """The one address that got nearly everything, if the wallet was paid at least twice; None otherwise."""
    live = [t for t in transfers if not t.is_error and t.value > 0 and t.from_addr != t.to_addr]
    ins, outs = [t for t in live if t.to_addr == address], [t for t in live if t.from_addr == address]
    if len(ins) < 2 or not outs:
        return None
    by_asset: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for t in outs:
        by_asset[t.asset][t.to_addr] += t.value
    tops = {max(sorted(p), key=lambda a: p[a]) for p in by_asset.values()}
    if len(tops) != 1:
        return None
    top = tops.pop()
    ok = all(p[top] >= DEPOSIT_SHARE * sum(p.values(), Decimal(0)) for p in by_asset.values())
    return top if ok else None


async def is_service(f: Live, address: str, registry: Any) -> bool:
    """Used by many people: a labelled address, a contract, or one that sent SERVICE_NONCE transactions."""
    return (registry.lookup(address) is not None or await f.nonce(address) >= SERVICE_NONCE
            or await f.is_contract(address))


class Sampler:
    def __init__(self, f: Live, plan: Plan, quota: dict[Stratum, int], banned: set[str], links: set[str],
                 log: Any, done: list[dict[str, Any]]) -> None:
        self.f, self.plan, self.banned, self.links, self.log = f, plan, banned, links, log
        self.registry = clean_registry()
        self.left = Counter(quota)
        self.deposit_left = plan.deposit
        self.kept: list[dict[str, Any]] = []
        self.verdicts: Counter[str] = Counter()
        self.blocks = 0
        self.done = {r["block"]: r for r in done}

    def full(self) -> bool:
        return self.deposit_left <= 0 and not +self.left

    def account(self, row: dict[str, Any]) -> None:
        self.verdicts.update(row["verdicts"])
        self.blocks += 1
        if (k := row.get("kept")) is not None:
            if k["kind"] == "deposit":
                self.deposit_left -= 1
            else:
                self.left[tuple(k["stratum"])] -= 1
            self.kept.append(k)
            self.banned.add(k["address"])

    async def judge(self, address: str) -> tuple[str, Facts | None]:
        """``matched`` or ``deposit`` if the wallet fills a free place, else the reason it was skipped."""
        if address in self.banned or self.registry.lookup(address) is not None:
            return "listed, labelled or used before", None
        if self.full():
            return "stratum full or not needed", None
        if only_receivers_left(self.left, self.deposit_left) and await self.f.nonce(address) > 0:
            return "sent something", None
        years = {s[0] for s in +self.left}
        first = await self.f.fetch_page("txlist", address, 1, desc=True)
        if len(first) < 1000 and first and self.deposit_left <= 0:
            if min(int(r["timeStamp"]) for r in first) < min(_year_start(y) for y in years):
                return "stratum full or not needed", None
        if await self.f.is_contract(address):
            return "contract", None
        if await self.f.nonce(address) >= MAX_NONCE:
            return "nonce too high", None
        rows, cut = await read_root(self.f, address)
        x = facts(address, rows, await earliest_seen(self.f, address) if cut else None)
        verdict = "stratum full or not needed"
        if x.stratum is not None and self.left[x.stratum] > 0:
            verdict = "matched"
        elif self.deposit_left > 0 and not cut and (dest := deposit_target(address, rows)) is not None:
            if await self.f.nonce(dest) >= DEPOSIT_NONCE:
                verdict = "deposit"
        if verdict in ("matched", "deposit"):
            for other in {x.funder, x.collector} - {None}:
                if other in self.links and not await is_service(self.f, str(other), self.registry):
                    return "shares a payer or recipient with a used wallet", None
        return verdict, x

    async def block(self, number: int, rng_seed: str) -> dict[str, Any]:
        row: dict[str, Any] = {"block": number, "verdicts": {}}
        verdicts: Counter[str] = Counter()
        txs = (await self.f.block(number))["transactions"]
        receivers = only_receivers_left(self.left, self.deposit_left)
        limit = RECEIVERS_PER_BLOCK if receivers else PER_BLOCK
        for address, side, tx in candidates(txs, random.Random(rng_seed), limit, receivers):  # nosec B311
            verdict, x = await self.judge(address)
            verdicts[verdict] += 1
            if x is not None and verdict in ("matched", "deposit"):
                if verdict == "matched" and self.left[x.stratum] <= 0:  # another worker took the last place
                    continue
                row["kept"] = {"address": address, "kind": verdict, "side": side, "block": number, "tx": tx,
                               "stratum": list(x.stratum or ())}
                break
        row["verdicts"] = dict(verdicts)
        return row

    async def run(self, max_blocks: int) -> None:
        rng = random.Random(self.plan.seed)  # nosec B311
        lock = asyncio.Lock()

        def next_block() -> int | None:
            if self.full() or self.blocks >= max_blocks:
                return None
            need = Counter[int]()
            for (year, _, _), k in (+self.left).items():
                need[year] += k
            years = sorted(need) or [2018, 2019, 2020, 2021, 2022]
            year = rng.choices(years, [need[y] or 1 for y in years])[0]
            return rng.randint(YEAR_BLOCK[year], YEAR_BLOCK[year + 1] - 1)

        for r in self.done.values():
            self.account(r)
        rng = random.Random(f"{self.plan.seed}:{self.blocks}")  # nosec B311 - continues after an interruption

        async def worker() -> None:
            while (number := next_block()) is not None:
                if number in self.done:
                    continue
                self.done[number] = {}
                try:
                    row = await self.block(number, f"{self.plan.seed}:{number}")
                except (EtherscanError, RuntimeError) as exc:
                    print(f"a block was skipped ({type(exc).__name__})", file=sys.stderr, flush=True)
                    row = {"block": number, "verdicts": {"block could not be read": 1}}
                async with lock:
                    if (k := row.get("kept")) and (k["address"] in self.banned or (
                            k["kind"] == "matched" and self.left[tuple(k["stratum"])] <= 0) or (
                            k["kind"] == "deposit" and self.deposit_left <= 0)):
                        del row["kept"]  # filled in the meantime
                    self.account(row)
                    self.log.write(json.dumps(row, sort_keys=True) + "\n")
                    self.log.flush()
                    if self.blocks % 50 == 0:
                        print(f"blocks {self.blocks} kept {len(self.kept)} matched left {sum((+self.left).values())} "
                              f"deposit left {self.deposit_left} requests {self.f.api_calls} "
                              f"rate-limited {self.f.rate_limited}", flush=True)

        await asyncio.gather(*(worker() for _ in range(CONCURRENCY)))


def read_progress(path: Path) -> list[dict[str, Any]]:
    """Every complete line; a half-written last line is cut off, so that new lines start cleanly."""
    text = path.read_text(encoding="utf-8")
    whole = text[:text.rfind("\n") + 1]
    if whole != text:
        path.write_text(whole, encoding="utf-8")
    return [json.loads(line) for line in whole.splitlines()]


def _year_start(year: int) -> int:
    import datetime as dt
    return int(dt.datetime(year, 1, 1, tzinfo=dt.timezone.utc).timestamp())


def scam_lists(lists: Path) -> set[str]:
    return set(load(lists)[0]) | {a.lower() for a in json.loads((lists / SCAMSNIFFER).read_text(encoding="utf-8"))}


async def dev_reference() -> tuple[list[Stratum], set[str]]:
    """Strata of the development listed wallets that are no contracts, and the payers and recipients of all development wallets."""
    strata: list[Stratum] = []
    links: set[str] = set()
    f = offline_fetcher()
    try:
        for w in load_dev():
            x = await read_facts(f, w.address)
            if w.listed and x.stratum is not None and not await f.is_contract(w.address):
                strata.append(x.stratum)
            links |= {w.address, *(a for a in (x.funder, x.collector) if a)}
    finally:
        await f.aclose()
    return strata, links


async def draw(name: str, lists: Path, max_blocks: int) -> None:
    plan = PLANS[name]
    if plan.out.exists():
        raise SystemExit(f"{plan.out.name} already exists")
    strata, links = await dev_reference()
    quota = quotas(strata, plan.matched)
    banned = scam_lists(lists) | used_addresses(ROOT) | {w.address for w in load_dev()}
    plan.progress.parent.mkdir(parents=True, exist_ok=True)
    plan.out.parent.mkdir(parents=True, exist_ok=True)
    header = {"version": VERSION, "seed": plan.seed, "quota": sorted([*s, k] for s, k in quota.items())}
    if plan.progress.exists():
        lines = read_progress(plan.progress)
        if lines[0] != json.loads(json.dumps(header)):
            raise SystemExit("the progress file belongs to other quotas")
        done = lines[1:]
    else:
        plan.progress.write_text(json.dumps(header) + "\n", encoding="utf-8")
        done = []
    async with live_fetcher(plan.cache) as f:
        with plan.progress.open("a", encoding="utf-8") as log:
            s = Sampler(f, plan, quota, banned, links, log, done)
            await s.run(max_blocks)
    unfilled = sorted([*k, v] for k, v in (+s.left).items())
    body = {**header, "rules": __doc__.split("\n\n", 1)[1] if __doc__ else "", "blocks_read": s.blocks,
            "verdicts": dict(sorted(s.verdicts.items())), "unfilled": unfilled,
            "controls": sorted(s.kept, key=lambda k: (k["kind"], k["block"]))}
    payload = (json.dumps(body, indent=1) + "\n").encode()
    with plan.out.open("xb") as fh:
        fh.write(payload)
    print(json.dumps({"kept": Counter(k["kind"] for k in s.kept), "unfilled_places": sum(u[-1] for u in unfilled),
                      "blocks": s.blocks, "sha256": hashlib.sha256(payload).hexdigest()}))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("which", choices=sorted(PLANS))
    p.add_argument("--lists", type=Path, default=ROOT / "data" / "lists")
    p.add_argument("--max-blocks", type=int, default=3000)
    a = p.parse_args(argv)
    for n in (*LISTS, SCAMSNIFFER):
        if not (a.lists / n).is_file():
            raise SystemExit(f"{n} is missing")
    asyncio.run(draw(a.which, a.lists, a.max_blocks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

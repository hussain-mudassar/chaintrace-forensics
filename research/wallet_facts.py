"""Plain facts about one wallet from its own three history lists. Used for sampling and for keeping campaigns together.

These facts describe the wallet to the researcher. They are not detector features: the first-active year in
particular must never become one.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from backend.fetcher import EtherscanFetcher, Transfer, merge_internal

ACTIVITY_LIMITS = (2, 10, 50, 300)  # upper ends of the buckets, in transactions; more is the last bucket
SERVICE_NONCE = 1000  # an address that sent this many transactions serves many people


@dataclass(frozen=True)
class Facts:
    transactions: int  # distinct hashes read; at most 1,000 rows per list
    first_seen: int | None
    last_seen: int | None
    senders: int
    recipients: int
    inbound: int
    outbound: int
    funder: str | None     # first address that paid it anything of value in ETH, else in tokens
    collector: str | None  # address that got the largest share of its ETH, else the most token transfers

    @property
    def receive_only(self) -> bool:
        return self.inbound > 0 and self.outbound == 0

    @property
    def year(self) -> int | None:
        return None if self.first_seen is None else dt.datetime.fromtimestamp(self.first_seen, dt.timezone.utc).year

    @property
    def activity(self) -> int:
        return sum(self.transactions > x for x in ACTIVITY_LIMITS)

    @property
    def stratum(self) -> tuple[int, int, bool] | None:
        return None if self.year is None else (self.year, self.activity, self.outbound == 0)


def facts(address: str, transfers: list[Transfer], earliest: int | None = None) -> Facts:
    """``earliest`` is the first timestamp when the lists were cut off and it had to be read separately."""
    live = [t for t in transfers if not t.is_error and t.value > 0 and t.from_addr != t.to_addr]
    ins = [t for t in live if t.to_addr == address]
    outs = [t for t in live if t.from_addr == address]
    eth_in, eth_out = [t for t in ins if t.asset == "ETH"], [t for t in outs if t.asset == "ETH"]
    paid: dict[str, Decimal] = defaultdict(Decimal)
    for t in eth_out or outs:
        paid[t.to_addr] += t.value if eth_out else 1
    times = [t.timestamp for t in transfers] + ([earliest] if earliest is not None else [])
    return Facts(len({t.tx_hash for t in transfers}), min(times, default=None), max(times, default=None),
                 len({t.from_addr for t in ins}), len({t.to_addr for t in outs}), len(ins), len(outs),
                 (eth_in or ins)[0].from_addr if ins else None,
                 min(paid, key=lambda a: (-paid[a], a)) if paid else None)


async def read_root(f: EtherscanFetcher, address: str, pages: int = 1) -> tuple[list[Transfer], bool]:
    """The newest rows of all three lists, under the same cache keys a trace uses, and whether any was cut off."""
    rows, full = await f.fetch_history(address, 0, pages, desc=True)
    internal, full_internal, status = await f.fetch_internal(address, 0, pages, desc=True)
    if status != "ok":
        raise RuntimeError("internal transactions not read")
    return merge_internal(rows, internal), full or full_internal


async def earliest_seen(f: EtherscanFetcher, address: str) -> int | None:
    first = [int(r[0]["timeStamp"]) for action in ("txlist", "tokentx", "txlistinternal")
             if (r := await f.fetch_page(action, address, 1))]
    return min(first, default=None)


async def read_facts(f: EtherscanFetcher, address: str) -> Facts:
    rows, cut = await read_root(f, address)
    return facts(address, rows, await earliest_seen(f, address) if cut else None)

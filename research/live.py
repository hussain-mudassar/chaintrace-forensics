"""The only live Etherscan access of the v4 work: one process, one shared rate limit, one cache.

    python -m research.live dev        # trace every development wallet into data/dev_v4.db (resumable)

Everything else reads the cache with ``offline_fetcher``, which refuses to make a request.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, TypeVar

import httpx

from backend.cache import ResponseCache
from backend.entities import EntityRegistry
from backend.fetcher import EtherscanError, EtherscanFetcher, RateLimiter, TraceResult

ROOT = Path(__file__).resolve().parent.parent
DEV_CACHE = ROOT / "data" / "dev_v4.db"
LABELS = ROOT / "data" / "entities" / "known_entities.json"
RATE = 2.8  # the free tier allows 3 requests per second for the key, whatever runs
CONCURRENCY = 12
T = TypeVar("T")


class Live(EtherscanFetcher):
    """``EtherscanFetcher`` plus the few cached lookups that sampling needs."""

    rate_limited = 0

    async def _get_capped(self, params: dict[str, Any]) -> tuple[int, bytes]:
        status, body = await super()._get_capped(params)
        if status == 429 or b"rate limit" in body[:300]:
            self.rate_limited += 1
        return status, body

    async def rpc(self, action: str, subject: str, **params: Any) -> Any:
        """Result of a ``proxy`` call. ``subject`` names the cache row; blocks are not cached (they are large)."""
        cached = self.cache.get(f"1:{action}", subject, 0) if action != "eth_getBlockByNumber" else None
        if cached is not None:
            return cached[0]
        for attempt in range(self.max_retries):
            await self.limiter.acquire()
            self.api_calls += 1
            try:
                status, body = await self._get_capped({"chainid": 1, "module": "proxy", "action": action, **params,
                                                       "apikey": self.api_key})
                data = json.loads(body) if status == 200 else {}
            except (httpx.TransportError, ValueError):
                data = {}
            result = data.get("result") if isinstance(data, dict) else None
            if result is not None and not (isinstance(result, str) and not result.startswith("0x")):
                if action != "eth_getBlockByNumber":
                    self.cache.set(f"1:{action}", subject, 0, [result])
                return result
            await asyncio.sleep(self.backoff_base * 2 ** attempt)
        raise EtherscanError(f"{action}: retries exhausted")

    async def nonce(self, address: str) -> int:
        return int(await self.rpc("eth_getTransactionCount", address, address=address, tag="latest"), 16)

    async def block(self, number: int) -> dict[str, Any]:
        got = await self.rpc("eth_getBlockByNumber", hex(number), tag=hex(number), boolean="true")
        if not isinstance(got, dict) or not isinstance(got.get("transactions"), list):
            raise EtherscanError("eth_getBlockByNumber: unexpected reply")
        return got


def live_fetcher(cache: Path) -> Live:
    return Live(cache=ResponseCache(cache), limiter=RateLimiter(RATE), read_internal=True, max_retries=7)


def _refuse(request: httpx.Request) -> httpx.Response:
    raise RuntimeError("offline: this request is not in the cache")


def offline_fetcher(cache: Path = DEV_CACHE, **options: Any) -> Live:
    """Reads the cache only; anything not in it raises instead of making a request."""
    return Live(api_key="offline", cache=ResponseCache(cache), limiter=RateLimiter(0), read_internal=True,
                transport=httpx.MockTransport(_refuse), **options)


def clean_registry() -> EntityRegistry:
    """The labels the tool ships with. Never a darklist."""
    entries = json.loads(LABELS.read_text(encoding="utf-8"))["entities"]
    if any(e.get("category", "darklist") == "darklist" for e in entries):
        raise ValueError("the label file holds darklist entries; they are the ground truth")
    reg = EntityRegistry()
    reg.load_json(LABELS)
    return reg


async def trace(f: EtherscanFetcher, registry: EntityRegistry, address: str) -> TraceResult:
    """The trace the API makes, but without its time limit, so results do not depend on the network."""
    return await f.trace(address, max_hops=2, max_nodes=150, time_budget_s=3600,
                         is_terminal=lambda x: registry.lookup(x) is not None)


async def run_pool(items: Iterable[T], work: Callable[[T], Awaitable[None]], name: str,
                   concurrency: int = CONCURRENCY, stats: Callable[[], str] = str) -> int:
    """Run ``work`` over ``items``. One failure is counted and never stops the rest; returns the failures."""
    queue = list(items)
    total, failed, done, started = len(queue), 0, 0, time.monotonic()
    queue.reverse()

    async def worker() -> None:
        nonlocal failed, done
        while queue:
            item = queue.pop()
            try:
                await work(item)
            except (EtherscanError, httpx.HTTPError) as exc:
                failed += 1
                print(f"{name}: one item failed ({type(exc).__name__})", file=sys.stderr, flush=True)
            done += 1
            if done % 25 == 0 or done == total:
                print(f"{name}: {done}/{total} in {time.monotonic() - started:.0f}s, failed {failed} {stats()}",
                      flush=True)

    await asyncio.gather(*(worker() for _ in range(concurrency)))
    return failed


async def fetch_dev() -> int:
    from research.dev_wallets import load_dev

    registry, wallets = clean_registry(), load_dev()
    async with live_fetcher(DEV_CACHE) as f:
        async def one(address: str) -> None:
            await trace(f, registry, address)
            await f.is_contract(address)
        return await run_pool([w.address for w in wallets], one, "dev",
                              stats=lambda: f"requests {f.api_calls} rate-limited {f.rate_limited}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["dev"])
    p.parse_args(argv)
    return 1 if asyncio.run(fetch_dev()) else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Async Etherscan API V2 fetcher with rate limiting, caching and multi-hop tracing."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
import networkx as nx

from backend.cache import ResponseCache

ETHERSCAN_V2_URL = "https://api.etherscan.io/v2/api"
DEFAULT_CHAIN_ID = 1
ENDPOINTS: tuple[str, ...] = ("txlist", "tokentx")
WEI_PER_ETH = Decimal(10) ** 18


class EtherscanError(RuntimeError):
    """Raised when Etherscan returns a non-recoverable error."""


@dataclass(frozen=True)
class Transfer:
    """A normalized value movement (native ETH or ERC-20)."""

    tx_hash: str
    timestamp: int
    block_number: int
    from_addr: str
    to_addr: str
    value: Decimal  # human units (ETH or token units, decimals applied)
    asset: str  # "ETH" or token symbol
    contract: str | None  # token contract, None for ETH
    kind: str  # "txlist" | "tokentx"
    is_error: bool
    hop: int  # depth of the address whose history produced this transfer


@dataclass
class TraceResult:
    root: str
    max_hops: int
    transfers: list[Transfer] = field(default_factory=list)
    hop_of: dict[str, int] = field(default_factory=dict)
    graph: nx.MultiDiGraph = field(default_factory=nx.MultiDiGraph)


class RateLimiter:
    """Simple async limiter enforcing a minimum interval between requests."""

    def __init__(self, rate_per_sec: float = 4.0) -> None:
        self.interval = 1.0 / rate_per_sec if rate_per_sec > 0 else 0.0
        self._lock = asyncio.Lock()
        self._last = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            wait = self._last + self.interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()


def _parse_transfer(raw: dict[str, Any], kind: str, hop: int) -> Transfer:
    if kind == "tokentx":
        decimals = int(raw.get("tokenDecimal") or 0)
        value = Decimal(raw.get("value") or 0) / (Decimal(10) ** decimals)
        asset = raw.get("tokenSymbol") or "UNKNOWN"
        contract: str | None = (raw.get("contractAddress") or "").lower() or None
        is_error = False
    else:
        value = Decimal(raw.get("value") or 0) / WEI_PER_ETH
        asset = "ETH"
        contract = None
        is_error = raw.get("isError") == "1"
    return Transfer(
        tx_hash=raw["hash"].lower(),
        timestamp=int(raw["timeStamp"]),
        block_number=int(raw.get("blockNumber") or 0),
        from_addr=(raw.get("from") or "").lower(),
        to_addr=(raw.get("to") or raw.get("contractAddress") or "").lower(),
        value=value,
        asset=asset,
        contract=contract,
        kind=kind,
        is_error=is_error,
        hop=hop,
    )


class EtherscanFetcher:
    """Fetches txlist/tokentx histories through the SQLite cache."""

    def __init__(
        self,
        api_key: str | None = None,
        cache: ResponseCache | None = None,
        chain_id: int = DEFAULT_CHAIN_ID,
        rate_per_sec: float = 4.0,
        page_size: int = 1000,
        max_pages: int = 10,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("ETHERSCAN_API_KEY", "")
        self.cache = cache if cache is not None else ResponseCache()
        self.chain_id = chain_id
        self.limiter = RateLimiter(rate_per_sec)
        self.page_size = page_size
        self.max_pages = max_pages
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self._client = httpx.AsyncClient(timeout=30.0, transport=transport)
        self.api_calls = 0

    async def __aenter__(self) -> EtherscanFetcher:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _cache_endpoint(self, action: str) -> str:
        return f"{self.chain_id}:{action}"

    async def _request(self, action: str, address: str, page: int) -> list[dict[str, Any]]:
        params = {
            "chainid": self.chain_id,
            "module": "account",
            "action": action,
            "address": address,
            "startblock": 0,
            "endblock": 99999999,
            "page": page,
            "offset": self.page_size,
            "sort": "asc",
            "apikey": self.api_key,
        }
        for attempt in range(self.max_retries):
            await self.limiter.acquire()
            self.api_calls += 1
            try:
                resp = await self._client.get(ETHERSCAN_V2_URL, params=params)
            except httpx.TransportError:
                await asyncio.sleep(self.backoff_base * 2**attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                await asyncio.sleep(self.backoff_base * 2**attempt)
                continue
            resp.raise_for_status()
            data = resp.json()
            result = data.get("result")
            if data.get("status") == "1" and isinstance(result, list):
                return result
            message = str(data.get("message", ""))
            if isinstance(result, list) and message.startswith("No transactions found"):
                return []
            if "rate limit" in str(result).lower():
                await asyncio.sleep(self.backoff_base * 2**attempt)
                continue
            raise EtherscanError(f"{action} {address} page {page}: {message} {result}")
        raise EtherscanError(f"{action} {address} page {page}: retries exhausted")

    async def fetch_page(self, action: str, address: str, page: int) -> list[dict[str, Any]]:
        address = address.lower()
        endpoint = self._cache_endpoint(action)
        cached = self.cache.get(endpoint, address, page)
        if cached is not None:
            return list(cached)
        result = await self._request(action, address, page)
        self.cache.set(endpoint, address, page, result)
        return result

    async def fetch_all(self, action: str, address: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for page in range(1, self.max_pages + 1):
            batch = await self.fetch_page(action, address, page)
            rows.extend(batch)
            if len(batch) < self.page_size:
                break
        return rows

    async def fetch_transfers(self, address: str, hop: int = 0) -> list[Transfer]:
        txs, tokens = await asyncio.gather(
            self.fetch_all("txlist", address), self.fetch_all("tokentx", address)
        )
        out = [_parse_transfer(r, "txlist", hop) for r in txs]
        out += [_parse_transfer(r, "tokentx", hop) for r in tokens]
        return sorted(out, key=_transfer_key)

    async def trace(self, root: str, max_hops: int = 2, max_fanout: int = 25) -> TraceResult:
        """Breadth-first outflow trace from ``root``.

        Hop 0 is the root's own history; addresses receiving funds from a hop-N
        address become hop N+1 and are expanded while N+1 <= ``max_hops``.
        """
        if not 1 <= max_hops <= 3:
            raise ValueError("max_hops must be between 1 and 3")
        root = root.lower()
        result = TraceResult(root=root, max_hops=max_hops)
        result.hop_of[root] = 0
        frontier = [root]
        seen_tx: set[tuple[str, str, str, str, str]] = set()
        for hop in range(0, max_hops + 1):
            if not frontier:
                break
            histories = await asyncio.gather(*(self.fetch_transfers(a, hop) for a in frontier))
            next_frontier: list[str] = []
            for addr, transfers in zip(frontier, histories):
                outgoing: dict[str, Decimal] = {}
                for t in transfers:
                    key = (t.tx_hash, t.kind, t.from_addr, t.to_addr, str(t.value))
                    if key in seen_tx:
                        continue
                    seen_tx.add(key)
                    result.transfers.append(t)
                    result.graph.add_edge(
                        t.from_addr, t.to_addr, key=f"{t.tx_hash}:{t.kind}:{t.asset}",
                        tx_hash=t.tx_hash, timestamp=t.timestamp, value=str(t.value),
                        asset=t.asset, hop=hop, is_error=t.is_error,
                    )
                    if t.from_addr == addr and t.to_addr and not t.is_error and t.value > 0:
                        outgoing[t.to_addr] = outgoing.get(t.to_addr, Decimal(0)) + 1
                if hop < max_hops:
                    ranked = sorted(outgoing, key=lambda a: (-outgoing[a], a))[:max_fanout]
                    for cp in ranked:
                        if cp not in result.hop_of:
                            result.hop_of[cp] = hop + 1
                            next_frontier.append(cp)
            frontier = sorted(next_frontier)
            if hop >= max_hops:
                break
        result.transfers.sort(key=_transfer_key)
        for node, h in result.hop_of.items():
            result.graph.add_node(node, hop=h)
        return result


def _transfer_key(t: Transfer) -> tuple[int, int, str, str, str]:
    return (t.timestamp, t.block_number, t.tx_hash, t.kind, t.asset)


@dataclass(frozen=True)
class AddressSummary:
    address: str
    total_transactions: int
    unique_counterparties: int
    eth_outflow: Decimal
    eth_inflow: Decimal
    token_outflow: dict[str, Decimal]
    first_activity: int | None
    last_activity: int | None


def summarize(address: str, transfers: Iterable[Transfer]) -> AddressSummary:
    address = address.lower()
    relevant = [t for t in transfers if address in (t.from_addr, t.to_addr)]
    hashes = {t.tx_hash for t in relevant}
    cps = {t.to_addr if t.from_addr == address else t.from_addr for t in relevant} - {address, ""}
    eth_out = sum((t.value for t in relevant if t.kind == "txlist" and t.from_addr == address and not t.is_error), Decimal(0))
    eth_in = sum((t.value for t in relevant if t.kind == "txlist" and t.to_addr == address and not t.is_error), Decimal(0))
    tok_out: dict[str, Decimal] = {}
    for t in relevant:
        if t.kind == "tokentx" and t.from_addr == address:
            tok_out[t.asset] = tok_out.get(t.asset, Decimal(0)) + t.value
    ts = [t.timestamp for t in relevant]
    return AddressSummary(
        address=address,
        total_transactions=len(hashes),
        unique_counterparties=len(cps),
        eth_outflow=eth_out,
        eth_inflow=eth_in,
        token_outflow=dict(sorted(tok_out.items())),
        first_activity=min(ts) if ts else None,
        last_activity=max(ts) if ts else None,
    )

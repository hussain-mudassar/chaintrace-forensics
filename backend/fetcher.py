"""Async Etherscan API V2 fetcher with rate limiting, caching and multi-hop tracing."""

from __future__ import annotations

import asyncio
import json
import os
import re
import unicodedata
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

# Input validation and resource bounds (see SECURITY_AUDIT.md)
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{1,64}$")
UINT_RE = re.compile(r"^[0-9]{1,78}$")  # uint256 has at most 78 decimal digits
MAX_RESPONSE_BYTES = 20 * 1024 * 1024
MAX_SYMBOL_LEN = 24
DEFAULT_MAX_NODES = 200
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
_APIKEY_RE = re.compile(r"(apikey=)[^&\s'\"]+", re.IGNORECASE)


def is_address(value: object) -> bool:
    return isinstance(value, str) and ADDRESS_RE.fullmatch(value) is not None


def redact(text: str, secret: str | None = None) -> str:
    """Remove API keys from text that may reach logs, errors or reports."""
    out = _APIKEY_RE.sub(r"\1REDACTED", text)
    if secret:
        out = out.replace(secret, "REDACTED")
    return out


def clean_symbol(raw: object) -> str:
    """Printable, length-capped token symbol (symbols are attacker-controlled)."""
    text = unicodedata.normalize("NFKC", str(raw or ""))
    text = "".join(ch for ch in text if ch.isprintable() and not ch.isspace())
    return text[:MAX_SYMBOL_LEN] or "UNKNOWN"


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
    truncated: bool = False  # node budget reached before the hop limit
    rows_rejected: int = 0  # upstream rows that failed validation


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


class MalformedRow(ValueError):
    """An upstream row that fails validation; skipped and counted, never trusted."""


def _uint(raw: dict[str, Any], key: str, default: str | None = None) -> int:
    val = raw.get(key, default)
    if val in (None, "") and default is not None:
        val = default
    if not isinstance(val, str) or not UINT_RE.fullmatch(val):
        raise MalformedRow(f"bad {key}")
    return int(val)


def _addr_field(raw: dict[str, Any], key: str) -> str:
    val = raw.get(key) or ""
    if val == "":
        return ""
    if not is_address(val):
        raise MalformedRow(f"bad {key}")
    return str(val).lower()


def _parse_transfer(raw: object, kind: str, hop: int) -> Transfer:
    if not isinstance(raw, dict):
        raise MalformedRow("row is not an object")
    tx_hash = raw.get("hash")
    if not isinstance(tx_hash, str) or not TX_HASH_RE.fullmatch(tx_hash):
        raise MalformedRow("bad hash")
    wei = _uint(raw, "value", "0")
    if kind == "tokentx":
        decimals = _uint(raw, "tokenDecimal", "0")
        if decimals > 255:
            raise MalformedRow("bad tokenDecimal")
        contract: str | None = _addr_field(raw, "contractAddress") or None
        value = Decimal(wei) / (Decimal(10) ** decimals)
        # Key tokens by contract: symbols are free text, so a scam token named
        # "ETH" or "USDT" must never merge with the real asset.
        asset = f"{clean_symbol(raw.get('tokenSymbol'))}:{contract or 'unknown'}"
        is_error = False
    else:
        value = Decimal(wei) / WEI_PER_ETH
        asset = "ETH"
        contract = None
        is_error = raw.get("isError") == "1"
    from_addr = _addr_field(raw, "from")
    to_addr = _addr_field(raw, "to") or _addr_field(raw, "contractAddress")
    if not from_addr:
        raise MalformedRow("missing from")
    return Transfer(
        tx_hash=tx_hash.lower(),
        timestamp=_uint(raw, "timeStamp"),
        block_number=_uint(raw, "blockNumber", "0"),
        from_addr=from_addr,
        to_addr=to_addr,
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
        self._client = httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=transport, follow_redirects=False)
        self.rows_rejected = 0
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
        last_error = "no attempt made"
        for attempt in range(self.max_retries):
            await self.limiter.acquire()
            self.api_calls += 1
            try:
                status, body = await self._get_capped(params)
            except httpx.TransportError as exc:
                last_error = type(exc).__name__
                await asyncio.sleep(self.backoff_base * 2**attempt)
                continue
            if status == 429 or status >= 500:
                last_error = f"HTTP {status}"
                await asyncio.sleep(self.backoff_base * 2**attempt)
                continue
            if status != 200:
                # never surface the request URL: it carries the API key
                raise EtherscanError(f"{action} {address} page {page}: HTTP {status}")
            try:
                data = json.loads(body)
            except ValueError as exc:
                raise EtherscanError(f"{action} {address} page {page}: invalid JSON") from exc
            if not isinstance(data, dict):
                raise EtherscanError(f"{action} {address} page {page}: unexpected payload")
            result = data.get("result")
            if data.get("status") == "1" and isinstance(result, list):
                return result
            message = str(data.get("message", ""))[:200]
            if isinstance(result, list) and message.startswith("No transactions found"):
                return []
            if "rate limit" in str(result).lower():
                last_error = "rate limited"
                await asyncio.sleep(self.backoff_base * 2**attempt)
                continue
            detail = redact(f"{message} {str(result)[:200]}", self.api_key)
            raise EtherscanError(f"{action} {address} page {page}: {detail}")
        raise EtherscanError(f"{action} {address} page {page}: retries exhausted ({last_error})")

    async def _get_capped(self, params: dict[str, Any]) -> tuple[int, bytes]:
        """GET with a hard cap on the response body, read as a stream."""
        async with self._client.stream("GET", ETHERSCAN_V2_URL, params=params) as resp:
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > MAX_RESPONSE_BYTES:
                raise EtherscanError(f"response too large ({declared} bytes)")
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    raise EtherscanError(f"response exceeds {MAX_RESPONSE_BYTES} bytes")
                chunks.append(chunk)
            return resp.status_code, b"".join(chunks)

    async def fetch_page(self, action: str, address: str, page: int) -> list[dict[str, Any]]:
        if not is_address(address):
            raise ValueError("address must match ^0x[0-9a-fA-F]{40}$")
        if action not in ENDPOINTS:
            raise ValueError(f"unsupported action: {action}")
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
        out: list[Transfer] = []
        for kind, rows in (("txlist", txs), ("tokentx", tokens)):
            for r in rows:
                try:
                    out.append(_parse_transfer(r, kind, hop))
                except MalformedRow:
                    self.rows_rejected += 1
        return sorted(out, key=_transfer_key)

    async def trace(self, root: str, max_hops: int = 2, max_fanout: int = 25,
                    max_nodes: int = DEFAULT_MAX_NODES) -> TraceResult:
        """Breadth-first outflow trace from ``root``.

        Hop 0 is the root's own history; addresses receiving funds from a hop-N
        address become hop N+1 and are expanded while N+1 <= ``max_hops``.
        At most ``max_nodes`` addresses are expanded in total (without a budget,
        3 hops x 25 fan-out could mean 16,276 address histories).
        """
        if not 1 <= max_hops <= 3:
            raise ValueError("max_hops must be between 1 and 3")
        if not is_address(root):
            raise ValueError("root must match ^0x[0-9a-fA-F]{40}$")
        if max_nodes < 1 or max_fanout < 1:
            raise ValueError("max_nodes and max_fanout must be positive")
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
                        if len(result.hop_of) >= max_nodes:
                            result.truncated = True
                            break
                        if cp not in result.hop_of:
                            result.hop_of[cp] = hop + 1
                            next_frontier.append(cp)
            frontier = sorted(next_frontier)
            if hop >= max_hops:
                break
        result.transfers.sort(key=_transfer_key)
        result.rows_rejected = self.rows_rejected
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

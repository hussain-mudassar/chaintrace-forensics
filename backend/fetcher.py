"""Async Etherscan API V2 fetcher with rate limiting, caching and multi-hop tracing."""

from __future__ import annotations

import asyncio
import json
import os
import re
import unicodedata
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
import networkx as nx

from backend.cache import ResponseCache
from backend.heuristics import HUB_MIN_OUT_TRANSFERS

ETHERSCAN_V2_URL = "https://api.etherscan.io/v2/api"
DEFAULT_CHAIN_ID = 1
ENDPOINTS: tuple[str, ...] = ("txlist", "tokentx")
# Hop >= 1 addresses are read from the block where traced funds reached them, up to this many
# blocks later (~7 days at 12 s): what happens to the seed's funds, not the address's whole life.
# Rows beyond the window are out of scope by design, so they do not make a trace partial.
HOP_WINDOW_BLOCKS = 50_400
# Never fetched: no one controls them, and their histories are millions of rows.
BURN_ADDRESSES: frozenset[str] = frozenset({"0x0000000000000000000000000000000000000000",
                                            "0x000000000000000000000000000000000000dead"})
# EIP-7702: an EOA with a delegation designator keeps "0xef0100" + address as its code.
_DELEGATION_PREFIX = "0xef0100"
WEI_PER_ETH = Decimal(10) ** 18

# Input validation and resource bounds (see SECURITY_AUDIT.md)
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{1,64}$")
HEX_RE = re.compile(r"^0x[0-9a-fA-F]*$")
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


MAX_HOPS = 4  # hard ceiling for any trace (CLI and local API); same node/time budgets apply
HOSTED_MAX_HOPS = 2  # serverless deployments (Vercel) stay at 2 hops to fit the function time limit

# Live fetch budget, indexed by hop depth (the last entry applies to deeper hops).
# Each page is up to 1,000 rows per endpoint (txlist, tokentx).
PAGES_BY_HOP: tuple[int, ...] = (5, 2, 1)
# Counterparties expanded per address, indexed by the expanding address's hop.
FANOUT_BY_HOP: tuple[int, ...] = (25, 10)


# Total wall-clock budget for one trace. When it runs out the trace stops expanding
# and returns the graph built so far, marked partial (stop_reason "time_budget").
DEFAULT_TIME_BUDGET_S = 35.0
STOP_REASONS = ("time_budget", "node_budget", "page_budget")


def default_time_budget() -> float:
    """``CHAINTRACE_TIME_BUDGET_S`` if it is a positive number, else 35 s."""
    raw = os.getenv("CHAINTRACE_TIME_BUDGET_S", "")
    try:
        val = float(raw)
    except ValueError:
        return DEFAULT_TIME_BUDGET_S
    return val if 0 < val <= 3600 else DEFAULT_TIME_BUDGET_S


def _budget(table: tuple[int, ...], hop: int) -> int:
    return table[min(hop, len(table) - 1)]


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
    to_contract: bool = False  # a normal tx carrying calldata: the recipient is a contract


@dataclass
class TraceResult:
    root: str
    max_hops: int
    transfers: list[Transfer] = field(default_factory=list)
    hop_of: dict[str, int] = field(default_factory=dict)
    graph: nx.MultiDiGraph = field(default_factory=nx.MultiDiGraph)
    truncated: bool = False  # node budget reached before the hop limit
    rows_rejected: int = 0  # upstream rows that failed validation
    hubs: list[str] = field(default_factory=list)  # filled their page cap; not expanded further
    busy: list[str] = field(default_factory=list)  # >= HUB_MIN_OUT_TRANSFERS sent: hub by rule, not expanded
    skipped: list[str] = field(default_factory=list)  # terminal (e.g. known entity); never fetched
    contracts: list[str] = field(default_factory=list)  # contracts / burn addresses at hop >= 1; not fetched
    api_calls: int = 0  # upstream requests made (cache hits excluded)
    time_exhausted: bool = False  # the time budget ran out before the hop limit
    root_saturated: bool = False  # the seed's own history filled its page cap
    unexpanded: list[str] = field(default_factory=list)  # queued but never fetched (time budget)
    dropped: int = 0  # counterparties left out by the node budget
    nodes_expanded: int = 0  # addresses whose history was fetched
    elapsed_s: float = 0.0
    time_budget_s: float = DEFAULT_TIME_BUDGET_S

    @property
    def stop_reason(self) -> str | None:
        """Why the trace is incomplete, most severe first; None if it is complete."""
        if self.time_exhausted:
            return "time_budget"
        if self.truncated:
            return "node_budget"
        if self.hubs or self.root_saturated:
            return "page_budget"
        return None

    @property
    def partial(self) -> bool:
        return self.stop_reason is not None

    def meta(self) -> dict[str, Any]:
        """Completeness fields carried into the case report (``case`` block)."""
        return {
            "partial": self.partial,
            "stop_reason": self.stop_reason,
            "truncated": self.truncated,
            "rows_rejected": self.rows_rejected,
            "elapsed_s": round(self.elapsed_s, 1),
            "time_budget_s": self.time_budget_s,
            "nodes_expanded": self.nodes_expanded,
            "nodes_not_expanded": len(self.unexpanded) + len(self.hubs) + self.dropped,
            "hub_addresses": list(self.hubs),
            "busy_addresses": list(self.busy),
            "hubs_not_expanded": len(self.hubs),
            "unexpanded_by_time": len(self.unexpanded),
            "dropped_by_node_budget": self.dropped,
            "terminal_not_fetched": len(self.skipped),
            "contracts_not_expanded": len(self.contracts),
            "root_saturated": self.root_saturated,
        }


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
    # calldata on a normal transaction means a contract call; only its presence is kept
    call_input = raw.get("input") if kind == "txlist" else None
    to_contract = isinstance(call_input, str) and call_input.startswith("0x") and len(call_input) > 2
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
        to_contract=to_contract,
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
        self.code_checks = 0  # eth_getCode lookups made (cache hits included)

    async def __aenter__(self) -> EtherscanFetcher:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _cache_endpoint(self, action: str, startblock: int = 0, endblock: int | None = None,
                        desc: bool = False) -> str:
        base = f"{self.chain_id}:{action}"
        if startblock > 0:
            base = f"{base}@{startblock}"
        if endblock is not None:
            base = f"{base}-{endblock}"
        return f"{base}:desc" if desc else base

    async def _request(self, action: str, address: str, page: int, startblock: int = 0,
                       endblock: int | None = None, desc: bool = False) -> list[dict[str, Any]]:
        params = {
            "chainid": self.chain_id,
            "module": "account",
            "action": action,
            "address": address,
            "startblock": max(0, int(startblock)),
            "endblock": 99999999 if endblock is None else max(0, int(endblock)),
            "page": page,
            "offset": self.page_size,
            "sort": "desc" if desc else "asc",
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

    async def is_contract(self, address: str) -> bool:
        """True if ``address`` holds contract code (an EIP-7702 delegated EOA is not a contract)."""
        if not is_address(address):
            raise ValueError("address must match ^0x[0-9a-fA-F]{40}$")
        address = address.lower()
        self.code_checks += 1
        endpoint = f"{self.chain_id}:getcode"
        cached = self.cache.get(endpoint, address, 0)
        if cached is None:
            params = {"chainid": self.chain_id, "module": "proxy", "action": "eth_getCode",
                      "address": address, "tag": "latest", "apikey": self.api_key}
            code = None
            for attempt in range(self.max_retries):
                await self.limiter.acquire()
                self.api_calls += 1
                try:
                    status, body = await self._get_capped(params)
                except httpx.TransportError:
                    status, body = 503, b""
                if status == 429 or status >= 500:
                    await asyncio.sleep(self.backoff_base * 2**attempt)
                    continue
                try:
                    data = json.loads(body) if status == 200 else {}
                except ValueError:
                    data = {}
                res = data.get("result") if isinstance(data, dict) else None
                if isinstance(res, str) and HEX_RE.fullmatch(res):
                    code = res.lower()
                    break
                if "rate limit" in str(res).lower():
                    await asyncio.sleep(self.backoff_base * 2**attempt)
                    continue
                break  # a well-formed reply without code: unknown, do not retry
            if code is None:
                raise EtherscanError(f"eth_getCode {address}: no code in reply")
            cached = [code[:20]]  # only the prefix is needed
            self.cache.set(endpoint, address, 0, cached)
        code = str(cached[0]) if cached else "0x"
        return code not in ("0x", "0x0") and not code.startswith(_DELEGATION_PREFIX)

    async def fetch_page(self, action: str, address: str, page: int, startblock: int = 0,
                         endblock: int | None = None, desc: bool = False) -> list[dict[str, Any]]:
        if not is_address(address):
            raise ValueError("address must match ^0x[0-9a-fA-F]{40}$")
        if action not in ENDPOINTS:
            raise ValueError(f"unsupported action: {action}")
        address = address.lower()
        endpoint = self._cache_endpoint(action, startblock, endblock, desc)
        cached = self.cache.get(endpoint, address, page)
        if cached is not None:  # cache hits never touch the rate limiter
            return list(cached)
        result = await self._request(action, address, page, startblock, endblock, desc)
        self.cache.set(endpoint, address, page, result)
        return result

    async def fetch_all(self, action: str, address: str, max_pages: int | None = None,
                        startblock: int = 0, endblock: int | None = None,
                        desc: bool = False) -> tuple[list[dict[str, Any]], bool]:
        """Rows for one endpoint, and whether the page cap was hit (more rows exist)."""
        cap = min(self.max_pages, max_pages) if max_pages else self.max_pages
        rows: list[dict[str, Any]] = []
        for page in range(1, cap + 1):
            batch = await self.fetch_page(action, address, page, startblock, endblock, desc)
            rows.extend(batch)
            if len(batch) < self.page_size:
                return rows, False
        return rows, True

    async def fetch_history(self, address: str, hop: int = 0, max_pages: int | None = None,
                            startblock: int = 0, endblock: int | None = None,
                            desc: bool = False) -> tuple[list[Transfer], bool]:
        """Parsed transfers for ``address`` and whether either endpoint hit its page cap."""
        (txs, full_tx), (tokens, full_tok) = await asyncio.gather(
            self.fetch_all("txlist", address, max_pages, startblock, endblock, desc),
            self.fetch_all("tokentx", address, max_pages, startblock, endblock, desc),
        )
        out: list[Transfer] = []
        for kind, rows in (("txlist", txs), ("tokentx", tokens)):
            for r in rows:
                try:
                    out.append(_parse_transfer(r, kind, hop))
                except MalformedRow:
                    self.rows_rejected += 1
        return sorted(out, key=_transfer_key), full_tx or full_tok

    async def fetch_transfers(self, address: str, hop: int = 0) -> list[Transfer]:
        return (await self.fetch_history(address, hop))[0]

    async def trace(self, root: str, max_hops: int = 2, max_fanout: int | None = None,
                    max_nodes: int = DEFAULT_MAX_NODES,
                    is_terminal: Callable[[str], bool] | None = None,
                    time_budget_s: float | None = None, check_contracts: bool = True) -> TraceResult:
        """Breadth-first outflow trace from ``root`` (1 to ``MAX_HOPS`` hops).

        Hop 0 is the root's own history; addresses receiving funds from a hop-N
        address become hop N+1. Addresses below ``max_hops`` are fetched and
        expanded; addresses at ``max_hops`` are leaves (not fetched), so every
        node in the result is at most ``max_hops`` transfers from the root.
        Live budget, per hop:

        * pages per endpoint follow ``PAGES_BY_HOP`` (5 / 2 / 1);
        * hop >= 1 addresses are fetched from the block where traced funds
          reached them (``startblock``), not their whole history;
        * counterparties are ranked by their share of the sender's outflow
          (per asset), then transfer count; at most ``FANOUT_BY_HOP`` each;
        * the root is read most-recent-first; hop >= 1 addresses are read from
          their entry block to ``HOP_WINDOW_BLOCKS`` later (rows beyond that
          window are out of scope, not a gap);
        * burn addresses are never fetched, and hop >= 1 addresses that hold
          contract code (one cached ``eth_getCode`` each, if
          ``check_contracts``) are kept as leaves: token contracts, pools and
          routers are infrastructure, not wallets, and their histories are huge;
        * an address that fills its page cap is a hub (router, exchange,
          token contract) and is not expanded further;
        * ``is_terminal`` addresses (known entities) are kept as nodes but
          never fetched: they are exits, and their histories are huge.

        At most ``max_nodes`` addresses enter the trace in total. The whole
        trace gets ``time_budget_s`` seconds (default ``CHAINTRACE_TIME_BUDGET_S``
        or 35 s): fetches still running when it ends are cancelled, and the
        graph built so far is returned with ``partial``/``stop_reason`` set,
        rather than an error.
        """
        if isinstance(max_hops, bool) or not isinstance(max_hops, int) or not 1 <= max_hops <= MAX_HOPS:
            raise ValueError(f"max_hops must be between 1 and {MAX_HOPS}")
        if not is_address(root):
            raise ValueError("root must match ^0x[0-9a-fA-F]{40}$")
        if max_nodes < 1 or (max_fanout is not None and max_fanout < 1):
            raise ValueError("max_nodes and max_fanout must be positive")
        budget = default_time_budget() if time_budget_s is None else float(time_budget_s)
        if not budget > 0:
            raise ValueError("time_budget_s must be positive")
        started = time.monotonic()
        deadline = started + budget
        root = root.lower()
        calls_before = self.api_calls
        result = TraceResult(root=root, max_hops=max_hops, time_budget_s=budget)
        result.hop_of[root] = 0
        entry_block: dict[str, int] = {root: 0}
        frontier = [root]
        seen_tx: set[tuple[str, str, str, str, str]] = set()
        for hop in range(0, max_hops):
            fetch = [a for a in frontier if a == root or not (is_terminal and is_terminal(a))]
            result.skipped.extend(a for a in frontier if a not in fetch)
            if hop > 0:
                burns = [a for a in fetch if a in BURN_ADDRESSES]
                fetch = [a for a in fetch if a not in BURN_ADDRESSES]
                if check_contracts and fetch and deadline - time.monotonic() > 0:
                    checks = {a: asyncio.ensure_future(self.is_contract(a)) for a in fetch}
                    _d, pend = await asyncio.wait(checks.values(), timeout=max(0.0, deadline - time.monotonic()))
                    for task in pend:
                        task.cancel()
                    if pend:
                        await asyncio.gather(*pend, return_exceptions=True)
                    code = {a: t.result() for a, t in checks.items()
                            if t not in pend and not t.cancelled() and t.exception() is None}
                    burns += [a for a in fetch if code.get(a)]
                    fetch = [a for a in fetch if not code.get(a)]  # unknown -> fetched as a wallet
                result.contracts.extend(burns)
            if not fetch:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                result.time_exhausted = True
                result.unexpanded.extend(fetch)
                break
            pages = _budget(PAGES_BY_HOP, hop)
            def _window(a: str) -> tuple[int, int | None, bool]:
                if a == root:
                    return 0, None, True  # most recent first
                start = entry_block.get(a, 0)
                return start, (start + HOP_WINDOW_BLOCKS if start > 0 else None), False

            tasks = {a: asyncio.ensure_future(self.fetch_history(a, hop, pages, *_window(a)))
                     for a in fetch}
            _done, pending = await asyncio.wait(tasks.values(), timeout=remaining)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
                result.time_exhausted = True
            completed: list[tuple[str, tuple[list[Transfer], bool]]] = []
            for a in fetch:  # input order, not completion order: deterministic graph
                task = tasks[a]
                if task in pending:
                    result.unexpanded.append(a)
                else:
                    completed.append((a, task.result()))  # re-raises upstream errors
            result.nodes_expanded += len(completed)
            next_frontier: list[str] = []
            for addr, (transfers, saturated) in completed:
                count: dict[str, int] = {}
                sent: dict[tuple[str, str], Decimal] = {}
                total: dict[str, Decimal] = {}
                first_block: dict[str, int] = {}
                for t in transfers:
                    key = (t.tx_hash, t.kind, t.from_addr, t.to_addr, str(t.value))
                    if key in seen_tx:
                        continue
                    seen_tx.add(key)
                    result.transfers.append(t)
                    result.graph.add_edge(
                        t.from_addr, t.to_addr, key=f"{t.tx_hash}:{t.kind}:{t.asset}",
                        tx_hash=t.tx_hash, timestamp=t.timestamp, value=str(t.value),
                        asset=t.asset, hop=hop, is_error=t.is_error, to_contract=t.to_contract,
                    )
                    if t.from_addr == addr and t.to_addr and not t.is_error and t.value > 0:
                        count[t.to_addr] = count.get(t.to_addr, 0) + 1
                        sent[(t.to_addr, t.asset)] = sent.get((t.to_addr, t.asset), Decimal(0)) + t.value
                        total[t.asset] = total.get(t.asset, Decimal(0)) + t.value
                        first_block[t.to_addr] = min(first_block.get(t.to_addr, t.block_number), t.block_number)
                if saturated and addr != root:
                    result.hubs.append(addr)
                elif saturated:
                    result.root_saturated = True
                if saturated and addr != root:
                    continue
                if addr != root and sum(count.values()) >= HUB_MIN_OUT_TRANSFERS:
                    result.busy.append(addr)  # high-volume sender: a hub by rule, not a trace gap
                    continue
                share: dict[str, Decimal] = {}
                for (cp, asset), v in sent.items():
                    s_ = v / total[asset] if total[asset] > 0 else Decimal(0)
                    if s_ > share.get(cp, Decimal(-1)):
                        share[cp] = s_
                fanout = max_fanout if max_fanout is not None else _budget(FANOUT_BY_HOP, hop)
                ranked = sorted(count, key=lambda a: (-share.get(a, Decimal(0)), -count[a], a))[:fanout]
                for i, cp in enumerate(ranked):
                    if len(result.hop_of) >= max_nodes:
                        result.truncated = True
                        result.dropped += sum(1 for c in ranked[i:] if c not in result.hop_of)
                        break
                    if cp not in result.hop_of:
                        result.hop_of[cp] = hop + 1
                        entry_block[cp] = first_block.get(cp, 0)
                        next_frontier.append(cp)
            frontier = sorted(next_frontier)
            if hop + 1 >= max_hops:
                break  # the new frontier is at max_hops: leaves, never fetched
            if result.time_exhausted:  # the rest of the queue is never fetched
                result.unexpanded.extend(a for a in frontier
                                         if not (is_terminal and is_terminal(a)))
                break
        result.transfers.sort(key=_transfer_key)
        result.rows_rejected = self.rows_rejected
        result.api_calls = self.api_calls - calls_before
        result.hubs.sort()
        result.busy.sort()
        result.skipped.sort()
        result.contracts = sorted(set(result.contracts))
        result.unexpanded = sorted(set(result.unexpanded))
        result.elapsed_s = time.monotonic() - started
        hub_set = set(result.hubs) | set(result.busy)
        contract_set = set(result.contracts)
        for node, h in result.hop_of.items():
            result.graph.add_node(node, hop=h, hub=node in hub_set, contract=node in contract_set)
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

"""FastAPI service: ``uvicorn backend.api:app``.

Endpoints
* ``POST /api/trace``  {"address": "0x...", "hops": 2} -> full case report
* ``GET  /api/samples`` -> list of bundled sample cases
* ``GET  /api/samples/{case_id}`` -> one sample case report
* ``GET  /api/health``

Security controls (see SECURITY_AUDIT.md): strict input validation, an explicit
CORS allowlist, a request-body size cap, per-client rate limiting, a concurrency
cap and time/node budgets on traces, generic upstream errors with redacted
server-side logs, and defensive response headers.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.cache import DEFAULT_CACHE_PATH, ResponseCache
from backend.entities import DEFAULT_ENTITY_DIR, load_default_registry
from backend.fetcher import (ADDRESS_RE, HOSTED_MAX_HOPS, MAX_HOPS, EtherscanError, EtherscanFetcher,
                             default_rate_per_sec, default_time_budget, redact)
from backend.fetcher import RateLimiter as UpstreamLimiter
from backend.report import build_case, compact_case

log = logging.getLogger("chaintrace.api")

DEFAULT_SAMPLES_DIR = Path("data/samples")
DEFAULT_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:4173"]
SAMPLE_ID_RE = re.compile(r"^[a-z0-9_]{1,64}$")
MAX_BODY_BYTES = 2048
TRACE_TIMEOUT_S = 120.0
TRACE_MAX_NODES = 150
MAX_CONCURRENT_TRACES = 2
RATE_LIMIT = 10  # traces per client per window
RATE_WINDOW_S = 60.0
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-site",
}


class TraceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str = Field(max_length=42)
    hops: int = Field(default=2, ge=1, le=MAX_HOPS, strict=True)  # per-app limit checked in /api/trace

    @field_validator("address")
    @classmethod
    def _check_address(cls, v: str) -> str:
        if not ADDRESS_RE.fullmatch(v):
            raise ValueError("address must match ^0x[0-9a-fA-F]{40}$")
        return v.lower()


def parse_origins(raw: str) -> list[str]:
    """Explicit http(s) origins only; wildcards and paths are rejected."""
    out: list[str] = []
    for item in (o.strip() for o in raw.split(",")):
        if not item:
            continue
        parts = urlsplit(item)
        if item == "*" or parts.scheme not in ("http", "https") or not parts.netloc \
                or "*" in item or parts.path not in ("", "/") or parts.query or parts.fragment:
            log.warning("ignoring invalid CORS origin %r", item)
            continue
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in out:
            out.append(origin)
    return out


class RateLimiter:
    """Sliding-window limiter keyed by client address (in-process)."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit, self.window_s = limit, window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self._hits) > 10_000:  # bound memory under address churn
            for k in [k for k, v in self._hits.items() if not v][:5_000]:
                del self._hits[k]
        return True


def create_app(
    cache_path: str | Path = DEFAULT_CACHE_PATH,
    entity_dir: str | Path = DEFAULT_ENTITY_DIR,
    samples_dir: str | Path = DEFAULT_SAMPLES_DIR,
    api_key: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    rate_per_sec: float | None = None,
    rate_limit: int = RATE_LIMIT,
    trace_timeout_s: float = TRACE_TIMEOUT_S,
    enable_docs: bool | None = None,
    time_budget_s: float | None = None,
    max_hops: int | None = None,
) -> FastAPI:
    if enable_docs is None:
        enable_docs = os.getenv("CHAINTRACE_ENABLE_DOCS") == "1"
    app = FastAPI(title="ChainTrace API", version="0.4.0",
                  docs_url="/docs" if enable_docs else None,
                  redoc_url=None, openapi_url="/openapi.json" if enable_docs else None)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=DEFAULT_ORIGINS + parse_origins(os.getenv("CHAINTRACE_CORS_ORIGINS", "")),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        max_age=600,
    )
    registry = load_default_registry(entity_dir)
    # 2 hops on serverless (Vercel sets VERCEL) to fit the function time limit; up to 4 locally.
    if max_hops is None:
        max_hops = HOSTED_MAX_HOPS if os.getenv("VERCEL") else MAX_HOPS
    if not 1 <= max_hops <= MAX_HOPS:
        raise ValueError(f"max_hops must be between 1 and {MAX_HOPS}")
    # The fetcher's own budget must end well before the hard timeout, so a slow
    # trace comes back as a 200 with partial data instead of a 504.
    budget = time_budget_s if time_budget_s is not None else default_time_budget()
    budget = max(1.0, min(budget, trace_timeout_s - 10.0)) if trace_timeout_s > 11 else budget
    samples = Path(samples_dir).resolve()
    limiter = RateLimiter(rate_limit, RATE_WINDOW_S)
    # One request rate for the whole app, so concurrent traces share it instead of each getting their own.
    upstream = UpstreamLimiter(default_rate_per_sec() if rate_per_sec is None else rate_per_sec)
    active = {"traces": 0}

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.method in ("POST", "PUT", "PATCH"):
            length = request.headers.get("content-length")
            if length is None or not length.isdigit():
                return JSONResponse({"detail": "Content-Length required"}, status_code=411)
            if int(length) > MAX_BODY_BYTES:
                return JSONResponse({"detail": "request body too large"}, status_code=413)
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if request.url.path.startswith("/api/trace"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def _sample_files() -> dict[str, Path]:
        if not samples.is_dir():
            return {}
        return {p.stem: p for p in sorted(samples.glob("*.json"))
                if p.is_file() and not p.is_symlink() and SAMPLE_ID_RE.fullmatch(p.stem)}

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "entities": len(registry), "max_hops": max_hops}

    @app.get("/api/samples")
    def list_samples() -> list[dict[str, Any]]:
        out = []
        for case_id, p in _sample_files().items():
            case = json.loads(p.read_text(encoding="utf-8"))
            meta = case.get("case", {})
            out.append({"id": case_id, "title": meta.get("title", case_id),
                        "description": meta.get("description", ""), "root": meta.get("root"),
                        "risk_score": case.get("risk_score"),
                        "kind": "real" if meta.get("kind") == "real" else "synthetic"})
        return out

    @app.get("/api/samples/{case_id}")
    def get_sample(case_id: str) -> dict[str, Any]:
        # Allowlist lookup: the id is matched against known files, never joined into a path.
        match = _sample_files().get(case_id) if SAMPLE_ID_RE.fullmatch(case_id) else None
        if match is None:
            raise HTTPException(status_code=404, detail="unknown sample case")
        return json.loads(match.read_text(encoding="utf-8"))

    @app.post("/api/trace")
    async def trace(req: TraceRequest, request: Request) -> dict[str, Any]:
        key = api_key if api_key is not None else os.getenv("ETHERSCAN_API_KEY", "")
        if not key and transport is None:
            raise HTTPException(status_code=503, detail="tracing is not configured on this server")
        if req.hops > max_hops:
            raise HTTPException(status_code=422, detail=f"hops must be between 1 and {max_hops} on this server; "
                                                        "run the CLI or a local API for deeper traces")
        client = request.client.host if request.client else "unknown"
        if not limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        if active["traces"] >= MAX_CONCURRENT_TRACES:
            raise HTTPException(status_code=429, detail="server busy; try again shortly")
        active["traces"] += 1
        cache: ResponseCache | None = None
        try:
            cache = ResponseCache(cache_path)
            async with EtherscanFetcher(api_key=key, cache=cache, transport=transport,
                                        limiter=upstream, read_internal=True) as f:
                result = await asyncio.wait_for(
                    f.trace(req.address, max_hops=req.hops, max_nodes=TRACE_MAX_NODES,
                            is_terminal=lambda a: registry.lookup(a) is not None,
                            time_budget_s=budget), trace_timeout_s)
        except asyncio.TimeoutError as exc:  # backstop only: the fetcher budget normally ends first
            raise HTTPException(status_code=504, detail="trace took too long; try 1 hop or a cached sample") from exc
        except EtherscanError as exc:
            log.warning("upstream error for %s: %s", req.address, redact(str(exc), key))
            raise HTTPException(status_code=502, detail="upstream Etherscan request failed") from exc
        finally:
            active["traces"] -= 1
            if cache is not None:
                cache.close()
        return compact_case(build_case(result.graph, result.root, result.max_hops, registry,
                          meta={"title": "Live trace", "source": "etherscan-v2", **result.meta()}))

    return app


def _load_env() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass


_load_env()
app = create_app()

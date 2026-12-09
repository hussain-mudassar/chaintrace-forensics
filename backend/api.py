"""FastAPI service: ``uvicorn backend.api:app --reload``.

Endpoints
* ``POST /api/trace``  {"address": "0x...", "hops": 2} -> full case report
* ``GET  /api/samples`` -> list of bundled sample cases
* ``GET  /api/samples/{case_id}`` -> one sample case report
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from backend.cache import DEFAULT_CACHE_PATH, ResponseCache
from backend.entities import DEFAULT_ENTITY_DIR, load_default_registry
from backend.fetcher import EtherscanError, EtherscanFetcher
from backend.report import build_case

DEFAULT_SAMPLES_DIR = Path("data/samples")
DEFAULT_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:4173"]
_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


class TraceRequest(BaseModel):
    address: str
    hops: int = Field(default=2, ge=1, le=3)

    @field_validator("address")
    @classmethod
    def _check_address(cls, v: str) -> str:
        v = v.strip()
        if not _ADDR_RE.match(v):
            raise ValueError("address must be a 0x-prefixed 40-hex-character Ethereum address")
        return v.lower()


def _cors_origins() -> list[str]:
    extra = [o.strip() for o in os.getenv("CHAINTRACE_CORS_ORIGINS", "").split(",") if o.strip()]
    return DEFAULT_ORIGINS + extra


def create_app(
    cache_path: str | Path = DEFAULT_CACHE_PATH,
    entity_dir: str | Path = DEFAULT_ENTITY_DIR,
    samples_dir: str | Path = DEFAULT_SAMPLES_DIR,
    api_key: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    rate_per_sec: float = 4.0,
) -> FastAPI:
    app = FastAPI(title="ChainTrace DFIR API", version="0.3.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )
    registry = load_default_registry(entity_dir)
    samples = Path(samples_dir)

    def _sample_files() -> list[Path]:
        return sorted(samples.glob("*.json")) if samples.is_dir() else []

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "entities": len(registry)}

    @app.get("/api/samples")
    def list_samples() -> list[dict[str, Any]]:
        out = []
        for p in _sample_files():
            case = json.loads(p.read_text(encoding="utf-8"))
            meta = case.get("case", {})
            out.append({"id": p.stem, "title": meta.get("title", p.stem),
                        "description": meta.get("description", ""), "root": meta.get("root"),
                        "risk_score": case.get("risk_score")})
        return out

    @app.get("/api/samples/{case_id}")
    def get_sample(case_id: str) -> dict[str, Any]:
        match = next((p for p in _sample_files() if p.stem == case_id), None)
        if match is None:
            raise HTTPException(status_code=404, detail=f"unknown sample case: {case_id}")
        return json.loads(match.read_text(encoding="utf-8"))

    @app.post("/api/trace")
    async def trace(req: TraceRequest) -> dict[str, Any]:
        key = api_key if api_key is not None else os.getenv("ETHERSCAN_API_KEY", "")
        if not key and transport is None:
            raise HTTPException(status_code=503, detail="ETHERSCAN_API_KEY is not configured on the server")
        cache = ResponseCache(cache_path)
        try:
            async with EtherscanFetcher(api_key=key, cache=cache, transport=transport,
                                        rate_per_sec=rate_per_sec) as f:
                result = await f.trace(req.address, max_hops=req.hops)
        except EtherscanError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        finally:
            cache.close()
        return build_case(result.graph, result.root, result.max_hops, registry,
                          meta={"title": "Live trace", "source": "etherscan-v2"})

    return app


def _load_env() -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass


_load_env()
app = create_app()

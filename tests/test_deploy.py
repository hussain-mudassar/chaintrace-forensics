"""Vercel deployment wiring: read-only cache fallback, entrypoint, routing config."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.cache as cache_mod
from backend.cache import ResponseCache

ROOT = Path(__file__).resolve().parent.parent


def test_cache_falls_back_when_path_not_writable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blocker = tmp_path / "ro"
    blocker.write_text("not a directory")  # mkdir under a file fails like a read-only FS
    fallback = tmp_path / "tmp" / "cache.db"
    monkeypatch.setattr(cache_mod, "FALLBACK_CACHE_PATH", fallback)
    c = ResponseCache(blocker / "data" / "cache.db")
    c.set("1:txlist", "0x" + "a" * 40, 1, [{"x": 1}])
    assert c.path == fallback and fallback.exists()
    assert c.get("1:txlist", "0x" + "a" * 40, 1) == [{"x": 1}]


def test_default_fallback_is_temp_dir() -> None:
    import tempfile
    assert cache_mod.FALLBACK_CACHE_PATH == Path(tempfile.gettempdir()) / "cache.db"


def test_vercel_entrypoint_serves_api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("CHAINTRACE_CACHE_PATH", str(tmp_path / "cache.db"))
    mod = importlib.reload(importlib.import_module("api.index"))
    client = TestClient(mod.app)
    assert client.get("/api/health").json()["status"] == "ok"
    ids = [s["id"] for s in client.get("/api/samples").json()]
    assert "case1_approval_drain_tornado" in ids
    assert mod._timeout < 60  # under the function's maxDuration


def test_vercel_json_services_and_routing() -> None:
    cfg = json.loads((ROOT / "vercel.json").read_text())
    # services mode: build/runtime keys live inside each service, not at the top level
    for key in ("functions", "installCommand", "buildCommand", "devCommand", "outputDirectory", "framework"):
        assert key not in cfg
    api, web = cfg["services"]["api"], cfg["services"]["frontend"]
    assert api["framework"] == "fastapi" and api["entrypoint"] == "api/index.py"
    assert api["functions"]["api/index.py"]["maxDuration"] == 60
    assert web["root"] == "frontend" and web["framework"] == "vite"
    # /api first, catch-all last; the frontend calls the API same-origin, so no bindings
    assert [(r["source"], r["destination"]["service"]) for r in cfg["rewrites"]] == [
        ("/api/(.*)", "api"), ("/(.*)", "frontend")]
    assert all("bindings" not in s for s in cfg["services"].values())
    csp = next(h["value"] for h in cfg["headers"][0]["headers"] if h["key"] == "Content-Security-Policy")
    assert "script-src 'self'" in csp and "connect-src 'self'" in csp

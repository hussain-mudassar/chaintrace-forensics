"""Security regression tests: injection, path traversal, XSS payloads, secrets and DoS bounds."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import cli, fetcher as fetcher_mod
from backend.api import MAX_BODY_BYTES, create_app, parse_origins
from backend.cache import ResponseCache
from backend.entities import EntityRegistry
from backend.fetcher import EtherscanError, EtherscanFetcher, clean_symbol, redact, summarize
from tests.test_fetcher import VICTIM, MockEtherscan

REPO = Path(__file__).resolve().parent.parent
SECRET = "SUPERSECRETKEY0123456789"
GOOD = "0x" + "a" * 40
XSS = '<img src=x onerror="alert(1)">'

MALICIOUS_ADDRESSES = [
    "0x' OR '1'='1",
    "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'",
    "'; DROP TABLE responses;--",
    GOOD + "\n",                      # trailing newline must not pass ($ vs fullmatch)
    GOOD + "aa",                      # too long
    "0x" + "g" * 40,                  # non-hex
    "0x" + "ａ" * 40,             # full-width 'a' (non-ASCII "hex")
    "../../etc/passwd",
    XSS,
    "",
    "0x" + "a" * 10_000,
]


def make_client(tmp_path: Path, transport: httpx.AsyncBaseTransport | None = None, **kw) -> TestClient:
    app = create_app(cache_path=tmp_path / "c.db", entity_dir=REPO / "data" / "entities",
                     samples_dir=kw.pop("samples_dir", REPO / "data" / "samples"), api_key=SECRET,
                     transport=transport or httpx.MockTransport(MockEtherscan()), rate_per_sec=0, **kw)
    return TestClient(app)


async def _run(coro):
    return await coro


def run(coro):
    return asyncio.run(_run(coro))


# ---- A03 Injection: input validation ---------------------------------------------------------

@pytest.mark.parametrize("address", MALICIOUS_ADDRESSES, ids=lambda a: repr(a)[:24])
def test_trace_rejects_malicious_addresses(tmp_path: Path, address: str) -> None:
    r = make_client(tmp_path).post("/api/trace", json={"address": address, "hops": 1})
    assert r.status_code in (413, 422)  # oversized bodies are cut off before validation
    assert XSS not in r.text or r.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize("hops", [0, 3, 4, 5, -1, 99, "2", True, 2.5, None])
def test_trace_rejects_bad_hops(tmp_path: Path, hops: object) -> None:
    # a hosted (serverless) app is limited to 2 hops
    r = make_client(tmp_path, max_hops=2).post("/api/trace", json={"address": GOOD, "hops": hops})
    assert r.status_code == 422


@pytest.mark.parametrize("hops,status", [(3, 200), (4, 200), (5, 422), (0, 422)])
def test_local_api_allows_up_to_four_hops(tmp_path: Path, hops: int, status: int) -> None:
    r = make_client(tmp_path, max_hops=4).post("/api/trace", json={"address": GOOD, "hops": hops})
    assert r.status_code == status


def test_hosted_hop_limit_follows_vercel_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERCEL", "1")
    assert make_client(tmp_path).get("/api/health").json()["max_hops"] == 2
    monkeypatch.delenv("VERCEL")
    assert make_client(tmp_path).get("/api/health").json()["max_hops"] == 4


def test_trace_rejects_unknown_fields(tmp_path: Path) -> None:
    r = make_client(tmp_path).post("/api/trace", json={"address": GOOD, "hops": 1, "max_nodes": 10**6})
    assert r.status_code == 422


def test_cache_keys_are_parameterized(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "c.db")
    evil = "x'); DROP TABLE responses; --"
    cache.set(evil, evil, 1, ["payload"])
    assert cache.get(evil, evil, 1) == ["payload"]
    assert cache.count() == 1  # table still exists and holds exactly one row
    cache.close()


@pytest.mark.parametrize("address", MALICIOUS_ADDRESSES[:4], ids=lambda a: repr(a)[:24])
def test_fetcher_rejects_bad_addresses_before_any_request(tmp_path: Path, address: str) -> None:
    mock = MockEtherscan()
    f = EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"), transport=httpx.MockTransport(mock),
                         rate_per_sec=0)
    with pytest.raises(ValueError):
        run(f.trace(address, max_hops=1))
    with pytest.raises(ValueError):
        run(f.fetch_page("txlist", address, 1))
    with pytest.raises(ValueError):
        run(f.fetch_page("txlist'--", GOOD, 1))
    assert mock.calls == []


def test_cli_rejects_malicious_address(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        cli.main(["trace", "0x' OR 1=1--", "--cache", str(tmp_path / "c.db")])


# ---- A01 Broken access control: path traversal / IDOR on samples -----------------------------

@pytest.mark.parametrize("case_id", [
    "../backend/api", "..%2F..%2Fetc%2Fpasswd", "%2e%2e%2f%2e%2e%2fREADME", "....//....//etc/passwd",
    "case1_approval_drain_tornado.json", "CASE1_APPROVAL_DRAIN_TORNADO", "/etc/passwd", "a" * 65,
    "case1_approval_drain_tornado%00", ".env",
])
def test_samples_path_traversal(tmp_path: Path, case_id: str) -> None:
    r = make_client(tmp_path).get(f"/api/samples/{case_id}")
    assert r.status_code == 404
    assert "root:" not in r.text and "ETHERSCAN" not in r.text


def test_samples_ignores_symlinks_out_of_dir(tmp_path: Path) -> None:
    samples = tmp_path / "samples"
    samples.mkdir()
    shutil.copy(REPO / "data" / "samples" / "case3_benign_control.json", samples / "ok.json")
    secret = tmp_path / "secret.json"
    secret.write_text('{"secret": true}')
    (samples / "leak.json").symlink_to(secret)
    c = make_client(tmp_path, samples_dir=samples)
    assert [s["id"] for s in c.get("/api/samples").json()] == ["ok"]
    assert c.get("/api/samples/leak").status_code == 404
    assert c.get("/api/samples/ok").status_code == 200


# ---- A02 / A09 Secrets: API key never leaks ----------------------------------------------------

@pytest.mark.parametrize("response", [
    httpx.Response(403, text="forbidden"),
    httpx.Response(200, text="<html>not json</html>"),
    httpx.Response(200, json={"status": "0", "message": "NOTOK", "result": f"Invalid API Key apikey={SECRET}"}),
])
def test_api_key_never_in_errors(response: httpx.Response) -> None:
    f = EtherscanFetcher(api_key=SECRET, cache=ResponseCache(":memory:"),
                         transport=httpx.MockTransport(lambda r: response), rate_per_sec=0, backoff_base=0)
    with pytest.raises(EtherscanError) as exc:
        run(f.fetch_page("txlist", GOOD, 1))
    assert SECRET not in str(exc.value)


def test_api_upstream_error_is_generic_and_logs_redacted(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(
        200, json={"status": "0", "message": "NOTOK", "result": f"bad key {SECRET}"}))
    with caplog.at_level(logging.WARNING, logger="chaintrace.api"):
        r = make_client(tmp_path, transport).post("/api/trace", json={"address": GOOD, "hops": 1})
    assert r.status_code == 502
    assert r.json() == {"detail": "upstream Etherscan request failed"}
    assert SECRET not in r.text and SECRET not in caplog.text and "REDACTED" in caplog.text


def test_redact() -> None:
    url = f"https://api.etherscan.io/v2/api?chainid=1&apikey={SECRET}&page=1"
    assert SECRET not in redact(url) and "apikey=REDACTED&page=1" in redact(url)
    assert redact(f"key is {SECRET}", SECRET) == "key is REDACTED"


# ---- Untrusted upstream data: malformed rows, spoofed tokens, XSS payloads -------------------

def _rows_transport(txlist: list[dict], tokentx: list[dict]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        rows = (txlist if p["action"] == "txlist" else tokentx) if p["address"] == GOOD else []
        if not rows or p["page"] != "1":
            return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": rows})
    return httpx.MockTransport(handler)


def _tx(**over) -> dict:
    row = {"hash": "0x" + "1" * 64, "timeStamp": "1700000000", "blockNumber": "1", "from": GOOD,
           "to": "0x" + "b" * 40, "value": "1000000000000000000", "isError": "0"}
    row.update(over)
    return row


def test_malformed_rows_are_skipped_and_counted() -> None:
    bad = [_tx(value="NaN"), _tx(value="1e999999999"), _tx(value="-5"), _tx(value="Infinity"),
           _tx(to=XSS), _tx(hash=XSS), _tx(timeStamp="abc"), _tx(**{"from": "0x' OR 1=1"}), "not-a-dict",
           _tx(value="9" * 79)]
    good = [_tx(hash="0x" + "2" * 64)]
    f = EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"),
                         transport=_rows_transport(bad + good, []), rate_per_sec=0)
    result = run(f.trace(GOOD, max_hops=1))
    assert [t.tx_hash for t in result.transfers] == ["0x" + "2" * 64]
    assert result.rows_rejected == len(bad)


def test_spoofed_token_symbol_does_not_merge_with_native_eth() -> None:
    fake = {"hash": "0x" + "3" * 64, "timeStamp": "1700000100", "blockNumber": "2", "from": GOOD,
            "to": "0x" + "c" * 40, "value": "1000000000000000000000", "tokenSymbol": "ETH",
            "tokenDecimal": "18", "contractAddress": "0x" + "d" * 40}
    f = EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"),
                         transport=_rows_transport([_tx()], [fake]), rate_per_sec=0)
    result = run(f.trace(GOOD, max_hops=1))
    s = summarize(GOOD, result.transfers)
    assert s.eth_outflow == Decimal(1)  # the fake 1,000 "ETH" token is not counted as ETH
    assert s.token_outflow == {f"ETH:{'0x' + 'd' * 40}": Decimal(1000)}


def test_token_symbol_sanitized() -> None:
    assert clean_symbol("US\u0000DT\n‮<script>") == "USDT<script>"[:24]
    assert len(clean_symbol("A" * 500)) == 24
    assert clean_symbol(None) == "UNKNOWN" and clean_symbol("   ") == "UNKNOWN"


def test_entity_labels_sanitized() -> None:
    reg = EntityRegistry()
    assert reg.add("0x" + "e" * 40, "Phish\r\n## injected\x00 " + "x" * 300, "darklist", "src\n")
    ent = reg.lookup("0x" + "e" * 40)
    assert "\n" not in ent.label and "\x00" not in ent.label and len(ent.label) <= 120
    assert ent.source == "src"
    assert reg.add(None, "x", "darklist", "t") is False  # type: ignore[arg-type]


# ---- A04 Insecure design / resource exhaustion -----------------------------------------------

def _wide_transport(width: int = 30) -> httpx.MockTransport:
    """Every address pays `width` fresh children: unbounded BFS would explode."""
    def child(parent: str, i: int) -> str:
        return "0x" + hashlib.sha256(f"{parent}{i}".encode()).hexdigest()[:40]

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        if p["action"] != "txlist" or p["page"] != "1":
            return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})
        a = p["address"].lower()
        rows = [_tx(hash="0x" + hashlib.sha256(f"{a}{i}".encode()).hexdigest(), **{"from": a, "to": child(a, i)})
                for i in range(width)]
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": rows})
    return httpx.MockTransport(handler)


def test_trace_node_budget() -> None:
    f = EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"), transport=_wide_transport(),
                         rate_per_sec=0)
    result = run(f.trace(GOOD, max_hops=2, max_nodes=40))
    assert len(result.hop_of) <= 40 and result.truncated is True
    assert f.api_calls <= 2 * 40 + 2


def test_response_size_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetcher_mod, "MAX_RESPONSE_BYTES", 1024)
    big = httpx.MockTransport(lambda r: httpx.Response(
        200, json={"status": "1", "message": "OK", "result": [_tx()] * 200}))
    f = EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"), transport=big, rate_per_sec=0)
    with pytest.raises(EtherscanError, match="too large|exceeds"):
        run(f.fetch_page("txlist", GOOD, 1))


def test_response_size_cap_without_content_length(monkeypatch: pytest.MonkeyPatch) -> None:
    """A chunked/streamed body with no declared length is cut off while reading."""
    monkeypatch.setattr(fetcher_mod, "MAX_RESPONSE_BYTES", 1024)

    class Chunked(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(100):
                yield b"x" * 512

    t = httpx.MockTransport(lambda r: httpx.Response(200, stream=Chunked()))
    f = EtherscanFetcher(api_key="k", cache=ResponseCache(":memory:"), transport=t, rate_per_sec=0)
    with pytest.raises(EtherscanError, match="exceeds"):
        run(f.fetch_page("txlist", GOOD, 1))


def test_request_body_size_limit(tmp_path: Path) -> None:
    body = json.dumps({"address": GOOD, "hops": 1, "pad": "x" * (MAX_BODY_BYTES * 2)})
    r = make_client(tmp_path).post("/api/trace", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_rate_limit(tmp_path: Path) -> None:
    c = make_client(tmp_path, rate_limit=2)
    codes = [c.post("/api/trace", json={"address": VICTIM, "hops": 1}).status_code for _ in range(4)]
    assert codes == [200, 200, 429, 429]


def test_trace_timeout(tmp_path: Path) -> None:
    class Slow(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(5)
            return httpx.Response(200, json={"status": "1", "message": "OK", "result": []})

    r = make_client(tmp_path, Slow(), trace_timeout_s=0.2).post("/api/trace", json={"address": GOOD, "hops": 1})
    assert r.status_code == 504


# ---- A05 Security misconfiguration -----------------------------------------------------------

def test_security_headers_and_docs_disabled(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    r = c.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404
    t = c.post("/api/trace", json={"address": VICTIM, "hops": 1})
    assert t.headers["cache-control"] == "no-store"


def test_cors_origin_parsing() -> None:
    raw = "*, https://ok.example.com, javascript:alert(1), https://*.evil.com, https://a.com/path, " \
          "http://localhost:3000, ftp://x.com, https://ok.example.com/"
    assert parse_origins(raw) == ["https://ok.example.com", "http://localhost:3000"]


def test_cors_rejects_unlisted_origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAINTRACE_CORS_ORIGINS", "*")
    c = make_client(tmp_path)
    r = c.options("/api/trace", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers
    ok = c.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-credentials" not in ok.headers


# ---- XSS: frontend helpers (run with node when available) ------------------------------------

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_frontend_sanitizers() -> None:
    script = """
    import { mdText, mdCode, safeFilename, safeHttpUrl, assetLabel } from "./frontend/src/sanitize.js";
    import { toMarkdown } from "./frontend/src/exportReport.js";
    const xss = '<img src=x onerror="alert(1)">';
    const A = (c) => "0x" + c.repeat(40);
    const report = { root: A("a"), case: { title: xss, max_hops: 1, description: "[x](javascript:alert(1)) | a" },
      summary: { outflow: { [xss + ":" + A("b")]: "1" }, inflow: {} }, risk_score: 1,
      findings: [{ severity: "high", heuristic_id: "FANOUT", hop_depth: 0, confidence: 0.9, description: xss,
        evidence: [{ role: "x|y", timestamp: 1, tx_hash: "0x`ab`|", from: A("a"), to: A("b"), value: "1", asset: xss }] }],
      entity_hits: [{ category: "darklist", label: xss, address: A("c"), hop_depth: 1, first_exit_tx: "0xab",
        time_from_seed_s: 1, total_in: {}, source: "javascript:alert(1)" }], timeline: [] };
    console.log(JSON.stringify({
      mdText: mdText(xss + "|\\n[a](b)"), mdCode: mdCode("0xab`|<b>"), file: safeFilename("../../etc/passwd"),
      fileEmpty: safeFilename("///"), js: safeHttpUrl("javascript:alert(1)"), data: safeHttpUrl("data:text/html,x"),
      https: safeHttpUrl("https://github.com/x"), asset: assetLabel("USDT:" + A("d")),
      md: toMarkdown(report) }));
    """
    out = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=REPO, capture_output=True,
                         text=True, timeout=60, check=True)
    r = json.loads(out.stdout)
    for key in ("mdText", "md"):
        assert "<img" not in r[key] and "](" not in r[key]
    assert "|" not in r["mdText"] and "\n" not in r["mdText"]
    assert r["mdCode"] == "`0xabb`"
    assert r["file"] == "etcpasswd" and r["fileEmpty"] == "report"
    assert r["js"] is None and r["data"] is None and r["https"] == "https://github.com/x"
    assert r["asset"] == "USDT·0xdddd…dddd"
    # every table row keeps its column count despite '|' in untrusted values
    rows = [line for line in r["md"].splitlines() if line.startswith("| ") and "Role" not in line]
    assert rows and all(line.count("|") == 7 for line in rows if line.count("`") >= 2)


def test_no_raw_html_sinks_in_frontend() -> None:
    src = "\n".join(p.read_text() for p in (REPO / "frontend" / "src").glob("*.js*"))
    for sink in ("dangerouslySetInnerHTML", ".innerHTML", "outerHTML", "insertAdjacentHTML", "eval(",
                 "new Function", "document.write"):
        assert sink not in src, sink


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_etherscan_links_only_for_exact_hashes() -> None:
    script = """
    import { etherscanUrl } from "./frontend/src/sanitize.js";
    const A = "0x" + "Ab".repeat(20), T = "0x" + "c".repeat(64);
    console.log(JSON.stringify([etherscanUrl(A), etherscanUrl(T), etherscanUrl(T + "/../x"),
      etherscanUrl("javascript:alert(1)"), etherscanUrl("0x" + "a".repeat(39)), etherscanUrl(null)]));
    """
    out = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=REPO, capture_output=True,
                         text=True, timeout=60, check=True)
    r = json.loads(out.stdout)
    assert r[0] == "https://etherscan.io/address/0x" + "ab" * 20
    assert r[1] == "https://etherscan.io/tx/0x" + "c" * 64
    assert r[2:] == [None, None, None, None]

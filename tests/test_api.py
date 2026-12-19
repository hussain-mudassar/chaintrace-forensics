"""Tests for the FastAPI service, using bundled samples and a mocked Etherscan."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from tests.test_fetcher import DRAINER, USDT, VICTIM, MockEtherscan

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def mock() -> MockEtherscan:
    return MockEtherscan()


@pytest.fixture
def client(tmp_path: Path, mock: MockEtherscan) -> TestClient:
    app = create_app(cache_path=tmp_path / "c.db", entity_dir=REPO / "data" / "entities",
                     samples_dir=REPO / "data" / "samples", api_key="test",
                     transport=httpx.MockTransport(mock), rate_per_sec=0)
    return TestClient(app)


def test_list_samples(client: TestClient) -> None:
    r = client.get("/api/samples")
    assert r.status_code == 200
    cases = {c["id"]: c for c in r.json()}
    synth = {c for c in cases if not c.startswith("real_")}
    assert synth == {"case1_approval_drain_tornado", "case2_peeling_chain_bridge", "case3_benign_control"}
    assert all(c.startswith("real_") for c in set(cases) - synth)
    assert cases["case3_benign_control"]["risk_score"] == 0
    assert cases["case1_approval_drain_tornado"]["risk_score"] > cases["case2_peeling_chain_bridge"]["risk_score"] > 0


@pytest.mark.parametrize("case_id,expected", [
    ("case1_approval_drain_tornado", {"ENTITY_MATCH", "FANOUT", "RAPID_EXIT"}),
    ("case2_peeling_chain_bridge", {"ENTITY_MATCH", "PEELING_CHAIN"}),
    ("case3_benign_control", set()),
])
def test_sample_detail(client: TestClient, case_id: str, expected: set[str]) -> None:
    case = client.get(f"/api/samples/{case_id}").json()
    assert {f["heuristic_id"] for f in case["findings"]} == expected
    assert case["case"]["synthetic"] is True
    node_ids = {n["id"] for n in case["graph"]["nodes"]}
    assert all(e["source"] in node_ids and e["target"] in node_ids for e in case["graph"]["edges"])
    ts = [e["timestamp"] for e in case["timeline"]]
    assert ts == sorted(ts)


def test_unknown_sample_404(client: TestClient) -> None:
    assert client.get("/api/samples/nope").status_code == 404


def test_trace_mocked(client: TestClient, mock: MockEtherscan) -> None:
    r = client.post("/api/trace", json={"address": VICTIM.upper().replace("0X", "0x"), "hops": 2})
    assert r.status_code == 200
    case = r.json()
    assert case["root"] == VICTIM
    roles = {n["id"]: n["role"] for n in case["graph"]["nodes"]}
    assert roles[VICTIM] == "seed" and roles[DRAINER] == "flagged"
    assert any(e["tx_hash"] == "0x02" and e["value"] == "3" for e in case["graph"]["edges"])
    assert not any(e["tx_hash"] == "0x03" for e in case["graph"]["edges"])  # reverted tx dropped
    assert [f["heuristic_id"] for f in case["findings"]] == ["RAPID_EXIT"]
    assert case["summary"]["outflow"] == {"ETH": "3", f"USDT:{USDT}": "2500"}
    assert case["case"]["total_findings"] == 1 and case["case"]["display_truncated"] is False
    calls = len(mock.calls)
    assert client.post("/api/trace", json={"address": VICTIM, "hops": 2}).status_code == 200
    assert len(mock.calls) == calls  # second request served from the SQLite cache


@pytest.mark.parametrize("body", [{"address": "0x123", "hops": 2}, {"address": VICTIM, "hops": 5}])
def test_trace_validation(client: TestClient, body: dict) -> None:
    assert client.post("/api/trace", json=body).status_code == 422


def test_trace_without_key_is_503(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ETHERSCAN_API_KEY", raising=False)
    app = create_app(cache_path=tmp_path / "c.db", samples_dir=REPO / "data" / "samples")
    r = TestClient(app).post("/api/trace", json={"address": VICTIM, "hops": 1})
    assert r.status_code == 503


def test_cors_preflight(client: TestClient) -> None:
    r = client.options("/api/trace", headers={"Origin": "http://localhost:5173",
                                              "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"

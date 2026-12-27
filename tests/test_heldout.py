"""Held-out protocol: statistics against known values, frozen files, one-run lock, control sampler, label modes.

No test prints or compares held-out addresses directly: only counts are asserted, so a failure cannot show one.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from research import benchmark, heldout_run as hr, sample_heldout_controls as shc
from research.heldout_stats import bootstrap_differences, mcnemar_exact, paired, scores, wilson
from research.heldout_worker import trace_wallet
from research.make_heldout import USED, main as make_heldout, used_addresses
from tests.test_fetcher import DRAINER, ETH, MIXER, VICTIM, MockEtherscan, tx

ROOT = Path(__file__).resolve().parent.parent
HELDOUT_SHA = "500148921e1035ee4157f037885d2fd8ef439719ae0302f69371582fc614f0a4"


# ---- statistics ----------------------------------------------------------------------------

@pytest.mark.parametrize(("k", "n", "low", "high"), [
    (8, 50, 0.0834, 0.2851), (0, 10, 0.0, 0.2775), (10, 10, 0.7225, 1.0), (5, 10, 0.2366, 0.7634)])
def test_wilson_known_values(k: int, n: int, low: float, high: float) -> None:
    ci = wilson(k, n)
    assert ci is not None and ci == pytest.approx((low, high), abs=5e-5)


def test_wilson_edges() -> None:
    assert wilson(0, 0) is None
    with pytest.raises(ValueError):
        wilson(3, 2)


@pytest.mark.parametrize(("b", "c", "p"), [
    (0, 0, 1.0), (5, 5, 1.0), (0, 5, 0.0625), (10, 2, 158 / 4096), (2, 10, 158 / 4096), (0, 10, 2 / 1024)])
def test_mcnemar_exact_known_values(b: int, c: int, p: float) -> None:
    assert mcnemar_exact(b, c) == pytest.approx(p)


def test_scores_and_paired_counts() -> None:
    s = scores([True, True, False, False], [True, False, False, False, False])
    assert (s["tp"], s["fp"], s["fn"], s["tn"]) == (2, 1, 2, 4)
    assert s["recall"]["rate"] == 0.5 and s["precision"]["rate"] == 0.6667
    assert s["false_positive_rate"]["rate"] == 0.2
    assert scores([False], [False])["precision"] == {"k": 0, "n": 0, "rate": None, "wilson95": None}
    p = paired([True, True, False, False], [True, False, True, False])
    assert (p["both"], p["only_old"], p["only_new"], p["neither"]) == (1, 1, 1, 1)
    with pytest.raises(ValueError):
        paired([True], [])


def test_bootstrap_differences() -> None:
    same = bootstrap_differences([(True, True)] * 5 + [(False, False)] * 5, [[(False, False)] * 10], reps=200)
    assert same["recall"] == {"new_minus_old": 0.0, "bootstrap95": [0.0, 0.0]}
    drainers = [(False, True)] * 30 + [(False, False)] * 70
    controls = [[(False, False)] * 50, [(False, True)] * 5 + [(False, False)] * 45]
    d = bootstrap_differences(drainers, controls, reps=4000)
    assert d["recall"]["new_minus_old"] == 0.3 and d["false_positive_rate"]["new_minus_old"] == 0.05
    low, high = d["recall"]["bootstrap95"]  # normal approximation: 0.3 +- 1.96 * 0.0458
    assert low == pytest.approx(0.21, abs=0.02) and high == pytest.approx(0.39, abs=0.02)
    assert d["precision"]["new_minus_old"] is None and d["replicates_without_precision"] == 4000
    assert d == bootstrap_differences(drainers, controls, reps=4000)  # fixed seed


# ---- frozen darklisted half ----------------------------------------------------------------

def test_heldout_file_is_frozen_and_disjoint() -> None:
    raw = (ROOT / "research/heldout_v3.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == HELDOUT_SHA
    d = json.loads(raw)
    wallets = {a.lower() for a in d["drainer"] + d["reserve"]}
    counts = (len(d["drainer"]), len(d["reserve"]), len(wallets), len(wallets & used_addresses(ROOT)))
    assert counts == (200, 100, 300, 0)


def _fake_repo(tmp_path: Path) -> tuple[Path, Path]:
    repo, lists = tmp_path / "repo", tmp_path / "lists"
    lists.mkdir()
    used = "0x" + "1" * 40
    (lists / "mew_addresses-darklist.json").write_text(json.dumps(
        [{"address": used, "comment": "Fake sale evil.example"}, {"address": "0x" + "2" * 40, "comment": "evil.example"}]))
    (lists / "forta_phishing_scams.csv").write_text("address,etherscan_tag,is_contract\n" + "".join(
        f"0x{i:040x},Fake_Phishing{i},False\n" for i in range(100, 130)))
    for f in USED:
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_text(used)
    (repo / "research/splits.json").write_text(json.dumps({
        "entity_list_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in lists.iterdir()},
        "tune": {"drainer": [used]}}))
    return repo, lists


def test_make_heldout_is_reproducible_and_silent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo, lists = _fake_repo(tmp_path)
    args = ["--repo", str(repo), "--lists", str(lists), "--n", "10", "--reserve", "5", "--out"]
    assert make_heldout([*args, str(tmp_path / "a.json")]) == 0 and make_heldout([*args, str(tmp_path / "b.json")]) == 0
    assert (tmp_path / "a.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    assert not re.search(r"0x[0-9a-fA-F]{40}", capsys.readouterr().out)
    d = json.loads((tmp_path / "a.json").read_text())
    assert "0x" + "2" * 40 not in d["drainer"] + d["reserve"]  # shares a campaign with a used wallet
    with pytest.raises(FileExistsError):
        make_heldout([*args, str(tmp_path / "a.json")])
    (lists / "forta_phishing_scams.csv").write_text("address\n")
    with pytest.raises(SystemExit, match="pinned"):
        make_heldout([*args, str(tmp_path / "c.json")])


# ---- control sampler -----------------------------------------------------------------------

class Chain:
    """One sender per block; behaviour depends on the block number, so every filter is exercised."""

    def __init__(self) -> None:
        self.calls = 0
        self.fail_after: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            return httpx.Response(503)
        p = request.url.params
        if p["action"] == "eth_getBlockByNumber":
            n = int(p["tag"], 16)
            return self._ok({"transactions": [{"from": f"0x{n:040x}", "hash": f"0x{n:064x}"}] if n % 7 else []})
        n = int(p["address"], 16)
        if p["action"] == "eth_getCode":
            return self._ok("0x60" if n % 7 == 1 else "0x")
        if p["action"] == "eth_getTransactionCount":
            return self._ok(hex(5000 if n % 7 == 2 else 4999))
        assert (p["page"], p["offset"]) == ("5000", "1")
        if n % 7 == 3 and p["action"] == "tokentx":
            return httpx.Response(200, json={"status": "1", "message": "OK", "result": [{}]})
        return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})

    @staticmethod
    def _ok(result: Any) -> httpx.Response:
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": result})


def _sample(chain: Chain, progress: Path, forbidden: set[str]) -> dict[str, Any]:
    client = httpx.Client(transport=httpx.MockTransport(chain))
    call = shc.make_call(client, "SECRETKEY", rate=0, retries=2, backoff=0)
    return shc.sample(call, forbidden, progress, {"version": "t"}, n=6, reserve=3, pool=200)


def test_control_sampler_filters_and_resumes(tmp_path: Path) -> None:
    whole = _sample(Chain(), tmp_path / "a.jsonl", set())
    for name, low, high, _seed in shc.ERAS:
        era = whole[name]
        assert (len(era["control"]), len(era["reserve"])) == (6, 3)
        assert all(low <= x["block"] <= high and x["block"] % 7 >= 4 for x in era["control"] + era["reserve"])
    broken = Chain()
    broken.fail_after = 40
    with pytest.raises(shc.Upstream) as err:
        _sample(broken, tmp_path / "b.jsonl", set())
    assert "SECRETKEY" not in str(err.value)
    with (tmp_path / "b.jsonl").open("a") as fh:
        fh.write('{"era": "cut o')  # a crash in the middle of a line
    assert _sample(Chain(), tmp_path / "b.jsonl", set()) == whole
    done = Chain()
    assert _sample(done, tmp_path / "b.jsonl", set()) == whole and done.calls == 0

    banned = whole[shc.ERAS[0][0]]["control"][0]["address"]
    again = _sample(Chain(), tmp_path / "c.jsonl", {banned})
    assert banned not in {x["address"] for e in again.values() for x in e["control"] + e["reserve"]}
    with pytest.raises(SystemExit, match="different configuration"):
        shc.read_progress(tmp_path / "c.jsonl", {"version": "other"})


# ---- one-run protocol ----------------------------------------------------------------------

def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                           *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    """A small repository with a committed manifest, and clean checkouts of two commits."""
    root = tmp_path / "main"
    (root / "data/entities").mkdir(parents=True)
    (root / "research").mkdir()
    (root / ".gitignore").write_text("data/*.db\n")
    (root / hr.WALLETS).write_text(json.dumps({"drainer": [f"0x{i:040x}" for i in range(1, 5)], "reserve": []}))
    (root / hr.CONTROLS).write_text(json.dumps({"eras": {
        e: {"control": [{"address": f"0x{b + i:040x}"} for i in range(3)], "reserve": []} for e, b in (("era_a", 100), ("era_b", 200))}}))
    (root / hr.LABELS).write_text(json.dumps({"entities": [{"address": "0x" + "a" * 40, "category": "mixer"}]}))
    for f in hr.PROTOCOL:
        (root / f).write_text("x")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "old")
    old = _git(root, "rev-parse", "HEAD")
    (root / hr.LABELS).write_text(json.dumps({"entities": [{"address": "0x" + x * 40, "category": "mixer"} for x in "ab"]}))
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "new")
    new = _git(root, "rev-parse", "HEAD")
    trees = {}
    for arm, commit in (("old", old), ("new", new)):
        trees[arm] = tmp_path / arm
        _git(tmp_path, "clone", "-q", str(root), str(trees[arm]))
        _git(trees[arm], "checkout", "-q", commit)
    (root / hr.MANIFEST).write_text(json.dumps(hr.make_manifest(root, old, new, 40, 40, 4.0, True)))
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "manifest")
    return root, trees


def _fake_trace(arm: str, address: str) -> dict[str, Any]:
    n = int(address, 16)
    flagged = n in {"old": {1}, hr.LABEL_ARM: {1, 2}, "new": {1, 2, 3, 200}}[arm]
    return {"risk_score": 50 if flagged else 0, "outbound_transfers": int(n != 4), "is_contract": n == 2,
            "stop_reason": None, "heuristics": ["FANOUT"] if flagged else [], "rows_rejected": int(n == 3),
            "root_saturated": n == 200, "requests": 10, "from_cache": 4, "api_calls": 6,
            "risk_score_without_privacy_tools": 50 if flagged and (arm == "old" or n != 3) else 0,
            "internal_status": "not_read" if arm != "new" else "failed" if n == 1 else "ok"}


def test_full_run_report_and_no_second_run(repo: tuple[Path, dict[str, Path]]) -> None:
    root, trees = repo
    r = hr.run(root, trees, False, tracer=_fake_trace, probe=lambda: True, reps=200)
    old, new = r["versions"]["old"], r["versions"]["new"]
    assert (old["tp"], old["fp"], old["fn"], old["tn"]) == (1, 0, 3, 6)
    assert (new["tp"], new["fp"], new["fn"], new["tn"]) == (3, 1, 1, 5)
    assert new["false_positive_rate_by_era"]["era_a"]["k"] == 0 and new["false_positive_rate_by_era"]["era_b"]["k"] == 1
    assert new["subsets"]["with_outflows"]["recall"]["n"] == 3 and new["subsets"]["contracts"]["recall"]["n"] == 1
    assert new["traces"]["drainer"]["internal_status"] == {"failed": 1, "ok": 3}
    assert old["traces"]["drainer"]["internal_status"] == {"not_read": 4}
    assert new["traces"]["drainer"]["rows_rejected"] == 1 and new["traces"]["control"]["saturated_wallets_scored"] == 1
    assert old["traces"]["control"]["requests"] == {"requests": 60, "from_cache": 24, "api_calls": 36}
    assert old["privacy_tool_labels"]["drainer"] == {"flagged_only_because_of_them": 0, "score_changed_by_them": 0}
    assert new["privacy_tool_labels"]["drainer"] == {"flagged_only_because_of_them": 1, "score_changed_by_them": 1}
    assert set(r["versions"]) == {"old", "new"}
    sec = r["secondary"]
    assert sec[hr.LABEL_ARM]["tp"] == 2 and sec["effect_of_labels"]["differences"]["recall"]["new_minus_old"] == 0.25
    assert sec["effect_of_code"]["paired"]["recall"]["only_new"] == 1
    arms = r["manifest"]["arms"]
    assert arms["old"]["label_sha256"] != arms["new"]["label_sha256"] == arms[hr.LABEL_ARM]["label_sha256"]
    assert (arms["old"]["label_entries"], arms[hr.LABEL_ARM]["code"]) == (1, "old")
    assert r["paired"]["recall"]["only_new"] == 2 and r["paired"]["recall"]["mcnemar_exact_p"] == 0.5
    assert r["manifest"]["settings"]["read_internal"] == {"old": False, "new": True} and r["labels"] == "clean"
    text = (root / hr.RESULT).read_text()
    assert not re.search(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])", text) and json.loads(text) == r
    assert "recall new - old: 0.5" in hr.summary_text(r)
    for resume in (False, True):
        with pytest.raises(SystemExit, match="already been scored"):
            hr.run(root, trees, resume, tracer=_fake_trace)
    _git(root, "add", ".")  # deleting a committed result does not reopen the set
    _git(root, "commit", "-qm", "result")
    for f in (hr.RESULT, hr.LOCK, hr.JOURNAL):
        (root / f).unlink()
    with pytest.raises(SystemExit, match="already been scored"):
        hr.run(root, trees, False, tracer=_fake_trace)


def test_outage_stops_the_run_and_resume_skips_settled_wallets(repo: tuple[Path, dict[str, Path]]) -> None:
    root, trees = repo
    seen: list[tuple[str, str]] = []

    def dies(arm: str, address: str) -> dict[str, Any]:
        assert (root / hr.LOCK).exists()  # the lock comes before the first request
        if len(seen) == 7:
            raise hr.TraceFailed("no answer")
        seen.append((arm, address))
        return _fake_trace(arm, address)

    with pytest.raises(SystemExit, match="--resume"):
        hr.run(root, trees, False, tracer=dies, probe=lambda: False)
    assert not (root / hr.RESULT).exists()
    with pytest.raises(SystemExit, match="unfinished run"):
        hr.run(root, trees, False, tracer=_fake_trace)

    def rest(arm: str, address: str) -> dict[str, Any]:
        assert (arm, address) not in seen
        seen.append((arm, address))
        return _fake_trace(arm, address)

    r = hr.run(root, trees, True, tracer=rest, probe=lambda: True, reps=50)
    assert len(seen) == len(set(seen)) == 30
    assert r["versions"]["new"]["tp"] == 3 and r["versions"]["new"]["traces"]["drainer"]["failed_traces"] == 0


def test_failures_are_retried_then_count_as_not_flagged(repo: tuple[Path, dict[str, Path]]) -> None:
    root, trees = repo
    tries: dict[int, int] = {}

    def flaky(arm: str, address: str) -> dict[str, Any]:
        n = int(address, 16)
        if arm == "new" and n in (1, 2):
            tries[n] = tries.get(n, 0) + 1
            if n == 1 or tries[n] < 3:
                raise hr.TraceFailed("upstream")
        return _fake_trace(arm, address)

    r = hr.run(root, trees, False, tracer=flaky, probe=lambda: True, reps=50)
    assert tries == {1: 3, 2: 3}
    new = r["versions"]["new"]
    assert (new["tp"], new["fn"]) == (2, 2) and new["recall"]["n"] == 4  # the failed wallet stays in
    assert new["traces"]["drainer"]["failed_traces"] == 1


def test_lock_is_exclusive(repo: tuple[Path, dict[str, Path]]) -> None:
    root, _trees = repo
    with hr.take_lock(root, False):
        with pytest.raises(SystemExit, match="another run holds the lock"):
            hr.take_lock(root, True)
    (root / hr.LOCK).unlink()
    with pytest.raises(SystemExit, match="lock is missing"):
        hr.take_lock(root, False)


@pytest.mark.parametrize("what", ["wallets", "arm_labels", "late_arm", "uncommitted", "tree_commit", "tree_dirty"])
def test_run_refuses_unpinned_inputs(repo: tuple[Path, dict[str, Path]], what: str) -> None:
    root, trees = repo
    if what == "wallets":
        path = root / hr.WALLETS
        path.write_text(path.read_text() + "\n")
        _git(root, "commit", "-qam", "change")
    elif what == "arm_labels":
        path = trees["old"] / hr.LABELS
        path.write_text(path.read_text() + "\n")
    elif what == "late_arm":  # an arm nobody declared
        manifest = json.loads((root / hr.MANIFEST).read_text())
        manifest["arms"]["extra"] = manifest["arms"]["new"]
        (root / hr.MANIFEST).write_text(json.dumps(manifest))
        _git(root, "commit", "-qam", "change")
    elif what == "uncommitted":
        path = root / hr.MANIFEST
        path.write_text(path.read_text() + "\n")
    elif what == "tree_commit":
        trees = {"old": trees["new"], "new": trees["new"]}
    else:
        (trees["new"] / "patch.py").write_text("x")
    match = {"wallets": "differs from the manifest", "arm_labels": "label file of arm old differs",
             "late_arm": "unknown arms", "uncommitted": "not committed",
             "tree_commit": "not at the commit", "tree_dirty": "uncommitted or untracked"}[what]
    with pytest.raises(SystemExit, match=match):
        hr.run(root, trees, False, tracer=_fake_trace)
    assert not (root / hr.LOCK).exists()


def test_labels_with_a_darklist_or_a_test_wallet_are_refused(repo: tuple[Path, dict[str, Path]]) -> None:
    """Checked for the label file of either commit, reserves included, and reported as a count only."""
    root, _trees = repo
    old = json.loads((root / hr.MANIFEST).read_text())["commits"]["old"]
    d = json.loads((root / hr.WALLETS).read_text())
    d["reserve"] = ["0x" + "c" * 40]
    (root / hr.WALLETS).write_text(json.dumps(d))
    for entry, message in (({"address": "0x" + "d" * 40, "category": "darklist"}, "1 darklist entries"),
                           ({"address": d["drainer"][0], "category": "cex"}, "1 frozen wallet"),
                           ({"address": d["reserve"][0].upper().replace("X", "x"), "category": "cex"}, "1 frozen wallet")):
        (root / hr.LABELS).write_text(json.dumps({"entities": [entry]}))
        _git(root, "commit", "-qam", "labels")
        bad = _git(root, "rev-parse", "HEAD")
        for pair, version in (((old, bad), "new"), ((bad, old), "old")):
            with pytest.raises(SystemExit, match=message) as err:
                hr.make_manifest(root, *pair, 40, 40, 4.0)
            assert f"the {version} label file" in str(err.value) and "0x" not in str(err.value)


def test_an_arm_cannot_be_added_after_the_start(repo: tuple[Path, dict[str, Path]]) -> None:
    root, trees = repo
    manifest = json.loads((root / hr.MANIFEST).read_text())
    del manifest["arms"][hr.LABEL_ARM]
    full = (root / hr.MANIFEST).read_text()
    (root / hr.MANIFEST).write_text(json.dumps(manifest))
    _git(root, "commit", "-qam", "two arms")

    def dead(_arm: str, _address: str) -> dict[str, Any]:
        raise hr.TraceFailed("x")

    with pytest.raises(SystemExit, match="--resume"):
        hr.run(root, trees, False, tracer=dead, probe=lambda: False)
    (root / hr.MANIFEST).write_text(full)
    _git(root, "commit", "-qam", "three arms")
    with pytest.raises(SystemExit, match="different manifest"):
        hr.run(root, trees, True, tracer=_fake_trace)
    (root / hr.MANIFEST).write_text(json.dumps(manifest))
    _git(root, "commit", "-qam", "back")
    r = hr.run(root, trees, True, tracer=_fake_trace, probe=lambda: True, reps=50)
    assert "secondary" not in r and "secondary" not in hr.summary_text(r)


def test_each_arm_gets_its_own_code_and_labels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = {**hr.SETTINGS, "rate_per_sec": 4.0}
    trees = {"old": tmp_path / "o", "new": tmp_path / "n"}
    caches = set()
    for code, labels in (("old", "old"), ("new", "new"), ("old", "new")):
        cmd = hr.worker_command(ROOT, trees, {"code": code, "labels": labels}, settings)
        assert ("--read-internal" in cmd) is (code == "new")
        assert cmd[cmd.index("--code-root") + 1] == str(trees[code])
        assert cmd[cmd.index("--labels") + 1] == str(trees[labels] / hr.LABELS)
        caches.add(cmd[cmd.index("--cache") + 1])
    assert len(caches) == 1  # all arms share one cache
    monkeypatch.setenv("CHAINTRACE_TIME_BUDGET_S", "1")
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")
    assert not {"CHAINTRACE_TIME_BUDGET_S", "PYTHONPATH"} & set(hr.worker_env())


def test_worker_process_reports_errors_without_the_address(tmp_path: Path) -> None:
    """A malformed address fails inside trace() before any request."""
    settings = {**hr.SETTINGS, "rate_per_sec": 4.0}
    cmd = hr.worker_command(ROOT, {"old": ROOT, "new": ROOT}, {"code": "new", "labels": "new"}, settings)
    cmd[cmd.index("--cache") + 1] = str(tmp_path / "c.db")
    bad = "0x" + "a" * 41
    res = subprocess.run(cmd, input=bad, capture_output=True, text=True, env=hr.worker_env(), check=False)
    assert res.returncode == 1 and "error" in json.loads(res.stdout) and bad not in res.stdout
    cmd[cmd.index("--code-root") + 1] = str(tmp_path)  # no backend there
    assert subprocess.run(cmd, input=bad, capture_output=True, text=True, env=hr.worker_env(),
                          check=False).returncode != 0
    assert cmd[0] == sys.executable


# ---- worker against the real pipeline ------------------------------------------------------

LABEL_FILE = {"entities": [{"address": MIXER, "label": "m", "category": "mixer", "source": "https://example.org"}]}


def _worker(tmp_path: Path, mock: Any, address: str, read_internal: bool, label: str = "m") -> dict[str, Any]:
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"entities": [{**LABEL_FILE["entities"][0], "label": label}]}))
    return asyncio.run(trace_wallet(address, labels, tmp_path / "shared.db", 2, 150, 35.0, 0,
                                    transport=httpx.MockTransport(mock), api_key="test", read_internal=read_internal))


@pytest.mark.parametrize("read_internal", [False, True])
def test_worker_scores_with_clean_labels(tmp_path: Path, read_internal: bool) -> None:
    mock = MockEtherscan(contracts=frozenset({VICTIM}))
    out = _worker(tmp_path, mock, VICTIM, read_internal)
    assert out["risk_score"] >= 40 and "ENTITY_MATCH" in out["heuristics"]
    assert out["is_contract"] is True and out["rows_rejected"] == 0
    assert out["internal_status"] == ("ok" if read_internal else "not_read")
    assert any(c[0] == "txlistinternal" for c in mock.calls) is read_internal


def test_arms_share_the_cache_and_requests_are_counted(tmp_path: Path) -> None:
    mock = MockEtherscan()
    first, second = _worker(tmp_path, mock, VICTIM, False), _worker(tmp_path, mock, VICTIM, True)
    assert first["from_cache"] == 0 and first["requests"] == first["api_calls"] > 0
    assert second["requests"] == first["requests"] + 1  # the internal list, which the old code never asks for
    assert second["api_calls"] == 1 and second["from_cache"] == first["requests"]


@pytest.mark.parametrize(("label", "depends"), [("RAILGUN: Relay Adapt", True), ("Privacy Pools: Entrypoint", True),
                                                ("Tornado Cash: Router", False)])
def test_effect_of_privacy_tool_labels_is_measured(tmp_path: Path, label: str, depends: bool) -> None:
    out = _worker(tmp_path, MockEtherscan(), VICTIM, True, label)
    assert (out["risk_score_without_privacy_tools"] < 40 <= out["risk_score"]) is depends


@pytest.mark.parametrize("read_internal", [False, True])
def test_saturated_wallet_is_scored_not_dropped(tmp_path: Path, read_internal: bool) -> None:
    """The hub decision belongs to the sampler; a full page cap during the run changes nothing."""
    full = "txlistinternal" if read_internal else "txlist"

    def busy(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        if p["action"] == full and p["address"] == DRAINER:
            page = int(p["page"])
            rows = [{**tx(f"0x{page * 1000 + i:064x}", 1_700_000_000 + i, VICTIM, DRAINER, ETH), "traceId": str(i),
                     "type": "call"} for i in range(1000)]
            return httpx.Response(200, json={"status": "1", "message": "OK", "result": rows})
        return MockEtherscan()(request)

    out = _worker(tmp_path, busy, DRAINER, read_internal)
    assert out["root_saturated"] is True and isinstance(out["risk_score"], int)


# ---- benchmark label modes -----------------------------------------------------------------

def _bench(tmp_path: Path, labels: str, mock: Any = None, **kw: Any) -> dict[str, Any]:
    ent = tmp_path / "entities"
    ent.mkdir(exist_ok=True)
    (ent / "known_entities.json").write_text(json.dumps({"entities": []}))
    (ent / "mew_dark.json").write_text(json.dumps([{"address": VICTIM, "comment": "x"}, {"address": DRAINER, "comment": "x"}]))
    _rows, meta = asyncio.run(benchmark.run_live(
        tmp_path / "none", n=5, entity_dir=ent, cache_path=tmp_path / f"{labels}.db", api_key="test", drainers=[VICTIM],
        control_list=[DRAINER], transport=httpx.MockTransport(mock or MockEtherscan()), labels=labels, **kw))
    return meta


def test_benchmark_label_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAINTRACE_RATE_PER_SEC", "20")
    clean, dark = _bench(tmp_path, "clean"), _bench(tmp_path, "with-darklists", rate_per_sec=0)
    assert "ENTITY_MATCH" in dark["traces"][0]["heuristics"] and "ENTITY_MATCH" not in clean["traces"][0]["heuristics"]
    assert clean["traces"][0]["risk_score"] < dark["traces"][0]["risk_score"]
    assert (clean["labels"], dark["labels"]) == ("clean", "with-darklists")
    assert set(clean["label_file_sha256"]) == {"known_entities.json"}
    assert set(dark["label_file_sha256"]) == {"known_entities.json", "mew_dark.json"} == set(clean["screening_file_sha256"])
    assert len(clean["controls_excluded"]) == 1  # the darklists still screen the controls
    assert (clean["rate_per_sec"], dark["rate_per_sec"]) == (20.0, 0)
    assert clean["read_internal"] is True and clean["traces"][0]["internal_status"] == "ok"
    with pytest.raises(ValueError):
        _bench(tmp_path, "other")


def test_benchmark_counts_failed_internal_reads(tmp_path: Path) -> None:
    def no_internal(request: httpx.Request) -> httpx.Response:
        if request.url.params["action"] == "txlistinternal":
            return httpx.Response(200, json={"status": "0", "message": "NOTOK", "result": "not available"})
        return MockEtherscan()(request)

    meta = _bench(tmp_path, "clean", no_internal, rate_per_sec=0)
    row = benchmark.WalletMetrics(VICTIM, "drainer", 0, None, 0, 0, 0, 0, "none", False)
    group = benchmark.live_report([row], meta)["groups"]["drainer"]
    assert group["internal_status"] == {"failed": 1} and group["rows_rejected"] == 0


def test_benchmark_command_line_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    got: dict[str, Any] = {}

    async def fake(*_a: object, **k: object) -> tuple[list[Any], dict[str, Any]]:
        got.update(k)
        return [], {"traces": []}

    monkeypatch.setattr(benchmark, "run_live", fake)
    monkeypatch.setenv("ETHERSCAN_API_KEY", "x")
    controls = tmp_path / "c.txt"
    controls.write_text(DRAINER + "\n")
    benchmark.main(["--live", "--controls", str(controls), "--out", str(tmp_path)])
    assert got["labels"] == "clean" and got["rate_per_sec"] is None


def test_block_order_is_fixed() -> None:
    """The control blocks follow from the committed seeds alone."""
    name, low, high, seed = shc.ERAS[1]
    blocks = random.Random(seed).sample(range(low, high + 1), shc.POOL)
    assert name == "blocks_4M_16M" and len(set(blocks)) == shc.POOL and min(blocks) >= 4_000_000 and max(blocks) <= 16_000_000
    assert {e[3] for e in shc.ERAS}.isdisjoint({20261210, 20261219, 20261220, 20261221})

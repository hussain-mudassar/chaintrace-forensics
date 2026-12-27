"""Detection labels: every entry is well formed and publicly sourced, and none comes from the ground truth."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.entities import load_default_registry, load_detection_registry
from research.heldout_worker import PRIVACY_TOOL_LABELS
from research.make_heldout import ADDR
from scripts import check_entity_contracts as checker

ROOT = Path(__file__).resolve().parent.parent
ENTITY_DIR = ROOT / "data" / "entities"
ENTRIES: list[dict[str, Any]] = json.loads((ENTITY_DIR / "known_entities.json").read_text(encoding="utf-8"))["entities"]
GROUND_TRUTH = re.compile(r"phish|scam|darklist|dark-list|blacklist|labelled-datasets|ethereum-lists", re.IGNORECASE)
WALLET_FILES = ("research/splits.json", "research/control_addresses.txt", "research/heldout_v3.json",
                "research/heldout_v3_controls.json", "data/entities/mew_addresses-darklist.json",
                "data/entities/forta_phishing_scams.csv")


def test_entries_are_well_formed_and_unique() -> None:
    for e in ENTRIES:
        assert re.fullmatch(r"0x[0-9a-fA-F]{40}", e["address"]) and e["label"].strip()
        assert e["category"] in {"mixer", "bridge", "cex", "dex"}
        assert e["source"].startswith("https://") and not GROUND_TRUTH.search(e["source"])
    assert len({e["address"].lower() for e in ENTRIES}) == len(ENTRIES)


def test_label_counts_and_order() -> None:
    assert Counter(e["category"] for e in ENTRIES) == {"mixer": 42, "bridge": 3, "dex": 13}
    added = ENTRIES[20:]
    secondary = ["Etherscan name tag" in e["label"] for e in added]
    assert len(added) == 38 and sum(secondary) == 13
    keys = [(s, e["label"].lower(), e["address"]) for s, e in zip(secondary, added)]
    assert keys == sorted(keys)
    for e, s in zip(added, secondary):
        assert re.search(r"/blob/[0-9a-f]{40}/", e["source"])  # pinned to a commit
        assert ("dawsbot/eth-labels" in e["source"]) is s  # secondary sources are named as such


def test_privacy_tools_are_the_seven_the_heldout_report_counts() -> None:
    assert sum(e["label"].startswith(PRIVACY_TOOL_LABELS) for e in ENTRIES) == 7


def test_no_label_is_a_benchmark_wallet() -> None:
    labels = {e["address"].lower() for e in ENTRIES}
    overlaps = {}
    for f in WALLET_FILES:
        if (ROOT / f).exists():  # the darklists are git-ignored; the control half comes later
            text = (ROOT / f).read_text(encoding="utf-8")
            overlaps[f] = len(labels & {a.lower() for a in ADDR.findall(text)})
    assert set(overlaps.values()) == {0}


def test_detection_registry_leaves_out_the_darklists(tmp_path: Path) -> None:
    dark, mixer = "0x" + "1" * 40, "0x" + "2" * 40
    known = tmp_path / "known_entities.json"
    known.write_text(json.dumps({"entities": [{"address": mixer, "label": "m", "category": "mixer", "source": "https://x"}]}))
    (tmp_path / "mew_addresses-darklist.json").write_text(json.dumps([{"address": dark, "comment": "c"}]))
    assert load_default_registry(tmp_path).lookup(dark) is not None  # the product still uses it
    clean = load_detection_registry(tmp_path)
    assert clean.lookup(dark) is None and clean.lookup(mixer) is not None
    known.write_text(json.dumps({"entities": [{"address": dark, "label": "d", "category": "darklist", "source": "s"}]}))
    with pytest.raises(ValueError):
        load_detection_registry(tmp_path)
    with pytest.raises(FileNotFoundError):
        load_detection_registry(tmp_path / "missing")


def test_source_links_are_not_cut() -> None:
    reg = load_detection_registry(ENTITY_DIR)
    for e in ENTRIES:
        found = reg.lookup(e["address"])
        assert found is not None and found.source == e["source"]


def test_contract_check_covers_mixers(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("ETHERSCAN_API_KEY", "SECRETKEY")
    replies: dict[str, Any] = {}

    def reply(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        if p["action"] == "eth_getCode":
            return httpx.Response(200, json={"result": replies.get(p["address"], "0x6080")})
        name = next(e["contract_name"] for e in ENTRIES if e["address"] == p["address"])
        return httpx.Response(200, json={"result": [{"ContractName": name}]})

    transport = httpx.MockTransport(reply)
    assert checker.main(["--category", "mixer"], transport, 0) == 0
    assert capsys.readouterr().out.count("OK ") == 42
    assert checker.main([], transport, 0) == 0
    assert capsys.readouterr().out.count("OK ") == 13  # dex only by default, as before
    mixers = [e["address"] for e in ENTRIES if e["category"] == "mixer"]
    replies.update({mixers[0]: "0x", mixers[1]: "0xef0100" + "a" * 40, mixers[2]: "bad key SECRETKEY"})
    assert checker.main(["--category", "all"], transport, 0) == 1
    out = capsys.readouterr().out
    assert out.count("BAD") == 3 and out.count("OK ") == 52 and "SECRETKEY" not in out

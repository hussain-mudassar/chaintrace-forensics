"""scripts/build_real_cases.py: candidates come only from the public darklists."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import build_real_cases as brc  # noqa: E402

A = "0x" + "a" * 40
B = "0x" + "b" * 40
C = "0x" + "c" * 40


def test_candidates_only_from_darklists(tmp_path: Path) -> None:
    (tmp_path / brc.MEW_FILE).write_text(json.dumps([
        {"address": B, "comment": "phishing site\ncollector", "date": "2021-01-02"},
        {"address": "not-an-address", "comment": "x"}]))
    (tmp_path / brc.FORTA_FILE).write_text(
        "address,etherscan_tag,etherscan_labels,is_contract\n"
        f"{A},Fake_Phishing1,phish-hack,False\n{C},Fake_Phishing2,phish-hack,True\n{B},dup,phish-hack,False\n")
    (tmp_path / "known_entities.json").write_text('{"entities": []}')
    cands = brc.candidates(tmp_path)
    assert [c.address for c in cands] == [B, A]  # MEW first; contracts, bad rows and duplicates dropped
    assert cands[0].label == "phishing site collector" and cands[0].listed_date == "2021-01-02"
    att = brc.attribution(cands[1])
    assert att["flagged_by"].startswith("forta") and att["list_label"] == "Fake_Phishing1 / phish-hack"
    assert att["reference_urls"][1] == f"https://etherscan.io/address/{A}"
    assert all(u.startswith("https://") for u in att["reference_urls"])


def test_real_samples_carry_attribution() -> None:
    for p in sorted((REPO / "data" / "samples").glob("real_*.json")):
        case = json.loads(p.read_text())["case"]
        assert case["kind"] == "real" and case["source"] == "etherscan-v2"
        att = case["attribution"]
        assert att["flagged_by"] and att["list_file"] in (brc.MEW_FILE, brc.FORTA_FILE)
        assert case["stop_reason"] != "time_budget"

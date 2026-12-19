"""Every bundled sample stays within the product's 2-hop depth."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

SAMPLES = sorted((Path(__file__).resolve().parent.parent / "data" / "samples").glob("*.json"))
MAX_HOPS = 2


def test_samples_exist() -> None:
    assert len(SAMPLES) >= 3


@pytest.mark.parametrize("path", SAMPLES, ids=[p.stem for p in SAMPLES])
def test_no_hop_beyond_two(path: Path) -> None:
    case = json.loads(path.read_text(encoding="utf-8"))
    assert case["case"]["max_hops"] <= MAX_HOPS
    assert all(n["hop"] <= MAX_HOPS for n in case["graph"]["nodes"])
    assert all(e["hop"] <= MAX_HOPS for e in case["graph"]["edges"])
    for f in case["findings"]:
        assert f["hop_depth"] <= MAX_HOPS, f["description"]
        assert all(ev["hop"] <= MAX_HOPS for ev in f["evidence"])
        hops_in_text = [int(h) for h in re.findall(r"\bhop (\d+)", f["description"])]
        assert all(h <= MAX_HOPS for h in hops_in_text), f["description"]
    assert all(h["hop_depth"] <= MAX_HOPS for h in case["entity_hits"])
    assert all(ev["hop"] <= MAX_HOPS for ev in case["timeline"])

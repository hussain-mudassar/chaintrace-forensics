"""Every wallet that may be used for development, with its group and origin. None of them is unseen.

Listed wallets: both halves of ``splits.json``, the 200 of the third held-out test and its 100 reserves, and
the extra draw in ``dev_listed_v4.json``. Controls: ``splits.json``, the held-out controls and reserves, the quiet
controls and the matched controls in ``dev_controls_v4.json``. The two ``_v4`` files are used once they exist.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LISTED_V4 = ROOT / "research" / "dev_listed_v4.json"
CONTROLS_V4 = ROOT / "research" / "dev_controls_v4.json"


@dataclass(frozen=True)
class DevWallet:
    address: str
    listed: bool
    source: str


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_dev() -> list[DevWallet]:
    r = ROOT / "research"
    rows: list[tuple[str, bool, str]] = []
    splits = _read(r / "splits.json")
    for half in ("tune", "test"):
        rows += [(a, True, f"v2_{half}") for a in splits[half]["drainer"]]
        rows += [(a, False, f"v2_{half}") for a in splits[half]["control"]]
    v3 = _read(r / "heldout_v3.json")
    rows += [(a, True, "v3") for a in v3["drainer"]] + [(a, True, "v3_reserve") for a in v3["reserve"]]
    for era, x in sorted(_read(r / "heldout_v3_controls.json")["eras"].items()):
        rows += [(c["address"], False, f"v3_{era}") for c in x["control"]]
        rows += [(c["address"], False, f"v3_reserve_{era}") for c in x["reserve"]]
    quiet = _read(r / "quiet_controls_tune.json")
    rows += [(a, False, f"quiet_{side}") for side in ("sender", "recipient") for a in quiet[side]]
    if LISTED_V4.exists():
        rows += [(a, True, "v4") for a in _read(LISTED_V4)["listed"]]
    if CONTROLS_V4.exists():
        rows += [(c["address"], False, f"v4_{c['kind']}") for c in _read(CONTROLS_V4)["controls"]]
    out: dict[str, DevWallet] = {}
    for a, listed, source in rows:
        w = out.setdefault(a.lower(), DevWallet(a.lower(), listed, source))
        if w.listed != listed:
            raise ValueError("a wallet is both listed and a control")
    return list(out.values())

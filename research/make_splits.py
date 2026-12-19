"""Fixed tune/test split for the live benchmark (written to research/splits.json).

* positives: a seeded random sample of ``--n-positives`` darklisted addresses from ``data/entities/``
  (MEW + forta lists, as downloaded by scripts/fetch_datasets.py); the SHA-256 of each list file is
  recorded so the sample can be checked against the same list versions;
* controls: every address in research/control_addresses.txt (see research/CONTROLS.md);
* each group is shuffled with ``--split-seed`` and cut 50/50 into ``tune`` and ``test``.

Heuristics and the detection threshold are tuned on ``tune`` only; reported numbers come from ``test``.

    python -m research.make_splits --n-positives 100 --seed 20261219 --split-seed 20261221
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from backend.entities import DEFAULT_ENTITY_DIR, load_default_registry
from research.benchmark import _read_addresses, sample_positives

SPLITS_PATH = Path("research/splits.json")


def _halves(addrs: list[str], rng: random.Random) -> tuple[list[str], list[str]]:
    shuffled = sorted(addrs)
    rng.shuffle(shuffled)
    mid = len(shuffled) // 2
    return sorted(shuffled[:mid]), sorted(shuffled[mid:])


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--n-positives", type=int, default=100)
    p.add_argument("--seed", type=int, default=20261219, help="darklist sampling seed")
    p.add_argument("--split-seed", type=int, default=20261221)
    p.add_argument("--controls", type=Path, default=Path("research/control_addresses.txt"))
    p.add_argument("--out", type=Path, default=SPLITS_PATH)
    a = p.parse_args()
    registry = load_default_registry()
    positives = sample_positives(registry, a.n_positives, a.seed)
    controls = [c for c in _read_addresses(a.controls) if c not in set(positives)]
    rng = random.Random(a.split_seed)  # nosec B311 - reproducible split, not security
    p_tune, p_test = _halves(positives, rng)
    c_tune, c_test = _halves(controls, rng)
    lists = {f.name: hashlib.sha256(f.read_bytes()).hexdigest()
             for f in sorted(Path(DEFAULT_ENTITY_DIR).iterdir()) if f.suffix in (".json", ".csv")}
    out = {
        "_comment": "Tune heuristics and threshold on 'tune' only; report final numbers on 'test' only.",
        "positive_source": "seeded random sample of darklist entries in data/entities/ (MEW + forta)",
        "positive_seed": a.seed, "split_seed": a.split_seed,
        "control_source": str(a.controls), "entity_list_sha256": lists,
        "tune": {"drainer": p_tune, "control": c_tune},
        "test": {"drainer": p_test, "control": c_test},
    }
    a.out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"positives {len(positives)} -> tune {len(p_tune)} / test {len(p_test)}; "
          f"controls {len(controls)} -> tune {len(c_tune)} / test {len(c_test)} -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

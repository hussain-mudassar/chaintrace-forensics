"""Check that every ``dex`` entry in data/entities/known_entities.json is the contract it claims to be.

For each entry, Etherscan's ``getsourcecode`` must return verified source whose ``ContractName``
equals the entry's ``contract_name``. Run before adding or changing a DEX router:

    ETHERSCAN_API_KEY=... python scripts/check_entity_contracts.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.fetcher import redact  # noqa: E402

API = "https://api.etherscan.io/v2/api"


def main() -> int:
    key = os.environ.get("ETHERSCAN_API_KEY", "")
    if not key:
        raise SystemExit("ETHERSCAN_API_KEY is not set")
    entries = [e for e in json.loads((ROOT / "data/entities/known_entities.json").read_text())["entities"]
               if e.get("category") == "dex"]
    bad = 0
    with httpx.Client(timeout=30, follow_redirects=False) as c:
        for e in entries:
            try:
                r = c.get(API, params={"chainid": "1", "module": "contract", "action": "getsourcecode",
                                       "address": e["address"], "apikey": key}).json()
                got = (r.get("result") or [{}])[0].get("ContractName", "") if isinstance(r.get("result"), list) else ""
            except Exception as exc:  # noqa: BLE001
                got = f"error: {redact(str(exc), key)[:80]}"
            ok = got == e.get("contract_name")
            bad += not ok
            print(f"{'OK ' if ok else 'BAD'} {e['address']} {e['label']}: expected {e.get('contract_name')!r}, got {got!r}")
            time.sleep(0.5)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

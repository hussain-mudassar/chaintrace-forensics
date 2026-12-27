"""Check labelled contracts in data/entities/known_entities.json against Etherscan.

* ``dex``: ``getsourcecode`` must return verified source whose ``ContractName`` equals the entry's
  ``contract_name``. Run before adding or changing a DEX router.
* ``mixer``: ``eth_getCode`` must return code. A mixer label on an ordinary wallet would be wrong, and one
  mixer hit alone reaches the flag line. This does not prove who deployed the contract; the source URL does.

    ETHERSCAN_API_KEY=... python scripts/check_entity_contracts.py                    # dex
    ETHERSCAN_API_KEY=... python scripts/check_entity_contracts.py --category mixer   # or all
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.fetcher import redact  # noqa: E402

API = "https://api.etherscan.io/v2/api"
CHECKED = ("dex", "mixer")


def check_entry(client: httpx.Client, key: str, entry: dict[str, str]) -> tuple[bool, str]:
    """Whether the contract is what the entry says, and one line of detail."""
    params = {"chainid": "1", "address": entry["address"], "apikey": key}
    try:
        if entry["category"] == "mixer":
            code = client.get(API, params={**params, "module": "proxy", "action": "eth_getCode",
                                           "tag": "latest"}).json().get("result")
            if not isinstance(code, str) or not re.fullmatch(r"0x[0-9a-fA-F]*", code):
                return False, f"expected code, got no answer: {redact(str(code), key)[:80]!r}"
            # 0xef0100 marks an ordinary account with EIP-7702 delegation, not a contract
            has_code = len(code) > 2 and not code.lower().startswith("0xef0100") and code != "0x0"
            return has_code, f"expected code, got {(len(code) - 2) // 2 if has_code else 0} bytes"
        r = client.get(API, params={**params, "module": "contract", "action": "getsourcecode"}).json()
        got = (r.get("result") or [{}])[0].get("ContractName", "") if isinstance(r.get("result"), list) else ""
    except Exception as exc:  # noqa: BLE001
        return False, f"error: {redact(str(exc), key)[:80]}"
    return got == entry.get("contract_name"), f"expected {entry.get('contract_name')!r}, got {got!r}"


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None, pause_s: float = 0.5) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--category", choices=[*CHECKED, "all"], default="dex")
    a = p.parse_args(argv)
    key = os.environ.get("ETHERSCAN_API_KEY", "")
    if not key:
        raise SystemExit("ETHERSCAN_API_KEY is not set")
    wanted = CHECKED if a.category == "all" else (a.category,)
    entries = [e for e in json.loads((ROOT / "data/entities/known_entities.json").read_text(encoding="utf-8"))["entities"]
               if e.get("category") in wanted]
    bad = 0
    with httpx.Client(timeout=30, follow_redirects=False, transport=transport) as c:
        for e in entries:
            ok, detail = check_entry(c, key, e)
            bad += not ok
            print(f"{'OK ' if ok else 'BAD'} {e['address']} {e['label']}: {detail}")
            time.sleep(pause_s)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

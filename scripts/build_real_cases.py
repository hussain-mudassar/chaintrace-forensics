"""Build cached real-incident cases from addresses on public darklists.

    python scripts/fetch_datasets.py                    # MEW + forta darklists
    ETHERSCAN_API_KEY=... python scripts/build_real_cases.py [--count 3] [--hops 2]

Candidates come ONLY from the downloaded public darklists in data/entities/:

* MyEtherWallet ethereum-lists ``addresses-darklist.json`` (comment + date per entry)
* forta-network labelled-datasets ``phishing_scams.csv`` (Etherscan ``phish-hack`` tags)

Neither list labels an address as a "wallet drainer" specifically; the cases are
phishing/scam addresses flagged by those lists. Each candidate is traced with the
same budgets as the live API (time budget, 150 nodes). The first ``--count``
candidates whose trace finishes inside the time budget and shows at least one
outgoing transfer are written to ``data/samples/real_<n>_<addr8>.json`` with
the list that flagged the address, its label, and public reference URLs.
No address outside those lists is ever used, and nothing is said about who
controls an address beyond the list's own label.

``--read-internal`` also reads the seed's internal transactions, as the live API and
CLI do. It is off by default because the committed samples were built without them;
with it the samples, and every number quoted from them, would change.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.cache import DEFAULT_CACHE_PATH, ResponseCache  # noqa: E402
from backend.entities import _clean_text, load_default_registry  # noqa: E402
from backend.fetcher import EtherscanFetcher, is_address  # noqa: E402
from backend.report import build_case, compact_case  # noqa: E402

ENTITY_DIR = ROOT / "data" / "entities"
SAMPLES_DIR = ROOT / "data" / "samples"
MEW_FILE = "mew_addresses-darklist.json"
FORTA_FILE = "forta_phishing_scams.csv"
LIST_URLS = {
    MEW_FILE: "https://github.com/MyEtherWallet/ethereum-lists/blob/master/src/addresses/addresses-darklist.json",
    FORTA_FILE: "https://github.com/forta-network/labelled-datasets/blob/main/labels/1/phishing_scams.csv",
}
TIME_BUDGET_S = 35.0
MAX_NODES = 150


@dataclass(frozen=True)
class Candidate:
    address: str
    list_file: str
    list_name: str
    label: str
    listed_date: str | None


def candidates(entity_dir: Path = ENTITY_DIR) -> list[Candidate]:
    """MEW entries first (they carry a comment and date), then forta; each sorted by address."""
    out: list[Candidate] = []
    mew = entity_dir / MEW_FILE
    if mew.is_file():
        rows = json.loads(mew.read_text(encoding="utf-8"))
        for e in sorted(rows, key=lambda r: str(r.get("address", "")).lower()):
            addr = str(e.get("address", ""))
            if is_address(addr):
                out.append(Candidate(addr.lower(), MEW_FILE, "MyEtherWallet ethereum-lists darklist",
                                     _clean_text(e.get("comment", "")) or "darklisted",
                                     _clean_text(e.get("date", "")) or None))
    forta = entity_dir / FORTA_FILE
    if forta.is_file():
        with forta.open(newline="", encoding="utf-8") as fh:
            rows = sorted(csv.DictReader(fh), key=lambda r: (r.get("address") or "").lower())
        for r in rows:
            addr = r.get("address") or ""
            if is_address(addr) and r.get("is_contract", "False") != "True":
                label = " / ".join(x for x in (_clean_text(r.get("etherscan_tag")),
                                               _clean_text(r.get("etherscan_labels"))) if x)
                out.append(Candidate(addr.lower(), FORTA_FILE, "forta-network labelled-datasets (phishing_scams)",
                                     label or "phish-hack", None))
    seen: set[str] = set()
    return [c for c in out if not (c.address in seen or seen.add(c.address))]  # type: ignore[func-returns-value]


def attribution(c: Candidate) -> dict[str, object]:
    return {
        "flagged_by": c.list_name,
        "list_file": c.list_file,
        "list_label": c.label,
        "listed_date": c.listed_date,
        "reference_urls": [LIST_URLS[c.list_file], f"https://etherscan.io/address/{c.address}"],
        "note": ("Label quoted from a third-party public darklist; it is not ChainTrace's finding "
                 "and says nothing about who controls the address."),
    }


async def build(count: int, hops: int, max_attempts: int, cache_path: Path, out_dir: Path,
                read_internal: bool = False) -> list[Path]:
    registry = load_default_registry(ENTITY_DIR)
    cands = candidates()
    if not cands:
        raise SystemExit("no darklists in data/entities; run scripts/fetch_datasets.py first")
    written: list[Path] = []
    cache = ResponseCache(cache_path)
    try:
        async with EtherscanFetcher(cache=cache, read_internal=read_internal) as f:
            for c in cands[:max_attempts]:
                if len(written) >= count:
                    break
                res = await f.trace(c.address, max_hops=hops, max_nodes=MAX_NODES,
                                    is_terminal=lambda a: registry.lookup(a) is not None,
                                    time_budget_s=TIME_BUDGET_S)
                outflows = sum(1 for t in res.transfers if t.from_addr == c.address)
                verdict = ("skip: time budget" if res.stop_reason == "time_budget"
                           else "skip: no outgoing transfers" if outflows == 0 else "keep")
                print(f"{c.address} [{c.list_file}] {res.elapsed_s:.1f}s nodes={len(res.hop_of)} "
                      f"stop={res.stop_reason} -> {verdict}")
                if verdict != "keep":
                    continue
                n = len(written) + 1
                case_id = f"real_{n}_{c.address[2:10]}"
                case = build_case(res.graph, res.root, res.max_hops, registry, meta={
                    "title": f"Real incident (cached): {c.label[:60]}",
                    "description": (f"Address flagged by {c.list_name}. Traced live from Etherscan "
                                    f"to {hops} hop(s) and cached for offline use."),
                    "kind": "real", "source": "etherscan-v2", "attribution": attribution(c),
                    **res.meta()})
                path = out_dir / f"{case_id}.json"
                path.write_text(json.dumps(compact_case(case), indent=2, sort_keys=True) + "\n", encoding="utf-8")
                written.append(path)
    finally:
        cache.close()
    return written


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--count", type=int, default=3, choices=[1, 2, 3])
    p.add_argument("--hops", type=int, default=2, choices=[1, 2])
    p.add_argument("--max-attempts", type=int, default=25)
    p.add_argument("--cache", default=str(DEFAULT_CACHE_PATH))
    p.add_argument("--read-internal", action="store_true",
                   help="also read the seed's internal transactions (off: the committed samples do not use them)")
    args = p.parse_args(argv)
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    if not os.getenv("ETHERSCAN_API_KEY"):
        print("ETHERSCAN_API_KEY is not set (put it in .env or the environment)", file=sys.stderr)
        return 2
    written = asyncio.run(build(args.count, args.hops, args.max_attempts, Path(args.cache), SAMPLES_DIR,
                                args.read_internal))
    for w in written:
        print(f"wrote {w.relative_to(ROOT)}")
    if len(written) < args.count:
        print(f"only {len(written)} of {args.count} candidates finished within budget", file=sys.stderr)
    print("rebuild the frontend (npm run build) to bundle the new cases")
    return 0 if written else 1


if __name__ == "__main__":
    raise SystemExit(main())

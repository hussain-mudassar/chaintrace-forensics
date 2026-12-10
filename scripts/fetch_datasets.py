"""Download public darklists into data/entities/ for EntityRegistry.load_dir().

    python scripts/fetch_datasets.py [--dest data/entities]

Sources:
  * MyEtherWallet/ethereum-lists  src/addresses/addresses-darklist.json
  * forta-network/labelled-datasets  labels/1/phishing_scams.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

DATASETS: dict[str, str] = {
    "mew_addresses-darklist.json":
        "https://raw.githubusercontent.com/MyEtherWallet/ethereum-lists/master/src/addresses/addresses-darklist.json",
    "forta_phishing_scams.csv":
        "https://raw.githubusercontent.com/forta-network/labelled-datasets/main/labels/1/phishing_scams.csv",
}


MAX_DATASET_BYTES = 50 * 1024 * 1024


def _download(client: httpx.Client, url: str) -> bytes:
    """Stream a fixed, allowlisted URL with a size cap (no redirects to other hosts)."""
    with client.stream("GET", url) as resp:
        resp.raise_for_status()
        chunks: list[bytes] = []
        size = 0
        for chunk in resp.iter_bytes():
            size += len(chunk)
            if size > MAX_DATASET_BYTES:
                raise ValueError(f"{url} exceeds {MAX_DATASET_BYTES} bytes")
            chunks.append(chunk)
        return b"".join(chunks)


def fetch(dest: Path, client: httpx.Client) -> dict[str, int]:
    dest.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {}
    for name, url in DATASETS.items():
        content = _download(client, url)
        tmp = dest / f".{name}.tmp"
        tmp.write_bytes(content)
        tmp.replace(dest / name)  # atomic: never leave a half-written file for the loader
        written[name] = len(content)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", default="data/entities")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from backend.entities import load_default_registry

    with httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0), follow_redirects=False) as client:
        for name, size in fetch(Path(args.dest), client).items():
            print(f"downloaded {name} ({size} bytes)")
    print(f"registry now holds {len(load_default_registry(args.dest))} labelled addresses")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

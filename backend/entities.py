"""Entity attribution: known mixers, bridges, CEX deposits and darklisted addresses.

Supported file formats in ``data/entities/``:

* native JSON: ``{"entities": [{"address", "label", "category", "source"}]}``
* MyEtherWallet ``ethereum-lists`` darklist JSON: ``[{"address", "comment", "date"}]``
  (category ``darklist``)
* forta-network ``labelled-datasets`` CSV: an ``address`` / ``banned_address`` /
  ``contract_address`` column, labels from ``wallet_tag`` / ``contract_tag`` /
  ``etherscan_labels`` / ``label`` (category ``darklist``)
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

DEFAULT_ENTITY_DIR = Path("data/entities")
CATEGORIES: frozenset[str] = frozenset({"mixer", "bridge", "cex", "darklist", "dex"})
_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_ADDR_COLS = ("address", "banned_address", "contract_address")
_LABEL_COLS = ("label", "wallet_tag", "contract_tag", "etherscan_labels", "comment")


MAX_LABEL_LEN = 120


def _clean_text(value: object) -> str:
    """Labels come from third-party datasets: printable, single-line, length-capped."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(value or ""))
    return " ".join(text.split())[:MAX_LABEL_LEN]


@dataclass(frozen=True)
class Entity:
    address: str
    label: str
    category: str
    source: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


class EntityRegistry:
    """Address -> Entity lookup. Later loads do not override earlier entries."""

    def __init__(self) -> None:
        self._by_addr: dict[str, Entity] = {}

    def __len__(self) -> int:
        return len(self._by_addr)

    def add(self, address: str, label: str, category: str, source: str) -> bool:
        if not isinstance(address, str) or not _ADDR_RE.fullmatch(address.strip()):
            return False
        category = category.lower()
        if category not in CATEGORIES:
            raise ValueError(f"unknown entity category: {category}")
        addr = address.strip().lower()
        if addr in self._by_addr:
            return False
        self._by_addr[addr] = Entity(addr, _clean_text(label) or "unlabelled", category, _clean_text(source))
        return True

    def lookup(self, address: str) -> Entity | None:
        return self._by_addr.get(address.lower())

    def load_json(self, path: str | Path) -> int:
        path = Path(path)
        data: Any = json.loads(path.read_text(encoding="utf-8"))
        n = 0
        if isinstance(data, dict) and "entities" in data:
            for e in data["entities"]:
                n += self.add(e["address"], e.get("label", ""), e.get("category", "darklist"),
                              e.get("source", path.name))
        elif isinstance(data, list):  # MEW darklist
            for e in data:
                n += self.add(e.get("address", ""), e.get("comment", ""), "darklist",
                              f"ethereum-lists:{path.name}")
        else:
            raise ValueError(f"unrecognised entity JSON format: {path}")
        return n

    def load_csv(self, path: str | Path) -> int:
        path = Path(path)
        n = 0
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            cols = reader.fieldnames or []
            addr_col = next((c for c in _ADDR_COLS if c in cols), None)
            if addr_col is None:
                raise ValueError(f"no address column in {path}")
            label_col = next((c for c in _LABEL_COLS if c in cols), None)
            for row in reader:
                label = (row.get(label_col) or "") if label_col else ""
                n += self.add(row.get(addr_col) or "", label, "darklist", f"forta:{path.name}")
        return n

    def load_dir(self, directory: str | Path = DEFAULT_ENTITY_DIR) -> int:
        directory = Path(directory)
        if not directory.is_dir():
            return 0
        n = 0
        for p in sorted(directory.iterdir()):  # deterministic order
            if p.suffix == ".json":
                n += self.load_json(p)
            elif p.suffix == ".csv":
                n += self.load_csv(p)
        return n


def load_default_registry(directory: str | Path = DEFAULT_ENTITY_DIR) -> EntityRegistry:
    reg = EntityRegistry()
    reg.load_dir(directory)
    return reg

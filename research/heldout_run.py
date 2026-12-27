"""The one scored run of the old and new system on the held-out wallets. Rules and steps: research/HELDOUT.md.

    python -m research.heldout_run manifest --old-commit SHA --new-commit SHA [--with-label-arm]  # then commit it
    python -m research.heldout_run check --old-tree DIR --new-tree DIR          # verifies, makes no request
    python -m research.heldout_run run   --old-tree DIR --new-tree DIR [--resume]

``run`` stops unless the manifest and every file it names are committed and unchanged and both trees are
clean checkouts of the named commits. Each version uses the label file of its own commit. The lock is taken
before the first request. The run traces only wallets that have no result yet, and refuses to start once a result exists. The terminal shows progress counts only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import platform
import random
import re
import subprocess  # nosec B404 - runs git and this project's own worker, never a shell
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Callable

import httpx

from backend.fetcher import default_rate_per_sec
from research.heldout_stats import bootstrap_differences, paired, scores
from research.sample_controls import API

ROOT = Path(__file__).resolve().parent.parent
WALLETS = "research/heldout_v3.json"
CONTROLS = "research/heldout_v3_controls.json"
LABELS = "data/entities/known_entities.json"  # never a darklist: those are the ground truth
MANIFEST = "research/heldout_v3_manifest.json"
LOCK = "research/heldout_v3.lock"
JOURNAL = "research/heldout_v3.journal.jsonl"
RESULT = "research/results/heldout_v3_result.json"
PROTOCOL = ("research/heldout_run.py", "research/heldout_worker.py", "research/heldout_stats.py")
PINNED = (WALLETS, CONTROLS, *PROTOCOL)
VERSION = "chaintrace-heldout-run-v2"
TREES = ("old", "new")  # the two commits
PRIMARY = ("old", "new")  # the arms every headline number uses: each commit's code with its own labels
LABEL_ARM = "old_code_new_labels"  # optional, secondary: tells the effect of labels from that of code
ARM_SOURCES = {"old": ("old", "old"), "new": ("new", "new"), LABEL_ARM: ("old", "new")}  # commits of (code, labels)
MAX_ATTEMPTS = 3
ORDER_SEED = 20261229
# Same trace budget for both versions. Only the new code can read internal transactions.
SETTINGS: dict[str, Any] = {"hops": 2, "max_nodes": 150, "time_budget_s": 35.0,
                            "read_internal": {"old": False, "new": True}}  # by code version
WORKER_TIMEOUT_S = 240.0

Record = dict[str, Any]
TraceFn = Callable[[str, str], Record]  # (arm, address) -> worker result, or raises TraceFailed


class TraceFailed(RuntimeError):
    """One wallet could not be traced by one arm."""


@dataclass(frozen=True)
class Wallet:
    id: str
    address: str
    group: str  # "drainer" | "control"
    era: str | None = None


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(tree: Path, *args: str) -> bytes:
    res = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, check=False)  # nosec B603 B607
    if res.returncode:
        raise SystemExit(f"git {args[0]} failed in {tree}")
    return res.stdout


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ---- frozen inputs -------------------------------------------------------------------------

def frozen_addresses(root: Path) -> set[str]:
    """Every address in the two wallet files, reserves included."""
    d = json.loads((root / WALLETS).read_text(encoding="utf-8"))
    c = json.loads((root / CONTROLS).read_text(encoding="utf-8"))
    rows = [x for era in c["eras"].values() for x in era["control"] + era["reserve"]]
    return {a.lower() for a in d["drainer"] + d["reserve"]} | {x["address"].lower() for x in rows}


def load_wallets(root: Path) -> list[Wallet]:
    """The primary wallets of both groups. Reserves are never traced by this script."""
    d = json.loads((root / WALLETS).read_text(encoding="utf-8"))
    c = json.loads((root / CONTROLS).read_text(encoding="utf-8"))
    out = [Wallet(f"d{i:03d}", a.lower(), "drainer") for i, a in enumerate(d["drainer"])]
    for era in sorted(c["eras"]):
        out += [Wallet(f"{era}-{i:03d}", x["address"].lower(), "control", era)
                for i, x in enumerate(c["eras"][era]["control"])]
    if len({w.address for w in out}) != len(out):
        raise SystemExit("the wallet files hold a duplicate address")
    return out


def check_labels(text: bytes, frozen: set[str], version: str) -> None:
    """Labels must be clean: no darklist entry and no frozen wallet. Failures give a count, never an address."""
    entries = json.loads(text)["entities"]
    listed = sum(e.get("category", "darklist") == "darklist" for e in entries)
    if listed:
        raise SystemExit(f"the {version} label file holds {listed} darklist entries")
    shared = len({e["address"].lower() for e in entries} & frozen)
    if shared:
        raise SystemExit(f"{shared} frozen wallet(s) appear in the {version} label file")


def make_manifest(root: Path, old_commit: str, new_commit: str, threshold_old: int, threshold_new: int,
                  rate: float, with_label_arm: bool = False) -> dict[str, Any]:
    commits = {v: _git(root, "rev-parse", "--verify", f"{c}^{{commit}}").decode().strip()
               for v, c in (("old", old_commit), ("new", new_commit))}
    if commits["old"] == commits["new"]:
        raise SystemExit("old and new are the same commit")
    wallets, frozen = load_wallets(root), frozen_addresses(root)
    labels = {v: _git(root, "show", f"{commits[v]}:{LABELS}") for v in TREES}
    for v in TREES:
        check_labels(labels[v], frozen, v)
    thresholds = {"old": threshold_old, "new": threshold_new}
    sources = {a: x for a, x in ARM_SOURCES.items() if a in PRIMARY or with_label_arm}
    arms = {arm: {"code": code, "labels": lab, "threshold": thresholds[code],
                  "label_sha256": hashlib.sha256(labels[lab]).hexdigest(),
                  "label_entries": len(json.loads(labels[lab])["entities"])}
            for arm, (code, lab) in sources.items()}
    return {"version": VERSION, "commits": commits, "arms": arms, "label_file": LABELS,
            "wallets": dict(sorted(Counter(w.era or w.group for w in wallets).items())),
            "sha256": {f: _sha(root / f) for f in PINNED},
            "settings": {**SETTINGS, "rate_per_sec": rate}, "max_attempts": MAX_ATTEMPTS, "order_seed": ORDER_SEED}


def verify(root: Path, trees: dict[str, Path]) -> tuple[dict[str, Any], list[Wallet]]:
    """Check every pinned input; no network. Returns the manifest and the wallets."""
    if not (root / MANIFEST).is_file():
        raise SystemExit("no manifest; run the manifest step and commit it first")
    manifest: dict[str, Any] = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if manifest.get("version") != VERSION:
        raise SystemExit("the manifest was made by another version of this script")
    if set(manifest["sha256"]) != set(PINNED):
        raise SystemExit("the manifest does not pin exactly the required files")
    for f in PINNED:
        if _sha(root / f) != manifest["sha256"][f]:
            raise SystemExit(f"{f} differs from the manifest")
    for f in (MANIFEST, *PINNED):
        if _git(root, "show", f"HEAD:{f}") != (root / f).read_bytes():
            raise SystemExit(f"{f} is not committed as it stands")
    for v in TREES:
        if _git(trees[v], "rev-parse", "HEAD").decode().strip() != manifest["commits"][v]:
            raise SystemExit(f"the {v} tree is not at the commit in the manifest")
    if not set(PRIMARY) <= set(manifest["arms"]) <= {*PRIMARY, LABEL_ARM}:
        raise SystemExit("the manifest names unknown arms")
    for name, arm in manifest["arms"].items():
        if (arm["code"], arm["labels"]) != ARM_SOURCES[name]:
            raise SystemExit(f"arm {name} does not have its fixed code and labels")
        if _sha(trees[arm["labels"]] / LABELS) != arm["label_sha256"]:
            raise SystemExit(f"the label file of arm {name} differs from the manifest")
    for v in TREES:
        if _git(trees[v], "status", "--porcelain").strip():
            raise SystemExit(f"the {v} tree has uncommitted or untracked files")
        check_labels((trees[v] / LABELS).read_bytes(), frozen_addresses(root), v)
    return manifest, load_wallets(root)


# ---- lock and journal ----------------------------------------------------------------------

def _sync(fh: IO[str]) -> None:
    fh.flush()
    os.fsync(fh.fileno())


def take_lock(root: Path, resume: bool) -> IO[str]:
    """Open the run, or reopen an unfinished one. The returned handle holds the lock until it is closed."""
    if (root / RESULT).exists() or _git(root, "log", "--all", "--format=%H", "--", RESULT).strip():
        raise SystemExit("this held-out set has already been scored; it cannot be scored again")
    sha = _sha(root / MANIFEST)
    lock, journal = root / LOCK, root / JOURNAL
    if not lock.exists():
        if journal.exists() or _git(root, "log", "--all", "--format=%H", "--", LOCK, JOURNAL).strip():
            raise SystemExit("an earlier run was started and its lock is missing; refusing to start again")
        if resume:
            raise SystemExit("nothing to resume")
        # O_EXCL: of two runs started together, only one can create the file
        fh = os.fdopen(os.open(lock, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644), "r+", encoding="utf-8")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with journal.open("x", encoding="utf-8") as jh:
            jh.write(json.dumps({"kind": "start", "manifest_sha256": sha, "at": _now()}) + "\n")
            _sync(jh)
        fh.write(json.dumps({"manifest_sha256": sha, "started_at": _now()}) + "\n")
        _sync(fh)
        return fh
    fh = lock.open("r+", encoding="utf-8")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise SystemExit("another run holds the lock") from None
    problem = None
    if not resume:
        problem = "an unfinished run exists; continue it with --resume"
    elif not journal.exists():
        problem = "the journal of the unfinished run is missing"
    elif sha not in fh.read():
        problem = "the unfinished run used a different manifest"
    if problem:
        fh.close()
        raise SystemExit(problem)
    return fh


def read_journal(path: Path, manifest_sha: str) -> list[Record]:
    """All complete lines after the header. A line cut off by a crash is removed."""
    text = path.read_text(encoding="utf-8")
    whole = text[:text.rfind("\n") + 1]
    if whole != text:
        path.write_text(whole, encoding="utf-8")
    rows = [json.loads(line) for line in whole.splitlines()]
    if not rows or rows[0].get("manifest_sha256") != manifest_sha:
        raise SystemExit("the journal belongs to a different manifest")
    return rows[1:]


class Settled:
    """Final result per (wallet, arm). The first success stands; repeated failures end as ``failed``."""

    def __init__(self, max_attempts: int) -> None:
        self.max_attempts = max_attempts
        self.done: dict[tuple[str, str], Record] = {}
        self._failures: Counter[tuple[str, str]] = Counter()

    def add(self, row: Record) -> None:
        key = (row["id"], row["arm"])
        if key in self.done:
            raise SystemExit("the journal holds a second result for a settled wallet")
        if row["kind"] == "result":
            self.done[key] = row
            return
        self._failures[key] += 1
        if self._failures[key] >= self.max_attempts:
            self.done[key] = {"kind": "failed", "id": key[0], "arm": key[1], "attempts": self._failures[key]}


def execute(wallets: list[Wallet], journal: Path, manifest_sha: str, trace: TraceFn, probe: Callable[[], bool],
            arms: tuple[str, ...] = PRIMARY, max_attempts: int = MAX_ATTEMPTS,
            order_seed: int = ORDER_SEED) -> dict[tuple[str, str], Record]:
    """Trace every (wallet, arm) without a result; failures are retried after the first pass.

    After a failure ``probe`` asks whether Etherscan answers at all. If it does not, the run stops and the
    attempt is not counted, so an outage or a used-up daily quota cannot turn into missed wallets.
    """
    order = list(wallets)
    random.Random(order_seed).shuffle(order)  # nosec B311 - mixes the groups over time
    settled = Settled(max_attempts)
    for row in read_journal(journal, manifest_sha):
        settled.add(row)
    total = len(order) * len(arms)
    with journal.open("a", encoding="utf-8") as fh:
        while len(settled.done) < total:
            for i, w in enumerate(order):
                for arm in arms[i % len(arms):] + arms[:i % len(arms)]:  # each arm goes first equally often
                    if (w.id, arm) in settled.done:
                        continue
                    row = {"id": w.id, "arm": arm, "at": _now()}
                    try:
                        row = {**trace(arm, w.address), **row, "kind": "result"}
                    except TraceFailed as exc:
                        if not probe():
                            raise SystemExit(f"Etherscan is not answering; {len(settled.done)} of {total} traces "
                                             "settled. Run again later with --resume") from None
                        row.update(kind="failure", error=str(exc)[:200])
                    fh.write(json.dumps(row, sort_keys=True) + "\n")
                    _sync(fh)
                    settled.add(row)
                    print(f"\r{len(settled.done)}/{total} traces settled", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)
    return settled.done


# ---- report --------------------------------------------------------------------------------

def _counts(values: list[Any]) -> dict[str, int]:
    return dict(sorted(Counter(str(v) for v in values).items()))


def _trace_quality(rows: list[Record]) -> dict[str, Any]:
    """How complete one arm's traces of one group were, and what they cost."""
    ok = [r for r in rows if r["kind"] == "result"]
    return {"failed_traces": len(rows) - len(ok),
            "stop_reasons": _counts([r.get("stop_reason") or "complete" for r in ok]),
            "internal_status": _counts([r.get("internal_status", "not_recorded") for r in ok]),
            "rows_rejected": sum(r.get("rows_rejected", 0) for r in ok),
            "wallets_with_rejected_rows": sum(1 for r in ok if r.get("rows_rejected", 0)),
            "saturated_wallets_scored": sum(1 for r in ok if r.get("root_saturated")),
            "requests": {k: sum(r.get(k, 0) for r in ok) for k in ("requests", "from_cache", "api_calls")},
            "wallets_with_heuristic": _counts([h for r in ok for h in r.get("heuristics", [])])}


def build_report(wallets: list[Wallet], done: dict[tuple[str, str], Record], thresholds: dict[str, int],
                 **stats_options: int) -> dict[str, Any]:
    """Every number of the comparison. A failed trace counts as not flagged, in both groups.

    ``thresholds`` names the arms. The headline sections use ``old`` and ``new`` only; the optional
    third arm appears under ``secondary`` and changes nothing else.
    """
    def flag(w: Wallet, arm: str, score: str = "risk_score") -> bool:
        r = done[(w.id, arm)]
        return r["kind"] == "result" and r.get(score, r["risk_score"]) >= thresholds[arm]

    def flags(ws: list[Wallet], arm: str) -> list[bool]:
        return [flag(w, arm) for w in ws]

    def either(test: Callable[[Record], bool]) -> Callable[[Wallet], bool]:
        return lambda w: any(test(done[(w.id, arm)]) for arm in PRIMARY)

    groups = {g: [w for w in wallets if w.group == g] for g in ("drainer", "control")}
    by_era = {e: [w for w in groups["control"] if w.era == e]
              for e in sorted({w.era for w in groups["control"] if w.era})}
    subsets = {"with_outflows": either(lambda r: r.get("outbound_transfers", 0) > 0),
               "contracts": either(lambda r: r.get("is_contract") is True)}
    bare = "risk_score_without_privacy_tools"

    def one_arm(arm: str) -> dict[str, Any]:
        return {
            "threshold": thresholds[arm],
            **scores(flags(groups["drainer"], arm), flags(groups["control"], arm)),
            "false_positive_rate_by_era": {e: scores([], flags(ws, arm))["false_positive_rate"]
                                           for e, ws in by_era.items()},
            "subsets": {name: scores(flags([w for w in groups["drainer"] if keep(w)], arm),
                                     flags([w for w in groups["control"] if keep(w)], arm))
                        for name, keep in subsets.items()},
            "privacy_tool_labels": {g: {
                "flagged_only_because_of_them": sum(flag(w, arm) and not flag(w, arm, bare) for w in ws),
                "score_changed_by_them": sum(r["kind"] == "result" and r.get(bare, r["risk_score"]) != r["risk_score"]
                                             for r in (done[(w.id, arm)] for w in ws))} for g, ws in groups.items()},
            "traces": {g: _trace_quality([done[(w.id, arm)] for w in ws]) for g, ws in groups.items()}}

    def compare(first: str, second: str) -> dict[str, Any]:
        """``second`` minus ``first``; in ``paired``, "old" is the first arm and "new" the second."""
        return {
            "paired": {name: paired(flags(groups[g], first), flags(groups[g], second))
                       for name, g in (("recall", "drainer"), ("false_positive_rate", "control"))},
            "differences": bootstrap_differences(
                [(flag(w, first), flag(w, second)) for w in groups["drainer"]],
                [[(flag(w, first), flag(w, second)) for w in ws] for ws in by_era.values()], **stats_options)}

    report = {
        "versions": {arm: one_arm(arm) for arm in PRIMARY}, **compare(*PRIMARY),
        "notes": ["Each version is one commit's code with that commit's own labels; neither sees the darklists.",
                  "A trace that still failed after its retries counts as not flagged, in both groups.",
                  "No wallet is dropped during or after scoring, including one whose history fills the page cap.",
                  "Subsets use what the old or the new version saw: any outgoing transfer, or contract code.",
                  "Precision assumes this set's mix of darklisted wallets and controls, not real-world prevalence."],
        "wallets": [{"id": w.id, "group": w.group, "era": w.era,
                     **{arm: {k: v for k, v in done[(w.id, arm)].items() if k not in ("id", "arm", "at")}
                        for arm in thresholds}} for w in wallets]}
    if LABEL_ARM in thresholds:
        report["secondary"] = {
            "note": "Breakdown only: old code with the new labels, declared in the manifest before the run. "
                    "In each comparison, 'old' is the first arm and 'new' the second.",
            LABEL_ARM: one_arm(LABEL_ARM),
            "effect_of_labels": compare("old", LABEL_ARM), "effect_of_code": compare(LABEL_ARM, "new")}
    return report


# ---- real tracing --------------------------------------------------------------------------

def worker_env() -> dict[str, str]:
    """The caller's environment without anything that could change a trace or the import path."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("CHAINTRACE_", "PYTHON"))}


def cache_path(root: Path) -> Path:
    """One cache for all arms, so a request they share returns the same chain data. *.db is git-ignored."""
    return root / "data" / "heldout_v3.db"


def worker_command(root: Path, trees: dict[str, Path], arm: dict[str, Any], settings: dict[str, Any]) -> list[str]:
    cmd = [sys.executable, "-I", "-B", str(root / "research/heldout_worker.py"),
           "--code-root", str(trees[arm["code"]].resolve()),
           "--labels", str(trees[arm["labels"]].resolve() / LABELS),
           "--cache", str(cache_path(root)), "--hops", str(settings["hops"]),
           "--max-nodes", str(settings["max_nodes"]), "--time-budget", str(settings["time_budget_s"]),
           "--rate", str(settings["rate_per_sec"])]
    return cmd + ["--read-internal"] if settings["read_internal"][arm["code"]] else cmd


def subprocess_tracer(root: Path, trees: dict[str, Path], manifest: dict[str, Any]) -> TraceFn:
    """Runs research/heldout_worker.py with the code and the labels the manifest gives each arm."""
    def trace(arm: str, address: str) -> Record:
        try:
            spec = manifest["arms"][arm]
            res = subprocess.run(worker_command(root, trees, spec, manifest["settings"]), input=address,  # nosec B603
                                 capture_output=True, text=True, cwd=trees[spec["code"]], env=worker_env(),
                                 timeout=WORKER_TIMEOUT_S, check=False)
        except subprocess.TimeoutExpired:
            raise TraceFailed("worker timed out") from None
        try:
            out = json.loads(res.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            raise TraceFailed(f"worker exited with {res.returncode} and no result") from None
        if res.returncode or "risk_score" not in out:
            raise TraceFailed(str(out.get("error", "no score")))
        return dict(out)
    return trace


def etherscan_answers() -> bool:
    """One request that names no wallet, tried a few times."""
    params = {"chainid": "1", "module": "proxy", "action": "eth_blockNumber",
              "apikey": os.environ.get("ETHERSCAN_API_KEY", "")}
    for wait in (2, 5, 10):
        time.sleep(wait)
        try:
            body = httpx.get(API, params=params, timeout=30, follow_redirects=False).json()
        except (httpx.HTTPError, ValueError):
            continue
        if isinstance(body, dict) and re.fullmatch(r"0x[0-9a-fA-F]+", str(body.get("result"))):
            return True
    return False


def run(root: Path, trees: dict[str, Path], resume: bool, tracer: TraceFn | None = None,
        probe: Callable[[], bool] = etherscan_answers, **stats_options: int) -> dict[str, Any]:
    manifest, wallets = verify(root, trees)
    if tracer is None and not os.environ.get("ETHERSCAN_API_KEY"):
        raise SystemExit("ETHERSCAN_API_KEY is not set")
    if not resume and cache_path(root).exists():
        raise SystemExit("the held-out cache file already exists in data/; the run must start with an empty one")
    with take_lock(root, resume):
        sha = _sha(root / MANIFEST)
        done = execute(wallets, root / JOURNAL, sha,
                       tracer or subprocess_tracer(root, trees, manifest), probe, tuple(manifest["arms"]),
                       manifest["max_attempts"], manifest["order_seed"])
        report = {"mode": "live-heldout", "synthetic": False, "labels": "clean", "manifest": manifest,
                  "manifest_sha256": sha, "journal_sha256": _sha(root / JOURNAL), "python": platform.python_version(),
                  "finished_at": _now(), **build_report(
                      wallets, done, {a: x["threshold"] for a, x in manifest["arms"].items()}, **stats_options)}
        out = root / RESULT
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf-8") as fh:
            fh.write(json.dumps(report, indent=1, sort_keys=True) + "\n")
            _sync(fh)
    return report


def summary_text(report: dict[str, Any]) -> str:
    def pct(x: dict[str, Any]) -> str:
        return "n/a" if x["rate"] is None else (f"{x['rate']:.3f} ({x['k']}/{x['n']}, "
                                                f"95% {x['wilson95'][0]:.3f}-{x['wilson95'][1]:.3f})")

    def arm_lines(name: str, v: dict[str, Any]) -> list[str]:
        out = [f"{name}: TP {v['tp']} FP {v['fp']} FN {v['fn']} TN {v['tn']}  recall {pct(v['recall'])}  "
               f"precision {pct(v['precision'])}  FPR {pct(v['false_positive_rate'])}"]
        out += [f"  FPR {e}: {pct(x)}" for e, x in v["false_positive_rate_by_era"].items()]
        out += [f"  {n}: recall {pct(x['recall'])}  FPR {pct(x['false_positive_rate'])}"
                for n, x in v["subsets"].items()]
        out += [f"  {g}: failed traces {t['failed_traces']}  internal {t['internal_status']}  "
                f"rejected rows {t['rows_rejected']}  requests {t['requests']}  "
                f"privacy-tool labels {v['privacy_tool_labels'][g]}" for g, t in v["traces"].items()]
        return out

    def diff_lines(name: str, c: dict[str, Any]) -> list[str]:
        out = []
        for key, d in ((k, c["differences"][k]) for k in ("recall", "false_positive_rate", "precision")):
            p = c["paired"].get(key)
            out.append(f"{key} {name}: {d['new_minus_old']} (95% bootstrap {d['bootstrap95']})"
                       + (f", exact McNemar p {p['mcnemar_exact_p']}" if p else ""))
        return out

    lines = [x for arm in PRIMARY for x in arm_lines(arm, report["versions"][arm])] + diff_lines("new - old", report)
    if "secondary" in report:
        sec = report["secondary"]
        lines += ["secondary breakdown:", *arm_lines(LABEL_ARM, sec[LABEL_ARM]),
                  *diff_lines("from labels", sec["effect_of_labels"]), *diff_lines("from code", sec["effect_of_code"])]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="step", required=True)
    m = sub.add_parser("manifest", help="pin every input")
    m.add_argument("--old-commit", required=True)
    m.add_argument("--new-commit", required=True)
    m.add_argument("--threshold-old", type=int, default=40)
    m.add_argument("--threshold-new", type=int, default=40)
    m.add_argument("--rate", type=float, default=None,
                   help="requests per second for both versions; default CHAINTRACE_RATE_PER_SEC or 4")
    m.add_argument("--with-label-arm", action="store_true",
                   help="also run the old code with the new labels, as a secondary breakdown")
    for name in ("check", "run"):
        s = sub.add_parser(name)
        s.add_argument("--old-tree", type=Path, required=True)
        s.add_argument("--new-tree", type=Path, required=True)
        if name == "run":
            s.add_argument("--resume", action="store_true", help="continue an unfinished run")
    a = p.parse_args(argv)
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    if a.step == "manifest":
        if (ROOT / LOCK).exists() or (ROOT / RESULT).exists():
            raise SystemExit("a run has started; its manifest cannot change")
        rate = default_rate_per_sec() if a.rate is None else a.rate
        text = json.dumps(make_manifest(ROOT, a.old_commit, a.new_commit, a.threshold_old, a.threshold_new, rate,
                                        a.with_label_arm),
                          indent=1, sort_keys=True) + "\n"
        (ROOT / MANIFEST).write_text(text, encoding="utf-8")
        print(f"wrote {MANIFEST}, sha256 {_sha(ROOT / MANIFEST)}; commit it before the run")
        return 0
    trees = {"old": a.old_tree, "new": a.new_tree}
    if a.step == "check":
        manifest, wallets = verify(ROOT, trees)
        print(f"all pinned inputs match; {len(wallets)} wallets; arms: {', '.join(manifest['arms'])}; "
              "no request was made")
        return 0
    print(summary_text(run(ROOT, trees, a.resume)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

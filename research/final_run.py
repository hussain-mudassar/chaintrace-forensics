"""The one scored run of the v4 work: old and new version on both locked tests. Rules: research/FINAL_TEST.md.

    python -m research.final_run manifest --old-commit SHA --new-commit SHA     # then commit it
    python -m research.final_run check --old-tree DIR --new-tree DIR            # makes no request
    python -m research.final_run run   --old-tree DIR --new-tree DIR [--resume]

Test A: 400 wallets from MEW and Forta and 940 fair controls. Test B: 400 ScamSniffer wallets, against the same
controls. Refuses to start twice. A trace that fails three times, or runs out of time, is scored as it is: a miss
for a listed wallet. This is the only script that may open research/locked/.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import random
import subprocess  # nosec B404 - runs git and this project's own worker, never a shell
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from research.heldout_run import (TraceFailed, Wallet, _git, _now, _sha, _sync, check_labels, etherscan_answers, execute,
                                  worker_env)
from research.heldout_stats import _interval, paired, scores, share

ROOT = Path(__file__).resolve().parent.parent
LISTED, CONTROLS, SNIFFER = (f"research/locked/{n}.json" for n in ("listed", "controls", "scamsniffer"))
SNIFFER_LIST = "data/lists/scamsniffer_address.json"
LABELS = "data/entities/known_entities.json"
MANIFEST, LOCK = "research/final_manifest.json", "research/final_run.lock"
JOURNAL, RESULT = "research/final_run.journal.jsonl", "research/results/final_v4_result.json"
CACHE = "data/locked/final_run.db"
PROTOCOL = ("research/final_run.py", "research/final_worker.py", "research/evasion.py", "research/heldout_run.py",
            "research/heldout_stats.py")
PINNED = (LISTED, CONTROLS, SNIFFER, *PROTOCOL)
VERSION = "chaintrace-final-v4"
ARMS = ("old", "new")
SETTINGS = {"hops": 2, "max_nodes": 150, "time_budget_s": 35.0, "rate_per_sec": 2.8}
MAX_ATTEMPTS, ORDER_SEED, BOOT_SEED, BOOT_REPS = 3, 20270110, 20270111, 10_000
PREVALENCE = 0.01
WORKER_TIMEOUT_S = 240.0
Record = dict[str, Any]


def load_wallets(root: Path) -> list[Wallet]:
    listed = json.loads((root / LISTED).read_text(encoding="utf-8"))["listed"]
    controls = json.loads((root / CONTROLS).read_text(encoding="utf-8"))["controls"]
    sniffer = json.loads((root / SNIFFER).read_text(encoding="utf-8"))
    source = json.loads((root / SNIFFER_LIST).read_text(encoding="utf-8"))
    if _sha(root / SNIFFER_LIST) not in sniffer["list_sha256"].values():
        raise SystemExit("the ScamSniffer list differs from the pinned version")
    out = [Wallet(f"a{i:04d}", a.lower(), "listed") for i, a in enumerate(listed)]
    out += [Wallet(f"b{i:04d}", source[p].lower(), "scamsniffer") for i, p in enumerate(sniffer["positions"])]
    out += [Wallet(f"c{i:04d}", c["address"].lower(), "control", c["kind"]) for i, c in enumerate(controls)]
    if len({w.address for w in out}) != len(out):
        raise SystemExit("the locked files hold a duplicate address")
    return out


def control_draw(root: Path) -> dict[str, Any]:
    """How the controls were drawn, with the places (year, activity, sent nothing, number) that stayed empty."""
    c = json.loads((root / CONTROLS).read_text(encoding="utf-8"))
    return {k: c.get(k) for k in ("seed", "blocks_read", "verdicts", "unfilled")}


def make_manifest(root: Path, old: str, new: str, thresholds: dict[str, int]) -> dict[str, Any]:
    commits = {v: _git(root, "rev-parse", "--verify", f"{c}^{{commit}}").decode().strip()
               for v, c in (("old", old), ("new", new))}
    if commits["old"] == commits["new"]:
        raise SystemExit("old and new are the same commit")
    wallets = load_wallets(root)
    for v in ARMS:
        check_labels(_git(root, "show", f"{commits[v]}:{LABELS}"), {w.address for w in wallets}, v)
    return {"version": VERSION, "commits": commits, "thresholds": thresholds, "settings": SETTINGS,
            "wallets": dict(sorted(Counter(w.era or w.group for w in wallets).items())),
            "sha256": {f: _sha(root / f) for f in PINNED}, "max_attempts": MAX_ATTEMPTS, "order_seed": ORDER_SEED}


def verify(root: Path, trees: dict[str, Path]) -> tuple[dict[str, Any], list[Wallet]]:
    m: dict[str, Any] = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    if m["version"] != VERSION or set(m["sha256"]) != set(PINNED) or m["settings"] != SETTINGS:
        raise SystemExit("the manifest was made by another version of this script")
    for f in (MANIFEST, *PINNED):
        if f in m["sha256"] and _sha(root / f) != m["sha256"][f]:
            raise SystemExit(f"{f} differs from the manifest")
        if _git(root, "show", f"HEAD:{f}") != (root / f).read_bytes():
            raise SystemExit(f"{f} is not committed as it stands")
    wallets = load_wallets(root)
    for v in ARMS:
        if _git(trees[v], "rev-parse", "HEAD").decode().strip() != m["commits"][v]:
            raise SystemExit(f"the {v} tree is not at the commit in the manifest")
        if _git(trees[v], "status", "--porcelain").strip():
            raise SystemExit(f"the {v} tree has uncommitted or untracked files")
        check_labels((trees[v] / LABELS).read_bytes(), {w.address for w in wallets}, v)
    return m, wallets


def start(root: Path, resume: bool) -> Any:
    """Take the lock. Refuses once a result or an earlier run exists, on disk or in the git history."""
    if (root / RESULT).exists() or _git(root, "log", "--all", "--format=%H", "--", RESULT).strip():
        raise SystemExit("the final test has already been scored; it cannot be scored again")
    sha, lock, journal = _sha(root / MANIFEST), root / LOCK, root / JOURNAL
    if not resume:
        if lock.exists() or journal.exists() or _git(root, "log", "--all", "--format=%H", "--", LOCK, JOURNAL).strip():
            raise SystemExit("a run was already started; continue it with --resume")
        if (root / CACHE).exists():
            raise SystemExit("the run must start with an empty cache")
        fh = os.fdopen(os.open(lock, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644), "r+", encoding="utf-8")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        journal.write_text(json.dumps({"kind": "start", "manifest_sha256": sha, "at": _now()}) + "\n", encoding="utf-8")
        fh.write(json.dumps({"manifest_sha256": sha, "started_at": _now()}) + "\n")
        _sync(fh)
        return fh
    if not lock.exists() or sha not in lock.read_text(encoding="utf-8"):
        raise SystemExit("nothing to resume with this manifest")
    fh = lock.open("r+", encoding="utf-8")
    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fh


# ---- report --------------------------------------------------------------------------------

def at_prevalence(recall: float, fpr: float, prevalence: float = PREVALENCE) -> float | None:
    """Share of flagged wallets that are scams if ``prevalence`` of all wallets were."""
    flagged = prevalence * recall + (1 - prevalence) * fpr
    return prevalence * recall / flagged if flagged else None


def prevalence_interval(tp: int, n: int, fp: int, m: int) -> dict[str, Any]:
    """Precision at PREVALENCE with a 95% interval from posterior draws of both rates (uniform priors)."""
    rng = random.Random(BOOT_SEED)  # nosec B311
    draws = [at_prevalence(rng.betavariate(tp + 1, n - tp + 1), rng.betavariate(fp + 1, m - fp + 1))
             for _ in range(BOOT_REPS)]
    point = at_prevalence(tp / n, fp / m)
    return {"prevalence": PREVALENCE, "precision": None if point is None else round(point, 4),
            "interval95": _interval([d for d in draws if d is not None])}


def report_test(scams: list[Wallet], controls: list[Wallet], done: dict[tuple[str, str], Record],
                thresholds: dict[str, int]) -> dict[str, Any]:
    """Every number of one test. A failed trace counts as not flagged, in both groups."""
    def value(w: Wallet, arm: str, get: Callable[[Record], int]) -> bool:
        r = done[(w.id, arm)]
        return r["kind"] == "result" and get(r) >= thresholds[arm]

    def flags(ws: list[Wallet], arm: str, get: Callable[[Record], int] = lambda r: r["risk_score"]) -> list[bool]:
        return [value(w, arm, get) for w in ws]

    def fact(w: Wallet, key: str) -> Any:  # facts come from the new version, else the old one
        return next((done[(w.id, a)].get(key) for a in ("new", "old") if done[(w.id, a)]["kind"] == "result"), None)

    subsets: dict[str, Callable[[Wallet], bool]] = {
        "with_outflows": lambda w: (fact(w, "outbound") or 0) > 0,
        "receive_only": lambda w: fact(w, "outbound") == 0 and (fact(w, "inbound") or 0) > 0,
        "no_value_transfer": lambda w: fact(w, "outbound") == 0 and fact(w, "inbound") == 0,
        "contracts": lambda w: fact(w, "is_contract") is True, "not_contracts": lambda w: fact(w, "is_contract") is False}
    out: dict[str, Any] = {"listed": len(scams), "controls": len(controls), "versions": {}}
    for arm in ARMS:
        s, c = flags(scams, arm), flags(controls, arm)
        rules = sorted({h for w in scams + controls for h in done[(w.id, arm)].get("heuristics", [])})
        changes = sorted({k for w in scams for k in done[(w.id, arm)].get("score_after", {})})
        years = sorted({y for w in scams if (y := fact(w, "year")) is not None})
        rows = [done[(w.id, arm)] for w in scams + controls]

        def both(get: Callable[[Record], int], arm: str = arm) -> dict[str, Any]:
            return {"caught": share(sum(flags(scams, arm, get)), len(scams)),
                    "false_alarms": share(sum(flags(controls, arm, get)), len(controls))}

        out["versions"][arm] = {
            **scores(s, c), "precision_if_1_in_100": prevalence_interval(sum(s), len(s), sum(c), len(c)),
            "subsets": {n: {"caught": share(sum(flags(x := [w for w in scams if keep(w)], arm)), len(x)),
                            "false_alarms": share(sum(flags(y := [w for w in controls if keep(w)], arm)), len(y))}
                        for n, keep in subsets.items()},
            "controls_by_kind": {k: share(sum(flags(x := [w for w in controls if w.era == k], arm)), len(x))
                                 for k in sorted({w.era or "" for w in controls})},
            "recall_by_first_year": {str(y): share(sum(flags(x := [w for w in scams if fact(w, "year") == y], arm)),
                                                   len(x)) for y in years},
            "without_rule": {r: both(lambda d, r=r: d["score_without"].get(r, d["risk_score"])) for r in rules},
            "after_evasion": {k: both(lambda d, k=k: d["score_after"][k]) for k in changes},
            "traces": {"failed": sum(r["kind"] != "result" for r in rows),
                       "stop_reasons": dict(Counter(str(r.get("stop_reason") or "complete") for r in rows)),
                       "internal_status": dict(Counter(str(r.get("internal_status")) for r in rows)),
                       "findings_without_a_transaction": sum(r.get("uncited_findings", 0) for r in rows)}}
    s_old, s_new, c_old, c_new = (flags(ws, a) for ws in (scams, controls) for a in ARMS)
    out["paired"] = {"recall": paired(s_old, s_new), "false_alarms": paired(c_old, c_new)}
    out["changes"] = {
        "newly_caught": [w.id for w, o, n in zip(scams, s_old, s_new) if n and not o],
        "newly_lost": [w.id for w, o, n in zip(scams, s_old, s_new) if o and not n],
        "newly_false_flagged": [w.id for w, o, n in zip(controls, c_old, c_new) if n and not o],
        "no_longer_false_flagged": [w.id for w, o, n in zip(controls, c_old, c_new) if o and not n]}
    return out


def build_report(wallets: list[Wallet], done: dict[tuple[str, str], Record], thresholds: dict[str, int]) -> dict[str, Any]:
    g = {k: [w for w in wallets if w.group == k] for k in ("listed", "scamsniffer", "control")}
    return {"test_a_mew_forta": report_test(g["listed"], g["control"], done, thresholds),
            "test_b_scamsniffer": report_test(g["scamsniffer"], g["control"], done, thresholds),
            "notes": ["Neither version sees any scam list.", "A failed or timed-out trace stays in, scored as it is.",
                      "Test B uses the controls of test A, so its false alarms are not a second measurement.",
                      "A list entry is a public report, not proof. A control is on no list, not proven innocent."],
            "wallets": [{"id": w.id, "group": w.group, "kind": w.era,
                         **{a: {k: v for k, v in done[(w.id, a)].items() if k not in ("id", "arm", "at")}
                            for a in ARMS}} for w in wallets]}


# ---- tracing -------------------------------------------------------------------------------

def accept_reply(out: Record, probe: Callable[[], bool]) -> Record:
    """The worker's answer, or ``TraceFailed``.

    A trace that was cut short looks the same whether the wallet was slow or the daily quota ran out. Only the first
    is a result, so ``probe`` asks Etherscan; if it does not answer, ``execute`` stops and the attempt is not counted.
    """
    if "risk_score" not in out:
        raise TraceFailed(str(out.get("error", "no score")))
    cut_short = (out.get("stop_reason") == "time_budget" or out.get("internal_status") in ("failed", "timed_out")
                 or out.get("is_contract") is None)
    if cut_short and not probe():
        raise TraceFailed("cut short while Etherscan did not answer")
    return out


class Workers:
    """One long-running worker per version, asked one wallet at a time, so they never send together."""

    def __init__(self, root: Path, trees: dict[str, Path]) -> None:
        self.root, self.trees = root, trees
        self.procs: dict[str, subprocess.Popen[str]] = {}

    def command(self, arm: str) -> list[str]:
        t = self.trees[arm].resolve()
        return [sys.executable, "-I", "-B", str(self.root / "research/final_worker.py"), "--code-root", str(t),
                "--labels", str(t / LABELS), "--cache", str(self.root / CACHE), "--hops", str(SETTINGS["hops"]),
                "--max-nodes", str(SETTINGS["max_nodes"]), "--time-budget", str(SETTINGS["time_budget_s"]),
                "--rate", str(SETTINGS["rate_per_sec"])]

    def __call__(self, arm: str, address: str) -> Record:
        import select

        p = self.procs.get(arm)
        if p is None or p.poll() is not None:
            p = self.procs[arm] = subprocess.Popen(  # nosec B603 - fixed command, no shell
                self.command(arm), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, cwd=self.trees[arm], env=worker_env())
        if p.stdin is None or p.stdout is None:
            raise TraceFailed("no pipe")
        try:
            p.stdin.write(address + "\n")
            p.stdin.flush()
        except BrokenPipeError:
            raise TraceFailed("worker ended") from None
        if not select.select([p.stdout], [], [], WORKER_TIMEOUT_S)[0]:
            p.kill()
            raise TraceFailed("worker timed out")
        line = p.stdout.readline()
        out = json.loads(line) if line else {"error": "worker ended"}
        return accept_reply(dict(out), etherscan_answers)

    def close(self) -> None:
        for p in self.procs.values():
            if p.stdin:
                p.stdin.close()
            p.wait(timeout=30)


def run(root: Path, trees: dict[str, Path], resume: bool, tracer: Callable[[str, str], Record] | None = None,
        probe: Callable[[], bool] = etherscan_answers) -> dict[str, Any]:
    manifest, wallets = verify(root, trees)
    (root / CACHE).parent.mkdir(parents=True, exist_ok=True)
    with start(root, resume):
        workers = tracer or Workers(root, trees)
        sha = _sha(root / MANIFEST)
        try:
            done = execute(wallets, root / JOURNAL, sha, workers, probe, ARMS, MAX_ATTEMPTS, ORDER_SEED)
        finally:
            if isinstance(workers, Workers):
                workers.close()
        report = {"mode": "final-v4", "synthetic": False, "manifest": manifest, "manifest_sha256": sha,
                  "journal_sha256": _sha(root / JOURNAL), "finished_at": _now(),
                  "control_draw": control_draw(root), **build_report(wallets, done, manifest["thresholds"])}
        (root / RESULT).parent.mkdir(parents=True, exist_ok=True)
        with (root / RESULT).open("x", encoding="utf-8") as fh:
            fh.write(json.dumps(report, indent=1, sort_keys=True) + "\n")
            _sync(fh)
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="step", required=True)
    m = sub.add_parser("manifest")
    m.add_argument("--old-commit", required=True)
    m.add_argument("--new-commit", required=True)
    m.add_argument("--threshold-old", type=int, default=40)
    m.add_argument("--threshold-new", type=int, default=40)
    for name in ("check", "run"):
        s = sub.add_parser(name)
        s.add_argument("--old-tree", type=Path, required=True)
        s.add_argument("--new-tree", type=Path, required=True)
        s.add_argument("--resume", action="store_true")
    a = p.parse_args(argv)
    if a.step == "manifest":
        if (ROOT / LOCK).exists() or (ROOT / RESULT).exists():
            raise SystemExit("a run has started; its manifest cannot change")
        body = make_manifest(ROOT, a.old_commit, a.new_commit, {"old": a.threshold_old, "new": a.threshold_new})
        (ROOT / MANIFEST).write_text(json.dumps(body, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {MANIFEST}, sha256 {_sha(ROOT / MANIFEST)}; commit it before the run")
        return 0
    trees = {"old": a.old_tree, "new": a.new_tree}
    if a.step == "check":
        manifest, wallets = verify(ROOT, trees)
        print(f"all pinned inputs match; {manifest['wallets']}; no request was made")
        return 0
    if not os.environ.get("ETHERSCAN_API_KEY"):
        raise SystemExit("ETHERSCAN_API_KEY is not set")
    report = run(ROOT, trees, a.resume)
    for t in ("test_a_mew_forta", "test_b_scamsniffer"):
        for arm in ARMS:
            v = report[t]["versions"][arm]
            print(t, arm, {k: v[k] for k in ("tp", "fp", "fn", "tn")}, v["recall"]["rate"],
                  v["precision"]["rate"], v["false_positive_rate"]["rate"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

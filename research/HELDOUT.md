# The held-out test, third version

> Superseded by the larger final test, [`FINAL_RESULT_V4.md`](FINAL_RESULT_V4.md). These wallets are now development data.

This file explains how the old and new ChainTrace are compared on wallets nobody has looked at.
The test is run once. Its result is reported whether it is good or bad.

## Why a new test set

The test half of `research/splits.json` is used up. It was already scored twice, with the old and the new
heuristics, and its results are published, so choices made since then may have been shaped by it. It was also
never fully unseen: 18 of its 49 controls had been in the first 30/30 live run (`live_metrics.json`), and so had
12 of the 48 tune controls. None of its darklisted wallets had. Do not use it for any new claim.

The earlier live runs also gave the detector the MEW and forta darklists as labels. Those lists are the
ground truth. A wallet's own label never counted, but a listed counterparty did, which can raise recall unfairly.
In this test neither version sees them.

## What is compared

| Arm | Code | Labels | Used for |
|---|---|---|---|
| `old` | old commit | that commit's own `known_entities.json` (20 entries) | main comparison |
| `new` | new commit | that commit's own `known_entities.json` | main comparison |
| `old_code_new_labels` | old commit | the new commit's labels | optional breakdown |

The first two are each system as it really was, minus the darklists. Every headline number, test and interval uses
only these two. The third arm shows how much of the change comes from new labels and how much from new code. It runs
only if the manifest was made with `--with-label-arm`, so it cannot be added once results are known. It is reported
in a separate section marked secondary.

## What is in it

| Group | File | Size | How it was chosen |
|---|---|---|---|
| Darklisted | `heldout_v3.json` | 200, plus 100 in reserve | Random draw from the two pinned darklists |
| Controls, blocks 19-21M | `heldout_v3_controls.json` | 100, plus 50 in reserve | Senders in random blocks, seed 20261226 |
| Controls, blocks 4-16M | same file | 100, plus 50 in reserve | Senders in random blocks, seed 20261227 |

- **Darklisted wallets.** Any wallet used before is left out, and so is any wallet sharing a named campaign with
  one. At most one wallet per named campaign is drawn. The seed comes from the hashes of the lists, so nobody
  could try several seeds. Contracts stay in, because the published recall included them.
- **Controls.** The filters are those of `sample_controls.py`: no contract code, nonce below 5,000, on no darklist,
  and not used before. This screening is the same for every arm. The second era exists because many darklisted
  wallets are older than the first controls.
- **Hubs.** A sender with 5,000 or more rows in any history list is left out when the controls are drawn. That
  happens before any score exists. After that no wallet is dropped, even if its history fills the page limit.
- **Reserves.** The runner never touches them. They may be used only if a problem unrelated to scores is found
  before the run starts, in the order listed, and the change must be written down here.

A darklist label means that a public list named the address. It is not proof of theft. A control is an ordinary
sender that is on no list, which is not proof of innocence. Both limits belong in any report of the result.

## Rules

1. Nobody prints, opens or looks up a wallet in these files before the run. The scripts print only counts and hashes.
2. All tuning, including the threshold, is done on the tune split and finished before the manifest is made.
3. One run. If the new code does badly, that is the result.
4. Do not delete the lock, the journal or the result to run again. Commit all three.

## Steps

The key goes in `.env` as `ETHERSCAN_API_KEY`. `LISTS` is a folder with `mew_addresses-darklist.json` and
`forta_phishing_scams.csv` in the exact versions whose hashes are in `splits.json`. The lists change over time;
if `scripts/fetch_datasets.py` brings a newer version, the scripts refuse it, and the older commit must be used.

```bash
# 1. Optional: rebuild the darklisted half and compare it with the committed file
python -m research.make_heldout --lists LISTS --out /tmp/check.json && cmp /tmp/check.json research/heldout_v3.json

# 2. Draw the controls (needs the key). If it stops, run the same command again to continue.
python -m research.sample_heldout_controls --lists LISTS
#    Commit research/heldout_v3_controls.json and research/heldout_v3_controls.progress.jsonl

# 3. Check that every mixer label is a contract (needs the key)
python scripts/check_entity_contracts.py --category mixer

# 4. Finish and commit the new code, then pin everything and commit the manifest
python -m research.heldout_run manifest --old-commit cb2eb38 --new-commit NEW --threshold-old 40 --threshold-new 40 --with-label-arm
#    Commit research/heldout_v3_manifest.json

# 5. Check out both versions side by side and verify; this makes no request
git worktree add --detach ../ct-old cb2eb38
git worktree add --detach ../ct-new NEW
python -m research.heldout_run check --old-tree ../ct-old --new-tree ../ct-new

# 6. The one run. If it stops, add --resume.
python -m research.heldout_run run --old-tree ../ct-old --new-tree ../ct-new
```

## What the runner enforces

- The manifest pins the SHA-256 of both wallet files, each arm's label file and the runner's own code, plus both
  commits, the thresholds and the trace settings. The run stops if any of them changed or is not committed, or if a code
  tree is at another commit or has local changes.
- The lock file is created before the first request. A second process, a second start or a different manifest is
  refused. Once a result exists, on disk or anywhere in the git history, the set cannot be scored again.
- No frozen wallet, reserves included, may be in either version's label file. If one is, the scripts stop and say
  only how many.
- `--resume` traces only wallets without a result. A finished trace is never repeated.
- All arms trace the same wallets with the same time budget, node budget and request rate, one right after the other,
  and take turns to go first.
- All arms share one response cache, empty at the start. See the next section.
- Only the new code reads internal transactions (`read_internal`), because the old code cannot.
- A failed trace is retried after the first pass, three attempts in all. Then it counts as not flagged. This lowers
  recall for a darklisted wallet and lowers the false-positive rate for a control, so failures are reported per group.
- If Etherscan does not answer at all, the run stops and nothing is counted against any wallet.

These are guards against mistakes. Someone who rewrites the git history can get past them.

## The shared cache

When two arms make the same request, the second gets the stored reply, so both see the same chain data.

When their requests differ, each arm fetches its own data. The new code asks for internal transactions, which the old
code never does, and it may follow other addresses because of them or because of new labels. Those replies are
fetched moments later, so a transaction made in between could be seen by one arm only. The effect should be tiny.

Sharing has one side effect: the arm that goes second waits less, so it is less likely to run out of time. Taking
turns spreads this evenly over the arms but does not remove it for a single wallet. The report shows, for each arm
and group, how many requests it made, how many came from the cache, how many went to Etherscan, and how many
traces ran out of time.

## Privacy tools

Seven of the new labels are RAILGUN (5) and Privacy Pools (2). These are privacy tools with legitimate users, and using
one is not evidence of a crime. They are in the mixer category, where a single hit scores 40 and reaches the flag line.
Their effect is therefore reported on its own: each wallet is scored a second time without those seven labels, on
the same traced graph, and the report counts, by group, the wallets flagged only because of them and the wallets
whose score they changed (`privacy_tool_labels`).

## What is reported

For each version: raw TP, FP, FN and TN; recall, precision and false-positive rate with 95% Wilson intervals; the
false-positive rate for each control era; the same scores for wallets with outgoing transfers and for contracts; and
how many traces failed, were cut short, lost rows to validation, or could not read internal transactions
(`internal_status`: `not_read`, `ok`, `timed_out` or `failed`).

For old against new: exact McNemar tests for recall and for the false-positive rate, and paired bootstrap intervals
for all three differences (10,000 draws, fixed seed, controls redrawn within each era).

Two cautions when quoting it. Precision depends on having equal numbers of darklisted wallets and controls; in real
use, where few wallets are bad, it would be lower. And the main comparison mixes two changes, code and labels; only
the secondary arm can tell them apart.

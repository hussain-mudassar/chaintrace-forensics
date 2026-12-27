# Progress log: improve/recall-v2

Read this first when continuing the work. Newest decisions are at the end of each section.

## State

| Phase | Status |
|---|---|
| 1 Check the test | in progress |
| 2 Data splits | not started |
| 3 Improve | not started |
| 4 Final test, once | NOT RUN |

Rules that never change: no push, merge, deploy, deletion of data or weakening of a test. Never open or print
`research/locked/` or `data/locked/`; only the scoring script reads them, in Phase 4.

## Decisions

1. **Base commit.** `improve/recall` no longer exists on GitHub; it was merged as pull request 27. This branch starts
   at its last commit, `29e29a7`, whose files are identical to `main` (`53c9e3b`). So `main` is not behind the detector.
2. **No response cache survived.** Every development wallet is fetched again, into `data/dev_v4.db` (git-ignored).
3. **Etherscan key.** Checked: 3 requests/s ("Max calls per sec rate limit reached (3/sec)") and 100,000 credits a day,
   reset at 00:00 UTC. One process, `research/live.py`, makes every request, at 2.8/s.
4. **Lists.** The MEW and Forta files match the SHA-256 pinned in `splits.json`. Copies are in `data/lists/` (git-ignored).
5. **ScamSniffer licence: GPL-3.0.** The address list stopped updating in February 2024 (their README). To avoid
   redistributing it, the locked file stores positions in the pinned file (commit and SHA-256), not addresses.

# Progress log: improve/recall-v2

Read this first when continuing the work. Newest decisions are at the end of each section.

## State

| Phase | Status |
|---|---|
| 1 Check the test | done |
| 2 Data splits | done: three locked files, hashes in decision 10 |
| 3 Improve | done: A, B, C, E kept; D, token sweep dropped; F offline only |
| 4 Final test, once | **done, never run again.** Recall 45.8% (MEW and Forta), 14.0% (ScamSniffer), false alarms 2.6%; see `FINAL_RESULT_V4.md` |

**Approved and done on 28 December:** website, README, CLAUDE.md, SECURITY_AUDIT.md and paper describe the new rules and the final result.
Real cases 1 and 3 were rebuilt with the frozen rules (case 3: 57 -> 74, it now shows a split sweep). No rule changed after the test.
**Next step:** push, merge and deploy only when the owner says so. All 1,740 final-test wallets are now development data.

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
6. **Rate.** Default is now 2.8/s; the daily-quota reply is no longer retried; the largest recipients are read first.
7. **Final test rules** (`FINAL_TEST.md`, `final_run.py`, `evasion.py`) were committed before any new detector rule.

8. **Fair development controls.** 556 of 560 drawn from 1,411 blocks (seed 20270101): 496 matched on first-active year,
   activity and "never sent anything", 60 that behave like exchange deposit addresses. Four receive-only places of 2020-2022 stayed
   empty. Receive-only wallets almost never appear among random block participants (1 kept in 72 blocks), so when only
   their places were left the sampler looked at recipients only and skipped wallets that had sent a transaction.
   `dev_controls_v4.json`, SHA-256 `9cc80e3f345160546e9b1aa067d43a5deae62ecc27dfc78127a81c05cd3e8e0d`.
9. **Acceptance rule** (`research/dev_cv.py`, fixed before any rule was tried): groups stay in one fold; at most 3% false
   alarms on the fair controls and, separately, on the older ones; a change must catch more than it loses.
10. **Locked final test.** SHA-256: `controls.json` `28da8b1dd1e63edf242160361539609482f3fcf0dbf86406f7c4e5f9d5304764`;
    `listed.json` `945941f41a02c104cbff20d22ee6e9c501c09a37d540ec40ebc29b1f596bd10e`; `scamsniffer.json`
    `c63c864852a3ccabbb85e7fdffce6199b86d2c068be8efd3d89a3843f8b6221e`.
11. **Deviation: 940 locked controls, not 1,000** (840 matched, 100 deposit-like). The draw was stopped after 1,370 blocks, not at
    3,000. The last 60 places arrived at about 2 per 50 blocks (1,100 requests), so the rest would have cost about 36,000 requests, more than
    was left of the day. Decided from the printed counts only; no locked wallet had been scored. The empty places are the
    rarest kinds of wallet, so the test controls are slightly easier to find than a perfect match. No replacement was drawn.

## Honest baseline (current rules, development wallets, clean labels)

| Group | Flagged | Share |
|---|---|---|
| Listed | 202 of 700 | 28.9% |
| Fair controls, matched | 13 of 496 | 2.6% |
| Fair controls, deposit-like | 1 of 60 | 1.7% |
| Fair controls that sent something | 14 of 471 | 3.0% |
| Old block senders / quiet | 10 of 397 / 1 of 100 | 2.5% / 1.0% |

**False alarms do not rise on the fairer controls** (2.5% together, against 3% in the third held-out test). But the family "sent
something" is already at the limit, so a rule that only adds flags cannot be kept: room has to come from tightening an old rule.
COLLECT_SWEEP makes 10 of those 14 false alarms and 181 of the 202 catches.

**The two timeouts are gone** at 2.8/s, empty cache, 35 s: 90 requests in 32.2 s and 88 in 31.5 s. The margin is 3 seconds and
holds only while nothing else uses the key.

**First look at a profile model** (own history only, grouped 5-fold, threshold chosen inside the four training folds): logistic
with 25 facts 45.6%, with 13 facts 42.9%, yes/no points 36%, LightGBM 48.1%, volume alone 31.6%. More facts did not help.

## Phase 3 log, one idea at a time

| Step | Listed (700) | Fair (556) | Fair, sent (471) | Older (497) | Kept |
|---|---|---|---|---|---|
| Baseline | 202 | 14 | 14 | 11 | |
| D. Fixed-ratio payout split | +0 | +0 | +0 | +0 | **no** |
| C. Sweep into a busy service is a weak lead | 201 (-1) | 11 | 11 | 8 | yes, with A: it makes the room |
| A. Crowd of one-time payers, few payments out | 228 (+27) | 12 | 12 | 10 | yes |
| B1. Split sweep added | 281 (+53) | 14 | 14 | 13 | yes, with B2 |
| B2. Single sweep: 75% of the money within 30 days, dust ignored | 271 (-10) | 9 | 9 | 12 | yes: a safety margin |
| E. Wallet profile, six facts (out of fold) | 303 (+32) | 11 | 11 | 12 | yes |
| F. LightGBM instead of E, offline only | 317-318 | 11-13 | 11-13 | 14 | not shipped, by design |
| B3. Token sweep | 287 with B1 | 18 | 18 | 18 | **no**: breaks every limit |

- **D failed.** About 200 variants; no wallet repeats a fixed ratio, and odd ratios (12.5%, 17.5%...) score as well as 20/80. The
  receiving side cannot be tested: the graph does not hold the sibling's payment. Code stays on branch `build/idea-d` only.
- **C.** Service = paid by 50+ addresses within 8 days. The main destination is one for 3% of listed, 31% of fair, 85% of deposit-like
  wallets. "The wallet itself behaves like a deposit address" cost 12 catches for 1 fair false alarm: not used. Alone C fails the rule (0 gained, 1 lost).
- **A.** Pure receive-only scoring gains 3-4 wallets. What works is counting payments out, not money kept. Its constants were chosen after
  seeing all development data; chosen on four folds and counted on the fifth: +28 listed, +1 fair, +2 older.
- **B.** Constants were chosen on all development wallets, so 271 is optimistic. Chosen on four folds and counted on the fifth, split and
  single rule together give 245-284 depending on the margin; about 245-265 is realistic. Known weakness, kept in a test: five friends who collect
  in a week and pay two sellers look the same. Slow collections over months escape.
- **E.** Points: senders +12 (full at 20), round amounts +10, repeat payers -13, long life -12, use of contracts -11, gone within a day -7;
  1 or more flags. `research/profile_lab.py` fits it, `results/profile_v4.json` holds every variant.
  - The builder's first version caught 306 but flagged this repository's own benign sample and several innocent wallets made for the other rules (payroll, shop
    with suppliers, donations). Added: half of the ETH within 30 days, something sent on, not mostly refunded, main destination no busy service. Cost: 3 catches.
  - I first also required three payers (281 caught) because one person emptying two old wallets looks the same. Reversed: of 146 ordinary
    wallets with exactly two payers the profile flags none, and it catches about 15 listed ones. The weakness is kept in a test.
  - Dropped because small gifts would be flagged: no 1 ETH minimum (326 caught). Volume alone and the sampling variables alone catch next to nothing.
  - Evasion on development data: ten empty contract calls halve what the profile alone fires on (217 -> 110); one tiny payment a year later leaves 79.
- **Score.** COLLECT_SWEEP, SPLIT_SWEEP, CROWD_COLLECTOR and WALLET_PROFILE count once together: they are one sign seen from four sides.
- **Target.** 50% recall is not reached on development data: 43.3%, and rules A and B were chosen on the same wallets, so expect about 38-43% unseen.
  25% of listed wallets have no history, are contracts, or only ever got tokens.

### Separate table: scam lists used as labels (never a headline number)

`python -m research.dev_eval score --darklists`. The wallet's own list entry is hidden, those of its counterparties are not, so part of the
answer key leaks in through neighbours.

| Current rules, development wallets | Listed (700) | Fair (556) | Older (497) |
|---|---|---|---|
| Clean labels (the honest one) | 304 (43.4%) | 11 (2.0%) | 12 (2.4%) |
| With the MEW and Forta lists as labels | 343 (49.0%) | 27 (4.9%) | 20 (4.0%) |

## Reviews before the final test (three fresh reviewers)

**Code.** Fixed: a trace cut short when the daily quota ran out would have been scored as a real 0, mostly for the old version; now
Etherscan is asked and the run stops instead. Fixed: "without rule X" now switches the rule off instead of hiding its finding. Fixed: a
crash on absurd amounts, and a slow loop over recipients. Tests: nothing deleted, skipped or loosened. Left for the website update: the
frontend does not crash on the new rules but describes them wrongly; the API's 50-item evidence cap can cut the payments behind a lowered sweep.

**Cheating.** No leak of test data found. Fixed: the journal's git history also blocks a second start; the two evasions that hurt
the new rules most (ten empty contract calls, one late payment) join the final test; empty control places are written into the result.

To disclose with the result:
- The cross-validation fits only the points and the threshold inside the folds. The facts themselves were chosen on all development data. With
  facts chosen inside the folds too: 301 caught, but 15/15/15 false alarms, just over the limit.
- `long_life` and `contract_calls` may partly reflect how controls are drawn (block participants live longer and use contracts more). Without
  both facts: 283 caught, 12/12/15. The false-alarm rate holds for wallets sampled from blocks, not for all wallets.
- Development reuses the v2 test half and the third held-out set, as this task orders. The new version's numbers on those sets are not unseen results.
- "1 in 100" uses the false-alarm rate on matched controls with a history; it is not a population estimate.
- Both versions share one cache during the run, so a trace can be more complete than a user's first trace. The order alternates.

**Evasion.** Fixed, without any tuned constant (`tests/test_poisoning.py`):
- Forged token transfers. Any token contract can claim that a wallet paid a mixer; one such transfer (a few cents) flagged every innocent wallet.
  A token payment now counts only if the wallet itself sent the transaction.
- One byte of data on a payment made its recipient look like a contract and hid the sweep: catches fell from 303 to 125. Now 302 stay.
- A 0.001 ETH payment from the destination turned the sweep into a "refund". A refund now counts up to what that payer paid in.
- 20 strangers paying 0.001 ETH each flagged 387 of 545 ordinary wallets. The crowd rule now needs 1 ETH in total.

Together 303 -> 305; after refitting the profile with the same recipe 304 out of fold, false alarms 11/11/12 as before.
Points now: senders +13, round amounts +9, repeat payers -14, long life -12, use of contracts -12, gone within a day -7.

Not fixed, to disclose:
- A new address per victim (25 of 303 left), 5,000 fake token rows that fill the wallet's history (26), washing own funds for half a year (26), or 50 cheap
  payers that make the destination look like a service (86) defeat almost every behaviour rule.
- About 1 ETH in small gifts can still flag most ordinary wallets.
- Ordinary short-lived collecting wallets are flagged: a landlord's or shop's first month, a group trip, crowdfunding, an inheritance from four wallets, two
  exchange withdrawals and one purchase. The controls hold only a few such wallets (2 of 5 with 5-30 payers were flagged), so 2% says little about them.
- A history that could not be read in full means "not judged", not "clean".

## Phase 1 audit reports (four read-only agents)

**Sampling.** The suspicion about the old controls is confirmed. Medians and shares, wallets with history only:

| | Listed | Old block senders v2 / v3 | Quiet | Fair matched | Deposit-like |
|---|---|---|---|---|---|
| Wallets (without any history) | 700 (65) | 97 / 300 (0) | 100 (0) | 496 (0) | 60 (0) |
| First active, median year | 2019 | 2024 / 2021 | 2020 | 2019 | 2019 |
| Transactions, median (capped) | 14 | 758 / 271 | 22.5 | 14.5 | 84.5 |
| Receive-only | 10.6% | 0% / 0.7% | 1% | 16.9% | 0% |
| Senders / recipients, median | 6 / 2 | 83 / 54, 21 / 15 | 4 / 3 | 4 / 2 | 5 / 1 |
| Lifespan, median days | 184 | 835 / 718 | 426 | 247 | 517 |
| Contracts | 78 | 0 | 0 | 0 | 0 |

Every old control was the sender of the first transaction of a block. What still differs after matching: listed wallets have
more ETH senders (7 against 2) and got more ETH (7.2 against 0.9). That can be scam behaviour, or lists naming wallets with many
victims; the data cannot tell. Controls may contain unlisted scams, which makes the measured false alarms too high, not too low;
none is removed for being flagged. Fixed before the locked draw: contracts no longer count towards the receive-only places
(158 of 900 would have been 91), a crash when the last place fills, unlogged skipped blocks, resuming after a half line, and
the block limit (3,000, committed in advance).

**Leakage.** No path from a scam list into the v3 headline. Labels: 0 of 58 known entities are on any scam list or among
the development wallets. But the *controls* differ from the listed wallets by selection: senders only, no contracts,
nonce and hub caps, later era. A profile model trained on them would learn the sampling. Never use as features:
contract code, dates, blocks, age, nonce, cap flags, counterparty list membership. `run_live()` in `benchmark.py`
still defaults to `labels="with-darklists"`; only its command line defaults to clean. The API and the CLI load the darklists as labels if
`fetch_datasets.py` was run, so published numbers describe the tool with clean labels only.

**API.** The two timeouts were at 2.5/s, not 4/s: they needed about 85 and 88 requests, and 35 s x 2.5/s allows about 88. At
2.8/s 98 fit. The design maximum is 140 requests (50 s), so a timeout stays possible. 175 of 216 traces had at least one
repeated request. Not done: longer API time budget, shared cool-down after a refusal (product decisions).

**Misses** (282 listed development wallets, 196 missed; controls then available were the old ones):

| Cause | Misses |
|---|---|
| No transactions at all | 27 |
| Contract | 28 (18 moved nothing of value) |
| Receive-only, ETH from 1 / 2-9 senders | 5 / 2 |
| Receive-only, tokens only | 17 |
| Tokens left, no ETH left | 1 |
| ETH left, but 0-2 senders | 57 |
| 3+ senders, main destination a contract, hub or router | 10 |
| 3+ senders, split over 2 / 3 / 4+ recipients | 8 / 9 / 24 |
| 3+ senders, more than 5% kept | 8 |

71 of the 196 show almost no usable behaviour, so about 75% recall is a ceiling. Best lead: 5+ senders, most value from
first-time payments, 90%+ passed on however it is split (38 misses, 3 of 97 old controls). A fixed 20/80 payout is
not visible: 4 listed wallets against 26 of 97 controls. 20 misses pay an address that behaves like an exchange deposit.

**Misses, all 700 listed development wallets** (498 missed, 202 caught = 28.9%; counted before any rule was tried):

| Cause | Misses |
|---|---|
| No transactions at all | 63 |
| Contract | 66 |
| Receive-only, tokens only | 45 |
| Receive-only, ETH from 1 / 3-9 / 10+ senders | 8 / 2 / 2 |
| Tokens left, no ETH left; history incomplete | 4 |
| ETH left, 0 / 1 / 2 senders | 1 / 84 / 56 |
| 3+ senders, main destination a contract, hub or router | 28 |
| 3+ senders, split over 2 / 3 / 4+ recipients | 31 / 29 / 62 |
| 3+ senders, more than 5% kept | 17 |

174 of 700 (25%) have no history, are contracts or only ever got tokens, so about 75% recall is the ceiling. Splitting is
the largest cause that a rule can reach (122), then too few senders (141). Receive-only with many senders: 4 wallets.

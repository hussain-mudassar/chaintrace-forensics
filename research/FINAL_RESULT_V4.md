# Final test of improve/recall-v2, run once

Old version `29e29a7`, new version `3c2a7ee`, both frozen before the run. 400 wallets from the MEW and Forta lists, 400 from
ScamSniffer, 940 ordinary wallets, none scored before. No scam list feeds a label, feature or rule. Nothing was changed after
the results were seen. Full data: `results/final_v4_result.json`. Intervals are 95% Wilson.

**The target of 50% recall was not reached. The false-alarm target was (2.6%, interval 1.7 to 3.8%).**

| | Old | New |
|---|---|---|
| Recall, MEW and Forta | 117/400 = 29.3% (25.0-33.9) | **183/400 = 45.8% (40.9-50.7)** |
| Recall, ScamSniffer | 20/400 = 5.0% (3.3-7.6) | **56/400 = 14.0% (10.9-17.7)** |
| False alarms (same controls in both tests) | 30/940 = 3.2% (2.2-4.5) | **24/940 = 2.6% (1.7-3.8)** |
| ... of which exchange-deposit-like | 4/100 | 0/100 |
| Precision, MEW and Forta | 117/147 = 79.6% (72.4-85.3) | 183/207 = 88.4% (83.3-92.1) |
| Precision, ScamSniffer | 20/50 = 40.0% (27.6-53.8) | 56/80 = 70.0% (59.2-78.9) |
| Precision if 1 wallet in 100 were a scam, MEW and Forta | 8.5% (6.0-11.9) | 15.3% (10.7-21.3) |
| ... ScamSniffer | 1.6% (0.9-2.7) | 5.3% (3.4-8.0) |

**Paired McNemar test (exact).** MEW and Forta: 71 newly caught, 5 lost, p = 5e-16. ScamSniffer: 36 newly caught, 0 lost,
p = 3e-11. False alarms: 10 new, 16 gone, p = 0.33, so the drop in false alarms may be chance.

| Recall by group | MEW and Forta, old | new | ScamSniffer, old | new |
|---|---|---|---|---|
| With outflows | 117/310 | 183/310 (59.0%) | 20/195 | 56/195 (28.7%) |
| Receive-only | 0/26 | 0/26 | 0/11 | 0/11 |
| No transfer of value at all | 0/64 | 0/64 | 0/193 | 0/193 |
| Contracts (overlaps the rows above) | 7/46 | 6/46 | none | none |

| Recall by first year | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 |
|---|---|---|---|---|---|---|---|---|
| MEW and Forta, old | 9/31 | 48/140 | 12/40 | 20/64 | 9/27 | 19/60 | - | - |
| MEW and Forta, new | 17/31 | 68/140 | 17/40 | 33/64 | 15/27 | 33/60 | - | - |
| ScamSniffer, old | 0/1 | - | - | - | 0/4 | 12/131 | 8/69 | 0/1 |
| ScamSniffer, new | 0/1 | - | - | - | 0/4 | 36/131 | 20/69 | 0/1 |

Wallets without a known first year are missing from the year table only.

| New version with one rule removed | MEW and Forta (183) | ScamSniffer (56) | False alarms (24) |
|---|---|---|---|
| WALLET_PROFILE | 162 | 50 | 22 |
| COLLECT_SWEEP | 168 | 45 | 21 |
| SPLIT_SWEEP | 173 | 35 | 18 |
| ENTITY_MATCH | 174 | 50 | 22 |
| CROWD_COLLECTOR | 180 | 53 | 24 |
| FANOUT | 181 | 55 | 17 |
| RAPID_EXIT | 181 | 55 | 17 |
| PEELING_CHAIN | 183 | 56 | 23 |

The old version fell from 117 to 21 without COLLECT_SWEEP, so the new one depends far less on a single rule.

| Caught wallets still caught after an evasion | MEW and Forta, old (117) | new (183) | ScamSniffer, old (20) | new (56) |
|---|---|---|---|---|
| Sweep split over several addresses | 15 | 170 | 7 | 45 |
| Added delay | 106 | 179 | 18 | 54 |
| Dust senders | 117 | 183 | 20 | 56 |
| Ten app calls | 117 | 166 | 20 | 56 |
| One late payment | 117 | 165 | 20 | 51 |

These count wallets caught before the evasion. `after_evasion` in the result file counts all wallets flagged after it, so it
can be higher. The same changes applied to ordinary wallets raise false alarms to 38/940 (4.0%) for a split sweep and 35/940
(3.7%) for a delay.

**Changes by wallet.** Newly caught: `changes.newly_caught` in the result file. Newly lost: a0111, a0122, a0130, a0257, a0380; all five
were caught by the old, looser collect-and-sweep rule. Newly false-flagged: c0233, c0288, c0326, c0356, c0511, c0515, c0582, c0645,
c0716, c0903; SPLIT_SWEEP fires on eight of them and WALLET_PROFILE on four.

**How the run went.** 3,480 traces: 3,478 finished, none timed out. One ScamSniffer wallet (b0165) failed three times in both
versions because the reply was larger than the 20 MB safety limit; it counts as a miss. The run paused twice, at the 2-hour
limit of the cloud machine and at Etherscan's daily limit, and continued from its journal. No finding lacks a transaction hash.

**Limits.** The controls were sampled from blocks, so the false-alarm rate holds for such wallets only. 940 were locked instead of
1,000 (decision 11 in `PROGRESS.md`). "1 in 100" is an illustration, not an estimate of the real share. About half of the
ScamSniffer wallets never moved any value, so no behaviour rule can catch them.

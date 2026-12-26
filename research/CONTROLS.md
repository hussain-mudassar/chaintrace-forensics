# Live benchmark: control set

`python -m research.benchmark --live` compares **positives** (a seeded random sample of addresses on the
MEW and forta public darklists in `data/entities/`) with **controls**, ordinary wallets listed in
`research/control_addresses.txt`.

There is no trustworthy public list of benign Ethereum wallets, and the project will not invent one, so the
file ships empty. Fill it with addresses chosen by these criteria, and keep a note of where each came from:

1. **Externally owned account**, not a contract (Etherscan shows no contract code).
2. **Not an exchange, bridge, mixer, router or other service**: no Etherscan name tag, and not in
   `data/entities/` (the benchmark drops registry hits automatically and logs them in `controls_excluded`).
3. **Not a hub**: fewer than ~5,000 transactions, so its history fits the seed page budget
   (the benchmark drops any control whose own history fills the page cap and logs it).
4. **Not on any darklist** at selection time.
5. **Sampled, not hand-picked for behaviour**: for example, the sender of the first transaction in
   each of N blocks chosen with a fixed seed, keeping those that pass 1–4. Record the block numbers and the seed.

Do not attach any claim about who owns a control address. The benchmark stores only addresses and metrics.

Output: `research/results/live_metrics.json` for the first 30/30 run (classification at risk ≥ 25, the threshold at the
time), and `live_tune_v2.json` / `live_metrics_v2.json` for the tune and test splits (risk ≥ 40; per-group trace time, partial-trace rate,
stop reasons and per-heuristic firing rates, the controls excluded and any failures) and `live_metrics.csv`.
The synthetic `summary_stats.json` and `benchmark_metrics.csv` are never overwritten by a live run.

## Current control set

`research/control_addresses.txt` was produced by `python -m research.sample_controls --n 100 --seed 20261219`:
100 blocks drawn uniformly from 19,000,000–21,000,000, sender of each block's first transaction, kept if it has no
code, a nonce below 5,000 and no entry in `data/entities/` (39 kept; 57 skipped for nonce, 4 for code). Each line
records its block and transaction hash. Etherscan name tags are not available through the free API, so criterion 2
rests on the registry check and the nonce cap. The benchmark uses the first 30 that survive its own screening.

Second batch (to reach about 100 controls): `python -m research.sample_controls --n 160 --seed 20261220 --append`,
the same filters and block range; 58 kept, 94 skipped for nonce, 8 for code. The file now holds 97 controls.

## Tune/test split

`python -m research.make_splits --n-positives 100 --seed 20261219 --split-seed 20261221` writes
`research/splits.json`: 100 darklisted addresses (seeded sample of the MEW + forta lists; the SHA-256 of each
list file is recorded) and the 97 controls, each shuffled with the split seed and cut 50/50 into `tune` and
`test`. Heuristics and the detection threshold are chosen on `tune` only; reported numbers come from `test`
only (`python -m research.benchmark --live --split test`). Darklisted addresses with no outgoing transfer
(receive-only) are counted separately: the report gives recall on all of them and on those with outflows.

The test half has now been scored and published, so it cannot support new claims. New comparisons use the held-out
set and the one-run protocol in `research/HELDOUT.md`.

## Labels given to the detector

`--labels clean` (the default) lets the detector use only `data/entities/known_entities.json`. The MEW and forta
lists then only supply positives and screen controls. Every live result up to `live_metrics_v2.json` used
`--labels with-darklists`, where a darklisted counterparty also counted as a finding. New results record the
choice, the hash of each label file, the request rate, and whether internal transactions were read. Results from
different label modes are not comparable. A full internal-transaction list now also marks a control as a hub.

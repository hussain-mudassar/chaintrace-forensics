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

Output: `research/results/live_metrics.json` (classification at risk ≥ 25, per-group trace time, partial-trace rate,
stop reasons and per-heuristic firing rates, the controls excluded and any failures) and `live_metrics.csv`.
The synthetic `summary_stats.json` and `benchmark_metrics.csv` are never overwritten by a live run.

## Current control set

`research/control_addresses.txt` was produced by `python -m research.sample_controls --n 100 --seed 20261219`:
100 blocks drawn uniformly from 19,000,000–21,000,000, sender of each block's first transaction, kept if it has no
code, a nonce below 5,000 and no entry in `data/entities/` (39 kept; 59 skipped for nonce, 2 for code). Each line
records its block and transaction hash. Etherscan name tags are not available through the free API, so criterion 2
rests on the registry check and the nonce cap. The benchmark uses the first 30 that survive its own screening.

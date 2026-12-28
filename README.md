# ChainTrace

**Deterministic, explainable fund-flow forensics for Ethereum wallet drainers.**

**Project URL:** https://chaintrace-forensics.vercel.app/

Wallet drainers trick users into signing malicious approvals, then move the stolen funds through mule wallets,
peeling chains, mixers, bridges and exchanges within minutes. ChainTrace reconstructs that flow from a single
seed address and explains every flag with evidence an investigator can check on-chain: exact transaction
hashes, timestamps, amounts and hop depth.

📄 **Technical report:** [`paper/ChainTrace_Study.pdf`](paper/ChainTrace_Study.pdf) (IEEE two-column, 7 pages) · [LaTeX source](paper/ChainTrace_Study.tex)

## Why ChainTrace

- **Source public, method published.** Every heuristic is specified in the paper and readable in `backend/heuristics.py`, `backend/rule_*.py` and `backend/wallet_profile.py`.
- **Deterministic.** The same input data (e.g. the SQLite cache) gives the same findings, score and timeline.
- **Every flag is checkable.** Findings and the timeline cite exact tx hashes and addresses that open on Etherscan.
- **Free to run** with a free Etherscan API key, for victims and small exchanges that can't buy an enterprise licence.

| | ChainTrace | Closed tools (Breadcrumbs, MistTrack, Arkham, Chainalysis) |
|---|---|---|
| Code & method | Source on GitHub; heuristics specified in the paper | Proprietary code, attribution data and scoring |
| Reproducibility | Same input data → same findings and score | Depends on vendor data and models you can't inspect |
| Evidence | Each flag cites tx hashes linked to Etherscan | Labels and scores come from the vendor's own attribution |
| Cost model | Free; bring your own free Etherscan key | Priced by each vendor |

Where the closed tools are far ahead: label coverage, address clustering and multi-chain tracing. ChainTrace covers
Ethereum mainnet with ~6,500 public labels and is meant to complement them.

## Highlights

- **Ingestion:** async Etherscan API V2 client (ETH + ERC-20), 2.8 req/s with back-off (the free tier allows 3), and every response cached in SQLite, so repeat investigations cost no API calls.
- **Eight explainable rules:** rapid fan-out, peeling chain, rapid exit, collect and sweep, split sweep, crowd collector, wallet profile and known-entity match, combined into a bounded 0–100 risk score and a chronological timeline.
- **Attribution:** loads public darklists (MyEtherWallet, Forta; 6,500+ addresses) plus mixer, privacy-tool and bridge contracts, each with a public source.
- **Interfaces:** CLI with JSON case export, a FastAPI service, and a React + Cytoscape.js command-center dashboard (Overview, Workspace and Methodology views).
- **Reproducible research:** benchmark runner, 300-DPI figures and the paper, all regenerable from one seed; a locked live test on 1,740 real wallets, scored once; 425 tests, no API key needed.

## Architecture

```mermaid
flowchart LR
    subgraph Ingestion
        ES[(Etherscan API V2<br/>txlist · tokentx · txlistinternal)] -->|2.8 req/s + back-off| F[fetcher.py<br/>async BFS trace, 1–2 hops]
        F <--> C[(cache.py<br/>SQLite response cache)]
    end
    F --> G[NetworkX<br/>directed multigraph]
    E[(entities.py<br/>darklists · mixers · bridges)] --> H
    G --> H[heuristics.py, rule_*.py, wallet_profile.py<br/>fan-out · peeling chain · rapid exit<br/>collect and sweep · split sweep<br/>crowd collector · wallet profile · entity match]
    H --> R[report.py<br/>risk score · timeline · evidence]
    R --> CLI[cli.py<br/>terminal + JSON report]
    R --> API[api.py<br/>FastAPI /api/trace /api/samples]
    API --> UI[React + Cytoscape.js<br/>dashboard]
    R --> B[research/benchmark.py] --> FIG[generate_figures.py<br/>paper/figures]
```

## Key findings

### Live test on wallets nobody had looked at (real addresses)

1,740 real addresses: 400 from the MEW and Forta darklists, 400 from the ScamSniffer list, and 940 ordinary wallets drawn
from random blocks to match listed wallets in first year and activity (100 of them behave like exchange deposit
addresses). They were locked, with their hashes committed, before the new rules were tuned, and **scored once**. The
previous and the current version traced the same wallets, 2 hops, flagged from 40. Neither version saw a scam list.

| Metric | Previous version | **Current version** |
|---|---:|---:|
| Recall, MEW and Forta | 0.293 (117/400) | **0.458 (183/400)** |
| 95% interval | 0.250-0.339 | 0.409-0.507 |
| Recall, ScamSniffer | 0.050 (20/400) | **0.140 (56/400)** |
| 95% interval | 0.033-0.076 | 0.109-0.177 |
| False alarms (ordinary wallets flagged) | 0.032 (30/940) | **0.026 (24/940)** |
| 95% interval | 0.022-0.045 | 0.017-0.038 |
| Precision, MEW and Forta | 0.796 | **0.884** |
| Precision, ScamSniffer | 0.400 | **0.700** |
| F1, MEW and Forta | 0.428 | **0.603** |
| Recall among wallets that sent money, MEW and Forta / ScamSniffer | 0.377 / 0.103 | **0.590 / 0.287** |
| Precision if 1 wallet in 100 were a scam, MEW and Forta / ScamSniffer | 0.085 / 0.016 | **0.153 / 0.053** |

Exact McNemar tests: recall p < 0.000001 on both lists; false alarms p = 0.33, so the drop in false alarms may be chance.
Full tables (by year, with each rule removed, after evasion): [`research/FINAL_RESULT_V4.md`](research/FINAL_RESULT_V4.md).
Protocol, written in advance: [`research/FINAL_TEST.md`](research/FINAL_TEST.md). Raw result: `research/results/final_v4_result.json`.

**What the result says.**
- **The goal was a recall of 0.50, and it was missed.** It still misses more than half of the MEW and Forta wallets and 6 in 7
  ScamSniffer wallets. A low score does not clear a wallet.
- **Some wallets cannot be judged.** 64 of the MEW and Forta wallets and 193 of the ScamSniffer wallets never moved anything of
  value. None of the 37 listed wallets that only received was caught.
- **It no longer rests on one rule.** Without its most important rule the new version still catches 162 of 183. The previous
  version fell from 117 to 21.
- **In everyday use most flags would be wrong.** Scams are rare among ordinary wallets: at 1 in 100, about 15% of flags would
  be right. A flag is a reason to look, not a verdict.
- **It lost 5 catches and flagged 10 new ordinary wallets**, while 71 listed wallets are newly caught and 16 false alarms are gone (MEW and Forta test).

**What changed and why** (decided on other wallets, log in [`research/PROGRESS.md`](research/PROGRESS.md)):

| Change | Why |
|---|---|
| Split sweep: ETH from ≥ 5 senders within weeks, ≥ 90% of it sent on to 2 or more ordinary addresses | the largest cause of misses that a rule can reach |
| Crowd collector: ≥ 20 senders, most of them once, hardly any payment out | finds collecting wallets that are emptied in a few large payments |
| Wallet profile: six facts about the wallet's own history, fixed points, each one shown | wallets that fit no single pattern |
| Collect and sweep is stricter: 75% of the money within 30 days, dust ignored | people and shops are paid all year |
| A sweep into a busy service, such as an exchange, is only a weak lead | that is what a shop's exchange deposits look like |
| The four collecting rules count once together | they are one sign seen from four sides |

Tried and dropped because they did not help: fixed payout splits such as 20/80, and token sweeps.

![Precision, recall and F1 vs. threshold on the live tune split](paper/figures/fig4_threshold_sweep.png)

The threshold, **40**, was picked earlier on a separate tune split (`research/results/live_tune_v3.json`, rules of that time)
by a rule fixed in advance: the highest F1 among thresholds with a false-positive rate ≤ 10%. It was not changed for this test.

**Earlier live runs** are kept in `research/results/`. `heldout_v3_result.json` is the previous held-out test (200 + 200
wallets, scored once: recall 0.285, precision 0.905, false-positive rate 0.030 for what is now the previous version).
`live_metrics.json`, `live_v1heur_test.json` and `live_metrics_v2.json` used the darklists as labels, so their recall is
inflated and not comparable.

### Synthetic benchmark (assumed behaviour model)

> From `python -m research.benchmark --synthetic`: 60 generated wallets (30 drainer, 30 control) whose behaviour
> follows an **assumed** model, analysed by the unmodified engine at the same 2-hop depth as live traces. They
> characterise the implementation, not real-world detection rates.

| Metric (risk ≥ 40 = detected) | Drainer | Control |
|---|---:|---:|
| Detected | 22 / 30 (73.3%) | 0 / 30 (0.0%) |
| Mean risk score | 40.1 | 5.5 |
| Median time to first mixer / bridge / CEX | 14.1 min | ≈ 19 days |
| Peeling chain · Rapid exit · Collect and sweep fired | 16.7% · 16.7% · 16.7% | 0% · 0% · 0% |
| **Precision / Recall / F1** | **1.000 / 0.733 / 0.846** | |

Recall was 0.600 before the new rules. The wallet profile adds 4 slow drainers; split sweep also fires on 4, which were caught already.

**Why the 8 synthetic drainers were missed** (`misses_by_reason` in `research/results/summary_stats.json`):

| Reason | Misses |
|---|---:|
| CEX-only exit (medium weight stays below the threshold) | 4 |
| Exit beyond traced depth (bridge past hop 2) | 2 |
| Mules reach no mixer within traced depth | 1 |
| Slow drainer (waits days; no heuristic fires) | 1 |

**Risk score.** Each finding contributes `p = weight[severity] × confidence` and
`score = round(100 × (1 − Π(1 − p)))`, so findings add up with diminishing returns and the score stays in 0–100
(two confident mixer hits give 64, not 100). Of several fan-outs, peeling chains or rapid exits, only the strongest of
each rule counts, except rapid exits within one reported fan-out, and the four collecting rules count once together. The weights live in one place, `RISK_WEIGHTS` in
`backend/heuristics.py`:

| Severity | Weight | Why |
|---|---:|---|
| critical (mixer, darklist exit, the four collecting rules) | 0.40 | Decisive on its own: one confident hit scores 40, exactly the threshold |
| high (bridge, unusual ≥8-way fan-out, ≥3-step peel) | 0.25 | One hit scores 25: needs one more signal |
| medium (CEX deposit, rapid exit, weaker structure) | 0.12 | A lead that needs corroboration: one hit scores 12 |
| low (peel continuing beyond traced depth, findings about hubs, sweep into a busy service) | 0.05 | A lead for the analyst; never decisive |

**Sensitivity** (`research/results/sensitivity.json`, same findings rescored, synthetic):

| Setting | Precision | Recall | F1 |
|---|---:|---:|---:|
| threshold 25 | 0.917 | 0.733 | 0.815 |
| threshold 40 (default) | 1.000 | 0.733 | 0.846 |
| threshold 55 | 1.000 | 0.200 | 0.333 |
| critical weight ×0.8 (threshold 40) | 1.000 | 0.300 | 0.462 |
| all weights ×0.8 (threshold 40) | 1.000 | 0.267 | 0.421 |
| all weights ×1.2 (threshold 40) | 1.000 | 0.733 | 0.846 |

**The threshold is fragile.** A lone mixer, darklist or collecting finding scores 39.6 and rounds to exactly 40,
so lowering the critical weight by 20% drops 13 synthetic drainers below the line (F1 0.846 → 0.462). Changing the high,
medium or low weight alone by ±20% leaves F1 at 0.846. The weights are hand-set, not fitted.

![Heuristic firing rate and detection metrics](paper/figures/fig3_motif_detection.png)

Every finding cites at least one transaction hash.

## Limitations

- **Collecting money can be innocent.** A crowdfunding, a group trip or a shop's first month can look like one of the four
  collecting rules, and one such finding alone flags a wallet.
- **The rules can be dodged.** A new address for each victim, a history flooded with fake tokens, or a crowd of cheap payers
  defeats them. On the MEW and Forta catches, ten app calls or one late payment each hide about 18 of 183.
- **The synthetic generator shares assumptions with the heuristics.** The behaviour model was written by the same
  author as the detectors (fan-out windows, peel ratios, exit timing), so synthetic scores partly measure agreement
  with those assumptions and overstate real-world performance.
- **Darklist labels are noisy.** MEW and forta entries are community- and Etherscan-sourced phishing/scam tags, not
  verified drainer attributions; some are stale, mislabelled or collector addresses with no outflow. A live run inherits
  that noise in its positives.
- **Only 2 hops are traced on the hosted app.** 2 hops fits the serverless time limit; the CLI and a local API go up to
  4 hops under the same time and node budgets. Exits deeper than the traced depth (long peel chains, mules that move
  later) are not attributed; peeling chains still peeling at the last hop are flagged "continues beyond traced depth"
  (low severity) rather than silently dropped.
- **The false-alarm rate holds for wallets sampled from blocks.** They were matched to listed wallets by first year and
  activity; other kinds of wallet may be flagged more often. 940 were locked instead of the planned 1,000, for lack of API
  requests. Listed and ordinary wallets are sampled differently, so part of the gap may come from the sampling.
- **No Etherscan name tags.** Name tags are not available through the free API, so controls were screened only by the
  darklists and label file, a nonce cap, a code check and a history-size limit. A control could still be a known service.
- **Receive-only addresses.** Only the crowd collector rule can score a wallet that never sent anything, and it needs 20 or
  more payers. The unscored seed profile (SEED_ENTITY_MATCH, INBOUND_COLLECTOR) can still surface others.
- **Unread history is not judged.** If the wallet's history is too long to read in full, the collecting rules stay silent.
- **Internal transactions are read only for the traced wallet**, not for later addresses.
- **Severity weights are hand-set** (only the wallet profile points were fitted, on development wallets), CEX deposit attribution needs curated labels, and only Ethereum mainnet is covered.

## Quickstart

```bash
python3 -m venv .venv && . .venv/bin/activate   # Python 3.11+
pip install -r requirements-dev.txt
cp .env.example .env               # paste a free Etherscan key for live traces; samples work without one
python scripts/fetch_datasets.py   # optional: public darklists into data/entities/
```

```bash
python -m backend.cli trace 0xYourSeedAddress --hops 2 --out report.json   # --hops up to 4 locally
```

```bash
uvicorn backend.api:app --port 8000
```

```bash
cd frontend && npm install && npm run dev   # http://localhost:5173, three sample cases work offline
```

```bash
python -m research.benchmark --synthetic && python -m research.generate_figures
```

```bash
pytest
```

## AI assistance

ChainTrace was built with substantial help from **Claude Code** (Anthropic's coding agent), and the git history shows
it: most commits are authored by Claude Code on `claude/*` branches and were reviewed and merged by the author through
pull requests. Nothing in the history has been rewritten.

- **Author:** chose the problem (wallet-drainer forensics) and the scope; set the requirements and constraints for each
  phase (explainable heuristics, cited evidence, 1–2 hop live traces, security audit, synthetic-vs-live honesty);
  reviewed and merged every pull request; deployed the app and is responsible for the claims in the paper.
- **AI-assisted:** most of the implementation (backend, heuristics, API, dashboard, benchmark, figures), the tests,
  the security audit write-up, the paper draft and this README, each produced from the author's instructions.

All benchmark numbers come from the committed scripts; the synthetic ones are labelled synthetic wherever they appear.


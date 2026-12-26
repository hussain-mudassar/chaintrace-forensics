# ChainTrace

**Deterministic, explainable fund-flow forensics for Ethereum wallet drainers.**

**Project URL:** https://chaintrace-forensics.vercel.app/

Wallet drainers trick users into signing malicious approvals, then move the stolen funds through mule wallets,
peeling chains, mixers, bridges and exchanges within minutes. ChainTrace reconstructs that flow from a single
seed address and explains every flag with evidence an investigator can check on-chain: exact transaction
hashes, timestamps, amounts and hop depth.

📄 **Technical report:** [`paper/ChainTrace_Study.pdf`](paper/ChainTrace_Study.pdf) (IEEE two-column, 6 pages) · [LaTeX source](paper/ChainTrace_Study.tex)

## Why ChainTrace

- **Source public, method published.** Every heuristic is specified in the paper and readable in `backend/heuristics.py`.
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

- **Ingestion:** async Etherscan API V2 client (ETH + ERC-20), 4 req/s with back-off, and every response cached in SQLite, so repeat investigations cost no API calls.
- **Five formally specified heuristics:** rapid fan-out, peeling chain, rapid exit, collect and sweep, and known-entity match, combined into a bounded 0–100 risk score and a chronological timeline.
- **Attribution:** loads public darklists (MyEtherWallet, Forta; 6,500+ addresses) plus mixer, privacy-tool and bridge contracts, each with a public source.
- **Interfaces:** CLI with JSON case export, a FastAPI service, and a React + Cytoscape.js command-center dashboard (Overview, Workspace and Methodology views).
- **Reproducible research:** benchmark runner, 300-DPI figures and the paper, all regenerable from one seed; a held-out live test scored once; 271 tests, no API key needed.

## Architecture

```mermaid
flowchart LR
    subgraph Ingestion
        ES[(Etherscan API V2<br/>txlist · tokentx · txlistinternal)] -->|4 req/s + back-off| F[fetcher.py<br/>async BFS trace, 1–2 hops]
        F <--> C[(cache.py<br/>SQLite response cache)]
    end
    F --> G[NetworkX<br/>directed multigraph]
    E[(entities.py<br/>darklists · mixers · bridges)] --> H
    G --> H[heuristics.py<br/>fan-out · peeling chain<br/>rapid exit · collect and sweep<br/>entity match]
    H --> R[report.py<br/>risk score · timeline · evidence]
    R --> CLI[cli.py<br/>terminal + JSON report]
    R --> API[api.py<br/>FastAPI /api/trace /api/samples]
    API --> UI[React + Cytoscape.js<br/>dashboard]
    R --> B[research/benchmark.py] --> FIG[generate_figures.py<br/>paper/figures]
```

## Key findings

### Live test on wallets nobody had looked at (real addresses)

400 real addresses: 200 darklisted (a seeded sample of the MEW + forta lists) and 200 controls (senders of the first
transaction in random blocks, 100 from blocks 4-16M and 100 from 19-21M). They were set aside before any tuning and
**scored once**. The previous and the current version traced the same wallets, 2 hops, flagged from 40.

| Metric | Previous version | **Current version** |
|---|---:|---:|
| Recall (darklisted wallets flagged) | 0.055 (11/200) | **0.285 (57/200)** |
| 95% interval | 0.031-0.096 | 0.227-0.351 |
| Precision | 0.379 (11/29) | **0.905 (57/63)** |
| 95% interval | 0.227-0.560 | 0.807-0.956 |
| False-positive rate (controls flagged) | 0.090 (18/200) | **0.030 (6/200)** |
| 95% interval | 0.058-0.138 | 0.014-0.064 |
| F1 | 0.096 | **0.433** |
| Recall among the 147 with outgoing transfers | 0.075 | **0.388** |

Recall rose by 0.230 (95% bootstrap 0.160 to 0.305) and the false-positive rate fell by 0.060 (0.020 to 0.100).
Protocol: [`research/HELDOUT.md`](research/HELDOUT.md). Result: `research/results/heldout_v3_result.json`.

**The earlier recall of 0.16 was too high.** That test gave the detector the darklists as labels, and those lists are
also the answer key: 5 of its 8 catches had a listed-address match. In this test neither version sees them.

**What the result says.**
- **It still misses about 7 of 10 darklisted wallets.** 53 of the 200 never sent anything that can be read, so a score
  for outgoing money cannot find them. The other 90 misses did send money.
- **It rests on one new rule.** Collect and sweep fired on 53 of the 57 wallets caught, and on 3 of the 6 false alarms.
- **Labels helped little.** The old code with the new mixer labels reaches a recall of 0.075; the rest of the gain is code.
- **It lost some catches.** 55 wallets are newly caught, and 9 that the previous version caught are now missed.
- **The seven RAILGUN and Privacy Pools labels** caught no darklisted wallet and caused 1 false alarm. These are privacy
  tools with many honest users.
- **Precision would be lower in real use.** Half of this sample was darklisted; among everyday wallets far fewer are.

**What changed and why** (decided on other wallets, log in [`research/TUNING_V3.md`](research/TUNING_V3.md)):

| Change | Why |
|---|---|
| New rule, collect and sweep: ETH from ≥ 3 senders, ≥ 95% of it sent on to one ordinary address | 17 of 50 darklisted tuning wallets did this, against 0 of 45 active and 1 of 100 quiet ordinary wallets |
| Repeated fan-outs, peeling chains and rapid exits count once per rule, except rapid exits within one reported fan-out | a wallet that pays exchange deposit addresses collected many "rapid exits" that added up to a flag; the old rules flagged 7 of 100 quiet wallets |
| Internal transactions are read for the traced wallet | ETH that a contract sends was invisible |
| 38 more mixer and privacy-tool contracts, each with a public source | only four Tornado Cash pools were listed |

A looser version of the new rule (≥ 2 senders, up to 2 recipients) would have caught 23 of the 50 tuning wallets, but it
flagged 10 of 100 quiet ordinary wallets, so it was not used.

![Precision, recall and F1 vs. threshold on the live tune split](paper/figures/fig4_threshold_sweep.png)

The threshold, **40**, was picked on the tune split only (`research/results/live_tune_v3.json`) by a rule fixed in
advance: the highest F1 among thresholds with a false-positive rate ≤ 10%. F1 is the same (0.500) from 25 to 40, and a
tie goes to the higher value.

**Earlier live runs** are kept in `research/results/`: `live_metrics.json` (first 30 + 30 run), and
`live_v1heur_test.json` and `live_metrics_v2.json` (precision 0.800, recall 0.160, F1 0.267 on 50 + 49 addresses). All
three used the darklists as labels, so their recall is not comparable with the table above.

### Synthetic benchmark (assumed behaviour model)

> From `python -m research.benchmark --synthetic`: 60 generated wallets (30 drainer, 30 control) whose behaviour
> follows an **assumed** model, analysed by the unmodified engine at the same 2-hop depth as live traces. They
> characterise the implementation, not real-world detection rates.

| Metric (risk ≥ 40 = detected) | Drainer | Control |
|---|---:|---:|
| Detected | 18 / 30 (60.0%) | 0 / 30 (0.0%) |
| Mean risk score | 33.0 | 5.5 |
| Median time to first mixer / bridge / CEX | 14.1 min | ≈ 19 days |
| Peeling chain · Rapid exit · Collect and sweep fired | 16.7% · 16.7% · 16.7% | 0% · 0% · 0% |
| **Precision / Recall / F1** | **1.000 / 0.600 / 0.750** | |

Recall was 0.433 before the new rule, which fires on 5 of the simulated drainers.

**Why the 12 synthetic drainers were missed** (`misses_by_reason` in `research/results/summary_stats.json`):

| Reason | Misses |
|---|---:|
| Slow drainer (waits days; no heuristic fires) | 5 |
| CEX-only exit (medium weight stays below the threshold) | 4 |
| Exit beyond traced depth (bridge past hop 2) | 2 |
| Mules reach no mixer within traced depth | 1 |

**Risk score.** Each finding contributes `p = weight[severity] × confidence` and
`score = round(100 × (1 − Π(1 − p)))`, so findings add up with diminishing returns and the score stays in 0–100
(two confident mixer hits give 64, not 100). Of several fan-outs, peeling chains or rapid exits, only the strongest of
each rule counts, except rapid exits within one reported fan-out. The weights live in one place, `RISK_WEIGHTS` in
`backend/heuristics.py`:

| Severity | Weight | Why |
|---|---:|---|
| critical (mixer, darklist exit, collect and sweep) | 0.40 | Decisive on its own: one confident hit scores 40, exactly the threshold |
| high (bridge, unusual ≥8-way fan-out, ≥3-step peel) | 0.25 | One hit scores 25: needs one more signal |
| medium (CEX deposit, rapid exit, weaker structure) | 0.12 | A lead that needs corroboration: one hit scores 12 |
| low (peel continuing beyond traced depth, findings about hubs) | 0.05 | A lead for the analyst; never decisive |

**Sensitivity** (`research/results/sensitivity.json`, same findings rescored, synthetic):

| Setting | Precision | Recall | F1 |
|---|---:|---:|---:|
| threshold 25 | 0.900 | 0.600 | 0.720 |
| threshold 40 (default) | 1.000 | 0.600 | 0.750 |
| threshold 55 | 1.000 | 0.200 | 0.333 |
| critical weight ×0.8 (threshold 40) | 1.000 | 0.300 | 0.462 |
| all weights ×0.8 (threshold 40) | 1.000 | 0.267 | 0.421 |
| all weights ×1.2 (threshold 40) | 1.000 | 0.600 | 0.750 |

**The threshold is fragile.** A lone mixer, darklist or collect-and-sweep finding scores 39.6 and rounds to exactly 40,
so lowering the critical weight by 20% drops 9 synthetic drainers below the line (F1 0.750 → 0.462). Changing the high,
medium or low weight alone by ±20% leaves F1 at 0.750. The weights are hand-set, not fitted.

![Heuristic firing rate and detection metrics](paper/figures/fig3_motif_detection.png)

Every finding cites at least one transaction hash.

## Limitations

- **Collecting money can be innocent.** A group gift, a small shop or an exchange deposit address whose exchange was not
  recognised can look like collect and sweep, and that finding alone flags a wallet. A scammer who knows the rule can
  split the money over several addresses.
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
- **The live control set leans toward active wallets.** Controls are first-in-block transaction senders (seeded,
  reproducible), which over-represents bots and heavy users. The false-positive rate for quiet everyday wallets was
  checked only during tuning (1 of 100), not in the held-out test.
- **No Etherscan name tags.** Name tags are not available through the free API, so controls were screened only by the
  darklists and label file, a nonce cap, a code check and a history-size limit. A control could still be a known service.
- **Receive-only addresses.** 53 of the 200 darklisted test addresses never sent anything that can be read. ChainTrace
  scores how funds *left* an address, so these can only be surfaced by the unscored seed profile (SEED_ENTITY_MATCH,
  INBOUND_COLLECTOR), never by the risk score.
- **Internal transactions are read only for the traced wallet**, not for later addresses.
- **Exit weights are hand-set**, CEX deposit attribution needs curated labels, and only Ethereum mainnet is covered.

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


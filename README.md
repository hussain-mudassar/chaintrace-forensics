# ChainTrace

**Deterministic, explainable fund-flow forensics for Ethereum wallet drainers.**

**Project URL:** https://chaintrace-forensics.vercel.app/

Wallet drainers trick users into signing malicious approvals, then move the stolen funds through mule wallets,
peeling chains, mixers, bridges and exchanges within minutes. ChainTrace reconstructs that flow from a single
seed address and explains every flag with evidence an investigator can check on-chain: exact transaction
hashes, timestamps, amounts and hop depth.

📄 **Technical report:** [`paper/ChainTrace_Study.pdf`](paper/ChainTrace_Study.pdf) (IEEE two-column, 5 pages) · [LaTeX source](paper/ChainTrace_Study.tex)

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
- **Four formally specified heuristics:** rapid fan-out, peeling chain, rapid exit, and known-entity match, combined into a bounded 0–100 risk score and a chronological timeline.
- **Attribution:** loads public darklists (MyEtherWallet, Forta; 6,500+ addresses) plus mixer and bridge contracts verified against each project's own published sources.
- **Interfaces:** CLI with JSON case export, a FastAPI service, and a React + Cytoscape.js command-center dashboard (Overview, Workspace and Methodology views).
- **Reproducible research:** benchmark runner, 300-DPI figures and the paper, all regenerable from one seed; 132 tests, no API key needed.

## Architecture

```mermaid
flowchart LR
    subgraph Ingestion
        ES[(Etherscan API V2<br/>txlist · tokentx)] -->|4 req/s + back-off| F[fetcher.py<br/>async BFS trace, 1–2 hops]
        F <--> C[(cache.py<br/>SQLite response cache)]
    end
    F --> G[NetworkX<br/>directed multigraph]
    E[(entities.py<br/>darklists · mixers · bridges)] --> H
    G --> H[heuristics.py<br/>fan-out · peeling chain<br/>rapid exit · entity match]
    H --> R[report.py<br/>risk score · timeline · evidence]
    R --> CLI[cli.py<br/>terminal + JSON report]
    R --> API[api.py<br/>FastAPI /api/trace /api/samples]
    API --> UI[React + Cytoscape.js<br/>dashboard]
    R --> B[research/benchmark.py] --> FIG[generate_figures.py<br/>paper/figures]
```

## Key findings

### Synthetic benchmark (assumed behaviour model)

> From `python -m research.benchmark --synthetic`: 60 generated wallets (30 drainer, 30 control) whose behaviour
> follows an **assumed** model, analysed by the unmodified engine at the same 2-hop depth as live traces. They
> characterise the implementation, not real-world detection rates.

| Metric (risk ≥ 25 = detected) | Drainer | Control |
|---|---:|---:|
| Detected | 13 / 30 (43.3%) | 2 / 30 (6.7%) |
| Mean risk score | 27.1 | 5.5 |
| Median time to first mixer / bridge / CEX | 14.1 min | ≈ 19 days |
| Peeling chain · Rapid exit fired | 16.7% · 20.0% | 0% · 0% |
| **Precision / Recall / F1** | **0.867 / 0.433 / 0.578** | |

**Why the 17 synthetic drainers were missed** (`misses_by_reason` in `research/results/summary_stats.json`):

| Reason | Misses |
|---|---:|
| CEX-only exit (medium weight stays below the threshold) | 6 |
| Slow drainer (waits days; no heuristic fires) | 5 |
| Exit beyond traced depth (bridge past hop 2) | 5 |
| Mules reach no mixer within traced depth | 1 |

Both false positives are controls that used a bridge (`defi_bridge`), which alone lands exactly on the threshold.

**Risk score.** Each finding contributes `p = weight[severity] × confidence` and
`score = round(100 × (1 − Π(1 − p)))`, so findings add up with diminishing returns and the score stays in 0–100
(two confident mixer hits give 64, not 100). The weights live in one place, `RISK_WEIGHTS` in `backend/heuristics.py`:

| Severity | Weight | Why |
|---|---:|---|
| critical (mixer, darklist exit) | 0.40 | Decisive on its own: one confident hit scores 40, well past the threshold of 25 |
| high (bridge, ≥8-way fan-out, ≥3-step peel, exit ≤ 2 min) | 0.25 | One confident hit reaches the threshold by itself |
| medium (CEX deposit, weaker structure) | 0.12 | Needs corroboration: one hit scores 12 |
| low (peel continuing beyond traced depth) | 0.05 | A lead for the analyst; never decisive |

**Sensitivity** (`research/results/sensitivity.json`, same findings rescored, synthetic):

| Setting | Precision | Recall | F1 |
|---|---:|---:|---:|
| threshold 15 | 0.842 | 0.533 | 0.653 |
| threshold 25 (default) | 0.867 | 0.433 | 0.578 |
| threshold 35 | 1.000 | 0.433 | 0.605 |
| all weights ×0.8 (threshold 25) | 1.000 | 0.433 | 0.605 |
| all weights ×1.2 (threshold 25) | 0.813 | 0.433 | 0.565 |

Changing the critical, medium or low weight alone by ±20% leaves F1 at 0.578; the swings come from the two bridge-only
controls sitting exactly on 25. The weights are hand-set, not fitted.

![Heuristic firing rate and detection metrics](paper/figures/fig3_motif_detection.png)

### Live benchmark (real addresses)

**Live run (real addresses, Etherscan V2, 2 hops, 35 s / 150-node budget).** `python -m research.benchmark --live`
traced 30 darklisted addresses (seeded sample of the MEW + forta lists) and 30 sampled controls
([`research/CONTROLS.md`](research/CONTROLS.md); 1 more control was excluded as a hub). Output:
`research/results/live_metrics.json`. **The live result is weak**, and much worse than the synthetic one:

| At risk ≥ 25 | Precision | Recall | F1 | Accuracy |
|---|---|---|---|---|
| Synthetic (assumed model, 60 wallets) | 0.867 | 0.433 | 0.578 | 0.683 |
| **Live** (30 darklisted + 30 controls) | **0.235** | **0.267** | **0.250** | **0.200** |

- **Controls are flagged far too often** (26 of 30 at ≥ 25, median risk 99). The controls are senders of the first
  transaction in randomly chosen blocks, which leans toward very active wallets. Their 2-hop neighbourhood is full of
  busy contracts and bots, so FANOUT fires on 90% and RAPID_EXIT on 87% of controls (27% and 33% for darklisted
  addresses). Fan-out and rapid exit alone do not separate laundering from ordinary high activity.
- **Most darklisted addresses have no outgoing path to score**: 16 of 30 score 0 (collector/sink addresses or stale
  labels), so recall is low; the seed profile flags these as INBOUND_COLLECTOR but that indicator is unscored.
- **Partial traces:** 17% of darklisted traces and 87% of control traces hit the page budget (none hit the time budget).
- **Time per trace:** controls, fetched live, took median 23.3 s (mean 19.1 s, max 31.6 s), inside the 35 s budget.
  Darklisted traces were mostly served from the local cache of an earlier interrupted run (28 of 30 made no API
  calls), so their timings (median 0.0 s) are **not** a network measurement.

## Limitations

- **The synthetic generator shares assumptions with the heuristics.** The behaviour model was written by the same
  author as the detectors (fan-out windows, peel ratios, exit timing), so synthetic scores partly measure agreement
  with those assumptions and overstate real-world performance.
- **Darklist labels are noisy.** MEW and forta entries are community- and Etherscan-sourced phishing/scam tags, not
  verified drainer attributions; some are stale, mislabelled or collector addresses with no outflow. A live run inherits
  that noise in its positives.
- **Only 2 hops are traced on the hosted app.** 2 hops fits the serverless time limit; the CLI and a local API go up to
  4 hops under the same time and node budgets. Exits deeper than the traced depth (long peel chains, mules that move
  later) are not attributed; 5 of the 17 synthetic misses are exactly this, and peeling chains still peeling at the last
  hop are flagged "continues beyond traced depth" (low severity) rather than silently dropped.
- **The live control set leans toward active wallets.** Controls are first-in-block transaction senders (seeded,
  reproducible, see `research/CONTROLS.md`), which over-represents bots and heavy users relative to typical wallets;
  the live false-positive rate is likely worse than for a random wallet. Etherscan name tags were not checked (no free API).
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


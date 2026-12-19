# ChainTrace

**Deterministic, explainable fund-flow forensics for Ethereum wallet drainers.**

**Project URL:** https://chaintrace-forensics.vercel.app/

Wallet drainers trick users into signing malicious approvals, then move the stolen funds through mule wallets,
peeling chains, mixers, bridges and exchanges within minutes. ChainTrace reconstructs that flow from a single
seed address and explains every flag with evidence an investigator can check on-chain: exact transaction
hashes, timestamps, amounts and hop depth.

📄 **Technical report:** [`paper/ChainTrace_Study.pdf`](paper/ChainTrace_Study.pdf) (IEEE two-column, 4 pages) · [LaTeX source](paper/ChainTrace_Study.tex)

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
- **Reproducible research:** benchmark runner, 300-DPI figures and the paper, all regenerable from one seed; 96 tests (including 57 security regression tests), no API key needed.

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
| Mean risk score | 31.3 | 5.5 |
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

![Heuristic firing rate and detection metrics](paper/figures/fig3_motif_detection.png)

### Live benchmark (real addresses)

**Live validation pending.** `python -m research.benchmark --live` traces a seeded sample of MEW/forta darklisted
addresses against a documented control list ([`research/CONTROLS.md`](research/CONTROLS.md)), with the API's time and
node budgets, and writes `research/results/live_metrics.json`: precision/recall/F1, time per trace, partial-trace rate and
per-heuristic firing rates. It needs an Etherscan API key and has not been run for this release, so there are no
live numbers yet.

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
- **Exit weights are hand-set**, CEX deposit attribution needs curated labels, and only Ethereum mainnet is covered.

## Quickstart

```bash
pip install -r requirements-dev.txt
cp .env.example .env               # add ETHERSCAN_API_KEY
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

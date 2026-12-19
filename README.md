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
- **Four formally specified heuristics:** rapid fan-out, peeling chain, rapid exit, and known-entity match, combined into a bounded 0–100 risk score and a chronological timeline.
- **Attribution:** loads public darklists (MyEtherWallet, Forta; 6,500+ addresses) plus mixer and bridge contracts verified against each project's own published sources.
- **Interfaces:** CLI with JSON case export, a FastAPI service, and a React + Cytoscape.js command-center dashboard (Overview, Workspace and Methodology views).
- **Reproducible research:** benchmark runner, 300-DPI figures and the paper, all regenerable from one seed; 151 tests, no API key needed.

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

| Metric (risk ≥ 40 = detected) | Drainer | Control |
|---|---:|---:|
| Detected | 13 / 30 (43.3%) | 0 / 30 (0.0%) |
| Mean risk score | 27.0 | 5.5 |
| Median time to first mixer / bridge / CEX | 14.1 min | ≈ 19 days |
| Peeling chain · Rapid exit fired | 16.7% · 16.7% | 0% · 0% |
| **Precision / Recall / F1** | **1.000 / 0.433 / 0.605** | |

Synthetic changes from the previous version (threshold 25, old FANOUT/RAPID_EXIT rules): precision 0.867 → 1.000 and
F1 0.578 → 0.605, because the two bridge-only controls (score 25) are now below the threshold; recall is unchanged.
The rapid-exit rate fell from 20.0% to 16.7% because one split-to-mixer mule forwards only 26% of its inflow within
10 minutes and no longer counts as a pass-through.

**Why the 17 synthetic drainers were missed** (`misses_by_reason` in `research/results/summary_stats.json`):

| Reason | Misses |
|---|---:|
| CEX-only exit (medium weight stays below the threshold) | 6 |
| Slow drainer (waits days; no heuristic fires) | 5 |
| Exit beyond traced depth (bridge past hop 2) | 5 |
| Mules reach no mixer within traced depth | 1 |

There are no synthetic false positives at 40. The 4 darklist hand-offs score exactly 40 (0.40 × 0.99 = 39.6, rounded
up), so they are detected by rounding: see the sensitivity table.

**Risk score.** Each finding contributes `p = weight[severity] × confidence` and
`score = round(100 × (1 − Π(1 − p)))`, so findings add up with diminishing returns and the score stays in 0–100
(two confident mixer hits give 64, not 100). The weights live in one place, `RISK_WEIGHTS` in `backend/heuristics.py`:

| Severity | Weight | Why |
|---|---:|---|
| critical (mixer, darklist exit) | 0.40 | Decisive on its own: one confident hit scores 40, exactly the threshold |
| high (bridge, unusual ≥8-way fan-out, ≥3-step peel) | 0.25 | One hit scores 25: needs one more signal |
| medium (CEX deposit, rapid exit, weaker structure) | 0.12 | A lead that needs corroboration: one hit scores 12 |
| low (peel continuing beyond traced depth, findings about hubs) | 0.05 | A lead for the analyst; never decisive |

The threshold, **40**, was picked on the live **tune** split only (`research/splits.json`), before the test split was
run, by a rule fixed in advance: the highest tune F1 among thresholds with a tune false-positive rate ≤ 10%
(`research/results/live_tune_v2.json`; F1 peaks at threshold 5 but with FPR 0.56).

![Precision, recall and F1 vs. threshold on the live tune split](paper/figures/fig4_threshold_sweep.png)

**Sensitivity** (`research/results/sensitivity.json`, same findings rescored, synthetic):

| Setting | Precision | Recall | F1 |
|---|---:|---:|---:|
| threshold 25 | 0.867 | 0.433 | 0.578 |
| threshold 40 (default) | 1.000 | 0.433 | 0.605 |
| threshold 55 | 1.000 | 0.200 | 0.333 |
| critical weight ×0.8 (threshold 40) | 1.000 | 0.233 | 0.378 |
| all weights ×0.8 (threshold 40) | 1.000 | 0.233 | 0.378 |
| all weights ×1.2 (threshold 40) | 1.000 | 0.433 | 0.605 |

**The threshold is fragile.** A lone mixer or darklist hit scores 39.6 and rounds to exactly 40, so lowering the
critical weight by 20% drops 6 synthetic drainers below the line (F1 0.605 → 0.378). Changing the high, medium or low
weight alone by ±20% leaves F1 at 0.605. The weights are hand-set, not fitted.

![Heuristic firing rate and detection metrics](paper/figures/fig3_motif_detection.png)

### Live benchmark (real addresses)

`python -m research.benchmark --live` traces real addresses through Etherscan V2 at 2 hops with the hosted budgets
(35 s, 150 nodes). Evaluation set (`research/splits.json`, [`research/CONTROLS.md`](research/CONTROLS.md)): 100
darklisted addresses (seeded sample of the MEW + forta lists) and 97 sampled controls, split 50/50 into **tune** and
**test** with a fixed seed. Every change below, and the threshold, was decided on the tune split only; the test split
was run once at the end, with an empty, separate cache, so its timings are real network measurements.

| Metric | Synthetic (60 simulated) | Live v1 (old heuristics, test split, threshold 25) | **Live v2 (new heuristics, test split, threshold 40)** |
|---|---:|---:|---:|
| Precision | 1.000 | 0.246 | **0.800** |
| Recall | 0.433 | 0.280 | **0.160** |
| F1 | 0.605 | 0.262 | **0.267** |
| False-positive rate | 0.000 | 0.878 | **0.041** |
| Recall, darklisted with outflows (37) | — | 0.378 | **0.216** |
| Partial traces (controls / darklisted) | n/a | 90% / 18% | **8% / 6%** |
| Median time per trace | n/a | not measured (cache hits) | **6.4 s** (max 32.4 s) |

Synthetic = 60 simulated wallets (assumed model). Live v1 = the old heuristics re-run on the same test split
(`research/results/live_v1heur_test.json`); its timings came partly from a warm cache. Live v2 =
`research/results/live_metrics_v2.json`. Per group in v2: controls median 10.8 s (max 32.4 s), darklisted median
2.0 s (max 29.3 s); no trace hit the time budget. The first live run (30 + 30 addresses, old heuristics, threshold 25:
precision 0.235, recall 0.267, F1 0.250) is kept in `research/results/live_metrics.json`.

**What the live result says.** The false-positive rate fell from 88% to 4% and precision rose from 0.25 to 0.80, but
recall also fell (0.28 → 0.16), so F1 is about the same (0.262 → 0.267). The engine is now conservative: when it
flags an address it is usually right, but it finds only about one darklisted address in six.
- **13 of 50 darklisted test addresses never sent anything out** (receive-only). An outgoing-risk score cannot find
  them; none scores ≥ 40. Recall among the 37 with outflows is 0.216.
- **Both false positives** (risk 57 and 67) come only from several medium RAPID_EXIT findings adding up: their
  recipients forwarded the funds within minutes, as exchange deposit addresses do. This was not tuned away on the
  test split.
- **Lost true positives**: of the 14 darklisted addresses v1 flagged, 8 are still flagged and v2 adds none. The 6 lost
  ones now score 3–33: 5 rest mainly on RAPID_EXIT, which is now a medium lead, and 1 on a peeling chain that no longer
  qualifies.
- The test-split sweep (in the JSON, for reporting only) also peaks at a low threshold (F1 0.37 at 5, FPR 0.51), as the
  tune sweep did; the threshold was not moved.

**What changed and why** (all decided on the tune split):

| Change | Why (tune-split evidence) |
|---|---|
| FANOUT compares a burst with the sender's own habit (≥ 3× its median recipients per 15 min), ignores contracts, hubs, DEX routers and exchanges, and treats > 2 bursts as a habit | FANOUT fired on 60% of controls vs 12% of darklisted addresses: token distributions and payouts, not splits |
| RAPID_EXIT counts only the seed's money: ≥ 50% of the recipient's inflow is from the seed or a darklist, it forwards ≥ 50% of the seed inflow and ≤ 1.5× what came in; severity capped at medium; self-transfers skipped | it fired on 29% of controls vs 34% of darklisted addresses, i.e. it did not discriminate |
| Hubs (≥ 300 outgoing transfers or page-capped) are not expanded and only produce low-weight leads | busy infrastructure dominated control traces |
| 13 DEX routers added as attribution only (verified contract names via `scripts/check_entity_contracts.py`) | swaps through routers looked like fan-outs and exits |
| Hop ≥ 1 contracts and burn addresses are not expanded; the seed is read newest-first; hop ≥ 1 reads a 7-day window from the entry block | 80% of v1 control traces were partial: token contracts, pools and 0x…dead filled the page caps. Tune partial rate fell to 7% / 0% |
| Threshold 25 → 40, picked by a rule fixed in advance (best tune F1 with tune FPR ≤ 10%) | one confident darklist/mixer exit still detects on its own; a bridge or a lead needs corroboration |

Every finding still cites at least one transaction hash, and findings are still grouped per sender / per address.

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
  the live false-positive rate is likely worse than for a random wallet.
- **No Etherscan name tags.** Name tags are not available through the free API, so controls were screened only by the
  local registry, a nonce cap and a code check. A control could still be an exchange or a known service, and an
  exchange deposit address is exactly what RAPID_EXIT confuses with a mule.
- **Receive-only addresses.** 13 of the 50 darklisted test addresses (and 15 of 50 on tune) never sent anything out.
  ChainTrace scores how funds *left* an address, so these can only be surfaced by the unscored seed profile
  (SEED_ENTITY_MATCH, INBOUND_COLLECTOR), never by the risk score.
- **Small live sample and a fragile threshold.** 50 + 49 test addresses give wide uncertainty (one wallet moves
  recall by 0.02). A lone darklist or mixer hit scores 39.6 and rounds to exactly the threshold of 40.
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


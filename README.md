# ChainTrace

**Deterministic, explainable fund-flow forensics for Ethereum wallet drainers.**

Wallet drainers trick users into signing malicious approvals, then move the stolen funds through mule wallets,
peeling chains, mixers, bridges and exchanges within minutes. ChainTrace reconstructs that flow from a single
seed address and explains every flag with evidence an investigator can check on-chain: exact transaction
hashes, timestamps, amounts and hop depth.

📄 **Technical report:** [`paper/ChainTrace_Study.pdf`](paper/ChainTrace_Study.pdf) (IEEE two-column, 4 pages) · [LaTeX source](paper/ChainTrace_Study.tex)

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

## Key findings (synthetic benchmark)

> These numbers come from `python -m research.benchmark --synthetic`: 60 generated wallets (30 drainer, 30 control) whose
> behaviour follows an **assumed** model, analysed by the unmodified engine. They characterise the implementation,
> not real-world detection rates. A `--live` mode runs the same pipeline on real darklisted addresses.

| Metric (risk ≥ 25 = detected) | Drainer | Control |
|---|---:|---:|
| Detected | 17 / 30 (56.7%) | 2 / 30 (6.7%) |
| Mean risk score | 37.4 | 5.5 |
| Median time to first mixer / bridge / CEX | 15.8 min | ≈ 19 days |
| Peeling chain · Rapid exit fired | 16.7% · 20.0% | 0% · 0% |
| **Precision / Recall / F1** | **0.895 / 0.567 / 0.694** | |

The misses are informative: CEX-only exits score below the threshold (medium weight), and slow drainers that wait days trigger
no heuristic. Both are discussed as future work in the report.

![Heuristic firing rate and detection metrics](paper/figures/fig3_motif_detection.png)

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env               # add ETHERSCAN_API_KEY
python scripts/fetch_datasets.py   # optional: public darklists into data/entities/
```

```bash
python -m backend.cli trace 0xYourSeedAddress --hops 2 --out report.json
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

## Deploy

| Service | Platform | Config |
|---|---|---|
| API | Render (free web service, Docker) | [`render.yaml`](render.yaml), [`Dockerfile`](Dockerfile). Set `ETHERSCAN_API_KEY` and `CHAINTRACE_CORS_ORIGINS` (your Vercel URL) in the dashboard. |
| Dashboard | Vercel | [`frontend/vercel.json`](frontend/vercel.json). Set the project root to `frontend/` and `VITE_API_BASE` to the Render URL. |

The free Render tier sleeps when idle, and its disk is ephemeral, so the SQLite cache resets on each deploy.

## Repository layout

```
backend/    cache, fetcher, entities, heuristics, report, api, cli
frontend/   React + Vite + Cytoscape.js dashboard
data/       entity seed list, synthetic sample cases
research/   benchmark runner, metrics, figure generation, results
paper/      IEEE report (LaTeX + PDF) and figures
scripts/    dataset download, sample generation
tests/      pytest suite (mocked Etherscan, no API key needed)
```

## Security

See [`SECURITY_AUDIT.md`](SECURITY_AUDIT.md) for the Phase 6 audit: checks performed, fixed findings, OWASP mapping and remaining limitations.

## Data and ethics

The sample cases and benchmark wallets are synthetic: their addresses and transaction hashes are derived from hashes of
names and belong to no one. Entity labels cite their sources. The tool reads public blockchain data only.

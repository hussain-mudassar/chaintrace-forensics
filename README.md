# chaintrace-forensics
On-chain wallet drainer & fund-flow forensic analyzer.

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env            # add your Etherscan API V2 key
python scripts/fetch_datasets.py  # optional: MEW + forta darklists into data/entities/
```

CLI: `python -m backend.cli trace <address> --hops 2 --out report.json`

API: `uvicorn backend.api:app --port 8000` (`POST /api/trace`, `GET /api/samples`, `GET /api/samples/{id}`).
Extra CORS origins: `CHAINTRACE_CORS_ORIGINS=https://your.site`.

Dashboard: `cd frontend && npm install && npm run dev` → http://localhost:5173 (proxies `/api` to port 8000).
For a deployed build set `VITE_API_BASE`. The three sample cases are bundled, so they load without a backend.

Sample cases (`data/samples/`) are synthetic and regenerated with `python scripts/generate_samples.py`.

Tests: `pytest`

## Research benchmark

```bash
python -m research.benchmark --synthetic     # offline, deterministic 60-wallet dataset
python -m research.generate_figures          # paper/figures/fig1..fig3 (300 DPI)
```

`--live --controls FILE` traces real darklisted addresses from `data/entities/` (run
`scripts/fetch_datasets.py` first) against control addresses you supply, one per line.

The committed results in `research/results/` and `paper/figures/` come from the **synthetic** mode:
wallet behaviour is drawn from an assumed model (see `research/benchmark.py`), not measured on-chain data,
and every figure is marked "Synthetic data". Report them as a pipeline demonstration, not as empirical findings.

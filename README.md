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

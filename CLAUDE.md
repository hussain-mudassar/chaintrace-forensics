# ChainTrace — Project Memory

On-chain wallet-drainer and fund-flow forensic analyzer for Ethereum mainnet, plus a research
benchmark and IEEE-style paper. Given one seed address, it traces ETH and ERC-20 outflows up to
2 hops, runs 8 explainable rules, attributes known entities, and produces a risk
score, timeline and case report that cite exact transactions. Phases 1–6 are merged on `main`.

**Two kinds of research results; never mix them up.** `summary_stats.json`, `benchmark_metrics.csv`,
`sensitivity.json` and `paper/figures/fig1-3` are SYNTHETIC (`benchmark --synthetic`, assumed behaviour model,
seed 20261210), not measured data. **Current live result: `final_v4_result.json`** (400 MEW/Forta + 400 ScamSniffer +
940 fair controls, no scam list as labels, scored ONCE; old → new recall 0.293 → 0.458 and 0.050 → 0.140, FPR 0.032 → 0.026; the 0.50 goal was
missed). Tables: `research/FINAL_RESULT_V4.md`; log, decisions and dropped ideas: `research/PROGRESS.md`. All scored wallets are used up: never call
them unseen or run the test again. Superseded: `heldout_v3_result.json` (200 + 200; recall 0.285, precision 0.905, FPR 0.030 for the old version, `research/HELDOUT.md`). `live_tune_v3.json` = tune split with clean labels (fig4, `research/TUNING_V3.md`).
Older live runs all used the darklists as labels, so their recall is inflated: `live_metrics.{json,csv}` = first 30/30 run, old
heuristics, threshold 25 (P 0.235 / R 0.267 / F1 0.250); `research/splits.json` = 50/50 tune/test split of 100
darklisted + 97 controls; `live_tune_v2.*` = tune split (older threshold choice); `live_v1heur_test.*` =
old heuristics on the test split; `live_metrics_v2.*` = new heuristics on the test split, empty cache. A live
run never overwrites the synthetic files. Never tune anything on the test split.

## Directory map
```
backend/    cache.py      SQLite response cache, key (endpoint, address, page), optional TTL
            fetcher.py    async Etherscan V2 client, BFS trace, validation, redact(), is_address()
            entities.py   EntityRegistry: native JSON, MEW darklist JSON, forta CSV loaders
            heuristics.py fan-out, peeling, rapid exit, entity match + hub downgrade, risk score (RISK_THRESHOLD), timeline (analyze())
            transfers.py  Edge, Finding, edges_of, clean_edges; rule_split_sweep.py (COLLECT_SWEEP, SPLIT_SWEEP), rule_receive_only.py
                          (CROWD_COLLECTOR), rule_service_destination.py (busy-service downgrade), wallet_profile.py (WALLET_PROFILE)
            report.py     build_case(): the shared case-report JSON (CLI, API, samples, benchmark)
            api.py        FastAPI app (create_app factory + module-level `app`)
            cli.py        `python -m backend.cli trace <addr> --hops N --out report.json`
            synthetic.py  deterministic trace-shaped graphs (sha256-derived addresses)
frontend/   React 18 + Vite 7 + Cytoscape.js + three dashboard; src/{App,Landing,Hero,Eclipse,EvidencePath,Methodology,Footer,BrandBar,Logo,Graph,Panel,ResultsTable,motion}.jsx,
            heroScene.js, eclipse.js, stats.js (numbers imported from research/results), api.js (API + bundled-sample fallback), exportReport.js, sanitize.js, format.js
research/   benchmark.py (--synthetic | --live), metrics.py, generate_figures.py,
            sample_controls.py (seeded first-in-block senders, --append), make_splits.py, splits.json, CONTROLS.md,
            control_addresses.txt, results/{benchmark_metrics.csv, summary_stats.json, sensitivity.json,
            live_metrics, live_tune_v2, live_v1heur_test, live_metrics_v2 (.json/.csv), live_tune_v3.json, heldout_v3_result.json, final_v4_result.json, profile_v4.json}
            final_run.py, final_worker.py, evasion.py, locked/ (final test, done), dev_eval.py, dev_cv.py, profile_lab.py (development),
            heldout_*.py, make_heldout.py (earlier held-out test), quiet_controls_tune.json (tuning only)
paper/      ChainTrace_Study.tex (+ compiled .pdf, IEEEtran), figures/fig1-3.png (synthetic), fig4 (live tune sweep), README.md
data/       entities/known_entities.json (42 mixer/privacy, 3 bridge, 13 DEX routers; the DEX ones are attribution only), samples/case{1,2,3}_*.json
            (synthetic) + real_{1,2,3}_*.json (darklisted, compact_case output); cache.db and downloaded darklists are git-ignored
scripts/    fetch_datasets.py (MEW + forta darklists), generate_samples.py, build_real_cases.py, check_entity_contracts.py
tests/      test_fetcher, test_heuristics, test_api, test_benchmark, test_security, test_deploy,
            test_partial, test_samples, test_real_cases, test_compact, test_collect_sweep, test_heldout, test_internal,
            test_performance, test_entities_sources, test_rule_*, test_wallet_profile, test_collection_rules, test_poisoning, test_final_run,
            test_dev_*, test_fair_controls, test_rate_budget (425 tests)
vercel.json + api/index.py (frontend + API on one Vercel project), .python-version, .vercelignore;
requirements.txt = runtime deps, requirements-dev.txt = + pytest/matplotlib; Dockerfile, render.yaml (API-only alt)
SECURITY_AUDIT.md (Phase 6 findings F-01..F-13), README.md (incl. AI-assistance note)
```

## Ingestion (backend/fetcher.py, cache.py)
- Etherscan API V2 `https://api.etherscan.io/v2/api?chainid=1`, actions `txlist` + `tokentx`, and `txlistinternal` for the seed only.
  The key comes from `ETHERSCAN_API_KEY` in `.env`; never commit `.env` or hardcode keys.
- Every response goes through the SQLite cache (`data/cache.db`); error responses are never cached.
- At most 2.8 req/s (RateLimiter; free tier: 3/s and 100,000/day), with exponential back-off on 429/5xx/"rate limit" replies.
- Trace: hops 1..4 (`MAX_HOPS`=4 for CLI/local API; `HOSTED_MAX_HOPS`=2 when `VERCEL` is set; default 2).
  Total time budget `CHAINTRACE_TIME_BUDGET_S` (35 s): on expiry the trace returns partial results with
  `partial`, `stop_reason` (time_budget|node_budget|page_budget) and expanded/not-expanded counts + `root_saturated` (`TraceResult.meta()`). Live budget: pages per endpoint by hop `PAGES_BY_HOP`
  (5/2/1), fan-out by hop `FANOUT_BY_HOP` (25/10) ranked by share of outflow then count; the root is read
  newest-first (sort=desc); hop≥1 is read from its entry block to +`HOP_WINDOW_BLOCKS` (50,400 ≈ 7 days; cache key
  `chain:action@start-end:desc`); hop≥1 contracts (`is_contract`, eth_getCode, cached) and burn addresses go to
  `contracts` and are not fetched; page-cap-filling and ≥300-outflow hubs (`busy`) are not expanded; API passes `is_terminal` (registry entities are never fetched). Addresses at
  `max_hops` are leaves (never fetched), so no node is more than `max_hops` from the seed. The
  synthetic benchmark uses the same 2 hops (`TRACE_HOPS`). Samples must stay at hop ≤ 2 (tests/test_samples.py).
  `max_nodes` budget (default 200; API 150) → `TraceResult.truncated`. Pages: 1000 rows, ≤10.
- Graph: `networkx.MultiDiGraph`; edge attrs `tx_hash, timestamp, value (str, human units),
  asset, hop, is_error`. Reverted txs stay in the graph but heuristics ignore them.
- Rows are validated (uint ≤78 digits, address regex, hash, tokenDecimal ≤255); bad rows are
  skipped and counted in `rows_rejected`. Responses are capped at 20 MB; redirects are off.

## Heuristics & scoring (backend/heuristics.py)
Every finding has `heuristic_id, severity, confidence, description, hop_depth, evidence[]`
(tx_hash, timestamp, from, to, value, asset, hop, role) and `subject`.
- FANOUT: ≥4 distinct recipients from one sender within 900 s, ≥3× the sender's own median per 15-min bucket;
  contract/hub/DEX/CEX recipients ignored; >2 unusual bursts = habit (no finding); one finding per sender; high if ≥8.
- PEELING_CHAIN: ≥2 consecutive steps that each forward 80–98% of inflow to a *fresh* address,
  with a peel to someone else; high if ≥3 steps. If the last forward lands on an unexpanded boundary
  leaf, `continues_beyond_depth` is set; a single such step is reported at low severity.
- RAPID_EXIT: a recipient of seed funds forwards ≥50% of the inflow within 600 s, ≥50% of its same-asset inflow is
  from the seed/darklist, out ≤1.5× inflow; one finding per (address, hop); swaps back and self-transfers don't count;
  severity medium (conf 0.9 if ≤120 s, else 0.75).
- Hubs (≥300 outgoing transfers or page-capped, non-seed): not expanded, findings about them low / conf ≤0.3.
  Hop≥1 contracts (eth_getCode) and burn addresses are not expanded. DEX routers (13, verified names,
  `scripts/check_entity_contracts.py`) are attribution only, never scored.
- Four collecting rules (`COLLECTION_RULES`), seed only, ETH only, dust < 0.001 ignored, silent if the seed's history is incomplete
  (`root_incomplete`); critical, conf 0.99 → each flags alone, but together they count once:
  - COLLECT_SWEEP: ≥3 senders, 75% of the ETH within 30 days, ≥95% sent to one address that was read (`checked`) and is no contract, hub or known
    entity. If ≥50 addresses paid it within 8 days it looks like a service: lowered to low, conf ≤0.3.
  - SPLIT_SWEEP: ≥5 senders, 75% within 30 days, half from first payments, ≥90% to 2+ ordinary non-service addresses, ≤50% refunded.
  - CROWD_COLLECTOR: ≥20 senders, 70% pay once, 25% within 7 days, ≥1 ETH, payments out ≤20% of payments in.
  - WALLET_PROFILE: six facts × fixed points (`POINTS`, equal to `profile_v4.json`), reported from 1 point. Refit only with `research/profile_lab.py` on development wallets.
- ENTITY_MATCH: traced address in the registry; severity darklist/mixer=critical, bridge=high,
  cex=medium (dex unscored); reports first exit tx and `time_from_seed_s`.
- Risk = round(100·(1 − Π(1 − w·conf))) (diminishing returns, 0..100); of FANOUT, PEELING_CHAIN and RAPID_EXIT only the strongest finding per rule counts
  (`LEAD_RULES`), except rapid exits whose payment is in a reported fan-out. The UI copy is `countedFindings` in `rules.js`. `RISK_WEIGHTS` critical 0.40 /
  high 0.25 / medium 0.12 / low 0.05 (one config, documented in README + Methodology). Threshold `RISK_THRESHOLD`=40,
  picked on the tune split (best tune F1 with tune FPR ≤10%). One critical hit = 39.6 → 40: fragile, disclosed.
  The synthetic benchmark also writes `research/results/sensitivity.json` (F1 at 25/40/55, weights ±20%).
  The timeline is the de-duplicated evidence sorted by (timestamp, hash).
- Known gaps (in the paper): CEX-only exits score 12 (20 with a rapid exit), below 40; a slow drainer with a single payer scores 0; receive-only wallets are caught only by CROWD_COLLECTOR (0 of 37 in the final test).
- `seed_profile` (profile_seed, unscored): seed entity attribution, unique senders/recipients,
  `indicators` SEED_ENTITY_MATCH and INBOUND_COLLECTOR (≥10 senders, out/in transfers ≤5%).
  `risk_scope` states the score is outgoing laundering & exit risk, not general reputation.

## API (backend/api.py) — `uvicorn backend.api:app --port 8000`
- `POST /api/trace` `{"address","hops"}` → case report; `GET /api/samples`, `GET /api/samples/{id}`,
  `GET /api/health` (incl. `max_hops`). 503 without a key, 502 generic upstream error, 429 limits; a slow trace
  returns 200 with `partial: true` (504 only as a backstop at the hard timeout).
- Samples are served by an allowlist lookup (`^[a-z0-9_]{1,64}$`, glob stems, no symlinks).
- Case meta includes `truncated` and `rows_rejected`. `/api/trace` returns `compact_case()` output:
  ≤80 nodes, ≤160 edges, ≤50 findings, ≤100 timeline events, dust assets hidden from the summary;
  totals in `total_nodes_traced`, `total_edges_traced`, `total_findings`, `total_timeline_events`,
  `display_truncated`. The risk score is computed on all findings. CLI/samples stay uncapped.
- Env vars: `ETHERSCAN_API_KEY`, `CHAINTRACE_CORS_ORIGINS` (comma-separated explicit http(s)
  origins; `*` is ignored), `CHAINTRACE_ENABLE_DOCS=1` (otherwise `/docs` and `/openapi.json` are off).

## Frontend (frontend/)
- Specified in `frontend/DESIGN.md`. Light by default (page `#F7F8F4`, panel `#FFFFFF`, ink `#183540`, slate `#4F646B`, accent `#08758A`); class `dark` redefines the
  same tokens (page `#071D29`, ice accent `#8BE9F4`). Amber `#FFB763` only for the main button and small accents. The band `--marker` is only for transactions cited
  by the selected finding and their hashes. Severity is always a word, never colour alone. Manrope (class `display`, h1–h3) for headings and large numbers, DM Sans for
  text, Atkinson Hyperlegible Mono for addresses, hashes and amounts. All self-hosted in `public/fonts/`. 22px radius, pill buttons, nothing below 13px. No inline styles in components.
- Workspace bar: address, hops 1..max_hops from `/api/health`, Trace wallet, saved-case list with an Open button (no export
  buttons in the UI; `exportReport.js` stays for the sanitization tests). `EvidencePath.jsx` on the left opens on the cited path;
  "Show all addresses" opens the full Cytoscape graph. Right: verdict, score with its threshold, findings, timeline, wallet
  details, tokens. In one column (below 1040px) verdict and findings come before the path.
- Dev server proxies `/api` to :8000; on Vercel the API is same-origin (`VITE_API_BASE` unset). Samples are bundled from
  `../data/samples`, so they work offline.
- Token assets display via `assetLabel()` (`USDT·0xdac1…1ec7`).
- Opens on `Landing.jsx`: hero; trace form and saved cases; what it does; the eight rules; a real case (the labelled `Eclipse` of `real_2_008f3db1`, one ray per real payment,
  angle = time, length = amount); why you can trust it; results (live only, always with their test size); three real cases; how it was built; closing call to action.
  The full results table, the synthetic run and the limits are in Methodology, "Full results and scope" (`#full-results`). A trace or sample switches to the workspace.
- Hero (`Hero.jsx`): the photo `public/hero/blockchain.webp` shows at once, then `heroScene.js` (plain `three`, lazy chunk) fades in over it with a camera solved from the photo.
  The digits are the binary form of that case's transaction hashes. No WebGL, a lost context, a slow device, data saver or reduced motion: the photo stays, with no error.
- Logo: `Logo.jsx` + `public/chaintrace-mark.svg` (two linked blocks, gradient `#00F2FE` to `#4FACFE`), favicon `public/favicon.svg` (+ `favicon-16.png`, `favicon-32.png`).
- Three views only, switched by `view` state: Overview (`landing`), `workspace`, `methodology`
  (the eight rules with diagrams, scoring, BFS bounds, cache, unscored notes). `Footer.jsx` on every view:
  "Made by Mudassar Hussain" + GitHub / LinkedIn links (`target=_blank rel=noopener noreferrer`). `BrandBar.jsx` is the shared header, with a menu button below 900px.
  Motion (`motion.jsx`): heading words spring in once, numbers count up once, cards tilt under the mouse; only the hero scene and floating headline keep moving (no pause button, the owner's choice).
  All off with prefers-reduced-motion. Paragraphs, forms, addresses, tables and evidence never keep moving. The headline and main button are above the fold from 320px up.
- Workspace: the timeline, wallet and token cards (`.panel-rest`) stay outside `.workspace`, or the sticky evidence figure slides over them. From 1040px a connector line (`Graph.jsx` `Connector`) joins the open finding to the evidence figure.
- Graph: parallel edges are merged per (source, target) with per-asset totals (`aggregateEdges`),
  in columns by hop; uncited addresses are grouped per hop until opened. Path data comes from `evidence.js` and is matched on
  `tx_hash|from|to|asset`, never on the hash alone. Rule constants shown in the UI live in `rules.js`, with their backend lines.

## Security invariants (SECURITY_AUDIT.md) — keep these when changing code
- Validate addresses with `^0x[0-9a-fA-F]{40}$` (`fetcher.is_address`, use `fullmatch`) at every
  entry point (API, CLI, fetcher). Hops are a strict int, 1..`max_hops` of the app (2 on Vercel, 4 locally); the request schema forbids extra fields.
- Tokens are keyed `SYMBOL:contract` (full address), never by symbol alone, so spoofed "ETH" or
  "USDT" tokens can't merge with real ones. Symbols and labels are sanitized and length-capped.
- Never put request URLs or API keys in errors, logs or reports: use `fetcher.redact()`.
  Upstream errors reach clients only as generic messages.
- SQL uses `?` placeholders only.
- Frontend never renders raw HTML (no `dangerouslySetInnerHTML`/`innerHTML`). The Markdown
  export escapes everything through `sanitize.js` (`mdText`, `mdCode`). Links must pass
  `safeHttpUrl`. Filenames go through `safeFilename`.
- API budgets: 2 KB body cap (411/413), 10 traces/min/client, 2 concurrent traces, 120 s
  timeout, 150-node cap. Security headers on every response. CORS has no credentials.
- Root `vercel.json` uses Vercel services: `api` (fastapi, root `.`, entrypoint `api/index.py`, maxDuration 60;
  trace timeout 55 s when `VERCEL` is set) and `frontend` (vite, root `frontend`). Rewrites: `/api/(.*)` → api,
  `/(.*)` → frontend; no bindings (browser calls `/api` same-origin). CSP `script-src 'self'`, `connect-src 'self'`.
  `ResponseCache` falls back to `<tempdir>/cache.db` (`/tmp/cache.db`) if its path isn't writable.
  `vite.config.js` `fs.allow` stays `[".", "../data/samples", "../research/results"]` (UI numbers are imported from results).
- Open limitations: no auth on `/api/trace`; in-memory rate limiting (global behind a proxy);
  Python deps use `>=` lower bounds (not pinned).

## Code discipline
- Python 3.11+, full type hints, dataclasses, deterministic output (stable sorts; no reliance on
  set or dict order). Tests mock Etherscan with `httpx.MockTransport`; no live key is needed.
- Generated artifacts are committed and must regenerate byte-identical:
  `data/samples/*.json`, `research/results/*`. `tests/test_benchmark.py` checks the CSV.
- Changing heuristics or scoring changes samples, results, figures and the paper's numbers:
  regenerate them all and update `paper/ChainTrace_Study.tex` and the README findings table.

## Commands
```bash
pip install -r requirements-dev.txt        # dev deps (runtime only: requirements.txt)
pytest                                     # full suite (425 tests)
pytest tests/test_security.py -q           # security regressions
cd frontend && npm install && npm run build
python -m research.benchmark --synthetic   # writes research/results/
python -m research.benchmark --live --controls FILE --hops 2   # needs key + fetched darklists
python -m research.generate_figures        # writes paper/figures/fig1-3.png (300 DPI)
python scripts/generate_samples.py         # regenerates data/samples/
python scripts/fetch_datasets.py           # MEW + forta darklists into data/entities/
python -m backend.cli trace 0x... --hops 2 --out report.json
cd paper && pdflatex ChainTrace_Study.tex && pdflatex ChainTrace_Study.tex
pip-audit -r requirements.txt && bandit -q -r backend research scripts api && (cd frontend && npm audit)
```
Run `pytest` (and the security tools above when touching backend or frontend) before finishing a change.

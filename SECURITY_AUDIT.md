# ChainTrace DFIR — Security Audit (Phase 6)

**Scope:** `backend/`, `research/`, `scripts/`, `frontend/`, `Dockerfile`, `render.yaml`, `frontend/vercel.json`, dependencies.
**Method:** defensive review only. This means manual code review, static analysis, dependency advisory checks, and
regression tests that send hostile inputs to the app in-process. **No live penetration test, DAST scan or
attack against any deployed service was performed.**
**Severity** is a qualitative judgment for this codebase (High / Medium / Low / Info), not a CVSS score.

## 1. What was run

| Check | Tool / method | Ran against | Result |
|---|---|---|---|
| Python dependency advisories | `pip-audit 2.10.1` (online; queries the PyPI advisory database) | `requirements.txt`, `requirements-api.txt` as resolved on 2026-12-10 | No known vulnerabilities |
| JS dependency advisories | `npm audit` (npm 10.9.9, online; GitHub advisory database) | `frontend/package-lock.json` | **Before:** 9 advisories in vite 5.4.21 / esbuild 0.21.5 (1 high, 7 moderate, 1 low). **After upgrade:** 0 |
| Python SAST | `bandit 1.9.4` | `backend/ research/ scripts/` | Two B311 hits (`random` used for seeded synthetic data). Reviewed as false positives and annotated `# nosec B311`. 0 open findings |
| SQL review | Manual + `grep` for `execute(` and string-built SQL | `backend/cache.py` | All 4 statements parameterized; no dynamic table or column names |
| XSS sink review | Manual + `grep` (also an automated test) | `frontend/src` | No `dangerouslySetInnerHTML`, `innerHTML`, `eval`, `new Function` or `document.write` |
| Secrets in git history | `git log -p --all` searched for key patterns; `git ls-files` checked for `.env` and `*.db` | Whole history | None found |
| Browser check | Playwright, headless Chromium, production build served with the `vercel.json` CSP, fed a report full of XSS payloads | `frontend/dist` | No script execution, no injected elements, `javascript:` link suppressed, no CSP violations |
| Container check | Built and ran the Docker image locally | `Dockerfile` | Security headers present, `/docs` off, path traversal → 404, injection-style address → 422, runs as uid 10001 |
| Regression tests | `pytest tests/test_security.py` (57 tests) | API, fetcher, cache, entities, CLI, frontend helpers (via `node`) | All pass |

**Not run** (not available offline, or out of scope): container image CVE scanning (e.g. Trivy/Grype) of
`python:3.11-slim`; Semgrep/CodeQL; DAST tools (ZAP/Burp); a load test of the rate limits; a review of the
Render/Vercel account settings.

## 2. Findings and fixes

| ID | Severity | OWASP 2021 | Finding | Fix | Files |
|---|---|---|---|---|---|
| F-01 | **High** | A02, A09 | **API key leaked in error text.** `resp.raise_for_status()` raised `HTTPStatusError` whose message is the full request URL, including `apikey=…`. This reached server logs and 500 traces, and through `research/benchmark.py --live` it would have been written into the committed `summary_stats.json`. Confirmed with a 403 mock. | Non-200 responses become `EtherscanError("HTTP <code>")` with no URL. Every upstream message goes through `redact()`. The benchmark redacts its failure records. The API returns a generic 502 and logs only redacted detail. | `backend/fetcher.py`, `backend/api.py`, `research/benchmark.py` |
| F-02 | **High** | A04 | **Unbounded work from one anonymous request.** `POST /api/trace` with `hops=3` could expand up to 25 + 625 + 15,625 addresses (each 2–20 API calls at the 4 req/s of that time; now 2.8). One request could tie up the server for hours and burn the operator's Etherscan quota, and there was no rate limit. | Node budget (`max_nodes`, 150 via the API; the result is flagged `truncated`); a 120 s time budget (504); at most 2 concurrent traces (429); 10 traces per minute per client (429); a 2 KB request-body cap (413/411); `extra="forbid"` and strict `int` for `hops`. | `backend/fetcher.py`, `backend/api.py` |
| F-03 | Medium | A03, A08 | **Untrusted upstream data trusted blindly.** Values such as `"NaN"`, `"Infinity"` or `"1e999999999"` raised `decimal.InvalidOperation` (crashing the trace). Non-address `from`/`to` strings flowed into the graph, the UI and the next API calls. | Every row is validated: `value`, `timeStamp` and `blockNumber` must be ≤ 78 digits; addresses must match `^0x[0-9a-fA-F]{40}$`; the hash format and `tokenDecimal` ≤ 255 are checked. Invalid rows are skipped and counted (`rows_rejected` in the case report), never trusted. | `backend/fetcher.py` |
| F-04 | Medium | A08 (data integrity) | **Token-symbol spoofing.** Tokens were keyed by their free-text symbol, so a scam ERC-20 named `ETH` or `USDT` was summed into real ETH/USDT totals and heuristics, a known address-poisoning tactic. | Tokens are keyed `SYMBOL:contract` (full contract address). Symbols are NFKC-normalised, stripped of control and bidirectional characters, and capped at 24 characters. The UI shows `USDT·0xdac1…1ec7`. | `backend/fetcher.py`, `frontend/src/sanitize.js`, `Graph.jsx`, `Panel.jsx` |
| F-05 | Medium | A03 (XSS) | **Markdown export injection.** Token symbols, entity labels and descriptions were written raw into the `.md` report. Opened in a Markdown renderer, `<img onerror>` HTML, `[x](javascript:…)` links and `|` (which breaks tables) would be interpreted. | `mdText()` escapes HTML, link and table syntax as numeric entities and strips control characters. `mdCode()` limits hashes and addresses to `[0-9A-Za-z:]`. | `frontend/src/exportReport.js`, `frontend/src/sanitize.js` |
| F-06 | Medium (dev only) | A06 | **Vulnerable dev tooling.** vite 5.4.21 / esbuild 0.21.5: GHSA-67mh-4wv8-2f99, GHSA-4w7w-66w2-5vf9, GHSA-v6wh-96g9-6wx3, GHSA-698v-4r3x-3vcv, GHSA-r825-w8mm-5pxw, GHSA-587h-7wmj-h5pm (high), GHSA-9jrq-w75r-8gcw, GHSA-rq7h-c2jc-7f22, GHSA-fx2h-pf6j-xcff. All affect the **dev server**, not the production bundle. | Upgraded to vite 7.3.8 and `@vitejs/plugin-react` 5.2.0 (esbuild 0.28.2). `npm audit` reports 0. | `frontend/package.json`, `package-lock.json` |
| F-07 | Low | A04 | **No response-size limits.** Etherscan and dataset downloads were read fully into memory. | Streaming caps: 20 MB per Etherscan response (checks the declared length and the actual bytes read); 50 MB per dataset file. Redirects disabled; explicit connect and read timeouts. | `backend/fetcher.py`, `scripts/fetch_datasets.py` |
| F-08 | Low | A05 | **CORS environment value accepted anything**, including `*`. | `parse_origins()` accepts only explicit `http(s)://host[:port]` origins and rejects wildcards, paths and other schemes. `allow_credentials=False`, methods limited to GET/POST. | `backend/api.py` |
| F-09 | Low | A05 | **Vite dev server could serve the whole repository** (`fs.allow: [".."]`, which includes `.env`). | Narrowed to `["." , "../data/samples"]`. | `frontend/vite.config.js` |
| F-10 | Low | A03 | **Entity source links** were rendered as `href` if the string started with `http`. | `safeHttpUrl()` parses the URL and allows only `http:`/`https:`; links use `rel="noopener noreferrer"`. | `frontend/src/Panel.jsx`, `sanitize.js` |
| F-11 | Low | A03 | **Third-party labels unbounded.** Darklist comments and labels could contain newlines and control characters, or be very long. | Collapsed to a single printable line, capped at 120 characters. | `backend/entities.py` |
| F-12 | Info | A05 | No security headers; interactive `/docs` exposed. | API: `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, a restrictive CSP, `Cache-Control: no-store` on traces; docs only with `CHAINTRACE_ENABLE_DOCS=1`. Frontend (`vercel.json`): CSP with `script-src 'self'`, `frame-ancestors 'none'`, HSTS, Permissions-Policy. | `backend/api.py`, `frontend/vercel.json` |
| F-13 | Info | A03 | CLI accepted any string as an address (encoded safely by httpx, but unvalidated). | `argparse` validator with the same regex. | `backend/cli.py` |

## 3. Checked and found safe (no change needed)

- **SQL injection (A03):** `backend/cache.py` uses `?` placeholders for every value; the schema is static. A test stores and reads back `x'); DROP TABLE responses; --` as a key.
- **Path traversal / IDOR on samples (A01):** `GET /api/samples/{id}` never joins the id into a path; it looks it up in the stems of a directory glob. As extra protection, ids must now match `^[a-z0-9_]{1,64}$` and symlinks are excluded. Tested with `../`, URL-encoded and double-encoded traversal, null bytes and absolute paths. There are no user accounts or per-user objects, so classic IDOR does not apply. All data served is public chain data or bundled samples.
- **Report file paths:** the CLI's `--out` is chosen by the local operator. The browser exports use `safeFilename()` (`[A-Za-z0-9_-]`, ≤ 64 characters).
- **React/Cytoscape XSS:** React escapes all text nodes. Cytoscape draws labels on a `<canvas>`, so labels are never parsed as HTML.
- **SSRF:** the only outbound URLs are a constant Etherscan endpoint and two constant GitHub raw URLs. User input reaches requests only as validated, URL-encoded query parameters; `chainid` is a fixed integer; redirects are not followed.
- **ReDoS:** every regex is anchored with bounded character classes (linear time).
- **Debug and misconfiguration:** the container runs `uvicorn` without `--reload`, as non-root uid 10001; FastAPI debug is off, so unhandled errors return a bare 500 without a traceback.
- **Secrets handling:** `.env` is git-ignored and docker-ignored; `render.yaml` uses `sync: false` for the key; no keys exist in git history.

## 4. OWASP Top 10 (2021) mapping

| Category | Status |
|---|---|
| A01 Broken Access Control | Samples lookup by allowlist (safe before, hardened). No auth model exists; see L-1. |
| A02 Cryptographic Failures | F-01 fixed (API key leak). HTTPS-only upstreams; HSTS on the frontend. |
| A03 Injection (SQL, XSS) | SQL safe. F-03, F-05, F-10, F-11, F-13 fixed. |
| A04 Insecure Design | F-02, F-07 fixed (budgets, rate limits, size caps). |
| A05 Security Misconfiguration | F-08, F-09, F-12 fixed. |
| A06 Vulnerable Components | F-06 fixed; pip-audit clean. See L-3 for pinning. |
| A07 Identification & Authentication Failures | Not applicable (no accounts). See L-1. |
| A08 Software & Data Integrity Failures | F-04 fixed (token spoofing), F-03 (row validation). Lockfile used for npm. |
| A09 Security Logging & Monitoring Failures | Upstream errors logged with redaction (F-01). No central log shipping (L-5). |
| A10 Server-Side Request Forgery | No user-controlled URLs; redirects off. |

## 5. Remaining limitations

- **L-1 No authentication on `/api/trace`.** Within the rate limits, anyone who can reach a public deployment spends the operator's Etherscan quota. For a public deployment, put the API behind an API token or a gateway, or keep it private.
- **L-2 Rate limiting is per process and in memory.** It resets on restart and is not shared between replicas. Behind Render's proxy, every client appears as the proxy's address unless uvicorn is started with `--proxy-headers`. The limit then acts as one global limit (fail-safe, but stricter). X-Forwarded-For is deliberately not trusted by default.
- **L-3 Python dependencies use lower bounds (`>=`)**, so pip-audit checked the versions resolved on the audit date only. Pin with a lockfile (`pip-compile`) for reproducible, re-auditable builds.
- **L-4 CSP `connect-src`** assumes the API is on `*.onrender.com`; change it if you host elsewhere.
- **L-5 Not performed:** container base-image CVE scanning, DAST, load testing, and a review of the Render/Vercel account settings.
- **L-6 Severity ratings are qualitative**, not CVSS.
- **L-7 Validation errors (422) echo the submitted value** in a JSON body (FastAPI default). With `application/json`, `nosniff` and a `default-src 'none'` CSP this is not exploitable as reflected XSS, but it is noted.

## 6. Re-running the checks

```bash
pip install pip-audit bandit
```

```bash
pip-audit -r requirements.txt && pip-audit -r requirements-api.txt
```

```bash
bandit -q -r backend research scripts
```

```bash
cd frontend && npm audit && npm run build
```

```bash
pytest tests/test_security.py -q
```

```bash
grep -rnE "dangerouslySetInnerHTML|innerHTML|eval\(|new Function" frontend/src
```

## Addendum (hackathon hardening, Dec 2026)

- **F-02 follow-up:** traces now have a total time budget (`CHAINTRACE_TIME_BUDGET_S`, default 35 s) inside the
  fetcher. On expiry in-flight requests are cancelled and the partial graph is returned (HTTP 200, `partial: true`,
  `stop_reason`); the API's hard timeout (504) remains only as a backstop. Node cap, rate limits and the concurrency cap
  are unchanged.
- **Hop limit is per deployment:** 2 on Vercel (`VERCEL` set), up to 4 for the CLI and a local API, under the same
  time/node budgets; the request schema still uses a strict int and forbids extra fields. Addresses at the last hop
  are never fetched.
- **Etherscan links** in the UI are built only from values matching `^0x[0-9a-fA-F]{64}$` / `{40}$`
  (`etherscanUrl`, tested) and open with `rel="noopener noreferrer"`; the CSP is unchanged.
- Re-checked 2026-12-19: `bandit` 0 findings, `pip-audit` no known vulnerabilities, `npm audit` 0.

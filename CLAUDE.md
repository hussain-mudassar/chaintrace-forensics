# ChainTrace DFIR — Project Rules

On-Chain Wallet Drainer & Fund-Flow Forensic Analyzer.

## Backend
- Python 3.11+, FastAPI, httpx (async), networkx, sqlite3.
- Every Etherscan API V2 response is cached locally in `data/cache.db`
  (`backend/cache.py`) so repeated runs never hit rate limits. Never call the
  API without going through the cache layer.
- Respect the rate limit: max 4 requests/second, with backoff on
  "Max rate limit reached" responses.

## Chain API
- Etherscan API V2: `https://api.etherscan.io/v2/api?chainid=1`.
- API key is read from `ETHERSCAN_API_KEY` in `.env` (see `.env.example`).
  Never commit `.env` or hardcode keys.

## Frontend (later phase)
- React + Cytoscape.js.
- High-contrast dark command-center UI: monochrome / terminal aesthetic.
  No purple gradients.

## Discipline
- Modules are typed (full type hints, dataclasses), modular and deterministic
  (stable sort orders, no reliance on dict/set iteration order for output).
- Every forensic heuristic must return exact tx hashes, timestamps,
  ETH/token values and hop depth.
- Tests use mocked Etherscan responses (`httpx.MockTransport`); the suite must
  pass without a live API key. Run `pytest` before finishing any change.

## Security (see SECURITY_AUDIT.md)
- Validate every address with `^0x[0-9a-fA-F]{40}$` (`fetcher.is_address`) before use; hops stay 1..3.
- Treat Etherscan rows, token symbols and dataset labels as untrusted: validate, sanitize, cap lengths.
  Tokens are keyed `SYMBOL:contract`, never by symbol alone.
- Never put request URLs or API keys in errors, logs or reports; pass messages through `fetcher.redact`.
- SQL uses `?` placeholders only. Frontend never renders raw HTML; Markdown export goes through `sanitize.js`.
- Keep the API's budgets (node cap, timeout, concurrency, rate limit, body size) when adding endpoints.
- Run `pip-audit`, `bandit`, `npm audit` and `pytest tests/test_security.py` before finishing a change.

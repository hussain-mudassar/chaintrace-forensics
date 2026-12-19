"""Vercel Python entrypoint: serves the FastAPI app from ``backend.api``.

It is the ``api`` service's entrypoint in vercel.json, which routes ``/api/(.*)`` to it; the original path (``/api/trace``,
``/api/samples``, ...) reaches FastAPI unchanged. Locally, keep using
``uvicorn backend.api:app --reload --port 8000``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import TRACE_TIMEOUT_S, create_app  # noqa: E402
from backend.fetcher import HOSTED_MAX_HOPS, MAX_HOPS  # noqa: E402
from backend.cache import FALLBACK_CACHE_PATH  # noqa: E402

# The deployment bundle is read-only; only the temp dir is writable.
_on_vercel = bool(os.getenv("VERCEL"))
_cache = Path(os.getenv("CHAINTRACE_CACHE_PATH") or (FALLBACK_CACHE_PATH if _on_vercel else ROOT / "data" / "cache.db"))
# Stay under the function's maxDuration (vercel.json) so a slow trace returns 504, not a platform timeout.
_timeout = float(os.getenv("CHAINTRACE_TRACE_TIMEOUT_S") or (55.0 if _on_vercel else TRACE_TIMEOUT_S))

app = create_app(
    cache_path=_cache,
    entity_dir=ROOT / "data" / "entities",
    samples_dir=ROOT / "data" / "samples",
    trace_timeout_s=_timeout,
    # Serverless keeps 2 hops so a trace fits the 60 s function limit; deeper traces run locally.
    max_hops=HOSTED_MAX_HOPS if _on_vercel else MAX_HOPS,
)

import { friendlyError } from "./format.js";

const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "");

// Every case in data/samples is bundled at build time, so the sample buttons work offline.
// Synthetic cases are case*.json; cached real incidents (scripts/build_real_cases.py) are real_*.json.
const FILES = import.meta.glob("../../data/samples/*.json", { eager: true, import: "default" });
const SHORT = {
  case1_approval_drain_tornado: "Drain → Tornado",
  case2_peeling_chain_bridge: "Peel → Bridge",
  case3_benign_control: "Benign control",
};

export const BUNDLED_SAMPLES = Object.keys(FILES).sort().map((path, i) => {
  const id = path.split("/").pop().replace(/\.json$/, "");
  const data = FILES[path];
  const real = data.case?.kind === "real";
  return {
    id, data, real,
    kind: real ? "Real incident (cached)" : "Synthetic",
    short: SHORT[id] || (real ? `Real case ${id.split("_")[1] || i + 1}` : id),
  };
}).sort((a, b) => (a.real === b.real ? a.id.localeCompare(b.id) : a.real ? 1 : -1));

async function request(path, options) {
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, options);
  } catch {
    throw Object.assign(new Error(friendlyError(0)), { status: 0 });
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(body.detail)
      ? body.detail.map((d) => `${(d.loc || []).join(".")} ${d.msg}`).join("; ")
      : body.detail || res.statusText;
    throw Object.assign(new Error(friendlyError(res.status, detail)), { status: res.status });
  }
  return body;
}

export function runTrace(address, hops) {
  return request("/api/trace", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ address: address.trim(), hops }),
  });
}

export async function loadSample(id) {
  try {
    return { data: await request(`/api/samples/${id}`), source: "api" };
  } catch {
    const bundled = BUNDLED_SAMPLES.find((s) => s.id === id);
    if (!bundled) throw new Error(`unknown sample ${id}`);
    return { data: bundled.data, source: "bundled" };
  }
}

// The server's hop limit: 2 on the hosted (serverless) app, up to 4 on a local API.
// Falls back to 2 when the API is unreachable, which is what the hosted app allows.
export async function fetchMaxHops() {
  try {
    const body = await request("/api/health");
    const n = Number(body.max_hops);
    return Number.isInteger(n) && n >= 1 && n <= 4 ? n : 2;
  } catch {
    return 2;
  }
}

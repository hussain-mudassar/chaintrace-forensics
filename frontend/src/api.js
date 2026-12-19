import case1 from "../../data/samples/case1_approval_drain_tornado.json";
import case2 from "../../data/samples/case2_peeling_chain_bridge.json";
import case3 from "../../data/samples/case3_benign_control.json";
import { friendlyError } from "./format.js";

const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "");

// Bundled copies so the sample buttons work even when no backend is reachable.
export const BUNDLED_SAMPLES = [
  { id: "case1_approval_drain_tornado", short: "Drain → Tornado", data: case1 },
  { id: "case2_peeling_chain_bridge", short: "Peel → Bridge", data: case2 },
  { id: "case3_benign_control", short: "Benign control", data: case3 },
];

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

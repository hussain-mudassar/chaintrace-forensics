export function fmtTs(ts) {
  if (ts === null || ts === undefined) return "n/a";
  return new Date(ts * 1000).toISOString().replace("T", " ").replace(".000Z", "Z");
}

export function short(addr, n = 6) {
  if (!addr) return "";
  return addr.length > 2 * n + 2 ? `${addr.slice(0, n + 2)}…${addr.slice(-n)}` : addr;
}

export function fmtDuration(s) {
  if (s === null || s === undefined) return "n/a";
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  const h = Math.floor(s / 3600);
  return `${h}h ${Math.floor((s % 3600) / 60)}m`;
}

export const SEVERITY_ORDER = ["critical", "high", "medium", "low"];

export function riskBand(score) {
  if (score >= 75) return "critical";
  if (score >= 50) return "high";
  if (score >= 20) return "medium";
  return "low";
}

// Compact, human-readable amount from an exact decimal string ("12450.5" -> "12.45K").
// Pure string arithmetic for the magnitude so huge token amounts don't lose digits.
const UNITS = ["", "K", "M", "B", "T", "Q"];
export function fmtAmount(value) {
  const s = String(value ?? "").trim();
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(s);
  if (!m) return s.length > 16 ? `${s.slice(0, 15)}…` : s;
  const [, sign, intRaw, frac = ""] = m;
  const int = intRaw.replace(/^0+(?=\d)/, "");
  if (int.length <= 3) {
    const n = Number(`${int}.${frac || "0"}`);
    if (n === 0) return "0";
    if (n < 0.0001) return `${sign}<0.0001`;
    return sign + n.toLocaleString("en-US", { maximumFractionDigits: 4 });
  }
  const group = Math.floor((int.length - 1) / 3);
  if (group >= UNITS.length) return `${sign}${int[0]}.${int.slice(1, 3)}e${int.length - 1}`;
  const head = int.length - group * 3;
  const n = Number(`${int.slice(0, head)}.${int.slice(head, head + 4)}`);
  return `${sign}${n.toLocaleString("en-US", { maximumFractionDigits: 2 })}${UNITS[group]}`;
}

// Sort asset->amount map by magnitude (ETH first on ties) without float loss on big integers.
export function rankAmounts(map) {
  const mag = (v) => {
    const [i = "0", f = ""] = String(v).replace(/^-/, "").split(".");
    return [i.replace(/^0+/, "").length, Number(`0.${i.replace(/^0+/, "")}${f}` || 0)];
  };
  return Object.entries(map || {}).sort(([a, x], [b, y]) => {
    const [lx, fx] = mag(x); const [ly, fy] = mag(y);
    return ly - lx || fy - fx || (a === "ETH" ? -1 : b === "ETH" ? 1 : a < b ? -1 : a > b ? 1 : 0);
  });
}

// Client-side guard mirroring the API caps (older backends / imported reports).
export const UI_LIMITS = { nodes: 80, edges: 160, findings: 50, timeline: 100 };
export function boundForDisplay(report) {
  const g = report.graph || { nodes: [], edges: [] };
  const c = report.case || {};
  if (g.nodes.length <= UI_LIMITS.nodes && g.edges.length <= UI_LIMITS.edges
      && report.findings.length <= UI_LIMITS.findings && report.timeline.length <= UI_LIMITS.timeline) {
    return report;
  }
  const roleRank = { seed: 0, mixer: 1, darklist: 1, bridge: 2, cex: 3, flagged: 4, hop: 5 };
  const nodes = [...g.nodes].sort((a, b) => (roleRank[a.role] ?? 9) - (roleRank[b.role] ?? 9)
    || a.hop - b.hop || (a.id < b.id ? -1 : 1)).slice(0, UI_LIMITS.nodes);
  const keep = new Set(nodes.map((n) => n.id));
  const edges = g.edges.filter((e) => keep.has(e.source) && keep.has(e.target)).slice(0, UI_LIMITS.edges);
  const sev = { critical: 0, high: 1, medium: 2, low: 3 };
  const findings = [...report.findings].sort((a, b) => (sev[a.severity] ?? 9) - (sev[b.severity] ?? 9)
    || b.confidence - a.confidence).slice(0, UI_LIMITS.findings);
  return {
    ...report,
    case: {
      ...c,
      total_nodes_traced: c.total_nodes_traced ?? g.nodes.length,
      total_edges_traced: c.total_edges_traced ?? g.edges.length,
      total_findings: c.total_findings ?? report.findings.length,
      total_timeline_events: c.total_timeline_events ?? report.timeline.length,
      display_truncated: true,
    },
    graph: { nodes: g.nodes.filter((n) => keep.has(n.id)), edges },
    findings,
    timeline: report.timeline.slice(0, UI_LIMITS.timeline),
  };
}

// Plain-language messages for API failures; a bare status code is never shown.
export function friendlyError(status, detail = "") {
  const d = String(detail || "").toLowerCase();
  if (status === 0) return "Can't reach the trace API. The sample cases below still work offline.";
  if (status === 503) return "Live tracing isn't configured on this server (no Etherscan API key). Load a sample case, or run the API locally with ETHERSCAN_API_KEY set.";
  if (status === 422 || status === 400) {
    if (d.includes("hops")) return "Hops must be 1 or 2 on this server.";
    return "That doesn't look like an Ethereum address: use 0x followed by 40 hex characters.";
  }
  if (status === 429) {
    return d.includes("busy")
      ? "The server is already running two traces. Wait a few seconds and try again."
      : "Rate limit reached (10 traces a minute). Wait a minute, or open a cached case.";
  }
  if (status === 504) return "The trace took too long to finish. Try 1 hop, or open a cached case.";
  if (status === 502) return "Etherscan didn't answer properly. Try again in a moment.";
  if (status === 413 || status === 411) return "The request was rejected as malformed.";
  return "The trace failed unexpectedly. Try again, or open a cached case.";
}

const STOP_TEXT = {
  time_budget: "the time budget ran out",
  node_budget: "the address limit was reached",
  page_budget: "high-volume hub addresses were not expanded",
};

// One-line summary for the amber partial-trace banner, or null for a complete trace.
export function partialSummary(meta) {
  if (!meta || !meta.partial) return null;
  const secs = typeof meta.elapsed_s === "number" ? `${Math.round(meta.elapsed_s)}s` : "the budget";
  const n = Number(meta.nodes_not_expanded) || 0;
  const hubs = Number(meta.hubs_not_expanded) || 0;
  const why = STOP_TEXT[meta.stop_reason] || "a budget was reached";
  return `Partial trace: stopped after ${secs}, ${n.toLocaleString()} address${n === 1 ? "" : "es"} not expanded`
    + (hubs ? ` (${hubs} hub${hubs === 1 ? "" : "s"})` : "") + ` — ${why}. Findings cover only what was fetched.`;
}

export const HOP_TRADEOFF = "2 hops fits the hosted app's serverless time limit; deeper traces (up to 4 hops) run locally or with the CLI.";

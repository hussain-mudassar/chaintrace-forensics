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

// "59 s", "1 min 37 s", "1 h 30 min", "49 days 11 h": whole units, rounded down.
export function humanDuration(s) {
  const n = Math.floor(Number(s));
  if (s === null || s === undefined || !Number.isFinite(n) || n < 0) return "unknown";
  const two = (a, unitA, b, unitB) => (b ? `${a} ${unitA} ${b} ${unitB}` : `${a} ${unitA}`);
  if (n < 60) return `${n} s`;
  if (n < 3600) return two(Math.floor(n / 60), "min", n % 60, "s");
  if (n < 86400) return two(Math.floor(n / 3600), "h", Math.floor((n % 3600) / 60), "min");
  const d = Math.floor(n / 86400);
  return two(d, d === 1 ? "day" : "days", Math.floor((n % 86400) / 3600), "h");
}

export function exactSeconds(s) {
  const n = Number(s);
  if (s === null || s === undefined || !Number.isFinite(n)) return "";
  return `${n.toLocaleString("en-US")} second${n === 1 ? "" : "s"}`;
}

// Backend descriptions carry raw seconds ("4276479s after first seed outflow"). Only the four
// phrasings the detectors write are touched, so amounts and token symbols can't be altered.
export function readableText(text) {
  return String(text ?? "")
    .replace(/\b(\d+)s (later|after)\b/g, (_, n, w) => `${humanDuration(Number(n))} ${w}`)
    .replace(/\bwithin (\d+)s\b/g, (_, n) => `within ${humanDuration(Number(n))}`);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// "22 Oct 2017" and "21:17:21", both UTC.
export function fmtDay(ts) {
  const d = new Date((ts ?? NaN) * 1000);
  if (Number.isNaN(d.getTime())) return "unknown";
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}
export function fmtClock(ts) {
  const d = new Date((ts ?? NaN) * 1000);
  return Number.isNaN(d.getTime()) ? "" : d.toISOString().slice(11, 19);
}

/** "1E-7" -> "0.0000001": the backend writes very small and very large amounts with an exponent. */
export function plainDecimal(value) {
  const s = String(value ?? "").trim();
  const m = /^(-?)(\d+)(?:\.(\d+))?[eE]([+-]?\d{1,3})$/.exec(s);
  if (!m) return s;
  const [, sign, int, frac = "", exp] = m;
  const digits = int + frac;
  const point = int.length + Number(exp);
  if (point <= 0) return `${sign}0.${"0".repeat(-point)}${digits}`;
  const padded = digits.padEnd(point, "0");
  return `${sign}${padded.slice(0, point)}${padded.length > point ? `.${padded.slice(point)}` : ""}`;
}

// Compact, human-readable amount from an exact decimal string ("12450.5" -> "12.45K").
// Pure string arithmetic for the magnitude so huge token amounts don't lose digits.
const UNITS = ["", "K", "M", "B", "T", "Q"];
export function fmtAmount(value) {
  const s = plainDecimal(value);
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
    const [i = "0", f = ""] = plainDecimal(v).replace(/^-/, "").split(".");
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
  const roleRank = { seed: 0, mixer: 1, darklist: 1, bridge: 2, cex: 3, flagged: 4, dex: 5, hop: 5 };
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
  if (status === 0) return "Can't reach the trace API. The saved cases still work offline.";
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
  if (status === 502) return "Etherscan didn't answer properly. Wait a moment before trying once more.";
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
  if (meta.stop_reason === "page_budget" && meta.root_saturated && !hubs && !n) {
    // Nothing was left unexpanded: the seed's own history is longer than its page budget.
    return `Partial trace (${secs}): this address has more transfers than the page budget, so only its most recent`
      + " ones were read. Findings cover only what was fetched.";
  }
  const why = meta.stop_reason === "page_budget" && meta.root_saturated && !hubs
    ? "this address's own history is longer than the page budget (only its most recent transfers were read)"
    : STOP_TEXT[meta.stop_reason] || "a budget was reached";
  return `Partial trace: stopped after ${secs}, ${n.toLocaleString()} address${n === 1 ? "" : "es"} not expanded`
    + (hubs ? ` (${hubs} hub${hubs === 1 ? "" : "s"})` : "") + ` — ${why}. Findings cover only what was fetched.`
    + (meta.root_saturated && !why.startsWith("this address") ? " This address's own history was also cut: only its most recent transfers were read." : "");
}

// Addresses left unexpanded on purpose (not a gap): contracts and high-volume hubs. Null if none.
export function scopeNote(meta) {
  if (!meta) return null;
  const c = Number(meta.contracts_not_expanded) || 0;
  const b = Array.isArray(meta.busy_addresses) ? meta.busy_addresses.length : 0;
  if (!c && !b) return null;
  const parts = [];
  if (c) parts.push(`${c} contract${c === 1 ? "" : "s"} or burn address${c === 1 ? "" : "es"}`);
  if (b) parts.push(`${b} very busy address${b === 1 ? "" : "es"}`);
  return `Not followed on purpose: ${parts.join("; ")}.${b ? " Patterns from very busy addresses count for little." : ""}`;
}

// Graph helpers ---------------------------------------------------------------------------------

// One edge per (source, target): amounts summed per asset, every tx hash kept, and one exact key per
// transfer (hash|from|to|asset) for highlighting: a hash alone can cover several transfers.
// Label like "6.4 ETH + 12.5K USDT·0xdac1…1ec7" (labelFor formats one asset amount).
export function aggregateEdges(edges, labelFor) {
  const groups = new Map();
  for (const e of edges) {
    const key = `${e.source}->${e.target}`;
    let g = groups.get(key);
    if (!g) {
      g = { id: key, source: e.source, target: e.target, hop: e.hop, txs: [], keys: [], totals: new Map() };
      groups.set(key, g);
    }
    g.txs.push(e.tx_hash);
    g.keys.push(`${e.tx_hash}|${e.source}|${e.target}|${e.asset}`);
    g.hop = Math.min(g.hop, e.hop);
    const v = Number(e.value);
    g.totals.set(e.asset, (g.totals.get(e.asset) || 0) + (Number.isFinite(v) ? v : 0));
  }
  return [...groups.values()].sort((a, b) => a.id.localeCompare(b.id)).map((g) => {
    const parts = [...g.totals.entries()]
      .sort((a, b) => (a[0] === "ETH" ? -1 : b[0] === "ETH" ? 1 : b[1] - a[1]))
      .map(([asset, v]) => labelFor(String(v), asset));
    const shown = parts.slice(0, 2).join(" + ") + (parts.length > 2 ? ` +${parts.length - 2} more` : "");
    return { id: g.id, source: g.source, target: g.target, hop: g.hop, txs: g.txs, keys: g.keys, count: g.txs.length,
      display: g.txs.length > 1 ? `${shown} (${g.txs.length} tx)` : shown };
  });
}

const ROLE_ORDER = { seed: 0, mixer: 1, darklist: 1, bridge: 2, cex: 3, flagged: 4, dex: 5, hop: 5 };

// Left-to-right columns by hop; rows ordered by role then address, centred on each column.
// A pure sender (no inbound edge, e.g. whoever funded the seed) sits one column left of its
// first recipient, so its edge runs left-to-right instead of stacking beside the seed.
export function hopLayout(nodes, { colWidth = 260, rowHeight = 64, edges = [] } = {}) {
  const hopOf = new Map(nodes.map((n) => [n.id, Number.isInteger(n.hop) ? n.hop : 0]));
  const hasIn = new Set(edges.map((e) => e.target));
  const cols = new Map();
  for (const n of nodes) {
    let h = hopOf.get(n.id);
    if (n.role !== "seed" && !hasIn.has(n.id)) {
      const outs = edges.filter((e) => e.source === n.id && hopOf.has(e.target)).map((e) => hopOf.get(e.target));
      if (outs.length) h = Math.min(...outs) - 1;
    }
    if (!cols.has(h)) cols.set(h, []);
    cols.get(h).push(n);
  }
  const pos = {};
  for (const [h, list] of cols) {
    list.sort((a, b) => (ROLE_ORDER[a.role] ?? 9) - (ROLE_ORDER[b.role] ?? 9) || a.id.localeCompare(b.id));
    const top = -((list.length - 1) * rowHeight) / 2;
    list.forEach((n, i) => { pos[n.id] = { x: h * colWidth, y: top + i * rowHeight }; });
  }
  return pos;
}

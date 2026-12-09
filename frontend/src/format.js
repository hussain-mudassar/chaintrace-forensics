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

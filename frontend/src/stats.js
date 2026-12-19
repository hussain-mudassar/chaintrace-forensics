// Benchmark numbers, imported from the committed research outputs so the UI can never drift
// from them. summary_stats.json is SYNTHETIC (assumed behaviour model, seed 20261210).
// live_metrics.json exists only after `python -m research.benchmark --live`.
import summary from "../../research/results/summary_stats.json";

const LIVE_FILES = import.meta.glob("../../research/results/live_metrics.json", { eager: true, import: "default" });

export const SYNTH = {
  ...summary.classification,
  n: summary.meta?.n_wallets ?? 60,
  hops: summary.meta?.trace_hops ?? 2,
  threshold: summary.meta?.detection_threshold ?? 25,
};

export const LIVE = Object.values(LIVE_FILES)[0] || null;

export const fmt2 = (x) => (typeof x === "number" ? x.toFixed(2) : "—");
export const dot2 = (x) => fmt2(x).replace(/^0\./, ".");

// One honest line about real-data validation: live numbers if a live run exists, else "pending".
export function liveLine() {
  if (!LIVE) return null;
  const c = LIVE.classification || {};
  const d = LIVE.groups?.drainer || {};
  const n = (LIVE.groups?.drainer?.n ?? 0) + (LIVE.groups?.control?.n ?? 0);
  return `Live (${n} real addresses, ${LIVE.meta?.trace_hops ?? 2} hops): precision ${fmt2(c.precision)} · recall ${fmt2(c.recall)}`
    + ` · F1 ${fmt2(c.f1)} · ${Math.round((d.partial_trace_rate ?? 0) * 100)}% of positive traces partial.`;
}

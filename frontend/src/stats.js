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

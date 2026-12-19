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

export const LIVE = Object.values(LIVE_FILES)[0] || null;  // first live run (30 + 30, old heuristics)

export const fmt2 = (x) => (typeof x === "number" ? x.toFixed(2) : "—");
export const dot2 = (x) => fmt2(x).replace(/^0\./, ".");

// Live runs on real addresses, both on the same TEST split (research/splits.json):
// V1 = the old heuristics (threshold 25), V2 = the current heuristics (threshold 40, chosen on the tune split).
// V2 was traced with an empty cache, so its timings are network measurements; V1's are not.
const V1_FILES = import.meta.glob("../../research/results/live_v1heur_test.json", { eager: true, import: "default" });
const V2_FILES = import.meta.glob("../../research/results/live_metrics_v2.json", { eager: true, import: "default" });
export const V1 = Object.values(V1_FILES)[0] || null;
export const V2 = Object.values(V2_FILES)[0] || null;

const pct = (x) => (typeof x === "number" ? `${Math.round(x * 100)}%` : "—");

function medianTime(run) {
  const xs = (run?.traces || []).map((t) => t.elapsed_s).filter((x) => typeof x === "number").sort((a, b) => a - b);
  return xs.length ? xs[Math.floor(xs.length / 2)] : null;
}

function liveColumn(run, networkTimed) {
  if (!run) return null;
  const c = run.classification || {};
  const g = run.groups || {};
  const t = medianTime(run);
  return {
    n: (g.drainer?.n ?? 0) + (g.control?.n ?? 0),
    threshold: run.threshold,
    precision: fmt2(c.precision), recall: fmt2(c.recall), f1: fmt2(c.f1), fpr: fmt2(c.false_positive_rate),
    recallWithOutflows: fmt2(c.recall_drainers_with_outflows),
    partial: `${pct(g.control?.partial_trace_rate)} / ${pct(g.drainer?.partial_trace_rate)}`,
    time: networkTimed && t !== null ? `${t.toFixed(1)} s` : "not measured",
  };
}

const synthFpr = SYNTH.fp !== undefined && SYNTH.tn !== undefined && SYNTH.fp + SYNTH.tn > 0
  ? SYNTH.fp / (SYNTH.fp + SYNTH.tn) : null;

// One table, three runs: what the UI, README and paper all report.
export const RESULT_COLUMNS = [
  { key: "synth", title: "Synthetic", sub: `${SYNTH.n} simulated · threshold ${SYNTH.threshold}`,
    precision: fmt2(SYNTH.precision), recall: fmt2(SYNTH.recall), f1: fmt2(SYNTH.f1), fpr: fmt2(synthFpr),
    recallWithOutflows: "—", partial: "n/a", time: "n/a" },
  ...(V1 ? [{ key: "v1", title: "Live v1", sub: `old heuristics · test split (${liveColumn(V1).n}) · threshold ${V1.threshold}`,
    ...liveColumn(V1, false) }] : []),
  ...(V2 ? [{ key: "v2", title: "Live v2", sub: `new heuristics · test split (${liveColumn(V2).n}) · threshold ${V2.threshold}`,
    ...liveColumn(V2, true) }] : []),
];

export const RESULT_ROWS = [
  ["precision", "Precision"], ["recall", "Recall"], ["f1", "F1"], ["fpr", "False-positive rate"],
  ["recallWithOutflows", "Recall, darklisted with outflows"],
  ["partial", "Partial traces (controls / darklisted)"], ["time", "Median time per trace"],
];

// One honest line about real-data validation, or null when no live run is published.
export function liveLine() {
  if (!V2) return null;
  const c = V2.classification || {};
  return `Live v2 on the held-out test split: precision ${fmt2(c.precision)} · recall ${fmt2(c.recall)} · F1 ${fmt2(c.f1)}`
    + ` · false-positive rate ${fmt2(c.false_positive_rate)}. ${c.receive_only_drainers ?? 0} of ${V2.groups?.drainer?.n ?? 0}`
    + " darklisted addresses never sent anything out, so no outgoing-risk score can find them.";
}

// The before/after trade-off on the test split, from the same two result files.
export function changeLine() {
  if (!V1 || !V2) return null;
  const a = V1.classification || {}, b = V2.classification || {};
  return `Result on the test split: far fewer false alarms (${pct(a.false_positive_rate)} → ${pct(b.false_positive_rate)}`
    + ` of controls flagged) but lower recall (${fmt2(a.recall)} → ${fmt2(b.recall)}), so F1 barely moved`
    + ` (${fmt2(a.f1)} → ${fmt2(b.f1)}). When ChainTrace flags an address it is usually right; it still misses most`
    + " darklisted ones.";
}

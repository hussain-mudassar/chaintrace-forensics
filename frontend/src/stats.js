// Benchmark numbers, imported from the committed research outputs so the UI can never drift
// from them. summary_stats.json is SYNTHETIC (assumed behaviour model, seed 20261210).
import summary from "../../research/results/summary_stats.json";

const SYNTH = {
  ...summary.classification,
  n: summary.meta?.n_wallets ?? 60,
  hops: summary.meta?.trace_hops ?? 2,
  threshold: summary.meta?.detection_threshold,
};

const fmt2 = (x) => (typeof x === "number" ? x.toFixed(2) : "—");

// Live runs on real addresses, both on the same TEST split (research/splits.json):
// V1 = the old heuristics (threshold 25), V2 = the current heuristics (threshold 40, chosen on the tune split).
// V2 was traced with an empty cache, so its timings are network measurements; V1's are not.
const V1_FILES = import.meta.glob("../../research/results/live_v1heur_test.json", { eager: true, import: "default" });
const V2_FILES = import.meta.glob("../../research/results/live_metrics_v2.json", { eager: true, import: "default" });
const FIRST_FILES = import.meta.glob("../../research/results/live_metrics.json", { eager: true, import: "default" });
const V1 = Object.values(V1_FILES)[0] || null;
export const V2 = Object.values(V2_FILES)[0] || null;

// Real and live cases are judged by the live run's threshold, synthetic samples by the synthetic run's.
export function thresholdFor(meta) {
  const live = meta?.kind === "real" || meta?.source === "etherscan-v2";
  return live && typeof V2?.threshold === "number" ? V2.threshold : SYNTH.threshold;
}

// The first live run (30 + 30) prompted the rule changes, and some of its controls came back in the test split.
const firstRun = new Set((Object.values(FIRST_FILES)[0]?.traces || []).map((t) => t.address));
const seenBefore = (V2?.traces || []).filter((t) => t.group === "control" && firstRun.has(t.address)).length;

// The counts behind recall and precision on the held-out live test split.
export const COUNTS = V2 ? {
  darklisted: V2.groups.drainer.n,
  caught: V2.classification.tp,
  missed: V2.classification.fn,
  caughtByList: V2.traces.filter((t) => t.group === "drainer" && t.risk_score >= V2.threshold && t.heuristics.includes("ENTITY_MATCH")).length,
  neverSent: V2.classification.receive_only_drainers,
  sentButMissed: V2.classification.fn - V2.classification.receive_only_drainers,
  controls: V2.groups.control.n,
  controlsSeenBefore: seenBefore,
  falseAlarms: V2.classification.fp,
  flagged: V2.classification.tp + V2.classification.fp,
  precision: V2.classification.precision,
  recall: V2.classification.recall,
  f1: V2.classification.f1,
  falsePositiveRate: V2.classification.false_positive_rate,
  threshold: V2.threshold,
} : null;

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

// Three runs, as the README and paper report them. ResultsTable keeps the synthetic one apart.
export const RESULT_COLUMNS = [
  { key: "synth", title: "Synthetic", sub: `${SYNTH.n} simulated · threshold ${SYNTH.threshold}`,
    precision: fmt2(SYNTH.precision), recall: fmt2(SYNTH.recall), f1: fmt2(SYNTH.f1), fpr: fmt2(synthFpr),
    recallWithOutflows: "—", partial: "n/a", time: "n/a" },
  ...(V1 ? [{ key: "v1", title: "Live v1", sub: `old heuristics · test split (${liveColumn(V1).n}) · threshold ${V1.threshold}`,
    ...liveColumn(V1, false) }] : []),
  ...(V2 ? [{ key: "v2", title: "Live v2", sub: `new heuristics · test split (${liveColumn(V2).n}) · threshold ${V2.threshold}`,
    ...liveColumn(V2, true) }] : []),
];

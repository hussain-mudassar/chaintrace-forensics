// Benchmark numbers, imported from the committed research outputs so the UI can never drift
// from them. summary_stats.json is SYNTHETIC (assumed behaviour model, seed 20261210).
import summary from "../../research/results/summary_stats.json";
// The one held-out live run: old and new version on the same unseen wallets, without the darklists as labels.
import { versions, secondary } from "../../research/results/heldout_v3_result.json";

const SYNTH = {
  ...summary.classification,
  n: summary.meta?.n_wallets ?? 60,
  hops: summary.meta?.trace_hops ?? 2,
  threshold: summary.meta?.detection_threshold,
};

// Three decimals, as in the README and the paper: two would turn 0.285 into 0.28.
export const rate = (x) => (typeof x === "number" ? x.toFixed(3) : "—");
const NEW = versions.new;
const OLD = versions.old;

// Real and live cases are judged by the live run's threshold, synthetic samples by the synthetic run's.
export function thresholdFor(meta) {
  const live = meta?.kind === "real" || meta?.source === "etherscan-v2";
  return live ? NEW.threshold : SYNTH.threshold;
}

const moved = NEW.subsets.with_outflows; // wallets with at least one outgoing transfer
const f1Of = (v) => (2 * v.tp) / (2 * v.tp + v.fp + v.fn);

// Every request of the run: both versions, and the old code with the new labels.
const requestsOf = (v) => Object.values(v.traces).reduce((n, g) => n + g.requests.api_calls, 0);

// The counts behind recall and precision on the held-out wallets.
export const COUNTS = {
  darklisted: NEW.recall.n,
  caught: NEW.tp,
  missed: NEW.fn,
  neverSent: NEW.recall.n - moved.recall.n,
  sentButMissed: moved.fn,
  caughtBySweep: NEW.traces.drainer.wallets_with_heuristic.COLLECT_SWEEP ?? 0,
  controls: NEW.false_positive_rate.n,
  falseAlarms: NEW.fp,
  flagged: NEW.tp + NEW.fp,
  precision: NEW.precision.rate,
  recall: NEW.recall.rate,
  recallRange: NEW.recall.wilson95,
  precisionRange: NEW.precision.wilson95,
  threshold: NEW.threshold,
  requests: requestsOf(NEW) + requestsOf(OLD) + requestsOf(secondary.old_code_new_labels),
};

const liveColumn = (v) => ({
  n: v.recall.n + v.false_positive_rate.n,
  threshold: v.threshold,
  recall: rate(v.recall.rate),
  recallWithOutflows: rate(v.subsets.with_outflows.recall.rate),
  precision: rate(v.precision.rate),
  fpr: rate(v.false_positive_rate.rate),
  f1: rate(f1Of(v)),
});

// ResultsTable keeps the synthetic run apart from the live ones.
export const RESULT_COLUMNS = [
  { key: "synth", title: "Synthetic", sub: `${SYNTH.n} simulated · threshold ${SYNTH.threshold}`,
    precision: rate(SYNTH.precision), recall: rate(SYNTH.recall), f1: rate(SYNTH.f1), fpr: rate(SYNTH.fp / (SYNTH.fp + SYNTH.tn)) },
  { key: "old", title: "Live, previous version", ...liveColumn(OLD) },
  { key: "new", title: "Live, current version", ...liveColumn(NEW) },
];

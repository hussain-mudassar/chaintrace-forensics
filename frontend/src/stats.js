// Benchmark numbers, imported from the committed research outputs so the UI can never drift
// from them. summary_stats.json is SYNTHETIC (assumed behaviour model, seed 20261210).
import summary from "../../research/results/summary_stats.json";
// The final live test, run once: old and new version on the same unseen wallets, with no scam list as labels.
// Test A uses the MEW and Forta lists, test B the ScamSniffer list. Both use the same ordinary wallets.
import { manifest, test_a_mew_forta as testA, test_b_scamsniffer as testB } from "../../research/results/final_v4_result.json";

const SYNTH = {
  ...summary.classification,
  n: summary.meta?.n_wallets ?? 60,
  hops: summary.meta?.trace_hops ?? 2,
  threshold: summary.meta?.detection_threshold,
};

// Three decimals, as in the README and the paper. The small term keeps 0.4575 from rounding down.
export const rate = (x) => (typeof x === "number" ? (Math.round(x * 1000 + 1e-6) / 1000).toFixed(3) : "—");
const { new: NEW, old: OLD } = testA.versions;
const { new: NEW_B, old: OLD_B } = testB.versions;
const THRESHOLD = manifest.thresholds.new;

// Real and live cases are judged by the live run's threshold, synthetic samples by the synthetic run's.
export function thresholdFor(meta) {
  const live = meta?.kind === "real" || meta?.source === "etherscan-v2";
  return live ? THRESHOLD : SYNTH.threshold;
}

const moved = NEW.subsets.with_outflows.caught; // wallets with at least one outgoing transfer
const receiveOnly = [NEW, NEW_B].map((v) => v.subsets.receive_only.caught);
const wallets = testA.listed + testB.listed + testA.controls;

// The counts behind recall and precision on the unseen wallets. Test A unless the name says otherwise.
export const COUNTS = {
  wallets,
  traces: 2 * wallets, // both versions
  darklisted: testA.listed,
  caught: NEW.tp,
  missed: NEW.fn,
  neverSent: testA.listed - moved.n,
  sentButMissed: moved.n - moved.k,
  controls: testA.controls,
  falseAlarms: NEW.fp,
  flagged: NEW.tp + NEW.fp,
  precision: NEW.precision.rate,
  recall: NEW.recall.rate,
  recallRange: NEW.recall.wilson95,
  rarePrecision: NEW.precision_if_1_in_100.precision,
  // The most catches that any single rule is needed for.
  caughtWithoutBestRule: Math.min(...Object.values(NEW.without_rule).map((r) => r.caught.k)),
  sniffer: { listed: testB.listed, caught: NEW_B.tp, missed: NEW_B.fn, neverMoved: NEW_B.subsets.no_value_transfer.caught.n },
  receiveOnly: { n: receiveOnly.reduce((t, r) => t + r.n, 0), caught: receiveOnly.reduce((t, r) => t + r.k, 0) },
  threshold: THRESHOLD,
};

// The same counts beside those of the previous version, for the overview.
export const GAINS = {
  listed: { of: testA.listed, now: NEW.tp, before: OLD.tp, more: NEW.tp / OLD.tp - 1 },
  sniffer: { of: testB.listed, now: NEW_B.tp, before: OLD_B.tp, times: NEW_B.tp / OLD_B.tp },
  right: { of: NEW.tp + NEW.fp, k: NEW.tp, rate: NEW.precision.rate },
  passed: { of: testA.controls, k: NEW.tn, rate: NEW.tn / testA.controls },
};

const liveColumn = (a, b) => ({
  n: wallets,
  threshold: THRESHOLD,
  recall: rate(a.recall.rate),
  recallB: rate(b.recall.rate),
  recallWithOutflows: rate(a.subsets.with_outflows.caught.rate),
  recallWithOutflowsB: rate(b.subsets.with_outflows.caught.rate),
  precision: rate(a.precision.rate),
  precisionB: rate(b.precision.rate),
  fpr: rate(a.false_positive_rate.rate),
});

// ResultsTable keeps the synthetic run apart from the live ones.
export const RESULT_COLUMNS = [
  { key: "synth", title: "Synthetic", sub: `${SYNTH.n} simulated · threshold ${SYNTH.threshold}`,
    precision: rate(SYNTH.precision), recall: rate(SYNTH.recall), f1: rate(SYNTH.f1), fpr: rate(SYNTH.fp / (SYNTH.fp + SYNTH.tn)) },
  { key: "old", title: "Live, previous version", ...liveColumn(OLD, OLD_B) },
  { key: "new", title: "Live, current version", ...liveColumn(NEW, NEW_B) },
];

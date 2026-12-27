// Rule thresholds and score weights, FOR DISPLAY ONLY. The backend decides every finding and score;
// no results file exports these, so they are copied by hand. Each line names its source.
export const RULES = {
  fanoutWindowS: 900,          // backend/heuristics.py:21  FANOUT_WINDOW_S
  fanoutMinRecipients: 4,      // backend/heuristics.py:22  FANOUT_MIN_COUNTERPARTIES
  fanoutBaselineRatio: 3,      // backend/heuristics.py:32  FANOUT_BASELINE_RATIO
  fanoutMinHistory: 3,         // backend/heuristics.py:33  FANOUT_MIN_HISTORY
  fanoutMaxBursts: 2,          // backend/heuristics.py:37  FANOUT_MAX_BURSTS
  fanoutHighAt: 8,             // backend/heuristics.py:262 "high" if n >= 8
  maxConfidence: 0.95,         // backend/heuristics.py:263, :437 cap for fan-outs and peeling chains
  peelMinRatio: 0.8,           // backend/heuristics.py:23  PEEL_MIN_RATIO
  peelMaxRatio: 0.98,          // backend/heuristics.py:24  PEEL_MAX_RATIO
  peelMinSteps: 2,             // backend/heuristics.py:25  PEEL_MIN_STEPS
  peelHighAt: 3,               // backend/heuristics.py:437 "high" if len(chain) >= 3
  rapidWindowS: 600,           // backend/heuristics.py:26  RAPID_EXIT_WINDOW_S
  rapidMinShare: 0.5,          // backend/heuristics.py:45  RAPID_EXIT_MIN_SHARE
  rapidMaxRatio: 1.5,          // backend/heuristics.py:49  RAPID_EXIT_MAX_RATIO
  rapidFastS: 120,             // backend/heuristics.py:527 0.9 if delay <= 120
  rapidFastConfidence: 0.9,    // backend/heuristics.py:527
  rapidSlowConfidence: 0.75,   // backend/heuristics.py:527
  entityConfidence: 0.99,      // backend/heuristics.py:621
  sweepMinSenders: 3,          // backend/heuristics.py:60   SWEEP_MIN_SENDERS
  sweepMinShare: 0.95,         // backend/heuristics.py:61   SWEEP_MIN_SHARE
  sweepMaxRatio: 1.05,         // backend/heuristics.py:62   SWEEP_MAX_RATIO
  sweepConfidence: 0.99,       // backend/heuristics.py:571
  hubMinOut: 300,              // backend/heuristics.py:53  HUB_MIN_OUT_TRANSFERS
  hubConfidence: 0.3,          // backend/heuristics.py:54  HUB_CONFIDENCE
  collectorMinSenders: 10,     // backend/heuristics.py:631 COLLECTOR_MIN_SENDERS
  collectorMaxOutRatio: 0.05,  // backend/heuristics.py:632 COLLECTOR_MAX_OUT_RATIO
  pagesByHop: [5, 2, 1],       // backend/fetcher.py:98     PAGES_BY_HOP
  pageRows: 1000,              // backend/fetcher.py:375    page_size, per list
  fanoutByHop: [25, 10],       // backend/fetcher.py:100     FANOUT_BY_HOP
  hopWindowBlocks: 50400,      // backend/fetcher.py:48     HOP_WINDOW_BLOCKS
  timeBudgetS: 35,             // backend/fetcher.py:105     DEFAULT_TIME_BUDGET_S
  apiMaxNodes: 150,            // backend/api.py:49         TRACE_MAX_NODES
  hostedMaxHops: 2,            // backend/fetcher.py:94     HOSTED_MAX_HOPS
  localMaxHops: 4,             // backend/fetcher.py:93     MAX_HOPS
  thresholdMaxFpr: 0.1,        // backend/heuristics.py:89  tune-split limit when choosing RISK_THRESHOLD
};

// backend/heuristics.py:71 RISK_WEIGHTS
export const WEIGHTS = { critical: 0.4, high: 0.25, medium: 0.12, low: 0.05 };

export const RULE_NAMES = {
  FANOUT: "Fan-out",
  PEELING_CHAIN: "Peeling chain",
  RAPID_EXIT: "Rapid exit",
  COLLECT_SWEEP: "Collect and sweep",
  ENTITY_MATCH: "Entity match",
};

// backend/heuristics.py:96 LEAD_RULES
const LEAD_RULES = ["FANOUT", "PEELING_CHAIN", "RAPID_EXIT"];

// The findings that enter the score, in the order given. Repeats of one behaviour rule are one habit, so only the
// strongest counts, except rapid exits whose payment is part of a reported fan-out: a coordinated split.
export function countedFindings(findings) {
  const share = (f) => (WEIGHTS[f.severity] ?? 0) * f.confidence;
  const key = (e) => `${e.tx_hash}|${e.from}|${e.to}`;
  const split = new Set(findings.filter((f) => f.heuristic_id === "FANOUT").flatMap((f) => f.evidence.map(key)));
  const free = (f) => !LEAD_RULES.includes(f.heuristic_id)
    || (f.heuristic_id === "RAPID_EXIT" && f.evidence.some((e) => e.role === "seed_inflow" && split.has(key(e))));
  const strongest = new Map();
  for (const f of findings) {
    if (free(f)) continue;
    const best = strongest.get(f.heuristic_id);
    if (!best || share(f) > share(best)) strongest.set(f.heuristic_id, f);
  }
  return findings.filter((f) => free(f) || strongest.get(f.heuristic_id) === f);
}

// Same arithmetic as backend/heuristics.py compute_risk_score, used to explain a score, never to set one.
export function combineScore(findings) {
  const keep = countedFindings(findings).reduce((k, f) => k * (1 - (WEIGHTS[f.severity] ?? 0) * f.confidence), 1);
  return Math.max(0, Math.min(100, Math.round(100 * (1 - keep) + 1e-9)));
}

// What one finding would score with no other finding in the case.
export function pointsAlone({ severity, confidence }) {
  return Math.round(100 * (WEIGHTS[severity] ?? 0) * confidence + 1e-9);
}

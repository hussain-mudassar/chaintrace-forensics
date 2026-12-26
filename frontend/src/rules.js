// Rule thresholds and score weights, FOR DISPLAY ONLY. The backend decides every finding and score;
// no results file exports these, so they are copied by hand. Each line names its source.
export const RULES = {
  fanoutWindowS: 900,          // backend/heuristics.py:19  FANOUT_WINDOW_S
  fanoutMinRecipients: 4,      // backend/heuristics.py:20  FANOUT_MIN_COUNTERPARTIES
  fanoutBaselineRatio: 3,      // backend/heuristics.py:30  FANOUT_BASELINE_RATIO
  fanoutMinHistory: 3,         // backend/heuristics.py:31  FANOUT_MIN_HISTORY
  fanoutMaxBursts: 2,          // backend/heuristics.py:35  FANOUT_MAX_BURSTS
  fanoutHighAt: 8,             // backend/heuristics.py:220 "high" if n >= 8
  maxConfidence: 0.95,         // backend/heuristics.py:221, :302 cap for fan-outs and peeling chains
  peelMinRatio: 0.8,           // backend/heuristics.py:21  PEEL_MIN_RATIO
  peelMaxRatio: 0.98,          // backend/heuristics.py:22  PEEL_MAX_RATIO
  peelMinSteps: 2,             // backend/heuristics.py:23  PEEL_MIN_STEPS
  peelHighAt: 3,               // backend/heuristics.py:302 "high" if len(chain) >= 3
  rapidWindowS: 600,           // backend/heuristics.py:24  RAPID_EXIT_WINDOW_S
  rapidMinShare: 0.5,          // backend/heuristics.py:43  RAPID_EXIT_MIN_SHARE
  rapidMaxRatio: 1.5,          // backend/heuristics.py:47  RAPID_EXIT_MAX_RATIO
  rapidFastS: 120,             // backend/heuristics.py:369 0.9 if delay <= 120
  rapidFastConfidence: 0.9,    // backend/heuristics.py:369
  rapidSlowConfidence: 0.75,   // backend/heuristics.py:369
  entityConfidence: 0.99,      // backend/heuristics.py:419
  hubMinOut: 300,              // backend/heuristics.py:51  HUB_MIN_OUT_TRANSFERS
  hubConfidence: 0.3,          // backend/heuristics.py:52  HUB_CONFIDENCE
  collectorMinSenders: 10,     // backend/heuristics.py:429 COLLECTOR_MIN_SENDERS
  collectorMaxOutRatio: 0.05,  // backend/heuristics.py:430 COLLECTOR_MAX_OUT_RATIO
  pagesByHop: [5, 2, 1],       // backend/fetcher.py:76     PAGES_BY_HOP
  pageRows: 1000,              // backend/fetcher.py:270    page_size, per list
  fanoutByHop: [25, 10],       // backend/fetcher.py:78     FANOUT_BY_HOP
  hopWindowBlocks: 50400,      // backend/fetcher.py:28     HOP_WINDOW_BLOCKS
  timeBudgetS: 35,             // backend/fetcher.py:83     DEFAULT_TIME_BUDGET_S
  apiMaxNodes: 150,            // backend/api.py:48         TRACE_MAX_NODES
  hostedMaxHops: 2,            // backend/fetcher.py:72     HOSTED_MAX_HOPS
  localMaxHops: 4,             // backend/fetcher.py:71     MAX_HOPS
  thresholdMaxFpr: 0.1,        // backend/heuristics.py:71  tune-split limit when choosing RISK_THRESHOLD
};

// backend/heuristics.py:60 RISK_WEIGHTS
export const WEIGHTS = { critical: 0.4, high: 0.25, medium: 0.12, low: 0.05 };

export const RULE_NAMES = {
  FANOUT: "Fan-out",
  PEELING_CHAIN: "Peeling chain",
  RAPID_EXIT: "Rapid exit",
  ENTITY_MATCH: "Entity match",
};

// Same arithmetic as backend/heuristics.py compute_risk_score, used to explain a score, never to set one.
export function combineScore(findings) {
  const keep = findings.reduce((k, f) => k * (1 - (WEIGHTS[f.severity] ?? 0) * f.confidence), 1);
  return Math.max(0, Math.min(100, Math.round(100 * (1 - keep) + 1e-9)));
}

// What one finding would score with no other finding in the case.
export function pointsAlone(finding) {
  return combineScore([finding]);
}

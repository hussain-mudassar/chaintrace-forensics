// Rule thresholds and score weights, FOR DISPLAY ONLY. The backend decides every finding and score;
// no results file exports these, so they are copied by hand. Each line names its source.
export const RULES = {
  fanoutWindowS: 900,          // backend/heuristics.py  FANOUT_WINDOW_S
  fanoutMinRecipients: 4,      // backend/heuristics.py  FANOUT_MIN_COUNTERPARTIES
  fanoutBaselineRatio: 3,      // backend/heuristics.py  FANOUT_BASELINE_RATIO
  fanoutMinHistory: 3,         // backend/heuristics.py  FANOUT_MIN_HISTORY
  fanoutMaxBursts: 2,          // backend/heuristics.py  FANOUT_MAX_BURSTS
  fanoutHighAt: 8,             // backend/heuristics.py  detect_fan_out, "high" if n >= 8
  maxConfidence: 0.95,         // backend/heuristics.py  cap for fan-outs and peeling chains
  peelMinRatio: 0.8,           // backend/heuristics.py  PEEL_MIN_RATIO
  peelMaxRatio: 0.98,          // backend/heuristics.py  PEEL_MAX_RATIO
  peelMinSteps: 2,             // backend/heuristics.py  PEEL_MIN_STEPS
  peelHighAt: 3,               // backend/heuristics.py  detect_peeling_chain, "high" if len(chain) >= 3
  rapidWindowS: 600,           // backend/heuristics.py  RAPID_EXIT_WINDOW_S
  rapidMinShare: 0.5,          // backend/heuristics.py  RAPID_EXIT_MIN_SHARE
  rapidMaxRatio: 1.5,          // backend/heuristics.py  RAPID_EXIT_MAX_RATIO
  rapidFastS: 120,             // backend/heuristics.py  detect_rapid_exit, 0.9 if delay <= 120
  rapidFastConfidence: 0.9,    // backend/heuristics.py  detect_rapid_exit
  rapidSlowConfidence: 0.75,   // backend/heuristics.py  detect_rapid_exit
  entityConfidence: 0.99,      // backend/heuristics.py  detect_entity_matches
  collectConfidence: 0.99,     // backend/rule_split_sweep.py, rule_receive_only.py, wallet_profile.py
  dustEth: 0.001,              // backend/rule_split_sweep.py  DUST_ETH; same value in the other collecting rules
  campaignDays: 30,            // backend/rule_split_sweep.py  CAMPAIGN_S
  campaignShare: 0.75,         // backend/rule_split_sweep.py  CAMPAIGN_SHARE
  sweepMaxRatio: 1.05,         // backend/rule_split_sweep.py  MAX_OUT_RATIO
  sweepMinSenders: 3,          // backend/rule_split_sweep.py  SINGLE_MIN_SENDERS
  sweepMinShare: 0.95,         // backend/rule_split_sweep.py  SINGLE_MIN_SHARE
  splitMinSenders: 5,          // backend/rule_split_sweep.py  SPLIT_MIN_SENDERS
  splitMinShare: 0.9,          // backend/rule_split_sweep.py  SPLIT_MIN_SHARE
  splitMinRecipients: 2,       // backend/rule_split_sweep.py  detect_split_sweep, len(good) < 2
  firstPaymentShare: 0.5,      // backend/rule_split_sweep.py  FIRST_PAYMENT_SHARE
  maxRefundShare: 0.5,         // backend/rule_split_sweep.py  MAX_REFUND_SHARE
  serviceMinPayers: 50,        // backend/rule_service_destination.py  SERVICE_MIN_PAYERS
  serviceDays: 8,              // backend/rule_service_destination.py  SERVICE_WINDOW_S
  crowdMinSenders: 20,         // backend/rule_receive_only.py  CROWD_MIN_SENDERS
  crowdMinOneTime: 0.7,        // backend/rule_receive_only.py  CROWD_MIN_ONE_TIME
  crowdMaxPayouts: 0.2,        // backend/rule_receive_only.py  CROWD_MAX_PAYOUTS
  crowdDays: 7,                // backend/rule_receive_only.py  CROWD_WINDOW_S
  crowdMinTogether: 0.25,      // backend/rule_receive_only.py  CROWD_MIN_TOGETHER
  crowdMinEth: 1,              // backend/rule_receive_only.py  CROWD_MIN_ETH
  profileMinSenders: 2,        // backend/wallet_profile.py  MIN_SENDERS
  profileMinEth: 1,            // backend/wallet_profile.py  MIN_RECEIVED
  profileCampaignShare: 0.5,   // backend/wallet_profile.py  MIN_CAMPAIGN
  profileFullSenders: 20,      // backend/wallet_profile.py  FULL_SENDERS
  profileFullDays: 365,        // backend/wallet_profile.py  FULL_LIFE_DAYS
  profileFullRepeats: 5,       // backend/wallet_profile.py  FULL_PAYMENTS_PER_SENDER
  profileThreshold: 1,         // backend/wallet_profile.py  PROFILE_THRESHOLD
  hubMinOut: 300,              // backend/transfers.py  HUB_MIN_OUT_TRANSFERS
  hubConfidence: 0.3,          // backend/transfers.py  HUB_CONFIDENCE
  collectorMinSenders: 10,     // backend/heuristics.py  COLLECTOR_MIN_SENDERS
  collectorMaxOutRatio: 0.05,  // backend/heuristics.py  COLLECTOR_MAX_OUT_RATIO
  pagesByHop: [5, 2, 1],       // backend/fetcher.py  PAGES_BY_HOP
  pageRows: 1000,              // backend/fetcher.py  page_size, per list
  fanoutByHop: [25, 10],       // backend/fetcher.py  FANOUT_BY_HOP
  hopWindowBlocks: 50400,      // backend/fetcher.py  HOP_WINDOW_BLOCKS
  timeBudgetS: 35,             // backend/fetcher.py  DEFAULT_TIME_BUDGET_S
  apiMaxNodes: 150,            // backend/api.py  TRACE_MAX_NODES
  hostedMaxHops: 2,            // backend/fetcher.py  HOSTED_MAX_HOPS
  localMaxHops: 4,             // backend/fetcher.py  MAX_HOPS
  thresholdMaxFpr: 0.1,        // backend/heuristics.py  tune-split limit when choosing RISK_THRESHOLD
};

// backend/wallet_profile.py POINTS: the most each fact can add or take away.
export const PROFILE_POINTS = { senders: 13, round_amounts: 9, repeat_payers: -14, long_life: -12, contract_calls: -12, gone_in_a_day: -7 };

// backend/heuristics.py RISK_WEIGHTS
export const WEIGHTS = { critical: 0.4, high: 0.25, medium: 0.12, low: 0.05 };

export const RULE_NAMES = {
  FANOUT: "Fan-out",
  PEELING_CHAIN: "Peeling chain",
  RAPID_EXIT: "Rapid exit",
  COLLECT_SWEEP: "Collect and sweep",
  SPLIT_SWEEP: "Split sweep",
  CROWD_COLLECTOR: "Crowd collector",
  WALLET_PROFILE: "Wallet profile",
  ENTITY_MATCH: "Entity match",
};

// backend/heuristics.py LEAD_RULES
const LEAD_RULES = ["FANOUT", "PEELING_CHAIN", "RAPID_EXIT"];
// backend/heuristics.py COLLECTION_RULES: four views of one sign, a wallet that collects money from many people.
export const COLLECTION_RULES = ["COLLECT_SWEEP", "SPLIT_SWEEP", "CROWD_COLLECTOR", "WALLET_PROFILE"];

// The findings that enter the score, in the order given. Repeats of one behaviour rule are one habit, so only the
// strongest counts, except rapid exits whose payment is part of a reported fan-out: a coordinated split. The four
// collecting rules count once together.
export function countedFindings(findings) {
  const share = (f) => (WEIGHTS[f.severity] ?? 0) * f.confidence;
  const key = (e) => `${e.tx_hash}|${e.from}|${e.to}`;
  const split = new Set(findings.filter((f) => f.heuristic_id === "FANOUT").flatMap((f) => f.evidence.map(key)));
  const kind = (f) => (COLLECTION_RULES.includes(f.heuristic_id) ? "COLLECTION" : f.heuristic_id);
  const free = (f) => ![...LEAD_RULES, "COLLECTION"].includes(kind(f))
    || (f.heuristic_id === "RAPID_EXIT" && f.evidence.some((e) => e.role === "seed_inflow" && split.has(key(e))));
  const strongest = new Map();
  for (const f of findings) {
    if (free(f)) continue;
    const best = strongest.get(kind(f));
    if (!best || share(f) > share(best)) strongest.set(kind(f), f);
  }
  return findings.filter((f) => free(f) || strongest.get(kind(f)) === f);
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

// The evidence path: from a case report to the nodes and links that EvidencePath draws, plus the
// plain sentences that describe a finding or a verdict. Pure functions, no DOM: runs in plain Node.
//
// Links come from finding.evidence, never from graph.edges, because a live response can cap a cited
// transfer out of the graph. graph.edges is used only to join a cited address back to the traced
// wallet, and when it can't, the link is marked as a gap. Nothing is invented.
import { fmtAmount, humanDuration, plainDecimal, readableText } from "./format.js";
import { assetLabel } from "./sanitize.js";
import { RULES, RULE_NAMES } from "./rules.js";

export const PER_HOP_LIMIT = 10;

export const CATEGORY_NAMES = {
  mixer: "Mixer", bridge: "Bridge", cex: "Exchange", dex: "DEX router", darklist: "Darklisted",
};
const CATEGORY_NOUNS = {
  mixer: ["a mixer", "mixers"], bridge: ["a bridge", "bridges"], cex: ["an exchange", "exchanges"],
  darklist: ["a darklisted address", "darklisted addresses"],
};

// Hashes, wallets and links are only real for these cases; synthetic hashes merely look valid.
export function isOnChain(meta) {
  return meta?.kind === "real" || meta?.source === "etherscan-v2";
}

/** One transfer's identity. A hash alone can cover several transfers, so it is never enough. */
export function transferKey(e) {
  return `${e.tx_hash}|${e.from ?? e.source}|${e.to ?? e.target}|${e.asset}`;
}

/** Exact sum of decimal strings (token amounts overflow floats). */
export function sumDecimals(values) {
  const parts = values.map((v) => /^(\d+)(?:\.(\d+))?$/.exec(plainDecimal(v))).filter(Boolean);
  const scale = Math.max(0, ...parts.map((m) => (m[2] || "").length));
  const total = parts.reduce((t, m) => t + BigInt(m[1] + (m[2] || "").padEnd(scale, "0")), 0n);
  if (!scale) return total.toString();
  const s = total.toString().padStart(scale + 1, "0");
  return `${s.slice(0, -scale)}.${s.slice(-scale)}`.replace(/\.?0+$/, "");
}

/** Short label for a set of transfers: "15 ETH", "30 ETH in 2 transfers", "19 transfers of 19 assets". */
export function amountText(items) {
  const assets = [...new Set(items.map((e) => e.asset))];
  if (assets.length === 1) {
    const sum = `${fmtAmount(sumDecimals(items.map((e) => e.value)))} ${assetLabel(assets[0])}`;
    return items.length === 1 ? sum : `${sum} in ${items.length} transfers`;
  }
  return `${items.length} transfers of ${assets.length} assets`;
}

function totalsText(items) {
  const assets = [...new Set(items.map((e) => e.asset))];
  if (assets.length > 2) return `${assets.length} assets`;
  return assets.map((a) => `${fmtAmount(sumDecimals(items.filter((e) => e.asset === a).map((e) => e.value)))} ${assetLabel(a)}`)
    .join(" and ");
}

const firstTime = (items) => Math.min(...items.map((e) => e.timestamp));

/**
 * @returns {{root, onChain, nodes, links, groups, hiddenCited, notShown}}
 * node: {key, id, col, row, repeat, entity, splitOff, findings, subjectOf}   col 0 = traced wallet, -1 = paid in
 * link: {key, from, to, items, amount, amountShort, delayS, findings, joined, gap}   from/to are node keys
 * With a finding selected, its links show only the transfers that finding cites.
 */
export function buildPath(report, { finding = null, expanded = false } = {}) {
  const root = report.root;
  const byId = new Map(report.graph.nodes.map((n) => [n.id, n]));
  const hits = new Map(report.entity_hits.filter((h) => h.first_exit_tx).map((h) => [h.address, h]));
  const nodes = new Map();
  const links = new Map();

  const baseCol = (id, fallback) => {
    if (id === root) return 0;
    const hop = byId.get(id)?.hop;
    const col = Number.isInteger(hop) ? hop : fallback;
    return col <= 0 ? -1 : col; // hop 0 other than the traced wallet: it paid the wallet
  };
  const addNode = (id, col, repeat = false) => {
    const key = `${id}@${col}${repeat ? "r" : ""}`;
    if (!nodes.has(key)) {
      nodes.set(key, { key, id, col, repeat, entity: hits.get(id) || null, splitOff: false, findings: [], subjectOf: [] });
    }
    return key;
  };
  const addLink = (from, to, extra) => {
    const key = `${from}>${to}`;
    if (!links.has(key)) links.set(key, { key, from, to, items: [], findings: [], joined: false, gap: false, ...extra });
    return links.get(key);
  };

  addNode(root, 0);
  const seen = new Set();
  report.findings.forEach((f, i) => {
    f.evidence.forEach((e) => {
      const cf = baseCol(e.from, e.hop);
      const ct = baseCol(e.to, e.hop + 1);
      const from = addNode(e.from, cf);
      // Money that goes back to an address already on the path is drawn one column on, as a repeat.
      const to = ct === cf + 1 ? addNode(e.to, ct) : addNode(e.to, cf + 1, true);
      const link = addLink(from, to);
      const k = transferKey(e);
      if (!seen.has(k)) {
        seen.add(k);
        link.items.push(e);
      }
      if (!link.findings.includes(i)) link.findings.push(i);
      if (i === finding && e.role === "peel") nodes.get(to).splitOff = true;
      for (const n of [nodes.get(from), nodes.get(to)]) {
        if (!n.findings.includes(i)) n.findings.push(i);
        if (n.id === f.subject && !n.repeat && !n.subjectOf.includes(i)) n.subjectOf.push(i);
      }
    });
  });

  // Join every cited address back to the traced wallet through displayed transfers, or mark the gap.
  const out = new Map();
  for (const e of report.graph.edges) {
    if (!out.has(e.source)) out.set(e.source, []);
    out.get(e.source).push(e);
  }
  const prev = new Map([[root, null]]);
  const queue = [root];
  while (queue.length) {
    const a = queue.shift();
    for (const e of out.get(a) || []) {
      if (!prev.has(e.target)) {
        prev.set(e.target, a);
        queue.push(e.target);
      }
    }
  }
  const hasInbound = (key) => [...links.values()].some((l) => l.to === key);
  const asItems = (a, b) => (out.get(a) || []).filter((e) => e.target === b)
    .map((e) => ({ ...e, from: e.source, to: e.target }));
  for (const start of [...nodes.values()]) {
    if (start.col < 0) {
      // A funder: its cited transfer into the wallet is normally the link itself.
      if (![...links.values()].some((l) => l.from === start.key && l.to === `${root}@0`)) {
        const items = asItems(start.id, root);
        if (items.length) addLink(start.key, `${root}@0`, { items, joined: true });
      }
      continue;
    }
    let node = start;
    while (node.col > 0 && !hasInbound(node.key)) {
      const parent = prev.get(node.id);
      if (parent === undefined || baseCol(parent, node.col - 1) !== node.col - 1) {
        addLink(`${root}@0`, node.key, { gap: true });
        break;
      }
      const pk = addNode(parent, node.col - 1);
      addLink(pk, node.key, { items: asItems(parent, node.id), joined: true });
      node = nodes.get(pk);
    }
  }

  const hiddenCited = expanded ? {} : limitPerHop(nodes, links, finding);
  const all = [...links.values()];
  const chosen = new Set((report.findings[finding]?.evidence || []).map(transferKey));
  // Every transfer in the case that could have brought money to an address, drawn or not.
  const arrivedAt = new Map();
  for (const e of [...report.graph.edges.map((x) => ({ ...x, to: x.target })), ...report.findings.flatMap((f) => f.evidence)]) {
    if (!(Number(e.value) > 0) || e.is_error) continue;
    if (!arrivedAt.has(e.to)) arrivedAt.set(e.to, []);
    arrivedAt.get(e.to).push(e);
  }
  for (const l of all) {
    l.items.sort((a, b) => a.timestamp - b.timestamp || (a.tx_hash < b.tx_hash ? -1 : 1));
    const own = l.items.filter((e) => chosen.has(transferKey(e)));
    const items = own.length ? own : l.items;
    l.amount = items.length ? amountText(items) : "";
    l.amountShort = items.length > 1 ? `${items.length} transfers` : l.amount;
    l.delayS = null;
    const src = nodes.get(l.from);
    if (!l.gap && l.items.length && src.col > 0) {
      // Time since the same asset last arrived; unrelated assets say nothing about this money.
      const outAt = firstTime(items);
      const assets = new Set(items.filter((e) => e.timestamp === outAt).map((e) => e.asset));
      const arrivals = (arrivedAt.get(src.id) || []).filter((e) => assets.has(e.asset) && e.timestamp <= outAt).map((e) => e.timestamp);
      if (arrivals.length) l.delayS = outAt - Math.max(...arrivals);
    }
  }
  assignRows(nodes, all, `${root}@0`);

  const drawn = new Set([...nodes.values()].map((n) => n.id));
  const hiddenIds = new Set(Object.values(hiddenCited).flat());
  const byHop = new Map();
  for (const n of report.graph.nodes) {
    if (drawn.has(n.id) || hiddenIds.has(n.id)) continue;
    const hop = n.hop <= 0 ? 0 : n.hop;
    if (!byHop.has(hop)) byHop.set(hop, []);
    byHop.get(hop).push(n.id);
  }
  return {
    root,
    onChain: isOnChain(report.case),
    nodes: [...nodes.values()].sort((a, b) => a.col - b.col || a.row - b.row),
    links: all,
    groups: [...byHop.entries()].sort((a, b) => a[0] - b[0]).map(([hop, ids]) => ({ hop, ids })),
    hiddenCited: Object.fromEntries(Object.entries(hiddenCited).map(([c, ids]) => [c, ids.length])),
    // A capped response holds only part of what the findings cite, so "not cited" can't be claimed.
    capped: report.findings.some((f) => f.evidence_total > f.evidence.length) || (report.case?.total_findings ?? 0) > report.findings.length,
    notShown: Math.max(0, (report.case?.total_nodes_traced ?? 0) - report.graph.nodes.length),
  };
}

// Keep at most PER_HOP_LIMIT addresses per column: the selected finding's first, then those the money
// moved on from, then the earliest. Returns {col: [hidden ids]}.
function limitPerHop(nodes, links, finding) {
  const hidden = {};
  const cols = [...new Set([...nodes.values()].map((n) => n.col))].filter((c) => c !== 0).sort((a, b) => a - b);
  const time = (n) => {
    const ls = [...links.values()].filter((l) => l.to === n.key || (n.col < 0 && l.from === n.key));
    return Math.min(Infinity, ...ls.flatMap((l) => l.items.map((e) => e.timestamp)));
  };
  for (const col of cols) {
    const inCol = [...nodes.values()].filter((n) => n.col === col);
    const reachable = inCol.filter((n) => col < 0
      || [...links.values()].some((l) => l.to === n.key && nodes.has(l.from)));
    const rank = (n) => (finding !== null && n.findings.includes(finding) ? 0
      : [...links.values()].some((l) => l.from === n.key) ? 1 : 2);
    const keep = new Set([...reachable].sort((a, b) => rank(a) - rank(b) || time(a) - time(b)
      || (a.key < b.key ? -1 : 1)).slice(0, PER_HOP_LIMIT).map((n) => n.key));
    for (const n of inCol) {
      if (keep.has(n.key)) continue;
      nodes.delete(n.key);
      (hidden[col] ||= []).push(n.id);
    }
  }
  for (const l of [...links.values()]) if (!nodes.has(l.from) || !nodes.has(l.to)) links.delete(l.key);
  return hidden;
}

// Rows: branches in time order; a single branch stays on its parent's row; branches that meet at one
// address sit together and that address takes the middle of them.
function assignRows(nodes, links, rootKey) {
  const into = new Map();
  for (const l of links) into.set(l.to, [...(into.get(l.to) || []), l]);
  const forward = (key) => links.filter((l) => l.from === key && l.to !== rootKey);
  const isMerge = (key) => (into.get(key) || []).length > 1;
  const at = (l) => (l.items.length ? firstTime(l.items) : Infinity);
  const startOf = (l) => (l.gap ? Math.min(Infinity, ...forward(l.to).map(at)) : at(l));
  const place = (key, cursor) => {
    const node = nodes.get(key);
    if (node.row !== undefined) return;
    node.row = -1; // guards against revisiting while placing children
    const own = forward(key).filter((l) => !isMerge(l.to) && nodes.get(l.to).row === undefined);
    const mergeOf = (l) => forward(l.to).map((x) => x.to).find(isMerge) || l.to;
    const groupStart = new Map();
    for (const l of own) groupStart.set(mergeOf(l), Math.min(groupStart.get(mergeOf(l)) ?? Infinity, startOf(l)));
    own.sort((a, b) => {
      const ga = mergeOf(a), gb = mergeOf(b);
      if (ga !== gb) return groupStart.get(ga) - groupStart.get(gb) || (ga < gb ? -1 : 1);
      return startOf(a) - startOf(b) || (a.key < b.key ? -1 : 1);
    });
    own.forEach((l) => place(l.to, cursor));
    const rows = own.map((l) => nodes.get(l.to).row);
    node.row = rows.length ? (rows[0] + rows[rows.length - 1]) / 2 : cursor.next++;
  };
  const cursor = { next: 0 };
  place(rootKey, cursor);
  const rest = () => [...nodes.values()].filter((n) => n.row === undefined && n.col > 0)
    .sort((a, b) => a.col - b.col || (a.key < b.key ? -1 : 1));
  for (let n = rest()[0]; n; n = rest()[0]) {
    const src = (into.get(n.key) || []).map((l) => nodes.get(l.from).row).filter((r) => r !== undefined);
    if (!src.length) { place(n.key, cursor); continue; }
    const mid = (Math.min(...src) + Math.max(...src)) / 2;
    const leaves = Math.max(1, forward(n.key).filter((l) => !isMerge(l.to)).length);
    place(n.key, { next: mid - (leaves - 1) / 2 });
  }
  const funders = [...nodes.values()].filter((n) => n.col < 0);
  const rootRow = nodes.get(rootKey).row;
  funders.forEach((n, i) => { n.row = rootRow + i - (funders.length - 1) / 2; });
  // Never let two addresses in one column share a row.
  for (const col of new Set([...nodes.values()].map((n) => n.col))) {
    const list = [...nodes.values()].filter((n) => n.col === col).sort((a, b) => a.row - b.row || (a.key < b.key ? -1 : 1));
    list.forEach((n, i) => { if (i && n.row < list[i - 1].row + 1) n.row = list[i - 1].row + 1; });
  }
  const top = Math.min(...[...nodes.values()].map((n) => n.row));
  for (const n of nodes.values()) n.row -= top;
}

/** The words after "+7 other addresses". A hop is where an address was first seen, not proof that money got there. */
export function groupWords(hop) {
  return hop === 0 ? "that paid in" : `seen at hop ${hop}`;
}

/**
 * Everything one finding marks: the links it cites, its nodes and its exact transfers. `joins` are the uncited
 * links that lead back to the traced wallet; they are drawn dark but never get the marker.
 */
export function marksFor(path, report, index) {
  const marks = { links: new Set(), joins: new Set(), nodes: new Set(), keys: new Set() };
  const f = index === null || index === undefined ? null : report.findings[index];
  if (!f) return marks;
  f.evidence.forEach((e) => marks.keys.add(transferKey(e)));
  const rootKey = `${path.root}@0`;
  const cited = path.links.filter((l) => l.findings.includes(index));
  const queue = [...cited];
  while (queue.length) {
    const l = queue.shift();
    if (marks.links.has(l.key) || marks.joins.has(l.key)) continue;
    (l.findings.includes(index) ? marks.links : marks.joins).add(l.key);
    marks.nodes.add(l.from);
    marks.nodes.add(l.to);
    const from = path.nodes.find((n) => n.key === l.from);
    if (l.from === rootKey || from.col < 0) continue;
    const inbound = path.links.filter((x) => x.to === l.from);
    if (!inbound.some((x) => x.findings.includes(index))) queue.push(...inbound.slice(0, 1));
  }
  return marks;
}

// ---- Sentences ------------------------------------------------------------------------------------

const plural = (n, one, many) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;

/** Index of the quickest rapid exit in a report, or null. */
export function quickestExit(report) {
  let best = null;
  report.findings.forEach((f, i) => {
    if (f.heuristic_id !== "RAPID_EXIT") return;
    const s = exitDelay(f);
    if (s !== null && (best === null || s < best.s)) best = { i, s };
  });
  return best ? best.i : null;
}

// Same definition as the detector: the shortest gap between a cited arrival and the next cited exit.
export function exitDelay(f) {
  const exits = f.evidence.filter((e) => e.role === "exit");
  const gaps = f.evidence.filter((e) => e.role === "seed_inflow").map((i) => {
    const next = exits.filter((e) => e.asset === i.asset && e.timestamp >= i.timestamp && e.tx_hash !== i.tx_hash)
      .map((e) => e.timestamp);
    return next.length ? Math.min(...next) - i.timestamp : Infinity;
  });
  const s = Math.min(Infinity, ...gaps);
  return Number.isFinite(s) ? s : null;
}

/**
 * A finding in words: {rule, address, summary, durationS}. Facts are read from the cited transfers; when
 * the evidence list was capped, the backend's own sentence is used instead so no count is wrong.
 */
export function describeFinding(f, report) {
  const rule = RULE_NAMES[f.heuristic_id] || String(f.heuristic_id);
  const base = { rule, address: f.subject || null, summary: readableText(f.description), durationS: null };
  if (f.evidence_total > f.evidence.length) return base;
  const role = (r) => f.evidence.filter((e) => e.role === r);
  if (f.heuristic_id === "RAPID_EXIT") {
    const s = exitDelay(f);
    if (s === null) return base;
    const inOut = `${totalsText(role("seed_inflow"))} in, ${totalsText(role("exit"))} out`;
    return { ...base, durationS: s, summary: role("exit").length === 1 ? `${inOut} after ${humanDuration(s)}`
      : `${inOut}. The first of it left ${humanDuration(s)} after money arrived` };
  }
  if (f.heuristic_id === "FANOUT" && !/ bursts? to /.test(f.description)) {
    const items = role("split_out");
    const span = Math.max(...items.map((e) => e.timestamp)) - firstTime(items);
    return { ...base, durationS: span, summary: `${totalsText(items)} split between ${plural(new Set(items.map((e) => e.to)).size, "address", "addresses")} in ${humanDuration(span)}` };
  }
  if (f.heuristic_id === "PEELING_CHAIN") {
    const steps = role("forward").length;
    return { ...base, summary: `${steps === 1 ? "One step: most of the money moved on" : `${steps} steps: most of the money moved on each time`}, ${totalsText(role("peel"))} split off`
      + (f.continues_beyond_depth ? ". It may continue past the last hop of this trace" : "") };
  }
  if (f.heuristic_id === "ENTITY_MATCH") {
    const hit = report?.entity_hits.find((h) => h.address === f.subject);
    if (!hit) return base;
    const noun = CATEGORY_NOUNS[hit.category]?.[0] || "a known address";
    const s = hit.time_from_seed_s;
    return { ...base, durationS: s, summary: `${f.evidence.some((e) => e.from === report.root) ? "This wallet" : "An address on the trail"} paid ${noun}, listed as “${hit.label}”`
      + (typeof s === "number" ? `, ${humanDuration(s)} after the wallet’s first transfer out` : "") };
  }
  return base;
}

/**
 * The verdict: {flagged, headline, detail, rule}. One plain sentence about the leading kind of finding, and that
 * kind's rule ID. It says who paid whom, never whose money it was: an address on the trail may hold other people's.
 */
export function verdict(report, threshold) {
  const flagged = report.risk_score >= threshold;
  const fs = report.findings;
  if (!fs.length) {
    const sent = report.summary?.unique_recipients;
    return sent === 0
      ? { flagged, headline: "This wallet has no outgoing transfers in the data we read.", detail: "There is no path to follow. This is not a clean bill of health." }
      : { flagged, headline: "No outgoing laundering pattern found.", detail: "This is not a clean bill of health." };
  }
  const count = report.case?.total_findings > fs.length ? null : (id) => fs.filter((f) => f.heuristic_id === id).length;
  const some = (id) => fs.some((f) => f.heuristic_id === id);
  const n = (id, one, many) => (count ? plural(count(id), one, many) : `At least ${plural(fs.filter((f) => f.heuristic_id === id).length, one, many)}`);
  const rule = ["ENTITY_MATCH", "RAPID_EXIT", "PEELING_CHAIN", "FANOUT"].find(some) || fs[0].heuristic_id;
  const same = fs.filter((f) => f.heuristic_id === rule);
  let lead;
  if (rule === "ENTITY_MATCH") {
    const wordsFor = (list) => {
      const hits = report.entity_hits.filter((h) => list.some((f) => f.subject === h.address));
      return ["darklist", "mixer", "bridge", "cex"].filter((c) => hits.some((h) => h.category === c)).map((c) => {
        const k = hits.filter((h) => h.category === c).length;
        return k === 1 ? CATEGORY_NOUNS[c][0] : `${k} ${CATEGORY_NOUNS[c][1]}`;
      }).join(" and ") || "a known address";
    };
    const direct = same.filter((f) => f.evidence.some((e) => e.from === report.root));
    const later = same.filter((f) => !direct.includes(f));
    const payers = new Set(later.flatMap((f) => f.evidence.map((e) => e.from))).size;
    const who = payers > 1 ? "addresses" : "an address";
    const first = wordsFor(direct), then = wordsFor(later);
    lead = !later.length ? `This wallet paid ${first}.`
      : !direct.length ? `${who[0].toUpperCase()}${who.slice(1)} on this trail paid ${then}.`
        : `This wallet paid ${first}, and ${who} on its trail paid ${then === first && !/\d/.test(then) ? "another" : then}.`;
  } else if (rule === "RAPID_EXIT") {
    lead = `${n(rule, "address", "addresses")} paid by this wallet sent at least half of it on within ${RULES.rapidWindowS / 60} minutes.`;
  } else if (rule === "PEELING_CHAIN") {
    lead = same.every((f) => f.evidence.filter((e) => e.role === "forward").length === 1)
      ? "One address passed most of its money on and split off some of the rest. One step is not yet a chain."
      : "Most of the money moved on in a chain, with some split off at each step.";
  } else if (rule === "FANOUT") {
    lead = same.some((f) => f.subject === report.root) ? "This wallet split money between several addresses in a short burst."
      : "One address in this trace paid several others in a short burst.";
  } else {
    lead = "";
  }
  return flagged
    ? { flagged, rule, headline: `Flagged. ${lead}`.trim(), detail: "" }
    : { flagged, rule, headline: `Not flagged, but worth checking. ${lead}`.trim(), detail: "The findings below are leads to check, not a verdict." };
}

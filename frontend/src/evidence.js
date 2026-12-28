// The evidence path: from a case report to the nodes and links that EvidencePath draws, plus the
// plain sentences that describe a finding or a verdict. Pure functions, no DOM: runs in plain Node.
//
// Links come from finding.evidence, never from graph.edges, because a live response can cap a cited
// transfer out of the graph. graph.edges is used only to join a cited address back to the traced
// wallet, and when it can't, the link is marked as a gap. Nothing is invented.
import { fmtAmount, humanDuration, plainDecimal, readableText } from "./format.js";
import { assetLabel, textUnits } from "./sanitize.js";
import { COLLECTION_RULES, RULES, RULE_NAMES } from "./rules.js";

export const PER_HOP_LIMIT = 10;

export const CATEGORY_NAMES = {
  mixer: "Mixer", bridge: "Bridge", cex: "Exchange", dex: "DEX router", darklist: "Darklisted",
};
const CATEGORY_NOUNS = {
  mixer: ["a mixer", "mixer addresses"], bridge: ["a bridge", "bridge addresses"], cex: ["an exchange", "exchange addresses"],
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

/**
 * What a line may say, longest first. The last one always fits. A token's contract is never cut: without it a
 * token named "ETH" would read as real ETH.
 */
function amountChoices(items) {
  const n = plural(items.length, "transfer", "transfers");
  if (new Set(items.map((e) => e.asset)).size > 1) return [n];
  const { asset } = items[0];
  const value = fmtAmount(sumDecimals(items.map((e) => e.value)));
  const cut = asset.lastIndexOf(":");
  const contract = cut > 0 && cut < asset.length - 1 ? assetLabel(asset).split("·").pop() : null;
  return [amountText(items), ...(items.length === 1 && contract ? [`${value} of ${contract}`] : []), n];
}

/** The first choice that fits in `chars` characters. */
export function fitAmount(link, chars) {
  return link.amounts.find((t) => textUnits(t) <= chars) || link.amounts[link.amounts.length - 1];
}

function totalsText(items) {
  const assets = [...new Set(items.map((e) => e.asset))];
  if (assets.length > 2) return `${assets.length} assets`;
  return assets.map((a) => `${fmtAmount(sumDecimals(items.filter((e) => e.asset === a).map((e) => e.value)))} ${assetLabel(a)}`)
    .join(" and ");
}

const firstTime = (items) => Math.min(...items.map((e) => e.timestamp));

/**
 * @returns {{root, onChain, nodes, links, groups, hiddenCited, reached, capped, cut, notShown}}
 * node: {key, id, col, row, repeat, funder, note, entity, splitOff, findings, subjectOf}   col 0 = traced wallet, -1 = paid in
 * link: {key, from, to, items, amount, amounts, delayS, findings, joined, gap}   from/to are node keys
 * cut: {kept, total} when the data holds only part of the traced transfers, otherwise null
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
  const isFunder = (id) => id !== root && baseCol(id, 1) < 0;
  const addNode = (id, col, repeat = false, tag = "") => {
    const key = `${id}@${col}${repeat ? "r" : ""}${tag}`;
    if (!nodes.has(key)) {
      nodes.set(key, { key, id, col, repeat, funder: isFunder(id), loose: false, note: null, entity: hits.get(id) || null, splitOff: false, findings: [], subjectOf: [] });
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
      const ct = baseCol(e.to, e.hop + 1);
      let cf = e.role === "collected" ? -1 : baseCol(e.from, e.hop); // a payer, even if money later reached it too
      // The first column holds payments into the traced wallet. What the same payer sent to anyone else is
      // drawn from a second stop for that payer, one column before the recipient.
      const aside = cf < 0 && e.to !== root;
      if (aside) cf = Math.max(0, ct - 1);
      const from = addNode(e.from, cf, aside);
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
        if (n.id === f.subject && (!n.repeat || n.funder) && !n.subjectOf.includes(i)) n.subjectOf.push(i);
      }
    });
  });

  // Join every cited address back to the traced wallet through displayed payments, or mark the gap. An address
  // at hop N was first paid by one at hop N - 1, so only such a payer counts, and only a payment above zero.
  const into = new Map();
  for (const e of report.graph.edges) {
    if (e.source === e.target || e.is_error || !(Number(e.value) > 0)) continue;
    if (!into.has(e.target)) into.set(e.target, []);
    into.get(e.target).push(e);
  }
  const parents = new Map();
  const parentOf = (id) => {
    if (parents.has(id)) return parents.get(id);
    const col = baseCol(id, 0);
    const from = [...(into.get(id) || [])].sort((a, b) => a.timestamp - b.timestamp || (a.source < b.source ? -1 : 1))
      .map((e) => e.source).filter((p) => baseCol(p, -2) === col - 1);
    parents.set(id, from.find((p) => p === root || parentOf(p) !== null) ?? null);
    return parents.get(id);
  };
  const hasInbound = (key) => [...links.values()].some((l) => l.to === key);
  const asItems = (a, b) => (into.get(b) || []).filter((e) => e.source === a).map((e) => ({ ...e, from: e.source, to: e.target }));
  const unlinked = new Set();
  for (const start of [...nodes.values()]) {
    let node = start;
    while (node.col > 0 && !(node.repeat && node.funder) && !hasInbound(node.key)) {
      const parent = parentOf(node.id);
      if (parent === null || baseCol(node.id, 0) !== node.col) {
        unlinked.add(node.key);
        break;
      }
      const pk = addNode(parent, node.col - 1);
      addLink(pk, node.key, { items: asItems(parent, node.id), joined: true });
      node = nodes.get(pk);
    }
  }

  // Stops the money reaches from the traced wallet along recorded payments. Someone else who paid such a stop is
  // only another payer. Anything that hangs on an unlinked address gets a gap.
  const reached = new Set([`${root}@0`]);
  for (let size = 0; size !== reached.size;) {
    size = reached.size;
    for (const l of links.values()) if (reached.has(l.from)) reached.add(l.to);
  }
  for (const key of unlinked) {
    const out = [...links.values()].filter((l) => l.from === key);
    if (out.length && out.every((l) => reached.has(l.to)) && !nodes.get(key).subjectOf.length) nodes.get(key).loose = true;
    else addLink(`${root}@0`, key, { gap: true });
  }

  // Lines may meet at one address only when each payer has that single line; otherwise two rows of amounts would
  // share one line. The payers after the first get their own copy of the address.
  for (const n of [...nodes.values()]) {
    const inn = [...links.values()].filter((l) => l.to === n.key);
    if (n.key === `${root}@0` || inn.length < 2) continue;
    if (inn.every((l) => [...links.values()].filter((x) => x.from === l.from).length === 1)) continue;
    const first = (l) => (l.findings.includes(finding) ? 0 : 1);
    inn.sort((a, b) => first(a) - first(b) || firstTime(a.items) - firstTime(b.items) || (a.key < b.key ? -1 : 1));
    for (const l of inn.slice(1)) {
      const copy = nodes.get(addNode(n.id, n.col, true, `:${l.from}`));
      copy.findings = [...l.findings];
      copy.splitOff = n.splitOff;
      links.delete(l.key);
      l.to = copy.key;
      l.key = `${l.from}>${copy.key}`;
      links.set(l.key, l);
    }
  }

  const hiddenCited = expanded ? {} : limitPerHop(nodes, links, finding);
  const all = [...links.values()];
  const chosen = new Set((report.findings[finding]?.evidence || []).map(transferKey));
  // Every transfer in the case that could have brought money to an address, drawn or not.
  const arrivedAt = new Map();
  for (const e of [...report.graph.edges.map((x) => ({ ...x, to: x.target })), ...report.findings.flatMap((f) => f.evidence)]) {
    if (!(Number(e.value) > 0) || e.is_error || (e.source ?? e.from) === e.to) continue;
    if (!arrivedAt.has(e.to)) arrivedAt.set(e.to, []);
    arrivedAt.get(e.to).push(e);
  }
  const kept = report.graph.edges.length;
  const traced = report.case?.total_edges_traced ?? kept;
  const cut = traced > kept ? { kept, total: traced } : null;
  for (const l of all) {
    l.items.sort((a, b) => a.timestamp - b.timestamp || (a.tx_hash < b.tx_hash ? -1 : 1));
    const own = l.items.filter((e) => chosen.has(transferKey(e)));
    const items = own.length ? own : l.items;
    l.amount = items.length ? amountText(items) : "";
    l.amounts = items.length ? amountChoices(items) : [];
    l.delayS = null;
    const src = nodes.get(l.from);
    if (l.gap || !items.length || src.col <= 0) continue;
    // Time since the same asset last arrived; unrelated assets say nothing about this money. It is given only when
    // that arrival is on a line into this address, and from partial data only when a finding cites it.
    const outAt = firstTime(items);
    const assets = new Set(items.filter((e) => e.timestamp === outAt).map((e) => e.asset));
    const arrivals = (arrivedAt.get(src.id) || []).filter((e) => assets.has(e.asset) && e.timestamp <= outAt);
    const at = Math.max(...arrivals.map((e) => e.timestamp));
    const citedKeys = cut && new Set(l.findings.flatMap((i) => report.findings[i].evidence.map(transferKey)));
    const drawn = arrivals.some((e) => e.timestamp === at && (!cut || citedKeys.has(transferKey(e)))
      && all.some((x) => x.to === l.from && x.items.some((y) => transferKey(y) === transferKey(e))));
    if (drawn) l.delayS = outAt - at;
  }
  assignRows(nodes, all, `${root}@0`);

  const drawn = new Set([...nodes.values()].map((n) => n.id));
  // A stop that repeats an address says what it is a copy of.
  const own = new Set([...nodes.values()].filter((n) => !n.repeat).map((n) => n.id));
  for (const n of nodes.values()) {
    if (n.repeat) n.note = n.id === root ? "traced wallet" : n.funder ? "paid in" : own.has(n.id) ? "also on this path" : `seen at hop ${baseCol(n.id, n.col)}`;
    else if (n.loose && !n.entity) n.note = "another payer";
  }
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
    // One address can be left out at several stops, or be drawn elsewhere, so stops and addresses differ.
    hiddenCited: { stops: hiddenIds.size, addresses: [...hiddenIds].filter((id) => ![...nodes.values()].some((n) => n.id === id)).length },
    reached,
    // A capped response holds only part of what the findings cite, so "not cited" can't be claimed.
    capped: report.findings.some((f) => f.evidence_total > f.evidence.length) || (report.case?.total_findings ?? 0) > report.findings.length,
    cut,
    notShown: Math.max(0, (report.case?.total_nodes_traced ?? 0) - report.graph.nodes.length),
  };
}

// Keep at most PER_HOP_LIMIT addresses per column: the way to the selected finding first, then its other addresses,
// then those the money moved on from, then the earliest. Returns {col: [hidden ids]}.
function limitPerHop(nodes, links, finding) {
  const hidden = {};
  // Every address the money passed on its way to something the selected finding cites.
  const way = new Set();
  const queue = finding === null ? [] : [...links.values()].filter((l) => l.findings.includes(finding)).map((l) => l.from);
  while (queue.length) {
    const key = queue.pop();
    if (way.has(key)) continue;
    way.add(key);
    queue.push(...[...links.values()].filter((l) => l.to === key).map((l) => l.from));
  }
  const cols = [...new Set([...nodes.values()].map((n) => n.col))].sort((a, b) => a - b);
  const time = (n) => {
    const ls = [...links.values()].filter((l) => l.to === n.key || (n.col < 0 && l.from === n.key));
    return Math.min(Infinity, ...ls.flatMap((l) => l.items.map((e) => e.timestamp)));
  };
  for (const col of cols) {
    const inCol = [...nodes.values()].filter((n) => n.col === col && (col !== 0 || n.repeat));
    const reachable = inCol.filter((n) => col < 0 || n.loose || (n.repeat && n.funder)
      || [...links.values()].some((l) => l.to === n.key && nodes.has(l.from)));
    const rank = (n) => (way.has(n.key) ? 0 : finding !== null && n.findings.includes(finding) ? 1
      : [...links.values()].some((l) => l.from === n.key) ? 2 : 3);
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
  const rest = () => [...nodes.values()].filter((n) => n.row === undefined && n.col >= 0)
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
 * A finding in words: {rule, address, summary, durationS, durationOf}. Facts are read from the cited transfers; when
 * the evidence list was capped, the backend's own sentence is used instead so no count is wrong.
 */
export function describeFinding(f, report) {
  const rule = RULE_NAMES[f.heuristic_id] || String(f.heuristic_id);
  const base = { rule, address: f.subject || null, summary: readableText(f.description), durationS: null };
  if (f.heuristic_id === "COLLECT_SWEEP") { // its sentence has the full totals, also when the evidence was capped
    const m = /collected ([\d.]+) ETH from (\d+) senders(?:, most of it within \d+ days,)? and sent ([\d.]+) ETH/.exec(f.description);
    const service = /Lowered to a weak lead/.test(f.description) ? ". That address looks like a busy service, such as an exchange, so this counts for little" : "";
    return m ? { ...base, summary: `${fmtAmount(m[1])} ETH came in from ${plural(Number(m[2]), "sender", "senders")}, ${fmtAmount(m[3])} ETH went on to one address${service}` } : base;
  }
  if (f.heuristic_id === "SPLIT_SWEEP") {
    const m = /collected ([\d.]+) ETH from (\d+) senders.* sent ([\d.]+) ETH in \d+ transfer\(s\) to (\d+) addresses/.exec(f.description);
    return m ? { ...base, summary: `${fmtAmount(m[1])} ETH came in from ${plural(Number(m[2]), "sender", "senders")}, ${fmtAmount(m[3])} ETH went on to ${m[4]} addresses` } : base;
  }
  if (f.heuristic_id === "CROWD_COLLECTOR") {
    const m = /was paid ([\d.]+) ETH by (\d+) senders, (\d+) of them only once and (\d+) of them within (\d+) days, and made (\d+) payment/.exec(f.description);
    return m ? { ...base, summary: `${m[2]} addresses paid it ${fmtAmount(m[1])} ETH, ${m[3]} of them only once and ${m[4]} of them within ${m[5]} days. It made ${plural(Number(m[6]), "payment", "payments")} out` } : base;
  }
  if (f.heuristic_id === "WALLET_PROFILE") {
    const m = /: ([\d.]+) points, and (\d+) or more is a warning\. Added points: (.*)\. Removed points: (.*)\. This is a pattern/.exec(f.description);
    return m ? { ...base, summary: `Its own history adds up to ${m[1]} points, and ${m[2]} or more is a warning. Added: ${m[3]}. Taken off: ${m[4]}` } : base;
  }
  if (f.evidence_total > f.evidence.length) return base;
  // The detector lowers findings about hubs and says so at the end of its own sentence.
  const busy = /high-volume address/.test(f.description) ? ". It is a very busy address, so this counts for little" : "";
  const role = (r) => f.evidence.filter((e) => e.role === r);
  if (f.heuristic_id === "RAPID_EXIT") {
    const s = exitDelay(f);
    if (s === null) return base;
    const inOut = `${totalsText(role("seed_inflow"))} in, ${totalsText(role("exit"))} out`;
    return { ...base, durationS: s, durationOf: "Time between in and out", summary: (role("exit").length === 1 ? `${inOut} after ${humanDuration(s)}`
      : `${inOut}. The first of it left ${humanDuration(s)} after money arrived`) + busy };
  }
  if (f.heuristic_id === "FANOUT" && !/ bursts? to /.test(f.description)) {
    const items = role("split_out");
    const span = Math.max(...items.map((e) => e.timestamp)) - firstTime(items);
    return { ...base, durationS: span, durationOf: "Time from first to last payment", summary: `${totalsText(items)} split between ${plural(new Set(items.map((e) => e.to)).size, "address", "addresses")} in ${humanDuration(span)}${busy}` };
  }
  if (f.heuristic_id === "PEELING_CHAIN") {
    const steps = role("forward").length;
    return { ...base, summary: `${steps === 1 ? "One step: most of the money moved on" : `${steps} steps: most of the money moved on each time`}, ${totalsText(role("peel"))} split off`
      + (f.continues_beyond_depth ? ". It may continue past the last hop of this trace" : "") + busy };
  }
  if (f.heuristic_id === "ENTITY_MATCH") {
    const hit = report?.entity_hits.find((h) => h.address === f.subject);
    if (!hit) return base;
    const noun = CATEGORY_NOUNS[hit.category]?.[0] || "a known address";
    const s = hit.time_from_seed_s; // up to the first payment by anyone, so the sentence names that payer
    const start = Math.min(...f.evidence.map((e) => e.timestamp));
    const own = f.evidence.filter((e) => e.from === report.root);
    const byWallet = own.some((e) => e.timestamp === start);
    return { ...base, durationS: s, durationOf: "Time since the wallet’s first transfer out", summary: `${byWallet ? "This wallet" : "An address on the trail"} paid ${noun}, listed as “${hit.label}”`
      + (typeof s === "number" ? `, ${humanDuration(s)} after the wallet’s first transfer out` : "")
      + (own.length && !byWallet ? ". This wallet paid it later" : "") };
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
  // A sweep into a busy service is only a weak lead, so any other finding speaks first.
  const strong = (id) => fs.some((f) => f.heuristic_id === id && f.severity !== "low");
  const rule = COLLECTION_RULES.find(strong) && !some("ENTITY_MATCH") ? COLLECTION_RULES.find(strong)
    : ["ENTITY_MATCH", "RAPID_EXIT", "PEELING_CHAIN", "FANOUT", "COLLECT_SWEEP"].find(some) || fs[0].heuristic_id;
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
  } else if (rule === "COLLECT_SWEEP") {
    lead = "This wallet collected ETH from several senders and sent nearly all of it to one address.";
  } else if (rule === "SPLIT_SWEEP") {
    lead = "This wallet collected ETH from several senders and split nearly all of it between a few addresses.";
  } else if (rule === "CROWD_COLLECTOR") {
    lead = "Many addresses paid this wallet, most of them once, and it paid out only rarely.";
  } else if (rule === "WALLET_PROFILE") {
    lead = "This wallet’s own history looks like a wallet that collects money from victims.";
  } else if (rule === "RAPID_EXIT") {
    lead = `${n(rule, "address", "addresses")} paid by this wallet sent at least half of the money on within ${RULES.rapidWindowS / 60} minutes.`;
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
    ? { flagged, rule, headline: `Flagged. ${lead}`.trim(),
      detail: COLLECTION_RULES.includes(rule) ? "A fundraiser, a group purchase or a new shop can look the same, so check who paid it." : "" }
    : { flagged, rule, headline: `Not flagged, but worth checking. ${lead}`.trim(), detail: "The findings below are leads to check, not a verdict." };
}

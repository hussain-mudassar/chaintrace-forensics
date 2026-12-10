import { fmtTs, fmtDuration } from "./format.js";
import { mdCode, mdText, safeFilename } from "./sanitize.js";

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function baseName(report) {
  return `chaintrace_${safeFilename(String(report.root ?? "").slice(0, 10), "case")}_${new Date().toISOString().slice(0, 10)}`;
}

export function exportJson(report) {
  download(`${baseName(report)}.json`, JSON.stringify(report, null, 2), "application/json");
}

export function toMarkdown(report) {
  // Every value below may be attacker-controlled (token symbols, labels, addresses):
  // text goes through mdText, hashes/addresses through mdCode.
  const c = report.case || {};
  const s = report.summary || {};
  const num = (v) => mdText(v);
  const amounts = (m) => Object.entries(m || {}).map(([a, v]) => `${num(v)} ${mdText(a)}`).join(", ") || "none";
  const L = [];
  L.push(`# ChainTrace DFIR Case Report`, "");
  if (c.title) L.push(`**Case:** ${mdText(c.title)}  `);
  if (c.synthetic) L.push(`**Note:** synthetic sample case  `);
  L.push(`**Target:** ${mdCode(report.root)}  `, `**Max hops:** ${num(c.max_hops)}  `,
         `**Risk score:** ${num(report.risk_score)}/100  `, `**Generated:** ${new Date().toISOString()}`, "");
  if (c.description) L.push(mdText(c.description), "");
  if (c.display_truncated) {
    L.push(`**Display-bounded report:** ${num(report.findings.length)} of ${num(c.total_findings)} findings, ` +
      `${num(report.timeline.length)} of ${num(c.total_timeline_events)} timeline events, ` +
      `${num((report.graph?.nodes || []).length)} of ${num(c.total_nodes_traced)} nodes shown.`, "");
  }
  L.push(`## Summary`, "", `| Metric | Value |`, `|---|---|`,
    `| Transactions | ${num(s.total_transactions)} |`, `| Unique senders / recipients | ${num(s.unique_senders)} / ${num(s.unique_recipients)} |`, `| Unique counterparties | ${num(s.unique_counterparties)} |`,
    `| Outflow | ${amounts(s.outflow)} |`, `| Inflow | ${amounts(s.inflow)} |`,
    `| First activity | ${fmtTs(s.first_activity)} |`, `| Last activity | ${fmtTs(s.last_activity)} |`, "");
  const prof = report.seed_profile || {};
  L.push(`**Risk score scope:** outgoing laundering & exit risk, not general reputation.`, "");
  if (prof.entity || (prof.indicators || []).length) {
    L.push(`## Seed attribution & indicators (not scored)`, "");
    if (prof.entity) L.push(`- **Seed entity:** ${mdText(prof.entity.category)} ${mdText(prof.entity.label)} (source: ${mdText(prof.entity.source)})`);
    (prof.indicators || []).forEach((i) => L.push(`- **[${mdText(String(i.severity).toUpperCase())}] ${mdText(i.id)}:** ${mdText(i.description)}`));
    L.push("");
  }
  L.push(`## Findings (${report.findings.length})`, "");
  if (!report.findings.length) L.push("No laundering patterns detected.", "");
  report.findings.forEach((f, i) => {
    L.push(`### ${i + 1}. [${mdText(String(f.severity).toUpperCase())}] ${mdText(f.heuristic_id)} — hop ${num(f.hop_depth)}, confidence ${num(f.confidence)}`,
      "", mdText(f.description), "", `| Role | Time (UTC) | Tx hash | From | To | Value |`, `|---|---|---|---|---|---|`);
    f.evidence.forEach((e) => L.push(
      `| ${mdText(e.role)} | ${fmtTs(e.timestamp)} | ${mdCode(e.tx_hash)} | ${mdCode(e.from)} | ${mdCode(e.to)} | ${num(e.value)} ${mdText(e.asset)} |`));
    L.push("");
  });
  L.push(`## Entity matches (${report.entity_hits.length})`, "");
  report.entity_hits.forEach((h) => L.push(
    `- **${mdText(h.category)}** ${mdText(h.label)} ${mdCode(h.address)} — hop ${num(h.hop_depth)}, first exit tx ${mdCode(h.first_exit_tx)}, ` +
    `${fmtDuration(h.time_from_seed_s)} after first seed outflow, received ${amounts(h.total_in)} (source: ${mdText(h.source)})`));
  if (report.entity_hits.length) L.push("");
  L.push(`## Timeline`, "", `| Time (UTC) | Tx hash | From | To | Value | Flags |`, `|---|---|---|---|---|---|`);
  report.timeline.forEach((e) => L.push(
    `| ${fmtTs(e.timestamp)} | ${mdCode(e.tx_hash)} | ${mdCode(e.from)} | ${mdCode(e.to)} | ${num(e.value)} ${mdText(e.asset)} | ${e.flags.map(mdText).join(", ")} |`));
  return L.join("\n") + "\n";
}

export function exportMarkdown(report) {
  download(`${baseName(report)}.md`, toMarkdown(report), "text/markdown");
}

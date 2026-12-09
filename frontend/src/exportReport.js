import { fmtTs, fmtDuration } from "./format.js";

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
  return `chaintrace_${report.root.slice(0, 10)}_${new Date().toISOString().slice(0, 10)}`;
}

export function exportJson(report) {
  download(`${baseName(report)}.json`, JSON.stringify(report, null, 2), "application/json");
}

export function toMarkdown(report) {
  const c = report.case || {};
  const s = report.summary || {};
  const amounts = (m) => Object.entries(m || {}).map(([a, v]) => `${v} ${a}`).join(", ") || "none";
  const L = [];
  L.push(`# ChainTrace DFIR Case Report`, "");
  if (c.title) L.push(`**Case:** ${c.title}  `);
  if (c.synthetic) L.push(`**Note:** synthetic sample case  `);
  L.push(`**Target:** \`${report.root}\`  `, `**Max hops:** ${c.max_hops}  `,
         `**Risk score:** ${report.risk_score}/100  `, `**Generated:** ${new Date().toISOString()}`, "");
  if (c.description) L.push(c.description, "");
  L.push(`## Summary`, "", `| Metric | Value |`, `|---|---|`,
    `| Transactions | ${s.total_transactions} |`, `| Unique counterparties | ${s.unique_counterparties} |`,
    `| Outflow | ${amounts(s.outflow)} |`, `| Inflow | ${amounts(s.inflow)} |`,
    `| First activity | ${fmtTs(s.first_activity)} |`, `| Last activity | ${fmtTs(s.last_activity)} |`, "");
  L.push(`## Findings (${report.findings.length})`, "");
  if (!report.findings.length) L.push("No laundering patterns detected.", "");
  report.findings.forEach((f, i) => {
    L.push(`### ${i + 1}. [${f.severity.toUpperCase()}] ${f.heuristic_id} — hop ${f.hop_depth}, confidence ${f.confidence}`,
      "", f.description, "", `| Role | Time (UTC) | Tx hash | From | To | Value |`, `|---|---|---|---|---|---|`);
    f.evidence.forEach((e) => L.push(
      `| ${e.role} | ${fmtTs(e.timestamp)} | \`${e.tx_hash}\` | \`${e.from}\` | \`${e.to}\` | ${e.value} ${e.asset} |`));
    L.push("");
  });
  L.push(`## Entity matches (${report.entity_hits.length})`, "");
  report.entity_hits.forEach((h) => L.push(
    `- **${h.category}** ${h.label} \`${h.address}\` — hop ${h.hop_depth}, first exit tx \`${h.first_exit_tx}\`, ` +
    `${fmtDuration(h.time_from_seed_s)} after first seed outflow, received ${amounts(h.total_in)} (source: ${h.source})`));
  if (report.entity_hits.length) L.push("");
  L.push(`## Timeline`, "", `| Time (UTC) | Tx hash | From | To | Value | Flags |`, `|---|---|---|---|---|---|`);
  report.timeline.forEach((e) => L.push(
    `| ${fmtTs(e.timestamp)} | \`${e.tx_hash}\` | \`${e.from}\` | \`${e.to}\` | ${e.value} ${e.asset} | ${e.flags.join(", ")} |`));
  return L.join("\n") + "\n";
}

export function exportMarkdown(report) {
  download(`${baseName(report)}.md`, toMarkdown(report), "text/markdown");
}

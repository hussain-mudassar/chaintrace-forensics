import { describeFinding, verdict } from "./evidence.js";

// Stand-in: the Workspace builder replaces this file.
export default function Panel({ report, threshold, selected, onSelect }) {
  const v = verdict(report, threshold);
  return (
    <section>
      <h2>{v.headline}</h2>
      <p>{report.risk_score} of 100, flagged from {threshold}. {v.detail}</p>
      <ul>{report.findings.map((f, i) => {
        const d = describeFinding(f, report);
        return <li key={i}><button type="button" className="text-btn" aria-pressed={selected === i} onClick={() => onSelect(i)}>{d.rule}: {d.summary}</button></li>;
      })}</ul>
    </section>
  );
}

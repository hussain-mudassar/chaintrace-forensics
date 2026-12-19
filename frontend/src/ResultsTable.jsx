import { RESULT_COLUMNS, RESULT_ROWS } from "./stats.js";

// Synthetic | Live v1 (old heuristics) | Live v2 (new heuristics), all from committed result files.
export default function ResultsTable() {
  return (
    <div className="results-wrap">
      <table className="results-table">
        <thead>
          <tr>
            <th scope="col" className="mono">Metric</th>
            {RESULT_COLUMNS.map((c) => (
              <th scope="col" key={c.key} className={c.key === "v2" ? "is-current" : undefined}>
                {c.title}
                <span className="results-sub mono">{c.sub}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {RESULT_ROWS.map(([k, label]) => (
            <tr key={k}>
              <th scope="row">{label}</th>
              {RESULT_COLUMNS.map((c) => (
                <td key={c.key} className={`mono${c.key === "v2" ? " is-current" : ""}`}>{c[k]}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

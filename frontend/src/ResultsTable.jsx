import { RESULT_COLUMNS } from "./stats.js";

const RATES = [
  ["recall", "Recall"],
  ["precision", "Precision"],
  ["fpr", "Controls flagged"],
  ["f1", "F1, both combined"],
];
const LIVE_ROWS = [
  RATES[0],
  ["recallWithOutflows", "Recall among wallets that sent money"],
  ...RATES.slice(1),
  ["partial", "Traces cut short, controls / darklisted"],
  ["time", "Median time per trace"],
];
const byKey = (k) => RESULT_COLUMNS.find((c) => c.key === k);

// Live runs share one table. The synthetic run never joins it: it measures something else.
export default function ResultsTable() {
  const live = [["Current rules", byKey("v2")], ["Previous rules", byKey("v1")]].filter(([, c]) => c);
  const synth = byKey("synth");
  return (
    <div className="runs">
      {live.length > 0 && (
        <div>
        <table className="runs-live">
          <caption>Live runs on the same {live[0][1].n} addresses</caption>
          <thead>
            <tr>
              <td />
              {live.map(([name, c]) => <th scope="col" key={c.key}>{name}<span>flags from {c.threshold}</span></th>)}
            </tr>
          </thead>
          <tbody>
            {LIVE_ROWS.map(([k, label]) => (
              <tr key={k}>
                <th scope="row">{label}</th>
                {live.map(([, c]) => <td key={c.key}>{c[k]}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
        {live.length > 1 && <p className="runs-traded">The current rules raise far fewer false alarms, and they also catch fewer darklisted wallets.</p>}
        </div>
      )}
      {synth && (
        <section className="runs-synth" aria-labelledby="synth-h">
          <h3 id="synth-h">Synthetic run, not real wallets</h3>
          <p>{synth.sub.split(" · ")[0]} wallets built from an assumed behaviour model. It shows how
            the rules behave on patterns made up for the test, so don’t compare it with the live runs.</p>
          <dl>
            {RATES.map(([k, label]) => <div key={k}><dt>{label}</dt><dd>{synth[k]}</dd></div>)}
          </dl>
        </section>
      )}
    </div>
  );
}

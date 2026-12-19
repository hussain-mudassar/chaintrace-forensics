import { useRef } from "react";
import { SYNTH, V2, liveLine, changeLine } from "./stats.js";
import ResultsTable from "./ResultsTable.jsx";

const MOTIFS = [
  ["FANOUT", "Laundering motif", "≥ 4 distinct recipients from one sender within 900 s, and at least 3× that sender's own usual recipients per 15 min. DEX routers, exchanges, contracts and hubs don't count as recipients; more than 2 such bursts is a habit, not a split. High severity at ≥ 8 recipients."],
  ["PEELING_CHAIN", "Laundering motif", "≥ 2 consecutive steps that each forward 80–98% of inflow to a fresh address while peeling a slice to someone else. High at ≥ 3 steps."],
  ["RAPID_EXIT", "Laundering motif", "A recipient passes on at least half of what the seed sent it within 600 s, in the same asset, and at least half of what it received in that window came from the seed or a darklisted address. A lead (medium): exchange deposit addresses forward quickly too. Self-transfers and transfers back to the seed don't count."],
  ["ENTITY_MATCH", "Attribution", "Funds reached an address in the entity registry. Darklist or mixer is critical, bridge is high, CEX is medium; reports the first exit tx and time from the seed. DEX routers are attribution only and never a finding."],
];

const SEED = [
  ["SEED_ENTITY_MATCH", "The seed itself is a known entity (exchange, mixer, darklisted address)."],
  ["INBOUND_COLLECTOR", "≥ 10 unique senders and outgoing transfers ≤ 5% of incoming: the seed collects funds rather than dispersing them."],
];

const TRACE = [
  ["Hops", "1–2 on the hosted app, up to 4 with the CLI or a local API. Breadth-first from the seed; addresses at the last hop are leaves, so every node is at most that many transfers away. 2 hops fits the serverless time limit; deeper traces run locally. A peeling chain still peeling at the last hop is flagged \"continues beyond traced depth\"."],
  ["Fan-out", "Up to 25 counterparties from the seed and 10 from each hop-1 address, ranked by share of outflow, then transfer count."],
  ["Budgets", "Pages per endpoint by hop: 5 / 2 / 1 (1,000 rows each). The seed is read most-recent-first; hop-1 addresses from the block the seed's funds arrived, for 7 days. Contracts, burn addresses, known entities and high-volume senders (≥ 300 transfers or a full page cap) are endpoints, not expanded; findings about high-volume senders get low weight. 150-node cap and a 35 s time budget: when it runs out the trace returns what it has, marked partial."],
  ["Cache", "Every Etherscan V2 response (txlist, tokentx) lands in a local SQLite cache keyed by endpoint, address and page; cache hits make no API call and errors are never cached."],
];

export default function Methodology({ onOverview, onSample, busy }) {
  const root = useRef(null);
  return (
    <div className="method" ref={root}>
      <header className="method-hero">
        <span className="eyebrow mono hero-rise">Methodology</span>
        <h1 className="hero-rise">Deterministic, explainable, <em>cited.</em></h1>
        <p className="lede hero-rise">
          Every finding comes from a fixed rule over the traced graph and cites the exact transactions behind it.
          No model, no black box: the same input always gives the same report.
        </p>
        <div className="method-actions hero-rise">
          <button className="cta" onClick={onOverview}>Run a trace <span className="arrow">→</span></button>
          <button className="pill pill-outline" onClick={onSample} disabled={busy}>Open a sample case</button>
        </div>
      </header>

      <section className="band" aria-labelledby="m-motifs">
        <div className="band-inner">
          <div className="section-head reveal">
            <span className="eyebrow mono">Detectors</span>
            <h2 id="m-motifs">Four <em>motifs</em>, one score.</h2>
          </div>
          <ol className="motif-grid">
            {MOTIFS.map(([id, kind, body]) => (
              <li className="pipe-card motif reveal" key={id}>
                <span className="pipe-num mono">{id}</span>
                <h3>{kind}</h3>
                <p>{body}</p>
              </li>
            ))}
          </ol>
          <div className="score-note reveal">
            <h3>Exit-risk score</h3>
            <p>
              <code>round(100 × (1 − Π(1 − weight × confidence)))</code>: findings add up with diminishing returns
              and the score stays within 0–100 (two confident mixer hits give 64, not 100). It measures <strong>outgoing laundering &amp; exit risk</strong>, not overall reputation: a low score is
              not a clean bill of health.
            </p>
            <ul className="weights">
              <li><strong>Critical 0.40</strong> (mixer, darklist exit): decisive alone, one confident hit scores 40, the detection threshold.</li>
              <li><strong>High 0.25</strong> (bridge, unusual ≥ 8-way fan-out, ≥ 3-step peel): scores 25, needs one more signal.</li>
              <li><strong>Medium 0.12</strong> (CEX deposit, rapid exit, weaker structure): a lead; one hit scores 12.</li>
              <li><strong>Low 0.05</strong> (peel continuing beyond the traced depth): a lead, never decisive.</li>
            </ul>
            <p className="muted small">Weights are hand-set, not fitted. The threshold, 40, was chosen on the live tune split (best F1 with at most 10% of controls flagged) before the test split was run. On the synthetic benchmark, ±20% on all weights moves F1 between 0.38 and 0.60.</p>
          </div>
        </div>
      </section>

      <section className="band band-soft" aria-labelledby="m-seed">
        <div className="band-inner">
          <div className="section-head reveal">
            <span className="eyebrow mono">Seed profile · informational, unscored</span>
            <h2 id="m-seed">Who is the <em>seed?</em></h2>
          </div>
          <dl className="kv-grid">
            {SEED.map(([k, v]) => (
              <div className="kv-row reveal" key={k}><dt className="mono">{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
        </div>
      </section>

      <section className="band" aria-labelledby="m-trace">
        <div className="band-inner">
          <div className="section-head reveal">
            <span className="eyebrow mono">Tracing</span>
            <h2 id="m-trace">Bounded <em>breadth-first</em> search.</h2>
          </div>
          <dl className="kv-grid">
            {TRACE.map(([k, v]) => (
              <div className="kv-row reveal" key={k}><dt className="mono">{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
        </div>
      </section>

      <section className="band band-ink" aria-labelledby="m-bench">
        <div className="band-inner">
          <div className="bench reveal">
            <div className="bench-head">
              <span className="eyebrow mono" id="m-bench">Benchmark: synthetic and live</span>
              <span className="badge bench-badge">{V2 ? "Live, held-out test split" : "Live validation pending"}</span>
            </div>
            <ResultsTable />
            <p className="bench-note">
              Synthetic: 30 drainer and 30 control wallets from an assumed behaviour model (seed 20261210), threshold
              {" "}{SYNTH.threshold}; not measurements. Live v1 and v2 trace the same held-out test split of darklisted
              (MEW/forta) addresses and sampled first-in-block senders at {SYNTH.hops} hops; v2's threshold and refinements
              were chosen on a separate tune split, and v2 ran on an empty cache so its timings are real network times.
              Known gaps: CEX-only exits and slow drainers score low, and receive-only darklisted addresses score 0.
            </p>
            <p className="bench-note">
              What changed after the first live run: fan-out compares a burst with the sender's own habits and ignores
              routers, exchanges and contracts; rapid exit counts only value that came from the seed or a darklisted
              address and is a lead, not a verdict; contracts and high-volume addresses are endpoints, not expanded; the
              seed is read newest-first and hop-1 addresses only in the week after the seed's funds arrived. {changeLine()}
            </p>
            <p className="bench-note">{liveLine() || "Live validation pending: no run on real darklisted addresses has been published yet."}</p>
          </div>
        </div>
      </section>
    </div>
  );
}

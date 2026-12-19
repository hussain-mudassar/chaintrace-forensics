import { useRef } from "react";
import { useReveal } from "./motion.js";
import { SYNTH, fmt2, LIVE, liveLine } from "./stats.js";

const MOTIFS = [
  ["FANOUT", "Laundering motif", "≥ 4 distinct recipients from one sender within 900 s. High severity at ≥ 8 recipients."],
  ["PEELING_CHAIN", "Laundering motif", "≥ 2 consecutive steps that each forward 80–98% of inflow to a fresh address while peeling a slice to someone else. High at ≥ 3 steps."],
  ["RAPID_EXIT", "Laundering motif", "A recipient of seed funds sends out within 600 s (high if ≤ 120 s). Transfers back to the seed, such as swaps, don't count."],
  ["ENTITY_MATCH", "Attribution", "A traced address is in the entity registry. Darklist or mixer is critical, bridge is high, CEX is medium; reports the first exit tx and time from the seed."],
];

const SEED = [
  ["SEED_ENTITY_MATCH", "The seed itself is a known entity (exchange, mixer, darklisted address)."],
  ["INBOUND_COLLECTOR", "≥ 10 unique senders and outgoing transfers ≤ 5% of incoming: the seed collects funds rather than dispersing them."],
];

const TRACE = [
  ["Hops", "1–2 on the hosted app, up to 4 with the CLI or a local API. Breadth-first from the seed; addresses at the last hop are leaves, so every node is at most that many transfers away. 2 hops fits the serverless time limit; deeper traces run locally. A peeling chain still peeling at the last hop is flagged \"continues beyond traced depth\"."],
  ["Fan-out", "Up to 25 counterparties from the seed and 10 from each hop-1 address, ranked by share of outflow, then transfer count."],
  ["Budgets", "Pages per endpoint by hop: 5 / 2 / 1 (1,000 rows each). Hubs that fill their page cap and known entities are not expanded. 150-node cap and a 35 s time budget: when it runs out the trace returns what it has, marked partial."],
  ["Cache", "Every Etherscan V2 response (txlist, tokentx) lands in a local SQLite cache keyed by endpoint, address and page; cache hits make no API call and errors are never cached."],
];

export default function Methodology({ onOverview, onSample, busy }) {
  const root = useRef(null);
  useReveal(root);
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
              <li><strong>Critical 0.40</strong> (mixer, darklist exit): decisive alone, one confident hit scores 40, past the threshold of 25.</li>
              <li><strong>High 0.25</strong> (bridge, ≥ 8-way fan-out, ≥ 3-step peel, exit within 2 min): one hit reaches the threshold by itself.</li>
              <li><strong>Medium 0.12</strong> (CEX deposit, weaker structure): needs corroboration; one hit scores 12.</li>
              <li><strong>Low 0.05</strong> (peel continuing beyond the traced depth): a lead, never decisive.</li>
            </ul>
            <p className="muted small">Hand-set, not fitted. On the synthetic benchmark, ±20% on all weights moves F1 between 0.57 and 0.61.</p>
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
              <span className="eyebrow mono" id="m-bench">Synthetic benchmark (60 simulated wallets)</span>
              <span className="badge bench-badge">{LIVE ? "Live run available" : "Live validation pending"}</span>
            </div>
            <p className="bench-big">Precision {fmt2(SYNTH.precision)} · Recall {fmt2(SYNTH.recall)} · F1 {fmt2(SYNTH.f1)} (synthetic, {SYNTH.hops} hops)</p>
            <p className="bench-note">
              30 drainer and 30 control wallets generated from an assumed behaviour model (seed 20261210), detection
              threshold 25. These are not measurements on real addresses. Known gaps: CEX-only exits score 12, below the
              threshold, and slow drainers score 0.
            </p>
            <p className="bench-note">{liveLine() || "Live validation pending: no run on real darklisted addresses has been published yet."}</p>
          </div>
        </div>
      </section>
    </div>
  );
}

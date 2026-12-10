import FlowCanvas from "./FlowCanvas.jsx";
import { BUNDLED_SAMPLES } from "./api.js";

const SAMPLE_BLURB = {
  case1_approval_drain_tornado: "Approval drain, 4-way split, rapid exits into Tornado Cash pools.",
  case2_peeling_chain_bridge: "Leaked-key sweep walked through a 3-step peeling chain to a bridge.",
  case3_benign_control: "Ordinary wallet: CEX withdrawals, rent, a DEX swap. Expected clean.",
};

const ARCH = [
  ["01", "Multi-hop BFS ingestion",
   "Etherscan V2 txlist + tokentx, 1–3 hops, top-25 fan-out per address, 150-node budget, SQLite response cache, validated rows."],
  ["02", "4 deterministic heuristics",
   "Fan-out (≥4 recipients / 900 s), peeling chain (80–98% forwarded), rapid exit (≤600 s), known-entity exit. Every finding cites tx hashes."],
  ["03", "Mixer / bridge / darklist attribution",
   "Curated registry plus MEW and Forta darklists. Seed and traced nodes are attributed; time-to-exit is measured from the first seed outflow."],
  ["04", "Exportable case reports",
   "Risk score, findings, entity hits and a de-duplicated timeline, exported as .json or escaped .md for a case file."],
];

// From research/results/summary_stats.json (benchmark --synthetic, seed 20261210).
// These are SYNTHETIC numbers from an assumed behaviour model, not measured on live data.
const BENCH = [["0.89", "precision"], ["0.57", "recall"], ["0.69", "F1"], ["60", "simulated wallets"]];

export default function Landing({ address, setAddress, hops, setHops, onTrace, onSample, busy, status, onResume }) {
  return (
    <div className="landing">
      <section className="hero">
        <FlowCanvas />
        <div className="hero-inner">
          <div className="eyebrow mono">ETHEREUM MAINNET · FUND-FLOW FORENSICS</div>
          <h1>Trace where the funds went.</h1>
          <p className="lede">
            Deterministic multi-hop Ethereum fund-flow tracing, laundering motif detection, and entity attribution.
          </p>
          <form className="hero-form" onSubmit={onTrace}>
            <input
              className="addr-input"
              placeholder="0x… wallet address"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              spellCheck={false}
              autoComplete="off"
              aria-label="Wallet address"
            />
            <div className="hop-seg" role="radiogroup" aria-label="Hops">
              {[1, 2, 3].map((h) => (
                <button type="button" key={h} role="radio" aria-checked={hops === h}
                        className={hops === h ? "on" : ""} onClick={() => setHops(h)}>
                  {h}
                </button>
              ))}
              <span className="hop-label mono">HOPS</span>
            </div>
            <button className="primary" type="submit" disabled={busy}>{busy ? "TRACING…" : "RUN TRACE"}</button>
          </form>
          {status.kind !== "idle" && <div className={`hero-status ${status.kind}`}><span className="dot" /> {status.text}</div>}
          {onResume && (
            <button className="linkish resume" onClick={onResume}>Return to the open case →</button>
          )}

          <div className="sample-grid">
            {BUNDLED_SAMPLES.map((s) => (
              <button key={s.id} className="sample-card" onClick={() => onSample(s.id)} disabled={busy}>
                <span className="sample-top">
                  <span className="sample-name">{s.short}</span>
                  <span className="mono muted">risk {s.data.risk_score}</span>
                </span>
                <span className="sample-blurb">{SAMPLE_BLURB[s.id]}</span>
                <span className="mono muted small">synthetic sample · open →</span>
              </button>
            ))}
          </div>
        </div>
      </section>

      <section className="arch">
        <div className="section-label mono">UNDER THE HOOD</div>
        <div className="arch-grid">
          {ARCH.map(([n, title, body]) => (
            <article className="arch-card" key={n}>
              <span className="mono muted">{n}</span>
              <h3>{title}</h3>
              <p>{body}</p>
            </article>
          ))}
        </div>

        <div className="bench">
          <div className="bench-head">
            <span className="section-label mono">SYNTHETIC BENCHMARK</span>
            <span className="badge bench-badge">LIVE VALIDATION PENDING</span>
          </div>
          <div className="bench-stats">
            {BENCH.map(([v, k]) => (
              <div key={k} className="bench-stat"><strong className="mono">{v}</strong><span>{k}</span></div>
            ))}
          </div>
          <p className="muted small bench-note">
            60 simulated wallets (30 drainer, 30 control) from an assumed behaviour model, detection threshold 25.
            These are not measurements on real addresses; a live-data run is pending.
          </p>
        </div>
      </section>

      <footer className="landing-foot mono muted">ChainTrace · scores measure outgoing laundering &amp; exit risk</footer>
    </div>
  );
}

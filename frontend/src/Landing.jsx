import { useRef } from "react";
import FlowCanvas from "./FlowCanvas.jsx";
import Telemetry from "./Telemetry.jsx";
import { BUNDLED_SAMPLES } from "./api.js";
import { useReveal } from "./motion.js";

const SAMPLE_BLURB = {
  case1_approval_drain_tornado: "Approval drain, 4-way split, rapid exits into Tornado Cash pools.",
  case2_peeling_chain_bridge: "Leaked-key sweep walked through a 3-step peeling chain to a bridge.",
  case3_benign_control: "Ordinary wallet: CEX withdrawals, rent, a DEX swap. Expected clean.",
};

const PIPELINE = [
  ["01", "Ingest & Cache",
   "Etherscan V2 txlist + tokentx, ≤10 pages of 1,000 rows, every row validated. Responses land in a local SQLite cache; errors are never cached."],
  ["02", "Multi-Hop BFS",
   "Breadth-first from the seed for 1–3 hops, top-25 counterparties per address by transfer count, bounded by a node budget."],
  ["03", "Laundering Motifs",
   "Fan-out, peeling chain and rapid exit run on the traced graph. Each finding carries severity, confidence and the tx hashes that prove it."],
  ["04", "Entity Attribution & Export",
   "Mixer, bridge, CEX and darklist matches with time-to-exit, a 0–100 exit-risk score, and a .json / .md case report."],
];

const ARCH = [
  ["Deterministic by design", "Stable sorts, seeded synthetic data, byte-identical regenerated artifacts. The same input gives the same report."],
  ["Bounded for the browser", "The API caps the payload at 80 nodes, 160 edges and 50 findings, while case metadata keeps the full totals."],
  ["Hardened inputs", "Strict 0x-address validation, a 2 KB body cap, rate limits and a 120 s timeout; keys and URLs are redacted from errors."],
  ["Explainable output", "No black-box model: every point of the score maps to a named motif and the exact transactions behind it."],
];

// From research/results/summary_stats.json (benchmark --synthetic, seed 20261210).
// SYNTHETIC numbers from an assumed behaviour model, not measured on live data.
const BENCH = [["0.89", "Precision"], ["0.57", "Recall"], ["0.69", "F1"], ["60", "Simulated wallets"]];

export default function Landing({ address, setAddress, hops, setHops, onTrace, onSample, busy, status, onResume }) {
  const root = useRef(null);
  useReveal(root);
  return (
    <div className="landing" ref={root}>
      <section className="hero">
        <FlowCanvas />
        <div className="hero-inner">
          <div className="eyebrow mono hero-rise">ETHEREUM MAINNET · FUND-FLOW FORENSICS</div>
          <h1 className="hero-rise">Trace where the funds went.</h1>
          <p className="lede hero-rise">
            Deterministic multi-hop Ethereum fund-flow tracing, laundering motif detection, and entity attribution.
          </p>

          <div className="console hero-rise">
            <div className="console-head mono">
              <span><span className="live-dot" aria-hidden="true" /> TRACE CONSOLE</span>
              <span className="muted">etherscan v2 · chainid 1</span>
            </div>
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
              <button className="primary cta" type="submit" disabled={busy}>{busy ? "TRACING…" : "RUN TRACE"}</button>
            </form>
            {status.kind !== "idle" && (
              <div className={`hero-status ${status.kind}`} role="status"><span className="dot" /> {status.text}</div>
            )}
            {onResume && <button className="linkish resume" onClick={onResume}>Return to the open case →</button>}
          </div>

          <div className="sample-grid">
            {BUNDLED_SAMPLES.map((s) => (
              <button key={s.id} className="sample-card hero-rise" onClick={() => onSample(s.id)} disabled={busy}>
                <span className="sample-top">
                  <span className="sample-name">{s.short}</span>
                  <span className="mono muted">risk {s.data.risk_score}</span>
                </span>
                <span className="sample-blurb">{SAMPLE_BLURB[s.id]}</span>
                <span className="mono muted small sample-open">synthetic sample · open <span className="arrow">→</span></span>
              </button>
            ))}
          </div>
        </div>
      </section>

      <div className="band">
        <div className="band-inner">
          <Telemetry />
        </div>
      </div>

      <section className="band">
        <div className="band-inner">
          <div className="section-head reveal">
            <span className="section-label mono">HOW CHAINTRACE WORKS</span>
            <h2>A four-step investigation pipeline.</h2>
          </div>
          <ol className="pipeline-grid">
            {PIPELINE.map(([n, title, body]) => (
              <li className="pipe-card reveal" key={n}>
                <span className="pipe-num mono">{n}</span>
                <h3>{title}</h3>
                <p>{body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="band">
        <div className="band-inner">
          <div className="section-head reveal">
            <span className="section-label mono">ARCHITECTURE</span>
            <h2>Built to be checked, not trusted.</h2>
          </div>
          <div className="arch-grid">
            {ARCH.map(([title, body], i) => (
              <article className="arch-card reveal" key={title}>
                <span className="mono muted">{String(i + 1).padStart(2, "0")}</span>
                <h3>{title}</h3>
                <p>{body}</p>
              </article>
            ))}
          </div>

          <div className="bench reveal">
            <div className="bench-head">
              <span className="section-label mono">SYNTHETIC BENCHMARK (60 SIMULATED WALLETS)</span>
              <span className="badge bench-badge">LIVE VALIDATION PENDING</span>
            </div>
            <div className="bench-stats">
              {BENCH.map(([v, k]) => (
                <div key={k} className="bench-stat"><strong className="mono">{v}</strong><span>{k}</span></div>
              ))}
            </div>
            <p className="muted small bench-note">
              Precision 0.89 · Recall 0.57 · F1 0.69 — live validation pending. 30 drainer and 30 control wallets from
              an assumed behaviour model, detection threshold 25. These are not measurements on real addresses.
            </p>
          </div>
        </div>
      </section>

      <footer className="landing-foot mono muted">ChainTrace · scores measure outgoing laundering &amp; exit risk</footer>
    </div>
  );
}

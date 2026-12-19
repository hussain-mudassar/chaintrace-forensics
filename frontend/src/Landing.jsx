import { useRef } from "react";
import FlowCanvas from "./FlowCanvas.jsx";
import { BUNDLED_SAMPLES } from "./api.js";
import { useCountUp, useInView, useReveal, useTilt } from "./motion.js";

const STACK = ["Etherscan V2", "Cytoscape.js", "FastAPI", "SQLite Cache", "MEW / Forta Darklists", "OWASP Top 10 Audit"];

const PIPELINE = [
  ["01", "Ingest & Cache",
   "Etherscan V2 txlist + tokentx, up to 10 pages of 1,000 rows, every row validated. Responses land in a local SQLite cache; errors are never cached."],
  ["02", "Multi-Hop BFS",
   "Breadth-first from the seed for 1–2 hops; counterparties ranked by share of outflow, hubs and known entities not expanded, bounded page and node budgets."],
  ["03", "Laundering Motifs",
   "Fan-out, peeling chain and rapid exit run on the traced graph. Every finding carries severity, confidence and the tx hashes behind it."],
  ["04", "Attribute & Report",
   "Mixer, bridge, CEX and darklist matches with time-to-exit, a 0–100 exit-risk score, and a case report that cites every transaction."],
];

// From research/results/summary_stats.json (benchmark --synthetic, seed 20261210).
// SYNTHETIC numbers from an assumed behaviour model, not measured on live data.
const BENCH = [[0.89, 2, "Precision"], [0.57, 2, "Recall"], [0.69, 2, "F1"], [60, 0, "Simulated wallets"]];

function BenchStat({ value, decimals, label, active }) {
  const v = useCountUp(value, active, 1300);
  return (
    <div className="bench-stat">
      <strong className="num" aria-label={value.toFixed(decimals)}>{v.toFixed(decimals)}</strong>
      <span>{label}</span>
      <i className="bench-bar" aria-hidden="true"><b className={`fill-${value <= 1 ? Math.round(value * 100) : 100}`} /></i>
    </div>
  );
}

// Steps of bundled sample case 1 (synthetic); offsets are from its findings.
const CASE1_STEPS = [
  ["Seed drained", "USDT + ETH pulled", "t+0"],
  ["Rapid exit", "drainer moves funds on", "+71 s"],
  ["Fan-out", "split to 4 addresses", "≤265 s"],
  ["Entity match", "Tornado Cash 1 ETH pool", "+31 m"],
];

export default function Landing({ address, setAddress, hops, setHops, onTrace, onSample, busy, status, onResume }) {
  const root = useRef(null);
  const frame = useRef(null);
  const bench = useRef(null);
  useReveal(root);
  useTilt(frame);
  const benchIn = useInView(bench);
  return (
    <div className="landing" ref={root}>
      <section className="hero">
        <div className="hero-copy">
          <div className="eyebrow mono hero-rise">Ethereum mainnet · fund-flow forensics</div>
          <h1 className="hero-rise">
            Follow the money,{" "}
            <span className="accent-word">
              <em>hop by hop.</em>
              <svg className="underline" viewBox="0 0 300 24" preserveAspectRatio="none" aria-hidden="true" focusable="false">
                <path d="M4 17 C 60 7, 130 5, 200 9 S 280 15, 296 8" pathLength="1" />
              </svg>
            </span>
          </h1>
          <p className="lede hero-rise">
            Deterministic multi-hop Ethereum fund-flow tracing, laundering motif detection, and entity attribution.
          </p>

          <form className="hero-form hero-rise" onSubmit={onTrace}>
            <input
              className="addr-input"
              placeholder="0x… wallet address"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              spellCheck={false}
              autoComplete="off"
              aria-label="Wallet address"
            />
            <div className={`hop-seg at-${hops}`} role="radiogroup" aria-label="Hops">
              <span className="hop-pill" aria-hidden="true" />
              {[1, 2].map((h) => (
                <button type="button" key={h} role="radio" aria-checked={hops === h}
                        className={hops === h ? "on" : ""} onClick={() => setHops(h)}>
                  {h}
                </button>
              ))}
              <span className="hop-label mono">HOPS</span>
            </div>
            <button className={`cta${busy ? " is-busy" : ""}`} type="submit" disabled={busy}>{busy ? <><span className="spinner" aria-hidden="true" />Tracing…</> : <>Run trace <span className="arrow">→</span></>}</button>
          </form>
          {status.kind !== "idle" && (
            <div className={`hero-status ${status.kind}`} role="status"><span className="dot" /> {status.text}</div>
          )}

          <div className="sample-row hero-rise">
            <span className="sample-label">Try a case</span>
            {BUNDLED_SAMPLES.map((s) => (
              <button key={s.id} className={`pill pill-outline${s.real ? " pill-real" : ""}`}
                      onClick={() => onSample(s.id)} disabled={busy}
                      title={`${s.kind} case · exit risk ${s.data.risk_score}`}>
                <span className="kind-tag">{s.real ? "REAL" : "SYNTH"}</span>{s.short}
              </button>
            ))}
          </div>
          {onResume && <button className="linkish resume" onClick={onResume}>Return to the open case →</button>}
        </div>

        <div className="hero-visual hero-rise" aria-hidden="true" ref={frame}>
          <div className="visual-frame">
            <FlowCanvas />
            <span className="visual-tag mono">● illustrative fund flow</span>
          </div>

          <div className="float-card float-stats">
            <div className="fc-head"><span>Detection stack</span><span className="mono muted">synthetic eval</span></div>
            <div className="fc-big"><strong>4</strong><span>heuristics</span></div>
            <div className="fc-bars">
              <span className="bar bar-p"><i /><b className="mono">P .89</b></span>
              <span className="bar bar-r"><i /><b className="mono">R .57</b></span>
              <span className="bar bar-f"><i /><b className="mono">F1 .69</b></span>
            </div>
            <div className="fc-foot mono muted">60-wallet synthetic eval</div>
          </div>

          <div className="float-card float-timeline">
            <div className="fc-head"><span>Case 1 · Drain → Tornado</span><span className="mono muted">sample</span></div>
            <ol className="fc-steps">
              {CASE1_STEPS.map(([title, sub, t], i) => (
                <li key={title} className={i === CASE1_STEPS.length - 1 ? "last" : ""}>
                  <span className="tick" />
                  <span className="step-text"><strong>{title}</strong><span>{sub}</span></span>
                  <span className="mono muted step-t">{t}</span>
                </li>
              ))}
            </ol>
          </div>
        </div>
      </section>

      <section className="stack-strip" aria-label="Built with">
        <span className="stack-label mono">Built on</span>
        <div className="marquee">
          <ul className="marquee-track">
            {STACK.map((s) => <li key={s}>{s}</li>)}
          </ul>
          <ul className="marquee-track marquee-dup" aria-hidden="true">
            {STACK.map((s) => <li key={s}>{s}</li>)}
          </ul>
        </div>
      </section>

      <section className="band" id="pipeline">
        <div className="band-inner">
          <div className="section-head reveal">
            <span className="eyebrow mono">How ChainTrace works</span>
            <h2>A four-step <em>investigation</em> pipeline.</h2>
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

      <section className="band band-ink" id="benchmark">
        <div className="band-inner">
          <div className="bench reveal" ref={bench}>
            <div className="bench-head">
              <span className="eyebrow mono">Synthetic benchmark (60 simulated wallets)</span>
              <span className="badge bench-badge">Live validation pending</span>
            </div>
            <div className="bench-stats">
              {BENCH.map(([v, d, k]) => <BenchStat key={k} value={v} decimals={d} label={k} active={benchIn} />)}
            </div>
            <p className="bench-note">
              Precision 0.89 · Recall 0.57 · F1 0.69 — live validation pending. 30 drainer and 30 control wallets from an
              assumed behaviour model, detection threshold 25. These are not measurements on real addresses.
            </p>
          </div>
        </div>
      </section>

    </div>
  );
}

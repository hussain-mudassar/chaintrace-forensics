import { useRef } from "react";
import FlowCanvas from "./FlowCanvas.jsx";
import { BUNDLED_SAMPLES } from "./api.js";
import { SYNTH, V2, dot2, liveLine } from "./stats.js";
import ResultsTable from "./ResultsTable.jsx";
import { HOP_TRADEOFF } from "./format.js";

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

// SYNTHETIC numbers (assumed behaviour model), read from research/results/summary_stats.json.
// Headline numbers: the held-out live test split when it exists, otherwise the synthetic run.
const LIVE_C = V2?.classification;
const BENCH = LIVE_C
  ? [[LIVE_C.precision, 2, "Precision (live test)"], [LIVE_C.recall, 2, "Recall (live test)"],
    [LIVE_C.f1, 2, "F1 (live test)"], [LIVE_C.false_positive_rate, 2, "False-positive rate"]]
  : [[SYNTH.precision, 2, "Precision"], [SYNTH.recall, 2, "Recall"], [SYNTH.f1, 2, "F1"],
    [SYNTH.n, 0, "Simulated wallets"]];

// Honest comparison: only open vs. closed, explainability and cost model. No claims about
// competitors' accuracy or features that can't be checked from their public positioning.
const WHY = [
  ["Code & method", "Source public on GitHub; every heuristic is specified in the paper and the code",
    "Proprietary code, attribution data and scoring"],
  ["Same input, same output", "Deterministic: identical input data gives identical findings, score and timeline",
    "Results depend on vendor data and models you can't inspect"],
  ["Evidence", "Every flag cites tx hashes that open on Etherscan, so anyone can check it",
    "Labels and risk scores come from the vendor's own attribution"],
  ["Cost", "Free to run with a free Etherscan API key; aimed at victims and small exchanges",
    "Priced by each vendor"],
];

function Bar({ value, className }) {
  const w = Math.max(0, Math.min(1, value)) * 100;
  return (
    <svg className={className} viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true">
      <rect className="bar-track" x="0" y="0" width="100" height="4" />
      <rect className="bar-fill" x="0" y="0" width={w} height="4" />
    </svg>
  );
}

function BenchStat({ value, decimals, label }) {
  return (
    <div className="bench-stat">
      <strong className="num">{value.toFixed(decimals)}</strong>
      <span>{label}</span>
      <Bar className="bench-bar" value={value <= 1 ? value : 1} />
    </div>
  );
}

// Steps of bundled sample case 1 (synthetic), derived from its findings so they can't drift.
function case1Steps() {
  const c = BUNDLED_SAMPLES.find((x) => x.id === "case1_approval_drain_tornado")?.data;
  if (!c) return [];
  const t0 = Math.min(...c.findings.flatMap((f) => f.evidence.filter((e) => e.from === c.root).map((e) => e.timestamp)));
  const by = (id) => c.findings.find((f) => f.heuristic_id === id);
  const steps = [["Seed drained", "USDT + ETH pulled", "t+0"]];
  const rapid = by("RAPID_EXIT");
  if (rapid) {
    const exit = Math.min(...rapid.evidence.filter((e) => e.role === "exit").map((e) => e.timestamp));
    const last = Math.max(...rapid.evidence.filter((e) => e.role === "seed_inflow" && e.timestamp <= exit).map((e) => e.timestamp));
    steps.push(["Rapid exit", "drainer moves funds on", `+${exit - last} s`]);
  }
  const fan = by("FANOUT");
  if (fan) {
    const n = new Set(fan.evidence.map((e) => e.to)).size;
    steps.push(["Fan-out", `split to ${n} addresses`, `≤${Math.max(...fan.evidence.map((e) => e.timestamp)) - t0} s`]);
  }
  const hit = [...c.entity_hits].sort((a, b) => (a.time_from_seed_s ?? 1e12) - (b.time_from_seed_s ?? 1e12))[0];
  if (hit) steps.push(["Entity match", hit.label, `+${Math.round((hit.time_from_seed_s ?? 0) / 60)} m`]);
  return steps;
}
const CASE1_STEPS = case1Steps();

export default function Landing({ address, setAddress, hops, setHops, onTrace, onSample, busy, status, onResume,
                                 hopChoices = [1, 2] }) {
  const root = useRef(null);
  const frame = useRef(null);
  const bench = useRef(null);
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
            <div className={`hop-seg at-${hops}`} role="radiogroup" aria-label="Hops" title={HOP_TRADEOFF}>
              <span className="hop-pill" aria-hidden="true" />
              {hopChoices.map((h) => (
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
          <p className="hop-note">{HOP_TRADEOFF}</p>
          {onResume && <button className="linkish resume" onClick={onResume}>Return to the open case →</button>}
        </div>

        <div className="hero-visual hero-rise" aria-hidden="true" ref={frame}>
          <div className="visual-frame">
            <FlowCanvas />
            <span className="visual-tag mono">● illustrative fund flow</span>
          </div>

          <div className="float-card float-stats">
            <div className="fc-head"><span>Detection stack</span><span className="mono muted">{LIVE_C ? "live test split" : "synthetic eval"}</span></div>
            <div className="fc-big"><strong>4</strong><span>heuristics</span></div>
            <div className="fc-bars">
              {(LIVE_C ? [["P", LIVE_C.precision, "p"], ["R", LIVE_C.recall, "r"], ["F1", LIVE_C.f1, "f"]]
                : [["P", SYNTH.precision, "p"], ["R", SYNTH.recall, "r"], ["F1", SYNTH.f1, "f"]]).map(([k, v, c]) => (
                <span className={`hbar hbar-${c}`} key={k}><b className="mono">{k} {dot2(v)}</b><Bar value={v} /></span>
              ))}
            </div>
            <div className="fc-foot mono muted">{LIVE_C ? `${(V2.groups?.drainer?.n ?? 0) + (V2.groups?.control?.n ?? 0)} real addresses, held out` : "60-wallet synthetic eval"}</div>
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

      <section className="band" id="why" aria-labelledby="why-h">
        <div className="band-inner">
          <div className="section-head reveal">
            <span className="eyebrow mono">Why ChainTrace</span>
            <h2 id="why-h">Forensics you can <em>check yourself.</em></h2>
          </div>
          <div className="why-table-wrap reveal">
            <table className="why-table">
              <thead>
                <tr><th scope="col" /><th scope="col">ChainTrace</th>
                  <th scope="col">Closed tools <span className="muted">(Breadcrumbs, MistTrack, Arkham, Chainalysis)</span></th></tr>
              </thead>
              <tbody>
                {WHY.map(([k, ours, theirs]) => (
                  <tr key={k}><th scope="row">{k}</th><td>{ours}</td><td>{theirs}</td></tr>
                ))}
              </tbody>
            </table>
            <p className="why-note">
              Where closed tools are far ahead: label coverage, address clustering and multi-chain tracing.
              ChainTrace covers Ethereum mainnet with ~6,500 public labels and is meant to complement them, not replace them.
            </p>
          </div>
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
              <span className="eyebrow mono">{V2 ? "Benchmark: real addresses vs. synthetic" : "Synthetic benchmark (60 simulated wallets)"}</span>
              <span className="badge bench-badge">{V2 ? "Live, held-out test split" : "Live validation pending"}</span>
            </div>
            <div className="bench-stats">
              {BENCH.map(([v, d, k]) => <BenchStat key={k} value={v} decimals={d} label={k} />)}
            </div>
            <ResultsTable />
            <p className="bench-note">
              Synthetic: 30 drainer and 30 control wallets from an assumed behaviour model, not measurements.
              Live: darklisted (MEW/forta) addresses against sampled ordinary wallets, {SYNTH.hops} hops; the threshold was
              chosen on a separate tune split and the numbers above come only from the held-out test split.
            </p>
            <p className="bench-note">{liveLine() || "Live validation pending: no run on real darklisted addresses has been published yet."}</p>
          </div>
        </div>
      </section>

    </div>
  );
}

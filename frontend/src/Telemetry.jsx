import { useReducedMotion } from "./motion.js";

// Illustrative directed fund-flow (seed -> hop 1..3 -> exit). Packets ride the paths with SMIL
// <animateMotion> (no script, CSP-safe); under reduced motion the packets are not rendered.
const NODES = [
  ["seed", 70, 80, "SEED"], ["a1", 300, 42, "H1"], ["a2", 300, 118, "H1"],
  ["b1", 540, 30, "H2"], ["b2", 540, 80, "H2"], ["b3", 540, 130, "H2"],
  ["c1", 770, 58, "H3"], ["c2", 770, 112, "H3"], ["exit", 930, 80, "EXIT"],
];
const POS = Object.fromEntries(NODES.map(([id, x, y]) => [id, [x, y]]));
const EDGES = [
  ["seed", "a1"], ["seed", "a2"], ["a1", "b1"], ["a1", "b2"], ["a2", "b2"], ["a2", "b3"],
  ["b1", "c1"], ["b2", "c1"], ["b3", "c2"], ["c1", "exit"], ["c2", "exit"],
];
const path = ([a, b]) => {
  const [x1, y1] = POS[a];
  const [x2, y2] = POS[b];
  const mx = (x1 + x2) / 2;
  return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
};
const SPECS = [
  ["Etherscan V2 BFS", "txlist + tokentx · 1–3 hops"],
  ["4 Deterministic Motifs", "fan-out · peel · rapid exit · entity"],
  ["SQLite Local Cache", "keyed (endpoint, address, page)"],
  ["≤ 4 req/s", "back-off on 429 / 5xx"],
];
const STAGES = ["INGEST", "HOP 1", "HOP 2", "HOP 3", "ATTRIBUTE"];

export default function Telemetry() {
  const reduce = useReducedMotion();
  return (
    <section className="telemetry reveal" aria-label="Fund-flow telemetry">
      <div className="telemetry-head">
        <span className="section-label mono"><span className="live-dot" aria-hidden="true" /> FLOW TELEMETRY</span>
        <span className="mono muted small">illustrative flow · seed → 3 hops → exit</span>
      </div>
      <svg className="telemetry-svg" viewBox="0 0 1000 160" preserveAspectRatio="xMidYMid meet" role="img"
           aria-label="Funds moving from a seed address through three hops to an exit">
        <g className="t-edges">
          {EDGES.map((e) => <path key={e.join("-")} id={`tp-${e.join("-")}`} d={path(e)} />)}
        </g>
        {!reduce && (
          <g className="t-packets">
            {EDGES.map((e, i) => (
              <circle key={e.join("-")} r="3" className={e[1] === "exit" ? "hot" : ""}>
                <animateMotion dur={`${2.4 + (i % 4) * 0.35}s`} begin={`${(i * 0.37) % 2.4}s`}
                               repeatCount="indefinite" calcMode="linear">
                  <mpath href={`#tp-${e.join("-")}`} />
                </animateMotion>
              </circle>
            ))}
          </g>
        )}
        <g className="t-nodes">
          {NODES.map(([id, x, y, label]) => (
            <g key={id} className={`t-node t-${label.toLowerCase()}`} transform={`translate(${x} ${y})`}>
              <rect x="-7" y="-7" width="14" height="14" />
              <text y="-14">{label}</text>
            </g>
          ))}
        </g>
      </svg>
      <ol className="pipeline-bar" aria-label="Trace stages">
        {STAGES.map((s) => <li key={s}><span className="seg" /><span className="mono">{s}</span></li>)}
      </ol>
      <div className="spec-chips">
        {SPECS.map(([k, v]) => (
          <div className="spec-chip" key={k}><strong>{k}</strong><span className="mono muted">{v}</span></div>
        ))}
      </div>
    </section>
  );
}
